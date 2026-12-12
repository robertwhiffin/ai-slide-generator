/**
 * Task 16d: an undo or a redo of a hand edit, as the deck posts it, is saved by the frame exactly as any hand edit
 * (task-16d-constraints.md rules 7, 10, 12 and 14). The frame does not change for 16d: these pin that the shapes an undo
 * posts, which a first gesture never posts, save and put back as today, so they are expected GREEN before and after.
 *
 *   - An undo of a first typed edit posts `htmlit:text-edit` with `text: ''` (html-it's own text): saved with
 *     `api.saveHtmlitText(sessionId, id, old, '', latestVersion)`; a refusal puts back the text shown before the undo
 *     (`{cmd:'text', id, text: before}`).
 *   - An undo of a gesture on 2 elements posts `htmlit:layout-edits` whose items may carry `styles: null`, in the step's
 *     item order: saved with `api.saveHtmlitLayouts` in that order; a refusal puts each item back with its `before`.
 *   - An undo of an Add posts `htmlit:hand-edit` with `styles: null` and `entry: null`: saved with `api.saveHtmlitHand`;
 *     a refusal rebuilds the element (`{cmd:'added', entry: before}`, then `{cmd:'layout', styles: before}`).
 *   - An undo and the redo after it are two saves, each with the version the save before it made.
 *
 * Harness: as HtmlitDeckFrame.handEdits.test.tsx (the api module is real but for the mocked saves, so `ApiError` is the
 * real class).
 */
import { act, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const saveHtmlitText = vi.fn();
const saveHtmlitLayout = vi.fn();
const saveHtmlitLayouts = vi.fn();
const saveHtmlitHand = vi.fn();
vi.mock('../../services/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../services/api')>();
  return {
    ...actual,
    api: {
      ...actual.api,
      saveHtmlitText: (...args: unknown[]) => saveHtmlitText(...args),
      saveHtmlitLayout: (...args: unknown[]) => saveHtmlitLayout(...args),
      saveHtmlitLayouts: (...args: unknown[]) => saveHtmlitLayouts(...args),
      saveHtmlitHand: (...args: unknown[]) => saveHtmlitHand(...args),
    },
  };
});

import { HtmlitDeckFrame } from './HtmlitDeckFrame';
import { ApiError } from '../../services/api';

const TOPICS = [
  { id: 'title', label: 'From a readmission spike to a plan' },
  { id: 'big-picture', label: 'One system, one rising rate' },
  { id: 'intro', label: 'From signal to plan' },
];
const INFO = {
  version: 3, title: 'Churn story', mode: 'demo', updated_at: '2026-12-07T10:00:00Z', kit_version: '0.5.3',
  topics: TOPICS,
};
const HIDE = { type: 'htmlit:host-cmd', cmd: 'toolbar', value: false };
const edit = (value: boolean) => ({ type: 'htmlit:host-cmd', cmd: 'edit', value });
const CONFLICT = 'The deck changed. Reload it and try again.';

const ROW = 'intro/1.0.0.0.0.1';
const ROW2 = 'intro/1.0.0.0.0.2';
const ROW_TEXT = 'intro/1.0.0.0.0.1.0';
const OWN = 'Cause in minutes';
const TYPED = 'Cause in hours';
/** A first typed edit, and its undo (rule 7: `before` the text shown after the step, `text` '' for html-it's own). */
const TYPED_EDIT = { type: 'htmlit:text-edit', version: 1, id: ROW_TEXT, old: OWN, before: OWN, text: TYPED };
const TYPED_UNDO = { type: 'htmlit:text-edit', version: 1, id: ROW_TEXT, old: OWN, before: TYPED, text: '' };
/** The undo of a fill on two rows, one of which had a translate: the step's item order, `styles: null` for the other. */
const TWO_UNDO = {
  type: 'htmlit:layout-edits',
  version: 1,
  items: [
    { id: ROW2, before: { translate: '6px 0px', 'background-color': '#00a972' }, styles: { translate: '6px 0px' } },
    { id: ROW, before: { 'background-color': '#00a972' }, styles: null },
  ],
};
const TEXT_BOX = { kind: 'text', text: 'Text' };
const TEXT_BOX_LAYOUT = { position: 'absolute', left: '479px', top: '350px', width: '400px', height: '64px' };
/** The undo of an Add text box: both its entries back to null. */
const ADD_UNDO = {
  type: 'htmlit:hand-edit',
  version: 1,
  layout: [{ id: 'intro/h1', before: TEXT_BOX_LAYOUT, styles: null }],
  added: [{ id: 'intro/h1', before: TEXT_BOX, entry: null }],
  deleted: [],
};

type Props = Partial<React.ComponentProps<typeof HtmlitDeckFrame>> & Record<string, unknown>;

function element(props: Props = {}, info: Record<string, unknown> = INFO) {
  const Frame = HtmlitDeckFrame as unknown as React.ComponentType<Record<string, unknown>>;
  return <Frame sessionId="s1" info={info} onPresent={vi.fn()} {...props} />;
}

function frameOf(container: HTMLElement): HTMLIFrameElement {
  const frames = container.querySelectorAll('iframe[data-testid="htmlit-deck-frame"]');
  expect(frames).toHaveLength(1);
  return frames[0] as HTMLIFrameElement;
}

function fromDeck(source: MessageEventSource | null, data: Record<string, unknown>) {
  act(() => {
    window.dispatchEvent(new MessageEvent('message', { source, data }));
  });
}

function hostState(source: MessageEventSource | null, data: Record<string, unknown> = {}) {
  fromDeck(source, { type: 'htmlit:host-state', version: 1, theme: 'warm', notes: false, present: false, builds: false, ...data });
}

function pressEdit() {
  fireEvent.click(within(screen.getByRole('toolbar', { name: 'Deck toolbar' })).getByRole('button', { name: 'Edit' }));
}

function mountEditing(props: Props = {}) {
  const view = render(element({ textEditable: true, ...props }));
  const frame = frameOf(view.container);
  const post = vi.spyOn(frame.contentWindow!, 'postMessage');
  hostState(frame.contentWindow);
  pressEdit();
  expect(post.mock.calls).toEqual([[HIDE, '*'], [edit(true), '*']]);
  hostState(frame.contentWindow, { tellrEdit: true });
  post.mockClear();
  return { ...view, frame, post };
}

const chip = () => screen.queryByTestId('htmlit-text-status');
const chipText = () => (chip()?.textContent ?? '').trim();

async function flush() {
  await act(async () => {
    for (let i = 0; i < 6; i += 1) await Promise.resolve();
  });
}

beforeEach(() => {
  saveHtmlitText.mockReset();
  saveHtmlitLayout.mockReset();
  saveHtmlitLayouts.mockReset();
  saveHtmlitHand.mockReset();
});

afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
  document.body.innerHTML = '';
});

describe('an undo or redo of a typed edit saves as a typed edit', () => {
  it("an undo of a first edit saves the blank text (html-it's own), and the redo after it saves the typed text", async () => {
    saveHtmlitText.mockResolvedValueOnce({ id: ROW_TEXT, text: '', version: 4 });
    saveHtmlitText.mockResolvedValueOnce({ id: ROW_TEXT, text: TYPED, version: 5 });
    const onVersion = vi.fn();
    const { frame, post } = mountEditing({ onVersion });
    fromDeck(frame.contentWindow, TYPED_UNDO);
    await flush();
    fromDeck(frame.contentWindow, TYPED_EDIT);
    await flush();
    expect(saveHtmlitText.mock.calls).toEqual([
      ['s1', ROW_TEXT, OWN, '', 3],
      ['s1', ROW_TEXT, OWN, TYPED, 4],
    ]);
    expect(onVersion.mock.calls).toEqual([[4], [5]]);
    expect(chipText()).toBe('Saved');
    expect(post).not.toHaveBeenCalled();
  });

  it('a refused undo of a typed edit puts back the text the slide showed before the undo', async () => {
    saveHtmlitText.mockRejectedValue(new ApiError(409, CONFLICT));
    const { frame, post } = mountEditing({ onNotice: vi.fn() });
    fromDeck(frame.contentWindow, TYPED_UNDO);
    await flush();
    expect(post.mock.calls).toEqual([[{ type: 'htmlit:host-cmd', cmd: 'text', id: ROW_TEXT, text: TYPED }, '*']]);
    expect(chipText()).toBe(CONFLICT);
  });
});

describe('an undo of a layout gesture saves as a layout gesture', () => {
  it("saves the items in the step's order, null styles kept, and a refusal puts each back with its before", async () => {
    saveHtmlitLayouts.mockRejectedValue(new ApiError(409, CONFLICT));
    const { frame, post } = mountEditing({ onNotice: vi.fn() });
    fromDeck(frame.contentWindow, TWO_UNDO);
    await flush();
    expect(saveHtmlitLayouts).toHaveBeenCalledWith('s1', [
      { id: ROW2, styles: { translate: '6px 0px' } },
      { id: ROW, styles: null },
    ], 3);
    expect(post.mock.calls).toEqual([
      [{ type: 'htmlit:host-cmd', cmd: 'layout', id: ROW2, styles: TWO_UNDO.items[0].before }, '*'],
      [{ type: 'htmlit:host-cmd', cmd: 'layout', id: ROW, styles: TWO_UNDO.items[1].before }, '*'],
    ]);
  });
});

describe('an undo of an Add saves as a hand gesture', () => {
  it('saves both entries as null, and a refusal rebuilds the element: its entry, then its place', async () => {
    saveHtmlitHand.mockResolvedValueOnce({ layout: [{ id: 'intro/h1', styles: null }],
      added: [{ id: 'intro/h1', entry: null }], deleted: [], version: 4 });
    const { frame, post } = mountEditing({ onVersion: vi.fn(), onNotice: vi.fn() });
    fromDeck(frame.contentWindow, ADD_UNDO);
    await flush();
    expect(saveHtmlitHand).toHaveBeenCalledWith('s1', {
      layout: [{ id: 'intro/h1', styles: null }], added: [{ id: 'intro/h1', entry: null }], deleted: [],
    }, 3);
    expect(post).not.toHaveBeenCalled();
    saveHtmlitHand.mockRejectedValueOnce(new ApiError(409, CONFLICT));
    fromDeck(frame.contentWindow, ADD_UNDO);
    await flush();
    expect(saveHtmlitHand).toHaveBeenLastCalledWith('s1', {
      layout: [{ id: 'intro/h1', styles: null }], added: [{ id: 'intro/h1', entry: null }], deleted: [],
    }, 4);
    expect(post.mock.calls).toEqual([
      [{ type: 'htmlit:host-cmd', cmd: 'added', id: 'intro/h1', entry: TEXT_BOX }, '*'],
      [{ type: 'htmlit:host-cmd', cmd: 'layout', id: 'intro/h1', styles: TEXT_BOX_LAYOUT }, '*'],
    ]);
  });
});
