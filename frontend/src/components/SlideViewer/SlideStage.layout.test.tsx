/**
 * Movable boxes, Task 7: the stage saves, arms and nudges hand layout.
 *
 * Contract, later sources overriding earlier ones: spec §4, §6.1–§6.3, §6.6, §6.11, §8
 * (docs/superpowers/specs/2026-12-07-movable-boxes-design.md); task-7-brief.md; PLAN-CORRECTIONS
 * C19, C20, C21, C30, C32 and the Task 2, 3, 5 and 6 addenda; the Task 7 supervisor rulings G1–G18
 * (task-7-context.md). Each test names what it pins.
 *
 * Harness (as SlideStage.edit.test.tsx, whose helpers are copied here, not imported):
 *   - jsdom never loads srcdoc, so the edit bridge never runs. Every bridge message is simulated
 *     with window.dispatchEvent(new MessageEvent('message', { data, source })), `source` the stage
 *     frame's contentWindow (or another source, for the forgeries).
 *   - What the stage tells the frame is read from a spy on that contentWindow's postMessage,
 *     filtered by message type. A frame's point ids are read from the stage's own srcdoc.
 *   - Paging goes through ViewerProvider; the position chip shows the result. A frame's window is
 *     read again after paging (a new frame mounts).
 *   - getBoundingClientRect returns zeros and ResizeObserver is a no-op (src/test/setup.ts), so the
 *     scale stays 1, except where a test stubs both to change it.
 *   - Fake timers (useClock) wherever the 600 ms nudge coalescing or the 3 s hint matters.
 *   - Saves are judged on what onCommitText receives, parsed: every element's tag, attributes
 *     (order aside) and text must equal the stored slide's, except the targets, whose style text
 *     and data-tellr-hand marker are spelled out exactly (Addendum (Task 3) style-text rules).
 */
import { createRef, type Ref } from 'react';
import { act, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi, type Mock } from 'vitest';
import { SlideStage, type SlideStageHandle, type TextCommitResult } from './SlideStage';
import { ViewerProvider } from '../../contexts/ViewerContext';
import { annotateEditableUnits, EDIT_ID_ATTR, stripEditAnnotations } from '../../services/inlineEdit';
import { annotatePointables, describePoint, POINT_ID_ATTR, type PointedElement } from '../../services/pointing';
import type { Slide } from '../../types/slide';
import { deckSwatches } from '../../services/textStyle';

// ── fixtures ─────────────────────────────────────────────────────────────────

const CSS = '.slide h1 { color: rgb(1, 2, 3); }';
const EXT: string[] = [];

/**
 * The main slide. Paths: h1 0.0 (a text unit); the first card 0.1 (a box, deck inline padding;
 * its h3 0.1.0 and p 0.1.1 are units); the second card 0.2 (img 0.2.0, h3 0.2.1); the list unit
 * 0.3 with li 0.3.0–0.3.2; the logo img 0.4. Every handle the spec names is in it.
 */
const LAYOUT_0 =
  '<div class="slide">' +
  '<h1>Quarterly review</h1>' +
  '<div class="card" style="padding:12px"><h3>North</h3><p>Up 4% on slide {{slide:number}} of {{slide:count}}</p></div>' +
  '<div class="card"><img class="icon" src="{{image:abc123}}"><h3>South</h3></div>' +
  '<ul><li>One</li><li>Two</li><li>Three</li></ul>' +
  '<img class="logo" src="{{ds-asset:logo1}}">' +
  '</div>';
const HANDLES = ['{{image:abc123}}', '{{ds-asset:logo1}}', '{{slide:number}}', '{{slide:count}}'];

const HTML_1 = '<div class="slide"><h1>Title one</h1><p>Body one</p></div>';
const HTML_2 = '<div class="slide"><h1>Title two</h1><p>Body two</p></div>';

/** 24 cells, for the 20-item cap. */
const GRID =
  '<div class="slide"><div class="grid">' +
  Array.from({ length: 24 }, (_, i) => `<div class="cell">C${i}</div>`).join('') +
  '</div></div>';

/** Boxes (an image each, so no text unit) that already carry a hand translate. */
const MARKED =
  '<div class="slide">' +
  '<div class="a" style="translate: 10% 0px" data-tellr-hand="translate"><img src="a.png"></div>' +
  '<div class="b" style="translate: 1275px 0px" data-tellr-hand="translate"><img src="b.png"></div>' +
  '<div class="c" style="color:red; translate: -3px 5px" data-tellr-hand="translate"><img src="c.png"></div>' +
  '</div>';

const BASE = [
  { slide_id: 'slide-0', html: LAYOUT_0 },
  { slide_id: 'slide-1', html: HTML_1 },
  { slide_id: 'slide-2', html: HTML_2 },
];

function deck(htmlById: Record<string, string> = {}): Slide[] {
  return BASE.map((s, index) => ({
    index,
    slide_id: s.slide_id,
    html: htmlById[s.slide_id] ?? s.html,
    scripts: '',
  }));
}

/** The unit id the editing model gives the element `selector` finds in `html`. */
function unitId(html: string, selector: string): string {
  const id = parseBody(annotateEditableUnits(html).html).querySelector(selector)?.getAttribute(EDIT_ID_ATTR);
  if (id == null) throw new Error(`no unit for ${selector}`);
  return id;
}

const TITLE = unitId(LAYOUT_0, 'h1');
const LIST = unitId(LAYOUT_0, 'ul');

// ── harness ──────────────────────────────────────────────────────────────────

type CommitFn = (slideId: string, html: string) => Promise<TextCommitResult>;
type AskFn = (message: string, elements: PointedElement[]) => void;

interface StageProps {
  slides: Slide[];
  css: string;
  externalScripts: string[];
  editable?: boolean;
  onCommitText?: CommitFn;
  onActivity?: () => void;
  onAsk?: AskFn;
  /** Task 7 (G1): layout mode is canEdit && pointing && layoutTools. */
  layoutTools?: boolean;
  /** Task 8 (U3): the refused delete's message. */
  onNotice?: (message: string) => void;
  /** Task 8 (U2): the stage's SlideStageHandle. Not a stage prop: the Harness passes it as `ref`. */
  stageRef?: Ref<SlideStageHandle>;
  /** Retry could not put a failed edit back (the viewer's "couldn't be reapplied" toast). */
  onRetryConflict?: (slideId: string) => void;
}

/** The stage, with a textarea outside it standing in for the chat box. */
function Harness({ stageRef, ...props }: StageProps) {
  return (
    <div>
      <textarea aria-label="Chat input" />
      <ViewerProvider slideCount={props.slides.length}>
        <SlideStage ref={stageRef} {...props} />
      </ViewerProvider>
    </div>
  );
}

/** onCommitText whose promises the test settles one by one, in call order. */
function saves() {
  const resolvers: Array<(r: TextCommitResult) => void> = [];
  const fn = vi.fn<CommitFn>(
    () =>
      new Promise<TextCommitResult>((resolve) => {
        resolvers.push(resolve);
      }),
  );
  async function settle(call: number, result: TextCommitResult) {
    const resolve = resolvers[call];
    if (!resolve) throw new Error(`onCommitText call #${call + 1} was never made`);
    await act(async () => {
      resolve(result);
      await flush();
    });
  }
  /** The html of onCommitText call `i`, after checking it was for `slideId`. */
  function html(i: number, slideId = 'slide-0'): string {
    const call = fn.mock.calls[i];
    if (!call) throw new Error(`onCommitText call #${i + 1} was never made`);
    expect(call[0]).toBe(slideId);
    return call[1];
  }
  return { fn, settle, html };
}

/** An editable stage with onAsk and layoutTools on deck(), unless `initial` says otherwise. */
function renderLayout(initial: Partial<StageProps> = {}) {
  const commits = saves();
  const stageRef = createRef<SlideStageHandle>();
  let current: StageProps = {
    slides: deck(),
    css: CSS,
    externalScripts: EXT,
    editable: true,
    onCommitText: commits.fn,
    onAsk: vi.fn<AskFn>(),
    onActivity: vi.fn<() => void>(),
    layoutTools: true,
    onNotice: vi.fn<(message: string) => void>(),
    stageRef,
    ...initial,
  };
  const r = render(<Harness {...current} />);
  return {
    commits,
    onAsk: current.onAsk as Mock<AskFn>,
    onActivity: current.onActivity as Mock<() => void>,
    onNotice: current.onNotice as Mock<(message: string) => void>,
    /** U2: the stage's handle, or a failure naming its absence. */
    handle(): SlideStageHandle {
      if (!stageRef.current) throw new Error('the stage exposes no SlideStageHandle (its ref is null)');
      return stageRef.current;
    },
    update(patch: Partial<StageProps>) {
      current = { ...current, ...patch };
      r.rerender(<Harness {...current} />);
    },
    unmount: () => r.unmount(),
  };
}

async function flush() {
  for (let i = 0; i < 10; i++) await Promise.resolve();
}

type Source = MessageEventSource | null;
type Rect = { x: number; y: number; width: number; height: number };

async function post(data: unknown, source: Source) {
  await act(async () => {
    window.dispatchEvent(new MessageEvent('message', { data, source }));
    await flush();
  });
}

const RECT: Rect = { x: 200, y: 300, width: 100, height: 40 };
const SAVED = (html = ''): TextCommitResult => ({ status: 'saved', html });

const ready = (source: Source) => post({ type: 'tellr:edit-ready', unitCount: 5 }, source);
const start = (id: string, kind: 'text' | 'list', source: Source) =>
  post({ type: 'tellr:edit-start', id, kind }, source);
const commit = (id: string, html: string, source: Source) => post({ type: 'tellr:edit-commit', id, html }, source);
const cancel = (id: string, source: Source) => post({ type: 'tellr:edit-cancel', id }, source);
const end = (id: string, source: Source) => post({ type: 'tellr:edit-end', id }, source);

const point = (pointId: string | null, source: Source, opts: { additive?: boolean; rect?: Rect | null } = {}) =>
  post(
    {
      type: 'tellr:edit-point',
      pointId,
      rect: opts.rect !== undefined ? opts.rect : pointId === null ? null : RECT,
      additive: opts.additive ?? false,
    },
    source,
  );
const additive = (pointId: string | null, source: Source, rect?: Rect) =>
  point(pointId, source, { additive: true, rect: rect ?? (pointId === null ? null : RECT) });

type Mods = { shift?: boolean; ctrl?: boolean; meta?: boolean; alt?: boolean };
/** A key the bridge forwards (tellr:edit-key). */
const key = (k: string, source: Source, mods: Mods = {}) =>
  post(
    {
      type: 'tellr:edit-key',
      key: k,
      shiftKey: !!mods.shift,
      ctrlKey: !!mods.ctrl,
      metaKey: !!mods.meta,
      altKey: !!mods.alt,
    },
    source,
  );

type ChangeItem = { pointId: string; rect?: Rect; styles: Record<string, string> };
const change = (items: ChangeItem[], source: Source, kind: 'move' | 'resize' = 'move') =>
  post(
    {
      type: 'tellr:edit-layout-change',
      kind,
      items: items.map((i) => ({ pointId: i.pointId, rect: i.rect ?? RECT, styles: i.styles })),
    },
    source,
  );
const marquee = (ids: string[], source: Source, isAdditive = false) =>
  post({ type: 'tellr:edit-marquee', ids, additive: isAdditive }, source);

const ROOT_MEASURED = { rect: { x: 0, y: 0, width: 1280, height: 720 }, positioned: false };
function measuredItem(pointId: string, rect: Rect) {
  return {
    pointId,
    rect,
    offset: { left: rect.x, top: rect.y },
    size: { width: rect.width, height: rect.height },
    margin: { top: 0, right: 0, bottom: 0, left: 0 },
    border: { width: 0, style: 'none' },
    position: 'static',
    inFlow: true,
    translate: [0, 0],
  };
}
const measured = (seq: number, items: Array<[string, Rect]>, source: Source) =>
  post(
    {
      type: 'tellr:edit-measured',
      seq,
      items: items.map(([id, rect]) => measuredItem(id, rect)),
      root: ROOT_MEASURED,
    },
    source,
  );

const stage = () => screen.getByTestId('slide-stage');
const frame = () => screen.getByTestId('slide-stage-frame') as HTMLIFrameElement;
function frameWin(): Window {
  const w = frame().contentWindow;
  if (!w) throw new Error('stage frame has no contentWindow');
  return w;
}
const srcdoc = () => frame().getAttribute('srcdoc');
const position = () => screen.getByTestId('stage-position');
const chatInput = () => screen.getByLabelText('Chat input');
const nextSlide = () => fireEvent.click(screen.getByTestId('stage-next'));
const prevSlide = () => fireEvent.click(screen.getByTestId('stage-prev'));
const hint = () => screen.queryByTestId('stage-hint');
const askButton = () => screen.queryByTestId('ask-tellr-button');
const askInput = () => screen.queryByTestId('ask-tellr-input') as HTMLInputElement | null;

/** A full click: commands may be wired to mousedown or click, but must fire once. */
function press(el: HTMLElement) {
  fireEvent.mouseDown(el);
  fireEvent.mouseUp(el);
  fireEvent.click(el);
}

function openAsk(): HTMLInputElement {
  const button = askButton();
  if (!button) throw new Error('no Ask Tellr button on the stage');
  press(button);
  const input = askInput();
  if (!input) throw new Error('the Ask Tellr button opened no input');
  return input;
}

function ask(text: string) {
  const input = openAsk();
  fireEvent.change(input, { target: { value: text } });
  fireEvent.keyDown(askInput()!, { key: 'Enter' });
}

function parseBody(html: string): HTMLElement {
  return new DOMParser().parseFromString('<!DOCTYPE html><body>' + html, 'text/html').body;
}

/** The point id the stage's frame document gives the `index`th element `selector` finds. */
function frameId(selector: string, index = 0): string {
  const doc = new DOMParser().parseFromString(srcdoc() ?? '', 'text/html');
  const id = doc.querySelectorAll(selector)[index]?.getAttribute(POINT_ID_ATTR);
  if (id == null) throw new Error(`the stage's frame document has no ${POINT_ID_ATTR} on ${selector} [${index}]`);
  return id;
}

type PostSpy = { mock: { calls: unknown[][] } };

/** Every message of `type` the spy saw posted, in order. */
function posts(spy: PostSpy, type: string): Array<Record<string, unknown>> {
  return spy.mock.calls
    .map(([msg]) => msg as Record<string, unknown> | null)
    .filter((m): m is Record<string, unknown> => !!m && m.type === type);
}
const pointedPosts = (spy: PostSpy) => posts(spy, 'tellr:edit-pointed').map((m) => m.ids as string[]);
const applyPosts = (spy: PostSpy) => posts(spy, 'tellr:edit-apply');
const layoutPosts = (spy: PostSpy) => posts(spy, 'tellr:edit-layout');
const measurePosts = (spy: PostSpy) => posts(spy, 'tellr:edit-measure');

type ApplyItem = { pointId: string; style: string; hand: string };
/** An edit-apply's items in pointId order (the order of items is not part of the contract). */
function applyItems(msg: Record<string, unknown>): ApplyItem[] {
  return [...(msg.items as ApplyItem[])].sort((a, b) => a.pointId.localeCompare(b.pointId));
}

/**
 * Every node of a body-context parse, one line each: its child-index path, then an element's tag
 * and its attributes sorted by name (so attribute order is not compared), or a text node's text.
 */
function domLines(html: string): string[] {
  const lines: string[] = [];
  const walk = (node: Node, path: string) => {
    Array.from(node.childNodes).forEach((child, i) => {
      const at = `${path}/${i}`;
      if (child.nodeType === Node.ELEMENT_NODE) {
        const el = child as Element;
        const attrs = Array.from(el.attributes)
          .map((a) => `${a.name}=${JSON.stringify(a.value)}`)
          .sort();
        lines.push(`${at} <${el.localName}> ${attrs.join(' ')}`);
        walk(el, at);
      } else {
        lines.push(`${at} #${child.nodeType} ${JSON.stringify(child.nodeValue)}`);
      }
    });
  };
  walk(parseBody(html), '');
  return lines;
}

interface HandEdit {
  /** The target: the `i`th element `sel` finds. */
  sel: string;
  i?: number;
  /** Its whole style attribute afterwards (null: none). */
  style: string | null;
  /** Its data-tellr-hand afterwards (null: none). */
  hand: string | null;
  /** Its text afterwards, for a text commit on the same element. */
  text?: string;
}

/** `html` with each target's style and marker set as given, written by this test, not the stage. */
function withHand(html: string, edits: HandEdit[]): string {
  const body = parseBody(html);
  for (const e of edits) {
    const el = body.querySelectorAll(e.sel)[e.i ?? 0];
    if (!el) throw new Error(`no ${e.sel} [${e.i ?? 0}] in the expected slide`);
    if (e.style === null) el.removeAttribute('style');
    else el.setAttribute('style', e.style);
    if (e.hand === null) el.removeAttribute('data-tellr-hand');
    else el.setAttribute('data-tellr-hand', e.hand);
    if (e.text !== undefined) el.textContent = e.text;
  }
  return body.innerHTML;
}

/** The saved html equals `expected` node for node, and every slide handle is there byte-for-byte. */
function expectSlide(actual: string, expected: string) {
  expect(domLines(actual)).toEqual(domLines(expected));
  for (const handle of HANDLES) {
    if (expected.includes(handle)) expect(actual).toContain(handle);
  }
}

function useClock() {
  vi.useFakeTimers();
  vi.setSystemTime(new Date('2026-12-07T12:00:00Z'));
}

function advance(ms: number) {
  act(() => {
    vi.advanceTimersByTime(ms);
  });
}

afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

/** The ids of LAYOUT_0's frame document, read from the stage's srcdoc. */
function layoutIds() {
  return {
    h1: frameId('h1'),
    card: frameId('.card', 0),
    northH3: frameId('.card h3', 0),
    card2: frameId('.card', 1),
    icon: frameId('img.icon'),
    ul: frameId('ul'),
    li1: frameId('li', 0),
    li2: frameId('li', 1),
    li3: frameId('li', 2),
  };
}

const CARD = (style: string, hand: string): HandEdit => ({ sel: '.card', i: 0, style, hand });

// ── fixture sanity ───────────────────────────────────────────────────────────

describe('SlideStage hand layout: fixtures', () => {
  it('fixture sanity: the stored slides round-trip and the frame copy has the ids and paths the tests use', () => {
    for (const html of [LAYOUT_0, GRID, MARKED]) {
      expect(stripEditAnnotations(annotateEditableUnits(html).html)).toBe(html);
    }
    const frameCopy = annotatePointables(annotateEditableUnits(LAYOUT_0).html).html;
    const at = (selector: string, i = 0) =>
      parseBody(frameCopy).querySelectorAll(selector)[i]?.getAttribute(POINT_ID_ATTR) ?? '';
    expect(describePoint(frameCopy, at('.card'))).toMatchObject({ path: '0.1', tag: 'div' });
    expect(describePoint(frameCopy, at('.card h3'))).toMatchObject({ path: '0.1.0', tag: 'h3' });
    expect(describePoint(frameCopy, at('li', 1))).toMatchObject({ path: '0.3.1', tag: 'li' });
    expect(describePoint(frameCopy, at('img.icon'))).toMatchObject({ path: '0.2.0', tag: 'img' });
    // The card and the image are no text unit and sit in none; the li sits in the list unit.
    const body = parseBody(frameCopy);
    expect(body.querySelector('.card')!.closest(`[${EDIT_ID_ATTR}]`)).toBeNull();
    expect(body.querySelector('img.icon')!.closest(`[${EDIT_ID_ATTR}]`)).toBeNull();
    expect(body.querySelectorAll('li')[1].parentElement!.getAttribute(EDIT_ID_ATTR)).toBe(LIST);
    expect(body.querySelector('h1')!.getAttribute(EDIT_ID_ATTR)).toBe(TITLE);
  });
});

// ── a layout change from the frame (brief Step 1, G3, G4, G6) ─────────────────

describe('SlideStage hand layout: a layout change from the frame', () => {
  it('a layout change from the frame saves the slide once', async () => {
    useClock();
    const { commits, onActivity } = renderLayout();
    const win = frameWin();
    await ready(win);
    const { card } = layoutIds();
    await point(card, win);
    onActivity.mockClear();
    await change([{ pointId: card, styles: { translate: '13px -3px' } }], win);

    expect(commits.fn).toHaveBeenCalledTimes(1);
    expectSlide(commits.html(0), withHand(LAYOUT_0, [CARD('padding:12px; translate: 13px -3px', 'translate')]));
    // G2 / G16: an accepted layout message is the user's activity.
    expect(onActivity).toHaveBeenCalledTimes(1);
    // One save: no coalesced save follows it.
    advance(2000);
    expect(commits.fn).toHaveBeenCalledTimes(1);
  });

  it('a resize saves like a move: every posted hand style, after the deck declarations, all marked (Addendum (Task 6))', async () => {
    const { commits } = renderLayout();
    const win = frameWin();
    const { card } = layoutIds();
    await point(card, win);
    await change(
      [
        {
          pointId: card,
          styles: {
            width: '240px',
            height: '160px',
            'margin-right': '-40px',
            'margin-bottom': '-10px',
            flex: 'none',
            'max-width': 'none',
          },
        },
      ],
      win,
      'resize',
    );
    expect(commits.fn).toHaveBeenCalledTimes(1);
    expectSlide(
      commits.html(0),
      withHand(LAYOUT_0, [
        CARD(
          'padding:12px; width: 240px; height: 160px; margin-right: -40px; margin-bottom: -10px; flex: none; max-width: none',
          'width height margin-right margin-bottom flex max-width',
        ),
      ]),
    );
  });

  it('a two-item move saves both targets in one save, canonical values written (G3, G4)', async () => {
    const { commits } = renderLayout();
    const win = frameWin();
    const { card, li2 } = layoutIds();
    await point(card, win);
    await change(
      [
        { pointId: card, styles: { translate: '13.6px -2.5px' } },
        { pointId: li2, styles: { translate: '0px 24px' } },
      ],
      win,
    );
    expect(commits.fn).toHaveBeenCalledTimes(1);
    // validateHandStyles rounds with Math.round: 13.6 → 14, -2.5 → -2.
    expectSlide(
      commits.html(0),
      withHand(LAYOUT_0, [
        CARD('padding:12px; translate: 14px -2px', 'translate'),
        { sel: 'li', i: 1, style: 'translate: 0px 24px', hand: 'translate' },
      ]),
    );
  });
});

// ── forgeries (G2, G3, Review Focus 5) ───────────────────────────────────────

type Ids = ReturnType<typeof layoutIds>;

describe('SlideStage hand layout: forged or refused layout changes', () => {
  const OK = { translate: '13px -3px' };
  const cases: Array<{
    name: string;
    /** It fails G2 (not from the frame on screen): no answer, and no activity. */
    g2: boolean;
    send: (win: Window, ids: Ids) => Promise<void>;
    answer: (ids: Ids) => unknown[];
  }> = [
    {
      name: 'from another source (the parent window)',
      g2: true,
      send: (_win, ids) => change([{ pointId: ids.card, styles: OK }], window),
      answer: () => [],
    },
    {
      name: 'with no source',
      g2: true,
      send: (_win, ids) => change([{ pointId: ids.card, styles: OK }], null),
      answer: () => [],
    },
    {
      name: 'with an unknown id',
      g2: false,
      send: (win) => change([{ pointId: '999', styles: OK }], win),
      answer: () => [],
    },
    {
      name: 'with a bad value',
      g2: false,
      send: (win, ids) => change([{ pointId: ids.card, styles: { translate: '5000px 0px' } }], win),
      answer: (ids) => [
        { type: 'tellr:edit-apply', items: [{ pointId: ids.card, style: 'padding:12px', hand: '' }] },
      ],
    },
    {
      name: 'with one bad value among good ones',
      g2: false,
      send: (win, ids) =>
        change(
          [
            { pointId: ids.li2, styles: { translate: '0px 5px' } },
            { pointId: ids.card, styles: { width: '0px' } },
          ],
          win,
        ),
      answer: (ids) => [
        {
          type: 'tellr:edit-apply',
          items: [
            { pointId: ids.li2, style: '', hand: '' },
            { pointId: ids.card, style: 'padding:12px', hand: '' },
          ],
        },
      ],
    },
    {
      name: 'with one unknown id among known ones',
      g2: false,
      send: (win, ids) =>
        change(
          [
            { pointId: ids.card, styles: OK },
            { pointId: '999', styles: OK },
          ],
          win,
        ),
      answer: (ids) => [
        { type: 'tellr:edit-apply', items: [{ pointId: ids.card, style: 'padding:12px', hand: '' }] },
      ],
    },
  ];

  it.each(cases)(
    'ignores a layout change from another source, with an unknown id, or with a bad value: $name',
    async ({ g2, send, answer }) => {
      const { commits, onActivity } = renderLayout();
      const win = frameWin();
      await ready(win);
      const ids = layoutIds();
      // A set that is not armed: a click that opened text, then left it.
      await point(ids.h1, win);
      await start(TITLE, 'text', win);
      await end(TITLE, win);
      const spy = vi.spyOn(win, 'postMessage');
      onActivity.mockClear();

      await send(win, ids);
      expect(commits.fn).not.toHaveBeenCalled();
      // G3: a refusal from the frame on screen restores the known items; a G2 failure gets nothing.
      expect(applyPosts(spy)).toEqual(answer(ids));
      expect(pointedPosts(spy)).toEqual([]);
      if (g2) expect(onActivity).not.toHaveBeenCalled();
      // Not armed, and the set (h1) unchanged: an arrow pages.
      await key('ArrowRight', win);
      expect(position()).toHaveTextContent('2 / 3');

      // Control: the genuine message from the frame on screen saves.
      prevSlide();
      const back = frameWin();
      await ready(back);
      await change([{ pointId: ids.card, styles: OK }], back);
      expect(commits.fn).toHaveBeenCalledTimes(1);
      expectSlide(commits.html(0), withHand(LAYOUT_0, [CARD('padding:12px; translate: 13px -3px', 'translate')]));
    },
  );

  it('ignores a layout change at an id two elements share (Enter copied a bullet), and posts nothing', async () => {
    const { commits } = renderLayout();
    const win = frameWin();
    const [one, two, three] = [0, 1, 2].map((i) => frameId('li', i));
    await start(LIST, 'list', win);
    await commit(
      LIST,
      `<li ${POINT_ID_ATTR}="${one}">One</li><li ${POINT_ID_ATTR}="${two}">Two</li>` +
        `<li ${POINT_ID_ATTR}="${two}">Two and a half</li><li ${POINT_ID_ATTR}="${three}">Three</li>`,
      win,
    );
    await end(LIST, win);
    expect(commits.fn).toHaveBeenCalledTimes(1); // the list's text save
    await commits.settle(0, SAVED());
    const spy = vi.spyOn(win, 'postMessage');

    await change([{ pointId: two, styles: { translate: '0px 8px' } }], win);
    expect(commits.fn).toHaveBeenCalledTimes(1);
    expect(applyPosts(spy)).toEqual([]);
    expect(pointedPosts(spy)).toEqual([]);

    // Control: the bullet whose id is its own moves (now the fourth li).
    await change([{ pointId: three, styles: { translate: '0px 8px' } }], win);
    expect(commits.fn).toHaveBeenCalledTimes(2);
    const saved = parseBody(commits.html(1));
    expect(Array.from(saved.querySelectorAll('li')).map((li) => li.getAttribute('style'))).toEqual([
      null,
      null,
      null,
      'translate: 0px 8px',
    ]);
  });

  it.each([
    ['layoutTools omitted', {}],
    ['layoutTools false', { layoutTools: false }],
  ] as const)(
    'with layout mode off (%s) every layout message is ignored and arrows page; layoutTools on accepts them (G1, G2)',
    async (_label, props) => {
      const { commits, onActivity, update } = renderLayout({ layoutTools: undefined, ...props });
      const win = frameWin();
      await ready(win);
      const ids = layoutIds();
      await point(ids.card, win); // Ask Tellr's point, as today
      const spy = vi.spyOn(win, 'postMessage');
      onActivity.mockClear();

      await change([{ pointId: ids.card, styles: { translate: '13px -3px' } }], win);
      await marquee([ids.card, ids.li2], win);
      await measured(1, [[ids.card, RECT]], win);
      expect(commits.fn).not.toHaveBeenCalled();
      expect(onActivity).not.toHaveBeenCalled();
      expect(spy).not.toHaveBeenCalled();
      expect(hint()).toBeNull();
      await key('ArrowRight', win);
      expect(position()).toHaveTextContent('2 / 3');

      // Control: the same stage with layoutTools on saves the same message.
      prevSlide();
      update({ layoutTools: true });
      const back = frameWin();
      await ready(back);
      await change([{ pointId: ids.card, styles: { translate: '13px -3px' } }], back);
      expect(commits.fn).toHaveBeenCalledTimes(1);
    },
  );
});

// ── keys: arming and nudging (G8, G9, §6.6) ──────────────────────────────────

describe('SlideStage hand layout: arrows nudge an armed selection', () => {
  const CARD_RECT: Rect = { x: 300, y: 200, width: 200, height: 150 };

  it('an arrow after a drag nudges and does not page', async () => {
    useClock();
    const { commits } = renderLayout();
    const win = frameWin();
    await ready(win);
    const { card } = layoutIds();
    await point(card, win, { rect: CARD_RECT });
    await change([{ pointId: card, rect: CARD_RECT, styles: { translate: '13px -3px' } }], win);
    expect(commits.fn).toHaveBeenCalledTimes(1);
    await commits.settle(0, SAVED());

    // A burst of three: each restarts the 600 ms idle wait.
    await key('ArrowRight', win);
    advance(300);
    await key('ArrowRight', win);
    advance(300);
    await key('ArrowRight', win);
    expect(position()).toHaveTextContent('1 / 3');
    advance(599);
    expect(commits.fn).toHaveBeenCalledTimes(1);
    advance(1);
    expect(commits.fn).toHaveBeenCalledTimes(2);
    expectSlide(commits.html(1), withHand(LAYOUT_0, [CARD('padding:12px; translate: 16px -3px', 'translate')]));
    await commits.settle(1, SAVED());

    // Shift is 10 px; ⌘, Ctrl and Alt change nothing.
    await key('ArrowDown', win, { shift: true });
    await key('ArrowLeft', win, { meta: true });
    await key('ArrowLeft', win, { ctrl: true });
    await key('ArrowUp', win, { alt: true });
    await key('ArrowRight', win, { shift: true, meta: true });
    expect(position()).toHaveTextContent('1 / 3');
    advance(600);
    expect(commits.fn).toHaveBeenCalledTimes(3);
    // x: 16 - 1 - 1 + 10 = 24; y: -3 + 10 - 1 = 6
    expectSlide(commits.html(2), withHand(LAYOUT_0, [CARD('padding:12px; translate: 24px 6px', 'translate')]));
    advance(5000);
    expect(commits.fn).toHaveBeenCalledTimes(3);
  });

  it('an arrow after a click that opened text pages', async () => {
    useClock();
    const { commits } = renderLayout();
    const win = frameWin();
    await ready(win);
    const { h1, card } = layoutIds();
    await point(h1, win);
    await start(TITLE, 'text', win);
    await end(TITLE, win);
    await key('ArrowRight', win);
    expect(position()).toHaveTextContent('2 / 3');
    advance(1000);
    expect(commits.fn).not.toHaveBeenCalled();

    // Control: back on slide 1 (the set kept, still not armed), a click on a box arms.
    prevSlide();
    const back = frameWin();
    await ready(back);
    await key('ArrowRight', back);
    expect(position()).toHaveTextContent('2 / 3');
    prevSlide();
    const again = frameWin();
    await ready(again);
    await point(card, again);
    await key('ArrowRight', again);
    expect(position()).toHaveTextContent('1 / 3');
    advance(600);
    expect(commits.fn).toHaveBeenCalledTimes(1);
    expectSlide(commits.html(0), withHand(LAYOUT_0, [CARD('padding:12px; translate: 1px 0px', 'translate')]));
  });

  it('arrows page with nothing selected', async () => {
    useClock();
    const { commits } = renderLayout();
    let win = frameWin();
    await ready(win);
    await key('ArrowRight', win);
    expect(position()).toHaveTextContent('2 / 3');
    win = frameWin();
    await ready(win);
    await key('ArrowLeft', win);
    expect(position()).toHaveTextContent('1 / 3');
    win = frameWin();
    await ready(win);
    // A background press (a null point) selects nothing.
    await point(null, win);
    await key('ArrowDown', win);
    expect(position()).toHaveTextContent('2 / 3');
    advance(1000);
    expect(commits.fn).not.toHaveBeenCalled();

    // Control: on a slide with a selected box, the same arrow nudges.
    win = frameWin();
    await ready(win);
    await point(frameId('h1'), win, { rect: RECT });
    await additive(frameId('p'), win);
    await key('ArrowDown', win);
    expect(position()).toHaveTextContent('2 / 3');
    advance(600);
    expect(commits.fn).toHaveBeenCalledTimes(1);
    expect(commits.fn.mock.calls[0][0]).toBe('slide-1');
  });

  it('Escape clears and arrows page (a forwarded Escape, and Escape on the stage root)', async () => {
    renderLayout();
    let win = frameWin();
    await ready(win);
    const { card } = layoutIds();
    const spy = vi.spyOn(win, 'postMessage');
    await point(card, win);
    await key('ArrowRight', win);
    expect(position()).toHaveTextContent('1 / 3'); // armed: nudged

    await key('Escape', win);
    expect(askButton()).toBeNull();
    expect(pointedPosts(spy).at(-1)).toEqual([]);
    await key('ArrowRight', win);
    expect(position()).toHaveTextContent('2 / 3');

    // The stage-root path: select on slide 2, Escape on the root, then arrows page again.
    win = frameWin();
    await ready(win);
    await point(frameId('p'), win, { additive: true });
    await key('ArrowLeft', win);
    expect(position()).toHaveTextContent('2 / 3'); // armed: nudged
    act(() => stage().focus());
    fireEvent.keyDown(stage(), { key: 'Escape' });
    expect(askButton()).toBeNull();
    await key('ArrowLeft', win);
    expect(position()).toHaveTextContent('1 / 3');
  });

  it('PageUp, PageDown, Home and End still page with an armed selection', async () => {
    renderLayout();
    let win = frameWin();
    await ready(win);
    await point(layoutIds().card, win);
    await key('PageDown', win);
    expect(position()).toHaveTextContent('2 / 3');
    win = frameWin();
    await ready(win);
    await point(frameId('h1'), win, { additive: true });
    await key('End', win);
    expect(position()).toHaveTextContent('3 / 3');
    win = frameWin();
    await ready(win);
    await point(frameId('h1'), win, { additive: true });
    await key('Home', win);
    expect(position()).toHaveTextContent('1 / 3');
    win = frameWin();
    await ready(win);
    await key('PageDown', win);
    expect(position()).toHaveTextContent('2 / 3');
    win = frameWin();
    await ready(win);
    await key('PageUp', win);
    expect(position()).toHaveTextContent('1 / 3');
    // Control: the slide's selection is still armed, so an arrow nudges.
    win = frameWin();
    await ready(win);
    await key('ArrowRight', win);
    expect(position()).toHaveTextContent('1 / 3');
  });

  it('G9: only the outermost items move; an item inside another moves with it', async () => {
    useClock();
    const { commits } = renderLayout();
    const win = frameWin();
    const spy = vi.spyOn(win, 'postMessage');
    const { card, northH3, li2 } = layoutIds();
    // The inner h3 first, then its card, then an unrelated li.
    await point(northH3, win);
    await additive(card, win);
    await additive(li2, win);
    await key('ArrowRight', win);
    advance(600);
    expect(commits.fn).toHaveBeenCalledTimes(1);
    expectSlide(
      commits.html(0),
      withHand(LAYOUT_0, [
        CARD('padding:12px; translate: 1px 0px', 'translate'),
        { sel: 'li', i: 1, style: 'translate: 1px 0px', hand: 'translate' },
      ]),
    );
    // The frame is told about the two moved targets only.
    expect(applyPosts(spy)).toHaveLength(1);
    expect(applyItems(applyPosts(spy)[0]).map((i) => i.pointId)).toEqual([card, li2].sort((a, b) => a.localeCompare(b)));
  });

  it('G9: siblings whose paths share a prefix (0.0.1 and 0.0.10) are both outermost and both move', async () => {
    useClock();
    const { commits } = renderLayout({ slides: deck({ 'slide-0': GRID }) });
    const win = frameWin();
    await point(frameId('.cell', 1), win);
    await additive(frameId('.cell', 10), win);
    await key('ArrowRight', win);
    advance(600);
    expect(commits.fn).toHaveBeenCalledTimes(1);
    expectSlide(
      commits.html(0),
      withHand(GRID, [1, 10].map((i) => ({ sel: '.cell', i, style: 'translate: 1px 0px', hand: 'translate' }))),
    );
  });

  it('G9: the selection does not leave the slide: a partial clamp, and a clamp to zero saves nothing and does not page', async () => {
    useClock();
    const { commits } = renderLayout();
    const win = frameWin();
    const { card } = layoutIds();

    // Right edge at 1275: Shift+Right moves 5, then Right moves nothing.
    await point(card, win, { rect: { x: 1175, y: 300, width: 100, height: 40 } });
    await key('ArrowRight', win, { shift: true });
    advance(600);
    expect(commits.fn).toHaveBeenCalledTimes(1);
    expectSlide(commits.html(0), withHand(LAYOUT_0, [CARD('padding:12px; translate: 5px 0px', 'translate')]));
    await commits.settle(0, SAVED());
    await key('ArrowRight', win);
    await key('ArrowRight', win, { shift: true });
    expect(position()).toHaveTextContent('1 / 3');
    advance(2000);
    expect(commits.fn).toHaveBeenCalledTimes(1);

    // Already past the bottom (735 > 720): Down does not move it further out; Up and Left do move,
    // and Left stops at the slide's left edge.
    await point(card, win, { rect: { x: 6, y: 695, width: 100, height: 40 } });
    await key('ArrowDown', win);
    await key('ArrowUp', win);
    await key('ArrowLeft', win, { shift: true }); // limited to 6
    await key('ArrowLeft', win); // at 0: nothing
    expect(position()).toHaveTextContent('1 / 3');
    advance(600);
    expect(commits.fn).toHaveBeenCalledTimes(2);
    // x: 5 - 6 = -1; y: 0 - 1 = -1
    expectSlide(commits.html(1), withHand(LAYOUT_0, [CARD('padding:12px; translate: -1px -1px', 'translate')]));
  });

  it("G9: a stored translate that is not two integer px values refuses the nudge; the new translate stays in validateHandStyles' range", async () => {
    useClock();
    const { commits } = renderLayout({ slides: deck({ 'slide-0': MARKED }) });
    const win = frameWin();
    const BOX = { x: 100, y: 100, width: 50, height: 50 };
    const C_MOVED = { sel: '.c', style: 'color:red; translate: -2px 5px', hand: 'translate' };

    // Control: a parseable translate moves from where it is, and the deck's colour stays.
    await point(frameId('.c'), win, { rect: BOX });
    await key('ArrowRight', win);
    advance(600);
    expect(commits.fn).toHaveBeenCalledTimes(1);
    expectSlide(commits.html(0), withHand(MARKED, [C_MOVED]));
    await commits.settle(0, SAVED());

    // `10% 0px` is not two integer px values: nothing moves, nothing saves, nothing is posted, and
    // the arrow is still the stage's (every G9 condition holds), so it does not page.
    const spy = vi.spyOn(win, 'postMessage');
    await point(frameId('.a'), win, { rect: BOX });
    await key('ArrowRight', win);
    expect(position()).toHaveTextContent('1 / 3');
    advance(1000);
    expect(commits.fn).toHaveBeenCalledTimes(1);
    expect(applyPosts(spy)).toEqual([]);

    // 1275 + 10 would leave the range (±1280): it stops at 1280.
    await point(frameId('.b'), win, { rect: BOX });
    await key('ArrowRight', win, { shift: true });
    advance(600);
    expect(commits.fn).toHaveBeenCalledTimes(2);
    expectSlide(
      commits.html(1),
      withHand(MARKED, [{ sel: '.b', style: 'translate: 1280px 0px', hand: 'translate' }, C_MOVED]),
    );
  });

  it('G8: a plain point inside the open box, or at its unit, does not arm', async () => {
    useClock();
    const { commits } = renderLayout();
    let win = frameWin();
    await ready(win);
    const { h1, li2, card } = layoutIds();
    // The caret placed again in the open title.
    await point(h1, win);
    await start(TITLE, 'text', win);
    await point(h1, win);
    await cancel(TITLE, win);
    await end(TITLE, win);
    await key('ArrowRight', win);
    expect(position()).toHaveTextContent('2 / 3');

    // A click on a bullet inside the open list.
    prevSlide();
    win = frameWin();
    await ready(win);
    await point(li2, win);
    await start(LIST, 'list', win);
    await point(li2, win);
    await end(LIST, win);
    await key('ArrowRight', win);
    expect(position()).toHaveTextContent('2 / 3');
    advance(1000);
    expect(commits.fn).not.toHaveBeenCalled();

    // Control: a plain point on a box, with no box open, arms.
    prevSlide();
    win = frameWin();
    await ready(win);
    await point(card, win);
    await key('ArrowRight', win);
    expect(position()).toHaveTextContent('1 / 3');
  });

  it('G8: a plain point at text with no box open arms (a press on a selected title\'s resize handle opens no box)', async () => {
    useClock();
    const { commits } = renderLayout();
    const win = frameWin();
    await ready(win);
    const { h1, li2 } = layoutIds();
    // Addendum (Task 6): a handle press posts a plain edit-point for its element and nothing more.
    await point(h1, win);
    await key('ArrowRight', win);
    expect(position()).toHaveTextContent('1 / 3');
    advance(600);
    expect(commits.fn).toHaveBeenCalledTimes(1);
    expectSlide(commits.html(0), withHand(LAYOUT_0, [{ sel: 'h1', style: 'translate: 1px 0px', hand: 'translate' }]));
    await commits.settle(0, SAVED());
    // The same for an element inside a closed list unit.
    await point(li2, win);
    await key('ArrowDown', win);
    expect(position()).toHaveTextContent('1 / 3');
    advance(600);
    expect(commits.fn).toHaveBeenCalledTimes(2);
  });

  it('G8: a null point disarms, a null additive point changes nothing, and an additive point arms', async () => {
    useClock();
    const { commits } = renderLayout();
    let win = frameWin();
    await ready(win);
    const { h1, card } = layoutIds();

    await point(card, win);
    await additive(null, win);
    await key('ArrowRight', win);
    expect(position()).toHaveTextContent('1 / 3'); // still armed: nudged
    advance(600);
    expect(commits.fn).toHaveBeenCalledTimes(1);
    await commits.settle(0, SAVED());

    await point(null, win);
    await key('ArrowRight', win);
    expect(position()).toHaveTextContent('2 / 3');

    // An additive point arms a set a text click left unarmed, and moves both.
    prevSlide();
    win = frameWin();
    await ready(win);
    await point(h1, win);
    await start(TITLE, 'text', win);
    await end(TITLE, win);
    await additive(card, win);
    await key('ArrowLeft', win);
    expect(position()).toHaveTextContent('1 / 3');
    advance(600);
    expect(commits.fn).toHaveBeenCalledTimes(2);
    expectSlide(
      commits.html(1),
      withHand(LAYOUT_0, [
        { sel: 'h1', style: 'translate: -1px 0px', hand: 'translate' },
        CARD('padding:12px; translate: 0px 0px', 'translate'),
      ]),
    );
  });
});

// ── the selection after a layout change (G3, Addendum (Task 5)) ───────────────

describe('SlideStage hand layout: the selection after a layout change', () => {
  it("after the press's plain point shrank the set, a two-item layout change selects both, arms, and takes their rects", async () => {
    useClock();
    const { commits, onAsk } = renderLayout();
    const win = frameWin();
    const spy = vi.spyOn(win, 'postMessage');
    const { card, li2 } = layoutIds();
    await point(card, win);
    await additive(li2, win);
    // The drag's press on the card: a plain point first, which shrinks the set.
    await point(card, win);
    expect(pointedPosts(spy).at(-1)).toEqual([card]);
    await change(
      [
        { pointId: card, rect: { x: 1080, y: 100, width: 200, height: 100 }, styles: { translate: '20px 0px' } },
        { pointId: li2, rect: { x: 400, y: 400, width: 100, height: 30 }, styles: { translate: '20px 0px' } },
      ],
      win,
    );
    expect(commits.fn).toHaveBeenCalledTimes(1);
    await commits.settle(0, SAVED());
    expect(pointedPosts(spy).at(-1)).toEqual([card, li2]);

    // The rects are the message's (not the press's RECT): the card's right edge is 1280, so Right
    // moves nothing.
    await key('ArrowRight', win);
    expect(position()).toHaveTextContent('1 / 3');
    advance(1000);
    expect(commits.fn).toHaveBeenCalledTimes(1);
    await key('ArrowLeft', win);
    advance(600);
    expect(commits.fn).toHaveBeenCalledTimes(2);
    expectSlide(
      commits.html(1),
      withHand(LAYOUT_0, [
        CARD('padding:12px; translate: 19px 0px', 'translate'),
        { sel: 'li', i: 1, style: 'translate: 19px 0px', hand: 'translate' },
      ]),
    );

    ask('Line these up');
    expect(onAsk).toHaveBeenCalledTimes(1);
    expect(onAsk.mock.calls[0][1].map((e) => [e.path, e.tag])).toEqual([
      ['0.1', 'div'],
      ['0.3.1', 'li'],
    ]);
  });
});

describe('SlideStage hand layout: a layout change arms by itself (G3)', () => {
  it("dragging the open box by its grab band arms it: once the box closes, arrows nudge it", async () => {
    useClock();
    const { commits } = renderLayout();
    const win = frameWin();
    const { h1 } = layoutIds();
    await point(h1, win);
    await start(TITLE, 'text', win);
    // The press on the open box's band: a plain point inside the open box, which does not arm (G8).
    await point(h1, win);
    await change([{ pointId: h1, styles: { translate: '0px 30px' } }], win);
    expect(commits.fn).toHaveBeenCalledTimes(1);
    await commits.settle(0, SAVED());
    // Escape: the box cancels and ends.
    await cancel(TITLE, win);
    await end(TITLE, win);
    await key('ArrowUp', win);
    expect(position()).toHaveTextContent('1 / 3');
    advance(600);
    expect(commits.fn).toHaveBeenCalledTimes(2);
    expectSlide(commits.html(1), withHand(LAYOUT_0, [{ sel: 'h1', style: 'translate: 0px 29px', hand: 'translate' }]));
  });
});

// ── the marquee and measuring (G10, G12) ─────────────────────────────────────

describe('SlideStage hand layout: the selection rectangle', () => {
  const HINT = 'Select at most 20 things at once.';
  const cells = (from: number, to: number) => Array.from({ length: to - from }, (_, i) => frameId('.cell', from + i));
  const renderGrid = () => renderLayout({ slides: deck({ 'slide-0': GRID }) });

  it('21 marquee ids select nothing and show the hint', async () => {
    useClock();
    const { onAsk } = renderGrid();
    const win = frameWin();
    const spy = vi.spyOn(win, 'postMessage');
    const [c0, c1] = cells(0, 2);

    // An additive rectangle over the cap: the set (two cells) stays as it is.
    await point(c0, win);
    await additive(c1, win);
    await additive(null, win); // the rectangle's press
    spy.mockClear();
    await marquee([c1, ...cells(2, 21)], win, true); // 2 + 19 = 21
    expect(hint()).not.toBeNull();
    expect(hint()!.textContent).toBe(HINT);
    expect(stage().contains(hint())).toBe(true);
    expect(pointedPosts(spy)).toEqual([]);
    expect(measurePosts(spy)).toEqual([]);
    advance(2999);
    expect(hint()).not.toBeNull();
    advance(1);
    expect(hint()).toBeNull();
    ask('Which of these?');
    expect(onAsk.mock.calls[0][1].map((e) => e.path)).toEqual(['0.0.0', '0.0.1']);

    // A plain rectangle over the cap: its press emptied the set, and it stays empty.
    await point(null, win);
    spy.mockClear();
    await marquee(cells(0, 21), win);
    expect(hint()!.textContent).toBe(HINT);
    expect(pointedPosts(spy)).toEqual([]);
    expect(askButton()).toBeNull();
    // A second trigger restarts the 3 s.
    advance(2000);
    await marquee(cells(0, 22), win);
    advance(2999);
    expect(hint()).not.toBeNull();
    advance(1);
    expect(hint()).toBeNull();
    // Nothing selected, so arrows page.
    await key('ArrowRight', win);
    expect(position()).toHaveTextContent('2 / 3');
  });

  it('a rectangle of at most 20 selects in message order (repeats and unknown ids dropped), arms, and asks the frame to measure', async () => {
    useClock();
    const { commits } = renderGrid();
    const win = frameWin();
    const spy = vi.spyOn(win, 'postMessage');
    const [c0, c1, c2, c3] = cells(0, 4);

    // From another source: nothing.
    await point(null, win);
    await marquee([c0, c1], window);
    expect(pointedPosts(spy)).toEqual([]);
    expect(measurePosts(spy)).toEqual([]);

    await marquee([c3, c1, c3, '999', c2], win);
    expect(pointedPosts(spy).at(-1)).toEqual([c3, c1, c2]);
    const asked = measurePosts(spy);
    expect(asked).toHaveLength(1);
    expect(asked[0]).toEqual({ type: 'tellr:edit-measure', seq: expect.any(Number), ids: [c3, c1, c2] });
    expect(hint()).toBeNull();

    await key('ArrowRight', win);
    expect(position()).toHaveTextContent('1 / 3');
    advance(600);
    expect(commits.fn).toHaveBeenCalledTimes(1);
    expectSlide(
      commits.html(0),
      withHand(GRID, [3, 1, 2].map((i) => ({ sel: '.cell', i, style: 'translate: 1px 0px', hand: 'translate' }))),
    );

    // Exactly 20 is allowed.
    await point(null, win);
    await marquee(cells(0, 20), win);
    expect(pointedPosts(spy).at(-1)).toEqual(cells(0, 20));
    expect(hint()).toBeNull();
  });

  it('an additive rectangle only adds, and asks to measure only the new items', async () => {
    renderGrid();
    const win = frameWin();
    const spy = vi.spyOn(win, 'postMessage');
    const [c0, c1, c2] = cells(0, 3);
    await point(c0, win);
    await additive(c1, win);
    await additive(null, win);
    await marquee([c1, c2], win, true);
    expect(pointedPosts(spy).at(-1)).toEqual([c0, c1, c2]);
    expect(measurePosts(spy).map((m) => m.ids)).toEqual([[c2]]);
  });

  it('edit-measured counts only for the outstanding seq, from the frame it was asked of, once; it fills the rects (seen through the slide clamp)', async () => {
    useClock();
    const { commits } = renderGrid();
    const win = frameWin();
    const spy = vi.spyOn(win, 'postMessage');
    const [c0, c1, c2] = cells(0, 3);
    await point(null, win);
    await marquee([c0, c1, c2], win);
    expect(measurePosts(spy)).toHaveLength(1);
    const seq = measurePosts(spy)[0].seq as number;
    // Rects whose union's right edge is the slide's.
    const atRightEdge: Array<[string, Rect]> = [
      [c0, { x: 980, y: 100, width: 100, height: 50 }],
      [c1, { x: 1080, y: 100, width: 100, height: 50 }],
      [c2, { x: 1180, y: 100, width: 100, height: 50 }],
    ];

    await measured(seq + 1, atRightEdge, win); // wrong seq
    await measured(seq, atRightEdge, window); // wrong source
    await measured(seq, atRightEdge, null); // no source
    // The rects are still the marquee's zero rects: Right moves.
    await key('ArrowRight', win);
    advance(600);
    expect(commits.fn).toHaveBeenCalledTimes(1);
    await commits.settle(0, SAVED());

    await measured(seq, atRightEdge, win); // the answer
    await measured(seq, atRightEdge.map(([id]) => [id, { x: 10, y: 100, width: 10, height: 50 }]), win); // a second one
    await key('ArrowRight', win);
    expect(position()).toHaveTextContent('1 / 3');
    advance(1000);
    expect(commits.fn).toHaveBeenCalledTimes(1); // clamped at the right edge
    await key('ArrowLeft', win);
    advance(600);
    expect(commits.fn).toHaveBeenCalledTimes(2);
    expectSlide(
      commits.html(1),
      withHand(GRID, [0, 1, 2].map((i) => ({ sel: '.cell', i, style: 'translate: 0px 0px', hand: 'translate' }))),
    );
  });

  it('a newer measure request supersedes the older one, whose answer is then ignored', async () => {
    useClock();
    const { commits } = renderGrid();
    const win = frameWin();
    const spy = vi.spyOn(win, 'postMessage');
    const [c0, c1, c2] = cells(0, 3);
    await point(null, win);
    await marquee([c0, c1], win);
    await additive(null, win);
    await marquee([c2], win, true);
    expect(measurePosts(spy)).toHaveLength(2);
    const [first, second] = measurePosts(spy);
    expect(second.ids).toEqual([c2]);
    await measured(first.seq as number, [
      [c0, { x: 1080, y: 100, width: 100, height: 50 }],
      [c1, { x: 1180, y: 100, width: 100, height: 50 }],
    ], win);
    await key('ArrowRight', win);
    advance(600);
    expect(commits.fn).toHaveBeenCalledTimes(1); // not clamped: the old answer was ignored
  });
});

// ── what the frame is told (G5, Addenda (Task 3), (Task 5)) ───────────────────

describe('SlideStage hand layout: frame sync (edit-apply)', () => {
  it('a frame-made move of an element outside any text unit (or of a unit itself) posts no edit-apply', async () => {
    const { commits } = renderLayout();
    const win = frameWin();
    const spy = vi.spyOn(win, 'postMessage');
    const { card, h1, icon } = layoutIds();
    await change([{ pointId: card, styles: { translate: '13px -3px' } }], win);
    await change([{ pointId: h1, styles: { translate: '0px 10px' } }], win);
    await change([{ pointId: icon, styles: { translate: '5px 5px' } }], win);
    expect(commits.fn).toHaveBeenCalledTimes(3);
    expect(applyPosts(spy)).toEqual([]);
  });

  it('a frame-made move of an li inside a list unit posts edit-apply with its stored style and marker, for that item only', async () => {
    const { commits } = renderLayout();
    const win = frameWin();
    const spy = vi.spyOn(win, 'postMessage');
    const { card, li2, li3 } = layoutIds();
    await change([{ pointId: li2, styles: { translate: '0px 24px' } }], win);
    expect(commits.fn).toHaveBeenCalledTimes(1);
    expect(applyPosts(spy)).toEqual([
      { type: 'tellr:edit-apply', items: [{ pointId: li2, style: 'translate: 0px 24px', hand: 'translate' }] },
    ]);
    spy.mockClear();
    await change(
      [
        { pointId: card, styles: { translate: '1px 1px' } },
        { pointId: li3, styles: { translate: '0px 5px' } },
      ],
      win,
    );
    expect(applyPosts(spy)).toEqual([
      { type: 'tellr:edit-apply', items: [{ pointId: li3, style: 'translate: 0px 5px', hand: 'translate' }] },
    ]);
  });

  it('a nudge posts edit-apply for every moved target with its stored style and marker', async () => {
    renderLayout();
    const win = frameWin();
    const { card, li2 } = layoutIds();
    await point(card, win);
    await additive(li2, win);
    const spy = vi.spyOn(win, 'postMessage');
    await key('ArrowRight', win);
    await key('ArrowDown', win, { shift: true });
    const applied = applyPosts(spy);
    expect(applied).toHaveLength(2);
    const sorted = (items: ApplyItem[]) => [...items].sort((a, b) => a.pointId.localeCompare(b.pointId));
    expect(applyItems(applied[0])).toEqual(
      sorted([
        { pointId: card, style: 'padding:12px; translate: 1px 0px', hand: 'translate' },
        { pointId: li2, style: 'translate: 1px 0px', hand: 'translate' },
      ]),
    );
    expect(applyItems(applied[1])).toEqual(
      sorted([
        { pointId: card, style: 'padding:12px; translate: 1px 10px', hand: 'translate' },
        { pointId: li2, style: 'translate: 1px 10px', hand: 'translate' },
      ]),
    );
    expect(applied.every((m) => !('root' in m) || m.root === undefined)).toBe(true);
  });
});

// ── saves: coalescing and flushing (G6, G14) ──────────────────────────────────

describe('SlideStage hand layout: coalesced saves', () => {
  it("a 'now' save while a nudge is pending sends one save that carries both, and no later save", async () => {
    useClock();
    const { commits } = renderLayout();
    const win = frameWin();
    const { card, li2 } = layoutIds();
    await point(card, win);
    await key('ArrowRight', win);
    expect(commits.fn).not.toHaveBeenCalled();
    await point(li2, win);
    await change([{ pointId: li2, styles: { translate: '0px 24px' } }], win);
    expect(commits.fn).toHaveBeenCalledTimes(1);
    expectSlide(
      commits.html(0),
      withHand(LAYOUT_0, [
        CARD('padding:12px; translate: 1px 0px', 'translate'),
        { sel: 'li', i: 1, style: 'translate: 0px 24px', hand: 'translate' },
      ]),
    );
    advance(5000);
    expect(commits.fn).toHaveBeenCalledTimes(1);
  });

  it('a pending nudge is saved before paging (the next button, and a forwarded PageDown)', async () => {
    useClock();
    const { commits } = renderLayout();
    let win = frameWin();
    const { card } = layoutIds();
    await point(card, win);
    await key('ArrowRight', win);
    expect(commits.fn).not.toHaveBeenCalled();
    nextSlide();
    expect(position()).toHaveTextContent('2 / 3');
    expect(commits.fn).toHaveBeenCalledTimes(1);
    expectSlide(commits.html(0), withHand(LAYOUT_0, [CARD('padding:12px; translate: 1px 0px', 'translate')]));
    advance(5000);
    expect(commits.fn).toHaveBeenCalledTimes(1);
    await commits.settle(0, SAVED());

    // Back on slide 1 the selection and its arming are kept.
    prevSlide();
    win = frameWin();
    await ready(win);
    await key('ArrowRight', win);
    expect(position()).toHaveTextContent('1 / 3');
    await key('PageDown', win);
    expect(position()).toHaveTextContent('2 / 3');
    expect(commits.fn).toHaveBeenCalledTimes(2);
    expectSlide(commits.html(1), withHand(LAYOUT_0, [CARD('padding:12px; translate: 2px 0px', 'translate')]));
  });

  it('a pending nudge is saved before an Ask Tellr send', async () => {
    useClock();
    const { commits, onAsk } = renderLayout();
    const win = frameWin();
    const { card } = layoutIds();
    await point(card, win);
    await key('ArrowRight', win);
    expect(position()).toHaveTextContent('1 / 3');
    expect(commits.fn).not.toHaveBeenCalled();
    ask('Tidy this');
    expect(commits.fn).toHaveBeenCalledTimes(1);
    expect(onAsk).toHaveBeenCalledTimes(1);
    expect(commits.fn.mock.invocationCallOrder[0]).toBeLessThan(onAsk.mock.invocationCallOrder[0]);
    expectSlide(commits.html(0), withHand(LAYOUT_0, [CARD('padding:12px; translate: 1px 0px', 'translate')]));
    advance(5000);
    expect(commits.fn).toHaveBeenCalledTimes(1);
  });

  it.each([
    ['editing switched off', { editable: false }],
    ['layoutTools dropped', { layoutTools: false }],
    ['pointing dropped', { onAsk: undefined }],
  ] as const)(
    'when layout mode turns off (%s): edit-layout {enabled: false} is posted once, and a pending nudge is saved at once (G1, G6)',
    async (_label, patch) => {
      useClock();
      const { commits, update } = renderLayout();
      const win = frameWin();
      await ready(win);
      const { card } = layoutIds();
      await point(card, win);
      await key('ArrowRight', win);
      const spy = vi.spyOn(win, 'postMessage');
      update(patch);
      expect(commits.fn).toHaveBeenCalledTimes(1);
      expectSlide(commits.html(0), withHand(LAYOUT_0, [CARD('padding:12px; translate: 1px 0px', 'translate')]));
      expect(layoutPosts(spy)).toEqual([{ type: 'tellr:edit-layout', enabled: false, scale: 1 }]);
      update({});
      advance(5000);
      expect(commits.fn).toHaveBeenCalledTimes(1);
      expect(layoutPosts(spy)).toHaveLength(1);
    },
  );

  it('a pending nudge is saved on unmount', async () => {
    useClock();
    const { commits, unmount } = renderLayout();
    const win = frameWin();
    await point(layoutIds().card, win);
    await key('ArrowRight', win);
    expect(commits.fn).not.toHaveBeenCalled();
    unmount();
    expect(commits.fn).toHaveBeenCalledTimes(1);
    expectSlide(commits.html(0), withHand(LAYOUT_0, [CARD('padding:12px; translate: 1px 0px', 'translate')]));
  });

  it('a pending nudge of a record a rejected save dropped is never sent', async () => {
    useClock();
    const { commits } = renderLayout();
    const win = frameWin();
    const { card } = layoutIds();
    await point(card, win);
    await change([{ pointId: card, styles: { translate: '13px -3px' } }], win);
    await key('ArrowRight', win);
    expect(commits.fn).toHaveBeenCalledTimes(1);
    await commits.settle(0, { status: 'rejected' });
    advance(5000);
    nextSlide();
    advance(5000);
    expect(commits.fn).toHaveBeenCalledTimes(1);
  });
});

// ── the edit-layout handshake (G1) ────────────────────────────────────────────

describe('SlideStage hand layout: the edit-layout handshake', () => {
  it.each([
    ['layoutTools omitted', { layoutTools: undefined }],
    ['layoutTools false', { layoutTools: false }],
    ['no onAsk', { onAsk: undefined }],
  ] as const)('no layout mode without layoutTools (%s): no edit-layout is posted at all', async (_label, props) => {
    const { update } = renderLayout(props);
    const win = frameWin();
    const spy = vi.spyOn(win, 'postMessage');
    await ready(win);
    await ready(win);
    update({ editable: false });
    update({ editable: true });
    expect(layoutPosts(spy)).toEqual([]);

    // Control: the full gate posts layout mode on at the next edit-ready.
    update({ layoutTools: true, onAsk: vi.fn<AskFn>() });
    const now = frameWin();
    const spyNow = now === win ? spy : vi.spyOn(now, 'postMessage');
    spyNow.mockClear();
    await ready(now);
    expect(layoutPosts(spyNow)).toEqual([{ type: 'tellr:edit-layout', enabled: true, scale: 1 }]);
  });

  it('nothing is posted at mount; with layout mode never on, no edit-layout from mount on (G1)', async () => {
    // A spy on a frame's postMessage can only be set once the frame exists, after mount. So wrap
    // every frame window the stage reads through HTMLIFrameElement.contentWindow instead.
    const sent: unknown[] = [];
    const real = Object.getOwnPropertyDescriptor(HTMLIFrameElement.prototype, 'contentWindow')!;
    const wrapped = new WeakSet<Window>();
    vi.spyOn(HTMLIFrameElement.prototype, 'contentWindow', 'get').mockImplementation(function (
      this: HTMLIFrameElement,
    ) {
      const w = real.get!.call(this) as Window | null;
      if (w && !wrapped.has(w)) {
        wrapped.add(w);
        const original = w.postMessage.bind(w);
        w.postMessage = ((message: unknown, options?: unknown) => {
          sent.push(message);
          return original(message, options as string);
        }) as typeof w.postMessage;
      }
      return w;
    });
    const layoutSent = () => sent.filter((m) => (m as { type?: string } | null)?.type === 'tellr:edit-layout');

    // Layout mode never on: today's traffic, from mount on.
    const off = renderLayout({ layoutTools: undefined });
    await ready(frameWin());
    off.update({ editable: false });
    off.update({ editable: true });
    expect(layoutSent()).toEqual([]);
    off.unmount();

    // Layout mode on: still nothing until the frame says it is ready.
    sent.length = 0;
    renderLayout();
    expect(layoutSent()).toEqual([]);
    await ready(frameWin());
    expect(layoutSent()).toEqual([{ type: 'tellr:edit-layout', enabled: true, scale: 1 }]);
  });

  it('with layoutTools, edit-layout {enabled: true, scale} goes to the frame on every edit-ready from it, before the remap', async () => {
    renderLayout();
    const win = frameWin();
    const spy = vi.spyOn(win, 'postMessage');
    await ready(window);
    expect(layoutPosts(spy)).toEqual([]);
    await ready(win);
    expect(layoutPosts(spy)).toEqual([{ type: 'tellr:edit-layout', enabled: true, scale: 1 }]);
    await point(layoutIds().card, win);
    spy.mockClear();
    await ready(win);
    const types = spy.mock.calls
      .map(([m]) => (m as { type?: string }).type)
      .filter((t) => t === 'tellr:edit-layout' || t === 'tellr:edit-pointed');
    expect(types).toEqual(['tellr:edit-layout', 'tellr:edit-pointed']);
  });

  it('with layoutTools, a scale change posts edit-layout {enabled: true} with the new scale', async () => {
    const observers: Array<() => void> = [];
    vi.stubGlobal(
      'ResizeObserver',
      class {
        constructor(cb: () => void) {
          observers.push(cb);
        }
        observe() {}
        unobserve() {}
        disconnect() {}
      },
    );
    renderLayout();
    const win = frameWin();
    await ready(win);
    const spy = vi.spyOn(win, 'postMessage');
    // The fit box (inside the stage, holding the frame) is now 640x360: scale 0.5.
    vi.spyOn(Element.prototype, 'getBoundingClientRect').mockImplementation(function (this: Element) {
      const fit =
        this.closest('[data-testid="slide-stage"]') !== null &&
        !this.matches('[data-testid="slide-stage"]') &&
        this.querySelector('[data-testid="slide-stage-frame"]') !== null;
      const w = fit ? 640 : 0;
      const h = fit ? 360 : 0;
      return { x: 0, y: 0, left: 0, top: 0, width: w, height: h, right: w, bottom: h, toJSON: () => ({}) } as DOMRect;
    });
    act(() => observers.forEach((cb) => cb()));
    expect(frame().style.transform).toBe('scale(0.5)');
    expect(layoutPosts(spy)).toEqual([{ type: 'tellr:edit-layout', enabled: true, scale: 0.5 }]);
    await ready(win);
    expect(layoutPosts(spy).at(-1)).toEqual({ type: 'tellr:edit-layout', enabled: true, scale: 0.5 });
  });
});

// ── focus (G13) ───────────────────────────────────────────────────────────────

describe('SlideStage hand layout: focus after a layout press', () => {
  it('an accepted layout change, rectangle, non-text point or null point gives the stage root focus when focus was outside the stage', async () => {
    renderLayout();
    const win = frameWin();
    const { card, icon } = layoutIds();
    const steps: Array<() => Promise<void>> = [
      () => change([{ pointId: card, styles: { translate: '1px 1px' } }], win),
      () => marquee([card], win),
      () => point(icon, win),
      () => point(null, win),
    ];
    for (const step of steps) {
      act(() => chatInput().focus());
      expect(document.activeElement).toBe(chatInput());
      await step();
      expect(document.activeElement).toBe(stage());
    }
  });

  it('a point on a text unit, or inside one, leaves focus where it is', async () => {
    renderLayout();
    const win = frameWin();
    const { h1, li2, ul, card } = layoutIds();
    act(() => chatInput().focus());
    await point(h1, win);
    await point(li2, win);
    await point(ul, win);
    expect(document.activeElement).toBe(chatInput());
    // Control: a box is not text.
    await point(card, win);
    expect(document.activeElement).toBe(stage());
  });

  it('nothing moves focus while a box is open, or when focus is already on the frame or inside the stage', async () => {
    renderLayout();
    const win = frameWin();
    const { card } = layoutIds();
    await start(TITLE, 'text', win);
    act(() => chatInput().focus());
    await change([{ pointId: card, styles: { translate: '1px 1px' } }], win);
    expect(document.activeElement).toBe(chatInput());
    await end(TITLE, win);

    act(() => frame().focus());
    await point(card, win);
    expect(document.activeElement).toBe(frame());

    const button = askButton();
    expect(button).not.toBeNull();
    act(() => button!.focus());
    await change([{ pointId: card, styles: { translate: '2px 2px' } }], win);
    expect(document.activeElement).toBe(button);

    // Control: with focus outside the stage and no box open, the same change takes it.
    act(() => chatInput().focus());
    await change([{ pointId: card, styles: { translate: '3px 3px' } }], win);
    expect(document.activeElement).toBe(stage());
  });
});

// ── a box open on the record (C20) ────────────────────────────────────────────

describe('SlideStage hand layout: a box open on the same record', () => {
  it("a layout change accepted while a box is open survives that box's commit", async () => {
    const { commits } = renderLayout();
    const win = frameWin();
    const { h1, card } = layoutIds();
    await point(h1, win);
    await start(TITLE, 'text', win);
    // The open title dragged by its grab band, then a box elsewhere.
    await change([{ pointId: h1, styles: { translate: '0px 30px' } }], win);
    await change([{ pointId: card, styles: { translate: '13px -3px' } }], win);
    expect(commits.fn).toHaveBeenCalledTimes(2);
    // The box's raw innerHTML, as the bridge posts it: a pasted styled span and a script, which
    // the sanitiser drops. The frame copy keeps the raw html; the stored slide keeps the merge.
    await commit(TITLE, 'New <span style="color:red">title</span><script>steal()</script>', win);
    await end(TITLE, win);
    expect(commits.fn).toHaveBeenCalledTimes(3);
    const merged = withHand(LAYOUT_0, [
      { sel: 'h1', style: 'translate: 0px 30px', hand: 'translate', text: 'New title' },
      CARD('padding:12px; translate: 13px -3px', 'translate'),
    ]);
    expectSlide(commits.html(2), merged);

    // A later hand save starts from the stored slide, never from the frame's copy (§4, §6.11).
    await change([{ pointId: card, styles: { translate: '20px 0px' } }], win);
    expect(commits.fn).toHaveBeenCalledTimes(4);
    expectSlide(
      commits.html(3),
      withHand(LAYOUT_0, [
        { sel: 'h1', style: 'translate: 0px 30px', hand: 'translate', text: 'New title' },
        CARD('padding:12px; translate: 20px 0px', 'translate'),
      ]),
    );
    expect(commits.html(3)).not.toContain('steal()');
  });
});

// ── keys on the stage root (G11) ──────────────────────────────────────────────

describe('SlideStage hand layout: keys on the stage root', () => {
  it('an armed arrow on the stage root, or on a control inside the stage, nudges and is default-prevented', async () => {
    useClock();
    const { commits } = renderLayout();
    const win = frameWin();
    await point(layoutIds().card, win);
    act(() => stage().focus());
    expect(fireEvent.keyDown(stage(), { key: 'ArrowRight' })).toBe(false);
    const button = askButton()!;
    act(() => button.focus());
    expect(fireEvent.keyDown(button, { key: 'ArrowRight', shiftKey: true })).toBe(false);
    advance(600);
    expect(commits.fn).toHaveBeenCalledTimes(1);
    expectSlide(commits.html(0), withHand(LAYOUT_0, [CARD('padding:12px; translate: 11px 0px', 'translate')]));
  });

  it('with a box open, an armed arrow on a control inside the stage nudges nothing and is not prevented (G9)', async () => {
    useClock();
    const { commits } = renderLayout();
    const win = frameWin();
    const { card } = layoutIds();
    await start(TITLE, 'text', win);
    // Armed by a layout change made while the title's box is open.
    await change([{ pointId: card, styles: { translate: '13px -3px' } }], win);
    expect(commits.fn).toHaveBeenCalledTimes(1);
    await commits.settle(0, SAVED());
    const button = askButton()!;
    act(() => button.focus());
    expect(fireEvent.keyDown(button, { key: 'ArrowRight' })).toBe(true);
    advance(1000);
    expect(commits.fn).toHaveBeenCalledTimes(1);

    // Control: once the box ends, the same key is the stage's.
    await end(TITLE, win);
    act(() => button.focus());
    expect(fireEvent.keyDown(button, { key: 'ArrowRight' })).toBe(false);
    advance(600);
    expect(commits.fn).toHaveBeenCalledTimes(2);
    expectSlide(commits.html(1), withHand(LAYOUT_0, [CARD('padding:12px; translate: 14px -3px', 'translate')]));
  });

  it('an unarmed arrow on the stage root is not prevented and moves nothing; Escape keeps its rule and is not prevented', async () => {
    useClock();
    const { commits } = renderLayout();
    const win = frameWin();
    const { h1, card } = layoutIds();
    await point(h1, win);
    await start(TITLE, 'text', win);
    await end(TITLE, win);
    act(() => stage().focus());
    expect(fireEvent.keyDown(stage(), { key: 'ArrowRight' })).toBe(true);
    advance(1000);
    expect(commits.fn).not.toHaveBeenCalled();
    expect(fireEvent.keyDown(stage(), { key: 'Escape' })).toBe(true);
    expect(askButton()).toBeNull();

    // Control: armed, the same key is the stage's.
    await point(card, win);
    act(() => stage().focus());
    expect(fireEvent.keyDown(stage(), { key: 'ArrowRight' })).toBe(false);
  });
});

// ── the Ask Tellr input (C21, Review Focus 5) ────────────────────────────────

describe('SlideStage hand layout: keys typed in the Ask Tellr input', () => {
  it('Backspace typed in the Ask Tellr input deletes nothing and does not nudge', async () => {
    useClock();
    const { commits } = renderLayout();
    const win = frameWin();
    const spy = vi.spyOn(win, 'postMessage');
    const { card } = layoutIds();
    await point(card, win);
    const input = openAsk();
    const chipBefore = screen.getByTestId('ask-tellr-chip').textContent;
    for (const k of ['ArrowRight', 'ArrowLeft', 'ArrowDown', 'ArrowUp', 'Backspace', 'Delete']) {
      expect(fireEvent.keyDown(input, { key: k }), `${k} in the input`).toBe(true);
    }
    advance(1000);
    expect(commits.fn).not.toHaveBeenCalled();
    expect(applyPosts(spy)).toEqual([]);
    expect(position()).toHaveTextContent('1 / 3');
    expect(askInput()).toBe(input);
    expect(screen.getByTestId('ask-tellr-chip').textContent).toBe(chipBefore);
    expect(pointedPosts(spy).at(-1)).toEqual([card]);

    // Control: once the input is closed (Escape gives the stage root focus), the arrow nudges.
    fireEvent.keyDown(input, { key: 'Escape' });
    expect(document.activeElement).toBe(stage());
    expect(fireEvent.keyDown(stage(), { key: 'ArrowRight' })).toBe(false);
    advance(600);
    expect(commits.fn).toHaveBeenCalledTimes(1);
    expectSlide(commits.html(0), withHand(LAYOUT_0, [CARD('padding:12px; translate: 1px 0px', 'translate')]));

    // G9: with the input open, a forwarded arrow keeps today's meaning and nudges nothing.
    openAsk();
    await key('ArrowRight', win);
    advance(1000);
    expect(commits.fn).toHaveBeenCalledTimes(1);
    expect(position()).toHaveTextContent('2 / 3');
  });
});

// ── Round 2: rulings after the implementer's stop (G20, G13a, the G8 and G3 readings) ──
//
// G20: in layout mode every tellr:edit-pointed carries `handles: <the live slide is armed>`, and the
// stage re-posts the same ids when the slide's arming changes with its set unchanged (edit-start
// disarming a text click's set). With layout mode off it stays exactly {type, ids}.
// G13a: an accepted additive edit-point (any element, null included) moves focus like a non-text
// point: only with no box open on the live record and focus outside the stage and the frame.

/** Every tellr:edit-pointed the spy saw, whole. */
const pointedMsgs = (spy: PostSpy) => posts(spy, 'tellr:edit-pointed');
const POINTED = (ids: string[], handles: boolean) => ({ type: 'tellr:edit-pointed', ids, handles });

describe('SlideStage hand layout: resize handles follow arming (G20)', () => {
  it('in layout mode every edit-pointed carries handles equal to the slide\'s arming', async () => {
    renderLayout();
    const win = frameWin();
    await ready(win);
    const { card, h1, li2 } = layoutIds();
    const spy = vi.spyOn(win, 'postMessage');

    await point(card, win); // a box: armed
    expect(pointedMsgs(spy).at(-1)).toStrictEqual(POINTED([card], true));
    await additive(li2, win); // additive: armed
    expect(pointedMsgs(spy).at(-1)).toStrictEqual(POINTED([card, li2], true));
    await point(null, win); // the background: empty, so not armed
    expect(pointedMsgs(spy).at(-1)).toStrictEqual(POINTED([], false));
    await marquee([card], win); // a rectangle: armed
    expect(pointedMsgs(spy).at(-1)).toStrictEqual(POINTED([card], true));
    await key('Escape', win); // Escape: empty
    expect(pointedMsgs(spy).at(-1)).toStrictEqual(POINTED([], false));
    await change([{ pointId: h1, styles: { translate: '0px 10px' } }], win); // a layout change: armed
    expect(pointedMsgs(spy).at(-1)).toStrictEqual(POINTED([h1], true));
    act(() => stage().focus());
    fireEvent.keyDown(stage(), { key: 'Escape' }); // Escape on the stage root: empty
    expect(pointedMsgs(spy).at(-1)).toStrictEqual(POINTED([], false));

    const all = pointedMsgs(spy);
    expect(all.length).toBeGreaterThanOrEqual(7);
    for (const m of all) {
      expect(Object.keys(m).sort(), JSON.stringify(m)).toEqual(['handles', 'ids', 'type']);
      expect(typeof m.handles, JSON.stringify(m)).toBe('boolean');
    }
  });

  it('a text click ends with its set re-posted, same ids, handles false (edit-start disarms it)', async () => {
    renderLayout();
    const win = frameWin();
    await ready(win);
    const { h1, li2 } = layoutIds();
    const spy = vi.spyOn(win, 'postMessage');

    // The press: a plain point at the title arms it (G8), so it shows handles for the click.
    await point(h1, win);
    expect(pointedMsgs(spy).at(-1)).toStrictEqual(POINTED([h1], true));
    const beforeStart = pointedMsgs(spy).length;
    // The release opens its box: disarmed, the set unchanged, so the stage re-posts it.
    await start(TITLE, 'text', win);
    expect(pointedMsgs(spy).length).toBeGreaterThan(beforeStart);
    expect(pointedMsgs(spy).at(-1)).toStrictEqual(POINTED([h1], false));
    await end(TITLE, win);
    expect(pointedMsgs(spy).at(-1)).toStrictEqual(POINTED([h1], false));

    // The same for a bullet in a list.
    await point(li2, win);
    expect(pointedMsgs(spy).at(-1)).toStrictEqual(POINTED([li2], true));
    await start(LIST, 'list', win);
    expect(pointedMsgs(spy).at(-1)).toStrictEqual(POINTED([li2], false));
  });

  it('the arming kept per slide comes back with its set: an edit-ready re-posts it with the slide\'s handles', async () => {
    renderLayout();
    let win = frameWin();
    await ready(win);
    const { card } = layoutIds();
    await point(card, win); // armed on slide 1
    nextSlide();
    win = frameWin();
    await ready(win);
    await point(frameId('h1'), win);
    await start(unitId(HTML_1, 'h1'), 'text', win); // slide 2: a text click, disarmed
    await end(unitId(HTML_1, 'h1'), win);

    prevSlide();
    win = frameWin();
    let spy = vi.spyOn(win, 'postMessage');
    await ready(win);
    expect(pointedMsgs(spy).at(-1)).toStrictEqual(POINTED([card], true));
    nextSlide();
    win = frameWin();
    spy = vi.spyOn(win, 'postMessage');
    await ready(win);
    expect(pointedMsgs(spy).at(-1)).toStrictEqual(POINTED([frameId('h1')], false));
  });

  it('with layout mode off every edit-pointed is exactly {type, ids}; with layoutTools they carry handles', async () => {
    const { update } = renderLayout({ layoutTools: undefined });
    const win = frameWin();
    await ready(win);
    const { card, h1 } = layoutIds();
    const spy = vi.spyOn(win, 'postMessage');
    await point(card, win);
    await additive(h1, win);
    await start(TITLE, 'text', win);
    await end(TITLE, win);
    await ready(win);
    await point(null, win);
    expect(pointedMsgs(spy)).toStrictEqual([
      { type: 'tellr:edit-pointed', ids: [card] },
      { type: 'tellr:edit-pointed', ids: [card, h1] },
      { type: 'tellr:edit-pointed', ids: [card, h1] },
      { type: 'tellr:edit-pointed', ids: [] },
    ]);

    // Control: the same stage in layout mode.
    update({ layoutTools: true });
    spy.mockClear();
    await point(card, win);
    expect(pointedMsgs(spy).at(-1)).toStrictEqual(POINTED([card], true));
  });
});

describe('SlideStage hand layout: focus after an additive point (G13a)', () => {
  it('an additive point on text, inside a unit, or on nothing gives the stage root focus; with a box open it does not', async () => {
    renderLayout();
    const win = frameWin();
    await ready(win);
    const { h1, li2, card } = layoutIds();
    const steps: Array<() => Promise<void>> = [
      () => additive(h1, win), // a text unit
      () => additive(li2, win), // inside the list unit
      () => additive(null, win), // nothing
    ];
    for (const step of steps) {
      act(() => chatInput().focus());
      await step();
      expect(document.activeElement).toBe(stage());
    }

    // With a box open on the live record: an additive press commits it first, but its point
    // arrives while the box is still open, so focus stays where it is.
    await start(TITLE, 'text', win);
    act(() => chatInput().focus());
    await additive(card, win);
    await additive(null, win);
    await additive(h1, win);
    expect(document.activeElement).toBe(chatInput());
    await end(TITLE, win);

    // Focus already inside the stage, or on the frame, stays there.
    const button = askButton()!;
    act(() => button.focus());
    await additive(card, win);
    expect(document.activeElement).toBe(button);
    act(() => frame().focus());
    await additive(null, win);
    expect(document.activeElement).toBe(frame());
  });
});

describe('SlideStage hand layout: the G8 and G3 readings confirmed after the stop', () => {
  it('G8: a plain point inside the open box leaves the slide disarmed, even after an earlier arming', async () => {
    useClock();
    const { commits } = renderLayout();
    const win = frameWin();
    await ready(win);
    const { h1, card } = layoutIds();
    await start(TITLE, 'text', win);
    // Armed by a layout change while the title's box is open.
    await change([{ pointId: card, styles: { translate: '13px -3px' } }], win);
    expect(commits.fn).toHaveBeenCalledTimes(1);
    // A caret click inside the open title: the set becomes [h1], and the arming does not survive.
    await point(h1, win);
    await end(TITLE, win);
    await key('ArrowRight', win);
    expect(position()).toHaveTextContent('2 / 3');
    advance(1000);
    expect(commits.fn).toHaveBeenCalledTimes(1);
  });

  it('G3: a refusal from the frame on screen calls onActivity once (the user did drag); a G2 failure does not', async () => {
    const { commits, onActivity } = renderLayout();
    const win = frameWin();
    const { card } = layoutIds();
    await change([{ pointId: card, styles: { translate: '5000px 0px' } }], window);
    expect(onActivity).not.toHaveBeenCalled();
    await change([{ pointId: card, styles: { translate: '5000px 0px' } }], win);
    expect(onActivity).toHaveBeenCalledTimes(1);
    await change([{ pointId: '999', styles: { translate: '1px 1px' } }], win);
    expect(onActivity).toHaveBeenCalledTimes(2);
    expect(commits.fn).not.toHaveBeenCalled();
  });
});

// ═════════════════════════════════════════════════════════════════════════════
// Movable boxes, Task 8: undo, redo, add, duplicate, delete and stacking by hand.
//
// Contract, later sources overriding earlier ones: spec §4, §6.6–§6.9, §6.11; task-8-brief.md;
// PLAN-CORRECTIONS C20, C21, C22, C30, C32 and the Task 2–7 addenda (Addendum (Task 4) for the exact
// new-element, copy and spacer shapes); the Task 8 supervisor rulings U1–U19 (task-8-context.md).
// Each test names the ruling it pins.
//
// Harness additions (every Task 7 call is unchanged): renderLayout's `handle()` reads the stage's
// SlideStageHandle (U2) and `onNotice` is a spy (U3). A structural op, an undo or a redo puts a new
// frame on screen (a new iframe element, so a new window): `trackFramePosts` records what the stage
// posts to every frame window, and `frameWin()` / `frameId()` read the frame on screen at the time.
// Expected slides are written out by the tests, the changed elements' style text and markers spelled
// out exactly; saves are judged on what onCommitText receives (expectSlide).
// ═════════════════════════════════════════════════════════════════════════════

/** Runs a SlideStageHandle call inside act (it posts to the frame and renders). */
async function run(fn: () => void) {
  await act(async () => {
    fn();
    await flush();
  });
}

type MeasuredItem = ReturnType<typeof measuredItem>;
type RootAnswer = { rect: Rect; positioned: boolean };

/** One element's Measured: measuredItem's defaults (static, in flow, no margin), `over` replacing any. */
function mItem(pointId: string, rect: Rect, over: Partial<Omit<MeasuredItem, 'pointId' | 'rect'>> = {}): MeasuredItem {
  return { ...measuredItem(pointId, rect), ...over };
}

/** The frame's tellr:edit-measured answer, its items given whole. */
const answer = (seq: number, items: MeasuredItem[], source: Source, root: RootAnswer = ROOT_MEASURED) =>
  post({ type: 'tellr:edit-measured', seq, items, root }, source);

const undoKey = (source: Source) => key('z', source, { meta: true });
const redoKey = (source: Source) => key('z', source, { meta: true, shift: true });

/**
 * Records every message the stage posts to any stage frame window from now on, with that window. The
 * stage reads its frame's window through HTMLIFrameElement.contentWindow each time it posts, so each
 * window is wrapped the first time it is read (as the Task 7 "nothing is posted at mount" test does).
 */
function trackFramePosts() {
  const sent: Array<{ win: Window; msg: Record<string, unknown> }> = [];
  const real = Object.getOwnPropertyDescriptor(HTMLIFrameElement.prototype, 'contentWindow')!;
  const wrapped = new WeakSet<Window>();
  vi.spyOn(HTMLIFrameElement.prototype, 'contentWindow', 'get').mockImplementation(function (
    this: HTMLIFrameElement,
  ) {
    const w = real.get!.call(this) as Window | null;
    if (w && !wrapped.has(w)) {
      wrapped.add(w);
      const original = w.postMessage.bind(w);
      w.postMessage = ((message: unknown, options?: unknown) => {
        sent.push({ win: w, msg: message as Record<string, unknown> });
        return original(message, options as string);
      }) as typeof w.postMessage;
    }
    return w;
  });
  return {
    sent,
    /** Every message of `type` posted (to `win` only, when given), in order. */
    of(type: string, win?: Window): Array<Record<string, unknown>> {
      return sent.filter((s) => s.msg?.type === type && (win === undefined || s.win === win)).map((s) => s.msg);
    },
    clear() {
      sent.length = 0;
    },
  };
}

/** The slide the frame on screen was built with, its edit and point annotations removed. */
function shownSlide(): string {
  const doc = new DOMParser().parseFromString(srcdoc() ?? '', 'text/html');
  const root = doc.querySelector('.slide');
  if (!root) throw new Error("the stage's frame document has no .slide");
  return stripEditAnnotations(root.outerHTML);
}

/** The edit-pointed messages among `msgs` that name at least one element. */
const naming = (msgs: Array<Record<string, unknown>>) => msgs.filter((m) => (m.ids as string[]).length > 0);

/** The seq of the last tellr:edit-measure among `msgs` (it throws when there is none). */
function lastSeq(msgs: Array<Record<string, unknown>>): number {
  const m = msgs.at(-1);
  if (!m) throw new Error('the stage posted no tellr:edit-measure');
  return m.seq as number;
}

// ── fixtures (Task 8) ────────────────────────────────────────────────────────

/** LAYOUT_0's first card, as stored. */
const CARD_HTML =
  '<div class="card" style="padding:12px"><h3>North</h3><p>Up 4% on slide {{slide:number}} of {{slide:count}}</p></div>';
/** The slide root after an add on a root that is not positioned: a hand-marked position (Addendum (Task 4)). */
const ROOT_POSITIONED = '<div class="slide" style="position: relative" data-tellr-hand="position">';
/** `html` (one root element, closing last) with `child` appended as the root's last child. */
const inRoot = (html: string, child: string) => html.slice(0, -'</div>'.length) + child + '</div>';
/** LAYOUT_0 with its first card moved by a hand translate. */
const CARD_AT = (t: string) => withHand(LAYOUT_0, [CARD(`padding:12px; translate: ${t}`, 'translate')]);
const LI2_AT = (html: string, t: string) => withHand(html, [{ sel: 'li', i: 1, style: `translate: ${t}`, hand: 'translate' }]);

/** Add text box on a 1280x720 root at the origin: 400x64 centred on (640, 360) (Addendum (Task 4)). */
const NEW_TEXT =
  '<div data-tellr-hand-made="text" style="box-sizing: border-box; margin: 0px; width: 400px; height: 64px; ' +
  'position: absolute; left: 440px; top: 328px" data-tellr-hand="width height position left top">Text</div>';
/** Add box with no deck card class: 320x200, a white fill and a 1 px hairline in the fallback line colour. */
const NEW_BOX_STYLE =
  'box-sizing: border-box; margin: 0px; width: 320px; height: 200px; background-color: #ffffff; ' +
  'border-color: #e5e7eb; border-width: 1px; border-style: solid; position: absolute; left: 480px; top: 260px';
const NEW_BOX_HAND = 'width height background-color border-color border-width border-style position left top';
const NEW_BOX = `<div data-tellr-hand-made="box" style="${NEW_BOX_STYLE}" data-tellr-hand="${NEW_BOX_HAND}"></div>`;

/** A deck whose CSS names a card class and a body class (deckLook). */
const CARD_CSS = `${CSS} .deck-card { border-radius: 8px; } .deck-body { font-size: 18px; }`;
/** A positioned root whose padding box starts at (40, 20). */
const OFFSET_ROOT: RootAnswer = { rect: { x: 40, y: 20, width: 1200, height: 680 }, positioned: true };

/** Charts: `.chart-a`'s script is guarded (a stored lookup tested by `if`), `.chart-b`'s is not. */
const CHARTS =
  '<div class="slide">' +
  '<h2>Charts</h2>' +
  '<div class="chart-a"><canvas id="guarded"></canvas></div>' +
  '<div class="chart-b"><canvas id="bare"></canvas></div>' +
  '</div>';
const CHART_SCRIPTS =
  "// Canvas: guarded\nconst g = document.getElementById('guarded');\nif (g) {\n  new Chart(g, {});\n}\n" +
  "// Canvas: bare\nnew Chart(document.getElementById('bare').getContext('2d'), {});\n";
function chartDeck(): Slide[] {
  return deck({ 'slide-0': CHARTS }).map((s) => (s.slide_id === 'slide-0' ? { ...s, scripts: CHART_SCRIPTS } : s));
}

/** A slide with no `.slide`: its root is <body> (U10). */
const LOOSE = '<div class="wrap"><h1>Loose title</h1><div class="panel"><img src="p.png"></div></div>';

/** An AI turn's version of slide 0 (spec §6.9). */
const AI_SLIDE =
  '<div class="slide"><h1>Quarterly review, rewritten</h1>' +
  '<div class="card" style="padding:12px"><h3>North</h3><p>Up 9% on slide {{slide:number}}</p></div></div>';

const REFUSED_CHART = "This chart can't be deleted by hand. Ask Tellr to remove it.";
const BOX_RECT: Rect = { x: 300, y: 200, width: 200, height: 150 };

// ── undo and redo (brief Step 1, U5, U7, U18, C22) ────────────────────────────

describe('SlideStage hand layout: undo and redo', () => {
  it('undo restores the previous slide and redo re-applies it', async () => {
    useClock();
    const { commits } = renderLayout();
    const win = frameWin();
    await ready(win);
    const { card, li2 } = layoutIds();
    const A = CARD_AT('13px -3px');
    const AB = LI2_AT(A, '0px 24px');
    await change([{ pointId: card, styles: { translate: '13px -3px' } }], win);
    await commits.settle(0, SAVED());
    await change([{ pointId: li2, styles: { translate: '0px 24px' } }], win);
    await commits.settle(1, SAVED());
    expect(commits.fn).toHaveBeenCalledTimes(2);

    // ⌘Z: the last hand edit goes, saved through onCommitText; a new frame shows the slide before it.
    const before = frame();
    await undoKey(win);
    expect(commits.fn).toHaveBeenCalledTimes(3);
    expectSlide(commits.html(2), A);
    expect(frame()).not.toBe(before);
    expectSlide(shownSlide(), A);

    // ⌘Z again: back to the deck's slide. Then nothing is older, and ⌘Z sends nothing.
    await undoKey(frameWin());
    expect(commits.fn).toHaveBeenCalledTimes(4);
    expectSlide(commits.html(3), LAYOUT_0);
    expectSlide(shownSlide(), LAYOUT_0);
    await undoKey(frameWin());
    expect(commits.fn).toHaveBeenCalledTimes(4);

    // ⌘⇧Z re-applies them in order, then nothing.
    await redoKey(frameWin());
    expect(commits.fn).toHaveBeenCalledTimes(5);
    expectSlide(commits.html(4), A);
    await redoKey(frameWin());
    expect(commits.fn).toHaveBeenCalledTimes(6);
    expectSlide(commits.html(5), AB);
    expectSlide(shownSlide(), AB);
    await redoKey(frameWin());
    expect(commits.fn).toHaveBeenCalledTimes(6);

    // Undo and redo push nothing: ⌘Z undoes the li move again (not the redo).
    await undoKey(frameWin());
    expect(commits.fn).toHaveBeenCalledTimes(7);
    expectSlide(commits.html(6), A);
    advance(5000);
    expect(commits.fn).toHaveBeenCalledTimes(7);
    expect(position()).toHaveTextContent('1 / 3');
  });

  it('Ctrl+Z, Ctrl+Y and Ctrl+⇧Z undo and redo; on the stage root ⌘Z and ⌘⇧Z do too and are default-prevented, even with nothing left; Alt is not undo (U7)', async () => {
    const { commits } = renderLayout();
    const win = frameWin();
    await ready(win);
    const A = CARD_AT('13px -3px');
    await change([{ pointId: layoutIds().card, styles: { translate: '13px -3px' } }], win);
    expect(commits.fn).toHaveBeenCalledTimes(1);

    await key('z', frameWin(), { ctrl: true });
    expectSlide(commits.html(1), LAYOUT_0);
    await key('y', frameWin(), { ctrl: true });
    expectSlide(commits.html(2), A);
    await key('z', frameWin(), { ctrl: true });
    expectSlide(commits.html(3), LAYOUT_0);
    await key('Z', frameWin(), { ctrl: true, shift: true });
    expectSlide(commits.html(4), A);
    expect(commits.fn).toHaveBeenCalledTimes(5);
    // Alt held: not undo.
    await key('z', frameWin(), { meta: true, alt: true });
    await key('z', frameWin(), { ctrl: true, alt: true });
    expect(commits.fn).toHaveBeenCalledTimes(5);

    act(() => stage().focus());
    expect(fireEvent.keyDown(stage(), { key: 'z', metaKey: true })).toBe(false);
    expect(commits.fn).toHaveBeenCalledTimes(6);
    expectSlide(commits.html(5), LAYOUT_0);
    act(() => stage().focus());
    expect(fireEvent.keyDown(stage(), { key: 'Z', metaKey: true, shiftKey: true })).toBe(false);
    expect(commits.fn).toHaveBeenCalledTimes(7);
    expectSlide(commits.html(6), A);
    act(() => stage().focus());
    expect(fireEvent.keyDown(stage(), { key: 'z', metaKey: true, altKey: true })).toBe(true);
    expect(fireEvent.keyDown(stage(), { key: 'z', metaKey: true })).toBe(false);
    expect(commits.fn).toHaveBeenCalledTimes(8);
    expectSlide(commits.html(7), LAYOUT_0);
    // Nothing left to undo: still the stage's key, so prevented, and nothing is sent.
    act(() => stage().focus());
    expect(fireEvent.keyDown(stage(), { key: 'z', metaKey: true })).toBe(false);
    expect(commits.fn).toHaveBeenCalledTimes(8);
  });

  it('a nudge burst is one undo step (U5)', async () => {
    useClock();
    const { commits } = renderLayout();
    const win = frameWin();
    await ready(win);
    await point(layoutIds().card, win, { rect: BOX_RECT });
    await key('ArrowRight', win);
    advance(200);
    await key('ArrowRight', win);
    advance(200);
    await key('ArrowRight', win);
    advance(600);
    expect(commits.fn).toHaveBeenCalledTimes(1);
    expectSlide(commits.html(0), CARD_AT('3px 0px'));

    await undoKey(win);
    expect(commits.fn).toHaveBeenCalledTimes(2);
    expectSlide(commits.html(1), LAYOUT_0);
    await undoKey(frameWin());
    expect(commits.fn).toHaveBeenCalledTimes(2);
  });

  it('undo sends a pending nudge first, then reverts it, while the earlier save is still in flight (C22, U7)', async () => {
    useClock();
    const { commits } = renderLayout();
    const win = frameWin();
    await ready(win);
    const { card } = layoutIds();
    await point(card, win, { rect: BOX_RECT });
    await change([{ pointId: card, rect: BOX_RECT, styles: { translate: '13px -3px' } }], win);
    expect(commits.fn).toHaveBeenCalledTimes(1); // left unsettled: the stored slide lags
    await key('ArrowRight', win);
    await key('ArrowRight', win);
    expect(commits.fn).toHaveBeenCalledTimes(1);

    await undoKey(win);
    expect(commits.fn).toHaveBeenCalledTimes(3);
    expectSlide(commits.html(1), CARD_AT('15px -3px'));
    expectSlide(commits.html(2), CARD_AT('13px -3px'));
    advance(5000);
    expect(commits.fn).toHaveBeenCalledTimes(3);

    // The drag's own step is still there.
    await undoKey(frameWin());
    expect(commits.fn).toHaveBeenCalledTimes(4);
    expectSlide(commits.html(3), LAYOUT_0);
  });

  it('a new hand save after an undo clears redo (U5)', async () => {
    const { commits } = renderLayout();
    const win = frameWin();
    await ready(win);
    await change([{ pointId: layoutIds().card, styles: { translate: '13px -3px' } }], win);
    await undoKey(win);
    expect(commits.fn).toHaveBeenCalledTimes(2);
    expectSlide(commits.html(1), LAYOUT_0);

    const now = frameWin();
    await ready(now);
    await change([{ pointId: frameId('li', 1), styles: { translate: '0px 24px' } }], now);
    expect(commits.fn).toHaveBeenCalledTimes(3);
    expectSlide(commits.html(2), LI2_AT(LAYOUT_0, '0px 24px'));
    await redoKey(now);
    expect(commits.fn).toHaveBeenCalledTimes(3);

    await undoKey(now);
    expect(commits.fn).toHaveBeenCalledTimes(4);
    expectSlide(commits.html(3), LAYOUT_0);
  });

  it('a committed text edit is undone and redone (U18)', async () => {
    const { commits } = renderLayout();
    const win = frameWin();
    await ready(win);
    const TYPED = withHand(LAYOUT_0, [{ sel: 'h1', style: null, hand: null, text: 'New title' }]);
    await point(layoutIds().h1, win);
    await start(TITLE, 'text', win);
    await commit(TITLE, 'New title', win);
    await end(TITLE, win);
    expect(commits.fn).toHaveBeenCalledTimes(1);
    expectSlide(commits.html(0), TYPED);

    await undoKey(win);
    expect(commits.fn).toHaveBeenCalledTimes(2);
    expectSlide(commits.html(1), LAYOUT_0);
    expectSlide(shownSlide(), LAYOUT_0);
    await redoKey(frameWin());
    expect(commits.fn).toHaveBeenCalledTimes(3);
    expectSlide(commits.html(2), TYPED);
    expectSlide(shownSlide(), TYPED);
  });

  it("a box commit that carries a pending nudge is one undo step; the nudge's own later save adds none (U5)", async () => {
    useClock();
    const { commits } = renderLayout();
    const win = frameWin();
    await ready(win);
    const { card, h1 } = layoutIds();
    const BOTH = withHand(LAYOUT_0, [
      { sel: 'h1', style: null, hand: null, text: 'New title' },
      CARD('padding:12px; translate: 1px 0px', 'translate'),
    ]);
    await point(card, win, { rect: BOX_RECT });
    await key('ArrowRight', win);
    await point(h1, win);
    await start(TITLE, 'text', win);
    await commit(TITLE, 'New title', win);
    await end(TITLE, win);
    expect(commits.fn).toHaveBeenCalledTimes(1);
    expectSlide(commits.html(0), BOTH);
    advance(600);
    expect(commits.fn).toHaveBeenCalledTimes(2);
    expectSlide(commits.html(1), BOTH);

    await undoKey(win);
    expect(commits.fn).toHaveBeenCalledTimes(3);
    expectSlide(commits.html(2), LAYOUT_0);
    await undoKey(frameWin());
    expect(commits.fn).toHaveBeenCalledTimes(3);
  });

  it('history is per slide (spec §6.9)', async () => {
    const { commits } = renderLayout();
    let win = frameWin();
    await ready(win);
    await change([{ pointId: layoutIds().card, styles: { translate: '13px -3px' } }], win);
    expect(commits.fn).toHaveBeenCalledTimes(1);

    nextSlide();
    win = frameWin();
    await ready(win);
    await change([{ pointId: frameId('h1'), styles: { translate: '0px 5px' } }], win);
    expect(commits.fn).toHaveBeenCalledTimes(2);
    await undoKey(win);
    expect(commits.fn).toHaveBeenCalledTimes(3);
    expectSlide(commits.html(2, 'slide-1'), HTML_1);
    await undoKey(frameWin());
    expect(commits.fn).toHaveBeenCalledTimes(3);

    prevSlide();
    win = frameWin();
    await ready(win);
    await undoKey(win);
    expect(commits.fn).toHaveBeenCalledTimes(4);
    expectSlide(commits.html(3, 'slide-0'), LAYOUT_0);
  });

  it('⌘Z sends nothing with a box open or the Ask Tellr input open, and is then not prevented on the stage root (U7)', async () => {
    const { commits } = renderLayout();
    const win = frameWin();
    await ready(win);
    const A = CARD_AT('13px -3px');
    await change([{ pointId: layoutIds().card, styles: { translate: '13px -3px' } }], win);
    expect(commits.fn).toHaveBeenCalledTimes(1);

    // A box open: ⌘Z is the box's own (the bridge never forwards it); the stage does nothing with it.
    await start(TITLE, 'text', win);
    act(() => stage().focus());
    expect(fireEvent.keyDown(stage(), { key: 'z', metaKey: true })).toBe(true);
    await undoKey(win);
    expect(commits.fn).toHaveBeenCalledTimes(1);
    await end(TITLE, win);
    await undoKey(win);
    expect(commits.fn).toHaveBeenCalledTimes(2);
    expectSlide(commits.html(1), LAYOUT_0);
    await redoKey(frameWin());
    expect(commits.fn).toHaveBeenCalledTimes(3);
    expectSlide(commits.html(2), A);

    // The Ask Tellr input open (the set and its arming are kept through undo and redo).
    const now = frameWin();
    await ready(now);
    const input = openAsk();
    expect(fireEvent.keyDown(input, { key: 'z', metaKey: true })).toBe(true);
    await undoKey(now);
    // A key reaching the stage root while the input stays open (focusing the root would close it).
    expect(fireEvent.keyDown(stage(), { key: 'z', metaKey: true })).toBe(true);
    expect(askInput()).toBe(input);
    expect(commits.fn).toHaveBeenCalledTimes(3);

    // Control: with the input closed, the same key undoes.
    fireEvent.keyDown(askInput()!, { key: 'Escape' });
    expect(askInput()).toBeNull();
    expect(fireEvent.keyDown(stage(), { key: 'z', metaKey: true })).toBe(false);
    expect(commits.fn).toHaveBeenCalledTimes(4);
    expectSlide(commits.html(3), LAYOUT_0);
  });

  it("with layout mode off nothing is an undo step and ⌘Z means nothing new; a save made then still moves the slide's base (U5, U7)", async () => {
    const { commits, update } = renderLayout({ layoutTools: false });
    const win = frameWin();
    await ready(win);
    const TYPED = withHand(LAYOUT_0, [{ sel: 'h1', style: null, hand: null, text: 'New title' }]);
    await start(TITLE, 'text', win);
    await commit(TITLE, 'New title', win);
    await end(TITLE, win);
    expect(commits.fn).toHaveBeenCalledTimes(1);
    await undoKey(win);
    act(() => stage().focus());
    expect(fireEvent.keyDown(stage(), { key: 'z', metaKey: true })).toBe(true);
    expect(commits.fn).toHaveBeenCalledTimes(1);

    update({ layoutTools: true });
    await ready(frameWin());
    // The text commit made with layout mode off is no undo step.
    await undoKey(frameWin());
    expect(commits.fn).toHaveBeenCalledTimes(1);
    // A hand edit now: its undo goes back to the slide with the typed title, not the deck's.
    await change([{ pointId: layoutIds().card, styles: { translate: '13px -3px' } }], frameWin());
    expect(commits.fn).toHaveBeenCalledTimes(2);
    await undoKey(frameWin());
    expect(commits.fn).toHaveBeenCalledTimes(3);
    expectSlide(commits.html(2), TYPED);

    // Layout mode off again: ⌘⇧Z means nothing.
    update({ layoutTools: false });
    await redoKey(frameWin());
    act(() => stage().focus());
    expect(fireEvent.keyDown(stage(), { key: 'Z', metaKey: true, shiftKey: true })).toBe(true);
    expect(commits.fn).toHaveBeenCalledTimes(3);
  });

  it('undo keeps the set and its arming (remapped by path and tag); undoing an add empties it (U7)', async () => {
    useClock();
    const tracker = trackFramePosts();
    const { commits, handle } = renderLayout();
    const win = frameWin();
    await ready(win);
    const { card } = layoutIds();
    await point(card, win, { rect: BOX_RECT });
    await change([{ pointId: card, rect: BOX_RECT, styles: { translate: '13px -3px' } }], win);
    await undoKey(win);
    expect(commits.fn).toHaveBeenCalledTimes(2);
    let now = frameWin();
    await ready(now);
    expect(tracker.of('tellr:edit-pointed', now).at(-1)).toEqual({ type: 'tellr:edit-pointed', ids: [card], handles: true });
    await key('ArrowRight', now);
    expect(position()).toHaveTextContent('1 / 3');
    advance(600);
    expect(commits.fn).toHaveBeenCalledTimes(3);
    expectSlide(commits.html(2), CARD_AT('1px 0px'));

    // Add a box (it becomes the set), then undo the add: the box is gone, so the set empties.
    await run(() => handle().add('box'));
    await answer(lastSeq(tracker.of('tellr:edit-measure', now)), [], now);
    expect(commits.fn).toHaveBeenCalledTimes(4);
    now = frameWin();
    await ready(now);
    expect(naming(tracker.of('tellr:edit-pointed', now))).toHaveLength(1);
    await undoKey(now);
    expect(commits.fn).toHaveBeenCalledTimes(5);
    expectSlide(commits.html(4), CARD_AT('1px 0px'));
    now = frameWin();
    await ready(now);
    expect(tracker.of('tellr:edit-pointed', now).at(-1)).toEqual({ type: 'tellr:edit-pointed', ids: [], handles: false });
    expect(askButton()).toBeNull();
    await key('ArrowRight', now);
    expect(position()).toHaveTextContent('2 / 3');
  });
});

// ── when a slide's history clears (brief Step 1, U6, Review Focus 4) ───────────

describe("SlideStage hand layout: a slide's history clears", () => {
  it("clears a slide's history when the AI changes it", async () => {
    const { commits, update } = renderLayout();
    const win = frameWin();
    await ready(win);
    await change([{ pointId: layoutIds().card, styles: { translate: '13px -3px' } }], win);
    await commits.settle(0, SAVED());

    update({ slides: deck({ 'slide-0': AI_SLIDE }) });
    expectSlide(shownSlide(), AI_SLIDE);
    const now = frameWin();
    await ready(now);
    await undoKey(now);
    await redoKey(now);
    act(() => stage().focus());
    // Still the stage's key (layout mode, no box, no input), with nothing to undo.
    expect(fireEvent.keyDown(stage(), { key: 'z', metaKey: true })).toBe(false);
    expect(commits.fn).toHaveBeenCalledTimes(1);
    expectSlide(shownSlide(), AI_SLIDE);
  });

  it("the history the AI's change cleared does not come back when the deck shows the stage's earlier slide again (a version rollback) (U6)", async () => {
    const { commits, update } = renderLayout();
    const win = frameWin();
    await ready(win);
    const A = CARD_AT('13px -3px');
    await change([{ pointId: layoutIds().card, styles: { translate: '13px -3px' } }], win);
    await commits.settle(0, SAVED());
    update({ slides: deck({ 'slide-0': AI_SLIDE }) });
    update({ slides: deck({ 'slide-0': A }) });
    expectSlide(shownSlide(), A);
    const now = frameWin();
    await ready(now);
    await undoKey(now);
    expect(commits.fn).toHaveBeenCalledTimes(1);

    // Control: a hand edit on the slide as the deck now shows it is undone to that slide.
    await change([{ pointId: frameId('li', 1), styles: { translate: '0px 24px' } }], now);
    expect(commits.fn).toHaveBeenCalledTimes(2);
    await undoKey(now);
    expect(commits.fn).toHaveBeenCalledTimes(3);
    expectSlide(commits.html(2), A);
  });

  it("after the AI's change, undo goes back only to the AI's slide, never to the stage's older one (U5, U6)", async () => {
    const { commits, update } = renderLayout();
    const win = frameWin();
    await ready(win);
    await change([{ pointId: layoutIds().card, styles: { translate: '13px -3px' } }], win);
    await commits.settle(0, SAVED());
    update({ slides: deck({ 'slide-0': AI_SLIDE }) });
    const now = frameWin();
    await ready(now);
    await change([{ pointId: frameId('.card'), styles: { translate: '5px 5px' } }], now);
    expect(commits.fn).toHaveBeenCalledTimes(2);
    expectSlide(commits.html(1), withHand(AI_SLIDE, [CARD('padding:12px; translate: 5px 5px', 'translate')]));

    await undoKey(now);
    expect(commits.fn).toHaveBeenCalledTimes(3);
    expectSlide(commits.html(2), AI_SLIDE);
    await undoKey(frameWin());
    expect(commits.fn).toHaveBeenCalledTimes(3);
  });

  it("a rejected save clears the slide's history (U6, spec §6.11)", async () => {
    const { commits, update } = renderLayout();
    const win = frameWin();
    await ready(win);
    const A = CARD_AT('13px -3px');
    await change([{ pointId: layoutIds().card, styles: { translate: '13px -3px' } }], win);
    await commits.settle(0, { status: 'rejected' });
    // The deck as refreshed: another tab had stored the same slide.
    update({ slides: deck({ 'slide-0': A }) });
    expectSlide(shownSlide(), A);
    let now = frameWin();
    await ready(now);
    await undoKey(now);
    expect(commits.fn).toHaveBeenCalledTimes(1);

    // Control: a hand edit from here is undone to that slide.
    await change([{ pointId: frameId('li', 1), styles: { translate: '0px 24px' } }], now);
    expect(commits.fn).toHaveBeenCalledTimes(2);
    await undoKey(now);
    expect(commits.fn).toHaveBeenCalledTimes(3);
    expectSlide(commits.html(2), A);
    now = frameWin();
    expectSlide(shownSlide(), A);
  });

  it("the stage's own save coming back in the deck keeps the history and does not reload the frame, after a rebuild too (U6, U9)", async () => {
    const tracker = trackFramePosts();
    const { commits, update } = renderLayout();
    const win = frameWin();
    await ready(win);
    const A = CARD_AT('13px -3px');
    await change([{ pointId: layoutIds().card, styles: { translate: '13px -3px' } }], win);
    const shown = frame();
    const doc = srcdoc();
    update({ slides: deck({ 'slide-0': A }) }); // while the save is in flight
    expect(frame()).toBe(shown);
    expect(srcdoc()).toBe(doc);
    await commits.settle(0, SAVED());
    update({ slides: deck({ 'slide-0': A }) }); // a later refresh
    expect(frame()).toBe(shown);
    await undoKey(win);
    expect(commits.fn).toHaveBeenCalledTimes(2);
    expectSlide(commits.html(1), LAYOUT_0);

    // A duplicate rebuilds the frame; its own save coming back keeps that frame and the history.
    let now = frameWin();
    await ready(now);
    await point(frameId('.card'), now, { rect: BOX_RECT });
    await key('d', now, { meta: true });
    await answer(lastSeq(tracker.of('tellr:edit-measure', now)), [mItem(frameId('.card'), BOX_RECT)], now);
    expect(commits.fn).toHaveBeenCalledTimes(3);
    const duplicated = commits.html(2);
    const rebuilt = frame();
    const rebuiltDoc = srcdoc();
    update({ slides: deck({ 'slide-0': duplicated }) });
    expect(frame()).toBe(rebuilt);
    expect(srcdoc()).toBe(rebuiltDoc);
    await commits.settle(2, SAVED());
    update({ slides: deck({ 'slide-0': duplicated }) });
    expect(frame()).toBe(rebuilt);
    now = frameWin();
    await ready(now);
    await undoKey(now);
    expect(commits.fn).toHaveBeenCalledTimes(4);
    expectSlide(commits.html(3), LAYOUT_0);
  });
});

// ── delete (brief Step 1, U8, U9, U10, Addendum (Task 4) spacers) ─────────────

describe('SlideStage hand layout: delete', () => {
  /** The first card's spacer for a footprint 200x150 with margins 0 8 4 0 (Addendum (Task 4)). */
  const CARD_SPACER =
    '<div class="card" data-tellr-hand-made="spacer" aria-hidden="true" style="visibility: hidden; ' +
    'box-sizing: border-box; margin: 0px 8px 4px 0px; width: 200px; height: 150px; flex: none" ' +
    'data-tellr-hand="width height flex"></div>';
  const CARD_DELETED = LAYOUT_0.replace(CARD_HTML, CARD_SPACER);

  it('delete saves a spacer and keeps the selection empty', async () => {
    const tracker = trackFramePosts();
    const { commits } = renderLayout();
    const win = frameWin();
    await ready(win);
    const { card } = layoutIds();
    await point(card, win, { rect: BOX_RECT });
    tracker.clear();

    await key('Delete', win);
    const asked = tracker.of('tellr:edit-measure', win);
    expect(asked).toEqual([{ type: 'tellr:edit-measure', seq: expect.any(Number), ids: [card] }]);
    expect(commits.fn).not.toHaveBeenCalled();
    const before = frame();
    await answer(
      asked[0].seq as number,
      [mItem(card, BOX_RECT, { size: { width: 200, height: 150 }, margin: { top: 0, right: 8, bottom: 4, left: 0 } })],
      win,
    );
    expect(commits.fn).toHaveBeenCalledTimes(1);
    expectSlide(commits.html(0), CARD_DELETED);

    // The set empties at once: the Ask Tellr control goes.
    expect(askButton()).toBeNull();
    // A new frame shows the slide; the spacer in it is not pointable, and its edit-ready selects nothing.
    expect(frame()).not.toBe(before);
    expectSlide(shownSlide(), CARD_DELETED);
    const spacer = new DOMParser()
      .parseFromString(srcdoc() ?? '', 'text/html')
      .querySelector('[data-tellr-hand-made="spacer"]');
    expect(spacer).not.toBeNull();
    expect(spacer!.hasAttribute(POINT_ID_ATTR)).toBe(false);
    const now = frameWin();
    await ready(now);
    expect(naming(tracker.of('tellr:edit-pointed', now))).toEqual([]);
    expect(askButton()).toBeNull();
    // Nothing is armed: an arrow pages.
    await key('ArrowRight', now);
    expect(position()).toHaveTextContent('2 / 3');

    // Backspace on the stage root deletes too, and is default-prevented.
    prevSlide();
    const back = frameWin();
    await ready(back);
    const card2 = frameId('.card:not([data-tellr-hand-made])');
    await point(card2, back, { rect: BOX_RECT });
    act(() => stage().focus());
    expect(fireEvent.keyDown(stage(), { key: 'Backspace' })).toBe(false);
    const asked2 = tracker.of('tellr:edit-measure', back);
    expect(asked2.at(-1)).toEqual({ type: 'tellr:edit-measure', seq: expect.any(Number), ids: [card2] });
    await answer(lastSeq(asked2), [mItem(card2, BOX_RECT, { size: { width: 150, height: 100 } })], back);
    expect(commits.fn).toHaveBeenCalledTimes(2);
    expectSlide(
      commits.html(1),
      CARD_DELETED.replace(
        '<div class="card"><img class="icon" src="{{image:abc123}}"><h3>South</h3></div>',
        '<div class="card" data-tellr-hand-made="spacer" aria-hidden="true" style="visibility: hidden; ' +
          'box-sizing: border-box; margin: 0px 0px 0px 0px; width: 150px; height: 100px; flex: none" ' +
          'data-tellr-hand="width height flex"></div>',
      ),
    );
  });

  it('an out-of-flow target is removed with no spacer (Addendum (Task 4))', async () => {
    const tracker = trackFramePosts();
    const { commits } = renderLayout();
    const win = frameWin();
    await ready(win);
    const logo = frameId('img.logo');
    await point(logo, win, { rect: RECT });
    await key('Backspace', win);
    await answer(
      lastSeq(tracker.of('tellr:edit-measure', win)),
      [mItem(logo, RECT, { position: 'absolute', inFlow: false })],
      win,
    );
    expect(commits.fn).toHaveBeenCalledTimes(1);
    expectSlide(commits.html(0), LAYOUT_0.replace('<img class="logo" src="{{ds-asset:logo1}}">', ''));
  });

  it('unarmed, or with nothing selected, Delete and Backspace measure nothing, save nothing and are not prevented (U8)', async () => {
    const { commits } = renderLayout();
    const win = frameWin();
    await ready(win);
    const { h1, card } = layoutIds();
    const spy = vi.spyOn(win, 'postMessage');
    // A text click's set: pointed for Ask Tellr, not armed.
    await point(h1, win);
    await start(TITLE, 'text', win);
    await end(TITLE, win);
    await key('Delete', win);
    await key('Backspace', win);
    act(() => stage().focus());
    expect(fireEvent.keyDown(stage(), { key: 'Delete' })).toBe(true);
    expect(fireEvent.keyDown(stage(), { key: 'Backspace' })).toBe(true);
    // Nothing selected.
    await key('Escape', win);
    await key('Delete', win);
    act(() => stage().focus());
    expect(fireEvent.keyDown(stage(), { key: 'Delete' })).toBe(true);
    expect(measurePosts(spy)).toEqual([]);
    expect(commits.fn).not.toHaveBeenCalled();
    expect(position()).toHaveTextContent('1 / 3');

    // Control: armed, the same key asks the frame to measure the set.
    await point(card, win);
    await key('Delete', win);
    expect(measurePosts(spy).map((m) => m.ids)).toEqual([[card]]);
  });

  it('an unguarded chart delete is refused with the toast', async () => {
    useClock();
    const tracker = trackFramePosts();
    const { commits, onNotice } = renderLayout({ slides: chartDeck() });
    const win = frameWin();
    await ready(win);
    const bare = frameId('.chart-b');
    const CHART_RECT: Rect = { x: 640, y: 200, width: 400, height: 300 };
    await point(bare, win, { rect: CHART_RECT });
    tracker.clear();
    await key('Delete', win);
    const before = frame();
    await answer(lastSeq(tracker.of('tellr:edit-measure', win)), [mItem(bare, CHART_RECT)], win);
    expect(onNotice).toHaveBeenCalledTimes(1);
    expect(onNotice).toHaveBeenCalledWith(REFUSED_CHART);
    expect(commits.fn).not.toHaveBeenCalled();
    expect(frame()).toBe(before);
    // The set and its arming are kept: still pointed, and an arrow nudges the chart.
    expect(tracker.of('tellr:edit-pointed', win)).toEqual([]);
    expect(askButton()).not.toBeNull();
    await key('ArrowRight', win);
    expect(position()).toHaveTextContent('1 / 3');
    advance(600);
    expect(commits.fn).toHaveBeenCalledTimes(1);
    const MOVED = withHand(CHARTS, [{ sel: '.chart-b', style: 'translate: 1px 0px', hand: 'translate' }]);
    expectSlide(commits.html(0), MOVED);

    // A guarded chart's delete goes through: its spacer saves (the script is not part of a save).
    const guarded = frameId('.chart-a');
    await point(guarded, win, { rect: CHART_RECT });
    await key('Delete', win);
    await answer(
      lastSeq(tracker.of('tellr:edit-measure', win)),
      [mItem(guarded, CHART_RECT, { size: { width: 400, height: 300 } })],
      win,
    );
    expect(onNotice).toHaveBeenCalledTimes(1);
    expect(commits.fn).toHaveBeenCalledTimes(2);
    expectSlide(
      commits.html(1),
      MOVED.replace(
        '<div class="chart-a"><canvas id="guarded"></canvas></div>',
        '<div class="chart-a" data-tellr-hand-made="spacer" aria-hidden="true" style="visibility: hidden; ' +
          'box-sizing: border-box; margin: 0px 0px 0px 0px; width: 400px; height: 300px; flex: none" ' +
          'data-tellr-hand="width height flex"></div>',
      ),
    );
  });
});

// ── duplicate (brief Step 1, U8–U11, Addendum (Task 4) copies) ────────────────

describe('SlideStage hand layout: duplicate', () => {
  /** A copy of the first card measured at offset (300, 200), size 200x150 and translate `t`, moved 16 px. */
  const cardCopy = (left: number, top: number, extra = '', hand = 'width height position left top') =>
    '<div class="card" style="padding:12px; box-sizing: border-box; margin: 0px; width: 200px; height: 150px; ' +
    `position: absolute; left: ${left}px; top: ${top}px${extra}" data-tellr-hand-made="copy" data-tellr-hand="${hand}">` +
    '<h3>North</h3><p>Up 4% on slide {{slide:number}} of {{slide:count}}</p></div>';

  it('duplicate appends a copy and selects it', async () => {
    useClock();
    const tracker = trackFramePosts();
    const { commits } = renderLayout();
    const win = frameWin();
    await ready(win);
    const { card } = layoutIds();
    // 16 px to the right, the copy's right edge is the slide's.
    const NEAR_EDGE: Rect = { x: 1064, y: 200, width: 200, height: 150 };
    await point(card, win, { rect: NEAR_EDGE });
    tracker.clear();

    await key('d', win, { meta: true });
    const asked = tracker.of('tellr:edit-measure', win);
    expect(asked).toEqual([{ type: 'tellr:edit-measure', seq: expect.any(Number), ids: [card] }]);
    const before = frame();
    await answer(
      asked[0].seq as number,
      [mItem(card, NEAR_EDGE, { offset: { left: 300, top: 200 }, size: { width: 200, height: 150 }, translate: [5, -3] })],
      win,
    );
    expect(commits.fn).toHaveBeenCalledTimes(1);
    // The copy is the last child of its original's parent: offset + translate + 16.
    expectSlide(commits.html(0), inRoot(LAYOUT_0, cardCopy(321, 213)));
    // The set empties at once (U9): the Ask Tellr control goes until the new frame is ready.
    expect(askButton()).toBeNull();

    // The new frame's first edit-ready selects the copy, armed (handles on).
    expect(frame()).not.toBe(before);
    const now = frameWin();
    const copyId = frameId('[data-tellr-hand-made="copy"]');
    expect(naming(tracker.of('tellr:edit-pointed', now))).toEqual([]);
    await ready(now);
    expect(naming(tracker.of('tellr:edit-pointed', now))).toEqual([
      { type: 'tellr:edit-pointed', ids: [copyId], handles: true },
    ]);
    expect(askButton()).not.toBeNull();
    // Its rect is the original's moved by (16, 16): at the slide's right edge, Right moves nothing.
    await key('ArrowRight', now);
    expect(position()).toHaveTextContent('1 / 3');
    advance(1000);
    expect(commits.fn).toHaveBeenCalledTimes(1);
    await key('ArrowLeft', now);
    advance(600);
    expect(commits.fn).toHaveBeenCalledTimes(2);
    expectSlide(
      commits.html(1),
      inRoot(LAYOUT_0, cardCopy(321, 213, '; translate: -1px 0px', 'translate width height position left top')),
    );
  });

  it('one copy per outermost item, in set order, each the last child of its parent and selected with its original\'s rect (U9, U11)', async () => {
    useClock();
    const tracker = trackFramePosts();
    const { commits } = renderLayout();
    const win = frameWin();
    await ready(win);
    const { northH3, card, li2 } = layoutIds();
    const H3_RECT: Rect = { x: 100, y: 100, width: 100, height: 30 };
    const CARD_R: Rect = { x: 300, y: 200, width: 200, height: 150 };
    // The li's copy (16 px right) ends at the slide's right edge.
    const LI_RECT: Rect = { x: 964, y: 400, width: 300, height: 30 };
    await point(northH3, win, { rect: H3_RECT });
    await additive(card, win, CARD_R);
    await additive(li2, win, LI_RECT);
    tracker.clear();
    await key('d', win, { ctrl: true });
    const asked = tracker.of('tellr:edit-measure', win);
    expect(asked.map((m) => m.ids)).toEqual([[northH3, card, li2]]);
    await answer(
      lastSeq(asked),
      [
        mItem(northH3, H3_RECT),
        mItem(card, CARD_R, { offset: { left: 300, top: 200 }, size: { width: 200, height: 150 } }),
        mItem(li2, LI_RECT, { offset: { left: 20, top: 40 }, size: { width: 300, height: 30 } }),
      ],
      win,
    );
    expect(commits.fn).toHaveBeenCalledTimes(1);
    const LI_COPY = (extra = '', hand = 'width height position left top') =>
      '<li style="box-sizing: border-box; margin: 0px; width: 300px; height: 30px; position: absolute; ' +
      `left: 36px; top: 56px${extra}" data-tellr-hand-made="copy" data-tellr-hand="${hand}">Two</li>`;
    const withCopies = (cardExtra = '', liExtra = '', hand?: string) =>
      inRoot(
        LAYOUT_0.replace('<li>Three</li></ul>', `<li>Three</li>${LI_COPY(liExtra, hand)}</ul>`),
        cardCopy(316, 216, cardExtra, hand),
      );
    expectSlide(commits.html(0), withCopies());

    const now = frameWin();
    const ids = { card: frameId('div[data-tellr-hand-made="copy"]'), li: frameId('li[data-tellr-hand-made="copy"]') };
    await ready(now);
    expect(naming(tracker.of('tellr:edit-pointed', now))).toEqual([
      { type: 'tellr:edit-pointed', ids: [ids.card, ids.li], handles: true },
    ]);
    // The li copy's rect is the li's moved by (16, 16): Right moves nothing; Left moves both copies.
    await key('ArrowRight', now);
    advance(1000);
    expect(commits.fn).toHaveBeenCalledTimes(1);
    await key('ArrowLeft', now);
    advance(600);
    expect(commits.fn).toHaveBeenCalledTimes(2);
    expectSlide(
      commits.html(1),
      withCopies('; translate: -1px 0px', '; translate: -1px 0px', 'translate width height position left top'),
    );
  });

  it("a copy is made from the stored slide, never the frame's copy: a committed box's raw html stays out (spec §6.8, §6.11)", async () => {
    const tracker = trackFramePosts();
    const { commits } = renderLayout();
    const win = frameWin();
    await ready(win);
    const { h1 } = layoutIds();
    await point(h1, win, { rect: RECT });
    await start(TITLE, 'text', win);
    // The bridge posts the box's raw innerHTML; the stored slide keeps the sanitised merge.
    await commit(TITLE, 'New <span style="color:red">title</span><script>steal()</script>', win);
    await end(TITLE, win);
    expect(commits.fn).toHaveBeenCalledTimes(1);
    // A plain point at the closed title arms it (G8); ⌘D copies it.
    await point(h1, win, { rect: RECT });
    await key('d', win, { meta: true });
    await answer(
      lastSeq(tracker.of('tellr:edit-measure', win)),
      [mItem(h1, RECT, { offset: { left: 40, top: 30 }, size: { width: 600, height: 60 } })],
      win,
    );
    expect(commits.fn).toHaveBeenCalledTimes(2);
    const H1_COPY =
      '<h1 style="box-sizing: border-box; margin: 0px; width: 600px; height: 60px; position: absolute; left: 56px; top: 46px" ' +
      'data-tellr-hand-made="copy" data-tellr-hand="width height position left top">New title</h1>';
    expectSlide(
      commits.html(1),
      inRoot(withHand(LAYOUT_0, [{ sel: 'h1', style: null, hand: null, text: 'New title' }]), H1_COPY),
    );
    expect(commits.html(1)).not.toContain('steal()');
    expect(commits.html(1)).not.toContain('color:red');
  });

  it('⌘D with a chart selected saves nothing and shows no notice; the set is kept (U10)', async () => {
    const tracker = trackFramePosts();
    const { commits, onNotice } = renderLayout({ slides: chartDeck() });
    const win = frameWin();
    await ready(win);
    const chart = frameId('.chart-a');
    await point(chart, win, { rect: RECT });
    tracker.clear();
    const before = frame();
    act(() => stage().focus());
    expect(fireEvent.keyDown(stage(), { key: 'd', metaKey: true })).toBe(false);
    const asked = tracker.of('tellr:edit-measure', win);
    if (asked.length > 0) await answer(lastSeq(asked), [mItem(chart, RECT)], win);
    expect(commits.fn).not.toHaveBeenCalled();
    expect(onNotice).not.toHaveBeenCalled();
    expect(frame()).toBe(before);
    expect(tracker.of('tellr:edit-pointed', win)).toEqual([]);
    expect(askButton()).not.toBeNull();

    // Control: ⌘D on the chart's heading copies it.
    await point(frameId('h2'), win, { rect: RECT });
    await key('d', win, { meta: true });
    await answer(lastSeq(tracker.of('tellr:edit-measure', win)), [mItem(frameId('h2'), RECT)], win);
    expect(commits.fn).toHaveBeenCalledTimes(1);
  });
});

// ── add (brief Step 1, U4, U8–U11, Addendum (Task 4) new elements) ────────────

describe('SlideStage hand layout: add', () => {
  it('add text box saves a centred hand-made text and opens it', async () => {
    const tracker = trackFramePosts();
    const { commits, handle } = renderLayout();
    const win = frameWin();
    await ready(win);
    tracker.clear();

    await run(() => handle().add('text'));
    const asked = tracker.of('tellr:edit-measure', win);
    expect(asked).toEqual([{ type: 'tellr:edit-measure', seq: expect.any(Number), ids: [] }]);
    expect(commits.fn).not.toHaveBeenCalled();
    const before = frame();
    await answer(asked[0].seq as number, [], win, { rect: { x: 0, y: 0, width: 1280, height: 720 }, positioned: false });
    expect(commits.fn).toHaveBeenCalledTimes(1);
    expectSlide(commits.html(0), inRoot(LAYOUT_0.replace('<div class="slide">', ROOT_POSITIONED), NEW_TEXT));

    expect(frame()).not.toBe(before);
    const now = frameWin();
    const textId = frameId('[data-tellr-hand-made="text"]');
    expect(tracker.of('tellr:edit-open', now)).toEqual([]);
    await ready(now);
    // After the new frame's edit-ready: the new text pointed (handles on), then opened.
    const toNew = tracker.sent
      .filter((s) => s.win === now)
      .map((s) => s.msg)
      .filter((m) => m.type === 'tellr:edit-open' || (m.type === 'tellr:edit-pointed' && (m.ids as string[]).length > 0));
    expect(toNew).toEqual([
      { type: 'tellr:edit-pointed', ids: [textId], handles: true },
      { type: 'tellr:edit-open', pointId: textId },
    ]);
    expect(document.activeElement).toBe(frame());
    expect(tracker.of('tellr:edit-open', win)).toEqual([]);
  });

  it("add box with no deck card class takes the fallback look; it is selected and armed, and the stage root has focus so an arrow nudges it (U9, U11)", async () => {
    useClock();
    const tracker = trackFramePosts();
    const { commits, handle } = renderLayout();
    const win = frameWin();
    await ready(win);
    // Focus on a toolbar button outside the stage, as after a click on Add box.
    const button = document.createElement('button');
    document.body.appendChild(button);
    try {
      // Something is selected: Add still asks the frame for the root alone (ids []).
      await point(layoutIds().card, win, { rect: BOX_RECT });
      act(() => button.focus());
      tracker.clear();
      await run(() => handle().add('box'));
      expect(tracker.of('tellr:edit-measure', win)).toEqual([
        { type: 'tellr:edit-measure', seq: expect.any(Number), ids: [] },
      ]);
      await answer(lastSeq(tracker.of('tellr:edit-measure', win)), [], win);
      expect(commits.fn).toHaveBeenCalledTimes(1);
      const ADDED = inRoot(LAYOUT_0.replace('<div class="slide">', ROOT_POSITIONED), NEW_BOX);
      expectSlide(commits.html(0), ADDED);
      expect(document.activeElement).toBe(stage());

      const now = frameWin();
      const boxId = frameId('[data-tellr-hand-made="box"]');
      await ready(now);
      expect(naming(tracker.of('tellr:edit-pointed', now))).toEqual([
        { type: 'tellr:edit-pointed', ids: [boxId], handles: true },
      ]);
      expect(tracker.of('tellr:edit-open')).toEqual([]);
      // Its rect is the new box's (480, 260): Left moves it.
      expect(fireEvent.keyDown(stage(), { key: 'ArrowLeft' })).toBe(false);
      advance(600);
      expect(commits.fn).toHaveBeenCalledTimes(2);
      expectSlide(
        commits.html(1),
        inRoot(
          LAYOUT_0.replace('<div class="slide">', ROOT_POSITIONED),
          `<div data-tellr-hand-made="box" style="${NEW_BOX_STYLE}; translate: -1px 0px" data-tellr-hand="translate ${NEW_BOX_HAND}"></div>`,
        ),
      );
    } finally {
      button.remove();
    }
  });

  it("add takes the deck's card and body classes, and places from the answer's root: a positioned root is left as it is (U9, Addendum (Task 4))", async () => {
    const tracker = trackFramePosts();
    const { commits, handle } = renderLayout({ css: CARD_CSS });
    const win = frameWin();
    await ready(win);
    await run(() => handle().add('box'));
    await answer(lastSeq(tracker.of('tellr:edit-measure', win)), [], win, OFFSET_ROOT);
    expect(commits.fn).toHaveBeenCalledTimes(1);
    const BOX =
      '<div class="deck-card" data-tellr-hand-made="box" style="box-sizing: border-box; margin: 0px; width: 320px; ' +
      'height: 200px; position: absolute; left: 440px; top: 240px" data-tellr-hand="width height position left top"></div>';
    expectSlide(commits.html(0), inRoot(LAYOUT_0, BOX));

    const now = frameWin();
    await ready(now);
    await run(() => handle().add('text'));
    await answer(lastSeq(tracker.of('tellr:edit-measure', now)), [], now, OFFSET_ROOT);
    expect(commits.fn).toHaveBeenCalledTimes(2);
    const TEXT =
      '<div class="deck-body" data-tellr-hand-made="text" style="box-sizing: border-box; margin: 0px; width: 400px; ' +
      'height: 64px; position: absolute; left: 400px; top: 308px" data-tellr-hand="width height position left top">Text</div>';
    expectSlide(commits.html(1), inRoot(LAYOUT_0, BOX + TEXT));
  });

  it("add with a box open posts edit-exit to it first; the box's commit lands before the add (U8)", async () => {
    const { commits, handle } = renderLayout();
    const win = frameWin();
    await ready(win);
    await point(layoutIds().h1, win);
    await start(TITLE, 'text', win);
    const spy = vi.spyOn(win, 'postMessage');
    await run(() => handle().add('text'));
    const steps = spy.mock.calls
      .map(([m]) => (m as { type?: string }).type)
      .filter((t) => t === 'tellr:edit-exit' || t === 'tellr:edit-measure');
    expect(steps).toEqual(['tellr:edit-exit', 'tellr:edit-measure']);

    // The bridge handles messages in order: the box commits (its raw innerHTML, which the stored
    // slide sanitises) and ends, then the measure is answered.
    await commit(TITLE, 'New <span style="color:red">title</span><script>steal()</script>', win);
    await end(TITLE, win);
    expect(commits.fn).toHaveBeenCalledTimes(1);
    await answer(lastSeq(measurePosts(spy)), [], win);
    expect(commits.fn).toHaveBeenCalledTimes(2);
    // Built on the stored slide, never on the frame's copy (spec §6.11).
    expectSlide(
      commits.html(1),
      inRoot(
        withHand(LAYOUT_0, [{ sel: 'h1', style: null, hand: null, text: 'New title' }]).replace(
          '<div class="slide">',
          ROOT_POSITIONED,
        ),
        NEW_TEXT,
      ),
    );
    expect(commits.html(1)).not.toContain('steal()');
  });

  it('a box still open when the answer comes: the add does nothing (U8, U9)', async () => {
    const { commits, handle } = renderLayout();
    const win = frameWin();
    await ready(win);
    await start(TITLE, 'text', win);
    const spy = vi.spyOn(win, 'postMessage');
    await run(() => handle().add('box'));
    const before = frame();
    await answer(lastSeq(measurePosts(spy)), [], win);
    expect(commits.fn).not.toHaveBeenCalled();
    expect(frame()).toBe(before);

    // Control: once it ends, Add box adds.
    await end(TITLE, win);
    await run(() => handle().add('box'));
    await answer(lastSeq(measurePosts(spy)), [], win);
    expect(commits.fn).toHaveBeenCalledTimes(1);
  });

  it.each([
    ['on a slide with no .slide (its root is <body>)', { slides: deck({ 'slide-0': LOOSE }) }],
    ['with layout mode off (layoutTools false)', { layoutTools: false }],
    ['with layout mode off (no onAsk)', { onAsk: undefined }],
    ['on a read-only stage', { editable: false }],
  ] as const)('add does nothing %s (U8, U10)', async (_label, props) => {
    const { commits, handle } = renderLayout(props);
    const win = frameWin();
    await ready(win);
    const spy = vi.spyOn(win, 'postMessage');
    const before = frame();
    await run(() => handle().add('text'));
    await run(() => handle().add('box'));
    for (const m of measurePosts(spy)) await answer(m.seq as number, [], win);
    expect(commits.fn).not.toHaveBeenCalled();
    expect(frame()).toBe(before);
    if (!('slides' in props)) expect(measurePosts(spy)).toEqual([]);
  });
});

// ── an op's measure answer and the replaced frame (U9, U16) ───────────────────

describe("SlideStage hand layout: a structural op's answer, and the replaced frame", () => {
  it('the op does nothing when its answer is superseded, from the wrong window, or missing a set item (U9)', async () => {
    const tracker = trackFramePosts();
    const { commits, handle } = renderLayout();
    const win = frameWin();
    await ready(win);
    const before = frame();

    // From another window, or none: nothing.
    await run(() => handle().add('text'));
    const first = lastSeq(tracker.of('tellr:edit-measure', win));
    await answer(first, [], window);
    await answer(first, [], null);
    expect(commits.fn).not.toHaveBeenCalled();
    // A newer request supersedes it: the older answer is ignored, the newer one counts.
    await run(() => handle().add('box'));
    const second = lastSeq(tracker.of('tellr:edit-measure', win));
    expect(second).not.toBe(first);
    await answer(first, [], win);
    expect(commits.fn).not.toHaveBeenCalled();
    expect(frame()).toBe(before);
    await answer(second, [], win);
    expect(commits.fn).toHaveBeenCalledTimes(1);
    expectSlide(commits.html(0), inRoot(LAYOUT_0.replace('<div class="slide">', ROOT_POSITIONED), NEW_BOX));

    // A set item missing from the answer: neither duplicate nor delete acts.
    const now = frameWin();
    await ready(now);
    const ids = layoutIds();
    await point(ids.card, now, { rect: BOX_RECT });
    await additive(ids.li2, now, RECT);
    await key('d', now, { meta: true });
    await answer(lastSeq(tracker.of('tellr:edit-measure', now)), [mItem(ids.card, BOX_RECT)], now);
    await key('Delete', now);
    await answer(lastSeq(tracker.of('tellr:edit-measure', now)), [mItem(ids.li2, RECT)], now);
    expect(commits.fn).toHaveBeenCalledTimes(1);
    // A selection rectangle's request supersedes a duplicate's.
    await key('d', now, { meta: true });
    const dup = lastSeq(tracker.of('tellr:edit-measure', now));
    await additive(null, now);
    await marquee([ids.h1], now, true);
    expect(lastSeq(tracker.of('tellr:edit-measure', now))).not.toBe(dup);
    await answer(dup, [mItem(ids.card, BOX_RECT), mItem(ids.li2, RECT)], now);
    expect(commits.fn).toHaveBeenCalledTimes(1);
    expect(frameWin()).toBe(now);
  });

  it('messages from the replaced frame are ignored after a rebuild (U16)', async () => {
    const tracker = trackFramePosts();
    const { commits } = renderLayout();
    const old = frameWin();
    await ready(old);
    const { card, li2 } = layoutIds();
    await point(card, old, { rect: BOX_RECT });
    await key('d', old, { meta: true });
    const seq = lastSeq(tracker.of('tellr:edit-measure', old));
    await answer(seq, [mItem(card, BOX_RECT)], old);
    expect(commits.fn).toHaveBeenCalledTimes(1);
    const now = frameWin();
    expect(now === old).toBe(false);
    const copyId = frameId('[data-tellr-hand-made="copy"]');
    tracker.clear();

    // The old document's late messages: none counts.
    await change([{ pointId: card, styles: { translate: '5px 5px' } }], old);
    await point(li2, old, { rect: RECT });
    await marquee([card, li2], old);
    await answer(seq, [mItem(card, BOX_RECT)], old);
    await key('Delete', old);
    await key('z', old, { meta: true });
    await ready(old);
    expect(commits.fn).toHaveBeenCalledTimes(1);
    expect(tracker.of('tellr:edit-pointed')).toEqual([]);
    expect(tracker.of('tellr:edit-measure')).toEqual([]);
    expect(askButton()).toBeNull();

    // The new frame's edit-ready selects the copy.
    await ready(now);
    expect(naming(tracker.of('tellr:edit-pointed', now))).toEqual([
      { type: 'tellr:edit-pointed', ids: [copyId], handles: true },
    ]);
  });

  it("an op's result selection is dropped when another slide goes on screen first, or layout mode turns off (U11)", async () => {
    const tracker = trackFramePosts();
    const { commits, update } = renderLayout();
    let win = frameWin();
    await ready(win);
    await point(frameId('.card'), win, { rect: BOX_RECT });
    await key('d', win, { meta: true });
    await answer(lastSeq(tracker.of('tellr:edit-measure', win)), [mItem(frameId('.card'), BOX_RECT)], win);
    expect(commits.fn).toHaveBeenCalledTimes(1);
    // Paged away and back before the rebuilt frame said edit-ready: the copy is not selected.
    tracker.clear();
    nextSlide();
    prevSlide();
    win = frameWin();
    await ready(win);
    expect(naming(tracker.of('tellr:edit-pointed'))).toEqual([]);
    expect(askButton()).toBeNull();

    // Layout mode off before the edit-ready: dropped too, also once it is back on.
    await point(frameId('.card', 0), win, { rect: BOX_RECT });
    await key('d', win, { meta: true });
    await answer(lastSeq(tracker.of('tellr:edit-measure', win)), [mItem(frameId('.card', 0), BOX_RECT)], win);
    expect(commits.fn).toHaveBeenCalledTimes(2);
    tracker.clear();
    update({ layoutTools: false });
    await ready(frameWin());
    update({ layoutTools: true });
    await ready(frameWin());
    expect(naming(tracker.of('tellr:edit-pointed'))).toEqual([]);

    // Control: an op whose rebuilt frame says edit-ready on screen selects its copy.
    await point(frameId('.card', 0), frameWin(), { rect: BOX_RECT });
    await key('d', frameWin(), { meta: true });
    await answer(lastSeq(tracker.of('tellr:edit-measure')), [mItem(frameId('.card', 0), BOX_RECT)], frameWin());
    tracker.clear();
    await ready(frameWin());
    expect(naming(tracker.of('tellr:edit-pointed'))).toHaveLength(1);
  });

  it('after an op or an undo the stage root has focus (the frame it replaced had it), unless the chat box holds it (U9)', async () => {
    const tracker = trackFramePosts();
    renderLayout();
    let win = frameWin();
    await ready(win);
    await point(layoutIds().card, win, { rect: BOX_RECT });
    act(() => frame().focus());
    expect(document.activeElement).toBe(frame());
    await key('Delete', win);
    await answer(lastSeq(tracker.of('tellr:edit-measure', win)), [mItem(layoutIds().card, BOX_RECT)], win);
    expect(document.activeElement).toBe(stage());

    // An undo replaces the frame too.
    win = frameWin();
    await ready(win);
    act(() => frame().focus());
    await undoKey(win);
    expect(frameWin() === win).toBe(false);
    expect(document.activeElement).toBe(stage());

    // The chat box keeps focus.
    win = frameWin();
    await ready(win);
    const card2 = frameId('.card', 1);
    await point(card2, win, { rect: BOX_RECT });
    act(() => chatInput().focus());
    await key('Delete', win);
    await answer(lastSeq(tracker.of('tellr:edit-measure', win)), [mItem(card2, BOX_RECT)], win);
    expect(frameWin() === win).toBe(false);
    expect(document.activeElement).toBe(chatInput());
  });
});

// ── stacking (brief Step 1, U12, Addendum (Task 3) stackingStyles) ────────────

describe('SlideStage hand layout: stacking', () => {
  it('send to back adds isolation to the root', async () => {
    useClock();
    const { commits, handle } = renderLayout();
    const win = frameWin();
    await ready(win);
    const { card } = layoutIds();
    await point(card, win, { rect: BOX_RECT });
    const spy = vi.spyOn(win, 'postMessage');
    const before = frame();

    await run(() => handle().stackSelection('back'));
    expect(measurePosts(spy).map((m) => m.ids)).toEqual([[card]]);
    await answer(lastSeq(measurePosts(spy)), [mItem(card, BOX_RECT, { position: 'static' })], win);
    expect(commits.fn).toHaveBeenCalledTimes(1);
    const BACK = withHand(LAYOUT_0, [
      CARD('padding:12px; position: relative; z-index: -1', 'position z-index'),
      { sel: '.slide', style: 'isolation: isolate', hand: 'isolation' },
    ]);
    expectSlide(commits.html(0), BACK);
    // One edit-apply carries the item and the root.
    expect(applyPosts(spy)).toEqual([
      {
        type: 'tellr:edit-apply',
        items: [{ pointId: card, style: 'padding:12px; position: relative; z-index: -1', hand: 'position z-index' }],
        root: { style: 'isolation: isolate', hand: 'isolation' },
      },
    ]);
    // No rebuild; the set and its arming are kept, so an arrow nudges the card.
    expect(frame()).toBe(before);
    await key('ArrowRight', win);
    expect(position()).toHaveTextContent('1 / 3');
    advance(600);
    expect(commits.fn).toHaveBeenCalledTimes(2);
    expectSlide(
      commits.html(1),
      withHand(BACK, [CARD('padding:12px; position: relative; z-index: -1; translate: 1px 0px', 'translate position z-index')]),
    );

    // It is an undo step, root and all.
    await undoKey(win);
    expectSlide(commits.html(2), BACK);
    await undoKey(frameWin());
    expect(commits.fn).toHaveBeenCalledTimes(4);
    expectSlide(commits.html(3), LAYOUT_0);
  });

  it('bring to front goes one above the highest hand z-index (deck z-index values ignored), on the outermost items only, with no root change (U12)', async () => {
    const STACK =
      '<div class="slide">' +
      '<div class="a" style="position: relative; z-index: 5" data-tellr-hand="z-index"><img src="a.png"></div>' +
      '<div class="b" style="z-index: 50"><img src="b.png"></div>' +
      '<div class="c"><img class="ci" src="c.png"></div>' +
      '</div>';
    const { commits, handle } = renderLayout({ slides: deck({ 'slide-0': STACK }) });
    const win = frameWin();
    await ready(win);
    const c = frameId('.c');
    const ci = frameId('img.ci');
    await point(ci, win, { rect: RECT });
    await additive(c, win, RECT);
    const spy = vi.spyOn(win, 'postMessage');
    await run(() => handle().stackSelection('front'));
    expect(measurePosts(spy).map((m) => m.ids)).toEqual([[c]]);
    await answer(lastSeq(measurePosts(spy)), [mItem(c, RECT, { position: 'absolute' })], win);
    expect(commits.fn).toHaveBeenCalledTimes(1);
    expectSlide(commits.html(0), withHand(STACK, [{ sel: '.c', style: 'z-index: 6', hand: 'z-index' }]));
    const applied = applyPosts(spy);
    expect(applied).toHaveLength(1);
    expect(applied[0].items).toEqual([{ pointId: c, style: 'z-index: 6', hand: 'z-index' }]);
    expect(applied[0].root).toBeUndefined();
  });
});

// ── Delete and ⌘D keys (U8, U15, C21, Review Focus 5) ─────────────────────────

describe('SlideStage hand layout: Delete and ⌘D keys', () => {
  it('Backspace and Delete typed in the Ask Tellr input delete nothing; a forwarded Delete with the input open does nothing (C21)', async () => {
    useClock();
    const { commits } = renderLayout();
    const win = frameWin();
    await ready(win);
    const { card } = layoutIds();
    const spy = vi.spyOn(win, 'postMessage');
    await point(card, win, { rect: BOX_RECT });
    const input = openAsk();
    fireEvent.change(input, { target: { value: 'Make this bigger' } });
    const chipBefore = screen.getByTestId('ask-tellr-chip').textContent;
    for (const k of ['Backspace', 'Delete']) {
      expect(fireEvent.keyDown(input, { key: k }), `${k} in the input`).toBe(true);
    }
    expect(fireEvent.keyDown(input, { key: 'd', metaKey: true }), '⌘D in the input').toBe(true);
    await key('Delete', win);
    await key('Backspace', win);
    await key('d', win, { meta: true });
    advance(1000);
    expect(measurePosts(spy)).toEqual([]);
    expect(commits.fn).not.toHaveBeenCalled();
    expect(askInput()).toBe(input);
    expect(input.value).toBe('Make this bigger');
    expect(screen.getByTestId('ask-tellr-chip').textContent).toBe(chipBefore);
    expect(pointedPosts(spy).at(-1)).toEqual([card]);

    // Control: with the input closed (Escape gives the stage root focus), Delete deletes.
    fireEvent.keyDown(input, { key: 'Escape' });
    expect(document.activeElement).toBe(stage());
    expect(fireEvent.keyDown(stage(), { key: 'Delete' })).toBe(false);
    expect(measurePosts(spy).map((m) => m.ids)).toEqual([[card]]);
    await answer(lastSeq(measurePosts(spy)), [mItem(card, BOX_RECT)], win);
    expect(commits.fn).toHaveBeenCalledTimes(1);
    expect(parseBody(commits.html(0)).querySelector('[data-tellr-hand-made="spacer"]')).not.toBeNull();
  });

  it('on the stage root Delete, Backspace, ⌘D and Ctrl+D are default-prevented only when they act (U8)', async () => {
    const { commits } = renderLayout();
    const win = frameWin();
    await ready(win);
    const { h1, card } = layoutIds();
    const spy = vi.spyOn(win, 'postMessage');
    // Unarmed (a text click's set): not the stage's.
    await point(h1, win);
    await start(TITLE, 'text', win);
    await end(TITLE, win);
    act(() => stage().focus());
    for (const init of [{ key: 'Delete' }, { key: 'Backspace' }, { key: 'd', metaKey: true }, { key: 'd', ctrlKey: true }]) {
      expect(fireEvent.keyDown(stage(), init), JSON.stringify(init)).toBe(true);
    }
    expect(measurePosts(spy)).toEqual([]);

    // Armed: each acts (the frame is asked to measure the set) and is prevented. Alt+⌘D is not the stage's.
    await point(card, win, { rect: BOX_RECT });
    act(() => stage().focus());
    let asked = 0;
    for (const init of [
      { key: 'd', metaKey: true },
      { key: 'd', ctrlKey: true },
      { key: 'D', metaKey: true, shiftKey: true },
      { key: 'Delete' },
      { key: 'Backspace' },
    ]) {
      expect(fireEvent.keyDown(stage(), init), JSON.stringify(init)).toBe(false);
      asked += 1;
      expect(measurePosts(spy), JSON.stringify(init)).toHaveLength(asked);
      expect(measurePosts(spy).at(-1)!.ids).toEqual([card]);
    }
    expect(fireEvent.keyDown(stage(), { key: 'd', metaKey: true, altKey: true })).toBe(true);
    expect(measurePosts(spy)).toHaveLength(asked);
    expect(commits.fn).not.toHaveBeenCalled();
  });

  it('with layout mode off the handle does nothing, and Delete, ⌘D and ⌘Z mean nothing new (U1, U8)', async () => {
    const { commits, handle } = renderLayout({ layoutTools: false });
    const win = frameWin();
    await ready(win);
    const { card } = layoutIds();
    await point(card, win, { rect: BOX_RECT }); // Ask Tellr's set, as today
    const spy = vi.spyOn(win, 'postMessage');
    await run(() => handle().duplicateSelection());
    await run(() => handle().deleteSelection());
    await run(() => handle().stackSelection('back'));
    await run(() => handle().add('box'));
    await key('Delete', win);
    await key('d', win, { meta: true });
    await key('z', win, { meta: true });
    act(() => stage().focus());
    for (const init of [{ key: 'Delete' }, { key: 'd', metaKey: true }, { key: 'z', metaKey: true }]) {
      expect(fireEvent.keyDown(stage(), init), JSON.stringify(init)).toBe(true);
    }
    expect(spy).not.toHaveBeenCalled();
    expect(commits.fn).not.toHaveBeenCalled();
    expect(position()).toHaveTextContent('1 / 3');
    expect(askButton()).not.toBeNull();
  });
});

// ── failed hand saves are shown (U13, spec §4 "no silent loss", §6.11) ─────────

describe('SlideStage hand layout: failed hand saves', () => {
  it('a failed layout-change save shows "Not saved" with Retry, and Retry re-sends the slide; a failed nudge too (U13)', async () => {
    useClock();
    const { commits } = renderLayout();
    const win = frameWin();
    await ready(win);
    const { card } = layoutIds();
    await change([{ pointId: card, styles: { translate: '13px -3px' } }], win);
    await commits.settle(0, { status: 'failed' });
    expect(screen.getByTestId('stage-edit-status')).toHaveTextContent('Not saved');
    fireEvent.click(screen.getByTestId('stage-edit-retry'));
    expect(commits.fn).toHaveBeenCalledTimes(2);
    expectSlide(commits.html(1), CARD_AT('13px -3px'));
    expect(screen.getByTestId('stage-edit-status')).toHaveTextContent('Saving…');
    // The retried save stays a whole-slide save: failing again, it is shown again.
    await commits.settle(1, { status: 'failed' });
    expect(screen.getByTestId('stage-edit-status')).toHaveTextContent('Not saved');
    fireEvent.click(screen.getByTestId('stage-edit-retry'));
    expect(commits.fn).toHaveBeenCalledTimes(3);
    expectSlide(commits.html(2), CARD_AT('13px -3px'));
    await commits.settle(2, SAVED());
    expect(screen.getByTestId('stage-edit-status')).toHaveTextContent('Saved');
    expect(screen.queryByTestId('stage-edit-retry')).toBeNull();

    // A coalesced nudge's save failing is shown the same way.
    await key('ArrowRight', win);
    advance(600);
    expect(commits.fn).toHaveBeenCalledTimes(4);
    await commits.settle(3, { status: 'failed' });
    expect(screen.getByTestId('stage-edit-status')).toHaveTextContent('Not saved');
    fireEvent.click(screen.getByTestId('stage-edit-retry'));
    expect(commits.fn).toHaveBeenCalledTimes(5);
    expectSlide(commits.html(4), CARD_AT('14px -3px'));
  });

  it('a failed delete save shows "Not saved" too, and Retry re-sends the slide with its spacer (U13)', async () => {
    const tracker = trackFramePosts();
    const { commits } = renderLayout();
    const win = frameWin();
    await ready(win);
    const { card } = layoutIds();
    await point(card, win, { rect: BOX_RECT });
    await key('Delete', win);
    await answer(lastSeq(tracker.of('tellr:edit-measure', win)), [mItem(card, BOX_RECT)], win);
    expect(commits.fn).toHaveBeenCalledTimes(1);
    const deleted = commits.html(0);
    await commits.settle(0, { status: 'failed' });
    expect(screen.getByTestId('stage-edit-status')).toHaveTextContent('Not saved');
    fireEvent.click(screen.getByTestId('stage-edit-retry'));
    expect(commits.fn).toHaveBeenCalledTimes(2);
    expect(commits.html(1)).toBe(deleted);
  });

  it('a later successful save from the same record clears a failed hand save (U13)', async () => {
    const { commits } = renderLayout();
    const win = frameWin();
    await ready(win);
    const { card, li2 } = layoutIds();
    await change([{ pointId: card, styles: { translate: '13px -3px' } }], win);
    await commits.settle(0, { status: 'failed' });
    expect(screen.getByTestId('stage-edit-status')).toHaveTextContent('Not saved');
    await change([{ pointId: li2, styles: { translate: '0px 24px' } }], win);
    expect(commits.fn).toHaveBeenCalledTimes(2);
    // The later save carries the slide's whole html, the failed move included.
    expectSlide(commits.html(1), LI2_AT(CARD_AT('13px -3px'), '0px 24px'));
    expect(screen.getByTestId('stage-edit-status')).toHaveTextContent('Not saved');
    await commits.settle(1, SAVED());
    expect(screen.getByTestId('stage-edit-status')).toHaveTextContent('Saved');
    expect(screen.queryByTestId('stage-edit-retry')).toBeNull();
  });

  it("a successful save from another record (the slide rebuilt from the deck since) does not clear a failed hand save (U13)", async () => {
    const { commits, update } = renderLayout();
    const win = frameWin();
    await ready(win);
    await change([{ pointId: layoutIds().card, styles: { translate: '13px -3px' } }], win);
    await commits.settle(0, { status: 'failed' });
    expect(screen.getByTestId('stage-edit-status')).toHaveTextContent('Not saved');
    update({ slides: deck({ 'slide-0': AI_SLIDE }) });
    const now = frameWin();
    await ready(now);
    await change([{ pointId: frameId('h1'), styles: { translate: '0px 5px' } }], now);
    expect(commits.fn).toHaveBeenCalledTimes(2);
    await commits.settle(1, SAVED());
    expect(screen.getByTestId('stage-edit-status')).toHaveTextContent('Not saved');
    expect(screen.queryByTestId('stage-edit-retry')).not.toBeNull();
  });
});

// ── the undo guard (U7): the slide is no longer what the last step left ──────

describe('SlideStage hand layout: undo when the slide moved on', () => {
  it("undo does nothing, and forgets the slide's history, when the slide is not what its last step left (a Retry rebased a failed text edit onto it) (U7)", async () => {
    const { commits, update } = renderLayout();
    const win = frameWin();
    await ready(win);
    // A text edit whose save fails (Retry is offered).
    await start(TITLE, 'text', win);
    await commit(TITLE, 'New title', win);
    await end(TITLE, win);
    await commits.settle(0, { status: 'failed' });
    // An AI turn reworks another part of the slide; the title box still holds what it held.
    const AI_CARD = LAYOUT_0.replace('Up 4% on slide', 'Up 9% on slide');
    update({ slides: deck({ 'slide-0': AI_CARD }) });
    const now = frameWin();
    await ready(now);
    // A hand edit on the AI's slide is one undo step.
    await change([{ pointId: frameId('.card'), styles: { translate: '13px -3px' } }], now);
    expect(commits.fn).toHaveBeenCalledTimes(2);
    await commits.settle(1, SAVED());
    // Retry puts the failed title onto the slide as it now is (no undo step of its own).
    fireEvent.click(screen.getByTestId('stage-edit-retry'));
    expect(commits.fn).toHaveBeenCalledTimes(3);
    const REBASED = withHand(AI_CARD, [
      { sel: 'h1', style: null, hand: null, text: 'New title' },
      CARD('padding:12px; translate: 13px -3px', 'translate'),
    ]);
    expectSlide(commits.html(2), REBASED);

    // The last step left the slide without the retried title: undoing it would drop the title.
    await undoKey(now);
    await redoKey(now);
    await undoKey(now);
    expect(commits.fn).toHaveBeenCalledTimes(3);

    // Control: a new hand edit is undone to the slide with the title.
    await change([{ pointId: frameId('li', 1), styles: { translate: '0px 24px' } }], now);
    expect(commits.fn).toHaveBeenCalledTimes(4);
    await undoKey(now);
    expect(commits.fn).toHaveBeenCalledTimes(5);
    expectSlide(commits.html(4), REBASED);
  });
});

// ── Task 8 review pins ────────────────────────────────────────────────────────

describe('SlideStage hand layout: Task 8 review pins', () => {
  /** Dispatches each message from `source` inside one act, so React does not re-render between them. */
  async function postTogether(source: Source, ...messages: unknown[]) {
    await act(async () => {
      for (const data of messages) window.dispatchEvent(new MessageEvent('message', { data, source }));
      await flush();
    });
  }

  it("the replaced frame's messages count for nothing even before the rebuilt frame is rendered (U16)", async () => {
    // In a browser the rebuild's new iframe goes on screen in a later task than the measure answer
    // that caused it, so the old frame's queued messages can land first. Its point ids are not the
    // rebuilt frame copy's: the second card's id names the list there.
    const { commits } = renderLayout();
    const win = frameWin();
    await ready(win);
    const ids = layoutIds();
    const spy = vi.spyOn(win, 'postMessage');
    await point(ids.card, win, { rect: BOX_RECT });
    await key('Delete', win);
    const seq = lastSeq(measurePosts(spy));
    await postTogether(
      win,
      { type: 'tellr:edit-measured', seq, items: [mItem(ids.card, BOX_RECT)], root: ROOT_MEASURED },
      {
        type: 'tellr:edit-layout-change',
        kind: 'move',
        items: [{ pointId: ids.card2, rect: RECT, styles: { translate: '0px 24px' } }],
      },
      { type: 'tellr:edit-point', pointId: ids.card2, rect: RECT, additive: false },
    );
    expect(commits.fn).toHaveBeenCalledTimes(1);
    expect(parseBody(commits.html(0)).querySelector('[data-tellr-hand-made="spacer"]')).not.toBeNull();
    expect(askButton()).toBeNull();
    const now = frameWin();
    expect(now === win).toBe(false);
    await ready(now);
    expect(askButton()).toBeNull();
  });

  it("a rejected save from a record the deck has replaced since clears the slide's history too (U6: from any record)", async () => {
    const { commits, update } = renderLayout();
    const win = frameWin();
    await ready(win);
    await change([{ pointId: layoutIds().card, styles: { translate: '13px -3px' } }], win);
    // Still in flight when an AI turn's deck replaces the slide's record.
    update({ slides: deck({ 'slide-0': AI_SLIDE }) });
    const now = frameWin();
    await ready(now);
    const MOVED = withHand(AI_SLIDE, [CARD('padding:12px; translate: 5px 5px', 'translate')]);
    await change([{ pointId: frameId('.card'), styles: { translate: '5px 5px' } }], now);
    expect(commits.fn).toHaveBeenCalledTimes(2);
    await commits.settle(0, { status: 'rejected' });
    await undoKey(now);
    expect(commits.fn).toHaveBeenCalledTimes(2);

    // Control: a hand edit from here is undone to the slide as the stage holds it.
    await change([{ pointId: frameId('h1'), styles: { translate: '0px 5px' } }], now);
    expect(commits.fn).toHaveBeenCalledTimes(3);
    await undoKey(now);
    expect(commits.fn).toHaveBeenCalledTimes(4);
    expectSlide(commits.html(3), MOVED);
  });

  it("a late commit from a record the AI's deck replaced is no undo step and moves no base: undo never writes it over the AI's slide (U5, Review Focus 4)", async () => {
    const { commits, update } = renderLayout();
    const win = frameWin();
    await ready(win);
    await start(TITLE, 'text', win);
    update({ slides: deck({ 'slide-0': AI_SLIDE }) });
    const now = frameWin();
    await ready(now);
    // The replaced frame's box commits late: saved from no record.
    await commit(TITLE, 'New title', win);
    await end(TITLE, win);
    expect(commits.fn).toHaveBeenCalledTimes(1);

    await change([{ pointId: frameId('.card'), styles: { translate: '5px 5px' } }], now);
    expect(commits.fn).toHaveBeenCalledTimes(2);
    await undoKey(now);
    expect(commits.fn).toHaveBeenCalledTimes(3);
    expectSlide(commits.html(2), AI_SLIDE);
  });
});

// ═════════════════════════════════════════════════════════════════════════════
// Task 9: the selection bar.
//
// Contract, later sources overriding earlier ones: spec §4, §6.6–§6.9, §6.11; PLAN-CORRECTIONS C30,
// C32 and the Task 3–8 addenda; task-9-brief.md (copy, test ids, props); the Task 9 supervisor
// rulings B1–B16 (task-9-context.md). Each test names the ruling it pins; the brief's three stage
// tests carry the brief's names.
//
// The bar is found by its test ids (B2, B3); its pickers are portalled to the body. Fill and border
// are judged by the frame sync they post (tellr:edit-apply), the frame measures they ask for
// (tellr:edit-measure, answered with tellr:edit-measured) and what onCommitText receives, parsed,
// each target's style text and marker spelled out (Addendum (Task 3)). The deck's swatches are what
// deckSwatches finds: CSS's rgb(1, 2, 3) (#010203), then black and white.
// ═════════════════════════════════════════════════════════════════════════════

type Which = 'fill' | 'border';

const selectionBar = () => screen.queryByTestId('selection-bar');
function mustBar(): HTMLElement {
  const b = selectionBar();
  if (!b) throw new Error('no selection bar on the stage');
  return b;
}
function barButton(testId: string): HTMLButtonElement {
  const el = mustBar().querySelector<HTMLButtonElement>(`[data-testid="${testId}"]`);
  if (!el) throw new Error(`the selection bar has no ${testId}`);
  return el;
}
const picker = (which: Which) => screen.queryByTestId(`selection-${which}-menu`);

/** A full pointer click on a control of the page (the bar's buttons, a picker's swatches). */
function tap(el: Element) {
  fireEvent.pointerDown(el, { button: 0 });
  fireEvent.mouseDown(el);
  fireEvent.pointerUp(el, { button: 0 });
  fireEvent.mouseUp(el);
  fireEvent.click(el);
}

function openPicker(which: Which): HTMLElement {
  tap(barButton(`selection-${which}`));
  const panel = picker(which);
  if (!panel) throw new Error(`the bar's ${which} button opened no picker`);
  return panel;
}

function inPicker(which: Which, testId: string): HTMLElement {
  const panel = picker(which);
  if (!panel) throw new Error(`no ${which} picker is open`);
  const el = panel.querySelector<HTMLElement>(`[data-testid="${testId}"]`);
  if (!el) throw new Error(`the ${which} picker has no ${testId}`);
  return el;
}
/** Picks a swatch of the open picker. */
const pick = (which: Which, hex: string) => tap(inPicker(which, `color-swatch-${hex.slice(1)}`));
const pickerHex = (which: Which) => inPicker(which, 'color-hex-input') as HTMLInputElement;

/** A list of edit-apply items, sorted as applyItems sorts a posted one. */
const sortedItems = (items: ApplyItem[]) => applyItems({ items });

/** The point id the stage gives `selector`'s element of `html` when it points (for stages whose srcdoc has none). */
function pointIdIn(html: string, selector: string, index = 0): string {
  const frameCopy = annotatePointables(annotateEditableUnits(html).html).html;
  const id = parseBody(frameCopy).querySelectorAll(selector)[index]?.getAttribute(POINT_ID_ATTR);
  if (id == null) throw new Error(`no ${POINT_ID_ATTR} on ${selector} [${index}]`);
  return id;
}

// ── fixtures (Task 9) ─────────────────────────────────────────────────────────

const CARD2 = (style: string, hand: string): HandEdit => ({ sel: '.card', i: 1, style, hand });
const NORTH_H3 = (style: string, hand: string): HandEdit => ({ sel: '.card h3', i: 0, style, hand });

/**
 * B10: both cards share a hand fill (#ff3621) and a hand border colour (#1b3139); the South h3 has a
 * hand fill of its own (#1b3139); the logo's fill (#ff3621) is the deck's own, unmarked.
 */
const FILLED = withHand(LAYOUT_0, [
  CARD('padding:12px; background-color: #ff3621; border-color: #1b3139', 'background-color border-color'),
  CARD2('background-color: #ff3621; border-color: #1b3139', 'background-color border-color'),
  { sel: '.card h3', i: 1, style: 'background-color: #1b3139', hand: 'background-color' },
  { sel: 'img.logo', style: 'background-color: #ff3621', hand: null },
]);

/** LAYOUT_0 reworded by an AI turn: the same shape, so every path and point id is as before. */
const REWORDED = LAYOUT_0.replace('Quarterly review', 'Quarterly review, reworded');

/** The title as the frame measures it in the B11 tests. */
const H1_RECT: Rect = { x: 40, y: 30, width: 600, height: 60 };

describe('SlideStage selection bar: fixtures', () => {
  it('fixture sanity: the Task 9 slides round-trip, REWORDED keeps every path, and the decks offer the swatches the tests pick', () => {
    for (const html of [FILLED, REWORDED]) {
      expect(stripEditAnnotations(annotateEditableUnits(html).html)).toBe(html);
    }
    for (const selector of ['h1', '.card', '.card h3', 'li']) {
      expect(pointIdIn(REWORDED, selector), selector).toBe(pointIdIn(LAYOUT_0, selector));
    }
    for (const html of [LAYOUT_0, FILLED]) {
      expect(deckSwatches(CSS, html)).toEqual(expect.arrayContaining(['#010203', '#000000', '#ffffff']));
    }
  });
});

// ── when the bar shows (brief, B5) ────────────────────────────────────────────

describe('SlideStage selection bar: when it shows (B5)', () => {
  it('shows for a box, a rectangle, and a text click left after typing (not armed); never with nothing selected; it sits inside the stage root', async () => {
    renderLayout();
    const win = frameWin();
    await ready(win);
    const { card, h1, li2 } = layoutIds();
    expect(selectionBar()).toBeNull();

    await point(card, win, { rect: BOX_RECT });
    expect(stage().contains(mustBar())).toBe(true);
    await key('Escape', win);
    expect(selectionBar()).toBeNull();

    await marquee([card, li2], win);
    expect(selectionBar()).not.toBeNull();
    await point(null, win);
    expect(selectionBar()).toBeNull();

    // A text click: no bar while its box is open; typed and left, its set (not armed) shows the bar.
    await point(h1, win);
    await start(TITLE, 'text', win);
    expect(selectionBar()).toBeNull();
    await commit(TITLE, 'New title', win);
    await end(TITLE, win);
    expect(selectionBar()).not.toBeNull();
    // Not armed, so an arrow pages: the bar does not need arming.
    await key('ArrowRight', win);
    expect(position()).toHaveTextContent('2 / 3');
    // The next slide has nothing selected; back on the first, its set (kept) shows the bar again.
    expect(selectionBar()).toBeNull();
    prevSlide();
    expect(selectionBar()).not.toBeNull();
  });

  it('the bar hides while a box is open or the Ask input is open', async () => {
    renderLayout();
    const win = frameWin();
    await ready(win);
    const { card, h1 } = layoutIds();
    await point(card, win, { rect: BOX_RECT });
    expect(selectionBar()).not.toBeNull();

    // A box open elsewhere on the slide (the title's), the card still selected: no bar.
    await start(TITLE, 'text', win);
    expect(askButton()).not.toBeNull();
    expect(selectionBar()).toBeNull();
    await end(TITLE, win);
    expect(selectionBar()).not.toBeNull();

    // The selected text's own box open: no bar.
    await point(h1, win);
    await start(TITLE, 'text', win);
    expect(selectionBar()).toBeNull();
    await end(TITLE, win);
    expect(selectionBar()).not.toBeNull();

    // The Ask Tellr input open: no bar; closed again, the bar is back.
    const input = openAsk();
    expect(selectionBar()).toBeNull();
    fireEvent.keyDown(input, { key: 'Escape' });
    expect(askInput()).toBeNull();
    expect(selectionBar()).not.toBeNull();
  });

  it.each([
    ['layoutTools false', { layoutTools: false }],
    ['layoutTools omitted', { layoutTools: undefined }],
    ['no onAsk', { onAsk: undefined }],
    ['not editable', { editable: false }],
    ['no onCommitText', { onCommitText: undefined }],
  ] as const)('with layout mode off (%s) no bar shows, whatever is pointed at (B1, B5)', async (_label, props) => {
    renderLayout(props);
    const win = frameWin();
    await ready(win);
    const card = pointIdIn(LAYOUT_0, '.card');
    await point(card, win, { rect: BOX_RECT });
    await marquee([card], win);
    expect(selectionBar()).toBeNull();
    expect(picker('fill')).toBeNull();
  });

  it('layout mode turning off hides the bar and its picker, the set kept for Ask Tellr; on again, the bar is back; editing switched off hides it too (B5)', async () => {
    const { update } = renderLayout();
    const win = frameWin();
    await ready(win);
    await point(layoutIds().card, win, { rect: BOX_RECT });
    openPicker('fill');
    update({ layoutTools: false });
    expect(selectionBar()).toBeNull();
    expect(picker('fill')).toBeNull();
    expect(askButton()).not.toBeNull();
    update({ layoutTools: true });
    expect(selectionBar()).not.toBeNull();
    update({ editable: false });
    expect(selectionBar()).toBeNull();
  });
});

// ── where the bar sits (B6a, B6) ──────────────────────────────────────────────

describe('SlideStage selection bar: placement (B6a, B6)', () => {
  type Box = { left: number; top: number; width: number; height: number };
  /**
   * The fit box is 500 x 281.25, so the scale is 500 / 1280 (exact in binary), close to the ask-tellr e2e
   * stage's ≈ 0.39. The frame (the slide on screen) has this viewport box.
   */
  const SCALE = 500 / 1280;
  const FRAME: Box = { left: 760, top: 150, width: 500, height: 281.25 };
  const STAGE_TALL: Box = { left: 740, top: 40, width: 540, height: 640 };
  const STAGE_SHORT: Box = { left: 740, top: 40, width: 540, height: 250 };
  const BAR_SIZE = { width: 208, height: 38 };
  /** A line of text (slide px): on screen its top is 150 + 156 x SCALE = 210.94. */
  const LINE: Rect = { x: 0, y: 156, width: 1280, height: 18 };
  /** A box near the slide's foot (slide px): on screen its top is 150 + 600 x SCALE = 384.38. */
  const LOW: Rect = { x: 0, y: 600, width: 600, height: 60 };
  /** The Ask control below LINE (where placeAsk puts it), and one above LOW. */
  const ASK_UNDER_LINE: Box = { left: 760, top: 226, width: 97, height: 36 };
  const ASK_OVER_LOW: Box = { left: 760, top: 340, width: 97, height: 36 };
  /** The centre of the line under the pointed one, where the ask-tellr e2e spec ⌘/Ctrl-clicks next (B6a). */
  const NEXT_LINE_CENTRE = { x: 1020, y: 235 };

  /**
   * Viewport rects: the stage root; the frame and the fit box holding it (so the stage's scale is SCALE);
   * the Ask Tellr control and its button; the bar (208 x 38). Everything else is zero.
   */
  function stubRects(stageBox: Box, ask: Box) {
    vi.spyOn(Element.prototype, 'getBoundingClientRect').mockImplementation(function (this: Element) {
      const id = this.getAttribute('data-testid');
      const holdsFrame =
        id !== 'slide-stage' &&
        this.closest('[data-testid="slide-stage"]') !== null &&
        this.querySelector('[data-testid="slide-stage-frame"]') !== null;
      const r: Box =
        id === 'slide-stage'
          ? stageBox
          : id === 'slide-stage-frame' || holdsFrame
            ? FRAME
            : id === 'ask-tellr' || id === 'ask-tellr-button'
              ? ask
              : id === 'selection-bar'
                ? { left: 0, top: 0, ...BAR_SIZE }
                : { left: 0, top: 0, width: 0, height: 0 };
      return { ...r, x: r.left, y: r.top, right: r.left + r.width, bottom: r.top + r.height, toJSON: () => r } as DOMRect;
    });
  }

  function expectBarAt(want: { top: number; left: number }) {
    expect(mustBar().style.top).toBe(`${want.top}px`);
    expect(mustBar().style.left).toBe(`${want.left}px`);
  }
  /** The bar's viewport box, from its inline top and left in the stage root. */
  function barOnScreen(stageBox: Box): Box {
    const b = mustBar();
    return { left: stageBox.left + parseFloat(b.style.left), top: stageBox.top + parseFloat(b.style.top), ...BAR_SIZE };
  }
  const contains = (box: Box, p: { x: number; y: number }) =>
    p.x >= box.left && p.x <= box.left + box.width && p.y >= box.top && p.y <= box.top + box.height;

  it('under the Ask control when it sits below the selection, at its left: the line under the selection stays clickable; when the selection moves below the Ask control, the bar goes over it', async () => {
    useClock();
    stubRects(STAGE_TALL, ASK_UNDER_LINE);
    renderLayout();
    expect(frame().style.transform).toBe(`scale(${SCALE})`);
    const win = frameWin();
    await ready(win);
    await point(layoutIds().h1, win, { rect: LINE });
    // (226 + 36) - 40 + 8, and 760 - 740.
    expectBarAt({ top: 230, left: 20 });
    const box = barOnScreen(STAGE_TALL);
    expect(box.top).toBeGreaterThanOrEqual(ASK_UNDER_LINE.top + ASK_UNDER_LINE.height);
    // B6 put the bar at (865, 226), over the next line's centre; it is clear of it now.
    expect(contains(box, NEXT_LINE_CENTRE)).toBe(false);

    // Four Shift-nudges move the line 40 slide px down: on screen its top (226.56) passes the Ask
    // control's (226), so the Ask control is above it and the bar goes over it: 226 - 40 - 8 - 38.
    for (let i = 0; i < 4; i++) await key('ArrowDown', win, { shift: true });
    expectBarAt({ top: 140, left: 20 });
  });

  it('over the Ask control when it sits above the selection; the anchor is the last item, scaled and offset by the frame', async () => {
    stubRects(STAGE_TALL, ASK_OVER_LOW);
    renderLayout();
    const win = frameWin();
    await ready(win);
    const { h1, card } = layoutIds();
    await point(h1, win, { rect: LINE });
    await additive(card, win, LOW);
    // The card (the last item) is on screen at top 384.38, below the Ask control: 340 - 40 - 8 - 38.
    expectBarAt({ top: 254, left: 20 });
    expect(barOnScreen(STAGE_TALL).top + BAR_SIZE.height).toBeLessThanOrEqual(ASK_OVER_LOW.top);
  });

  it.each([
    ['right of it', ASK_UNDER_LINE, { top: 186, left: 125 }],
    ['flipped left of it when the right has no room', { left: 1150, top: 226, width: 97, height: 36 }, { top: 186, left: 194 }],
  ])("beside the Ask control, at its top (B6), when the far side has no room: %s", async (_label, ask, want) => {
    // Under the Ask control would end at 230 + 38 = 268, past the short stage's 250.
    stubRects(STAGE_SHORT, ask);
    renderLayout();
    const win = frameWin();
    await ready(win);
    await point(layoutIds().h1, win, { rect: LINE });
    expectBarAt(want);
  });
});

// ── Fill (brief, B7) ──────────────────────────────────────────────────────────

describe('SlideStage selection bar: Fill (B7)', () => {
  it('fill applies to every selected element with one save', async () => {
    useClock();
    const { commits } = renderLayout();
    const win = frameWin();
    await ready(win);
    const { card, northH3, card2 } = layoutIds();
    // Every item, the card's own h3 (inside a selected item) included.
    await point(card, win, { rect: BOX_RECT });
    await additive(northH3, win);
    await additive(card2, win);
    const spy = vi.spyOn(win, 'postMessage');
    openPicker('fill');
    expect(applyPosts(spy)).toEqual([]);

    const filled = (hex: string) =>
      sortedItems([
        { pointId: card, style: `padding:12px; background-color: ${hex}`, hand: 'background-color' },
        { pointId: northH3, style: `background-color: ${hex}`, hand: 'background-color' },
        { pointId: card2, style: `background-color: ${hex}`, hand: 'background-color' },
      ]);
    pick('fill', '#010203');
    expect(applyPosts(spy)).toHaveLength(1);
    expect(applyItems(applyPosts(spy)[0])).toEqual(filled('#010203'));
    expect(applyPosts(spy)[0].root).toBeUndefined();
    expect(commits.fn).not.toHaveBeenCalled();

    advance(300);
    pick('fill', '#ffffff');
    expect(applyPosts(spy)).toHaveLength(2);
    expect(applyItems(applyPosts(spy)[1])).toEqual(filled('#ffffff'));
    // The picker stays open through a burst.
    expect(picker('fill')).not.toBeNull();

    // One save, 600 ms after the last pick.
    advance(599);
    expect(commits.fn).not.toHaveBeenCalled();
    advance(1);
    expect(commits.fn).toHaveBeenCalledTimes(1);
    expectSlide(
      commits.html(0),
      withHand(LAYOUT_0, [
        CARD('padding:12px; background-color: #ffffff', 'background-color'),
        NORTH_H3('background-color: #ffffff', 'background-color'),
        CARD2('background-color: #ffffff', 'background-color'),
      ]),
    );
    advance(5000);
    expect(commits.fn).toHaveBeenCalledTimes(1);
    expect(measurePosts(spy)).toEqual([]);
  });

  it('No fill writes transparent and No border writes border-style: none on every item, with no measure; picks within 600 ms of each other are one save (B7, B8)', async () => {
    useClock();
    const { commits } = renderLayout();
    const win = frameWin();
    await ready(win);
    const { card, li2 } = layoutIds();
    await point(card, win, { rect: BOX_RECT });
    await additive(li2, win);
    const spy = vi.spyOn(win, 'postMessage');

    openPicker('fill');
    tap(inPicker('fill', 'selection-no-fill'));
    expect(applyItems(applyPosts(spy).at(-1)!)).toEqual(
      sortedItems([
        { pointId: card, style: 'padding:12px; background-color: transparent', hand: 'background-color' },
        { pointId: li2, style: 'background-color: transparent', hand: 'background-color' },
      ]),
    );
    advance(300);
    openPicker('border');
    tap(inPicker('border', 'selection-no-border'));
    expect(applyItems(applyPosts(spy).at(-1)!)).toEqual(
      sortedItems([
        { pointId: card, style: 'padding:12px; background-color: transparent; border-style: none', hand: 'background-color border-style' },
        { pointId: li2, style: 'background-color: transparent; border-style: none', hand: 'background-color border-style' },
      ]),
    );
    expect(measurePosts(spy)).toEqual([]);

    advance(599);
    expect(commits.fn).not.toHaveBeenCalled();
    advance(1);
    expect(commits.fn).toHaveBeenCalledTimes(1);
    expectSlide(
      commits.html(0),
      withHand(LAYOUT_0, [
        CARD('padding:12px; background-color: transparent; border-style: none', 'background-color border-style'),
        { sel: 'li', i: 1, style: 'background-color: transparent; border-style: none', hand: 'background-color border-style' },
      ]),
    );
  });

  it('a burst of picks is one undo step: ⌘Z after it restores the slide from before the burst (B7, U5, spec §6.9)', async () => {
    useClock();
    const { commits } = renderLayout();
    const win = frameWin();
    await ready(win);
    const { card, card2 } = layoutIds();
    await point(card, win, { rect: BOX_RECT });
    await additive(card2, win);
    openPicker('fill');
    pick('fill', '#010203');
    advance(200);
    // A typed hex applies on Enter, like a swatch.
    const hex = pickerHex('fill');
    fireEvent.change(hex, { target: { value: '00A972' } });
    fireEvent.keyDown(hex, { key: 'Enter' });
    advance(600);
    expect(commits.fn).toHaveBeenCalledTimes(1);
    expectSlide(
      commits.html(0),
      withHand(LAYOUT_0, [
        CARD('padding:12px; background-color: #00a972', 'background-color'),
        CARD2('background-color: #00a972', 'background-color'),
      ]),
    );

    await undoKey(win);
    expect(commits.fn).toHaveBeenCalledTimes(2);
    expectSlide(commits.html(1), LAYOUT_0);
    await undoKey(frameWin());
    expect(commits.fn).toHaveBeenCalledTimes(2);
  });
});

// ── Border (brief, B8) ────────────────────────────────────────────────────────

describe('SlideStage selection bar: Border (B8)', () => {
  it('a border on a borderless box adds 1 px solid', async () => {
    useClock();
    const { commits } = renderLayout();
    const win = frameWin();
    await ready(win);
    const { card, card2 } = layoutIds();
    await point(card, win, { rect: BOX_RECT });
    await additive(card2, win);
    const spy = vi.spyOn(win, 'postMessage');
    openPicker('border');
    pick('border', '#010203');

    // The frame is asked for every item's border first; nothing changes until it answers.
    const asked = measurePosts(spy);
    expect(asked).toHaveLength(1);
    expect([...(asked[0].ids as string[])].sort()).toEqual([card, card2].sort());
    expect(applyPosts(spy)).toEqual([]);
    advance(1000);
    expect(commits.fn).not.toHaveBeenCalled();

    await answer(
      asked[0].seq as number,
      [
        mItem(card, BOX_RECT, { border: { width: 0, style: 'none' } }),
        mItem(card2, BOX_RECT, { border: { width: 2, style: 'solid' } }),
      ],
      win,
    );
    expect(applyPosts(spy)).toHaveLength(1);
    expect(applyItems(applyPosts(spy)[0])).toEqual(
      sortedItems([
        {
          pointId: card,
          style: 'padding:12px; border-color: #010203; border-width: 1px; border-style: solid',
          hand: 'border-color border-width border-style',
        },
        { pointId: card2, style: 'border-color: #010203', hand: 'border-color' },
      ]),
    );
    expect(commits.fn).not.toHaveBeenCalled();
    advance(600);
    expect(commits.fn).toHaveBeenCalledTimes(1);
    expectSlide(
      commits.html(0),
      withHand(LAYOUT_0, [
        CARD('padding:12px; border-color: #010203; border-width: 1px; border-style: solid', 'border-color border-width border-style'),
        CARD2('border-color: #010203', 'border-color'),
      ]),
    );
  });

  it('1 px solid goes with the colour when the measured border style is none or its width is 0, and never otherwise (B8)', async () => {
    useClock();
    const { commits } = renderLayout();
    const win = frameWin();
    await ready(win);
    const { card, card2, h1 } = layoutIds();
    const logo = frameId('img.logo');
    await point(card, win, { rect: BOX_RECT });
    await additive(card2, win);
    await additive(h1, win);
    await additive(logo, win);
    const spy = vi.spyOn(win, 'postMessage');
    openPicker('border');
    pick('border', '#ffffff');
    await answer(
      lastSeq(measurePosts(spy)),
      [
        mItem(card, BOX_RECT, { border: { width: 3, style: 'none' } }),
        mItem(card2, BOX_RECT, { border: { width: 0, style: 'solid' } }),
        mItem(h1, BOX_RECT, { border: { width: 2, style: 'dashed' } }),
        mItem(logo, BOX_RECT, { border: { width: 1, style: 'solid' } }),
      ],
      win,
    );
    advance(600);
    expect(commits.fn).toHaveBeenCalledTimes(1);
    const NEW_BORDER = 'border-color: #ffffff; border-width: 1px; border-style: solid';
    expectSlide(
      commits.html(0),
      withHand(LAYOUT_0, [
        CARD(`padding:12px; ${NEW_BORDER}`, 'border-color border-width border-style'),
        CARD2(NEW_BORDER, 'border-color border-width border-style'),
        { sel: 'h1', style: 'border-color: #ffffff', hand: 'border-color' },
        { sel: 'img.logo', style: 'border-color: #ffffff', hand: 'border-color' },
      ]),
    );
  });

  const stale: Array<{
    name: string;
    between: (ctx: { win: Window; update: (patch: Partial<StageProps>) => void }) => Promise<void>;
    /** The answer leaves out the second card. */
    partial?: boolean;
  }> = [
    { name: 'a box opened on the slide', between: ({ win }) => start(TITLE, 'text', win) },
    {
      name: 'the Ask Tellr input opened',
      between: async () => {
        openAsk();
      },
    },
    {
      name: "the slide's record rebuilt from a new deck (an AI turn), the same frame on screen",
      between: async ({ win, update }) => {
        update({ slides: deck({ 'slide-0': REWORDED }) });
        await ready(win);
      },
    },
    {
      name: 'layout mode turned off',
      between: async ({ update }) => {
        update({ layoutTools: false });
      },
    },
    { name: 'an answer missing a selected item', between: async () => {}, partial: true },
  ];

  it.each(stale)('a border answer changes nothing and saves nothing after $name (B8)', async ({ between, partial }) => {
    useClock();
    const { commits, update } = renderLayout();
    const win = frameWin();
    await ready(win);
    const { card, card2 } = layoutIds();
    await point(card, win, { rect: BOX_RECT });
    await additive(card2, win);
    const spy = vi.spyOn(win, 'postMessage');
    openPicker('border');
    pick('border', '#010203');
    const asked = measurePosts(spy);
    expect(asked).toHaveLength(1);

    await between({ win, update });
    const items = [mItem(card, BOX_RECT), mItem(card2, BOX_RECT)].filter((m) => !partial || m.pointId === card);
    await answer(asked[0].seq as number, items, win);
    advance(2000);
    expect(applyPosts(spy)).toEqual([]);
    expect(commits.fn).not.toHaveBeenCalled();
  });

  it('a newer border pick, or a stacking measure, supersedes a pending border pick: its answer then does nothing (B8)', async () => {
    useClock();
    const { commits } = renderLayout();
    const win = frameWin();
    await ready(win);
    const { card } = layoutIds();
    await point(card, win, { rect: BOX_RECT });
    const spy = vi.spyOn(win, 'postMessage');
    openPicker('border');
    pick('border', '#010203');
    pick('border', '#ffffff');
    expect(measurePosts(spy)).toHaveLength(2);
    const [first, second] = measurePosts(spy);
    await answer(first.seq as number, [mItem(card, BOX_RECT)], win);
    expect(applyPosts(spy)).toEqual([]);
    await answer(second.seq as number, [mItem(card, BOX_RECT)], win);
    const WHITE = 'padding:12px; border-color: #ffffff; border-width: 1px; border-style: solid';
    expect(applyItems(applyPosts(spy)[0])).toEqual([{ pointId: card, style: WHITE, hand: 'border-color border-width border-style' }]);
    advance(600);
    expect(commits.fn).toHaveBeenCalledTimes(1);
    expectSlide(commits.html(0), withHand(LAYOUT_0, [CARD(WHITE, 'border-color border-width border-style')]));

    // A pick, then Bring to front before its answer: the pick's answer does nothing, the stacking one stacks.
    pick('border', '#010203');
    const pickSeq = lastSeq(measurePosts(spy));
    tap(barButton('selection-front'));
    const stackSeq = lastSeq(measurePosts(spy));
    expect(stackSeq).not.toBe(pickSeq);
    await answer(pickSeq, [mItem(card, BOX_RECT)], win);
    expect(applyPosts(spy)).toHaveLength(1);
    await answer(stackSeq, [mItem(card, BOX_RECT, { position: 'static' })], win);
    expect(commits.fn).toHaveBeenCalledTimes(2);
    expectSlide(
      commits.html(1),
      withHand(LAYOUT_0, [CARD(`${WHITE}; position: relative; z-index: 1`, 'border-color border-width border-style position z-index')]),
    );
    advance(2000);
    expect(commits.fn).toHaveBeenCalledTimes(2);
  });
});

// ── Duplicate and charts (B9) ─────────────────────────────────────────────────

describe('SlideStage selection bar: Duplicate and charts (B9)', () => {
  it("Duplicate is disabled, titled \"Charts can't be duplicated.\", while a selected element is or holds a canvas; enabled, titled Duplicate, otherwise (B9, B2a)", async () => {
    const { commits } = renderLayout({ slides: chartDeck() });
    const win = frameWin();
    await ready(win);
    const spy = vi.spyOn(win, 'postMessage');
    const dup = () => barButton('selection-duplicate');
    const disabled = (label: string) => {
      expect(dup(), label).toBeDisabled();
      expect(dup(), label).toHaveAttribute('title', "Charts can't be duplicated.");
      // B2a: its name stays its copy.
      expect(dup(), label).toHaveAccessibleName('Duplicate');
    };
    const enabled = (label: string) => {
      expect(dup(), label).toBeEnabled();
      expect(dup(), label).toHaveAttribute('title', 'Duplicate');
      expect(dup(), label).toHaveAccessibleName('Duplicate');
    };

    // A box holding a canvas.
    await point(frameId('.chart-a'), win, { rect: RECT });
    disabled('a box holding a canvas');
    tap(dup());
    expect(measurePosts(spy)).toEqual([]);
    // The canvas itself.
    await point(frameId('canvas#bare'), win, { rect: RECT });
    disabled('the canvas');
    // The heading: enabled.
    const h2 = frameId('h2');
    await point(h2, win, { rect: RECT });
    enabled('the heading');
    // The heading and a chart: disabled; the chart taken out again: enabled.
    await additive(frameId('.chart-b'), win);
    disabled('the heading and a chart');
    await additive(frameId('.chart-b'), win);
    enabled('the heading again');

    tap(dup());
    expect(measurePosts(spy).map((m) => m.ids)).toEqual([[h2]]);
    await answer(lastSeq(measurePosts(spy)), [mItem(h2, RECT)], win);
    expect(commits.fn).toHaveBeenCalledTimes(1);
  });
});

// ── the other buttons (B11, B12) ──────────────────────────────────────────────

describe('SlideStage selection bar: Duplicate, Bring to front, Send to back and Delete (B11, B12)', () => {
  const H1_COPY =
    '<h1 style="box-sizing: border-box; margin: 0px; width: 600px; height: 60px; position: absolute; left: 56px; top: 46px" ' +
    'data-tellr-hand-made="copy" data-tellr-hand="width height position left top">Quarterly review</h1>';
  const H1_SPACER =
    '<h1 data-tellr-hand-made="spacer" aria-hidden="true" style="visibility: hidden; box-sizing: border-box; ' +
    'margin: 0px 0px 0px 0px; width: 600px; height: 60px; flex: none" data-tellr-hand="width height flex"></h1>';

  it.each([
    [
      'Bring to front',
      'selection-front',
      { position: 'static' as const },
      withHand(LAYOUT_0, [{ sel: 'h1', style: 'position: relative; z-index: 1', hand: 'position z-index' }]),
    ],
    [
      'Send to back',
      'selection-back',
      { position: 'static' as const },
      withHand(LAYOUT_0, [
        { sel: 'h1', style: 'position: relative; z-index: -1', hand: 'position z-index' },
        { sel: '.slide', style: 'isolation: isolate', hand: 'isolation' },
      ]),
    ],
    ['Duplicate', 'selection-duplicate', { offset: { left: 40, top: 30 }, size: { width: 600, height: 60 } }, inRoot(LAYOUT_0, H1_COPY)],
    ['Delete', 'selection-delete', { size: { width: 600, height: 60 } }, LAYOUT_0.replace('<h1>Quarterly review</h1>', H1_SPACER)],
  ])("%s runs the stage's own op on the set, armed or not: the frame measures the set, and its answer saves the op's result (B11)", async (_name, testId, over, expected) => {
    const { commits } = renderLayout();
    const win = frameWin();
    await ready(win);
    const { h1 } = layoutIds();
    // A text click's set: pointed, not armed.
    await point(h1, win, { rect: H1_RECT });
    await start(TITLE, 'text', win);
    await end(TITLE, win);
    const spy = vi.spyOn(win, 'postMessage');
    // Not armed: the Delete key does nothing.
    await key('Delete', win);
    expect(measurePosts(spy)).toEqual([]);

    tap(barButton(testId));
    expect(measurePosts(spy).map((m) => m.ids)).toEqual([[h1]]);
    expect(commits.fn).not.toHaveBeenCalled();
    await answer(lastSeq(measurePosts(spy)), [mItem(h1, H1_RECT, over)], win);
    expect(commits.fn).toHaveBeenCalledTimes(1);
    expectSlide(commits.html(0), expected);
  });

  it('a key typed on a bar button reaches the stage root: an armed arrow there nudges and is default-prevented (B12)', async () => {
    useClock();
    const { commits } = renderLayout();
    const win = frameWin();
    await ready(win);
    await point(layoutIds().card, win, { rect: BOX_RECT });
    const button = barButton('selection-front');
    act(() => button.focus());
    expect(fireEvent.keyDown(button, { key: 'ArrowRight' })).toBe(false);
    advance(600);
    expect(commits.fn).toHaveBeenCalledTimes(1);
    expectSlide(commits.html(0), CARD_AT('1px 0px'));
  });
});

// ── the pickers' colour (B10) ─────────────────────────────────────────────────

describe('SlideStage selection bar: the pickers open on the shared hand colour (B10)', () => {
  it("Fill and Border open on the hand colour every selected element carries; on none when they differ, one has none, or it is the deck's own", async () => {
    renderLayout({ slides: deck({ 'slide-0': FILLED }) });
    const win = frameWin();
    await ready(win);
    const { card, card2, h1 } = layoutIds();
    await point(card, win, { rect: BOX_RECT });
    await additive(card2, win);
    openPicker('fill');
    expect(pickerHex('fill').value).toBe('FF3621');
    openPicker('border');
    expect(pickerHex('border').value).toBe('1B3139');

    const others: Array<[string, string]> = [
      [frameId('.card h3', 1), 'a different hand fill'],
      [h1, 'no fill'],
      [frameId('img.logo'), "the deck's own fill"],
    ];
    for (const [other, label] of others) {
      await point(card, win, { rect: BOX_RECT });
      await additive(other, win);
      openPicker('fill');
      expect(pickerHex('fill').value, label).toBe('000000');
      openPicker('border');
      expect(pickerHex('border').value, label).toBe('000000');
    }
  });

  it('after a pick, the picker opened again shows the colour now stored (B10)', async () => {
    useClock();
    renderLayout();
    const win = frameWin();
    await ready(win);
    const { card, h1 } = layoutIds();
    await point(card, win, { rect: BOX_RECT });
    await additive(h1, win);
    openPicker('fill');
    expect(pickerHex('fill').value).toBe('000000');
    pick('fill', '#010203');
    tap(barButton('selection-fill'));
    expect(picker('fill')).toBeNull();
    openPicker('fill');
    expect(pickerHex('fill').value).toBe('010203');
    // Saved or not yet, the stage's slide is what the picker reads.
    advance(600);
    tap(barButton('selection-fill'));
    openPicker('fill');
    expect(pickerHex('fill').value).toBe('010203');
  });
});

// ── keys while a picker is open (B4, test 10, Review Focus 5) ─────────────────

describe('SlideStage selection bar: keys while a picker is open (B4)', () => {
  const KEYS: KeyboardEventInit[] = [
    { key: 'Backspace' },
    { key: 'Delete' },
    { key: 'z', metaKey: true },
    { key: 'z', ctrlKey: true },
    { key: 'Z', metaKey: true, shiftKey: true },
    { key: 'y', ctrlKey: true },
    { key: 'd', metaKey: true },
    { key: 'd', ctrlKey: true },
    { key: 'ArrowRight' },
    { key: 'ArrowLeft', shiftKey: true },
    { key: 'ArrowDown' },
    { key: 'ArrowUp' },
    { key: 'PageDown' },
    { key: 'End' },
  ];

  it("test 10: Backspace, Delete, ⌘Z, ⌘D and an arrow typed in the open picker's hex field (or on its swatches and buttons) with an armed set: no measure, no save, no nudge, no page, set kept", async () => {
    useClock();
    const { commits } = renderLayout();
    const win = frameWin();
    await ready(win);
    const { card } = layoutIds();
    const spy = vi.spyOn(win, 'postMessage');
    await point(card, win, { rect: BOX_RECT });
    // A hand edit first, so ⌘Z has a step to undo; the set is armed.
    await change([{ pointId: card, rect: BOX_RECT, styles: { translate: '13px -3px' } }], win);
    expect(commits.fn).toHaveBeenCalledTimes(1);
    await commits.settle(0, SAVED());
    const before = { measures: measurePosts(spy).length, applies: applyPosts(spy).length, pointed: pointedPosts(spy).length };

    openPicker('fill');
    const windowKeys = vi.fn();
    window.addEventListener('keydown', windowKeys);
    try {
      for (const init of KEYS) {
        // The field keeps its own default action (typing, Backspace, its own undo).
        expect(fireEvent.keyDown(pickerHex('fill'), init), `${JSON.stringify(init)} in the hex field`).toBe(true);
      }
      for (const testId of ['color-swatch-010203', 'selection-no-fill', 'color-alpha-input']) {
        for (const init of KEYS) fireEvent.keyDown(inPicker('fill', testId), init);
      }
      advance(2000);
      // Nor does the viewer's window listener see them (no paging).
      expect(windowKeys).not.toHaveBeenCalled();
    } finally {
      window.removeEventListener('keydown', windowKeys);
    }
    expect(measurePosts(spy)).toHaveLength(before.measures);
    expect(applyPosts(spy)).toHaveLength(before.applies);
    expect(pointedPosts(spy)).toHaveLength(before.pointed);
    expect(commits.fn).toHaveBeenCalledTimes(1);
    expect(position()).toHaveTextContent('1 / 3');
    expect(picker('fill')).not.toBeNull();
    expect(selectionBar()).not.toBeNull();
    expect(askButton()).not.toBeNull();

    // Control: the picker closed, ⌘Z on the stage root undoes the drag.
    fireEvent.keyDown(pickerHex('fill'), { key: 'Escape' });
    expect(picker('fill')).toBeNull();
    act(() => stage().focus());
    expect(fireEvent.keyDown(stage(), { key: 'z', metaKey: true })).toBe(false);
    expect(commits.fn).toHaveBeenCalledTimes(2);
    expectSlide(commits.html(1), LAYOUT_0);
  });

  it('Escape with a picker open closes only the picker, wherever focus is; the set and the bar stay. With none open, Escape on the stage root clears the set as before (B4)', async () => {
    renderLayout();
    const win = frameWin();
    await ready(win);
    await point(layoutIds().card, win, { rect: BOX_RECT });

    // Focus on the stage root.
    openPicker('fill');
    act(() => stage().focus());
    expect(fireEvent.keyDown(stage(), { key: 'Escape' })).toBe(false);
    expect(picker('fill')).toBeNull();
    expect(selectionBar()).not.toBeNull();
    expect(askButton()).not.toBeNull();

    // Focus in the picker's field.
    openPicker('border');
    expect(fireEvent.keyDown(pickerHex('border'), { key: 'Escape' })).toBe(false);
    expect(picker('border')).toBeNull();
    expect(selectionBar()).not.toBeNull();

    // Focus on a bar button.
    openPicker('fill');
    const trigger = barButton('selection-fill');
    act(() => trigger.focus());
    expect(fireEvent.keyDown(trigger, { key: 'Escape' })).toBe(false);
    expect(picker('fill')).toBeNull();
    expect(selectionBar()).not.toBeNull();
    expect(askButton()).not.toBeNull();

    // No picker open: Escape on the stage root clears the set, and the bar goes with it.
    act(() => stage().focus());
    expect(fireEvent.keyDown(stage(), { key: 'Escape' })).toBe(true);
    expect(selectionBar()).toBeNull();
    expect(askButton()).toBeNull();
  });

  it('Escape typed in the frame keeps its meaning with a picker open: the set clears, and the bar and its picker go (B4)', async () => {
    renderLayout();
    const win = frameWin();
    await ready(win);
    await point(layoutIds().card, win, { rect: BOX_RECT });
    openPicker('fill');
    await key('Escape', win);
    expect(askButton()).toBeNull();
    expect(selectionBar()).toBeNull();
    expect(picker('fill')).toBeNull();
  });
});

// ── a picker and the selection (B5) ───────────────────────────────────────────

describe('SlideStage selection bar: a picker and the selection (B5)', () => {
  it('a new selection closes an open picker; a nudge, a pick or a point at the same element keeps it open', async () => {
    useClock();
    renderLayout();
    const win = frameWin();
    await ready(win);
    const { card, card2, li2 } = layoutIds();
    await point(card, win, { rect: BOX_RECT });
    openPicker('fill');
    await key('ArrowRight', win);
    expect(picker('fill')).not.toBeNull();
    pick('fill', '#010203');
    expect(picker('fill')).not.toBeNull();
    await point(card, win, { rect: BOX_RECT });
    expect(picker('fill')).not.toBeNull();

    await additive(card2, win);
    expect(picker('fill')).toBeNull();
    expect(selectionBar()).not.toBeNull();
    openPicker('border');
    await point(li2, win);
    expect(picker('border')).toBeNull();
    expect(selectionBar()).not.toBeNull();
  });
});

// ── measured again after undo and redo (B13, closes Addendum (Task 8) M2) ─────

describe('SlideStage selection bar: the set is measured again after undo and redo (B13)', () => {
  const LEFT_AT: Rect = { x: 100, y: 200, width: 200, height: 150 };
  /** Its right edge is the slide's. */
  const EDGE_AT: Rect = { x: 1080, y: 200, width: 200, height: 150 };

  it("after ⌘Z the rebuilt frame's edit-ready asks it to measure the set, and the answer's rects are used: an arrow then nudges instead of meeting the stale clamp", async () => {
    useClock();
    const tracker = trackFramePosts();
    const { commits } = renderLayout();
    const win = frameWin();
    await ready(win);
    const { card } = layoutIds();
    await point(card, win, { rect: LEFT_AT });
    await change([{ pointId: card, rect: EDGE_AT, styles: { translate: '780px 0px' } }], win);
    expect(commits.fn).toHaveBeenCalledTimes(1);
    // At the slide's right edge, ArrowRight moves nothing.
    await key('ArrowRight', win);
    advance(1000);
    expect(commits.fn).toHaveBeenCalledTimes(1);

    tracker.clear();
    await undoKey(win);
    expect(commits.fn).toHaveBeenCalledTimes(2);
    expectSlide(commits.html(1), LAYOUT_0);
    const now = frameWin();
    expect(now === win).toBe(false);
    expect(tracker.of('tellr:edit-measure')).toEqual([]);
    await ready(now);
    const asked = tracker.of('tellr:edit-measure', now);
    expect(asked).toEqual([{ type: 'tellr:edit-measure', seq: expect.any(Number), ids: [frameId('.card')] }]);
    await answer(asked[0].seq as number, [mItem(frameId('.card'), LEFT_AT)], now);
    // The mark is spent: another edit-ready from that frame asks for nothing.
    await ready(now);
    expect(tracker.of('tellr:edit-measure', now)).toHaveLength(1);

    await key('ArrowRight', now);
    expect(position()).toHaveTextContent('1 / 3');
    advance(600);
    expect(commits.fn).toHaveBeenCalledTimes(3);
    expectSlide(commits.html(2), CARD_AT('1px 0px'));
  });

  it("after ⌘⇧Z too: the redone slide's frame measures the set on its edit-ready, and the answer's rects are used", async () => {
    useClock();
    const tracker = trackFramePosts();
    const { commits } = renderLayout();
    let now = frameWin();
    await ready(now);
    const { card } = layoutIds();
    await point(card, now, { rect: LEFT_AT });
    await change([{ pointId: card, rect: EDGE_AT, styles: { translate: '780px 0px' } }], now);
    await undoKey(now);
    now = frameWin();
    await ready(now);
    await answer(lastSeq(tracker.of('tellr:edit-measure', now)), [mItem(frameId('.card'), LEFT_AT)], now);

    tracker.clear();
    await redoKey(now);
    expect(commits.fn).toHaveBeenCalledTimes(3);
    expectSlide(commits.html(2), CARD_AT('780px 0px'));
    now = frameWin();
    await ready(now);
    const asked = tracker.of('tellr:edit-measure', now);
    expect(asked).toEqual([{ type: 'tellr:edit-measure', seq: expect.any(Number), ids: [frameId('.card')] }]);
    await answer(asked[0].seq as number, [mItem(frameId('.card'), EDGE_AT)], now);
    // Back at the edge: Right moves nothing, Left moves it.
    await key('ArrowRight', now);
    advance(1000);
    expect(commits.fn).toHaveBeenCalledTimes(3);
    await key('ArrowLeft', now);
    advance(600);
    expect(commits.fn).toHaveBeenCalledTimes(4);
    expectSlide(commits.html(3), CARD_AT('779px 0px'));
  });

  it("only undo and redo mark it: paging away before the rebuilt frame is ready clears the mark, and an op's rebuilt frame or a frame shown again by paging measures nothing (B13)", async () => {
    const tracker = trackFramePosts();
    const { commits } = renderLayout();
    let now = frameWin();
    await ready(now);
    const { card } = layoutIds();
    await point(card, now, { rect: BOX_RECT });
    await change([{ pointId: card, rect: BOX_RECT, styles: { translate: '13px -3px' } }], now);
    // ⌘Z, then paging away before the rebuilt frame says edit-ready: back again, nothing is measured.
    await undoKey(now);
    expect(commits.fn).toHaveBeenCalledTimes(2);
    nextSlide();
    await ready(frameWin());
    prevSlide();
    now = frameWin();
    await ready(now);
    // The set is kept (remapped), so a measure would have had something to ask for.
    expect(selectionBar()).not.toBeNull();
    expect(tracker.of('tellr:edit-measure', now)).toEqual([]);

    // An op's rebuilt frame: its result is selected (U11), and nothing is measured.
    const shown = frameId('.card');
    tap(barButton('selection-duplicate'));
    await answer(
      lastSeq(tracker.of('tellr:edit-measure', now)),
      [mItem(shown, BOX_RECT, { offset: { left: 300, top: 200 }, size: { width: 200, height: 150 } })],
      now,
    );
    expect(commits.fn).toHaveBeenCalledTimes(3);
    now = frameWin();
    await ready(now);
    expect(naming(tracker.of('tellr:edit-pointed', now))).toHaveLength(1);
    expect(tracker.of('tellr:edit-measure', now)).toEqual([]);

    // Paged away and back: the set is kept, and nothing is measured.
    nextSlide();
    await ready(frameWin());
    prevSlide();
    now = frameWin();
    await ready(now);
    expect(selectionBar()).not.toBeNull();
    expect(tracker.of('tellr:edit-measure', now)).toEqual([]);
  });
});

// ── focus after Escape closes a picker (Task 9 review) ────────────────────────

describe('SlideStage selection bar: focus after Escape closes a picker (Task 9 review)', () => {
  // A swatch click (Chrome focuses a clicked button) or a typed hex puts focus in the portalled
  // panel. When Escape closes the panel, that focus must not fall to the page: the stage root
  // would never see the next key there, so an armed arrow would page the slide away (spec §6.6)
  // and ⌘Z would undo nothing (§6.9). It goes back to the picker's button, inside the stage root.
  it.each([
    ['the hex field', 'color-hex-input'],
    ['a swatch', 'color-swatch-010203'],
    ['the No fill button', 'selection-no-fill'],
  ])('focus in %s: Escape hands it to the Fill button, so the next arrow nudges the armed set', async (_label, testId) => {
    useClock();
    const { commits } = renderLayout();
    const win = frameWin();
    await ready(win);
    await point(layoutIds().card, win, { rect: BOX_RECT });
    openPicker('fill');
    const inside = inPicker('fill', testId);
    act(() => inside.focus());
    expect(document.activeElement).toBe(inside);
    fireEvent.keyDown(inside, { key: 'Escape' });
    expect(picker('fill')).toBeNull();
    expect(document.activeElement).toBe(barButton('selection-fill'));

    expect(fireEvent.keyDown(document.activeElement as Element, { key: 'ArrowRight' })).toBe(false);
    advance(600);
    expect(commits.fn).toHaveBeenCalledTimes(1);
    expectSlide(commits.html(0), CARD_AT('1px 0px'));
  });

  it('after a pick and Escape, ⌘Z typed where focus is undoes the pick', async () => {
    useClock();
    const { commits } = renderLayout();
    const win = frameWin();
    await ready(win);
    await point(layoutIds().card, win, { rect: BOX_RECT });
    openPicker('fill');
    const field = pickerHex('fill');
    act(() => field.focus());
    fireEvent.change(field, { target: { value: '00A972' } });
    fireEvent.keyDown(field, { key: 'Enter' });
    fireEvent.keyDown(field, { key: 'Escape' });
    expect(picker('fill')).toBeNull();
    advance(600);
    expect(commits.fn).toHaveBeenCalledTimes(1);
    await commits.settle(0, SAVED());

    expect(fireEvent.keyDown(document.activeElement as Element, { key: 'z', metaKey: true })).toBe(false);
    expect(commits.fn).toHaveBeenCalledTimes(2);
    expectSlide(commits.html(1), LAYOUT_0);
  });

  it('Escape with focus outside the panel (on the stage root) leaves focus where it is', async () => {
    renderLayout();
    const win = frameWin();
    await ready(win);
    await point(layoutIds().card, win, { rect: BOX_RECT });
    openPicker('border');
    act(() => stage().focus());
    fireEvent.keyDown(stage(), { key: 'Escape' });
    expect(picker('border')).toBeNull();
    expect(document.activeElement).toBe(stage());
  });
});

// ── Escape on a bar button (Task 9 review, I2 ruling) ─────────────────────────

describe('SlideStage selection bar: Escape on a bar button clears the set (Task 9 review, I2, spec §6.6)', () => {
  // Fill, Border, Bring to front and Send to back leave focus on their button (B12), and so does
  // Escape out of a picker (I1). Escape there, with no picker open, clears the set as Escape on the
  // stage root does, so arrows page again; focus goes to the stage root before the bar goes.
  it.each([
    'selection-fill',
    'selection-border',
    'selection-duplicate',
    'selection-front',
    'selection-back',
    'selection-delete',
  ])('Escape on %s: the set clears (the frame is told), the bar and Ask Tellr go, focus is on the stage root, and an arrow there is not the stage\'s', async (testId) => {
    useClock();
    const { commits } = renderLayout();
    const win = frameWin();
    await ready(win);
    const spy = vi.spyOn(win, 'postMessage');
    await point(layoutIds().card, win, { rect: BOX_RECT });
    const button = barButton(testId);
    act(() => button.focus());
    fireEvent.keyDown(button, { key: 'Escape' });
    expect(selectionBar()).toBeNull();
    expect(askButton()).toBeNull();
    expect(pointedPosts(spy).at(-1)).toEqual([]);
    expect(document.activeElement).toBe(stage());
    // Nothing selected: the arrow is not prevented (the viewer pages), and nothing moves or saves.
    expect(fireEvent.keyDown(stage(), { key: 'ArrowRight' })).toBe(true);
    advance(1000);
    expect(commits.fn).not.toHaveBeenCalled();
    expect(measurePosts(spy)).toEqual([]);
  });

  it('a pick, then Escape (the picker closes, focus on its button), then Escape again: the set clears', async () => {
    renderLayout();
    const win = frameWin();
    await ready(win);
    await point(layoutIds().card, win, { rect: BOX_RECT });
    openPicker('fill');
    const swatch = inPicker('fill', 'color-swatch-010203');
    act(() => swatch.focus());
    tap(swatch);
    fireEvent.keyDown(swatch, { key: 'Escape' });
    expect(picker('fill')).toBeNull();
    expect(selectionBar()).not.toBeNull();
    const focused = document.activeElement as Element;
    expect(focused).toBe(barButton('selection-fill'));
    fireEvent.keyDown(focused, { key: 'Escape' });
    expect(selectionBar()).toBeNull();
    expect(askButton()).toBeNull();
    expect(document.activeElement).toBe(stage());
  });

  it('Escape on the Ask Tellr button keeps its rule with the bar showing: the set is kept (Task 7, Y8)', async () => {
    renderLayout();
    const win = frameWin();
    await ready(win);
    await point(layoutIds().card, win, { rect: BOX_RECT });
    const ask = askButton()!;
    act(() => ask.focus());
    fireEvent.keyDown(ask, { key: 'Escape' });
    expect(askButton()).not.toBeNull();
    expect(selectionBar()).not.toBeNull();
  });
});

// ── no measure after an undo that empties the set (Task 9 review, M2, B13) ────

describe('SlideStage selection bar: an undo that empties the set measures nothing (Task 9 review, M2, B13)', () => {
  it("after ⌘Z undoes an add, the remapped set is empty, so the rebuilt frame's edit-ready asks for no measure", async () => {
    useClock();
    const tracker = trackFramePosts();
    const { commits, handle } = renderLayout();
    let now = frameWin();
    await ready(now);
    await run(() => handle().add('box'));
    await answer(lastSeq(tracker.of('tellr:edit-measure', now)), [], now);
    expect(commits.fn).toHaveBeenCalledTimes(1);
    now = frameWin();
    await ready(now);
    // The new box is the set, and the bar shows for it.
    expect(naming(tracker.of('tellr:edit-pointed', now))).toHaveLength(1);
    expect(selectionBar()).not.toBeNull();

    tracker.clear();
    await undoKey(now);
    expect(commits.fn).toHaveBeenCalledTimes(2);
    expectSlide(commits.html(1), LAYOUT_0);
    now = frameWin();
    await ready(now);
    expect(tracker.of('tellr:edit-pointed', now).at(-1)).toEqual({ type: 'tellr:edit-pointed', ids: [], handles: false });
    expect(selectionBar()).toBeNull();
    // B13: the mark is spent with nothing to measure, on this frame or any other.
    expect(tracker.of('tellr:edit-measure')).toEqual([]);
  });
});

// ── Retry after the failed hand save's record is gone ───────────────────────────────────────

describe("SlideStage hand layout: Retry of a hand save whose record was rebuilt or dropped", () => {
  const notSaved = () => screen.queryByTestId('stage-edit-status');
  const retryButton = () => screen.queryByTestId('stage-edit-retry');

  it("says the edit couldn't be reapplied and sends nothing once the AI rebuilt the slide", async () => {
    const onRetryConflict = vi.fn<(slideId: string) => void>();
    const { commits, update } = renderLayout({ onRetryConflict });
    const win = frameWin();
    await ready(win);
    await change([{ pointId: layoutIds().card, styles: { translate: '13px -3px' } }], win);
    await commits.settle(0, { status: 'failed' });
    expect(notSaved()).toHaveTextContent('Not saved');

    update({ slides: deck({ 'slide-0': AI_SLIDE }) });
    await ready(frameWin());
    fireEvent.click(retryButton()!);

    expect(onRetryConflict).toHaveBeenCalledTimes(1);
    expect(onRetryConflict).toHaveBeenCalledWith('slide-0');
    expect(commits.fn).toHaveBeenCalledTimes(1);
    expect(retryButton()).toBeNull();
    expectSlide(shownSlide(), AI_SLIDE);
  });

  it("says so too when a refused save dropped the record while another slide was on screen", async () => {
    useClock();
    const onRetryConflict = vi.fn<(slideId: string) => void>();
    const { commits } = renderLayout({ onRetryConflict });
    const win = frameWin();
    await ready(win);
    await change([{ pointId: layoutIds().card, styles: { translate: '13px -3px' } }], win);
    await commits.settle(0, { status: 'failed' });
    // A nudge goes when the user pages away, and the server refuses it: the record is dropped.
    await key('ArrowRight', win);
    nextSlide();
    expect(position()).toHaveTextContent('2 / 3');
    expect(commits.fn).toHaveBeenCalledTimes(2);
    await commits.settle(1, { status: 'rejected' });
    expect(notSaved()).toHaveTextContent('Not saved');

    fireEvent.click(retryButton()!);
    expect(onRetryConflict).toHaveBeenCalledTimes(1);
    expect(onRetryConflict).toHaveBeenCalledWith('slide-0');
    expect(commits.fn).toHaveBeenCalledTimes(2);
    expect(retryButton()).toBeNull();
  });

  it('still rebases the text edit the failed hand save carried, with one message', async () => {
    const onRetryConflict = vi.fn<(slideId: string) => void>();
    const { commits, update } = renderLayout({ onRetryConflict });
    const win = frameWin();
    await ready(win);
    await start(TITLE, 'text', win);
    await commit(TITLE, 'New title', win);
    await end(TITLE, win);
    await change([{ pointId: layoutIds().card, styles: { translate: '13px -3px' } }], win);
    expect(commits.fn).toHaveBeenCalledTimes(2);
    await commits.settle(0, { status: 'failed' });
    await commits.settle(1, { status: 'failed' });

    // The AI reworks another part of the slide: the title box still holds what it held.
    const AI_CARD = LAYOUT_0.replace('Up 4% on slide', 'Up 9% on slide');
    update({ slides: deck({ 'slide-0': AI_CARD }) });
    await ready(frameWin());
    fireEvent.click(retryButton()!);

    expect(onRetryConflict).toHaveBeenCalledTimes(1);
    expect(commits.fn).toHaveBeenCalledTimes(3);
    expectSlide(commits.html(2), withHand(AI_CARD, [{ sel: 'h1', style: null, hand: null, text: 'New title' }]));
  });

  it("gives one message when the failed hand save's text edit cannot be rebased either, and sends nothing", async () => {
    const onRetryConflict = vi.fn<(slideId: string) => void>();
    const { commits, update } = renderLayout({ onRetryConflict });
    const win = frameWin();
    await ready(win);
    await start(TITLE, 'text', win);
    await commit(TITLE, 'New title', win);
    await end(TITLE, win);
    await change([{ pointId: layoutIds().card, styles: { translate: '13px -3px' } }], win);
    await commits.settle(0, { status: 'failed' });
    await commits.settle(1, { status: 'failed' });

    // The AI rewrote the title too.
    update({ slides: deck({ 'slide-0': AI_SLIDE }) });
    await ready(frameWin());
    fireEvent.click(retryButton()!);

    expect(onRetryConflict).toHaveBeenCalledTimes(1);
    expect(commits.fn).toHaveBeenCalledTimes(2);
  });
});

// ── an undone text edit stays undone through Retry, and its saved undo settles it ──────────

describe('SlideStage hand layout: an undone text edit does not come back through Retry', () => {
  it('after ⌘Z undoes a text commit, a Retry after a rebuild never resends that text', async () => {
    const onRetryConflict = vi.fn<(slideId: string) => void>();
    const { commits, update } = renderLayout({ onRetryConflict });
    const win = frameWin();
    await ready(win);
    await point(layoutIds().h1, win);
    await start(TITLE, 'text', win);
    await commit(TITLE, 'New title', win);
    await end(TITLE, win);
    await commits.settle(0, SAVED());
    await undoKey(win);
    expect(commits.fn).toHaveBeenCalledTimes(2);
    expectSlide(commits.html(1), LAYOUT_0);
    await commits.settle(1, SAVED());

    // A later hand save fails; then the AI changes another part of the slide.
    const now = frameWin();
    await ready(now);
    await change([{ pointId: frameId('.card'), styles: { translate: '13px -3px' } }], now);
    expect(commits.fn).toHaveBeenCalledTimes(3);
    expect(commits.html(2)).not.toContain('New title');
    await commits.settle(2, { status: 'failed' });
    const AI_CARD = LAYOUT_0.replace('Up 4% on slide', 'Up 9% on slide');
    update({ slides: deck({ 'slide-0': AI_CARD }) });
    await ready(frameWin());

    fireEvent.click(screen.getByTestId('stage-edit-retry'));
    // The undone title is not on the slide, so Retry has nothing of it to put back.
    for (const [, html] of commits.fn.mock.calls.slice(3)) expect(html).not.toContain('New title');
    expect(commits.fn).toHaveBeenCalledTimes(3);
    expect(onRetryConflict).toHaveBeenCalledTimes(1);
  });

  it('a failed text commit, then ⌘Z saved: the chip shows Saved and offers no Retry', async () => {
    const { commits } = renderLayout();
    const win = frameWin();
    await ready(win);
    await point(layoutIds().h1, win);
    await start(TITLE, 'text', win);
    await commit(TITLE, 'New title', win);
    await end(TITLE, win);
    await commits.settle(0, { status: 'failed' });
    expect(screen.getByTestId('stage-edit-status')).toHaveTextContent('Not saved');

    await undoKey(win);
    expect(commits.fn).toHaveBeenCalledTimes(2);
    expectSlide(commits.html(1), LAYOUT_0);
    await commits.settle(1, SAVED());
    // The undo's save carried the whole slide the user went back to: nothing is left to retry.
    expect(screen.getByTestId('stage-edit-status')).toHaveTextContent('Saved');
    expect(screen.queryByTestId('stage-edit-retry')).toBeNull();
  });

  it('the same when the text save fails only after the undo was saved (answers out of order)', async () => {
    const { commits } = renderLayout();
    const win = frameWin();
    await ready(win);
    await point(layoutIds().h1, win);
    await start(TITLE, 'text', win);
    await commit(TITLE, 'New title', win);
    await end(TITLE, win);
    await undoKey(win);
    expect(commits.fn).toHaveBeenCalledTimes(2);
    await commits.settle(1, SAVED());
    await commits.settle(0, { status: 'failed' });
    expect(screen.getByTestId('stage-edit-status')).toHaveTextContent('Saved');
    expect(screen.queryByTestId('stage-edit-retry')).toBeNull();
  });
});
