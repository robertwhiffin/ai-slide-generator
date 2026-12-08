/**
 * Task 4: the viewer wires the editable stage, and the pop-up editor's entry point is gone.
 *
 * Contract: task-4-brief.md Step 1, as corrected by PLAN-CORRECTIONS C19, C21, C23 and the Task 2
 * and Task 3 addenda, plus the supervisor's task-4-rulings.md (S1-S6, T4-A1..T4-A9). Each test
 * names the item it pins.
 *
 * Harness:
 *   - The viewer renders the REAL SlideStage; nothing in the slide pane is mocked. The contract is
 *     the viewer and the stage together.
 *   - jsdom never loads srcdoc, so the edit bridge never runs (C22). Each bridge message is
 *     simulated with window.dispatchEvent(new MessageEvent('message', { data, source })), with
 *     `source` the stage frame's contentWindow, captured BEFORE any paging or deck change (a
 *     replaced frame's window is the source of a commit that arrives late).
 *   - The api module is mocked with importOriginal, so ApiError is the real class. A small fake
 *     server stands behind api.updateSlide and api.getSlides. Each PATCH waits until the test
 *     settles it; a resolved PATCH writes the html into the server's deck and answers the stored
 *     form `{ index, slide_id, html }`; getSlides returns a fresh copy of the server's deck.
 *   - Host keeps the viewer's props in state and feeds onSlideChange's deck back in as the
 *     slideDeck prop, as AppLayout does. A test changes props (readOnly, a session switch, a deck
 *     another user changed) through `v.set`, in one React update.
 *   - ToastProvider; localStorage is an in-memory stub (local Node 25/26 gives jsdom none); the
 *     feedback drawer starts closed; decks carry no content_hash, so auto-verification stays out.
 *
 * C21: today's stage document is built through the `reset` variable; this file never spells the
 * stage's own extraHeadStyle option literally (a Python parity scan counts that text).
 *
 * Movable boxes, Task 2 (PLAN-CORRECTIONS C4): a deck may carry a `version`. The fake server's
 * `setVersion` moves the stored deck's version (the save that just landed, or another writer), so
 * a refetch brings it; `sentCalls` reads all four updateSlide arguments, the fourth being the
 * expected version. api.insertSlide is mocked too, only so a test can start a later deck edit.
 */
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { useState } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi, type Mock } from 'vitest';
import { SlideViewer } from './SlideViewer';
import { ToastProvider } from '../../contexts/ToastContext';
import { api, ApiError } from '../../services/api';
import {
  annotateEditableUnits,
  EDIT_ID_ATTR,
  mergeUnitEdit,
  stripEditAnnotations,
} from '../../services/inlineEdit';
import { buildSlideDocument, SLIDE_PREVIEW_RESET_STYLE } from '../../services/slideDocument';
import { POINT_ID_ATTR } from '../../services/pointing';
import type { Slide, SlideDeck, StageElementRef } from '../../types/slide';
import type { DrawerCallbacks } from '../../types/finding';

vi.mock('../../services/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../services/api')>();
  return {
    ...actual,
    api: {
      getSlides: vi.fn(),
      updateSlide: vi.fn(),
      verifySlide: vi.fn(),
      insertSlide: vi.fn(),
    },
  };
});

class MemoryStorage implements Storage {
  private store = new Map<string, string>();
  get length() { return this.store.size; }
  clear() { this.store.clear(); }
  getItem(key: string) { return this.store.has(key) ? this.store.get(key)! : null; }
  key(i: number) { return Array.from(this.store.keys())[i] ?? null; }
  removeItem(key: string) { this.store.delete(key); }
  setItem(key: string, value: string) { this.store.set(key, String(value)); }
}

// ── fixtures ─────────────────────────────────────────────────────────────────

const H1 = '<div class="slide"><h1>Title 1</h1><p>Body 1</p></div>';
const H2 = '<div class="slide"><h1>Title 2</h1><p>Body 2</p></div>';
const H3 = '<div class="slide"><h1>Title 3</h1><p>Body 3</p></div>';

/** The unit id the editing model gives the element `selector` finds in `html`. */
function unitId(html: string, selector: string): string {
  const doc = new DOMParser().parseFromString(
    '<!DOCTYPE html><body>' + annotateEditableUnits(html).html,
    'text/html',
  );
  const id = doc.body.querySelector(selector)?.getAttribute(EDIT_ID_ATTR);
  if (id == null) throw new Error(`no unit for ${selector}`);
  return id;
}

/** Every fixture slide has the same shape, so one pair of ids serves all three. */
const TITLE = unitId(H1, 'h1');
const BODY = unitId(H1, 'p');

/** The html the stage sends for an edit (checked against the editing model below). */
const withTitle = (html: string, n: number, title: string) => html.replace(`Title ${n}`, title);
const withBody = (html: string, n: number, body: string) => html.replace(`Body ${n}`, body);

type SlideSpec = [slideId: string, html: string];

function deckOf(...specs: SlideSpec[]): SlideDeck {
  return {
    title: 'Deck',
    slide_count: specs.length,
    css: '.slide h1 { color: rgb(1, 2, 3); }',
    external_scripts: ['https://cdn.jsdelivr.net/npm/chart.js@4.4.0'],
    scripts: '',
    slides: specs.map(([slide_id, html], index) => ({ index, slide_id, html, scripts: '' })),
  };
}

const DECK = () => deckOf(['s1', H1], ['s2', H2], ['s3', H3]);

/** A deck as the server versions it (SessionSlideDeck.version, the optimistic-lock counter). */
const withVersion = (deck: SlideDeck, version: number): SlideDeck => ({ ...deck, version });

function clone<T>(value: T): T {
  return JSON.parse(JSON.stringify(value)) as T;
}

const reset = SLIDE_PREVIEW_RESET_STYLE;

/** Today's read-only stage document for a deck's slide (Global Constraints). */
function todayDoc(deck: SlideDeck, slide: Slide): string {
  return buildSlideDocument(slide.html, {
    css: deck.css,
    externalScripts: deck.external_scripts,
    scripts: slide.scripts || '',
    extraHeadStyle: reset,
  });
}

/** The editable stage document: today's options on the annotated html, plus the bridge. */
function editableDoc(deck: SlideDeck, slide: Slide): string {
  return buildSlideDocument(annotateEditableUnits(slide.html).html, {
    css: deck.css,
    externalScripts: deck.external_scripts,
    scripts: slide.scripts || '',
    extraHeadStyle: reset,
    includeEditBridge: true,
  });
}

const BUSY = (n: number) =>
  `Your edit to slide ${n} wasn't saved because the deck was busy or had changed. Showing the latest version.`;
const LOCKED = (n: number) =>
  `Your edit to slide ${n} wasn't saved because someone else is editing this deck.`;
const GONE = "Your edit wasn't saved because the slide was removed.";
const NO_PERMISSION = (n: number) =>
  `Your edit to slide ${n} wasn't saved because you don't have permission to edit this deck.`;
const REFUSED = (n: number) =>
  `Your edit to slide ${n} wasn't saved because the server could not accept it. Showing the latest version.`;
const LEFT = (n: number) => `Your edit to slide ${n} wasn't saved because you left the deck.`;
const NOT_REAPPLIED = (n: number) =>
  `Your edit to slide ${n} couldn't be reapplied because the slide changed. Retype it if you still want it.`;

// ── the fake server behind api.updateSlide / api.getSlides ──────────────────

interface PatchCall {
  index: number;
  html: string;
  sessionId: string;
  resolve: () => void;
  reject: (error: unknown) => void;
}

/**
 * The server's decks. A PATCH writes the slide that sat at `index` when it was sent, found by
 * slide_id when it lands, so a deck the test reorders meanwhile stays consistent.
 */
function fakeServer(decks: Record<string, SlideDeck>) {
  const store = new Map(Object.entries(decks).map(([id, d]) => [id, clone(d)]));
  const calls: PatchCall[] = [];
  vi.mocked(api.updateSlide).mockImplementation(
    (index: number, html: string, sessionId: string) =>
      new Promise<Slide>((resolve, reject) => {
        const target = store.get(sessionId)?.slides[index]?.slide_id;
        calls.push({
          index,
          html,
          sessionId,
          resolve: () => {
            const deck = store.get(sessionId);
            const at = deck ? deck.slides.findIndex((s) => s.slide_id === target) : -1;
            if (!deck || at < 0) throw new Error(`no slide ${index} in ${sessionId}`);
            deck.slides[at] = { ...deck.slides[at], html };
            // The stored form the real endpoint answers with (C19).
            resolve({ index, slide_id: target, html } as unknown as Slide);
          },
          reject,
        });
      }),
  );
  vi.mocked(api.getSlides).mockImplementation(async (sessionId: string) => ({
    session_id: sessionId,
    slide_deck: store.has(sessionId) ? clone(store.get(sessionId)!) : null,
  }));

  function call(i: number): PatchCall {
    const c = calls[i];
    if (!c) throw new Error(`api.updateSlide call #${i + 1} was never made`);
    return c;
  }

  return {
    /** Another user (or the agent) changed the stored deck. */
    set(sessionId: string, deck: SlideDeck) {
      store.set(sessionId, clone(deck));
    },
    /** The stored deck's version moves; its slides stay as they are. */
    setVersion(sessionId: string, version: number) {
      const deck = store.get(sessionId);
      if (!deck) throw new Error(`no deck for ${sessionId}`);
      deck.version = version;
    },
    async resolve(i: number) {
      await act(async () => {
        call(i).resolve();
        await flush();
      });
    },
    async reject(i: number, error: unknown) {
      await act(async () => {
        call(i).reject(error);
        await flush();
      });
    },
  };
}

// ── the host (AppLayout's part) ──────────────────────────────────────────────

const noop = () => undefined;
const callbacks: DrawerCallbacks = { onApplyFinding: noop, onDismissFinding: noop, onDiscussFinding: noop };

interface HostState {
  deck: SlideDeck;
  deckKey: string;
  sessionId: string | null;
  readOnly: boolean;
  withSlideChange: boolean;
  withSend: boolean;
  insertDisabled: boolean;
  imageGenerationAvailable: boolean;
  /** Movable boxes Task 7: pass onAskTellr (off by default, so every older test's props are today's). */
  withAsk?: boolean;
  /** Movable boxes Task 7: pass handLayoutTools (off by default). */
  handLayoutTools?: boolean;
}

type SendFn = (content: string, ctx?: { indices: number[]; slide_htmls: string[] }) => void;
type AskTellrFn = (message: string, elements: StageElementRef[]) => void;

interface Spies {
  onSlideChange: Mock<(deck: SlideDeck) => void>;
  onSendMessage: Mock<SendFn>;
  onVerificationComplete: Mock<() => void>;
  onStageActivity: Mock<() => void>;
  onAskTellr: Mock<AskTellrFn>;
}

function mount(initial: Partial<HostState> = {}) {
  const spies: Spies = {
    onSlideChange: vi.fn<(deck: SlideDeck) => void>(),
    onSendMessage: vi.fn<SendFn>(),
    onVerificationComplete: vi.fn<() => void>(),
    onStageActivity: vi.fn<() => void>(),
    onAskTellr: vi.fn<AskTellrFn>(),
  };
  const first: HostState = {
    deck: DECK(),
    deckKey: 'sess-1',
    sessionId: 'sess-1',
    readOnly: false,
    withSlideChange: true,
    withSend: true,
    insertDisabled: false,
    imageGenerationAvailable: false,
    ...initial,
  };
  const control: { set: (patch: Partial<HostState>) => void } = { set: noop };

  function Host() {
    const [s, setS] = useState(first);
    control.set = (patch) => setS((prev) => ({ ...prev, ...patch }));
    return (
      <ToastProvider>
        <textarea aria-label="Chat input" />
        <SlideViewer
          slideDeck={s.deck}
          deckKey={s.deckKey}
          findings={[]}
          callbacks={callbacks}
          onReorder={noop}
          onSlideChange={
            s.withSlideChange
              ? (deck: SlideDeck) => {
                  spies.onSlideChange(deck);
                  setS((prev) => ({ ...prev, deck }));
                }
              : undefined
          }
          onSendMessage={s.withSend ? spies.onSendMessage : undefined}
          readOnly={s.readOnly}
          onVerificationComplete={spies.onVerificationComplete}
          sessionId={s.sessionId}
          insertDisabled={s.insertDisabled}
          imageGenerationAvailable={s.imageGenerationAvailable}
          onStageActivity={spies.onStageActivity}
          {...(s.withAsk ? { onAskTellr: spies.onAskTellr } : {})}
          {...(s.handLayoutTools ? { handLayoutTools: true } : {})}
        />
      </ToastProvider>
    );
  }

  render(<Host />);
  return {
    spies,
    /** Changes the host's props in one React update. */
    set(patch: Partial<HostState>) {
      act(() => control.set(patch));
    },
  };
}

// ── bridge messages and queries ──────────────────────────────────────────────

async function flush() {
  for (let round = 0; round < 3; round++) {
    for (let i = 0; i < 20; i++) await Promise.resolve();
    if (!vi.isFakeTimers()) await new Promise((r) => setTimeout(r, 0));
  }
}

type Source = MessageEventSource | null;

async function post(data: unknown, source: Source) {
  await act(async () => {
    window.dispatchEvent(new MessageEvent('message', { data, source }));
    await flush();
  });
}

const start = (id: string, source: Source) => post({ type: 'tellr:edit-start', id, kind: 'text' }, source);
const commit = (id: string, html: string, source: Source) =>
  post({ type: 'tellr:edit-commit', id, html }, source);
const end = (id: string, source: Source) => post({ type: 'tellr:edit-end', id }, source);

/** One box, typed and left: start, commit, end. */
async function editBox(id: string, html: string, source: Source) {
  await start(id, source);
  await commit(id, html, source);
  await end(id, source);
}

const frame = () => screen.getByTestId('slide-stage-frame') as HTMLIFrameElement;
function frameWin(): Window {
  const w = frame().contentWindow;
  if (!w) throw new Error('stage frame has no contentWindow');
  return w;
}
const srcdoc = () => frame().getAttribute('srcdoc');
const chip = () => screen.queryByTestId('stage-edit-status');
const retry = () => screen.queryByTestId('stage-edit-retry');
const toasts = () => screen.queryAllByTestId('toast');
const optimize = () => screen.getByTestId('stage-optimize-layout');
const imageAction = () => screen.getByTestId('stage-generate-image');
const dialog = () => screen.queryByRole('dialog');
const position = () => screen.getByTestId('stage-position');
const updateCalls = () => vi.mocked(api.updateSlide).mock.calls.map(([i, h, s]) => [i, h, s]);
/** Every updateSlide call with all four arguments: index, html, session, expected version. */
const sentCalls = () => vi.mocked(api.updateSlide).mock.calls.map(([i, h, s, v]) => [i, h, s, v]);

function goToSlide(n: number) {
  fireEvent.click(screen.getByTestId(`ribbon-thumb-${n - 1}`));
  expect(position()).toHaveTextContent(`${n} / `);
}

function sentIndices(spies: Spies): number[][] {
  return spies.onSendMessage.mock.calls.map(([, ctx]) => ctx?.indices ?? []);
}

beforeEach(() => {
  vi.stubGlobal('localStorage', new MemoryStorage());
  localStorage.setItem(
    'tellr-viewer-view-state',
    JSON.stringify({ drawerOpen: false, drawerHeight: 180, activeTab: 'feedback' }),
  );
  vi.mocked(api.updateSlide).mockReset();
  vi.mocked(api.getSlides).mockReset();
  vi.mocked(api.verifySlide).mockReset();
  vi.mocked(api.insertSlide).mockReset();
  // The refusal and failure paths log; keep the run readable.
  vi.spyOn(console, 'error').mockImplementation(noop);
  vi.spyOn(console, 'warn').mockImplementation(noop);
});

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

// ── tests ────────────────────────────────────────────────────────────────────

describe('SlideViewer in-place text editing: harness', () => {
  it('fixture sanity: the expected save strings are what the editing model produces', () => {
    for (const [html, n] of [[H1, 1], [H2, 2], [H3, 3]] as const) {
      const annotated = annotateEditableUnits(html).html;
      expect(unitId(html, 'h1')).toBe(TITLE);
      expect(unitId(html, 'p')).toBe(BODY);
      const title = mergeUnitEdit(annotated, TITLE, 'New title');
      if (!title) throw new Error('merge refused');
      expect(stripEditAnnotations(title.html)).toBe(withTitle(html, n, 'New title'));
      const both = mergeUnitEdit(title.html, BODY, 'New body');
      if (!both) throw new Error('merge refused');
      expect(stripEditAnnotations(both.html)).toBe(withBody(withTitle(html, n, 'New title'), n, 'New body'));
    }
    expect(TITLE).not.toBe(BODY);
  });
});

describe('SlideViewer: the pop-up editor entry point is gone (brief Step 1)', () => {
  it('no Edit slide HTML button', () => {
    fakeServer({ 'sess-1': DECK() });
    mount();
    expect(screen.getByTestId('stage-toolbar')).toBeInTheDocument();
    expect(screen.queryByTestId('stage-edit-slide')).toBeNull();
    expect(screen.queryByRole('button', { name: 'Edit slide HTML' })).toBeNull();
    expect(screen.queryByRole('heading', { name: 'Edit Slide' })).toBeNull();

    // The delete control stays, and still names the slide on screen (it keeps indexWhenOpened).
    goToSlide(2);
    fireEvent.click(screen.getByTestId('stage-delete-slide'));
    expect(screen.getByText('Delete slide 2?')).toBeInTheDocument();
  });
});

describe('SlideViewer: editable only for an editor outside a turn (brief Step 1, Global Constraints)', () => {
  it('an editor outside a turn gets the editable stage: pointer-events auto, the annotated document, and a box saves', async () => {
    fakeServer({ 'sess-1': DECK() });
    mount();
    const deck = DECK();
    expect(frame().style.pointerEvents).toBe('auto');
    expect(srcdoc()).toBe(editableDoc(deck, deck.slides[0]));
    expect(frame().getAttribute('sandbox')).toBe('allow-scripts');
    expect(frame().tabIndex).toBe(-1);

    await editBox(TITLE, 'New title', frameWin());
    expect(updateCalls()).toEqual([[0, withTitle(H1, 1, 'New title'), 'sess-1']]);
  });

  it.each([
    ['readOnly', { readOnly: true }],
    ['no onSlideChange', { withSlideChange: false }],
    ['insertDisabled (a turn is running)', { insertDisabled: true }],
    ['no sessionId', { sessionId: null }],
  ] as const)(
    "not editable when %s: pointer-events none, today's document byte for byte, and a box from the frame saves nothing",
    async (_label, props) => {
      fakeServer({ 'sess-1': DECK() });
      mount(props);
      const deck = DECK();
      expect(frame().style.pointerEvents).toBe('none');
      expect(srcdoc()).toBe(todayDoc(deck, deck.slides[0]));
      expect(srcdoc()).not.toContain(EDIT_ID_ATTR);
      expect(frame().getAttribute('sandbox')).toBe('allow-scripts');
      expect(frame().tabIndex).toBe(-1);

      await editBox(TITLE, 'Forged title', frameWin());
      expect(api.updateSlide).not.toHaveBeenCalled();
      expect(chip()).toBeNull();
    },
  );
});

// Final review F5: the stage's activity reports reach the viewer's host (AppLayout's idle clock).
describe('SlideViewer paging while a format menu holds a text box', () => {
  it('arrow, Page and End keys on the page never page while a menu holds the box, and do once it closes', async () => {
    fakeServer({ 'sess-1': DECK() });
    mount();
    const win = frameWin();
    await start(TITLE, win);
    await post(
      { type: 'tellr:edit-selection', id: TITLE, rect: { x: 10, y: 10, width: 50, height: 20 }, marks: { bold: false, italic: false, underline: false } },
      win,
    );
    fireEvent.mouseDown(screen.getByTestId('format-size'));
    fireEvent.click(screen.getByTestId('format-size'));
    expect(screen.getByTestId('format-size-menu')).toBeInTheDocument();
    // Focus is on the page (a menu button), not in the slide frame.
    for (const key of ['ArrowRight', 'ArrowDown', 'PageDown', 'End']) {
      fireEvent.keyDown(window, { key });
      expect(position(), key).toHaveTextContent('1 / ');
    }
    fireEvent.keyDown(document.body, { key: 'Escape' }); // closes the menu, ends the hold
    expect(screen.queryByTestId('format-size-menu')).toBeNull();
    await post({ type: 'tellr:edit-end', id: TITLE }, win);
    fireEvent.keyDown(window, { key: 'ArrowRight' });
    expect(position()).toHaveTextContent('2 / ');
  });
});

describe('SlideViewer onStageActivity (final review F5)', () => {
  it("passes the stage's activity through: each message the stage accepts from its frame calls it", async () => {
    fakeServer({ 'sess-1': DECK() });
    const v = mount();
    const win = frameWin();
    await start(TITLE, win);
    await post({ type: 'tellr:edit-selection', id: TITLE, rect: null, marks: { bold: false, italic: false, underline: false } }, win);
    expect(v.spies.onStageActivity).toHaveBeenCalledTimes(2);

    // From another source the stage refuses the message, so nothing is reported.
    await post({ type: 'tellr:edit-selection', id: TITLE, rect: null, marks: { bold: false, italic: false, underline: false } }, window);
    expect(v.spies.onStageActivity).toHaveBeenCalledTimes(2);
  });
});

describe('SlideViewer handleCommitText (brief Step 1, C19, S3, S6)', () => {
  it('a commit saves by slide id, refreshes, returns saved', async () => {
    const server = fakeServer({ 'sess-1': DECK() });
    const v = mount();
    const win = frameWin(); // s1 is on screen
    await start(TITLE, win);

    // While the box is open the deck is reordered: s1 is now second.
    const reordered = deckOf(['s2', H2], ['s1', H1], ['s3', H3]);
    server.set('sess-1', reordered);
    v.set({ deck: reordered });

    await commit(TITLE, 'New title', win);
    await end(TITLE, win);
    const sent = withTitle(H1, 1, 'New title');
    expect(updateCalls()).toEqual([[1, sent, 'sess-1']]);
    // The refresh follows the PATCH's answer, never precedes it.
    expect(api.getSlides).not.toHaveBeenCalled();
    expect(chip()).toHaveTextContent(/^Saving…$/);

    await server.resolve(0);
    expect(api.getSlides).toHaveBeenCalledWith('sess-1');
    expect(v.spies.onSlideChange).toHaveBeenCalledTimes(1);
    const refreshed = v.spies.onSlideChange.mock.calls[0][0];
    expect(refreshed.slides.map((s) => [s.slide_id, s.html])).toEqual([
      ['s2', H2],
      ['s1', sent],
      ['s3', H3],
    ]);
    expect(v.spies.onVerificationComplete).toHaveBeenCalledTimes(1);
    // saved: the stage shows Saved, and nothing else was said.
    expect(chip()).toHaveTextContent(/^Saved$/);
    expect(retry()).toBeNull();
    expect(toasts()).toHaveLength(0);
  });

  it('409 shows the busy copy and refreshes', async () => {
    const server = fakeServer({ 'sess-1': DECK() });
    const v = mount();
    goToSlide(2);
    const win = frameWin();
    await start(TITLE, win);
    // Paging mid-edit: slide 3 is on screen when the commit arrives, so n is the edited slide's
    // own position (2), not the position on screen.
    fireEvent.click(screen.getByTestId('stage-next'));
    expect(position()).toHaveTextContent('3 / 3');
    await commit(TITLE, 'Refused title', win);
    await end(TITLE, win);
    expect(updateCalls()).toEqual([[1, withTitle(H2, 2, 'Refused title'), 'sess-1']]);

    // The server's deck changed meanwhile; the refresh brings it.
    const agent = '<div class="slide"><h1>Agent title</h1><p>Agent body</p></div>';
    server.set('sess-1', deckOf(['s1', H1], ['s2', agent], ['s3', H3]));
    await server.reject(0, new ApiError(409, 'Deck was modified by another user'));

    expect(screen.getByText(BUSY(2))).toBeInTheDocument();
    expect(toasts()).toHaveLength(1);
    expect(api.getSlides).toHaveBeenCalledWith('sess-1');
    expect(v.spies.onSlideChange).toHaveBeenCalledTimes(1);
    expect(v.spies.onSlideChange.mock.calls[0][0].slides[1].html).toBe(agent);
    // rejected: no chip, no Retry.
    expect(chip()).toBeNull();
    expect(retry()).toBeNull();
  });

  it('423 shows the lock copy and refreshes', async () => {
    const server = fakeServer({ 'sess-1': DECK() });
    const v = mount();
    goToSlide(3);
    await editBox(TITLE, 'Locked title', frameWin());
    expect(updateCalls()).toEqual([[2, withTitle(H3, 3, 'Locked title'), 'sess-1']]);

    await server.reject(0, new ApiError(423, 'Session is locked'));
    expect(screen.getByText(LOCKED(3))).toBeInTheDocument();
    expect(toasts()).toHaveLength(1);
    expect(api.getSlides).toHaveBeenCalledWith('sess-1');
    expect(v.spies.onSlideChange).toHaveBeenCalledTimes(1);
    expect(chip()).toBeNull();
    expect(retry()).toBeNull();
  });

  // Final review F11: a 403 used to be a row here. A Retry cannot fix it, so it is now refused
  // (the test below); 401, 408 and 429 can pass on a later try and stay `failed`.
  it.each([
    ['500', () => new ApiError(500, 'Failed to update slide')],
    ['503', () => new ApiError(503, 'Failed to update slide')],
    ['401', () => new ApiError(401, 'Failed to update slide')],
    ['408', () => new ApiError(408, 'Failed to update slide')],
    ['429', () => new ApiError(429, 'Failed to update slide')],
    ['a network TypeError', () => new TypeError('Failed to fetch')],
  ] as const)('%s returns failed without a toast; Retry re-sends the same save', async (_label, error) => {
    const server = fakeServer({ 'sess-1': DECK() });
    mount();
    goToSlide(2);
    await editBox(TITLE, 'New title', frameWin());
    const sent = withTitle(H2, 2, 'New title');
    expect(updateCalls()).toEqual([[1, sent, 'sess-1']]);

    await server.reject(0, error());
    expect(chip()).toHaveTextContent(/^Not saved/);
    expect(retry()).not.toBeNull();
    expect(toasts()).toHaveLength(0);

    await act(async () => {
      fireEvent.click(retry()!);
      await flush();
    });
    expect(updateCalls()).toEqual([
      [1, sent, 'sess-1'],
      [1, sent, 'sess-1'],
    ]);
    await server.resolve(1);
    expect(chip()).toHaveTextContent(/^Saved$/);
  });

  // Final review F11: the route answers 403 (no CAN_EDIT), 400 (bad index or html) and, behind
  // a proxy, 404 or 413. Re-sending the same html cannot change any of those answers.
  it.each([
    ['403', 403, NO_PERMISSION(2)],
    ['400', 400, REFUSED(2)],
    ['404', 404, REFUSED(2)],
    ['413', 413, REFUSED(2)],
    ['422', 422, REFUSED(2)],
  ] as const)('%s shows a toast and refreshes, and the stage gets rejected: no Retry', async (_label, status, copy) => {
    const server = fakeServer({ 'sess-1': DECK() });
    const v = mount();
    goToSlide(2);
    await editBox(TITLE, 'New title', frameWin());
    expect(updateCalls()).toEqual([[1, withTitle(H2, 2, 'New title'), 'sess-1']]);

    await server.reject(0, new ApiError(status, 'Failed to update slide'));
    expect(screen.getByText(copy)).toBeInTheDocument();
    expect(toasts()).toHaveLength(1);
    expect(api.getSlides).toHaveBeenCalledWith('sess-1');
    expect(v.spies.onSlideChange).toHaveBeenCalledTimes(1);
    // rejected: the stage rebuilt from the refreshed deck, with no chip and no Retry.
    expect(chip()).toBeNull();
    expect(retry()).toBeNull();
    expect(srcdoc()).not.toContain('New title');
    expect(api.updateSlide).toHaveBeenCalledTimes(1);
  });

  // Final review F6: Retry writes a failed edit only into a box that still holds what it held;
  // when the AI reworked that box meanwhile, the viewer says the edit could not be put back.
  it('Retry after the failed box changed: nothing is sent, and a toast says the edit could not be reapplied', async () => {
    const server = fakeServer({ 'sess-1': DECK() });
    const v = mount();
    await editBox(BODY, 'New body', frameWin());
    await server.reject(0, new ApiError(500, 'Failed to update slide'));
    expect(chip()).toHaveTextContent(/^Not saved/);

    const agent = deckOf(['s1', '<div class="slide"><h1>Title 1</h1><p>Agent body</p></div>'], ['s2', H2], ['s3', H3]);
    server.set('sess-1', agent);
    v.set({ deck: agent });

    await act(async () => {
      fireEvent.click(retry()!);
      await flush();
    });
    expect(api.updateSlide).toHaveBeenCalledTimes(1);
    expect(screen.getByText(NOT_REAPPLIED(1))).toBeInTheDocument();
    expect(toasts()).toHaveLength(1);
    expect(chip()).toBeNull();
    expect(srcdoc()).toContain('Agent body');
    expect(srcdoc()).not.toContain('New body');
  });

  it('slide gone shows its copy', async () => {
    fakeServer({ 'sess-1': DECK() });
    const v = mount();
    goToSlide(2);
    const win = frameWin();
    await start(TITLE, win);
    // Another editor deleted slide 2 while the box was open.
    v.set({ deck: deckOf(['s1', H1], ['s3', H3]) });
    await commit(TITLE, 'Orphan title', win);
    await end(TITLE, win);

    expect(api.updateSlide).not.toHaveBeenCalled();
    expect(screen.getByText(GONE)).toBeInTheDocument();
    expect(toasts()).toHaveLength(1);
    expect(chip()).toBeNull();
    expect(retry()).toBeNull();
  });

  it('S3: with no sessionId a commit sends no PATCH and is not saved', async () => {
    fakeServer({ 'sess-1': DECK() });
    const v = mount();
    const win = frameWin();
    await start(TITLE, win);
    // C5: editing was switched off with the box open, and its commit still comes through.
    v.set({ sessionId: null });
    await commit(TITLE, 'New title', win);
    await end(TITLE, win);
    expect(api.updateSlide).not.toHaveBeenCalled();
    expect(chip()).toHaveTextContent(/^Not saved/);
  });

  it('T4-A9: a refetch failure after a successful PATCH still shows Saved', async () => {
    const server = fakeServer({ 'sess-1': DECK() });
    vi.mocked(api.getSlides).mockRejectedValue(new TypeError('Failed to fetch'));
    const v = mount();
    await editBox(TITLE, 'New title', frameWin());
    await server.resolve(0);

    expect(api.getSlides).toHaveBeenCalledWith('sess-1');
    expect(chip()).toHaveTextContent(/^Saved$/);
    expect(screen.queryByText(/Not saved/)).toBeNull();
    expect(retry()).toBeNull();
    expect(v.spies.onSlideChange).not.toHaveBeenCalled();
  });

  it('T4-A7: a 409 whose refresh fails is still rejected', async () => {
    const server = fakeServer({ 'sess-1': DECK() });
    vi.mocked(api.getSlides).mockRejectedValue(new TypeError('Failed to fetch'));
    mount();
    await editBox(TITLE, 'New title', frameWin());
    await server.reject(0, new ApiError(409, 'Deck was modified by another user'));

    expect(api.getSlides).toHaveBeenCalledWith('sess-1');
    expect(screen.getByText(BUSY(1))).toBeInTheDocument();
    expect(chip()).toBeNull();
    expect(screen.queryByText(/Not saved/)).toBeNull();
    expect(retry()).toBeNull();
  });

  it('a refresh superseded by a session switch never reaches the new session (the edit counter)', async () => {
    const deckB = deckOf(
      ['s1', '<div class="slide"><h1>Deck B</h1><p>Body B</p></div>'],
      ['s2', H2],
      ['s3', H3],
    );
    const server = fakeServer({ 'sess-A': DECK(), 'sess-B': deckB });
    const v = mount({ deckKey: 'sess-A', sessionId: 'sess-A' });
    await editBox(TITLE, 'Title in A', frameWin());
    expect(updateCalls()).toEqual([[0, withTitle(H1, 1, 'Title in A'), 'sess-A']]);

    v.set({ deckKey: 'sess-B', sessionId: 'sess-B', deck: deckB });
    await server.resolve(0);
    expect(v.spies.onSlideChange).not.toHaveBeenCalled();
    expect(srcdoc()).toContain('Deck B');
    expect(srcdoc()).not.toContain('Title in A');
  });

  // Final review F3 (M20): the refused path's refresh is guarded like the saved path's.
  it.each([409, 423, 403])(
    'a %s whose refresh lands after a session switch never reaches the new session',
    async (status) => {
      const deckB = deckOf(
        ['s1', '<div class="slide"><h1>Deck B</h1><p>Body B</p></div>'],
        ['s2', H2],
        ['s3', H3],
      );
      const server = fakeServer({ 'sess-A': DECK(), 'sess-B': deckB });
      const v = mount({ deckKey: 'sess-A', sessionId: 'sess-A' });
      await editBox(TITLE, 'Title in A', frameWin());

      // The refusal's refresh is slow (a full-deck GET): it answers only after the switch.
      let answer: (() => void) | null = null;
      vi.mocked(api.getSlides).mockImplementationOnce(
        (sessionId: string) =>
          new Promise((resolve) => {
            answer = () => resolve({ session_id: sessionId, slide_deck: DECK() });
          }),
      );
      await server.reject(0, new ApiError(status, 'Refused'));
      expect(api.getSlides).toHaveBeenCalledWith('sess-A');
      expect(answer).not.toBeNull();

      v.set({ deckKey: 'sess-B', sessionId: 'sess-B', deck: deckB });
      await act(async () => {
        answer!();
        await flush();
      });
      expect(v.spies.onSlideChange).not.toHaveBeenCalled();
      expect(srcdoc()).toContain('Deck B');
    },
  );
});

describe('S6 / Task 3 addendum: a commit after editing was switched off still saves (T4-A6)', () => {
  it('a commit after the lock is lost still saves, and a 423 shows the lock copy', async () => {
    const server = fakeServer({ 'sess-1': DECK() });
    const v = mount();
    goToSlide(2);
    const win = frameWin();
    await start(TITLE, win);
    // AppLayout on losing the lock: readOnly, and no onSlideChange (nor onSendMessage).
    v.set({ readOnly: true, withSlideChange: false, withSend: false });
    expect(frame().style.pointerEvents).toBe('none');

    await commit(TITLE, 'Late title', win);
    await end(TITLE, win);
    expect(updateCalls()).toEqual([[1, withTitle(H2, 2, 'Late title'), 'sess-1']]);

    await server.reject(0, new ApiError(423, 'Session is locked'));
    expect(screen.getByText(LOCKED(2))).toBeInTheDocument();
    // rejected: no Not saved chip and no Retry.
    expect(chip()).toBeNull();
    expect(retry()).toBeNull();
    // S3: no refetch without onSlideChange.
    expect(api.getSlides).not.toHaveBeenCalled();
  });

  it('a commit after a turn started still saves, and a 409 shows the busy copy and refreshes', async () => {
    const server = fakeServer({ 'sess-1': DECK() });
    const v = mount();
    const win = frameWin();
    await start(TITLE, win);
    v.set({ insertDisabled: true });
    await commit(TITLE, 'Late title', win);
    await end(TITLE, win);
    expect(updateCalls()).toEqual([[0, withTitle(H1, 1, 'Late title'), 'sess-1']]);

    await server.reject(0, new ApiError(409, 'Session is currently processing another request'));
    expect(screen.getByText(BUSY(1))).toBeInTheDocument();
    expect(api.getSlides).toHaveBeenCalledWith('sess-1');
    expect(v.spies.onSlideChange).toHaveBeenCalledTimes(1);
    expect(chip()).toBeNull();
    expect(retry()).toBeNull();
  });

  it('a commit after a turn started that the server accepts is saved and refreshed', async () => {
    const server = fakeServer({ 'sess-1': DECK() });
    const v = mount();
    const win = frameWin();
    await start(TITLE, win);
    v.set({ insertDisabled: true });
    await commit(TITLE, 'Late title', win);
    await end(TITLE, win);
    await server.resolve(0);
    expect(updateCalls()).toEqual([[0, withTitle(H1, 1, 'Late title'), 'sess-1']]);
    expect(v.spies.onSlideChange).toHaveBeenCalledTimes(1);
    expect(v.spies.onSlideChange.mock.calls[0][0].slides[0].html).toBe(withTitle(H1, 1, 'Late title'));
    expect(chip()).toHaveTextContent(/^Saved$/);
  });
});

describe('S1: text saves are serialised (T4-A1)', () => {
  it.each([
    ['saved', 'resolve'],
    ['failed (500)', 'fail'],
    ['refused (409)', 'refuse'],
  ] as const)(
    'text saves run one at a time, in order (first save %s)',
    async (_label, outcome) => {
      const server = fakeServer({ 'sess-1': DECK() });
      const v = mount();
      const win = frameWin();
      await editBox(TITLE, 'New title', win); // box A
      await editBox(BODY, 'New body', win); // box B, on the same slide
      const first = withTitle(H1, 1, 'New title');
      const both = withBody(first, 1, 'New body');

      // The second save waits for the first.
      expect(updateCalls()).toEqual([[0, first, 'sess-1']]);

      // While the first is in flight the deck is reordered: s1 is now third. The second save
      // looks its slide up only once it goes (C19, S1).
      const reordered = deckOf(['s2', H2], ['s3', H3], ['s1', H1]);
      server.set('sess-1', reordered);
      v.set({ deck: reordered });
      expect(updateCalls()).toEqual([[0, first, 'sess-1']]);

      if (outcome === 'resolve') {
        await server.resolve(0);
      } else if (outcome === 'fail') {
        await server.reject(0, new ApiError(500, 'Failed to update slide'));
      } else {
        await server.reject(0, new ApiError(409, 'Deck was modified by another user'));
      }
      await act(async () => {
        await flush();
      });

      // A saved or failed first save does not block the second, which goes in commit order. A
      // refused one drops it: the second was built from the same slide the refusal showed to be
      // stale (spec §8), so it never sends.
      expect(updateCalls()).toEqual(
        outcome === 'refuse'
          ? [[0, first, 'sess-1']]
          : [
              [0, first, 'sess-1'],
              [2, both, 'sess-1'],
            ],
      );
    },
  );

  it('three saves in a row go one after another, each only after the one before settles', async () => {
    const server = fakeServer({ 'sess-1': DECK() });
    mount();
    const win = frameWin();
    await editBox(TITLE, 'T-a', win);
    await editBox(BODY, 'B-a', win);
    await editBox(TITLE, 'T-b', win);
    expect(api.updateSlide).toHaveBeenCalledTimes(1);
    await server.resolve(0);
    expect(api.updateSlide).toHaveBeenCalledTimes(2);
    await server.reject(1, new ApiError(500, 'Failed to update slide'));
    expect(api.updateSlide).toHaveBeenCalledTimes(3);
    expect(updateCalls().map(([, html]) => html)).toEqual([
      withTitle(H1, 1, 'T-a'),
      withBody(withTitle(H1, 1, 'T-a'), 1, 'B-a'),
      withBody(withTitle(H1, 1, 'T-b'), 1, 'B-a'),
    ]);
  });

  it('a save queued behind another sends nothing once the session has switched', async () => {
    // Deck B shares A's slide ids in another order. Looked up in B's deck, s1 is third, so the
    // queued save would write A's slide 1 over A's slide 3.
    const deckB = deckOf(['s2', H2], ['s3', H3], ['s1', H1]);
    const server = fakeServer({ 'sess-A': DECK(), 'sess-B': deckB });
    const v = mount({ deckKey: 'sess-A', sessionId: 'sess-A' });
    const win = frameWin();
    await editBox(TITLE, 'New title', win); // in flight
    await editBox(BODY, 'New body', win); // queued behind it
    const first = withTitle(H1, 1, 'New title');
    expect(updateCalls()).toEqual([[0, first, 'sess-A']]);

    v.set({ deckKey: 'sess-B', sessionId: 'sess-B', deck: deckB });
    await server.resolve(0);
    await act(async () => {
      await flush();
    });
    expect(updateCalls()).toEqual([[0, first, 'sess-A']]);
    // Final review F21: the dropped save is told. N is s1's position in deck A, where the box
    // was typed (in deck B it is third).
    expect(screen.getByText(LEFT(1))).toBeInTheDocument();
    expect(toasts()).toHaveLength(1);
  });
});

describe('S2 / C23: Optimize and Generate image wait for the text save', () => {
  const OPTIMIZE_MESSAGE = /^Optimize the layout of this slide/;

  it('optimize waits for the text save', async () => {
    const server = fakeServer({ 'sess-1': DECK() });
    const v = mount();
    goToSlide(2);
    await editBox(TITLE, 'New title', frameWin());
    expect(api.updateSlide).toHaveBeenCalledTimes(1);

    fireEvent.click(optimize());
    await act(async () => {
      await flush();
    });
    expect(v.spies.onSendMessage).not.toHaveBeenCalled();

    await server.resolve(0);
    expect(v.spies.onSendMessage).toHaveBeenCalledTimes(1);
    expect(v.spies.onSendMessage.mock.calls[0][0]).toMatch(OPTIMIZE_MESSAGE);
    expect(sentIndices(v.spies)).toEqual([[1]]);
  });

  it("T4-A2: Optimize clicked with a box open waits for that box's save", async () => {
    const server = fakeServer({ 'sess-1': DECK() });
    const v = mount();
    goToSlide(2);
    const win = frameWin();
    await start(TITLE, win);

    fireEvent.click(optimize());
    await act(async () => {
      await flush();
    });
    expect(v.spies.onSendMessage).not.toHaveBeenCalled();

    // The click blurred the frame: its commit and end arrive after the click (the probe).
    await commit(TITLE, 'New title', win);
    await end(TITLE, win);
    expect(updateCalls()).toEqual([[1, withTitle(H2, 2, 'New title'), 'sess-1']]);
    expect(v.spies.onSendMessage).not.toHaveBeenCalled();

    await server.resolve(0);
    expect(v.spies.onSendMessage).toHaveBeenCalledTimes(1);
    expect(v.spies.onSendMessage.mock.calls[0][0]).toMatch(OPTIMIZE_MESSAGE);
    expect(sentIndices(v.spies)).toEqual([[1]]);
  });

  it('S2: Optimize acts on the slide on screen at the click, even when the user pages before the save lands', async () => {
    const server = fakeServer({ 'sess-1': DECK() });
    const v = mount();
    goToSlide(2);
    const win = frameWin();
    await start(TITLE, win);
    fireEvent.click(optimize());
    fireEvent.click(screen.getByTestId('stage-next'));
    expect(position()).toHaveTextContent('3 / 3');

    await commit(TITLE, 'New title', win);
    await end(TITLE, win);
    await server.resolve(0);
    expect(sentIndices(v.spies)).toEqual([[1]]);
  });

  it('S2: Optimize finds that slide by slide_id in the latest deck', async () => {
    const server = fakeServer({ 'sess-1': DECK() });
    const v = mount();
    goToSlide(2);
    const win = frameWin();
    await start(TITLE, win);
    fireEvent.click(optimize());
    // s2 is third by the time the box ends.
    const moved = deckOf(['s1', H1], ['s3', H3], ['s2', H2]);
    server.set('sess-1', moved);
    v.set({ deck: moved });
    await commit(TITLE, 'New title', win);
    await end(TITLE, win);
    expect(updateCalls()).toEqual([[2, withTitle(H2, 2, 'New title'), 'sess-1']]);
    await server.resolve(0);
    expect(sentIndices(v.spies)).toEqual([[2]]);
  });

  it('S2: Optimize sends nothing when the slide on screen at the click is gone', async () => {
    fakeServer({ 'sess-1': DECK() });
    const v = mount();
    goToSlide(2);
    const win = frameWin();
    await start(TITLE, win);
    fireEvent.click(optimize());
    // s2 was deleted while the box was open.
    v.set({ deck: deckOf(['s1', H1], ['s3', H3]) });
    await commit(TITLE, 'New title', win);
    await end(TITLE, win);
    await act(async () => {
      await flush();
    });
    expect(screen.getByText(GONE)).toBeInTheDocument();
    expect(api.updateSlide).not.toHaveBeenCalled();
    expect(v.spies.onSendMessage).not.toHaveBeenCalled();
  });

  it('T4-A3 (a): the box ends unchanged, and Optimize sends right after, with no PATCH', async () => {
    fakeServer({ 'sess-1': DECK() });
    const v = mount();
    const win = frameWin();
    await start(TITLE, win);
    fireEvent.click(optimize());
    await act(async () => {
      await flush();
    });
    expect(v.spies.onSendMessage).not.toHaveBeenCalled();

    await end(TITLE, win);
    expect(v.spies.onSendMessage).toHaveBeenCalledTimes(1);
    expect(sentIndices(v.spies)).toEqual([[0]]);
    expect(api.updateSlide).not.toHaveBeenCalled();
  });

  it('T4-A3 (b): the box never ends, and Optimize sends after 1000 ms', async () => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date('2026-12-02T12:00:00Z'));
    fakeServer({ 'sess-1': DECK() });
    const v = mount();
    const win = frameWin();
    await start(TITLE, win);
    fireEvent.click(optimize());

    await act(async () => {
      await vi.advanceTimersByTimeAsync(999);
    });
    expect(v.spies.onSendMessage).not.toHaveBeenCalled();
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1);
      await flush();
    });
    expect(v.spies.onSendMessage).toHaveBeenCalledTimes(1);
    expect(sentIndices(v.spies)).toEqual([[0]]);
    expect(api.updateSlide).not.toHaveBeenCalled();
  });

  it('T4-A4: a second Optimize click while waiting sends once', async () => {
    const server = fakeServer({ 'sess-1': DECK() });
    const v = mount();
    const win = frameWin();
    await start(TITLE, win);
    fireEvent.click(optimize());
    fireEvent.click(optimize()); // while the box is open
    await commit(TITLE, 'New title', win);
    await end(TITLE, win);
    fireEvent.click(optimize()); // while the save is in flight
    await act(async () => {
      await flush();
    });
    expect(v.spies.onSendMessage).not.toHaveBeenCalled();

    await server.resolve(0);
    await act(async () => {
      await flush();
    });
    expect(v.spies.onSendMessage).toHaveBeenCalledTimes(1);
  });

  it('S2: a turn that starts while Optimize or Generate image waits stops them', async () => {
    const server = fakeServer({ 'sess-1': DECK() });
    const v = mount({ imageGenerationAvailable: true });
    const win = frameWin();
    await start(TITLE, win);
    fireEvent.click(optimize());
    fireEvent.click(imageAction());
    v.set({ insertDisabled: true });
    await commit(TITLE, 'New title', win);
    await end(TITLE, win);
    expect(api.updateSlide).toHaveBeenCalledTimes(1);
    await server.resolve(0);
    await act(async () => {
      await flush();
    });
    expect(v.spies.onSendMessage).not.toHaveBeenCalled();
    expect(dialog()).toBeNull();
  });

  it('S2: losing the lock while Optimize or Generate image waits stops them, also once it comes back', async () => {
    const server = fakeServer({ 'sess-1': DECK() });
    const v = mount({ imageGenerationAvailable: true });
    const win = frameWin();
    await start(TITLE, win);
    fireEvent.click(optimize());
    fireEvent.click(imageAction());
    // AppLayout on losing the lock: readOnly, and no onSlideChange nor onSendMessage.
    v.set({ readOnly: true, withSlideChange: false, withSend: false });
    await commit(TITLE, 'New title', win);
    await end(TITLE, win);
    expect(api.updateSlide).toHaveBeenCalledTimes(1);
    await server.resolve(0);
    await act(async () => {
      await flush();
    });
    // The lock comes back. Neither action that was voided fires late.
    v.set({ readOnly: false, withSlideChange: true, withSend: true });
    await act(async () => {
      await flush();
    });
    expect(v.spies.onSendMessage).not.toHaveBeenCalled();
    expect(dialog()).toBeNull();
  });

  it('T4-A5: Generate image waits for the text save', async () => {
    const server = fakeServer({ 'sess-1': DECK() });
    mount({ imageGenerationAvailable: true });
    goToSlide(2);
    await editBox(TITLE, 'New title', frameWin());

    fireEvent.click(imageAction());
    await act(async () => {
      await flush();
    });
    expect(dialog()).toBeNull();

    await server.resolve(0);
    expect(dialog()).not.toBeNull();
  });

  it('T4-A5: Generate image waits for an open box and its save', async () => {
    const server = fakeServer({ 'sess-1': DECK() });
    mount({ imageGenerationAvailable: true });
    const win = frameWin();
    await start(TITLE, win);

    fireEvent.click(imageAction());
    await act(async () => {
      await flush();
    });
    expect(dialog()).toBeNull();

    await commit(TITLE, 'New title', win);
    await end(TITLE, win);
    expect(api.updateSlide).toHaveBeenCalledTimes(1);
    expect(dialog()).toBeNull();

    await server.resolve(0);
    expect(dialog()).not.toBeNull();
  });

  it('C19 / C23: once the text save has settled, Optimize and Generate image act at once again', async () => {
    const server = fakeServer({ 'sess-1': DECK() });
    const v = mount({ imageGenerationAvailable: true });
    await editBox(TITLE, 'New title', frameWin());
    await server.resolve(0);

    fireEvent.click(imageAction());
    expect(dialog()).not.toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Cancel' }));

    fireEvent.click(optimize());
    expect(v.spies.onSendMessage).toHaveBeenCalledTimes(1);
    expect(sentIndices(v.spies)).toEqual([[0]]);
  });
});

describe('S5: a session switch remounts the stage (T4-A8)', () => {
  it("a session switch drops the old deck's held failure", async () => {
    // Deck B is a duplicate of A: same slide ids, same html.
    const server = fakeServer({ 'sess-A': DECK(), 'sess-B': DECK() });
    const v = mount({ deckKey: 'sess-A', sessionId: 'sess-A' });
    await editBox(TITLE, 'A failed title', frameWin());
    await server.reject(0, new ApiError(500, 'Failed to update slide'));
    expect(chip()).toHaveTextContent(/^Not saved/);

    v.set({ deckKey: 'sess-B', sessionId: 'sess-B', deck: DECK() });
    expect(chip()).toBeNull();
    expect(retry()).toBeNull();
    expect(srcdoc()).not.toContain('A failed title');

    await editBox(BODY, 'B body', frameWin());
    expect(updateCalls()).toEqual([
      [0, withTitle(H1, 1, 'A failed title'), 'sess-A'],
      [0, withBody(H1, 1, 'B body'), 'sess-B'],
    ]);
    await server.resolve(1);
    expect(
      updateCalls().some(([, html, sessionId]) => sessionId === 'sess-B' && String(html).includes('A failed title')),
    ).toBe(false);
  });
});

// ── Movable boxes Task 2: text saves send the deck version (C4) ─────────────────
//
// Each save carries the version of the latest deck the viewer knows: the deck prop, or the deck
// the previous save's refetch returned. The next link of the save chain runs as soon as the save
// before it settles, which is before React renders the refetched deck (onSlideChange only queues
// the host's update), so the rendered deck's version is still the old one when it goes. The
// stored versions below jump (7 → 12 → 30): other writes elsewhere in the deck land between a
// save and its refetch, so no arithmetic on the last version sent stands in for the refetched one.
describe('Movable boxes Task 2: text saves send the deck version (C4)', () => {
  it('sends the deck version with a text save', async () => {
    const server = fakeServer({ 'sess-1': withVersion(DECK(), 7) });
    mount({ deck: withVersion(DECK(), 7) });
    await editBox(TITLE, 'New title', frameWin());
    expect(sentCalls()).toEqual([[0, withTitle(H1, 1, 'New title'), 'sess-1', 7]]);

    await server.resolve(0);
    expect(chip()).toHaveTextContent(/^Saved$/);
    expect(toasts()).toHaveLength(0);
  });

  it('a deck at version 0 sends 0 (a real version), not no version', async () => {
    fakeServer({ 'sess-1': withVersion(DECK(), 0) });
    mount({ deck: withVersion(DECK(), 0) });
    await editBox(TITLE, 'New title', frameWin());
    expect(sentCalls()).toEqual([[0, withTitle(H1, 1, 'New title'), 'sess-1', 0]]);
  });

  it('the next save in a chain carries the refetched version', async () => {
    const server = fakeServer({ 'sess-1': withVersion(DECK(), 7) });
    const v = mount({ deck: withVersion(DECK(), 7) });
    const win = frameWin();
    // Three boxes, all committed while the first save is in flight: each later link runs straight
    // after the save before it settles.
    await editBox(TITLE, 'T-a', win);
    await editBox(BODY, 'B-a', win);
    await editBox(TITLE, 'T-b', win);
    const first = withTitle(H1, 1, 'T-a');
    const second = withBody(first, 1, 'B-a');
    const third = withBody(withTitle(H1, 1, 'T-b'), 1, 'B-a');
    expect(sentCalls()).toEqual([[0, first, 'sess-1', 7]]);

    // The first save lands, and another write elsewhere in the deck lands before its refetch.
    server.setVersion('sess-1', 12);
    await server.resolve(0);
    expect(v.spies.onSlideChange).toHaveBeenCalledTimes(1);
    expect(v.spies.onSlideChange.mock.calls[0][0].version).toBe(12);
    expect(sentCalls()).toEqual([
      [0, first, 'sess-1', 7],
      [0, second, 'sess-1', 12],
    ]);

    server.setVersion('sess-1', 30);
    await server.resolve(1);
    expect(sentCalls()).toEqual([
      [0, first, 'sess-1', 7],
      [0, second, 'sess-1', 12],
      [0, third, 'sess-1', 30],
    ]);

    await server.resolve(2);
    expect(chip()).toHaveTextContent(/^Saved$/);
    expect(toasts()).toHaveLength(0);
  });

  it('the next save carries the refetched version even when a later deck edit superseded that refetch', async () => {
    const server = fakeServer({ 'sess-1': withVersion(DECK(), 7) });
    // New slide is still in flight when the text save's refetch answers.
    vi.mocked(api.insertSlide).mockImplementation(() => new Promise<never>(() => undefined));
    const v = mount({ deck: withVersion(DECK(), 7) });
    const win = frameWin();
    await editBox(TITLE, 'T-a', win); // in flight
    await editBox(BODY, 'B-a', win); // queued behind it
    const first = withTitle(H1, 1, 'T-a');
    await act(async () => {
      fireEvent.click(screen.getByTestId('stage-insert-slide'));
      await flush();
    });
    expect(api.insertSlide).toHaveBeenCalledTimes(1);

    server.setVersion('sess-1', 12);
    await server.resolve(0);
    // The refetch answered, but the insert superseded it, so its deck is not handed up ...
    expect(api.getSlides).toHaveBeenCalledWith('sess-1');
    expect(v.spies.onSlideChange).not.toHaveBeenCalled();
    // ... and the version it brought is still the one the next save sends.
    expect(sentCalls()).toEqual([
      [0, first, 'sess-1', 7],
      [0, withBody(first, 1, 'B-a'), 'sess-1', 12],
    ]);
  });

  it('that refetched version outlasts a re-render with the older deck prop', async () => {
    const server = fakeServer({ 'sess-1': withVersion(DECK(), 7) });
    let failInsert: (error: unknown) => void = noop;
    vi.mocked(api.insertSlide).mockImplementation(
      () => new Promise<never>((_resolve, reject) => { failInsert = reject; }),
    );
    const v = mount({ deck: withVersion(DECK(), 7) });
    await editBox(TITLE, 'T-a', frameWin()); // in flight; nothing queued behind it
    const first = withTitle(H1, 1, 'T-a');
    await act(async () => {
      fireEvent.click(screen.getByTestId('stage-insert-slide'));
      await flush();
    });
    server.setVersion('sess-1', 12);
    await server.resolve(0);
    expect(v.spies.onSlideChange).not.toHaveBeenCalled(); // superseded: the prop stays at 7

    // The insert fails: its toast and its button re-render the viewer, still with the deck at 7.
    await act(async () => {
      failInsert(new ApiError(500, 'Failed to insert slide'));
      await flush();
    });
    expect(screen.getByText('Failed to insert slide')).toBeInTheDocument();
    expect(v.spies.onSlideChange).not.toHaveBeenCalled();

    // The server is at 12, as the refetch said: the next save sends 12, not the prop's 7.
    await editBox(BODY, 'B-a', frameWin());
    expect(sentCalls()).toEqual([
      [0, first, 'sess-1', 7],
      [0, withBody(first, 1, 'B-a'), 'sess-1', 12],
    ]);
  });

  it('a deck that arrives as a prop gives the next save its version', async () => {
    const server = fakeServer({ 'sess-1': withVersion(DECK(), 7) });
    const v = mount({ deck: withVersion(DECK(), 7) });
    const win = frameWin();
    await start(TITLE, win);
    // While the box is open another user changes slide 2; the deck reaches the viewer as a prop.
    const changed = withVersion(
      deckOf(['s1', H1], ['s2', '<div class="slide"><h1>Their title</h1><p>Their body</p></div>'], ['s3', H3]),
      9,
    );
    server.set('sess-1', changed);
    v.set({ deck: changed });
    await commit(TITLE, 'New title', win);
    await end(TITLE, win);
    expect(sentCalls()).toEqual([[0, withTitle(H1, 1, 'New title'), 'sess-1', 9]]);
  });

  it('a 409 is still rejected', async () => {
    // Another writer moved the stored deck to 12 (an AI turn in another tab changed slide 2). This
    // viewer still holds 7, so its save is stale and the server refuses it.
    const agent = '<div class="slide"><h1>Agent title</h1><p>Agent body</p></div>';
    const server = fakeServer({
      'sess-1': withVersion(deckOf(['s1', H1], ['s2', agent], ['s3', H3]), 12),
    });
    const v = mount({ deck: withVersion(DECK(), 7) });
    await editBox(TITLE, 'Stale title', frameWin());
    expect(sentCalls()).toEqual([[0, withTitle(H1, 1, 'Stale title'), 'sess-1', 7]]);

    await server.reject(0, new ApiError(409, 'Deck was modified by another user'));
    // rejected, as today: the busy toast and the refresh; no chip, no Retry, the refused text gone.
    expect(screen.getByText(BUSY(1))).toBeInTheDocument();
    expect(toasts()).toHaveLength(1);
    expect(api.getSlides).toHaveBeenCalledWith('sess-1');
    expect(v.spies.onSlideChange).toHaveBeenCalledTimes(1);
    const refreshed = v.spies.onSlideChange.mock.calls[0][0];
    expect(refreshed.version).toBe(12);
    expect(refreshed.slides[1].html).toBe(agent);
    expect(chip()).toBeNull();
    expect(retry()).toBeNull();
    expect(srcdoc()).not.toContain('Stale title');

    // The next save, typed on the refreshed slide, sends the version the refusal's refresh brought,
    // so it is not refused in turn.
    await editBox(TITLE, 'Fresh title', frameWin());
    expect(sentCalls()).toEqual([
      [0, withTitle(H1, 1, 'Stale title'), 'sess-1', 7],
      [0, withTitle(H1, 1, 'Fresh title'), 'sess-1', 12],
    ]);
    await server.resolve(1);
    expect(chip()).toHaveTextContent(/^Saved$/);
  });

  it('a deck without a version still saves, and sends no version (not NaN, not 0)', async () => {
    const server = fakeServer({ 'sess-1': DECK() });
    mount();
    const win = frameWin();
    await editBox(TITLE, 'T-a', win); // in flight
    await editBox(BODY, 'B-a', win); // queued: it goes after a refetch whose deck has no version
    await server.resolve(0);
    await server.resolve(1);
    const first = withTitle(H1, 1, 'T-a');
    expect(updateCalls()).toEqual([
      [0, first, 'sess-1'],
      [0, withBody(first, 1, 'B-a'), 'sess-1'],
    ]);
    for (const call of vi.mocked(api.updateSlide).mock.calls) expect(call[3]).toBeUndefined();
    expect(chip()).toHaveTextContent(/^Saved$/);
  });

  it("a refetch that lands after a session switch never gives the new deck's saves the old deck's version", async () => {
    // Deck B shares A's slide ids in another order, at its own version.
    const deckA = withVersion(DECK(), 7);
    const deckB = withVersion(deckOf(['s3', H3], ['s1', H1], ['s2', H2]), 3);
    const server = fakeServer({ 'sess-A': deckA, 'sess-B': deckB });
    const v = mount({ deck: deckA, deckKey: 'sess-A', sessionId: 'sess-A' });
    await editBox(TITLE, 'Title in A', frameWin());
    expect(sentCalls()).toEqual([[0, withTitle(H1, 1, 'Title in A'), 'sess-A', 7]]);

    v.set({ deckKey: 'sess-B', sessionId: 'sess-B', deck: deckB });
    // A's save lands after the switch; its refetch brings deck A at 12.
    server.setVersion('sess-A', 12);
    await server.resolve(0);
    expect(api.getSlides).toHaveBeenCalledWith('sess-A');
    expect(v.spies.onSlideChange).not.toHaveBeenCalled();

    // A save on deck B finds its slide in B and carries B's version.
    await editBox(TITLE, 'Title in B', frameWin());
    expect(sentCalls()).toEqual([
      [0, withTitle(H1, 1, 'Title in A'), 'sess-A', 7],
      [0, withTitle(H3, 3, 'Title in B'), 'sess-B', 3],
    ]);
  });
});

// ── Movable boxes Task 7: hand saves ride the viewer's save chain (G7, G14) ──────
//
// The host passes onAskTellr and handLayoutTools (withAsk / handLayoutTools), so the stage is in
// layout mode. A plain point at the title (no box open) arms the slide (G8), and a forwarded arrow
// nudges it 1 px; that save waits 600 ms of idle (G6), so it is still pending when the test acts.
//   - G7: SlideStage is keyed by deckKey, so a session switch unmounts it, and its unmount flush
//     sends the pending nudge. handleCommitText takes the session from its own render, so the save
//     meets saveText's "you left the deck" guard instead of writing the old slide into the new
//     session (a duplicated deck shares slide ids).
//   - G14: an Ask Tellr send flushes the pending nudge before onAsk, so handleAskTellr's existing
//     wait for text saves holds the ask until that save settles.

describe('Movable boxes Task 7: hand saves on the viewer chain (G7, G14)', () => {
  function pointIdOf(selector: string): string {
    const doc = new DOMParser().parseFromString(srcdoc() ?? '', 'text/html');
    const id = doc.querySelector(selector)?.getAttribute(POINT_ID_ATTR);
    if (id == null) throw new Error(`no ${POINT_ID_ATTR} on ${selector} in the stage's frame document`);
    return id;
  }
  const pointAtTitle = (source: Source) =>
    post(
      {
        type: 'tellr:edit-point',
        pointId: pointIdOf('h1'),
        rect: { x: 100, y: 100, width: 400, height: 60 },
        additive: false,
      },
      source,
    );
  const arrow = (k: string, source: Source) =>
    post({ type: 'tellr:edit-key', key: k, shiftKey: false, ctrlKey: false, metaKey: false, altKey: false }, source);

  /** Every node of a body-context parse, attributes sorted, so attribute order is not compared. */
  function domDump(html: string): string[] {
    const lines: string[] = [];
    const walk = (node: Node, path: string) => {
      Array.from(node.childNodes).forEach((child, i) => {
        const at = `${path}/${i}`;
        if (child.nodeType === Node.ELEMENT_NODE) {
          const el = child as Element;
          const attrs = Array.from(el.attributes).map((a) => `${a.name}=${JSON.stringify(a.value)}`).sort();
          lines.push(`${at} <${el.localName}> ${attrs.join(' ')}`);
          walk(el, at);
        } else {
          lines.push(`${at} #${child.nodeType} ${JSON.stringify(child.nodeValue)}`);
        }
      });
    };
    walk(new DOMParser().parseFromString('<!DOCTYPE html><body>' + html, 'text/html').body, '');
    return lines;
  }

  /** `html` with its title carrying the hand translate, written by this test, not the stage. */
  function withTitleTranslate(html: string, translate: string): string {
    const body = new DOMParser().parseFromString('<!DOCTYPE html><body>' + html, 'text/html').body;
    const h1 = body.querySelector('h1')!;
    h1.setAttribute('style', `translate: ${translate}`);
    h1.setAttribute('data-tellr-hand', 'translate');
    return body.innerHTML;
  }

  it('G7: a nudge still pending when the session switches is never sent to the new session, and the user is told', async () => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date('2026-12-07T12:00:00Z'));
    // Deck B is a duplicate of A: the same slide ids, so A's slide 1 would land on B's slide 1.
    fakeServer({ 'sess-A': DECK(), 'sess-B': DECK() });
    const v = mount({ deckKey: 'sess-A', sessionId: 'sess-A', withAsk: true, handLayoutTools: true });
    const win = frameWin();
    await pointAtTitle(win);
    await arrow('ArrowRight', win);
    expect(position()).toHaveTextContent('1 / 3'); // nudged, not paged
    expect(api.updateSlide).not.toHaveBeenCalled(); // still waiting for 600 ms of idle

    v.set({ deckKey: 'sess-B', sessionId: 'sess-B', deck: DECK() });
    await act(async () => {
      await flush();
    });
    expect(updateCalls().filter(([, , sessionId]) => sessionId === 'sess-B')).toEqual([]);
    expect(screen.getByText(LEFT(1))).toBeInTheDocument();
    expect(toasts()).toHaveLength(1);
    act(() => {
      vi.advanceTimersByTime(5000);
    });
    await act(async () => {
      await flush();
    });
    expect(api.updateSlide).not.toHaveBeenCalled();

    // Control: a nudge made on deck B is saved to deck B.
    const winB = frameWin();
    await pointAtTitle(winB);
    await arrow('ArrowRight', winB);
    act(() => {
      vi.advanceTimersByTime(600);
    });
    await act(async () => {
      await flush();
    });
    expect(updateCalls()).toHaveLength(1);
    const [index, html, sessionId] = updateCalls()[0];
    expect([index, sessionId]).toEqual([0, 'sess-B']);
    expect(domDump(String(html))).toEqual(domDump(withTitleTranslate(H1, '1px 0px')));
  });

  it('G14: an Ask Tellr send with a nudge pending reaches onAskTellr only after that save settles', async () => {
    const server = fakeServer({ 'sess-1': DECK() });
    const v = mount({ withAsk: true, handLayoutTools: true });
    const win = frameWin();
    await pointAtTitle(win);
    await arrow('ArrowRight', win);
    expect(position()).toHaveTextContent('1 / 3'); // nudged, not paged
    expect(api.updateSlide).not.toHaveBeenCalled();

    fireEvent.click(screen.getByTestId('ask-tellr-button'));
    const input = screen.getByTestId('ask-tellr-input');
    fireEvent.change(input, { target: { value: 'Make it pop' } });
    fireEvent.keyDown(input, { key: 'Enter' });
    await act(async () => {
      await flush();
    });
    // The pending nudge went first, on the chain, and the ask waits for it.
    expect(updateCalls()).toHaveLength(1);
    const [index, html, sessionId] = updateCalls()[0];
    expect([index, sessionId]).toEqual([0, 'sess-1']);
    expect(domDump(String(html))).toEqual(domDump(withTitleTranslate(H1, '1px 0px')));
    expect(v.spies.onAskTellr).not.toHaveBeenCalled();

    await server.resolve(0);
    expect(v.spies.onAskTellr).toHaveBeenCalledTimes(1);
    expect(v.spies.onAskTellr.mock.calls[0]).toStrictEqual([
      'Make it pop',
      [{ path: '0.0', tag: 'h1', label: 'Title', text: 'Title 1', name: 'Title 1' }],
    ]);
    expect(api.updateSlide).toHaveBeenCalledTimes(1);
  });
});

// ── A save queued behind a refusal of its slide is dropped (spec §6.11, §8) ─────────────────
//
// A save is built from the stage's copy of the slide when it is queued. A refusal (409, 423, ...)
// shows that copy to be stale: the stage drops the slide's record and the viewer refetches. A save
// of that slide queued before the refusal was built from the stale copy too, so sending it with the
// refetched version would land it over the newer slide (and the fold would write it into the
// latest save point). It answers `rejected` unsent, with no second toast. Saves queued after the
// refusal are built from the refreshed slide and carry the refreshed version.
describe('SlideViewer: a save queued behind a refusal of its slide is never sent', () => {
  const agent = '<div class="slide"><h1>Agent title</h1><p>Agent body</p></div>';

  it('two saves of one slide queued: the first gets a 409, the second never PATCHes', async () => {
    const server = fakeServer({ 'sess-1': withVersion(deckOf(['s1', agent], ['s2', H2], ['s3', H3]), 12) });
    const v = mount({ deck: withVersion(DECK(), 7) });
    const win = frameWin();
    await editBox(TITLE, 'Stale title', win); // in flight
    await editBox(BODY, 'Stale body', win); // queued behind it, built from the same stale slide
    expect(sentCalls()).toEqual([[0, withTitle(H1, 1, 'Stale title'), 'sess-1', 7]]);

    await server.reject(0, new ApiError(409, 'Deck was modified by another user'));
    expect(sentCalls()).toHaveLength(1);
    expect(screen.getByText(BUSY(1))).toBeInTheDocument();
    expect(toasts()).toHaveLength(1);
    expect(v.spies.onSlideChange).toHaveBeenCalledTimes(1);
    expect(v.spies.onSlideChange.mock.calls[0][0].slides[0].html).toBe(agent);
    expect(chip()).toBeNull();
    expect(retry()).toBeNull();

    // A save made after the refusal, on the refreshed slide, goes with the refreshed version.
    await editBox(TITLE, 'Fresh title', frameWin());
    expect(sentCalls()).toEqual([
      [0, withTitle(H1, 1, 'Stale title'), 'sess-1', 7],
      [0, agent.replace('Agent title', 'Fresh title'), 'sess-1', 12],
    ]);
    await server.resolve(1);
    expect(chip()).toHaveTextContent(/^Saved$/);
  });

  it('a 423 drops the queued save of that slide too', async () => {
    const server = fakeServer({ 'sess-1': withVersion(DECK(), 7) });
    mount({ deck: withVersion(DECK(), 7) });
    const win = frameWin();
    await editBox(TITLE, 'T-a', win);
    await editBox(BODY, 'B-a', win);
    await server.reject(0, new ApiError(423, 'Session is locked'));
    expect(sentCalls()).toHaveLength(1);
    expect(screen.getByText(LOCKED(1))).toBeInTheDocument();
    expect(toasts()).toHaveLength(1);
  });

  it('a refusal of another slide drops nothing', async () => {
    const server = fakeServer({ 'sess-1': withVersion(DECK(), 7) });
    mount({ deck: withVersion(DECK(), 7) });
    await editBox(TITLE, 'Slide one title', frameWin()); // in flight
    goToSlide(2);
    await editBox(TITLE, 'Slide two title', frameWin()); // queued, another slide
    server.setVersion('sess-1', 9);
    await server.reject(0, new ApiError(409, 'Deck was modified by another user'));

    expect(sentCalls()).toEqual([
      [0, withTitle(H1, 1, 'Slide one title'), 'sess-1', 7],
      [1, withTitle(H2, 2, 'Slide two title'), 'sess-1', 9],
    ]);
    expect(toasts()).toHaveLength(1);
  });

  it('a slide found gone tells the user once, and its other queued save is dropped silently', async () => {
    const server = fakeServer({ 'sess-1': DECK() });
    const v = mount();
    goToSlide(2);
    await editBox(TITLE, 'Slide two title', frameWin()); // in flight
    goToSlide(1);
    const win = frameWin();
    await editBox(TITLE, 'Orphan title', win); // queued
    await editBox(BODY, 'Orphan body', win); // queued
    // Another editor deletes slide 1 before either queued save goes.
    v.set({ deck: deckOf(['s2', H2], ['s3', H3]) });
    await server.resolve(0);

    expect(sentCalls()).toHaveLength(1);
    expect(screen.getAllByText(GONE)).toHaveLength(1);
    expect(toasts()).toHaveLength(1);
  });
});
