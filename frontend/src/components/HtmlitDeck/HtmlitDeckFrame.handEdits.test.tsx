/**
 * Task 16b: a Duplicate or Delete gesture on an html-it deck (`htmlit:hand-edit`): the frame's half.
 *
 * Contract (task-16b-constraints.md rules 14, 17 and 18):
 *   - `htmlit:hand-edit` `{type, version: 1, layout: [{id, before, styles}], added: [{id, before, entry}], deleted:
 *     [{id, before, entry}]}` from the frame's own window, each list 0 to 20 items with unique ids, at least one item
 *     overall, each `id` a string, each layout `before`/`styles` null or an object of strings (16a's reading), each
 *     added/deleted `before`/`entry` null or a plain object (a copy's entry carries a nested `texts` object), is handled
 *     exactly as 16a handles `htmlit:layout-edits`:
 *       - "Saving…", then ONE `api.saveHtmlitHand(sessionId, {layout: [{id, styles}], added: [{id, entry}], deleted:
 *         [{id, entry}]}, latestVersion)`, counted in the saves in flight (a version from elsewhere waits);
 *       - success: an own version (no reload), `onVersion(v)`, "Saved", each touched topic's thumbnail reloads at `v`,
 *         nothing is posted to the deck;
 *       - `ApiError` 409, 423 or 400: `onNotice(message, 'error')`, every item put back: the `added` items first
 *         (`{cmd:'added', id, entry: before}`), then the `deleted` items (`{cmd:'deleted', id, entry: before}`), then the
 *         `layout` items (`{cmd:'layout', id, styles: before}`), each list in its order; the chip shows the message, no
 *         Retry;
 *       - any other failure: "Not saved" with Retry, which repeats the same gesture with the latest version
 *         (`FailedSave` `{what:'hand'}`);
 *       - a viewer's or a mid-turn post: not saved, put back the same way, "Editing is off, so this change was not
 *         saved.".
 *     Anything else (no item at all, 21 in a list, a duplicate id in a list, a bad item, version 2, another window) is
 *     ignored: no save, no chip, no post.
 *
 * GAP RULING (test author): rule 18 says "added and deleted items first"; the put-back order is pinned as the added
 * list, then the deleted list, then the layout list (the order rule 14 names the lists in).
 *
 * Harness: as HtmlitDeckFrame.layoutEdits.test.tsx. The mocked `saveHtmlitHand` exists before the real one is written,
 * so these tests fail on behaviour, not on a missing import.
 *
 * SABOTAGE (for the reviewer):
 *   - save through saveHtmlitLayouts, or once per list          -> "one save" RED.
 *   - put back layout first, or skip the deleted list           -> the 409/423/400 test RED.
 *   - leave the save out of the saving count                    -> "a version from elsewhere waits" RED.
 *   - accept an empty gesture or 21 items                       -> the ignored table RED.
 */
import { act, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const saveHtmlitHand = vi.fn();
const saveHtmlitLayouts = vi.fn();
const saveHtmlitLayout = vi.fn();
vi.mock('../../services/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../services/api')>();
  return {
    ...actual,
    api: {
      ...actual.api,
      saveHtmlitHand: (...args: unknown[]) => saveHtmlitHand(...args),
      saveHtmlitLayouts: (...args: unknown[]) => saveHtmlitLayouts(...args),
      saveHtmlitLayout: (...args: unknown[]) => saveHtmlitLayout(...args),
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

const COPY_ENTRY = { kind: 'copy', of: 'intro/1.0.0.0.0.1', tag: 'div', texts: { '': 'Cause in minutes' } };
const COPY_LAYOUT = { position: 'absolute', left: '37px', top: '59px', width: '420px', height: '48px' };
/** A Duplicate of the nested row: one copy, its place, nothing deleted. */
const DUPLICATE = {
  type: 'htmlit:hand-edit',
  version: 1,
  layout: [{ id: 'intro/h1', before: null, styles: COPY_LAYOUT }],
  added: [{ id: 'intro/h1', before: null, entry: COPY_ENTRY }],
  deleted: [],
};
const DUPLICATE_SAVED = {
  layout: [{ id: 'intro/h1', styles: COPY_LAYOUT }],
  added: [{ id: 'intro/h1', entry: COPY_ENTRY }],
  deleted: [],
};
/** A Delete of a copy (on intro) and of a built card (on big-picture). */
const DELETE = {
  type: 'htmlit:hand-edit',
  version: 1,
  layout: [{ id: 'intro/h1', before: COPY_LAYOUT, styles: null }],
  added: [{ id: 'intro/h1', before: COPY_ENTRY, entry: null }],
  deleted: [
    { id: 'big-picture/1.0.1', before: null, entry: { tag: 'div' } },
    { id: 'big-picture/1.0.2', before: null, entry: { tag: 'div' } },
  ],
};
const DELETE_SAVED = {
  layout: [{ id: 'intro/h1', styles: null }],
  added: [{ id: 'intro/h1', entry: null }],
  deleted: [
    { id: 'big-picture/1.0.1', entry: { tag: 'div' } },
    { id: 'big-picture/1.0.2', entry: { tag: 'div' } },
  ],
};
const putBack = (cmd: string, id: string, field: 'entry' | 'styles', value: unknown) => ({
  type: 'htmlit:host-cmd', cmd, id, [field]: value,
});
const CONFLICT = 'The deck changed. Reload it and try again.';
const LOCKED = 'Someone else is editing this deck.';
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

function mountNotEditing(props: Props) {
  const view = render(element(props));
  const frame = frameOf(view.container);
  const post = vi.spyOn(frame.contentWindow!, 'postMessage');
  hostState(frame.contentWindow);
  post.mockClear();
  return { ...view, frame, post };
}

const chip = () => screen.queryByTestId('htmlit-text-status');
const chipText = () => (chip()?.textContent ?? '').trim();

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

/** Every put-back command of DELETE, in the pinned order: added, then deleted, then layout. */
const DELETE_PUT_BACK = [
  putBack('added', 'intro/h1', 'entry', COPY_ENTRY),
  putBack('deleted', 'big-picture/1.0.1', 'entry', null),
  putBack('deleted', 'big-picture/1.0.2', 'entry', null),
  putBack('layout', 'intro/h1', 'styles', COPY_LAYOUT),
];

beforeEach(() => {
  saveHtmlitHand.mockReset();
  saveHtmlitLayouts.mockReset();
  saveHtmlitLayout.mockReset();
});

afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
  document.body.innerHTML = '';
});

describe('a Duplicate or Delete gesture saves once', () => {
  it('shows Saving…, saves the three lists in one call with the current version, keeps the frame, shows Saved', async () => {
    const pending = deferred<typeof DUPLICATE_SAVED & { version: number }>();
    saveHtmlitHand.mockReturnValue(pending.promise);
    const onVersion = vi.fn();
    const onNotice = vi.fn();
    const { frame, post, container, rerender } = mountEditing({ onVersion, onNotice });
    expect(chip()).toBeNull();

    fromDeck(frame.contentWindow, DUPLICATE);
    expect(chipText()).toBe('Saving…');
    expect(saveHtmlitHand).toHaveBeenCalledTimes(1);
    expect(saveHtmlitHand).toHaveBeenCalledWith('s1', DUPLICATE_SAVED, 3);
    expect(saveHtmlitLayouts).not.toHaveBeenCalled();
    expect(saveHtmlitLayout).not.toHaveBeenCalled();

    await act(async () => {
      pending.resolve({ ...DUPLICATE_SAVED, version: 4 });
      await pending.promise;
    });
    await flush();
    expect(onVersion).toHaveBeenCalledWith(4);
    expect(chipText()).toBe('Saved');
    expect(post).not.toHaveBeenCalled();
    expect(onNotice).not.toHaveBeenCalled();

    rerender(element({ textEditable: true, onVersion, onNotice }, { ...INFO, version: 4 }));
    expect(frameOf(container)).toBe(frame);
    expect(frame.getAttribute('src')).toBe(`${htmlitFileUrl('s1', 'deck.html')}?v=3&builds=off`);
    expect(thumbSrcs()).toEqual([thumb('title', 3), thumb('big-picture', 3), thumb('intro', 4)]);
  });

  it('a gesture over two topics (a copy deleted on one, cards on another) reloads both thumbnails, and keeps null styles and entries', async () => {
    saveHtmlitHand.mockResolvedValue({ ...DELETE_SAVED, version: 4 });
    const { frame } = mountEditing({ onVersion: vi.fn() });
    fromDeck(frame.contentWindow, DELETE);
    await flush();
    expect(saveHtmlitHand).toHaveBeenCalledTimes(1);
    expect(saveHtmlitHand).toHaveBeenCalledWith('s1', DELETE_SAVED, 3);
    expect(thumbSrcs()).toEqual([thumb('title', 3), thumb('big-picture', 4), thumb('intro', 4)]);
  });

  it('a Delete of built elements alone (two empty lists) is saved', async () => {
    saveHtmlitHand.mockResolvedValue({ layout: [], added: [], deleted: DELETE_SAVED.deleted, version: 4 });
    const { frame } = mountEditing({ onVersion: vi.fn() });
    fromDeck(frame.contentWindow, { ...DELETE, layout: [], added: [] });
    await flush();
    expect(saveHtmlitHand).toHaveBeenCalledWith('s1', { layout: [], added: [], deleted: DELETE_SAVED.deleted }, 3);
  });

  it('twenty items in each list are one call', async () => {
    saveHtmlitHand.mockResolvedValue({ layout: [], added: [], deleted: [], version: 4 });
    const { frame } = mountEditing({ onVersion: vi.fn() });
    const ids = Array.from({ length: 20 }, (_, i) => `intro/h${i + 1}`);
    const message = {
      type: 'htmlit:hand-edit',
      version: 1,
      layout: ids.map((id) => ({ id, before: null, styles: COPY_LAYOUT })),
      added: ids.map((id) => ({ id, before: null, entry: COPY_ENTRY })),
      deleted: ids.map((_, i) => ({ id: `big-picture/1.${i}`, before: null, entry: { tag: 'div' } })),
    };
    fromDeck(frame.contentWindow, message);
    await flush();
    expect(saveHtmlitHand).toHaveBeenCalledTimes(1);
    const [, sent] = saveHtmlitHand.mock.calls[0];
    expect(sent.layout).toHaveLength(20);
    expect(sent.added).toHaveLength(20);
    expect(sent.deleted).toHaveLength(20);
  });

  it('the next save, a hand edit or a layout batch, uses the version the last save made', async () => {
    saveHtmlitHand.mockResolvedValueOnce({ ...DUPLICATE_SAVED, version: 4 });
    saveHtmlitLayouts.mockResolvedValueOnce({ items: [], version: 5 });
    saveHtmlitHand.mockResolvedValueOnce({ ...DELETE_SAVED, version: 6 });
    const { frame } = mountEditing({ onVersion: vi.fn() });
    fromDeck(frame.contentWindow, DUPLICATE);
    await flush();
    fromDeck(frame.contentWindow, {
      type: 'htmlit:layout-edits', version: 1, items: [
        { id: 'intro/h1', before: COPY_LAYOUT, styles: { ...COPY_LAYOUT, 'background-color': '#ff3621' } },
        { id: 'intro/1.0.0.0.0.1', before: null, styles: { 'background-color': '#ff3621' } },
      ],
    });
    await flush();
    fromDeck(frame.contentWindow, DELETE);
    await flush();
    expect(saveHtmlitHand.mock.calls).toEqual([['s1', DUPLICATE_SAVED, 3], ['s1', DELETE_SAVED, 5]]);
    expect(saveHtmlitLayouts.mock.calls.map((c) => c[2])).toEqual([4]);
  });

  it.each([
    [409, CONFLICT],
    [423, LOCKED],
    [400, 'That copy is not of this topic.'],
  ])('a %i tells the person, puts back the added, then the deleted, then the layout items, and shows the message with no Retry', async (status, message) => {
    saveHtmlitHand.mockRejectedValue(new ApiError(status, message));
    const onNotice = vi.fn();
    const onVersion = vi.fn();
    const { frame, post } = mountEditing({ onNotice, onVersion });
    fromDeck(frame.contentWindow, DELETE);
    await flush();
    expect(onNotice).toHaveBeenCalledTimes(1);
    expect(onNotice).toHaveBeenCalledWith(message, 'error');
    expect(post.mock.calls).toEqual(DELETE_PUT_BACK.map((m) => [m, '*']));
    expect(chipText()).toBe(message);
    expect(within(chip()!).queryByRole('button')).toBeNull();
    expect(onVersion).not.toHaveBeenCalled();
    expect(saveHtmlitHand).toHaveBeenCalledTimes(1);
  });

  it('a refused Duplicate puts the copy back out (entry null) and its layout back to none', async () => {
    saveHtmlitHand.mockRejectedValue(new ApiError(409, CONFLICT));
    const { frame, post } = mountEditing({ onNotice: vi.fn() });
    fromDeck(frame.contentWindow, DUPLICATE);
    await flush();
    expect(post.mock.calls).toEqual([
      [putBack('added', 'intro/h1', 'entry', null), '*'],
      [putBack('layout', 'intro/h1', 'styles', null), '*'],
    ]);
  });

  it('any other failure shows Not saved, and Retry repeats the same gesture', async () => {
    saveHtmlitHand.mockRejectedValueOnce(new ApiError(500, 'Could not save the layout.'));
    const onVersion = vi.fn();
    const { frame, post } = mountEditing({ onVersion, onNotice: vi.fn() });
    fromDeck(frame.contentWindow, DELETE);
    await flush();
    expect(chipText()).toContain('Not saved');
    const retry = within(chip()!).getByRole('button', { name: 'Retry' });
    expect(post).not.toHaveBeenCalled();
    expect(onVersion).not.toHaveBeenCalled();

    saveHtmlitHand.mockResolvedValueOnce({ ...DELETE_SAVED, version: 4 });
    fireEvent.click(retry);
    await flush();
    expect(saveHtmlitHand.mock.calls).toEqual([['s1', DELETE_SAVED, 3], ['s1', DELETE_SAVED, 3]]);
    expect(saveHtmlitLayouts).not.toHaveBeenCalled();
    expect(onVersion).toHaveBeenCalledWith(4);
    expect(chipText()).toBe('Saved');
  });

  it('a version from elsewhere while the gesture is saving waits, and the frame reloads once it answers', async () => {
    const pending = deferred<typeof DUPLICATE_SAVED & { version: number }>();
    saveHtmlitHand.mockReturnValue(pending.promise);
    const { frame, container, rerender } = mountEditing({ onVersion: vi.fn() });
    fromDeck(frame.contentWindow, DUPLICATE);
    rerender(element({ textEditable: true, onVersion: vi.fn() }, { ...INFO, version: 9 }));
    expect(frameOf(container)).toBe(frame);
    expect(frame.getAttribute('src')).toBe(`${htmlitFileUrl('s1', 'deck.html')}?v=3&builds=off`);
    await act(async () => {
      pending.resolve({ ...DUPLICATE_SAVED, version: 10 });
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
  ])('with %s nothing is saved and every item is put back in the same order', async (_label, props) => {
    const { frame, post } = mountNotEditing(props as Props);
    fromDeck(frame.contentWindow, DELETE);
    await flush();
    expect(saveHtmlitHand).not.toHaveBeenCalled();
    expect(post.mock.calls.map((c) => c[0])).toEqual(DELETE_PUT_BACK);
    expect(chipText()).toBe(NOT_ON);
  });

  it('a turn that starts mid-gesture: the hand edit the deck posts is not saved and is put back', async () => {
    const { frame, post, rerender } = mountEditing();
    rerender(element({ textEditable: false }));
    post.mockClear();
    fromDeck(frame.contentWindow, DUPLICATE);
    await flush();
    expect(saveHtmlitHand).not.toHaveBeenCalled();
    expect(post.mock.calls.map((c) => c[0])).toEqual([
      putBack('added', 'intro/h1', 'entry', null),
      putBack('layout', 'intro/h1', 'styles', null),
    ]);
  });
});

describe('a hand-edit message the frame ignores', () => {
  const many = (n: number) => Array.from({ length: n }, (_, i) => ({ id: `big-picture/1.${i}`, before: null, entry: { tag: 'div' } }));
  it.each([
    ['no item at all', { ...DUPLICATE, layout: [], added: [], deleted: [] }],
    ['21 deleted items', { ...DUPLICATE, layout: [], added: [], deleted: many(21) }],
    ['21 layout items', {
      ...DUPLICATE, added: [],
      layout: Array.from({ length: 21 }, (_, i) => ({ id: `intro/h${i + 1}`, before: null, styles: COPY_LAYOUT })),
    }],
    ['a duplicate id in the deleted list', { ...DUPLICATE, deleted: [many(1)[0], many(1)[0]] }],
    ['a duplicate id in the layout list', { ...DUPLICATE, layout: [DUPLICATE.layout[0], DUPLICATE.layout[0]] }],
    ['a list that is not a list', { ...DUPLICATE, deleted: 'big-picture/1.0.1' }],
    ['version 2', { ...DUPLICATE, version: 2 }],
    ['no version', { ...DUPLICATE, version: undefined }],
    ['an added id that is not a string', { ...DUPLICATE, added: [{ id: 7, before: null, entry: COPY_ENTRY }] }],
    ['an added entry that is a string', { ...DUPLICATE, added: [{ id: 'intro/h1', before: null, entry: 'copy' }] }],
    ['an added entry that is a list', { ...DUPLICATE, added: [{ id: 'intro/h1', before: null, entry: [COPY_ENTRY] }] }],
    ['an added item with no entry', { ...DUPLICATE, added: [{ id: 'intro/h1', before: null }] }],
    ['a deleted item with no before', { ...DUPLICATE, deleted: [{ id: 'big-picture/1.0.1', entry: { tag: 'div' } }] }],
    ['a layout styles holding a number', { ...DUPLICATE, layout: [{ id: 'intro/h1', before: null, styles: { left: 37 } }] }],
    ['a layout item with no styles', { ...DUPLICATE, layout: [{ id: 'intro/h1', before: null }] }],
    ['an item that is not an object', { ...DUPLICATE, deleted: ['big-picture/1.0.1'] }],
  ])('%s', async (_label, data) => {
    const { frame, post } = mountEditing({ onNotice: vi.fn() });
    fromDeck(frame.contentWindow, data as Record<string, unknown>);
    await flush();
    expect(saveHtmlitHand).not.toHaveBeenCalled();
    expect(saveHtmlitLayouts).not.toHaveBeenCalled();
    expect(chip()).toBeNull();
    expect(post).not.toHaveBeenCalled();
  });

  it('a well-formed hand edit from another window, or from the page itself', async () => {
    mountEditing();
    const other = document.createElement('iframe');
    document.body.appendChild(other);
    fromDeck(other.contentWindow, DUPLICATE);
    fromDeck(window, DUPLICATE);
    fromDeck(null, DUPLICATE);
    await flush();
    expect(saveHtmlitHand).not.toHaveBeenCalled();
    expect(chip()).toBeNull();
  });
});
