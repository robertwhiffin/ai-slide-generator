/**
 * Task 16a: a hand layout gesture that changes 2 to 20 elements (a multi-select move or nudge burst), and the select
 * limit hint: the frame's half.
 *
 * Contract (task-16a-constraints.md rules 4, 12, 19 and 20):
 *   - `htmlit:layout-edits` `{type, version: 1, items: [{id, before, styles}, ...]}` from the frame's own window, with
 *     2 to 20 items, each `id` a string and each `before`/`styles` `null` or an object whose values are all strings (the
 *     same reading as `htmlit:layout-edit`), is handled exactly as `htmlit:layout-edit` is, per batch:
 *       - the chip (`data-testid="htmlit-text-status"`) shows "Saving…", then ONE
 *         `api.saveHtmlitLayouts(sessionId, [{id, styles}, ...], latestVersion)` (never `saveHtmlitLayout`), counted in
 *         the saves in flight (a version from elsewhere waits until it answers, then the frame reloads once);
 *       - success: the version is the frame's own (no reload), `onVersion(v)`, "Saved", the items' topic thumbnail
 *         reloads at `v`, nothing is posted to the deck;
 *       - `ApiError` 409, 423 or 400: `onNotice(message, 'error')`, each item put back with
 *         `{cmd:'layout', id, styles: before}` in item order, the chip shows the message (no Retry);
 *       - any other failure: "Not saved" with Retry, which repeats the batch (same items) with the latest version;
 *       - while the person may not edit (`textEditable` false or `readOnly`, a viewer or a turn): nothing is saved, each
 *         item is put back, the chip says "Editing is off, so this change was not saved.".
 *     Anything else (1 item, 21 items, a bad item, version 2, another window) is ignored: no save, no chip, no post.
 *   - `htmlit:layout-edit` (one element) is unchanged: still `api.saveHtmlitLayout`.
 *   - `htmlit:select-limit` from the frame's own window shows `Select at most 20 things at once.` in a
 *     `<span data-testid="htmlit-select-hint" role="status">` in the deck bar for 3000 ms. One from another window is
 *     ignored. The frame sends the deck nothing new (its posts stay `edit` and the put-backs).
 *
 * Harness: `api.saveHtmlitLayouts`, `api.saveHtmlitLayout` and `api.saveHtmlitText` are mocked (the rest of the api module
 * is real, so `ApiError` is the real class). Deck messages are dispatched on `window` with the frame's `contentWindow` as
 * their source. The mocked `saveHtmlitLayouts` exists before the real one is written, so these tests fail on behaviour,
 * not on a missing import.
 *
 * SABOTAGE (for the reviewer):
 *   - save each item with saveHtmlitLayout, or the batch twice     -> "one save" RED.
 *   - put back only the first item, or in another order            -> the 409/423/400 test RED.
 *   - leave the batch out of the saving count                       -> "a version from elsewhere waits" RED.
 *   - accept 1 or 21 items, or a non-string style value             -> the ignored table RED.
 *   - the hint for 2999 ms or 3001+ ms, or another window's limit   -> the hint tests RED.
 */
import { act, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const saveHtmlitLayouts = vi.fn();
const saveHtmlitLayout = vi.fn();
const saveHtmlitText = vi.fn();
vi.mock('../../services/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../services/api')>();
  return {
    ...actual,
    api: {
      ...actual.api,
      saveHtmlitLayouts: (...args: unknown[]) => saveHtmlitLayouts(...args),
      saveHtmlitLayout: (...args: unknown[]) => saveHtmlitLayout(...args),
      saveHtmlitText: (...args: unknown[]) => saveHtmlitText(...args),
    },
  };
});

import { HtmlitDeckFrame } from './HtmlitDeckFrame';
import { ApiError, htmlitFileUrl, htmlitTopicUrl } from '../../services/api';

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
const ITEM_A = { id: 'big-picture/1.0.0', before: null, styles: { translate: '40px -20px' } };
const ITEM_B = {
  id: 'big-picture/1.0.2', before: { height: '300px' }, styles: { height: '300px', translate: '40px -20px' },
};
const MOVES = { type: 'htmlit:layout-edits', version: 1, items: [ITEM_A, ITEM_B] };
const SAVED_ITEMS = [
  { id: ITEM_A.id, styles: ITEM_A.styles },
  { id: ITEM_B.id, styles: ITEM_B.styles },
];
const putBack = (item: { id: string; before: Record<string, string> | null }) => ({
  type: 'htmlit:host-cmd', cmd: 'layout', id: item.id, styles: item.before,
});
const CONFLICT = 'The deck changed. Reload it and try again.';
const LOCKED = 'Someone else is editing this deck.';
const HINT = 'Select at most 20 things at once.';
const NOT_ON = 'Editing is off, so this change was not saved.';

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

/** An editor's frame with Edit on (as HtmlitDeckFrame.layout.test.tsx mounts it), its posts cleared. */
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

/** A frame for a person who may not edit (or a turn that has started): the deck's first report only. */
function mountNotEditing(props: Props) {
  const view = render(element(props));
  const frame = frameOf(view.container);
  const post = vi.spyOn(frame.contentWindow!, 'postMessage');
  hostState(frame.contentWindow);
  post.mockClear();
  return { ...view, frame, post };
}

function chip(): HTMLElement | null {
  return screen.queryByTestId('htmlit-text-status');
}

function chipText(): string {
  return (chip()?.textContent ?? '').trim();
}

function hint(): HTMLElement | null {
  return screen.queryByTestId('htmlit-select-hint');
}

function thumbSrcs(): (string | null)[] {
  return within(screen.getByTestId('htmlit-topic-ribbon'))
    .getAllByRole('button')
    .map((b) => b.querySelector('iframe')?.getAttribute('src') ?? null);
}

const thumb = (id: string, v: number) => `${htmlitTopicUrl('s1', id)}?v=${v}`;

function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (reason: unknown) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

async function flush() {
  await act(async () => {
    for (let i = 0; i < 6; i += 1) await Promise.resolve();
  });
}

beforeEach(() => {
  saveHtmlitLayouts.mockReset();
  saveHtmlitLayout.mockReset();
  saveHtmlitText.mockReset();
});

afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
  document.body.innerHTML = '';
});

describe('a gesture that changes several elements saves once', () => {
  it('shows Saving…, saves every item in one call with the current version, keeps the frame, shows Saved', async () => {
    const pending = deferred<{ items: typeof SAVED_ITEMS; version: number }>();
    saveHtmlitLayouts.mockReturnValue(pending.promise);
    const onVersion = vi.fn();
    const onNotice = vi.fn();
    const { frame, post, container, rerender } = mountEditing({ onVersion, onNotice });
    expect(chip()).toBeNull();

    fromDeck(frame.contentWindow, MOVES);
    expect(chipText()).toBe('Saving…');
    expect(saveHtmlitLayouts).toHaveBeenCalledTimes(1);
    expect(saveHtmlitLayouts).toHaveBeenCalledWith('s1', SAVED_ITEMS, 3);
    expect(saveHtmlitLayout).not.toHaveBeenCalled();
    expect(saveHtmlitText).not.toHaveBeenCalled();

    await act(async () => {
      pending.resolve({ items: SAVED_ITEMS, version: 4 });
      await pending.promise;
    });
    await flush();
    expect(onVersion).toHaveBeenCalledWith(4);
    expect(chipText()).toBe('Saved');
    expect(post).not.toHaveBeenCalled();
    expect(onNotice).not.toHaveBeenCalled();

    // the version is the frame's own: no reload; the items' topic thumbnail reloads at it
    rerender(element({ textEditable: true, onVersion, onNotice }, { ...INFO, version: 4 }));
    expect(frameOf(container)).toBe(frame);
    expect(frame.getAttribute('src')).toBe(`${htmlitFileUrl('s1', 'deck.html')}?v=3&builds=off`);
    expect(thumbSrcs()).toEqual([thumb('title', 3), thumb('big-picture', 4), thumb('intro', 3)]);
  });

  it('carries null styles for an item put back where html-it had it, and 20 items in one call', async () => {
    saveHtmlitLayouts.mockResolvedValue({ items: [], version: 4 });
    const { frame } = mountEditing({ onVersion: vi.fn() });
    const twenty = Array.from({ length: 20 }, (_, i) => ({
      id: `intro/1.${i}`, before: i === 0 ? { translate: '5px 5px' } : null, styles: i === 0 ? null : { translate: `${i}px 0px` },
    }));
    fromDeck(frame.contentWindow, { type: 'htmlit:layout-edits', version: 1, items: twenty });
    await flush();
    expect(saveHtmlitLayouts).toHaveBeenCalledTimes(1);
    expect(saveHtmlitLayouts).toHaveBeenCalledWith('s1', twenty.map((it) => ({ id: it.id, styles: it.styles })), 3);
  });

  it('the next save, one element or several, uses the version the last save made', async () => {
    saveHtmlitLayouts.mockResolvedValueOnce({ items: SAVED_ITEMS, version: 4 });
    saveHtmlitLayout.mockResolvedValueOnce({ id: ITEM_A.id, styles: { width: '300px' }, version: 5 });
    saveHtmlitLayouts.mockResolvedValueOnce({ items: SAVED_ITEMS, version: 6 });
    const { frame } = mountEditing({ onVersion: vi.fn() });
    fromDeck(frame.contentWindow, MOVES);
    await flush();
    fromDeck(frame.contentWindow, {
      type: 'htmlit:layout-edit', version: 1, id: ITEM_A.id, before: ITEM_A.styles, styles: { width: '300px' },
    });
    await flush();
    fromDeck(frame.contentWindow, MOVES);
    await flush();
    expect(saveHtmlitLayouts.mock.calls).toEqual([['s1', SAVED_ITEMS, 3], ['s1', SAVED_ITEMS, 5]]);
    expect(saveHtmlitLayout.mock.calls).toEqual([['s1', ITEM_A.id, { width: '300px' }, 4]]);
  });

  it.each([
    [409, CONFLICT],
    [423, LOCKED],
    [400, 'That box size is out of range.'],
  ])('a %i tells the person, puts every item back in order, and the chip shows the message with no Retry', async (status, message) => {
    saveHtmlitLayouts.mockRejectedValue(new ApiError(status, message));
    const onNotice = vi.fn();
    const onVersion = vi.fn();
    const { frame, post } = mountEditing({ onNotice, onVersion });
    fromDeck(frame.contentWindow, MOVES);
    await flush();
    expect(onNotice).toHaveBeenCalledTimes(1);
    expect(onNotice).toHaveBeenCalledWith(message, 'error');
    expect(post.mock.calls).toEqual([[putBack(ITEM_A), '*'], [putBack(ITEM_B), '*']]);
    expect(chipText()).toBe(message);
    expect(within(chip()!).queryByRole('button')).toBeNull();
    expect(onVersion).not.toHaveBeenCalled();
    expect(saveHtmlitLayouts).toHaveBeenCalledTimes(1);
  });

  it('any other failure shows Not saved, and Retry repeats the same batch with the latest version', async () => {
    saveHtmlitLayouts.mockRejectedValueOnce(new ApiError(500, 'Could not save the layout.'));
    const onVersion = vi.fn();
    const { frame, post } = mountEditing({ onVersion, onNotice: vi.fn() });
    fromDeck(frame.contentWindow, MOVES);
    await flush();
    expect(chipText()).toContain('Not saved');
    const retry = within(chip()!).getByRole('button', { name: 'Retry' });
    expect(post).not.toHaveBeenCalled();
    expect(onVersion).not.toHaveBeenCalled();

    saveHtmlitLayouts.mockResolvedValueOnce({ items: SAVED_ITEMS, version: 4 });
    fireEvent.click(retry);
    await flush();
    expect(saveHtmlitLayouts.mock.calls).toEqual([['s1', SAVED_ITEMS, 3], ['s1', SAVED_ITEMS, 3]]);
    expect(saveHtmlitLayout).not.toHaveBeenCalled();
    expect(onVersion).toHaveBeenCalledWith(4);
    expect(chipText()).toBe('Saved');
  });

  it('a version from elsewhere while the batch is saving waits, and the frame reloads once it answers', async () => {
    const pending = deferred<{ items: typeof SAVED_ITEMS; version: number }>();
    saveHtmlitLayouts.mockReturnValue(pending.promise);
    const { frame, container, rerender } = mountEditing({ onVersion: vi.fn() });
    fromDeck(frame.contentWindow, MOVES);
    rerender(element({ textEditable: true, onVersion: vi.fn() }, { ...INFO, version: 9 }));
    expect(frameOf(container)).toBe(frame);
    expect(frame.getAttribute('src')).toBe(`${htmlitFileUrl('s1', 'deck.html')}?v=3&builds=off`);
    await act(async () => {
      pending.resolve({ items: SAVED_ITEMS, version: 10 });
      await pending.promise;
    });
    await flush();
    const next = frameOf(container);
    expect(next).not.toBe(frame);
    expect(next.getAttribute('src')).toBe(`${htmlitFileUrl('s1', 'deck.html')}?v=10&builds=off`);
  });

  it.each([
    ['textEditable false', { textEditable: false }],
    ['readOnly', { textEditable: true, readOnly: true }],
  ])('with %s nothing is saved and every item is put back', async (_label, props) => {
    const { frame, post } = mountNotEditing(props as Props);
    fromDeck(frame.contentWindow, MOVES);
    await flush();
    expect(saveHtmlitLayouts).not.toHaveBeenCalled();
    expect(saveHtmlitLayout).not.toHaveBeenCalled();
    expect(post.mock.calls.map((c) => c[0])).toEqual([putBack(ITEM_A), putBack(ITEM_B)]);
    expect(chipText()).toBe(NOT_ON);
  });

  it('a turn that starts mid-gesture: the batch the deck posts is not saved and is put back', async () => {
    const { frame, post, rerender } = mountEditing();
    rerender(element({ textEditable: false }));
    post.mockClear();
    fromDeck(frame.contentWindow, MOVES);
    await flush();
    expect(saveHtmlitLayouts).not.toHaveBeenCalled();
    expect(post.mock.calls.map((c) => c[0])).toEqual([putBack(ITEM_A), putBack(ITEM_B)]);
  });
});

describe('a layouts message the frame ignores', () => {
  const many = (n: number) => Array.from({ length: n }, (_, i) => ({ id: `intro/1.${i}`, before: null, styles: { translate: '1px 0px' } }));
  it.each([
    ['one item (one element is a layout-edit)', { ...MOVES, items: [ITEM_A] }],
    ['no items', { ...MOVES, items: [] }],
    ['21 items', { ...MOVES, items: many(21) }],
    ['items that are not a list', { ...MOVES, items: { 0: ITEM_A, 1: ITEM_B } }],
    ['no items field', { type: 'htmlit:layout-edits', version: 1 }],
    ['version 2', { ...MOVES, version: 2 }],
    ['no version', { ...MOVES, version: undefined }],
    ['an item id that is not a string', { ...MOVES, items: [ITEM_A, { ...ITEM_B, id: 7 }] }],
    ['an item with no styles', { ...MOVES, items: [ITEM_A, { id: ITEM_B.id, before: null }] }],
    ['an item with no before', { ...MOVES, items: [ITEM_A, { id: ITEM_B.id, styles: ITEM_B.styles }] }],
    ['an item whose styles is a string', { ...MOVES, items: [ITEM_A, { ...ITEM_B, styles: 'translate: 1px 0px' }] }],
    ['an item whose styles holds a number', { ...MOVES, items: [ITEM_A, { ...ITEM_B, styles: { height: 300 } }] }],
    ['an item whose before is a list', { ...MOVES, items: [ITEM_A, { ...ITEM_B, before: ['300px'] }] }],
    ['an item that is not an object', { ...MOVES, items: [ITEM_A, 'big-picture/1.0.2'] }],
  ])('%s', async (_label, data) => {
    const { frame, post } = mountEditing({ onNotice: vi.fn() });
    fromDeck(frame.contentWindow, data as Record<string, unknown>);
    await flush();
    expect(saveHtmlitLayouts).not.toHaveBeenCalled();
    expect(saveHtmlitLayout).not.toHaveBeenCalled();
    expect(chip()).toBeNull();
    expect(post).not.toHaveBeenCalled();
  });

  it('a well-formed batch from another window, or from the page itself', async () => {
    mountEditing();
    const other = document.createElement('iframe');
    document.body.appendChild(other);
    fromDeck(other.contentWindow, MOVES);
    fromDeck(window, MOVES);
    fromDeck(null, MOVES);
    await flush();
    expect(saveHtmlitLayouts).not.toHaveBeenCalled();
    expect(chip()).toBeNull();
  });
});

describe('the select limit hint', () => {
  it('shows "Select at most 20 things at once." in the deck bar for 3000 ms, and posts nothing to the deck', () => {
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] });
    const { frame, post } = mountEditing();
    expect(hint()).toBeNull();
    fromDeck(frame.contentWindow, { type: 'htmlit:select-limit', version: 1 });
    const shown = hint();
    expect(shown).not.toBeNull();
    expect(shown!.tagName).toBe('SPAN');
    expect(shown!.getAttribute('role')).toBe('status');
    expect((shown!.textContent ?? '').trim()).toBe(HINT);
    const bar = screen.getByRole('toolbar', { name: 'Deck toolbar' }).parentElement!;
    expect(bar.contains(shown)).toBe(true);
    expect(screen.getByTestId('htmlit-deck').contains(shown)).toBe(true);
    act(() => {
      vi.advanceTimersByTime(2999);
    });
    expect(hint()).not.toBeNull();
    act(() => {
      vi.advanceTimersByTime(1);
    });
    expect(hint()).toBeNull();
    expect(post).not.toHaveBeenCalled();
    expect(saveHtmlitLayouts).not.toHaveBeenCalled();
    expect(chip()).toBeNull();
  });

  it('a select-limit from another window, or from the page itself, shows nothing', () => {
    mountEditing();
    const other = document.createElement('iframe');
    document.body.appendChild(other);
    fromDeck(other.contentWindow, { type: 'htmlit:select-limit', version: 1 });
    fromDeck(window, { type: 'htmlit:select-limit', version: 1 });
    expect(hint()).toBeNull();
  });
});
