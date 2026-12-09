/**
 * In-place text editing, Task 2: the parent's parser for messages the edit bridge posts.
 *
 * The bridge runs inside the sandboxed slide frame. The slide's own scripts run in the same
 * frame and can post too (spec section 7), so the parent reads every message through
 * parseBridgeMessage. That is a strict shape check over the fourteen BridgeToParent variants.
 * A valid message comes back equal to its input, and an extra key is dropped (the result holds
 * only the variant's declared fields). Anything else comes back as null: the presentation-mode
 * `tellr:slide-key` type, the parent-to-bridge types, and any missing or ill-typed field.
 *
 * Sources: the task-2 brief (Interfaces and Step 1), PLAN-CORRECTIONS C2, supervisor rulings.
 * Ask Tellr (Task 6) adds `tellr:edit-point`: the task-6 brief (Interfaces, Step 1),
 * PLAN-CORRECTIONS C31, supervisor ruling X14.
 * Movable boxes (Task 5) adds `tellr:edit-layout-change`, `tellr:edit-marquee` and
 * `tellr:edit-measured`: the task-5 brief (Interfaces, Step 1), PLAN-CORRECTIONS C15, and the
 * Task 5 supervisor ruling L15 (bounds, fresh objects at every level, extra keys dropped at
 * every level, a styles key outside HAND_PROPERTIES rejects the message).
 */
import { describe, expect, it } from 'vitest';
import { parseBridgeMessage } from './editBridgeProtocol';

// Task 5: two Measured values as the frame reports them (handLayout.ts's Measured). Negative
// margins, offsets and translates are finite, so valid; a zero size and border are valid (>= 0).
const MEASURED_CARD = {
  pointId: '3',
  rect: { x: 88, y: 177, width: 209.203125, height: 150.78125 },
  offset: { left: 88, top: 177 },
  size: { width: 209, height: 151 },
  margin: { top: 0, right: -12.5, bottom: 8, left: 0 },
  border: { width: 1, style: 'solid' },
  position: 'static',
  inFlow: true,
  translate: [13, -3],
};
const MEASURED_SVG = {
  pointId: '12',
  rect: { x: 64, y: 122, width: 40, height: 30 },
  offset: { left: -5.5, top: 0 },
  size: { width: 0, height: 0 },
  margin: { top: 0, right: 0, bottom: 0, left: 0 },
  border: { width: 0, style: 'none' },
  position: 'absolute',
  inFlow: false,
  translate: [0, 0],
};
const CARD_RECT = { x: 188, y: 177, width: 209.203125, height: 150.78125 };

/** n layout-change items, each a valid move of a different point id. */
function moveItems(n: number) {
  return Array.from({ length: n }, (_, i) => ({
    pointId: String(i),
    rect: { x: i, y: 0, width: 10, height: 10 },
    styles: { translate: `${i}px 0px` },
  }));
}

/** n Measured values with distinct point ids. */
function measuredItems(n: number) {
  return Array.from({ length: n }, (_, i) => ({ ...MEASURED_CARD, pointId: String(i) }));
}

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
  // Task 5 (L15): a move or resize names each element, its box after the gesture and the hand
  // styles it wrote. 1..20 items; styles keys are HAND_PROPERTIES; values are strings of at most
  // 64 characters (the stage's validateHandStyles judges them), and {} is valid.
  layoutMove: {
    type: 'tellr:edit-layout-change',
    kind: 'move',
    items: [
      { pointId: '3', rect: CARD_RECT, styles: { translate: '100px 0px' } },
      { pointId: '11', rect: { x: 678.40625, y: 177, width: 209.203125, height: 150.78125 }, styles: { translate: '100px 0px' } },
    ],
  },
  layoutResize: {
    type: 'tellr:edit-layout-change',
    kind: 'resize',
    items: [
      {
        pointId: '7',
        rect: { x: 339.203125, y: 177, width: 240, height: 120 },
        styles: { width: '240px', height: '120px', flex: 'none', 'max-width': 'none' },
      },
    ],
  },
  layoutEveryProperty: {
    type: 'tellr:edit-layout-change',
    kind: 'resize',
    items: [
      {
        pointId: '0',
        rect: { x: -40, y: -12.5, width: 0, height: 0 },
        styles: {
          translate: '-1280px 720px',
          width: '1px',
          height: '720px',
          'margin-right': '-4px',
          'margin-bottom': '12px',
          flex: 'none',
          'max-width': 'none',
          'background-color': '#ff3621',
          'border-color': 'transparent',
          'border-width': '20px',
          'border-style': 'solid',
          position: 'absolute',
          left: '-1280px',
          top: '1280px',
          'z-index': '-1000',
          isolation: 'isolate',
        },
      },
    ],
  },
  layoutEmptyStyles: {
    type: 'tellr:edit-layout-change',
    kind: 'move',
    items: [{ pointId: '5', rect: { x: 0, y: 0, width: 0, height: 0 }, styles: {} }],
  },
  layoutLongestValue: {
    type: 'tellr:edit-layout-change',
    kind: 'move',
    items: [{ pointId: '5', rect: CARD_RECT, styles: { 'background-color': 'x'.repeat(64) } }],
  },
  layoutTwentyItems: { type: 'tellr:edit-layout-change', kind: 'move', items: moveItems(20) },
  // Task 5 (L15): the outermost pointables inside a rectangle, 0..200 ids.
  marquee: { type: 'tellr:edit-marquee', ids: ['3', '6', '7', '10'], additive: false },
  marqueeAdditive: { type: 'tellr:edit-marquee', ids: ['2'], additive: true },
  marqueeEmpty: { type: 'tellr:edit-marquee', ids: [], additive: false },
  marquee200: {
    type: 'tellr:edit-marquee',
    ids: Array.from({ length: 200 }, (_, i) => String(i)),
    additive: true,
  },
  // Task 5 (L15): the answer to edit-measure, 0..20 Measured and the slide root.
  measured: {
    type: 'tellr:edit-measured',
    seq: 7,
    items: [MEASURED_CARD, MEASURED_SVG],
    root: { rect: { x: 10, y: 10, width: 1260, height: 700 }, positioned: true },
  },
  measuredEmpty: {
    type: 'tellr:edit-measured',
    seq: 0,
    items: [],
    root: { rect: { x: 0, y: 0, width: 1280, height: 720 }, positioned: false },
  },
  measuredTwenty: {
    type: 'tellr:edit-measured',
    seq: 4096,
    items: measuredItems(20),
    root: { rect: { x: 0, y: 0, width: 1280, height: 720 }, positioned: true },
  },
  measuredLongestBorderStyle: {
    type: 'tellr:edit-measured',
    seq: 1,
    items: [{ ...MEASURED_CARD, border: { width: 2, style: 's'.repeat(64) } }],
    root: { rect: { x: 0, y: 0, width: 1280, height: 720 }, positioned: true },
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

  it('covers all fourteen message types', () => {
    const types = new Set(Object.values(VALID).map((m) => m.type));
    expect([...types].sort()).toEqual(
      [
        'tellr:edit-cancel',
        'tellr:edit-commit',
        'tellr:edit-end',
        'tellr:edit-held',
        'tellr:edit-dismiss',
        'tellr:edit-key',
        'tellr:edit-layout-change',
        'tellr:edit-marquee',
        'tellr:edit-measured',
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

// ── Task 5 (movable boxes): the layout messages ───────────────────────────────
//
// The brief's Step 1 (each new message valid; invalid with a non-finite number, a style key
// outside HAND_PROPERTIES, or 21 items), PLAN-CORRECTIONS C15 (extra top-level keys are dropped,
// as for every variant: the `drops an extra key` it.each above covers the new VALID entries;
// "invalid" applies inside the payload) and supervisor ruling L15 (the exact bounds and types).
// Each rejection case first checks that its valid base parses, so a rejection is about the bad
// field and never only about an unknown type (the Task 6 pattern).

const LONG = 'x'.repeat(65);

describe('parseBridgeMessage: the Task 5 layout messages (brief Step 1, C15, L15)', () => {
  it.each([
    // edit-layout-change: kind
    ['layout-change with kind: "drag"', VALID.layoutMove, ['kind'], 'drag'],
    ['layout-change with kind: "MOVE"', VALID.layoutMove, ['kind'], 'MOVE'],
    ['layout-change with kind: null', VALID.layoutMove, ['kind'], null],
    ['layout-change with no kind', VALID.layoutMove, ['kind'], REMOVE],
    // items: an array of 1..20 objects
    ['layout-change with 0 items', VALID.layoutMove, ['items'], []],
    ['layout-change with 21 items', VALID.layoutTwentyItems, ['items'], moveItems(21)],
    ['layout-change with items: "3"', VALID.layoutMove, ['items'], '3'],
    ['layout-change with items: null', VALID.layoutMove, ['items'], null],
    ['layout-change with items as an array-like object', VALID.layoutMove, ['items'], { 0: VALID.layoutMove.items[0], length: 1 }],
    ['layout-change with no items', VALID.layoutMove, ['items'], REMOVE],
    ['layout-change with a null item', VALID.layoutMove, ['items', '0'], null],
    ['layout-change with a string item', VALID.layoutMove, ['items', '1'], 'card'],
    ['layout-change with an array item', VALID.layoutMove, ['items', '0'], []],
    // an item's pointId: a string (never null here)
    ['layout-change with items[0].pointId: 3', VALID.layoutMove, ['items', '0', 'pointId'], 3],
    ['layout-change with items[0].pointId: null', VALID.layoutMove, ['items', '0', 'pointId'], null],
    ['layout-change with items[1].pointId missing', VALID.layoutMove, ['items', '1', 'pointId'], REMOVE],
    // an item's rect: required and non-null, four finite numbers
    ['layout-change with items[0].rect: null', VALID.layoutMove, ['items', '0', 'rect'], null],
    ['layout-change with items[0].rect missing', VALID.layoutMove, ['items', '0', 'rect'], REMOVE],
    ['layout-change with items[0].rect.x: NaN', VALID.layoutMove, ['items', '0', 'rect', 'x'], NaN],
    ['layout-change with items[0].rect.y: Infinity', VALID.layoutMove, ['items', '0', 'rect', 'y'], Infinity],
    ['layout-change with items[0].rect.width: -Infinity', VALID.layoutMove, ['items', '0', 'rect', 'width'], -Infinity],
    ['layout-change with items[0].rect.height: "150"', VALID.layoutMove, ['items', '0', 'rect', 'height'], '150'],
    ['layout-change with items[0].rect.height: NaN', VALID.layoutMove, ['items', '0', 'rect', 'height'], NaN],
    ['layout-change with items[1].rect.x: NaN (every item is checked)', VALID.layoutMove, ['items', '1', 'rect', 'x'], NaN],
    // an item's styles: a plain object (not an array) of HAND_PROPERTIES keys to short strings
    ['layout-change with styles: []', VALID.layoutEmptyStyles, ['items', '0', 'styles'], []],
    ['layout-change with styles: ["translate"]', VALID.layoutMove, ['items', '0', 'styles'], ['translate']],
    ['layout-change with styles: null', VALID.layoutMove, ['items', '0', 'styles'], null],
    ['layout-change with styles: "translate: 1px 0px"', VALID.layoutMove, ['items', '0', 'styles'], 'translate: 1px 0px'],
    ['layout-change with no styles', VALID.layoutMove, ['items', '0', 'styles'], REMOVE],
    ['layout-change with a style key outside HAND_PROPERTIES ("color")', VALID.layoutMove, ['items', '0', 'styles', 'color'], '#ffffff'],
    ['layout-change with a style key in the wrong case ("TRANSLATE")', VALID.layoutMove, ['items', '0', 'styles', 'TRANSLATE'], '1px 0px'],
    ['layout-change with an inherited name as a style key ("constructor")', VALID.layoutMove, ['items', '0', 'styles', 'constructor'], '1px'],
    ['layout-change with an empty style key', VALID.layoutMove, ['items', '0', 'styles', ''], '1px'],
    ['layout-change with a style key outside HAND_PROPERTIES on the second item', VALID.layoutMove, ['items', '1', 'styles', 'transform'], 'none'],
    ['layout-change with a numeric style value', VALID.layoutMove, ['items', '0', 'styles', 'translate'], 100],
    ['layout-change with a null style value', VALID.layoutMove, ['items', '0', 'styles', 'translate'], null],
    ['layout-change with a boolean style value', VALID.layoutMove, ['items', '0', 'styles', 'translate'], true],
    ['layout-change with an object style value', VALID.layoutMove, ['items', '0', 'styles', 'translate'], {}],
    ['layout-change with a 65-character style value', VALID.layoutLongestValue, ['items', '0', 'styles', 'background-color'], LONG],
    ['layout-change with a 65-character style value on the second item', VALID.layoutMove, ['items', '1', 'styles', 'translate'], LONG],

    // edit-marquee: ids an array of 0..200 strings, additive a boolean
    ['marquee with 201 ids', VALID.marquee200, ['ids'], Array.from({ length: 201 }, (_, i) => String(i))],
    ['marquee with a numeric id', VALID.marquee, ['ids'], ['3', 6]],
    ['marquee with a null id', VALID.marquee, ['ids'], [null]],
    ['marquee with ids: "3"', VALID.marquee, ['ids'], '3'],
    ['marquee with ids: null', VALID.marquee, ['ids'], null],
    ['marquee with ids as an array-like object', VALID.marquee, ['ids'], { 0: '3', length: 1 }],
    ['marquee with no ids', VALID.marquee, ['ids'], REMOVE],
    ['marquee with additive: "true"', VALID.marquee, ['additive'], 'true'],
    ['marquee with additive: 1', VALID.marqueeAdditive, ['additive'], 1],
    ['marquee with additive: null', VALID.marquee, ['additive'], null],
    ['marquee with no additive', VALID.marquee, ['additive'], REMOVE],

    // edit-measured: seq a non-negative integer
    ['measured with seq: -1', VALID.measured, ['seq'], -1],
    ['measured with seq: 1.5', VALID.measured, ['seq'], 1.5],
    ['measured with seq: "7"', VALID.measured, ['seq'], '7'],
    ['measured with seq: NaN', VALID.measured, ['seq'], NaN],
    ['measured with seq: Infinity', VALID.measured, ['seq'], Infinity],
    ['measured with seq: null', VALID.measured, ['seq'], null],
    ['measured with no seq', VALID.measured, ['seq'], REMOVE],
    // items: an array of 0..20 Measured
    ['measured with 21 items', VALID.measuredTwenty, ['items'], measuredItems(21)],
    ['measured with items: "3"', VALID.measured, ['items'], '3'],
    ['measured with items: null', VALID.measured, ['items'], null],
    ['measured with no items', VALID.measured, ['items'], REMOVE],
    ['measured with a null item', VALID.measured, ['items', '0'], null],
    ['measured with a string item', VALID.measured, ['items', '1'], 'svg'],
    // root: { rect: non-null rect, positioned: boolean }
    ['measured with root: null', VALID.measured, ['root'], null],
    ['measured with no root', VALID.measured, ['root'], REMOVE],
    ['measured with root: "body"', VALID.measured, ['root'], 'body'],
    ['measured with root: []', VALID.measured, ['root'], []],
    ['measured with root.rect: null', VALID.measured, ['root', 'rect'], null],
    ['measured with no root.rect', VALID.measured, ['root', 'rect'], REMOVE],
    ['measured with root.rect.x: NaN', VALID.measured, ['root', 'rect', 'x'], NaN],
    ['measured with root.rect.width: Infinity', VALID.measured, ['root', 'rect', 'width'], Infinity],
    ['measured with root.rect.y: -Infinity', VALID.measured, ['root', 'rect', 'y'], -Infinity],
    ['measured with root.rect.height: NaN', VALID.measured, ['root', 'rect', 'height'], NaN],
    ['measured with root.positioned: "true"', VALID.measured, ['root', 'positioned'], 'true'],
    ['measured with root.positioned: 1', VALID.measured, ['root', 'positioned'], 1],
    ['measured with root.positioned: null', VALID.measured, ['root', 'positioned'], null],
    ['measured with no root.positioned', VALID.measured, ['root', 'positioned'], REMOVE],
    // a Measured: pointId a string
    ['measured with items[0].pointId: 3', VALID.measured, ['items', '0', 'pointId'], 3],
    ['measured with items[0].pointId: null', VALID.measured, ['items', '0', 'pointId'], null],
    ['measured with items[1].pointId missing', VALID.measured, ['items', '1', 'pointId'], REMOVE],
    // rect: non-null, four finite numbers
    ['measured with items[0].rect: null', VALID.measured, ['items', '0', 'rect'], null],
    ['measured with items[0].rect missing', VALID.measured, ['items', '0', 'rect'], REMOVE],
    ['measured with items[0].rect.y: NaN', VALID.measured, ['items', '0', 'rect', 'y'], NaN],
    ['measured with items[0].rect.x: Infinity', VALID.measured, ['items', '0', 'rect', 'x'], Infinity],
    ['measured with items[0].rect.width: NaN', VALID.measured, ['items', '0', 'rect', 'width'], NaN],
    ['measured with items[1].rect.height: -Infinity', VALID.measured, ['items', '1', 'rect', 'height'], -Infinity],
    // offset: two finite numbers
    ['measured with items[0].offset: null', VALID.measured, ['items', '0', 'offset'], null],
    ['measured with items[0].offset missing', VALID.measured, ['items', '0', 'offset'], REMOVE],
    ['measured with items[0].offset.left: NaN', VALID.measured, ['items', '0', 'offset', 'left'], NaN],
    ['measured with items[0].offset.top: Infinity', VALID.measured, ['items', '0', 'offset', 'top'], Infinity],
    ['measured with items[0].offset.top: "177"', VALID.measured, ['items', '0', 'offset', 'top'], '177'],
    ['measured with items[1].offset.left missing', VALID.measured, ['items', '1', 'offset', 'left'], REMOVE],
    // size: two finite numbers >= 0
    ['measured with items[0].size: null', VALID.measured, ['items', '0', 'size'], null],
    ['measured with items[0].size.width: -1', VALID.measured, ['items', '0', 'size', 'width'], -1],
    ['measured with items[0].size.height: -0.5', VALID.measured, ['items', '0', 'size', 'height'], -0.5],
    ['measured with items[0].size.width: NaN', VALID.measured, ['items', '0', 'size', 'width'], NaN],
    ['measured with items[0].size.height: Infinity', VALID.measured, ['items', '0', 'size', 'height'], Infinity],
    ['measured with items[0].size.height missing', VALID.measured, ['items', '0', 'size', 'height'], REMOVE],
    ['measured with items[1].size.width: -1 (every item is checked)', VALID.measured, ['items', '1', 'size', 'width'], -1],
    // margin: four finite numbers (negative allowed)
    ['measured with items[0].margin: null', VALID.measured, ['items', '0', 'margin'], null],
    ['measured with items[0].margin.top: NaN', VALID.measured, ['items', '0', 'margin', 'top'], NaN],
    ['measured with items[0].margin.right: Infinity', VALID.measured, ['items', '0', 'margin', 'right'], Infinity],
    ['measured with items[0].margin.bottom: "8"', VALID.measured, ['items', '0', 'margin', 'bottom'], '8'],
    ['measured with items[0].margin.bottom: NaN', VALID.measured, ['items', '0', 'margin', 'bottom'], NaN],
    ['measured with items[0].margin.left: -Infinity', VALID.measured, ['items', '0', 'margin', 'left'], -Infinity],
    ['measured with items[0].margin.left missing', VALID.measured, ['items', '0', 'margin', 'left'], REMOVE],
    // border: width finite >= 0, style a string of at most 64 characters
    ['measured with items[0].border: null', VALID.measured, ['items', '0', 'border'], null],
    ['measured with items[0].border.width: -1', VALID.measured, ['items', '0', 'border', 'width'], -1],
    ['measured with items[0].border.width: NaN', VALID.measured, ['items', '0', 'border', 'width'], NaN],
    ['measured with items[0].border.width: Infinity', VALID.measured, ['items', '0', 'border', 'width'], Infinity],
    ['measured with items[0].border.width: "1"', VALID.measured, ['items', '0', 'border', 'width'], '1'],
    ['measured with items[0].border.style: 5', VALID.measured, ['items', '0', 'border', 'style'], 5],
    ['measured with items[0].border.style: null', VALID.measured, ['items', '0', 'border', 'style'], null],
    ['measured with a 65-character border.style', VALID.measuredLongestBorderStyle, ['items', '0', 'border', 'style'], LONG],
    ['measured with items[0].border.style missing', VALID.measured, ['items', '0', 'border', 'style'], REMOVE],
    // position: one of the five
    ['measured with position: "inherit"', VALID.measured, ['items', '0', 'position'], 'inherit'],
    ['measured with position: "STATIC"', VALID.measured, ['items', '0', 'position'], 'STATIC'],
    ['measured with position: ""', VALID.measured, ['items', '0', 'position'], ''],
    ['measured with position: 3', VALID.measured, ['items', '0', 'position'], 3],
    ['measured with position: null', VALID.measured, ['items', '0', 'position'], null],
    ['measured with no position', VALID.measured, ['items', '1', 'position'], REMOVE],
    // inFlow: a boolean
    ['measured with inFlow: "true"', VALID.measured, ['items', '0', 'inFlow'], 'true'],
    ['measured with inFlow: 1', VALID.measured, ['items', '0', 'inFlow'], 1],
    ['measured with inFlow: null', VALID.measured, ['items', '0', 'inFlow'], null],
    ['measured with no inFlow', VALID.measured, ['items', '1', 'inFlow'], REMOVE],
    // translate: an array of exactly two finite numbers
    ['measured with translate of length 1', VALID.measured, ['items', '0', 'translate'], [13]],
    ['measured with translate of length 3', VALID.measured, ['items', '0', 'translate'], [13, -3, 0]],
    ['measured with translate: []', VALID.measured, ['items', '0', 'translate'], []],
    ['measured with translate: [NaN, -3]', VALID.measured, ['items', '0', 'translate'], [NaN, -3]],
    ['measured with translate: [13, Infinity]', VALID.measured, ['items', '0', 'translate'], [13, Infinity]],
    ['measured with translate: ["13", -3]', VALID.measured, ['items', '0', 'translate'], ['13', -3]],
    ['measured with translate: "13px -3px"', VALID.measured, ['items', '0', 'translate'], '13px -3px'],
    ['measured with translate as an array-like object', VALID.measured, ['items', '0', 'translate'], { 0: 13, 1: -3, length: 2 }],
    ['measured with translate: null', VALID.measured, ['items', '0', 'translate'], null],
    ['measured with no translate', VALID.measured, ['items', '0', 'translate'], REMOVE],
    ['measured with items[1].translate: [NaN, 0] (every item is checked)', VALID.measured, ['items', '1', 'translate'], [NaN, 0]],
  ] as Array<[string, object, string[], unknown]>)('rejects %s (its valid base is accepted)', (_name, base, path, value) => {
    expect(parseBridgeMessage(JSON.parse(JSON.stringify(base))), 'the valid base').toEqual(base);
    expect(parseBridgeMessage(withField(base, path, value))).toBeNull();
  });

  it.each(['static', 'relative', 'absolute', 'fixed', 'sticky'])('accepts a Measured with position %s', (position) => {
    const input = withField(VALID.measured, ['items', '0', 'position'], position);
    expect(parseBridgeMessage(input)).toEqual(input);
  });

  it('accepts a Measured that is out of flow, and a style value of exactly 64 characters', () => {
    const outOfFlow = withField(VALID.measured, ['items', '0', 'inFlow'], false);
    expect(parseBridgeMessage(outOfFlow)).toEqual(outOfFlow);
    // The VALID table holds the 64-character style value and border style; checked here by name.
    expect(parseBridgeMessage(JSON.parse(JSON.stringify(VALID.layoutLongestValue)))).toEqual(VALID.layoutLongestValue);
    expect(parseBridgeMessage(JSON.parse(JSON.stringify(VALID.measuredLongestBorderStyle)))).toEqual(
      VALID.measuredLongestBorderStyle,
    );
  });

  it('drops extra keys inside items, rects, Measured fields and the root: each level is a fresh object (C15, L15)', () => {
    const layout = JSON.parse(JSON.stringify(VALID.layoutMove));
    layout.items[0].el = '<div onclick="x">';
    layout.items[1].rect.top = 3;
    const parsedLayout = parseBridgeMessage(layout) as unknown as typeof VALID.layoutMove;
    expect(parsedLayout).toEqual(VALID.layoutMove);
    expect(parsedLayout.items[0]).not.toHaveProperty('el');
    expect(parsedLayout.items[1].rect).not.toHaveProperty('top');

    const measured = JSON.parse(JSON.stringify(VALID.measured));
    measured.items[0].el = 'smuggled';
    measured.items[0].rect.bottom = 1;
    measured.items[0].offset.parent = 'body';
    measured.items[1].size.scroll = 9;
    measured.items[1].margin.auto = true;
    measured.items[1].border.color = 'red';
    measured.root.el = 'body';
    measured.root.rect.right = 1280;
    const parsedMeasured = parseBridgeMessage(measured) as unknown as typeof VALID.measured;
    expect(parsedMeasured).toEqual(VALID.measured);
    expect(parsedMeasured.items[0]).not.toHaveProperty('el');
    expect(parsedMeasured.items[0].rect).not.toHaveProperty('bottom');
    expect(parsedMeasured.items[0].offset).not.toHaveProperty('parent');
    expect(parsedMeasured.items[1].size).not.toHaveProperty('scroll');
    expect(parsedMeasured.items[1].margin).not.toHaveProperty('auto');
    expect(parsedMeasured.items[1].border).not.toHaveProperty('color');
    expect(parsedMeasured.root).not.toHaveProperty('el');
    expect(parsedMeasured.root.rect).not.toHaveProperty('right');
  });

  it('returns fresh arrays too: a key smuggled onto ids, items or translate is dropped (L15 "at every level")', () => {
    // Structured clone keeps an array's own non-index properties, so the frame can send them.
    const smuggle = <T extends object>(arr: T): T => Object.assign(arr, { smuggled: 'x' });
    const marquee = { type: 'tellr:edit-marquee', ids: smuggle(['3', '6']), additive: false };
    const parsedMarquee = parseBridgeMessage(marquee) as { ids: string[] } | null;
    expect(parsedMarquee).not.toBeNull();
    expect(Object.keys(parsedMarquee!.ids)).toEqual(['0', '1']);

    const layout = JSON.parse(JSON.stringify(VALID.layoutMove));
    smuggle(layout.items);
    const parsedLayout = parseBridgeMessage(layout) as { items: unknown[] } | null;
    expect(parsedLayout).not.toBeNull();
    expect(Object.keys(parsedLayout!.items)).toEqual(['0', '1']);

    const measured = JSON.parse(JSON.stringify(VALID.measured));
    smuggle(measured.items);
    smuggle(measured.items[0].translate);
    const parsedMeasured = parseBridgeMessage(measured) as { items: Array<{ translate: number[] }> } | null;
    expect(parsedMeasured).not.toBeNull();
    expect(Object.keys(parsedMeasured!.items)).toEqual(['0', '1']);
    expect(Object.keys(parsedMeasured!.items[0].translate)).toEqual(['0', '1']);
  });

  it('rejects the parent-to-bridge layout messages: they are not BridgeToParent (L15)', () => {
    expect(parseBridgeMessage({ type: 'tellr:edit-layout', enabled: true, scale: 1 })).toBeNull();
    expect(parseBridgeMessage({ type: 'tellr:edit-layout', enabled: false, scale: 0.5 })).toBeNull();
    expect(parseBridgeMessage({ type: 'tellr:edit-measure', seq: 1, ids: ['3'] })).toBeNull();
    expect(
      parseBridgeMessage({ type: 'tellr:edit-apply', items: [{ pointId: '3', style: 'translate: 1px 0px', hand: 'translate' }] }),
    ).toBeNull();
    expect(parseBridgeMessage({ type: 'tellr:edit-apply', items: [], root: { style: 'isolation: isolate' } })).toBeNull();
    expect(parseBridgeMessage({ type: 'tellr:edit-open', pointId: '3' })).toBeNull();
  });
});
