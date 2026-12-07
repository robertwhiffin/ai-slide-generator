/**
 * Task 7: the viewer's side of Ask Tellr.
 *
 * Contract: task-7-brief.md (SlideViewer: `onAskTellr`, passed to the stage only when the stage is
 * editable) and the supervisor's ruling Y9: `onAsk={stageEditable ? onAskTellr : undefined}`,
 * where `stageEditable` is the expression the stage's `editable` gets. Also the brief's "the
 * button opens a real <input>, so isTypingTarget stops paging".
 *
 * Harness (as SlideViewer.textEdit.test.tsx): the REAL SlideStage under the real viewer; api mocked
 * with importOriginal; ToastProvider; an in-memory localStorage with the drawer closed. jsdom never
 * loads srcdoc, so bridge messages are simulated with window.dispatchEvent, `source` the stage
 * frame's contentWindow. A frame's point ids are read from the stage's own srcdoc.
 */
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { SlideViewer } from './SlideViewer';
import { ToastProvider } from '../../contexts/ToastContext';
import { POINT_ID_ATTR, type PointedElement } from '../../services/pointing';
import type { SlideDeck } from '../../types/slide';
import type { DrawerCallbacks } from '../../types/finding';

vi.mock('../../services/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../services/api')>();
  return {
    ...actual,
    api: {
      getSlides: vi.fn(),
      updateSlide: vi.fn(),
      verifySlide: vi.fn(),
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

const H1 = '<div class="slide"><h1>Title 1</h1><p>Body 1</p></div>';
const H2 = '<div class="slide"><h1>Title 2</h1><p>Body 2</p></div>';
const H3 = '<div class="slide"><h1>Title 3</h1><p>Body 3</p></div>';

const DECK = (): SlideDeck => ({
  title: 'Deck',
  slide_count: 3,
  css: '',
  external_scripts: [],
  scripts: '',
  slides: [H1, H2, H3].map((html, index) => ({ index, slide_id: `s${index + 1}`, html, scripts: '' })),
});

const noop = () => undefined;
const callbacks: DrawerCallbacks = { onApplyFinding: noop, onDismissFinding: noop, onDiscussFinding: noop };

type AskTellr = (message: string, elements: PointedElement[]) => void;

interface Mount {
  readOnly?: boolean;
  insertDisabled?: boolean;
  sessionId?: string | null;
  withSlideChange?: boolean;
  onAskTellr?: AskTellr;
}

function mount(o: Mount = {}) {
  render(
    <ToastProvider>
      <textarea aria-label="Chat input" />
      <SlideViewer
        slideDeck={DECK()}
        deckKey="sess-1"
        findings={[]}
        callbacks={callbacks}
        onReorder={noop}
        onSlideChange={o.withSlideChange === false ? undefined : noop}
        onSendMessage={noop}
        readOnly={o.readOnly ?? false}
        sessionId={o.sessionId === undefined ? 'sess-1' : o.sessionId}
        insertDisabled={o.insertDisabled ?? false}
        onAskTellr={o.onAskTellr}
      />
    </ToastProvider>,
  );
}

async function flush() {
  for (let i = 0; i < 20; i++) await Promise.resolve();
}

async function post(data: unknown, source: MessageEventSource | null) {
  await act(async () => {
    window.dispatchEvent(new MessageEvent('message', { data, source }));
    await flush();
  });
}

const frame = () => screen.getByTestId('slide-stage-frame') as HTMLIFrameElement;
function frameWin(): Window {
  const w = frame().contentWindow;
  if (!w) throw new Error('stage frame has no contentWindow');
  return w;
}
const frameDoc = () => new DOMParser().parseFromString(frame().getAttribute('srcdoc') ?? '', 'text/html');
const pointIds = () => Array.from(frameDoc().querySelectorAll(`[${POINT_ID_ATTR}]`));
const position = () => screen.getByTestId('stage-position');
const askButton = () => screen.queryByTestId('ask-tellr-button');

/** Points at the slide's h1 as the bridge would (its id from the frame document, or "0"). */
async function pointAtTitle() {
  const id = frameDoc().querySelector('h1')?.getAttribute(POINT_ID_ATTR) ?? '0';
  await post(
    { type: 'tellr:edit-point', pointId: id, rect: { x: 100, y: 40, width: 400, height: 60 }, additive: false },
    frameWin(),
  );
}

function openAsk(): HTMLInputElement {
  const button = askButton();
  if (!button) throw new Error('no Ask Tellr button on the stage');
  fireEvent.mouseDown(button);
  fireEvent.mouseUp(button);
  fireEvent.click(button);
  const input = screen.queryByTestId('ask-tellr-input') as HTMLInputElement | null;
  if (!input) throw new Error('the Ask Tellr button opened no input');
  return input;
}

beforeEach(() => {
  vi.stubGlobal('localStorage', new MemoryStorage());
  localStorage.setItem(
    'tellr-viewer-view-state',
    JSON.stringify({ drawerOpen: false, drawerHeight: 180, activeTab: 'feedback' }),
  );
  vi.spyOn(console, 'error').mockImplementation(noop);
  vi.spyOn(console, 'warn').mockImplementation(noop);
});

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe('SlideViewer onAskTellr (Y9)', () => {
  it('an editable viewer hands onAskTellr to the stage: the frame is point-annotated, and Enter calls it', async () => {
    const onAskTellr = vi.fn<AskTellr>();
    mount({ onAskTellr });
    expect(pointIds().length).toBeGreaterThan(0);

    await pointAtTitle();
    const input = openAsk();
    fireEvent.change(input, { target: { value: 'Make it punchier' } });
    fireEvent.keyDown(input, { key: 'Enter' });
    expect(onAskTellr.mock.calls).toStrictEqual([
      ['Make it punchier', [{ path: '0.0', tag: 'h1', label: 'Title', text: 'Title 1', name: 'Title 1' }]],
    ]);
  });

  it.each([
    ['readOnly', { readOnly: true }],
    ['insertDisabled (a turn is running)', { insertDisabled: true }],
    ['no sessionId', { sessionId: null }],
    ['no onSlideChange', { withSlideChange: false }],
  ] as const)('not editable when %s: the stage gets no onAsk, so no point annotations and no button', async (_label, o) => {
    const onAskTellr = vi.fn<AskTellr>();
    mount({ ...o, onAskTellr });
    expect(pointIds()).toHaveLength(0);
    await pointAtTitle();
    expect(askButton()).toBeNull();
    expect(onAskTellr).not.toHaveBeenCalled();
  });

  it('an editable viewer without onAskTellr offers no Ask Tellr (control)', async () => {
    mount();
    expect(pointIds()).toHaveLength(0);
    await pointAtTitle();
    expect(askButton()).toBeNull();
  });

  it('arrow keys typed in the open input never page; after Escape the next arrow pages', async () => {
    mount({ onAskTellr: vi.fn<AskTellr>() });
    await pointAtTitle();
    const input = openAsk();
    expect(document.activeElement).toBe(input);
    for (const key of ['ArrowRight', 'ArrowDown', 'PageDown', 'End', 'ArrowLeft', 'Home']) {
      fireEvent.keyDown(input, { key });
    }
    expect(position()).toHaveTextContent('1 / 3');

    fireEvent.keyDown(input, { key: 'Escape' });
    expect(screen.queryByTestId('ask-tellr-input')).toBeNull();
    fireEvent.keyDown(document.activeElement ?? document.body, { key: 'ArrowRight' });
    expect(position()).toHaveTextContent('2 / 3');
  });

  // Task 7 review (sabotage R6): the stage gets onAsk only while it is editable, so a turn
  // (insertDisabled) toggles it, and the toggle clears every pointed set (Y2, Y4, Y9).
  it('a turn clears the pointed set: no button once editing comes back', async () => {
    const onAskTellr = vi.fn<AskTellr>();
    const deck = DECK();
    const viewer = (insertDisabled: boolean) => (
      <ToastProvider>
        <textarea aria-label="Chat input" />
        <SlideViewer
          slideDeck={deck}
          deckKey="sess-1"
          findings={[]}
          callbacks={callbacks}
          onReorder={noop}
          onSlideChange={noop}
          onSendMessage={noop}
          sessionId="sess-1"
          insertDisabled={insertDisabled}
          onAskTellr={onAskTellr}
        />
      </ToastProvider>
    );
    const { rerender } = render(viewer(false));
    await pointAtTitle();
    expect(askButton()).not.toBeNull();

    rerender(viewer(true));
    expect(askButton()).toBeNull();
    rerender(viewer(false));
    await post({ type: 'tellr:edit-ready', unitCount: 2 }, frameWin());
    expect(pointIds().length).toBeGreaterThan(0);
    expect(askButton()).toBeNull();
  });
});

// Final review m8 (fix F5): an ask sent right after a text edit would take the session lock while
// the text save is still in flight, and the save (or the send) would 409. The viewer holds the
// ask until the save settles, through the same wait Optimize layout and the image dialog use.
describe('SlideViewer holds an Ask Tellr send until a pending text save settles (m8)', () => {
  /** A PATCH that stays pending until the test settles it; getSlides answers the deck. */
  async function pendingSave() {
    const { api } = await import('../../services/api');
    const settles: Array<() => void> = [];
    vi.mocked(api.updateSlide).mockImplementation(
      (index: number, html: string) =>
        new Promise((resolve) => {
          settles.push(() => resolve({ index, slide_id: 's1', html } as never));
        }),
    );
    vi.mocked(api.getSlides).mockImplementation(async (sessionId: string) => ({
      session_id: sessionId,
      slide_deck: DECK(),
    }));
    return { api, settles };
  }

  /** The h1's text box, typed and left: start, commit, end, as the bridge posts them. */
  async function retitle(html: string) {
    const unit = frameDoc().querySelector('h1')?.getAttribute('data-tellr-edit');
    if (unit == null) throw new Error('the frame document has no unit on the h1');
    await post({ type: 'tellr:edit-start', id: unit, kind: 'text' }, frameWin());
    await post({ type: 'tellr:edit-commit', id: unit, html }, frameWin());
    await post({ type: 'tellr:edit-end', id: unit }, frameWin());
  }

  function sendAsk(text: string) {
    const input = openAsk();
    fireEvent.change(input, { target: { value: text } });
    fireEvent.keyDown(input, { key: 'Enter' });
  }

  it('the ask reaches onAskTellr only once the save settles, then a later ask goes at once', async () => {
    const { api, settles } = await pendingSave();
    const onAskTellr = vi.fn<AskTellr>();
    mount({ onAskTellr });
    await retitle('New title');
    expect(api.updateSlide).toHaveBeenCalledTimes(1);

    await pointAtTitle();
    sendAsk('Make it punchier');
    await act(async () => {
      await flush();
    });
    expect(onAskTellr).not.toHaveBeenCalled();

    await act(async () => {
      settles[0]();
      await flush();
    });
    const title = { path: '0.0', tag: 'h1', label: 'Title', text: 'New title', name: 'New title' };
    expect(onAskTellr.mock.calls).toStrictEqual([['Make it punchier', [title]]]);

    // Control: nothing is pending now, so the next ask is handed on at once.
    await pointAtTitle();
    sendAsk('And shorter');
    expect(onAskTellr.mock.calls).toStrictEqual([
      ['Make it punchier', [title]],
      ['And shorter', [title]],
    ]);
  });
});
