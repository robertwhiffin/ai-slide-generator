/**
 * Typing on html-it slides (Task 8, the way #402 types on Tellr slides): the frame's half.
 *
 * Contract (task-8-constraints.md "Frontend", with PLAN-CORRECTIONS Addendum (Task 2b): typing works only with builds
 * off, and Task 12b (task-12b-constraints.md items 4-11): typing needs the person's Edit toggle on):
 *   - Props `textEditable?: boolean` (default false) and `onNotice?: (message, kind: 'error' | 'success') => void`.
 *     The frame never calls `useToast`, so it renders bare.
 *   - Task 12b replaces Task 8's `editOn = textEditable && !deck.builds` with `editOn = textEditable && editWant &&
 *     !deck.builds`, where `editWant` is the Edit button (off at mount and on every new frame version). After the
 *     deck's first `htmlit:host-state` (from the frame's own window), and on every later change of `editOn`, the frame
 *     posts `{type:'htmlit:host-cmd', cmd:'edit', value: editOn}` (one switch for typing and boxes; never `text-edit`
 *     or `layout-edit`) to the frame's window with target '*', only when it differs from what it last sent. A new
 *     frame starts as "sent false, no state seen, Edit off". With `textEditable` false nothing is ever posted. Builds
 *     turning on, Present opening and a chat turn turn Edit off, and it stays off until pressed again. The rest of the
 *     Edit toggle is pinned in HtmlitDeckFrame.editToggle.test.tsx.
 *   - `htmlit:typing` (own window, `version: 1`, boolean `on`) sets typing. While typing, a version from elsewhere does
 *     not reload the frame; typing off reloads it once to the latest version if that version is not its own.
 *   - `htmlit:text-edit` (own window, `version: 1`, `id`, `old`, `before`, `text` all strings, `text` at most 2000):
 *     the chip shows "Saving…", then `api.saveHtmlitText(sessionId, id, old, text, latestVersion)`.
 *       - Success: the version is the frame's own (no reload), `onVersion(v)`, "Saved" for 1500 ms, nothing posted.
 *       - `ApiError` 409 or 423: `onNotice(message, 'error')`, `{cmd:'text', id, text: before}` to the deck, and the chip
 *         shows the message (no Retry). With no `onNotice`, the chip alone carries it.
 *       - Any other failure: "Not saved" with a Retry button that repeats the same save.
 *   - The chip is `<span data-testid="htmlit-text-status" role="status">` in the deck bar (the bar stays the first child
 *     of `htmlit-deck`), before the `role="toolbar"` group, rendered only while there is a status.
 *
 * Harness: `api.saveHtmlitText` is mocked (the rest of the module is real, so `ApiError` is the real class). Deck
 * messages are dispatched on `window` with the frame's `contentWindow` as their source, as the other frame tests do.
 *
 * SABOTAGE (for the reviewer):
 *   - post edit on every host-state                          -> "only on change" RED (and the existing exact counts).
 *   - post `textEditable && editWant` alone, not `&& !deck.builds` -> "builds on posts edit false" RED.
 *   - keep sentEdit or Edit across a new frame               -> "a new frame starts with Edit off" RED.
 *   - reload while typing                                    -> "a version from elsewhere waits" RED.
 *   - no `{cmd:'text'}` on 409/423                           -> "puts the slide back" RED.
 *   - accept a 2001-character text or another window's edit  -> the ignored-messages table RED.
 *   - Retry with the version of the first try after a change -> not pinned (the constraints say latestVersion at retry).
 */
import { act, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const saveHtmlitText = vi.fn();
vi.mock('../../services/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../services/api')>();
  return { ...actual, api: { ...actual.api, saveHtmlitText: (...args: unknown[]) => saveHtmlitText(...args) } };
});

import { HtmlitDeckFrame } from './HtmlitDeckFrame';
import { ApiError, htmlitFileUrl } from '../../services/api';

const INFO = { version: 3, title: 'Churn story', mode: 'demo', updated_at: '2026-12-07T10:00:00Z', kit_version: '0.5.3' };
const HIDE = { type: 'htmlit:host-cmd', cmd: 'toolbar', value: false };
const textEdit = (value: boolean) => ({ type: 'htmlit:host-cmd', cmd: 'text-edit', value });
// Task 9: the frame sends layout-edit with the same value right after every text-edit (task-9-constraints.md).
const layoutEdit = (value: boolean) => ({ type: 'htmlit:host-cmd', cmd: 'layout-edit', value });
// Task 12b: the frame sends one switch for typing and boxes, `edit`, and only once the person presses Edit.
const edit = (value: boolean) => ({ type: 'htmlit:host-cmd', cmd: 'edit', value });
const builds = (value: boolean) => ({ type: 'htmlit:host-cmd', cmd: 'builds', value });
const EDIT = {
  type: 'htmlit:text-edit', version: 1, id: 'title/0.1.0', old: 'to a plan', before: 'to a plan, soon',
  text: 'to a plan, today',
};
const PUT_BACK = { type: 'htmlit:host-cmd', cmd: 'text', id: EDIT.id, text: EDIT.before };
const CONFLICT = 'The deck changed. Reload it and try again.';
const LOCKED = 'Someone else is editing this deck.';

type Props = Partial<React.ComponentProps<typeof HtmlitDeckFrame>> & Record<string, unknown>;

function frameOf(container: HTMLElement): HTMLIFrameElement {
  const frames = container.querySelectorAll('iframe[data-testid="htmlit-deck-frame"]');
  expect(frames).toHaveLength(1);
  return frames[0] as HTMLIFrameElement;
}

function element(props: Props = {}, info = INFO) {
  // textEditable and onNotice are the props under test; the cast lets this file compile before they exist.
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

function typing(source: MessageEventSource | null, on: boolean) {
  fromDeck(source, { type: 'htmlit:typing', version: 1, on });
}

function textEditPosts(post: ReturnType<typeof vi.spyOn>) {
  return post.mock.calls.filter((c) => (c[0] as { cmd?: string } | undefined)?.cmd === 'text-edit');
}

function editPosts(post: ReturnType<typeof vi.spyOn>) {
  return post.mock.calls.filter((c) => (c[0] as { cmd?: string } | undefined)?.cmd === 'edit');
}

/** Tellr's Edit button in the deck bar (Task 12b). */
function pressEdit() {
  fireEvent.click(within(screen.getByRole('toolbar', { name: 'Deck toolbar' })).getByRole('button', { name: 'Edit' }));
}

function textPosts(post: ReturnType<typeof vi.spyOn>) {
  return post.mock.calls.filter((c) => (c[0] as { cmd?: string } | undefined)?.cmd === 'text');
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
  expect(textEditPosts(mounted.post)).toEqual([]);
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
  saveHtmlitText.mockReset();
});

afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
  document.body.innerHTML = '';
});

describe('the frame turns editing on and off in the deck', () => {
  // Task 12b replaces "posts text-edit true once, after the first host-state, for an editor with builds off": editing
  // is off until the person presses Edit, and then the one `edit` switch replaces text-edit and layout-edit.
  it('posts edit true once Edit is pressed, after the first host-state, for an editor with builds off', () => {
    const { frame, post } = mount({ textEditable: true });
    expect(editPosts(post)).toEqual([]);
    hostState(frame.contentWindow);
    expect(post.mock.calls).toEqual([[HIDE, '*']]);
    pressEdit();
    expect(post.mock.calls).toEqual([[HIDE, '*'], [edit(true), '*']]);
    // later reports change nothing, so nothing new is posted
    hostState(frame.contentWindow, { tellrEdit: true });
    hostState(frame.contentWindow, { theme: 'dark', notes: true, tellrEdit: true });
    expect(post.mock.calls).toEqual([[HIDE, '*'], [edit(true), '*']]);
    expect(post.mock.calls).not.toContainEqual([textEdit(true), '*']);
    expect(post.mock.calls).not.toContainEqual([layoutEdit(true), '*']);
  });

  // Task 12b replaces "posts text-edit false when the prop turns false, and true again when it turns back": a chat
  // turn turns Edit off, and it stays off after the turn until the person presses it again.
  it('posts edit false when the prop turns false, and edit true again only when Edit is pressed after it turns back', () => {
    const { frame, post, rerender } = mountEditing();
    rerender(element({ textEditable: false }));
    expect(post.mock.calls).toEqual([[edit(false), '*']]);
    rerender(element({ textEditable: false }));
    hostState(frame.contentWindow);
    expect(post.mock.calls).toEqual([[edit(false), '*']]);
    rerender(element({ textEditable: true }));
    expect(post.mock.calls).toEqual([[edit(false), '*']]);
    pressEdit();
    expect(post.mock.calls).toEqual([[edit(false), '*'], [edit(true), '*']]);
    expect(frameOf(document.body)).toBe(frame);
  });

  // Task 12b replaces "a host-state with builds on posts text-edit false, and builds off again posts true": builds
  // turning on turns Edit off, and builds off again leaves it off (Edit and Builds turn each other off).
  it('a host-state with builds on posts edit false, and builds off again leaves Edit off until pressed', () => {
    const { frame, post } = mountEditing();
    hostState(frame.contentWindow, { builds: true });
    expect(post.mock.calls).toEqual([[edit(false), '*']]);
    hostState(frame.contentWindow, { builds: true });
    expect(post.mock.calls).toEqual([[edit(false), '*']]);
    hostState(frame.contentWindow, { builds: false });
    expect(post.mock.calls).toEqual([[edit(false), '*']]);
    pressEdit();
    expect(post.mock.calls).toEqual([[edit(false), '*'], [edit(true), '*']]);
  });

  // Task 12b replaces "opening Present (builds on) turns editing off, and closing it (builds off again) turns it back
  // on": Present opening turns Edit off (before it turns builds on), and closing leaves Edit off.
  it('opening Present turns editing off before builds go on, and closing it (builds off again) leaves Edit off', () => {
    const { frame, post } = mountEditing();
    hostState(frame.contentWindow, { present: true, builds: false }); // Present opens: Edit off, then builds on
    expect(post.mock.calls).toEqual([[edit(false), '*'], [builds(true), '*']]);
    hostState(frame.contentWindow, { present: true, builds: true });
    expect(editPosts(post)).toEqual([[edit(false), '*']]);
    hostState(frame.contentWindow, { present: false, builds: true }); // closing puts back builds off
    hostState(frame.contentWindow, { present: false, builds: false });
    expect(editPosts(post)).toEqual([[edit(false), '*']]);
    expect(post.mock.calls).toEqual([[edit(false), '*'], [builds(true), '*'], [builds(false), '*']]);
  });

  // Task 12b replaces "a deck whose first report has builds on gets no text-edit until builds turn off": Edit pressed
  // while builds are on turns them off at once, and edit true follows once the deck reports builds off.
  it('Edit pressed on a deck whose first report has builds on asks builds off, and edit true follows once they are', () => {
    const { frame, post } = mount({ textEditable: true });
    hostState(frame.contentWindow, { builds: true });
    expect(editPosts(post)).toEqual([]);
    post.mockClear();
    pressEdit();
    expect(post.mock.calls).toEqual([[builds(false), '*']]);
    hostState(frame.contentWindow, { builds: false });
    expect(post.mock.calls).toEqual([[builds(false), '*'], [edit(true), '*']]);
  });

  it('with textEditable false (or not given) nothing about text-edit is ever posted', () => {
    for (const props of [{}, { textEditable: false }] as Props[]) {
      const { frame, post, rerender, unmount } = mount(props);
      hostState(frame.contentWindow);
      hostState(frame.contentWindow, { builds: true });
      hostState(frame.contentWindow, { builds: false });
      rerender(element({ ...props }));
      expect(textEditPosts(post)).toEqual([]);
      unmount();
      document.body.innerHTML = '';
    }
  });

  // Task 12b replaces "a prop change before the first host-state posts nothing until the deck reports": with the prop
  // back on and Edit pressed before the first report, edit true waits for the report.
  it('a prop change and an Edit press before the first host-state post nothing until the deck reports', () => {
    const { frame, post, rerender } = mount({ textEditable: true });
    rerender(element({ textEditable: false }));
    rerender(element({ textEditable: true }));
    pressEdit();
    expect(editPosts(post)).toEqual([]);
    hostState(frame.contentWindow);
    expect(editPosts(post)).toEqual([[edit(true), '*']]);
    expect(textEditPosts(post)).toEqual([]);
  });

  // Task 12b: Edit is pressed first, so a report from another window would otherwise release the edit command.
  it('a host-state from another window does not count as the first', () => {
    const { post } = mount({ textEditable: true });
    pressEdit();
    const other = document.createElement('iframe');
    document.body.appendChild(other);
    hostState(other.contentWindow);
    hostState(window);
    expect(post).not.toHaveBeenCalled();
  });

  // Task 12b replaces "a new frame starts with editing off and gets text-edit true again after its first host-state":
  // a new frame starts with Edit off, so its first report gets no edit command until the person presses Edit.
  it('a new frame starts with Edit off and gets edit true only once Edit is pressed after its first host-state', () => {
    const { frame, container, rerender } = mountEditing();
    rerender(element({ textEditable: true }, { ...INFO, version: 4 }));
    const next = frameOf(container);
    expect(next).not.toBe(frame);
    const nextPost = vi.spyOn(next.contentWindow!, 'postMessage');
    expect(editPosts(nextPost)).toEqual([]);
    hostState(next.contentWindow);
    expect(nextPost.mock.calls).toEqual([[HIDE, '*']]);
    pressEdit();
    expect(nextPost.mock.calls).toEqual([[HIDE, '*'], [edit(true), '*']]);
  });
});

describe('a typed edit saves', () => {
  it('shows Saving…, saves with the current version, keeps the frame, and shows Saved for 1.5 s', async () => {
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] });
    const pending = deferred<{ id: string; text: string; version: number }>();
    saveHtmlitText.mockReturnValue(pending.promise);
    const onVersion = vi.fn();
    const onNotice = vi.fn();
    const { frame, post, container, rerender } = mountEditing({ onVersion, onNotice });
    expect(chip()).toBeNull();

    fromDeck(frame.contentWindow, EDIT);
    expect(chipText()).toBe('Saving…');
    expect(saveHtmlitText).toHaveBeenCalledTimes(1);
    expect(saveHtmlitText).toHaveBeenCalledWith('s1', EDIT.id, EDIT.old, EDIT.text, 3);

    await act(async () => {
      pending.resolve({ id: EDIT.id, text: EDIT.text, version: 4 });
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
    expect(screen.getByText('Version 4')).toBeTruthy();

    act(() => {
      vi.advanceTimersByTime(1400);
    });
    expect(chipText()).toBe('Saved');
    act(() => {
      vi.advanceTimersByTime(100);
    });
    expect(chip()).toBeNull();
  });

  it('the next edit saves with the version the last save made', async () => {
    saveHtmlitText.mockResolvedValueOnce({ id: EDIT.id, text: EDIT.text, version: 4 });
    const { frame } = mountEditing({ onVersion: vi.fn() });
    fromDeck(frame.contentWindow, EDIT);
    await flush();
    saveHtmlitText.mockResolvedValueOnce({ id: 'story/1.0.0.1.0.1', text: 'After valve surgery, day one', version: 5 });
    fromDeck(frame.contentWindow, {
      ...EDIT, id: 'story/1.0.0.1.0.1', old: 'After valve surgery', before: 'After valve surgery',
      text: 'After valve surgery, day one',
    });
    await flush();
    expect(saveHtmlitText.mock.calls).toEqual([
      ['s1', EDIT.id, EDIT.old, EDIT.text, 3],
      ['s1', 'story/1.0.0.1.0.1', 'After valve surgery', 'After valve surgery, day one', 4],
    ]);
  });

  it.each([
    [409, CONFLICT],
    [423, LOCKED],
  ])('a %i tells the person, puts the slide back, and the chip shows the message with no Retry', async (status, message) => {
    saveHtmlitText.mockRejectedValue(new ApiError(status, message));
    const onNotice = vi.fn();
    const onVersion = vi.fn();
    const { frame, post } = mountEditing({ onNotice, onVersion });
    fromDeck(frame.contentWindow, EDIT);
    await flush();
    expect(onNotice).toHaveBeenCalledTimes(1);
    expect(onNotice).toHaveBeenCalledWith(message, 'error');
    expect(post.mock.calls).toEqual([[PUT_BACK, '*']]);
    expect(chipText()).toBe(message);
    expect(within(chip()!).queryByRole('button')).toBeNull();
    expect(onVersion).not.toHaveBeenCalled();
    expect(saveHtmlitText).toHaveBeenCalledTimes(1);
  });

  it('with no onNotice (and no toast provider), a 409 still puts the slide back and the chip carries the message', async () => {
    saveHtmlitText.mockRejectedValue(new ApiError(409, CONFLICT));
    const { frame, post } = mountEditing();
    fromDeck(frame.contentWindow, EDIT);
    await flush();
    expect(post.mock.calls).toEqual([[PUT_BACK, '*']]);
    expect(chipText()).toBe(CONFLICT);
  });

  it('any other failure shows Not saved, and Retry repeats the same save', async () => {
    saveHtmlitText.mockRejectedValueOnce(new ApiError(500, 'Could not save the text.'));
    const onVersion = vi.fn();
    const { frame, post } = mountEditing({ onVersion, onNotice: vi.fn() });
    fromDeck(frame.contentWindow, EDIT);
    await flush();
    expect(chipText()).toContain('Not saved');
    const retry = within(chip()!).getByRole('button', { name: 'Retry' });
    expect(retry.getAttribute('type')).toBe('button');
    expect(textPosts(post)).toEqual([]);
    expect(onVersion).not.toHaveBeenCalled();

    saveHtmlitText.mockResolvedValueOnce({ id: EDIT.id, text: EDIT.text, version: 4 });
    fireEvent.click(retry);
    await flush();
    expect(saveHtmlitText.mock.calls).toEqual([
      ['s1', EDIT.id, EDIT.old, EDIT.text, 3],
      ['s1', EDIT.id, EDIT.old, EDIT.text, 3],
    ]);
    expect(onVersion).toHaveBeenCalledWith(4);
    expect(chipText()).toBe('Saved');
  });

  it('a network failure shows Not saved, and a Retry that fails again stays Not saved', async () => {
    saveHtmlitText.mockRejectedValue(new TypeError('Failed to fetch'));
    const { frame } = mountEditing();
    fromDeck(frame.contentWindow, EDIT);
    await flush();
    expect(chipText()).toContain('Not saved');
    fireEvent.click(within(chip()!).getByRole('button', { name: 'Retry' }));
    await flush();
    expect(saveHtmlitText).toHaveBeenCalledTimes(2);
    expect(chipText()).toContain('Not saved');
    expect(within(chip()!).getByRole('button', { name: 'Retry' })).toBeTruthy();
  });

  it('accepts a text of exactly 2000 characters', async () => {
    saveHtmlitText.mockResolvedValue({ id: EDIT.id, text: 'x'.repeat(2000), version: 4 });
    const { frame } = mountEditing();
    fromDeck(frame.contentWindow, { ...EDIT, text: 'x'.repeat(2000) });
    await flush();
    expect(saveHtmlitText).toHaveBeenCalledWith('s1', EDIT.id, EDIT.old, 'x'.repeat(2000), 3);
  });
});

describe('messages the frame ignores', () => {
  it.each([
    ['version 2', { ...EDIT, version: 2 }],
    ['no version', { ...EDIT, version: undefined }],
    ['a text over 2000 characters', { ...EDIT, text: 'x'.repeat(2001) }],
    ['a text that is not a string', { ...EDIT, text: 42 }],
    ['an id that is not a string', { ...EDIT, id: ['title/0.1.0'] }],
    ['no old', { ...EDIT, old: undefined }],
    ['no before', { ...EDIT, before: undefined }],
    ['an old that is not a string', { ...EDIT, old: null }],
  ])('a text-edit with %s', async (_label, data) => {
    const { frame, post } = mountEditing({ onNotice: vi.fn() });
    fromDeck(frame.contentWindow, data as Record<string, unknown>);
    await flush();
    expect(saveHtmlitText).not.toHaveBeenCalled();
    expect(chip()).toBeNull();
    expect(post).not.toHaveBeenCalled();
  });

  it('a well-formed text-edit from another window, or from the page itself', async () => {
    mountEditing();
    const other = document.createElement('iframe');
    document.body.appendChild(other);
    fromDeck(other.contentWindow, EDIT);
    fromDeck(window, EDIT);
    fromDeck(null, EDIT);
    await flush();
    expect(saveHtmlitText).not.toHaveBeenCalled();
    expect(chip()).toBeNull();
  });
});

describe('typing holds a reload until it ends', () => {
  it('a version from elsewhere while typing waits, and the frame reloads once typing ends', () => {
    const { frame, container, rerender } = mountEditing();
    typing(frame.contentWindow, true);
    rerender(element({ textEditable: true }, { ...INFO, version: 9 }));
    expect(frameOf(container)).toBe(frame);
    expect(frame.getAttribute('src')).toBe(`${htmlitFileUrl('s1', 'deck.html')}?v=3&builds=off`);
    typing(frame.contentWindow, false);
    const next = frameOf(container);
    expect(next).not.toBe(frame);
    expect(next.getAttribute('src')).toBe(`${htmlitFileUrl('s1', 'deck.html')}?v=9&builds=off`);
  });

  it('typing that ends with no new version keeps the frame', () => {
    const { frame, container } = mountEditing();
    typing(frame.contentWindow, true);
    typing(frame.contentWindow, false);
    expect(frameOf(container)).toBe(frame);
  });

  it('the frame\'s own save during typing does not reload it', async () => {
    const pending = deferred<{ id: string; text: string; version: number }>();
    saveHtmlitText.mockReturnValue(pending.promise);
    const onVersion = vi.fn();
    const { frame, container, rerender } = mountEditing({ onVersion });
    typing(frame.contentWindow, true);
    fromDeck(frame.contentWindow, EDIT);
    typing(frame.contentWindow, false); // the deck reports typing off before the save answers
    await act(async () => {
      pending.resolve({ id: EDIT.id, text: EDIT.text, version: 4 });
      await pending.promise;
    });
    await flush();
    expect(onVersion).toHaveBeenCalledWith(4);
    rerender(element({ textEditable: true, onVersion }, { ...INFO, version: 4 }));
    expect(frameOf(container)).toBe(frame);
  });

  it('a version from elsewhere with no one typing reloads at once', () => {
    const { frame, container, rerender } = mountEditing();
    rerender(element({ textEditable: true }, { ...INFO, version: 9 }));
    expect(frameOf(container)).not.toBe(frame);
  });

  it.each([
    ['another window', 'other', { type: 'htmlit:typing', version: 1, on: true }],
    ['version 2', 'own', { type: 'htmlit:typing', version: 2, on: true }],
    ['an on that is not a boolean', 'own', { type: 'htmlit:typing', version: 1, on: 'yes' }],
  ])('a typing report from %s does not hold a reload', (_label, from, data) => {
    const { frame, container, rerender } = mountEditing();
    const other = document.createElement('iframe');
    document.body.appendChild(other);
    fromDeck(from === 'own' ? frame.contentWindow : other.contentWindow, data);
    rerender(element({ textEditable: true }, { ...INFO, version: 9 }));
    expect(frameOf(container)).not.toBe(frame);
  });
});

describe('the status chip', () => {
  it('sits in the deck bar, before the toolbar, as a status, only while there is one', async () => {
    saveHtmlitText.mockReturnValue(new Promise(() => {}));
    const { frame } = mountEditing();
    expect(chip()).toBeNull();
    fromDeck(frame.contentWindow, EDIT);
    const status = chip()!;
    expect(status).not.toBeNull();
    expect(status.tagName).toBe('SPAN');
    expect(status.getAttribute('role')).toBe('status');
    const deck = screen.getByTestId('htmlit-deck');
    const bar = deck.firstElementChild as HTMLElement;
    expect(bar.contains(status)).toBe(true);
    const toolbar = within(bar).getByRole('toolbar', { name: 'Deck toolbar' });
    expect(toolbar.contains(status)).toBe(false);
    expect(status.compareDocumentPosition(toolbar) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    // the bar's own buttons are unchanged, plus Task 12b's Edit toggle for an editor
    expect(within(toolbar).getAllByRole('button').map((b) => b.textContent?.trim())).toEqual([
      'Theme', 'Notes', 'Fit', 'Edit',
    ]);
  });

  it('renders an editor\'s frame with no onNotice and no toast provider', () => {
    expect(() => mount({ textEditable: true })).not.toThrow();
  });
});
