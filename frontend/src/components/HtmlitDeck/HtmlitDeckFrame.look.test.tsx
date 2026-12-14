/**
 * Task 11: the Look picker in the html-it deck bar (Robert point 6): a person gives the deck a Tellr design system's
 * look, or puts back html-it's own.
 *
 * Contract (task-11-brief.md; task-11-constraints.md "Frame"; PLAN-CORRECTIONS Correction 19 and Addenda 2b, 4, 8, 10):
 *   - The list: on mount, only when `readOnly` is false, `configApi.listDesignSystems()` once per mount (not per
 *     frame version). It answers `{design_systems, total}`. Offered: every entry with `is_active === true` and
 *     `deck_kind !== 'htmlit'`, sorted by `name` with `localeCompare`, ties by `id`. Any failure (a rejection, a throw,
 *     no such method, a missing or non-array `design_systems`) leaves only the default option, with no notice and no
 *     chip.
 *   - The select: `aria-label="Look"`, `data-testid="htmlit-look"`, title "Give this deck the colours, fonts and logo of
 *     a design system", the LAST control of the `role="toolbar"` group (after Fit, after Builds when it shows, and
 *     after Task 12b's Edit toggle, which an editor's bar has);
 *     the Talk track link stays after the group. Options in order: "html-it (Databricks)" (value ""), the offered
 *     systems (value the id), and, when `info.look` names one that is not offered, one more for it, last. Its value is
 *     `info.look`'s id ("" when none) and follows `info.look` when no look save is in flight.
 *   - A change: `api.saveHtmlitLook(sessionId, id | null, latestVersion)`; the select is disabled and the chip
 *     (`data-testid="htmlit-text-status"`) shows "Saving…" while it runs.
 *       - Success: the chip shows "Saved"; `onBlockChanged()` is called (after the save answered); `onVersion` is NOT
 *         called; the frame is not reloaded by the frame itself, only once `info.version` changes (the version is not
 *         the frame's own); the next save uses the version this one made. A rejection from `onBlockChanged` is
 *         swallowed.
 *       - Failure: message = the error's message when it is an Error with one, else "Could not save the look."; the
 *         chip shows it (no Retry), `onNotice(message, 'error')` once, the select goes back to the previous choice,
 *         and `onBlockChanged` is not called.
 *   - The look save does not hold a reload: a version from elsewhere during it reloads the frame at once.
 *   - Read-only: no select and no list call; `<span data-testid="htmlit-look">Look: {name}</span>` in the same place,
 *     name = `info.look?.name ?? 'html-it (Databricks)'`.
 *
 * Harness: the frame rendered bare (no providers). `api.saveHtmlitLook` is mocked (the rest of the api module is real,
 * so `ApiError` and `htmlitFileUrl` are real); `configApi.listDesignSystems` is mocked. The new props are passed
 * through a cast, so this file compiles before they exist.
 *
 * SABOTAGE (for the reviewer):
 *   - offer inactive or html-it entries, or sort with `<` / not at all     -> "the options" RED.
 *   - load the list per frame version, or in read-only                     -> "once per mount", "read-only" RED.
 *   - drop the extra option for an unlisted look                           -> "a look not in the list" RED.
 *   - send the id as a string, '' for html-it's own, or a stale version     -> the save tests RED.
 *   - call onVersion, or add the version to ownVersions                    -> "success" RED.
 *   - call onBlockChanged before the save answers, or not at all           -> "success" RED.
 *   - leave the select on the failed choice, or skip onNotice              -> the failure tests RED.
 *   - put Look before Fit or Builds, or after Talk track                    -> "the last control" RED.
 *   - count the look save into the reload hold                             -> "does not hold a reload" RED.
 */
import { act, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

// The mocked configApi object: each test resets it, and one test removes `listDesignSystems` from it.
const h = vi.hoisted(() => ({ cfg: {} as Record<string, unknown> }));

const saveHtmlitLook = vi.fn();
const listDesignSystems = vi.fn();

vi.mock('../../services/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../services/api')>();
  return {
    ...actual,
    api: {
      ...actual.api,
      saveHtmlitLook: (...args: unknown[]) => saveHtmlitLook(...args),
    },
  };
});

vi.mock('../../api/config', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../api/config')>();
  return { ...actual, configApi: h.cfg };
});

import { HtmlitDeckFrame } from './HtmlitDeckFrame';
import { ApiError, htmlitFileUrl } from '../../services/api';

type Look = { design_system_id: number; name: string } | null;

const BASE_INFO = { version: 3, title: 'Churn story', mode: 'demo', updated_at: '2026-12-07T10:00:00Z', kit_version: '0.5.3' };
const info = (look: Look = null, version = 3) => ({ ...BASE_INFO, version, look });

function ds(id: number, name: string, extra: Record<string, unknown> = {}) {
  return {
    id, name, description: null, created_by: 'someone@example.com', published: true, is_default: false,
    is_active: true, version: 1, token_count: 4, asset_count: 1, template_count: 0, deck_kind: null,
    created_at: '2026-12-01T10:00:00Z', updated_at: '2026-12-01T10:00:00Z', ...extra,
  };
}

/**
 * Out of alphabetical order, with an inactive entry, the html-it row, a lowercase name (localeCompare puts "bright"
 * between "Beacon" and "Zenith"; a plain `<` sort would put it last), two entries named "Beacon" (ties by id), and
 * one with no `deck_kind` at all.
 */
const LIST = [
  ds(7, 'Zenith'),
  ds(12, 'Beacon'),
  ds(9, 'Old brand', { is_active: false }),
  ds(3, 'Acme'),
  ds(1, 'html-it', { deck_kind: 'htmlit', created_by: 'system:htmlit' }),
  ds(4, 'Beacon'),
  (() => { const { deck_kind: _drop, ...rest } = ds(15, 'bright'); return rest; })(),
];
const OFFERED_TEXTS = ['html-it (Databricks)', 'Acme', 'Beacon', 'Beacon', 'bright', 'Zenith'];
const OFFERED_VALUES = ['', '3', '4', '12', '15', '7'];

const CONFLICT = 'The deck changed. Reload it and try again.';
const LOCKED = 'Someone else is editing this deck.';
const NOT_AVAILABLE = 'That design system is not available. Pick another one.';
const TITLE = 'Give this deck the colours, fonts and logo of a design system';

type Props = Record<string, unknown>;

function element(props: Props = {}, frameInfo = info()) {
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

async function mount(props: Props = {}, frameInfo = info()) {
  const view = render(element(props, frameInfo));
  await flush();
  return view;
}

function bar(): HTMLElement {
  return screen.getByRole('toolbar', { name: 'Deck toolbar' });
}

function look(): HTMLSelectElement {
  const el = within(bar()).getByRole('combobox', { name: 'Look' });
  expect(el.tagName).toBe('SELECT');
  return el as HTMLSelectElement;
}

function optionTexts(select = look()): string[] {
  return [...select.options].map((o) => o.textContent ?? '');
}

function optionValues(select = look()): string[] {
  return [...select.options].map((o) => o.value);
}

function selectedText(select = look()): string {
  return select.options[select.selectedIndex]?.textContent ?? '';
}

function chip(): HTMLElement | null {
  return screen.queryByTestId('htmlit-text-status');
}

function chipText(): string {
  return (chip()?.textContent ?? '').trim();
}

async function choose(value: string) {
  await act(async () => {
    fireEvent.change(look(), { target: { value } });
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

beforeEach(() => {
  saveHtmlitLook.mockReset();
  listDesignSystems.mockReset();
  listDesignSystems.mockResolvedValue({ design_systems: LIST, total: LIST.length });
  for (const key of Object.keys(h.cfg)) delete h.cfg[key];
  h.cfg.listDesignSystems = (...args: unknown[]) => listDesignSystems(...args);
});

afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
  document.body.innerHTML = '';
});

describe('the Look select in the deck bar', () => {
  it('is the last control of the toolbar group, after Fit, with its label, test id and title', async () => {
    await mount();
    const select = look();
    expect(select.getAttribute('data-testid')).toBe('htmlit-look');
    expect(select.getAttribute('title')).toBe(TITLE);
    const group = bar();
    expect(group.lastElementChild).toBe(select);
    const buttons = within(group).getAllByRole('button').map((b) => b.textContent?.trim());
    // Task 12b: an editor's bar also has the Edit toggle, right before the Look
    expect(buttons).toEqual(['Theme', 'Notes', 'Fit', 'Edit']);
    // The Talk track link stays after the group.
    const next = group.nextElementSibling as HTMLElement | null;
    expect(next?.tagName).toBe('A');
    expect(next?.textContent?.trim()).toBe('Talk track');
  });

  it('stays last, after Builds, once the deck reports it has builds', async () => {
    const { container } = await mount();
    const frame = frameOf(container);
    fromDeck(frame.contentWindow, { type: 'htmlit:host-builds', version: 1, has: true });
    const group = bar();
    const controls = [...group.children].map((el) =>
      el.tagName === 'SELECT' ? el.getAttribute('aria-label') : (el.textContent ?? '').trim(),
    );
    // Task 12b: the Edit toggle sits after Builds and before the Look; Task 17b: the Builds select right before the Look
    expect(controls).toEqual(['Theme', 'Notes', 'Fit', 'Builds off', 'Edit', 'Builds', 'Look']);
    expect(group.lastElementChild).toBe(look());
    const header = screen.getByTestId('htmlit-deck').firstElementChild as HTMLElement;
    expect([...header.querySelectorAll('button, a')].map((el) => el.textContent?.trim())).toEqual([
      'Theme', 'Notes', 'Fit', 'Builds off', 'Edit', 'Talk track',
    ]);
  });

  it('offers html-it (Databricks) first, then the active non-html-it design systems by name (ties by id)', async () => {
    await mount();
    expect(listDesignSystems).toHaveBeenCalledTimes(1);
    expect(optionTexts()).toEqual(OFFERED_TEXTS);
    expect(optionValues()).toEqual(OFFERED_VALUES);
    expect(optionTexts()).not.toContain('Old brand');
    expect(optionTexts()).not.toContain('html-it');
  });

  it('shows html-it (Databricks) selected when the deck has no look', async () => {
    await mount({}, info(null));
    expect(look().value).toBe('');
    expect(selectedText()).toBe('html-it (Databricks)');
  });

  it("shows the deck's current look selected, and follows info.look when it changes", async () => {
    const { rerender } = await mount({}, info({ design_system_id: 7, name: 'Zenith' }));
    expect(look().value).toBe('7');
    expect(selectedText()).toBe('Zenith');
    expect(optionTexts()).toEqual(OFFERED_TEXTS);

    rerender(element({}, info({ design_system_id: 3, name: 'Acme' })));
    await flush();
    expect(look().value).toBe('3');
    expect(selectedText()).toBe('Acme');

    rerender(element({}, info(null)));
    await flush();
    expect(look().value).toBe('');
    expect(selectedText()).toBe('html-it (Databricks)');
  });

  it('a look not in the list still shows, as one more option, last, and selected', async () => {
    await mount({}, info({ design_system_id: 42, name: 'Retired brand' }));
    expect(optionTexts()).toEqual([...OFFERED_TEXTS, 'Retired brand']);
    expect(optionValues()).toEqual([...OFFERED_VALUES, '42']);
    expect(look().value).toBe('42');
    expect(selectedText()).toBe('Retired brand');
  });

  it('loads the list once per mount, not again for a new frame version', async () => {
    const { rerender } = await mount();
    expect(listDesignSystems).toHaveBeenCalledTimes(1);
    rerender(element({}, info(null, 4)));
    await flush();
    rerender(element({}, info(null, 5)));
    await flush();
    expect(listDesignSystems).toHaveBeenCalledTimes(1);
    expect(optionTexts()).toEqual(OFFERED_TEXTS);
  });
});

describe('a list that fails to load', () => {
  const failures: Array<[string, () => void]> = [
    ['a rejection', () => listDesignSystems.mockRejectedValue(new Error('Failed to fetch'))],
    ['a throw', () => listDesignSystems.mockImplementation(() => { throw new Error('boom'); })],
    ['no such method', () => { delete h.cfg.listDesignSystems; }],
    ['no design_systems key', () => listDesignSystems.mockResolvedValue({ total: 3 })],
    ['a non-array design_systems', () => listDesignSystems.mockResolvedValue({ design_systems: 'nope', total: 1 })],
    ['an array instead of the object', () => listDesignSystems.mockResolvedValue(LIST)],
  ];

  it.each(failures)('(%s) leaves only the default option, with no notice and no chip', async (_name, arrange) => {
    arrange();
    const onNotice = vi.fn();
    await mount({ onNotice }, info(null));
    expect(optionTexts()).toEqual(['html-it (Databricks)']);
    expect(optionValues()).toEqual(['']);
    expect(look().value).toBe('');
    expect(onNotice).not.toHaveBeenCalled();
    expect(chip()).toBeNull();
  });

  it("still shows the deck's own look, as the only other option, when the list fails", async () => {
    listDesignSystems.mockRejectedValue(new Error('Failed to fetch'));
    const onNotice = vi.fn();
    await mount({ onNotice }, info({ design_system_id: 3, name: 'Acme' }));
    expect(optionTexts()).toEqual(['html-it (Databricks)', 'Acme']);
    expect(optionValues()).toEqual(['', '3']);
    expect(look().value).toBe('3');
    expect(onNotice).not.toHaveBeenCalled();
    expect(chip()).toBeNull();
  });
});

describe('choosing a look', () => {
  it('saves its id with the current version, then calls onBlockChanged, not onVersion', async () => {
    const pending = deferred<{ design_system_id: number | null; version: number }>();
    saveHtmlitLook.mockReturnValue(pending.promise);
    const onBlockChanged = vi.fn(async () => {});
    const onVersion = vi.fn();
    const onNotice = vi.fn();
    const { container, rerender } = await mount({ onBlockChanged, onVersion, onNotice }, info(null, 3));
    const frame = frameOf(container);

    await choose('3');
    expect(saveHtmlitLook).toHaveBeenCalledTimes(1);
    expect(saveHtmlitLook).toHaveBeenCalledWith('s1', 3, 3);
    expect(typeof saveHtmlitLook.mock.calls[0][1]).toBe('number');
    // In flight: Saving…, the select disabled and showing the choice, the block not yet re-read.
    expect(chipText()).toBe('Saving…');
    expect(look().disabled).toBe(true);
    expect(look().value).toBe('3');
    expect(onBlockChanged).not.toHaveBeenCalled();

    await act(async () => {
      pending.resolve({ design_system_id: 3, version: 4 });
    });
    await flush();
    expect(onBlockChanged).toHaveBeenCalledTimes(1);
    expect(onBlockChanged).toHaveBeenCalledWith();
    expect(onVersion).not.toHaveBeenCalled();
    expect(onNotice).not.toHaveBeenCalled();
    expect(chipText()).toBe('Saved');
    expect(look().disabled).toBe(false);
    expect(look().value).toBe('3');
    // The frame does not reload on its own; it reloads once the caller's re-read brings the new version.
    expect(frameOf(container)).toBe(frame);
    expect(frame.getAttribute('src')).toBe(srcFor(3));

    rerender(element({ onBlockChanged, onVersion, onNotice }, info({ design_system_id: 3, name: 'Acme' }, 4)));
    await flush();
    const next = frameOf(container);
    expect(next).not.toBe(frame);
    expect(next.getAttribute('src')).toBe(srcFor(4));
    expect(look().value).toBe('3');
    expect(selectedText()).toBe('Acme');
  });

  it('the next look save uses the version the last one made', async () => {
    saveHtmlitLook.mockResolvedValueOnce({ design_system_id: 3, version: 4 });
    saveHtmlitLook.mockResolvedValueOnce({ design_system_id: 7, version: 5 });
    await mount({ onBlockChanged: vi.fn() }, info(null, 3));
    await choose('3');
    await flush();
    await choose('7');
    await flush();
    expect(saveHtmlitLook.mock.calls).toEqual([
      ['s1', 3, 3],
      ['s1', 7, 4],
    ]);
  });

  it('choosing html-it (Databricks) sends null', async () => {
    saveHtmlitLook.mockResolvedValue({ design_system_id: null, version: 8 });
    const onBlockChanged = vi.fn();
    await mount({ onBlockChanged }, info({ design_system_id: 7, name: 'Zenith' }, 7));
    expect(look().value).toBe('7');
    await choose('');
    await flush();
    expect(saveHtmlitLook).toHaveBeenCalledTimes(1);
    expect(saveHtmlitLook.mock.calls[0]).toEqual(['s1', null, 7]);
    expect(onBlockChanged).toHaveBeenCalledTimes(1);
    expect(look().value).toBe('');
  });

  it('a rejection from onBlockChanged is swallowed: the chip still says Saved, and no notice', async () => {
    saveHtmlitLook.mockResolvedValue({ design_system_id: 3, version: 4 });
    const onBlockChanged = vi.fn(() => Promise.reject(new Error('re-read failed')));
    const onNotice = vi.fn();
    await mount({ onBlockChanged, onNotice }, info(null, 3));
    await choose('3');
    await flush();
    expect(onBlockChanged).toHaveBeenCalledTimes(1);
    expect(chipText()).toBe('Saved');
    expect(onNotice).not.toHaveBeenCalled();
    expect(look().disabled).toBe(false);
  });

  it('does not hold a reload: a version from elsewhere during the look save reloads the frame at once', async () => {
    const pending = deferred<{ design_system_id: number | null; version: number }>();
    saveHtmlitLook.mockReturnValue(pending.promise);
    const props = { onBlockChanged: vi.fn() };
    const { container, rerender } = await mount(props, info(null, 3));
    await choose('3');
    expect(look().disabled).toBe(true);
    rerender(element(props, info(null, 9)));
    await flush();
    expect(frameOf(container).getAttribute('src')).toBe(srcFor(9));
    await act(async () => {
      pending.resolve({ design_system_id: 3, version: 10 });
    });
    await flush();
  });
});

describe('a look save that fails', () => {
  const cases: Array<[string, () => unknown, string]> = [
    ['a 409', () => new ApiError(409, CONFLICT), CONFLICT],
    ['a 423', () => new ApiError(423, LOCKED), LOCKED],
    ['a 400 with the server detail', () => new ApiError(400, NOT_AVAILABLE), NOT_AVAILABLE],
    ['a non-ApiError Error', () => new TypeError('Failed to fetch'), 'Failed to fetch'],
    ['an Error with no message', () => new Error(''), 'Could not save the look.'],
    ['a non-Error rejection', () => 'nope', 'Could not save the look.'],
  ];

  it.each(cases)(
    '(%s) shows its message in the chip, tells onNotice once, and puts the previous look back',
    async (_name, makeError, message) => {
      const pending = deferred<{ design_system_id: number | null; version: number }>();
      saveHtmlitLook.mockReturnValue(pending.promise);
      const onNotice = vi.fn();
      const onBlockChanged = vi.fn();
      const onVersion = vi.fn();
      await mount({ onNotice, onBlockChanged, onVersion }, info({ design_system_id: 7, name: 'Zenith' }, 3));
      expect(look().value).toBe('7');

      await choose('3');
      expect(look().value).toBe('3');
      expect(look().disabled).toBe(true);
      await act(async () => {
        pending.reject(makeError());
      });
      await flush();

      expect(chipText()).toBe(message);
      expect(within(chip()!).queryByRole('button')).toBeNull();
      expect(onNotice).toHaveBeenCalledTimes(1);
      expect(onNotice).toHaveBeenCalledWith(message, 'error');
      expect(look().value).toBe('7');
      expect(selectedText()).toBe('Zenith');
      expect(look().disabled).toBe(false);
      expect(onBlockChanged).not.toHaveBeenCalled();
      expect(onVersion).not.toHaveBeenCalled();
    },
  );

  it('a 409 from html-it (Databricks) puts html-it (Databricks) back', async () => {
    saveHtmlitLook.mockRejectedValue(new ApiError(409, CONFLICT));
    const onNotice = vi.fn();
    await mount({ onNotice, onBlockChanged: vi.fn() }, info(null, 3));
    await choose('12');
    await flush();
    expect(look().value).toBe('');
    expect(selectedText()).toBe('html-it (Databricks)');
    expect(chipText()).toBe(CONFLICT);
    expect(onNotice).toHaveBeenCalledTimes(1);
    expect(onNotice).toHaveBeenCalledWith(CONFLICT, 'error');
  });
});

describe('read-only', () => {
  it.each([
    [{ design_system_id: 3, name: 'Acme' }, 'Look: Acme'],
    [null, 'Look: html-it (Databricks)'],
  ] as Array<[Look, string]>)('shows the look as plain text (%o), with no select and no list call', async (deckLook, text) => {
    await mount({ readOnly: true }, info(deckLook));
    expect(listDesignSystems).not.toHaveBeenCalled();
    expect(screen.getByTestId('htmlit-deck').querySelector('select')).toBeNull();
    expect(within(bar()).queryByRole('combobox')).toBeNull();
    const plain = screen.getByTestId('htmlit-look');
    expect(plain.tagName).toBe('SPAN');
    expect(plain.textContent).toBe(text);
    expect(bar().lastElementChild).toBe(plain);
  });
});
