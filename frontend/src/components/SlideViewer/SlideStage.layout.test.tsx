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
import { act, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi, type Mock } from 'vitest';
import { SlideStage, type TextCommitResult } from './SlideStage';
import { ViewerProvider } from '../../contexts/ViewerContext';
import { annotateEditableUnits, EDIT_ID_ATTR, stripEditAnnotations } from '../../services/inlineEdit';
import { annotatePointables, describePoint, POINT_ID_ATTR, type PointedElement } from '../../services/pointing';
import type { Slide } from '../../types/slide';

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
}

/** The stage, with a textarea outside it standing in for the chat box. */
function Harness(props: StageProps) {
  return (
    <div>
      <textarea aria-label="Chat input" />
      <ViewerProvider slideCount={props.slides.length}>
        <SlideStage {...props} />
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
  let current: StageProps = {
    slides: deck(),
    css: CSS,
    externalScripts: EXT,
    editable: true,
    onCommitText: commits.fn,
    onAsk: vi.fn<AskFn>(),
    onActivity: vi.fn<() => void>(),
    layoutTools: true,
    ...initial,
  };
  const r = render(<Harness {...current} />);
  return {
    commits,
    onAsk: current.onAsk as Mock<AskFn>,
    onActivity: current.onActivity as Mock<() => void>,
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
