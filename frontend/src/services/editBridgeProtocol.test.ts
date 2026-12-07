/**
 * In-place text editing, Task 2: the parent's parser for messages the edit bridge posts.
 *
 * The bridge runs inside the sandboxed slide frame. The slide's own scripts run in the same
 * frame and can post too (spec section 7), so the parent reads every message through
 * parseBridgeMessage. That is a strict shape check over the eleven BridgeToParent variants.
 * A valid message comes back equal to its input, and an extra key is dropped (the result holds
 * only the variant's declared fields). Anything else comes back as null: the presentation-mode
 * `tellr:slide-key` type, the parent-to-bridge types, and any missing or ill-typed field.
 *
 * Sources: the task-2 brief (Interfaces and Step 1), PLAN-CORRECTIONS C2, supervisor rulings.
 * Ask Tellr (Task 6) adds `tellr:edit-point`: the task-6 brief (Interfaces, Step 1),
 * PLAN-CORRECTIONS C31, supervisor ruling X14.
 */
import { describe, expect, it } from 'vitest';
import { parseBridgeMessage } from './editBridgeProtocol';

const VALID = {
  ready: { type: 'tellr:edit-ready', unitCount: 3 },
  startText: { type: 'tellr:edit-start', id: '0', kind: 'text' },
  startList: { type: 'tellr:edit-start', id: '2', kind: 'list' },
  commit: { type: 'tellr:edit-commit', id: '1', html: 'Body <b>bold</b> text<br>next' },
  commitEmpty: { type: 'tellr:edit-commit', id: '1', html: '' },
  cancel: { type: 'tellr:edit-cancel', id: '0' },
  end: { type: 'tellr:edit-end', id: '0' },
  held: { type: 'tellr:edit-held', id: '0', seq: 4 },
  dismiss: { type: 'tellr:edit-dismiss', id: '0' },
  selection: {
    type: 'tellr:edit-selection',
    id: '1',
    rect: { x: 12.5, y: 40, width: 96.25, height: 22 },
    marks: { bold: true, italic: false, underline: false },
  },
  selectionNoRect: {
    type: 'tellr:edit-selection',
    id: '1',
    rect: null,
    marks: { bold: false, italic: true, underline: true },
  },
  selectionStyled: {
    type: 'tellr:edit-selection',
    id: '1',
    rect: { x: 12.5, y: 40, width: 96.25, height: 22 },
    marks: { bold: false, italic: false, underline: false },
    style: { color: 'rgb(255, 54, 33)', fontSize: 28 },
  },
  key: {
    type: 'tellr:edit-key',
    key: 'ArrowRight',
    shiftKey: false,
    ctrlKey: false,
    metaKey: true,
    altKey: false,
  },
  wheel: { type: 'tellr:edit-wheel', deltaY: -120 },
  // Task 6: a point at an element (its id and box), or at the slide background (null, null).
  point: {
    type: 'tellr:edit-point',
    pointId: '3',
    rect: { x: 88, y: 170.5, width: 640, height: 76.25 },
    additive: false,
  },
  pointAdditive: {
    type: 'tellr:edit-point',
    pointId: '0',
    rect: { x: 0, y: 0, width: 1280, height: 48 },
    additive: true,
  },
  pointBackground: { type: 'tellr:edit-point', pointId: null, rect: null, additive: false },
  // X14: the fields are checked independently; there is no rule across them.
  pointIdNoRect: { type: 'tellr:edit-point', pointId: '7', rect: null, additive: true },
  pointRectNoId: {
    type: 'tellr:edit-point',
    pointId: null,
    rect: { x: 1, y: 2, width: 3, height: 4 },
    additive: false,
  },
} as const;

/** A deep copy with one field replaced (or removed when value is REMOVE). */
const REMOVE = Symbol('remove');
function withField(base: object, path: string[], value: unknown): unknown {
  const copy = JSON.parse(JSON.stringify(base)) as Record<string, unknown>;
  let node = copy;
  for (const key of path.slice(0, -1)) node = node[key] as Record<string, unknown>;
  const last = path[path.length - 1];
  if (value === REMOVE) delete node[last];
  else node[last] = value;
  return copy;
}

describe('parseBridgeMessage accepts each BridgeToParent variant (brief Step 1)', () => {
  it.each(Object.entries(VALID))('accepts %s and returns it unchanged', (_name, sample) => {
    const input = JSON.parse(JSON.stringify(sample));
    expect(parseBridgeMessage(input)).toEqual(sample);
  });

  it('covers all eleven message types', () => {
    const types = new Set(Object.values(VALID).map((m) => m.type));
    expect([...types].sort()).toEqual(
      [
        'tellr:edit-cancel',
        'tellr:edit-commit',
        'tellr:edit-end',
        'tellr:edit-held',
        'tellr:edit-dismiss',
        'tellr:edit-key',
        'tellr:edit-point',
        'tellr:edit-ready',
        'tellr:edit-selection',
        'tellr:edit-start',
        'tellr:edit-wheel',
      ].sort(),
    );
    for (const sample of Object.values(VALID)) {
      expect(parseBridgeMessage(JSON.parse(JSON.stringify(sample)))).not.toBeNull();
    }
  });

  it.each(Object.entries(VALID))('drops an extra key from %s: the result holds only the declared fields (C31)', (_name, sample) => {
    const input = { ...JSON.parse(JSON.stringify(sample)), extra: 'smuggled', id2: 5 };
    const parsed = parseBridgeMessage(input);
    expect(parsed).toEqual(sample);
    expect(parsed).not.toHaveProperty('extra');
    expect(parsed).not.toHaveProperty('id2');
  });
});

describe('parseBridgeMessage rejects anything else (brief Step 1)', () => {
  it.each([
    ['null', null],
    ['undefined', undefined],
    ['a string', 'tellr:edit-ready'],
    ['a number', 3],
    ['an array', [VALID.ready]],
    ['an object with no type', { unitCount: 3 }],
    ['an empty object', {}],
  ])('rejects %s', (_name, input) => {
    expect(parseBridgeMessage(input)).toBeNull();
  });

  it.each([
    ['an unknown tellr:edit- type', { type: 'tellr:edit-bogus', id: '0' }],
    ['a near-miss type', { type: 'tellr:edit-commit ', id: '0', html: 'x' }],
    ['a type in the wrong case', { type: 'Tellr:Edit-End', id: '0' }],
    ['a non-string type', { type: 7, id: '0' }],
  ])('rejects %s', (_name, input) => {
    expect(parseBridgeMessage(input)).toBeNull();
  });

  it('rejects the presentation-mode tellr:slide-key message, even with a full key payload (C2)', () => {
    expect(
      parseBridgeMessage({
        type: 'tellr:slide-key',
        key: 'ArrowRight',
        code: 'ArrowRight',
        shiftKey: false,
        ctrlKey: false,
        metaKey: false,
        altKey: false,
      }),
    ).toBeNull();
  });

  it('rejects the parent-to-bridge tellr:edit-format message: it is not a BridgeToParent', () => {
    expect(parseBridgeMessage({ type: 'tellr:edit-format', command: 'bold' })).toBeNull();
  });

  it('rejects the parent-to-bridge style and hold messages: they are not BridgeToParent', () => {
    expect(parseBridgeMessage({ type: 'tellr:edit-style', property: 'color', value: '#ff3621' })).toBeNull();
    expect(parseBridgeMessage({ type: 'tellr:edit-hold' })).toBeNull();
    expect(parseBridgeMessage({ type: 'tellr:edit-resume' })).toBeNull();
    expect(parseBridgeMessage({ type: 'tellr:edit-exit' })).toBeNull();
  });

  it('rejects the parent-to-bridge tellr:edit-pointed message: it is not a BridgeToParent (Task 6, X14)', () => {
    expect(parseBridgeMessage({ type: 'tellr:edit-pointed', ids: ['0', '3'] })).toBeNull();
    expect(parseBridgeMessage({ type: 'tellr:edit-pointed', ids: [] })).toBeNull();
  });

  it.each([
    // the brief's three named cases
    ['start with id: 3', VALID.startText, ['id'], 3],
    ['commit with html: null', VALID.commit, ['html'], null],
    ['selection with rect: {x: "1"}', VALID.selection, ['rect'], { x: '1' }],
    // ids are strings on every id-carrying variant
    ['commit with id: 3', VALID.commit, ['id'], 3],
    ['cancel with id: 3', VALID.cancel, ['id'], 3],
    ['end with id: 3', VALID.end, ['id'], 3],
    ['selection with id: 3', VALID.selection, ['id'], 3],
    ['end with id: null', VALID.end, ['id'], null],
    ['held with id: 3', VALID.held, ['id'], 3],
    ['held with no id', VALID.held, ['id'], REMOVE],
    ['held with no seq', VALID.held, ['seq'], REMOVE],
    ['held with seq: "4"', VALID.held, ['seq'], '4'],
    ['held with seq: 1.5', VALID.held, ['seq'], 1.5],
    ['dismiss with id: 3', VALID.dismiss, ['id'], 3],
    // missing fields
    ['ready with no unitCount', VALID.ready, ['unitCount'], REMOVE],
    ['start with no id', VALID.startText, ['id'], REMOVE],
    ['start with no kind', VALID.startText, ['kind'], REMOVE],
    ['commit with no html', VALID.commit, ['html'], REMOVE],
    ['cancel with no id', VALID.cancel, ['id'], REMOVE],
    ['end with no id', VALID.end, ['id'], REMOVE],
    ['selection with no rect', VALID.selection, ['rect'], REMOVE],
    ['selection with no marks', VALID.selection, ['marks'], REMOVE],
    ['key with no key', VALID.key, ['key'], REMOVE],
    ['key with no altKey', VALID.key, ['altKey'], REMOVE],
    ['wheel with no deltaY', VALID.wheel, ['deltaY'], REMOVE],
    // ill-typed fields
    ['ready with unitCount: "3"', VALID.ready, ['unitCount'], '3'],
    ['start with kind: "image"', VALID.startText, ['kind'], 'image'],
    ['start with kind: "TEXT"', VALID.startText, ['kind'], 'TEXT'],
    ['commit with html: 5', VALID.commit, ['html'], 5],
    ['commit with html: {}', VALID.commit, ['html'], {}],
    ['selection with rect: "0,0,1,1"', VALID.selection, ['rect'], '0,0,1,1'],
    ['selection with rect.y: "40"', VALID.selection, ['rect', 'y'], '40'],
    ['selection with rect.width missing', VALID.selection, ['rect', 'width'], REMOVE],
    ['selection with rect.height: null', VALID.selection, ['rect', 'height'], null],
    ['selection with marks: null', VALID.selection, ['marks'], null],
    ['selection with marks.bold: "yes"', VALID.selection, ['marks', 'bold'], 'yes'],
    ['selection with marks.italic missing', VALID.selection, ['marks', 'italic'], REMOVE],
    ['selection with marks.underline: 1', VALID.selection, ['marks', 'underline'], 1],
    ['key with key: 42', VALID.key, ['key'], 42],
    ['key with shiftKey: "false"', VALID.key, ['shiftKey'], 'false'],
    ['key with ctrlKey: 0', VALID.key, ['ctrlKey'], 0],
    ['key with metaKey: null', VALID.key, ['metaKey'], null],
    ['wheel with deltaY: "120"', VALID.wheel, ['deltaY'], '120'],
    ['wheel with deltaY: null', VALID.wheel, ['deltaY'], null],
    // the optional text style, when present, must be whole and well typed
    ['selection with style: null', VALID.selectionStyled, ['style'], null],
    ['selection with style: "red"', VALID.selectionStyled, ['style'], 'red'],
    ['selection with style.color: 5', VALID.selectionStyled, ['style', 'color'], 5],
    ['selection with style.color missing', VALID.selectionStyled, ['style', 'color'], REMOVE],
    ['selection with an over-long style.color', VALID.selectionStyled, ['style', 'color'], 'x'.repeat(65)],
    ['selection with style.fontSize: "28"', VALID.selectionStyled, ['style', 'fontSize'], '28'],
    ['selection with style.fontSize missing', VALID.selectionStyled, ['style', 'fontSize'], REMOVE],
    ['selection with style.fontSize: -1', VALID.selectionStyled, ['style', 'fontSize'], -1],
  ] as Array<[string, object, string[], unknown]>)('rejects %s', (_name, base, path, value) => {
    expect(parseBridgeMessage(withField(base, path, value))).toBeNull();
  });

  // Task 6, edit-point (X14): pointId is a string or null, rect is null or four finite numbers,
  // additive is a boolean, each checked on its own. Each case first checks that its valid base
  // parses, so a rejection is about the bad field and never only about an unknown type.
  it.each([
    ['point with pointId: 3', VALID.point, ['pointId'], 3],
    ['point with pointId: {}', VALID.point, ['pointId'], {}],
    ['point with pointId: ["3"]', VALID.point, ['pointId'], ['3']],
    ['point with pointId: false', VALID.pointBackground, ['pointId'], false],
    ['point with no pointId', VALID.point, ['pointId'], REMOVE],
    ['point with additive: "true"', VALID.point, ['additive'], 'true'],
    ['point with additive: 1', VALID.pointAdditive, ['additive'], 1],
    ['point with additive: null', VALID.point, ['additive'], null],
    ['point with no additive', VALID.point, ['additive'], REMOVE],
    ['point with rect: "0,0,1,1"', VALID.point, ['rect'], '0,0,1,1'],
    ['point with rect: {x: "1"}', VALID.point, ['rect'], { x: '1' }],
    ['point with rect: []', VALID.point, ['rect'], []],
    ['point with rect.x: "88"', VALID.point, ['rect', 'x'], '88'],
    ['point with rect.width missing', VALID.point, ['rect', 'width'], REMOVE],
    ['point with rect.height: null', VALID.point, ['rect', 'height'], null],
    ['point with rect.y: Infinity', VALID.point, ['rect', 'y'], Infinity],
    ['point with rect.x: NaN', VALID.point, ['rect', 'x'], NaN],
    ['point with no rect', VALID.pointBackground, ['rect'], REMOVE],
  ] as Array<[string, object, string[], unknown]>)('rejects %s (its valid base is accepted)', (_name, base, path, value) => {
    expect(parseBridgeMessage(JSON.parse(JSON.stringify(base))), 'the valid base').toEqual(base);
    expect(parseBridgeMessage(withField(base, path, value))).toBeNull();
  });
});
