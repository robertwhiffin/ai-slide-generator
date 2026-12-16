/**
 * Task 17b (phase 1): the Builds level select in the html-it deck bar (brief items 1-4).
 *
 * Contract (task-17b-constraints.md S7, which binds over the brief):
 *   - Editors only: when `readOnly`, no select and no text in its place.
 *   - `<select aria-label="Builds" data-testid="htmlit-builds-level">`, title "Choose which slides reveal one part at a
 *     time", in the `role="toolbar"` group immediately before the Look select (after Edit), so Look stays last.
 *     Options in order (value / text / title): medium / Medium / "The one or two slides that matter"; on / On / "Every
 *     slide"; off / Off / "No builds".
 *   - Its value is the person's choice, synced from `info.builds_level` ('medium' when absent or not one of the three)
 *     whenever that changes and no builds-level save is in flight.
 *   - Disabled while its own save is in flight, and while `lookDisabled` is true (a chat turn).
 *   - A change: the select shows the new value; the bar status shows "Saving…"; the save runs through the frame's one
 *     person-edit queue with the latest version (`api.saveHtmlitBuildsLevel(sessionId, level, version)`). Success:
 *     the next save uses the version it made, status "Saved", NOT an own version (the frame reloads once the caller's
 *     re-read brings it), `onVersion` not called, then `onBlockChanged()` (a rejection swallowed). Failure: status the
 *     error's message (fallback "Could not save the builds level."), `onNotice(message, 'error')` once, the select
 *     back to the previous value. The frame calls nothing but that api method.
 *   - The reload on the same topic: the topic on screen AT THE CHANGE (`htmlit:host-where`'s slideId) is remembered.
 *     After a successful save, the next new frame, on its first `htmlit:host-state`, is sent exactly one
 *     `{type: 'htmlit:host-cmd', cmd: 'goto', id}`, once. Nothing when no topic was known, after a failed save, or to
 *     the frame that was on screen before the reload. The iframe `src` stays `?v=<version>&builds=off`.
 *   - The select sends no `builds` command; the existing posted-message counts are unchanged.
 *
 * Harness: as HtmlitDeckFrame.look.test.tsx: the frame rendered bare, `api.saveHtmlitBuildsLevel` and
 * `api.saveHtmlitLook` mocked (the rest of the api module is real), `configApi.listDesignSystems` mocked, and a global
 * `fetch` stub that records any other network call. Deck messages are dispatched on `window` with the frame's
 * `contentWindow` as their source. The new prop field and api method are reached through casts, so this file
 * compiles before they exist.
 *
 * SABOTAGE (for the reviewer):
 *   - show the select (or a text) to a viewer                          -> "a viewer" RED.
 *   - put it after the Look, or before Edit                            -> "immediately before the Look" RED.
 *   - default anything but medium, or not follow info.builds_level     -> the value tests RED.
 *   - save outside the queue, or with info.version                     -> "waits for a look save" RED.
 *   - call onVersion, or add the saved version to ownVersions          -> "success" RED.
 *   - remember the topic at success instead of at the change           -> "the topic on screen at the change" RED.
 *   - send goto to the old frame, twice, after a failure, or with none -> the goto tests RED.
 *   - post a builds command on a change                                -> "posts nothing to the deck" RED.
 *   - leave the select on a failed choice, or skip onNotice            -> the failure tests RED.
 */
import { act, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const saveHtmlitBuildsLevel = vi.fn();
const saveHtmlitLook = vi.fn();
const listDesignSystems = vi.fn();

vi.mock('../../services/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../services/api')>();
  return {
    ...actual,
    api: {
      ...actual.api,
      saveHtmlitBuildsLevel: (...args: unknown[]) => saveHtmlitBuildsLevel(...args),
      saveHtmlitLook: (...args: unknown[]) => saveHtmlitLook(...args),
    },
  };
});

vi.mock('../../api/config', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../api/config')>();
  return { ...actual, configApi: { listDesignSystems: (...args: unknown[]) => listDesignSystems(...args) } };
});

import { HtmlitDeckFrame } from './HtmlitDeckFrame';
import { ApiError, htmlitFileUrl } from '../../services/api';

type Level = 'medium' | 'on' | 'off';
type Saved = { builds_level: Level; version: number };

const BASE_INFO = { version: 3, title: 'Churn story', mode: 'demo', updated_at: '2026-12-07T10:00:00Z', kit_version: '0.5.3' };
const info = (buildsLevel?: unknown, version = 3, extra: Record<string, unknown> = {}) => ({
  ...BASE_INFO,
  version,
  look: null,
  ...(buildsLevel === undefined ? {} : { builds_level: buildsLevel }),
  ...extra,
});

const TITLE = 'Choose which slides reveal one part at a time';
const OPTIONS = [
  { value: 'medium', text: 'Medium', title: 'The one or two slides that matter' },
  { value: 'on', text: 'On', title: 'Every slide' },
  { value: 'off', text: 'Off', title: 'No builds' },
];
const FALLBACK = 'Could not save the builds level.';
const CONFLICT = 'The deck changed. Reload it and try again.';
const LOCKED = 'Someone else is editing this deck.';
const REFUSED = 'The builds level must be medium, on or off.';
const HIDE = { type: 'htmlit:host-cmd', cmd: 'toolbar', value: false };
const goto = (id: string) => ({ type: 'htmlit:host-cmd', cmd: 'goto', id });

type Props = Record<string, unknown>;
type Post = ReturnType<typeof vi.spyOn>;

function element(props: Props = {}, frameInfo: Record<string, unknown> = info()) {
  const Frame = HtmlitDeckFrame as unknown as React.ComponentType<Record<string, unknown>>;
  return <Frame sessionId="s1" info={frameInfo} onPresent={vi.fn()} {...props} />;
}

function frameOf(container: HTMLElement): HTMLIFrameElement {
  const frames = container.querySelectorAll('iframe[data-testid="htmlit-deck-frame"]');
  expect(frames).toHaveLength(1);
  return frames[0] as HTMLIFrameElement;
}

function srcFor(version: number) {
  return `${htmlitFileUrl('s1', 'deck.html')}?v=${version}&builds=off`;
}

async function flush() {
  await act(async () => {
    for (let i = 0; i < 6; i += 1) await Promise.resolve();
  });
}

async function mount(props: Props = {}, frameInfo: Record<string, unknown> = info()) {
  const view = render(element(props, frameInfo));
  await flush();
  return view;
}

function bar(): HTMLElement {
  return screen.getByRole('toolbar', { name: 'Deck toolbar' });
}

function builds(): HTMLSelectElement {
  const el = within(bar()).getByRole('combobox', { name: 'Builds' });
  expect(el.tagName).toBe('SELECT');
  return el as HTMLSelectElement;
}

function look(): HTMLSelectElement {
  return within(bar()).getByRole('combobox', { name: 'Look' }) as HTMLSelectElement;
}

/** The toolbar group's controls in order: each select's accessible name, each other control's text. */
function controls(): string[] {
  return [...bar().children].map((el) =>
    el.tagName === 'SELECT' ? el.getAttribute('aria-label') ?? '?' : (el.textContent ?? '').trim(),
  );
}

function chipText(): string {
  return (screen.queryByTestId('htmlit-text-status')?.textContent ?? '').trim();
}

async function choose(value: string) {
  await act(async () => {
    fireEvent.change(builds(), { target: { value } });
  });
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

function fromDeck(source: MessageEventSource | null, data: Record<string, unknown>) {
  act(() => {
    window.dispatchEvent(new MessageEvent('message', { source, data }));
  });
}

function hostState(frame: HTMLIFrameElement, data: Record<string, unknown> = {}) {
  fromDeck(frame.contentWindow, {
    type: 'htmlit:host-state', version: 1, theme: 'warm', notes: false, edit: false, present: false, builds: false,
    ...data,
  });
}

function hostWhere(frame: HTMLIFrameElement, slideId: string) {
  fromDeck(frame.contentWindow, {
    type: 'htmlit:host-where', version: 1, slideId, title: slideId, build: 'settled',
    sayId: `${slideId}/settled`, say: '', notesId: `${slideId}/notes`, notes: '',
  });
}

function spyOn(frame: HTMLIFrameElement): Post {
  return vi.spyOn(frame.contentWindow!, 'postMessage');
}

function gotos(post: Post) {
  return post.mock.calls.filter((c) => (c[0] as { cmd?: string })?.cmd === 'goto');
}

let fetchMock: ReturnType<typeof vi.fn>;

beforeEach(() => {
  saveHtmlitBuildsLevel.mockReset();
  saveHtmlitLook.mockReset();
  listDesignSystems.mockReset();
  listDesignSystems.mockResolvedValue({ design_systems: [], total: 0 });
  fetchMock = vi.fn(async () => {
    throw new Error('an unexpected network call');
  });
  vi.stubGlobal('fetch', fetchMock);
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  document.body.innerHTML = '';
});

// ---------------------------------------------------------------------------------------------------------------
// The select
// ---------------------------------------------------------------------------------------------------------------

describe('the Builds select in the deck bar', () => {
  it('sits immediately before the Look, after Edit, with its label, test id and title; the Look stays last', async () => {
    const { container } = await mount({ textEditable: true });
    const select = builds();
    expect(select.getAttribute('data-testid')).toBe('htmlit-builds-level');
    expect(select.getAttribute('title')).toBe(TITLE);
    expect(controls()).toEqual(['Theme', 'Notes', 'Fit', 'Edit', 'Builds', 'Look']);
    expect(select.nextElementSibling).toBe(look());
    expect((select.previousElementSibling?.textContent ?? '').trim()).toBe('Edit');
    expect(bar().lastElementChild).toBe(look());

    fromDeck(frameOf(container).contentWindow, { type: 'htmlit:host-builds', version: 1, has: true });
    expect(controls()).toEqual(['Theme', 'Notes', 'Fit', 'Builds off', 'Edit', 'Builds', 'Look']);
    expect(bar().lastElementChild).toBe(look());
  });

  it('offers Medium, On and Off in that order, each with its hint', async () => {
    await mount();
    const options = [...builds().options].map((o) => ({ value: o.value, text: (o.textContent ?? '').trim(), title: o.title }));
    expect(options).toEqual(OPTIONS);
  });

  it.each([
    [undefined, 'medium'],
    ['medium', 'medium'],
    ['on', 'on'],
    ['off', 'off'],
    ['every', 'medium'],
    ['ON', 'medium'],
    [null, 'medium'],
  ])('shows info.builds_level %o as %s', async (given, shown) => {
    await mount({}, info(given));
    expect(builds().value).toBe(shown);
  });

  it('follows info.builds_level when it changes', async () => {
    const { rerender } = await mount({}, info('medium'));
    rerender(element({}, info('off', 4)));
    await flush();
    expect(builds().value).toBe('off');
    rerender(element({}, info('on', 5)));
    await flush();
    expect(builds().value).toBe('on');
    rerender(element({}, info(undefined, 6)));
    await flush();
    expect(builds().value).toBe('medium');
  });

  it('is disabled during a chat turn (lookDisabled) and enabled again after', async () => {
    const { rerender } = await mount({}, info('on'));
    expect(builds().disabled).toBe(false);
    rerender(element({ lookDisabled: true }, info('on')));
    await flush();
    expect(builds().disabled).toBe(true);
    rerender(element({ lookDisabled: false }, info('on')));
    await flush();
    expect(builds().disabled).toBe(false);
  });

  it.each([
    ['a viewer', { readOnly: true }],
    ['a viewer even with textEditable', { readOnly: true, textEditable: true }],
  ])('%s sees no select and no text in its place', async (_label, props) => {
    const { container } = await mount(props, info('off'));
    expect(within(bar()).queryByRole('combobox', { name: 'Builds' })).toBeNull();
    expect(screen.queryByTestId('htmlit-builds-level')).toBeNull();
    expect(controls()).toEqual(['Theme', 'Notes', 'Fit', 'Look: html-it (Databricks)']);
    fromDeck(frameOf(container).contentWindow, { type: 'htmlit:host-builds', version: 1, has: true });
    expect(controls()).toEqual(['Theme', 'Notes', 'Fit', 'Builds off', 'Look: html-it (Databricks)']);
  });
});

// ---------------------------------------------------------------------------------------------------------------
// A change
// ---------------------------------------------------------------------------------------------------------------

describe('choosing a builds level', () => {
  it('saves it with the current version, then calls onBlockChanged, not onVersion; the frame reloads on the re-read', async () => {
    const pending = deferred<Saved>();
    saveHtmlitBuildsLevel.mockReturnValue(pending.promise);
    const onBlockChanged = vi.fn(async () => {});
    const onVersion = vi.fn();
    const onNotice = vi.fn();
    const props = { onBlockChanged, onVersion, onNotice };
    const { container, rerender } = await mount(props, info('medium', 3));
    const frame = frameOf(container);

    await choose('on');
    expect(saveHtmlitBuildsLevel).toHaveBeenCalledTimes(1);
    expect(saveHtmlitBuildsLevel).toHaveBeenCalledWith('s1', 'on', 3);
    expect(chipText()).toBe('Saving…');
    expect(builds().value).toBe('on');
    expect(builds().disabled).toBe(true);
    expect(onBlockChanged).not.toHaveBeenCalled();

    await act(async () => {
      pending.resolve({ builds_level: 'on', version: 4 });
    });
    await flush();
    expect(onBlockChanged).toHaveBeenCalledTimes(1);
    expect(onBlockChanged).toHaveBeenCalledWith();
    expect(onVersion).not.toHaveBeenCalled();
    expect(onNotice).not.toHaveBeenCalled();
    expect(chipText()).toBe('Saved');
    expect(builds().disabled).toBe(false);
    expect(builds().value).toBe('on');
    // The frame does not reload on its own; the caller's re-read brings the new version, which is not its own.
    expect(frameOf(container)).toBe(frame);
    expect(frame.getAttribute('src')).toBe(srcFor(3));

    rerender(element(props, info('on', 4)));
    await flush();
    const next = frameOf(container);
    expect(next).not.toBe(frame);
    expect(next.getAttribute('src')).toBe(srcFor(4));
    expect(builds().value).toBe('on');
    expect(fetchMock).not.toHaveBeenCalled();
    expect(saveHtmlitLook).not.toHaveBeenCalled();
  });

  it('the next save uses the version the last one made', async () => {
    saveHtmlitBuildsLevel.mockResolvedValueOnce({ builds_level: 'on', version: 4 });
    saveHtmlitBuildsLevel.mockResolvedValueOnce({ builds_level: 'off', version: 5 });
    await mount({ onBlockChanged: vi.fn() }, info('medium', 3));
    await choose('on');
    await flush();
    await choose('off');
    await flush();
    expect(saveHtmlitBuildsLevel.mock.calls).toEqual([
      ['s1', 'on', 3],
      ['s1', 'off', 4],
    ]);
  });

  it('waits in the one person-edit queue: a look save in flight goes first, and its version is used', async () => {
    const lookPending = deferred<{ design_system_id: number | null; version: number }>();
    saveHtmlitLook.mockReturnValue(lookPending.promise);
    saveHtmlitBuildsLevel.mockResolvedValue({ builds_level: 'off', version: 5 });
    listDesignSystems.mockResolvedValue({
      design_systems: [{ id: 3, name: 'Acme', is_active: true, deck_kind: null }],
      total: 1,
    });
    await mount({ onBlockChanged: vi.fn() }, info('medium', 3));
    await act(async () => {
      fireEvent.change(look(), { target: { value: '3' } });
    });
    expect(saveHtmlitLook).toHaveBeenCalledWith('s1', 3, 3);

    await choose('off');
    await flush();
    expect(saveHtmlitBuildsLevel).not.toHaveBeenCalled();
    expect(builds().value).toBe('off');

    await act(async () => {
      lookPending.resolve({ design_system_id: 3, version: 4 });
    });
    await flush();
    expect(saveHtmlitBuildsLevel).toHaveBeenCalledTimes(1);
    expect(saveHtmlitBuildsLevel).toHaveBeenCalledWith('s1', 'off', 4);
  });

  it('a rejection from onBlockChanged is swallowed: the chip still says Saved, and no notice', async () => {
    saveHtmlitBuildsLevel.mockResolvedValue({ builds_level: 'off', version: 4 });
    const onBlockChanged = vi.fn(() => Promise.reject(new Error('re-read failed')));
    const onNotice = vi.fn();
    await mount({ onBlockChanged, onNotice }, info('medium', 3));
    await choose('off');
    await flush();
    expect(onBlockChanged).toHaveBeenCalledTimes(1);
    expect(chipText()).toBe('Saved');
    expect(onNotice).not.toHaveBeenCalled();
    expect(builds().disabled).toBe(false);
    expect(builds().value).toBe('off');
  });

  it("keeps the person's choice when info.builds_level changes during the save, and follows it again after", async () => {
    const pending = deferred<Saved>();
    saveHtmlitBuildsLevel.mockReturnValue(pending.promise);
    const props = { onBlockChanged: vi.fn() };
    const { rerender } = await mount(props, info('medium', 3));
    await choose('on');
    rerender(element(props, info('off', 4)));
    await flush();
    expect(builds().value).toBe('on');
    await act(async () => {
      pending.resolve({ builds_level: 'on', version: 5 });
    });
    await flush();
    expect(builds().disabled).toBe(false);
    rerender(element(props, info('on', 5)));
    await flush();
    expect(builds().value).toBe('on');
    rerender(element(props, info('off', 6)));
    await flush();
    expect(builds().value).toBe('off');
  });

  it('posts nothing to the deck: no builds command, and the first report gets only the toolbar hide', async () => {
    saveHtmlitBuildsLevel.mockResolvedValue({ builds_level: 'on', version: 4 });
    const { container } = await mount({ onBlockChanged: vi.fn(), textEditable: true }, info('medium', 3));
    const frame = frameOf(container);
    const post = spyOn(frame);
    hostState(frame);
    expect(post.mock.calls).toEqual([[HIDE, '*']]);
    post.mockClear();
    await choose('on');
    await flush();
    expect(post.mock.calls).toEqual([]);
    expect(frame.getAttribute('src')).toBe(srcFor(3));
  });
});

describe('a builds-level save that fails', () => {
  const cases: Array<[string, () => unknown, string]> = [
    ['a 409', () => new ApiError(409, CONFLICT), CONFLICT],
    ['a 423', () => new ApiError(423, LOCKED), LOCKED],
    ['a 400 with the server detail', () => new ApiError(400, REFUSED), REFUSED],
    ['a non-ApiError Error', () => new TypeError('Failed to fetch'), 'Failed to fetch'],
    ['an Error with no message', () => new Error(''), FALLBACK],
    ['a non-Error rejection', () => 'nope', FALLBACK],
  ];

  it.each(cases)(
    '(%s) shows its message, tells onNotice once, and puts the previous level back',
    async (_name, makeError, message) => {
      const pending = deferred<Saved>();
      saveHtmlitBuildsLevel.mockReturnValue(pending.promise);
      const onNotice = vi.fn();
      const onBlockChanged = vi.fn();
      const onVersion = vi.fn();
      await mount({ onNotice, onBlockChanged, onVersion }, info('off', 3));
      expect(builds().value).toBe('off');

      await choose('medium');
      expect(builds().value).toBe('medium');
      expect(builds().disabled).toBe(true);
      await act(async () => {
        pending.reject(makeError());
      });
      await flush();

      expect(chipText()).toBe(message);
      expect(onNotice).toHaveBeenCalledTimes(1);
      expect(onNotice).toHaveBeenCalledWith(message, 'error');
      expect(builds().value).toBe('off');
      expect(builds().disabled).toBe(false);
      expect(onBlockChanged).not.toHaveBeenCalled();
      expect(onVersion).not.toHaveBeenCalled();
    },
  );
});

// ---------------------------------------------------------------------------------------------------------------
// The reload on the same topic
// ---------------------------------------------------------------------------------------------------------------

describe('the reload goes back to the topic on screen', () => {
  /** A saved change from v3 to v4 with *topic* on screen (or none), then the re-read that reloads the frame. */
  async function saveAndReload({ topic, fail = false }: { topic?: string; fail?: boolean } = {}) {
    const pending = deferred<Saved>();
    saveHtmlitBuildsLevel.mockReturnValue(pending.promise);
    const props = { onBlockChanged: vi.fn(), onNotice: vi.fn() };
    const view = await mount(props, info('medium', 3));
    const old = frameOf(view.container);
    const oldPost = spyOn(old);
    hostState(old);
    if (topic) hostWhere(old, topic);
    await choose('on');
    await act(async () => {
      if (fail) pending.reject(new ApiError(409, CONFLICT));
      else pending.resolve({ builds_level: 'on', version: 4 });
    });
    await flush();
    // The old frame still on screen reports again before the reload: it is never sent goto.
    hostState(old);
    view.rerender(element(props, info(fail ? 'medium' : 'on', 4)));
    await flush();
    const next = frameOf(view.container);
    expect(next).not.toBe(old);
    expect(next.getAttribute('src')).toBe(srcFor(4));
    const nextPost = spyOn(next);
    return { ...view, props, old, oldPost, next, nextPost };
  }

  it('sends the new frame exactly one goto for that topic, on its first report, and never again', async () => {
    const { oldPost, next, nextPost } = await saveAndReload({ topic: 'story' });
    expect(gotos(nextPost)).toEqual([]);
    hostState(next);
    expect(gotos(nextPost)).toEqual([[goto('story'), '*']]);
    expect(nextPost.mock.calls).toContainEqual([HIDE, '*']);
    expect(nextPost.mock.calls).toHaveLength(2);
    hostState(next);
    hostState(next, { notes: true });
    expect(gotos(nextPost)).toHaveLength(1);
    expect(gotos(oldPost)).toEqual([]);
  });

  it('uses the topic on screen at the change, not one reported while the save ran', async () => {
    const pending = deferred<Saved>();
    saveHtmlitBuildsLevel.mockReturnValue(pending.promise);
    const props = { onBlockChanged: vi.fn() };
    const { container, rerender } = await mount(props, info('medium', 3));
    const old = frameOf(container);
    hostState(old);
    hostWhere(old, 'story');
    await choose('off');
    hostWhere(old, 'platform');
    await act(async () => {
      pending.resolve({ builds_level: 'off', version: 4 });
    });
    await flush();
    rerender(element(props, info('off', 4)));
    await flush();
    const next = frameOf(container);
    const post = spyOn(next);
    hostState(next);
    expect(gotos(post)).toEqual([[goto('story'), '*']]);
  });

  it('sends nothing when no topic was known at the change', async () => {
    const { next, nextPost } = await saveAndReload({});
    hostState(next);
    expect(gotos(nextPost)).toEqual([]);
    expect(nextPost.mock.calls).toEqual([[HIDE, '*']]);
  });

  it('sends nothing after a failed save, even when a reload follows', async () => {
    const { next, nextPost, oldPost } = await saveAndReload({ topic: 'story', fail: true });
    hostState(next);
    expect(gotos(nextPost)).toEqual([]);
    expect(gotos(oldPost)).toEqual([]);
  });

  it('a later reload from elsewhere gets no goto', async () => {
    const { next, nextPost, rerender, props, container } = await saveAndReload({ topic: 'story' });
    hostState(next);
    expect(gotos(nextPost)).toHaveLength(1);
    rerender(element(props, info('on', 5)));
    await flush();
    const later = frameOf(container);
    expect(later).not.toBe(next);
    const laterPost = spyOn(later);
    hostState(later);
    expect(gotos(laterPost)).toEqual([]);
    expect(laterPost.mock.calls).toEqual([[HIDE, '*']]);
  });
});
