/**
 * Moving and resizing boxes on html-it slides (Task 9, the way #406 lays out Tellr slides): the frame's half.
 *
 * Contract (task-9-constraints.md "Frontend", with PLAN-CORRECTIONS Addendum (Task 2b): box moves work only with builds
 * off, and Addendum (Task 8): the chip, `onNotice` and the reload hold):
 *   - No new prop. Task 12b replaces Task 9's "`layout-edit` right after every `text-edit`, with `editOn =
 *     textEditable && !deck.builds`": the frame sends one switch for typing and boxes, `{cmd:'edit', value: editOn}`,
 *     with `editOn = textEditable && editWant && !deck.builds` (`editWant` is the Edit button, off at mount and on
 *     every new frame), by the same on-change rule: after a frame's first `htmlit:host-state`, and again only when
 *     `editOn` changes. It never sends `text-edit` or `layout-edit`. With `textEditable` false nothing about layout is
 *     ever posted (task-12b-constraints.md items 4-11; the toggle itself is in HtmlitDeckFrame.editToggle.test.tsx).
 *   - `htmlit:layout-edit` from the frame's own window, `version === 1`, `id` a string, `before` and `styles` each `null`
 *     or an object whose values are all strings: the chip (`data-testid="htmlit-text-status"`) shows "Saving…", then
 *     `api.saveHtmlitLayout(sessionId, id, styles, latestVersion)`. Anything else is ignored.
 *       - Success: the version is the frame's own (no reload), `onVersion(v)`, "Saved" for 1500 ms, nothing posted.
 *       - `ApiError` 409 or 423: `onNotice(message, 'error')`, `{cmd:'layout', id, styles: before}` to the deck, the chip
 *         shows the message (no Retry).
 *       - Any other failure: "Not saved" with Retry, which repeats this layout save.
 *   - A layout save counts as a save in flight: a version from elsewhere waits until it answers, then the frame reloads.
 *
 * Harness: `api.saveHtmlitLayout` and `api.saveHtmlitText` are mocked (the rest of the module is real, so `ApiError` is
 * the real class). Deck messages are dispatched on `window` with the frame's `contentWindow` as their source.
 *
 * SABOTAGE (for the reviewer):
 *   - post edit on every host-state, or edit on without the Edit press   -> the posting-rule tests RED.
 *   - post text-edit or layout-edit again                               -> "one edit command" RED.
 *   - no `{cmd:'layout', styles: before}` on 409/423                    -> "puts the box back" RED.
 *   - save `before` instead of `styles`, or a stale version             -> the save tests RED.
 *   - accept a non-string style value or another window's edit         -> the ignored-messages table RED.
 *   - leave the layout save out of the saving count                     -> "a version from elsewhere waits" RED.
 */
import { act, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const saveHtmlitLayout = vi.fn();
const saveHtmlitText = vi.fn();
vi.mock('../../services/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../services/api')>();
  return {
    ...actual,
    api: {
      ...actual.api,
      saveHtmlitLayout: (...args: unknown[]) => saveHtmlitLayout(...args),
      saveHtmlitText: (...args: unknown[]) => saveHtmlitText(...args),
    },
  };
});

import { HtmlitDeckFrame } from './HtmlitDeckFrame';
import { ApiError, htmlitFileUrl } from '../../services/api';

const INFO = { version: 3, title: 'Churn story', mode: 'demo', updated_at: '2026-12-07T10:00:00Z', kit_version: '0.5.3' };
const HIDE = { type: 'htmlit:host-cmd', cmd: 'toolbar', value: false };
const textEdit = (value: boolean) => ({ type: 'htmlit:host-cmd', cmd: 'text-edit', value });
const layoutEdit = (value: boolean) => ({ type: 'htmlit:host-cmd', cmd: 'layout-edit', value });
// Task 12b: one switch for typing and boxes, sent only once the person presses Edit.
const edit = (value: boolean) => ({ type: 'htmlit:host-cmd', cmd: 'edit', value });
const builds = (value: boolean) => ({ type: 'htmlit:host-cmd', cmd: 'builds', value });
const MOVE = {
  type: 'htmlit:layout-edit', version: 1, id: 'big-picture/1.0.1',
  before: { height: '300px' }, styles: { height: '300px', translate: '40px -20px' },
};
const PUT_BACK = { type: 'htmlit:host-cmd', cmd: 'layout', id: MOVE.id, styles: MOVE.before };
const CONFLICT = 'The deck changed. Reload it and try again.';
const LOCKED = 'Someone else is editing this deck.';

type Props = Partial<React.ComponentProps<typeof HtmlitDeckFrame>> & Record<string, unknown>;

function frameOf(container: HTMLElement): HTMLIFrameElement {
  const frames = container.querySelectorAll('iframe[data-testid="htmlit-deck-frame"]');
  expect(frames).toHaveLength(1);
  return frames[0] as HTMLIFrameElement;
}

function element(props: Props = {}, info = INFO) {
  const Frame = HtmlitDeckFrame as unknown as React.ComponentType<Record<string, unknown>>;
  return <Frame sessionId="s1" info={info} onPresent={vi.fn()} {...props} />;
}

function mount(props: Props = {}) {
  const view = render(element(props));
  const frame = frameOf(view.container);
  const post = vi.spyOn(frame.contentWindow!, 'postMessage');
  return { ...view, frame, post };
}

function fromDeck(source: MessageEventSource | null, data: Record<string, unknown>) {
  act(() => {
    window.dispatchEvent(new MessageEvent('message', { source, data }));
  });
}

function hostState(source: MessageEventSource | null, data: Record<string, unknown> = {}) {
  fromDeck(source, { type: 'htmlit:host-state', version: 1, theme: 'warm', notes: false, present: false, builds: false, ...data });
}

function editPosts(post: ReturnType<typeof vi.spyOn>) {
  return post.mock.calls.filter((c) => {
    const cmd = (c[0] as { cmd?: string } | undefined)?.cmd;
    return cmd === 'text-edit' || cmd === 'layout-edit' || cmd === 'edit';
  });
}

/** Tellr's Edit button in the deck bar (Task 12b). */
function pressEdit() {
  fireEvent.click(within(screen.getByRole('toolbar', { name: 'Deck toolbar' })).getByRole('button', { name: 'Edit' }));
}

function layoutPosts(post: ReturnType<typeof vi.spyOn>) {
  return post.mock.calls.filter((c) => (c[0] as { cmd?: string } | undefined)?.cmd === 'layout');
}

function chip(): HTMLElement | null {
  return screen.queryByTestId('htmlit-text-status');
}

function chipText(): string {
  return (chip()?.textContent ?? '').trim();
}

/** Mount an editor's frame, let the deck send its first report (builds off), press Edit (Task 12b: editing is off
 * until the person turns it on), let the deck report it, and watch what follows. */
function mountEditing(props: Props = {}) {
  const mounted = mount({ textEditable: true, ...props });
  hostState(mounted.frame.contentWindow);
  expect(editPosts(mounted.post)).toEqual([]);
  pressEdit();
  expect(editPosts(mounted.post)).toEqual([[edit(true), '*']]);
  hostState(mounted.frame.contentWindow, { tellrEdit: true });
  mounted.post.mockClear();
  return mounted;
}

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
    await Promise.resolve();
    await Promise.resolve();
  });
}

beforeEach(() => {
  saveHtmlitLayout.mockReset();
  saveHtmlitText.mockReset();
});

afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
  document.body.innerHTML = '';
});

// Task 12b replaces this block's Task 9 rule ("layout-edit right after every text-edit, on whenever builds are off"):
// one `edit` switch for typing and boxes, sent only once the person presses Edit. Each test below is the exact
// replacement of the Task 9 test it is named after.
describe('the frame turns layout editing on and off with text editing', () => {
  // replaces "posts layout-edit true right after text-edit true, once, after the first host-state"
  it('posts one edit true for typing and boxes once Edit is pressed after the first host-state, and no text-edit or layout-edit', () => {
    const { frame, post } = mount({ textEditable: true });
    expect(editPosts(post)).toEqual([]);
    hostState(frame.contentWindow);
    expect(post.mock.calls).toEqual([[HIDE, '*']]);
    pressEdit();
    expect(post.mock.calls).toEqual([[HIDE, '*'], [edit(true), '*']]);
    hostState(frame.contentWindow, { tellrEdit: true });
    hostState(frame.contentWindow, { theme: 'dark', notes: true, tellrEdit: true });
    expect(post.mock.calls).toEqual([[HIDE, '*'], [edit(true), '*']]);
    expect(post.mock.calls).not.toContainEqual([textEdit(true), '*']);
    expect(post.mock.calls).not.toContainEqual([layoutEdit(true), '*']);
  });

  // replaces "posts layout-edit false after text-edit false when the prop turns false, and both true when it turns back"
  it('posts edit false when the prop turns false, and edit true again only when Edit is pressed after it turns back', () => {
    const { frame, post, rerender } = mountEditing();
    rerender(element({ textEditable: false }));
    expect(post.mock.calls).toEqual([[edit(false), '*']]);
    hostState(frame.contentWindow);
    expect(post.mock.calls).toHaveLength(1);
    rerender(element({ textEditable: true }));
    expect(post.mock.calls).toEqual([[edit(false), '*']]);
    pressEdit();
    expect(post.mock.calls).toEqual([[edit(false), '*'], [edit(true), '*']]);
  });

  // replaces "builds on turns layout editing off, and builds off again turns it back on"
  it('builds on turns layout editing off, and builds off again leaves it off until Edit is pressed', () => {
    const { frame, post } = mountEditing();
    hostState(frame.contentWindow, { builds: true });
    expect(post.mock.calls).toEqual([[edit(false), '*']]);
    hostState(frame.contentWindow, { builds: true });
    expect(post.mock.calls).toHaveLength(1);
    hostState(frame.contentWindow, { builds: false });
    expect(post.mock.calls).toEqual([[edit(false), '*']]);
    pressEdit();
    expect(post.mock.calls).toEqual([[edit(false), '*'], [edit(true), '*']]);
  });

  // replaces "a deck whose first report has builds on gets no layout-edit until builds turn off"
  it('a deck whose first report has builds on gets no edit command until Edit turns builds off and the deck reports it', () => {
    const { frame, post } = mount({ textEditable: true });
    hostState(frame.contentWindow, { builds: true });
    expect(editPosts(post)).toEqual([]);
    pressEdit();
    expect(editPosts(post)).toEqual([]);
    expect(post.mock.calls).toContainEqual([builds(false), '*']);
    hostState(frame.contentWindow, { builds: false });
    expect(editPosts(post)).toEqual([[edit(true), '*']]);
  });

  it('with textEditable false (or not given) nothing about layout is ever posted', () => {
    for (const props of [{}, { textEditable: false }] as Props[]) {
      const { frame, post, rerender, unmount } = mount(props);
      hostState(frame.contentWindow);
      hostState(frame.contentWindow, { builds: true });
      hostState(frame.contentWindow, { builds: false });
      rerender(element({ ...props }));
      expect(editPosts(post)).toEqual([]);
      expect(layoutPosts(post)).toEqual([]);
      unmount();
      document.body.innerHTML = '';
    }
  });

  // replaces "a new frame gets layout-edit true again after its first host-state"
  it('a new frame starts with Edit off: its first host-state gets no edit command, and Edit pressed sends edit true', () => {
    const { frame, container, rerender } = mountEditing();
    rerender(element({ textEditable: true }, { ...INFO, version: 4 }));
    const next = frameOf(container);
    expect(next).not.toBe(frame);
    const nextPost = vi.spyOn(next.contentWindow!, 'postMessage');
    expect(editPosts(nextPost)).toEqual([]);
    hostState(next.contentWindow);
    expect(nextPost.mock.calls).toEqual([[HIDE, '*']]);
    pressEdit();
    expect(editPosts(nextPost)).toEqual([[edit(true), '*']]);
  });
});

describe('a moved or resized box saves', () => {
  it('shows Saving…, saves the new styles with the current version, keeps the frame, and shows Saved for 1.5 s', async () => {
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] });
    const pending = deferred<{ id: string; styles: Record<string, string> | null; version: number }>();
    saveHtmlitLayout.mockReturnValue(pending.promise);
    const onVersion = vi.fn();
    const onNotice = vi.fn();
    const { frame, post, container, rerender } = mountEditing({ onVersion, onNotice });
    expect(chip()).toBeNull();

    fromDeck(frame.contentWindow, MOVE);
    expect(chipText()).toBe('Saving…');
    expect(saveHtmlitLayout).toHaveBeenCalledTimes(1);
    expect(saveHtmlitLayout).toHaveBeenCalledWith('s1', MOVE.id, MOVE.styles, 3);
    expect(saveHtmlitText).not.toHaveBeenCalled();

    await act(async () => {
      pending.resolve({ id: MOVE.id, styles: MOVE.styles, version: 4 });
      await pending.promise;
    });
    await flush();
    expect(onVersion).toHaveBeenCalledWith(4);
    expect(chipText()).toBe('Saved');
    expect(post).not.toHaveBeenCalled();
    expect(onNotice).not.toHaveBeenCalled();

    // the version is the frame's own: no reload
    rerender(element({ textEditable: true, onVersion, onNotice }, { ...INFO, version: 4 }));
    expect(frameOf(container)).toBe(frame);
    expect(frame.getAttribute('src')).toBe(`${htmlitFileUrl('s1', 'deck.html')}?v=3&builds=off`);

    act(() => {
      vi.advanceTimersByTime(1400);
    });
    expect(chipText()).toBe('Saved');
    act(() => {
      vi.advanceTimersByTime(100);
    });
    expect(chip()).toBeNull();
  });

  it('a move back to no layout saves null styles', async () => {
    saveHtmlitLayout.mockResolvedValue({ id: MOVE.id, styles: null, version: 4 });
    const { frame } = mountEditing();
    fromDeck(frame.contentWindow, { ...MOVE, before: { translate: '40px -20px' }, styles: null });
    await flush();
    expect(saveHtmlitLayout).toHaveBeenCalledWith('s1', MOVE.id, null, 3);
  });

  it('the next save, layout or text, uses the version the last save made', async () => {
    saveHtmlitLayout.mockResolvedValueOnce({ id: MOVE.id, styles: MOVE.styles, version: 4 });
    const { frame } = mountEditing({ onVersion: vi.fn() });
    fromDeck(frame.contentWindow, MOVE);
    await flush();
    saveHtmlitLayout.mockResolvedValueOnce({ id: 'big-picture/1.0.0', styles: { width: '300px' }, version: 5 });
    fromDeck(frame.contentWindow, { ...MOVE, id: 'big-picture/1.0.0', before: null, styles: { width: '300px' } });
    await flush();
    saveHtmlitText.mockResolvedValueOnce({ id: 'title/0.1.0', text: 'to a plan, today', version: 6 });
    fromDeck(frame.contentWindow, {
      type: 'htmlit:text-edit', version: 1, id: 'title/0.1.0', old: 'to a plan', before: 'to a plan',
      text: 'to a plan, today',
    });
    await flush();
    expect(saveHtmlitLayout.mock.calls).toEqual([
      ['s1', MOVE.id, MOVE.styles, 3],
      ['s1', 'big-picture/1.0.0', { width: '300px' }, 4],
    ]);
    expect(saveHtmlitText.mock.calls).toEqual([['s1', 'title/0.1.0', 'to a plan', 'to a plan, today', 5]]);
  });

  it.each([
    [409, CONFLICT],
    [423, LOCKED],
  ])('a %i tells the person, puts the box back, and the chip shows the message with no Retry', async (status, message) => {
    saveHtmlitLayout.mockRejectedValue(new ApiError(status, message));
    const onNotice = vi.fn();
    const onVersion = vi.fn();
    const { frame, post } = mountEditing({ onNotice, onVersion });
    fromDeck(frame.contentWindow, MOVE);
    await flush();
    expect(onNotice).toHaveBeenCalledTimes(1);
    expect(onNotice).toHaveBeenCalledWith(message, 'error');
    expect(post.mock.calls).toEqual([[PUT_BACK, '*']]);
    expect(chipText()).toBe(message);
    expect(within(chip()!).queryByRole('button')).toBeNull();
    expect(onVersion).not.toHaveBeenCalled();
    expect(saveHtmlitLayout).toHaveBeenCalledTimes(1);
  });

  it('a 409 on a box that had no layout puts it back with null styles', async () => {
    saveHtmlitLayout.mockRejectedValue(new ApiError(409, CONFLICT));
    const { frame, post } = mountEditing();
    fromDeck(frame.contentWindow, { ...MOVE, before: null, styles: { translate: '12px 0px' } });
    await flush();
    expect(post.mock.calls).toEqual([[{ type: 'htmlit:host-cmd', cmd: 'layout', id: MOVE.id, styles: null }, '*']]);
    expect(chipText()).toBe(CONFLICT);
  });

  it('any other failure shows Not saved, and Retry repeats the same layout save', async () => {
    saveHtmlitLayout.mockRejectedValueOnce(new ApiError(500, 'Could not save the layout.'));
    const onVersion = vi.fn();
    const { frame, post } = mountEditing({ onVersion, onNotice: vi.fn() });
    fromDeck(frame.contentWindow, MOVE);
    await flush();
    expect(chipText()).toContain('Not saved');
    const retry = within(chip()!).getByRole('button', { name: 'Retry' });
    expect(retry.getAttribute('type')).toBe('button');
    expect(layoutPosts(post)).toEqual([]);
    expect(onVersion).not.toHaveBeenCalled();

    saveHtmlitLayout.mockResolvedValueOnce({ id: MOVE.id, styles: MOVE.styles, version: 4 });
    fireEvent.click(retry);
    await flush();
    expect(saveHtmlitLayout.mock.calls).toEqual([
      ['s1', MOVE.id, MOVE.styles, 3],
      ['s1', MOVE.id, MOVE.styles, 3],
    ]);
    expect(saveHtmlitText).not.toHaveBeenCalled();
    expect(onVersion).toHaveBeenCalledWith(4);
    expect(chipText()).toBe('Saved');
  });

  it('a network failure shows Not saved, and a Retry that fails again stays Not saved', async () => {
    saveHtmlitLayout.mockRejectedValue(new TypeError('Failed to fetch'));
    const { frame } = mountEditing();
    fromDeck(frame.contentWindow, MOVE);
    await flush();
    expect(chipText()).toContain('Not saved');
    fireEvent.click(within(chip()!).getByRole('button', { name: 'Retry' }));
    await flush();
    expect(saveHtmlitLayout).toHaveBeenCalledTimes(2);
    expect(chipText()).toContain('Not saved');
    expect(within(chip()!).getByRole('button', { name: 'Retry' })).toBeTruthy();
  });
});

describe('a layout save holds a reload until it answers', () => {
  it('a version from elsewhere while a layout save is in flight waits, and the frame reloads once it answers', async () => {
    const pending = deferred<{ id: string; styles: Record<string, string> | null; version: number }>();
    saveHtmlitLayout.mockReturnValue(pending.promise);
    const { frame, container, rerender } = mountEditing({ onVersion: vi.fn() });
    fromDeck(frame.contentWindow, MOVE);
    rerender(element({ textEditable: true, onVersion: vi.fn() }, { ...INFO, version: 9 }));
    expect(frameOf(container)).toBe(frame);
    expect(frame.getAttribute('src')).toBe(`${htmlitFileUrl('s1', 'deck.html')}?v=3&builds=off`);
    await act(async () => {
      pending.resolve({ id: MOVE.id, styles: MOVE.styles, version: 10 });
      await pending.promise;
    });
    await flush();
    // as a typed-text save (HtmlitDeckFrame.textEditSaveHold.test.tsx): one reload, to the latest version
    const next = frameOf(container);
    expect(next).not.toBe(frame);
    expect(next.getAttribute('src')).toBe(`${htmlitFileUrl('s1', 'deck.html')}?v=10&builds=off`);
  });
});

describe('messages the frame ignores', () => {
  it.each([
    ['version 2', { ...MOVE, version: 2 }],
    ['no version', { ...MOVE, version: undefined }],
    ['an id that is not a string', { ...MOVE, id: ['big-picture/1.0.1'] }],
    ['no id', { ...MOVE, id: undefined }],
    ['no before', { ...MOVE, before: undefined }],
    ['no styles', { ...MOVE, styles: undefined }],
    ['styles that are a string', { ...MOVE, styles: 'translate: 40px -20px' }],
    ['styles with a number value', { ...MOVE, styles: { translate: '40px -20px', height: 300 } }],
    ['styles with a null value', { ...MOVE, styles: { translate: null } }],
    ['before that is a number', { ...MOVE, before: 5 }],
    ['before with an object value', { ...MOVE, before: { translate: { x: 40 } } }],
  ])('a layout-edit with %s', async (_label, data) => {
    const { frame, post } = mountEditing({ onNotice: vi.fn() });
    fromDeck(frame.contentWindow, data as Record<string, unknown>);
    await flush();
    expect(saveHtmlitLayout).not.toHaveBeenCalled();
    expect(chip()).toBeNull();
    expect(post).not.toHaveBeenCalled();
  });

  it('a well-formed layout-edit from another window, or from the page itself', async () => {
    mountEditing();
    const other = document.createElement('iframe');
    document.body.appendChild(other);
    fromDeck(other.contentWindow, MOVE);
    fromDeck(window, MOVE);
    fromDeck(null, MOVE);
    await flush();
    expect(saveHtmlitLayout).not.toHaveBeenCalled();
    expect(chip()).toBeNull();
  });
});
