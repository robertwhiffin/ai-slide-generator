/**
 * Task 11 (general html-it, plan 2): the html-it deck bar on a GENERAL deck (`info.mode === 'general'`).
 *
 * Contract (PLAN-general-htmlit-2/task-11-brief.md):
 *   - On a general deck the look's empty option (value "") and the read-only look label say "Default look", not
 *     "html-it (Databricks)": with R-look the empty choice is html-it's look on a Databricks install and the org's
 *     default design system on a customer install. No "html-it (Databricks)" text shows anywhere in the deck.
 *   - On a general deck the "Talk track" link (to `runbook.html`) is not rendered: a general deck has no runbook page.
 *   - Preset decks (`mode` "pov" or "demo") keep both as today: "html-it (Databricks)" and the Talk track link.
 *
 * Harness: as HtmlitDeckFrame.look.test.tsx. The frame rendered bare; `configApi.listDesignSystems` is mocked (and
 * `api.saveHtmlitLook`, never called here); the rest of the api module is real, so `htmlitFileUrl` is real.
 *
 * GAP RULINGS (test author):
 *   - The read-only label keeps its shape: `<span data-testid="htmlit-look">Look: Default look</span>` with no look,
 *     and `Look: <name>` with one, on a general deck too.
 *   - "No Talk track link" is checked three ways: no link named "Talk track", no `<a>` whose href points at
 *     `runbook.html`, and no "Talk track" text at all. For an editor and for a viewer.
 *
 * SABOTAGE (for the reviewer):
 *   - test `info.mode === 'pov'` instead of `'general'`   -> the general tests RED (and the pov guard RED).
 *   - render the Talk track link unconditionally            -> "no Talk track link" RED.
 *   - change only the select, or only the read-only label   -> the other "Default look" test RED.
 *   - say "Default look" on every deck                      -> the preset guards RED.
 */
import { act, render, screen, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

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
import { htmlitFileUrl } from '../../services/api';

type Look = { design_system_id: number; name: string } | null;

const DATABRICKS = 'html-it (Databricks)';
const DEFAULT = 'Default look';

function info(mode: string, look: Look = null) {
  return { version: 3, title: 'Team plan', mode, updated_at: '2026-12-07T10:00:00Z', kit_version: '0.5.3', look };
}

function ds(id: number, name: string) {
  return {
    id, name, description: null, created_by: 'someone@example.com', published: true, is_default: false,
    is_active: true, version: 1, token_count: 4, asset_count: 1, template_count: 0, deck_kind: null,
    created_at: '2026-12-01T10:00:00Z', updated_at: '2026-12-01T10:00:00Z',
  };
}

const LIST = [ds(3, 'Acme'), ds(7, 'Zenith')];

type Props = Record<string, unknown>;

async function flush() {
  await act(async () => {
    for (let i = 0; i < 6; i += 1) await Promise.resolve();
  });
}

async function mount(frameInfo: Record<string, unknown>, props: Props = {}) {
  const Frame = HtmlitDeckFrame as unknown as React.ComponentType<Record<string, unknown>>;
  const view = render(<Frame sessionId="s1" info={frameInfo} onPresent={vi.fn()} {...props} />);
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

function emptyOption(select = look()): HTMLOptionElement {
  const empty = [...select.options].filter((o) => o.value === '');
  expect(empty, 'one empty look option').toHaveLength(1);
  return empty[0];
}

function deck(): HTMLElement {
  return screen.getByTestId('htmlit-deck');
}

/** Every piece of text the deck shows or carries in a title or label, so a copy hidden in an attribute counts. */
function allDeckWords(): string {
  const attrs = [...deck().querySelectorAll('*')].flatMap((el) =>
    ['title', 'aria-label', 'label'].map((a) => el.getAttribute(a) ?? ''),
  );
  return [document.body.textContent ?? '', ...attrs].join(' ');
}

function runbookHref(): string {
  return htmlitFileUrl('s1', 'runbook.html');
}

function expectNoTalkTrack() {
  expect(screen.queryByRole('link', { name: /talk track/i })).toBeNull();
  expect(document.querySelector(`a[href="${runbookHref()}"]`)).toBeNull();
  expect(document.querySelector('a[href*="runbook.html"]')).toBeNull();
  expect(screen.queryByText(/talk track/i)).toBeNull();
}

function expectTalkTrack() {
  const link = screen.getByRole('link', { name: 'Talk track' }) as HTMLAnchorElement;
  expect(link.getAttribute('href')).toBe(runbookHref());
  expect(link.getAttribute('target')).toBe('_blank');
}

beforeEach(() => {
  saveHtmlitLook.mockReset();
  listDesignSystems.mockReset();
  listDesignSystems.mockResolvedValue({ design_systems: LIST, total: LIST.length });
  for (const key of Object.keys(h.cfg)) delete h.cfg[key];
  h.cfg.listDesignSystems = (...args: unknown[]) => listDesignSystems(...args);
});

afterEach(() => {
  vi.restoreAllMocks();
  document.body.innerHTML = '';
});

describe('the deck bar on a general deck', () => {
  it('the Look select offers "Default look" as its empty choice, selected when the deck has no look', async () => {
    await mount(info('general'));
    const select = look();
    expect(emptyOption(select).textContent).toBe(DEFAULT);
    expect(select.value).toBe('');
    expect(select.options[select.selectedIndex]?.textContent).toBe(DEFAULT);
    expect([...select.options].map((o) => o.textContent)).toEqual([DEFAULT, 'Acme', 'Zenith']);
  });

  it('the empty choice still says "Default look" when the deck wears a design system', async () => {
    await mount(info('general', { design_system_id: 7, name: 'Zenith' }));
    const select = look();
    expect(select.value).toBe('7');
    expect(emptyOption(select).textContent).toBe(DEFAULT);
  });

  it('shows no "html-it (Databricks)" anywhere, for an editor', async () => {
    await mount(info('general'));
    expect(allDeckWords()).not.toContain(DATABRICKS);
    expect(allDeckWords()).not.toContain('Databricks');
  });

  it('a viewer reads "Look: Default look" when the deck has no look, and no Databricks copy', async () => {
    await mount(info('general'), { readOnly: true });
    expect(deck().querySelector('select')).toBeNull();
    const plain = screen.getByTestId('htmlit-look');
    expect(plain.tagName).toBe('SPAN');
    expect(plain.textContent).toBe(`Look: ${DEFAULT}`);
    expect(allDeckWords()).not.toContain(DATABRICKS);
    expect(allDeckWords()).not.toContain('Databricks');
  });

  it("a viewer reads the deck's own look name when it has one", async () => {
    await mount(info('general', { design_system_id: 3, name: 'Acme' }), { readOnly: true });
    expect(screen.getByTestId('htmlit-look').textContent).toBe('Look: Acme');
  });

  it('has no Talk track link, for an editor', async () => {
    await mount(info('general'));
    // The bar itself is there: the test is about the link, not an empty render.
    expect(look()).toBeTruthy();
    expectNoTalkTrack();
  });

  it('has no Talk track link, for a viewer', async () => {
    await mount(info('general'), { readOnly: true });
    expect(screen.getByTestId('htmlit-look')).toBeTruthy();
    expectNoTalkTrack();
  });
});

describe.each(['pov', 'demo'])('the deck bar on a preset deck (mode %s), unchanged', (mode) => {
  it('the Look select offers "html-it (Databricks)" as its empty choice', async () => {
    await mount(info(mode));
    expect(emptyOption().textContent).toBe(DATABRICKS);
    expect(allDeckWords()).not.toContain(DEFAULT);
  });

  it('a viewer reads "Look: html-it (Databricks)"', async () => {
    await mount(info(mode), { readOnly: true });
    expect(screen.getByTestId('htmlit-look').textContent).toBe(`Look: ${DATABRICKS}`);
  });

  it('keeps the Talk track link to runbook.html, for an editor and a viewer', async () => {
    const view = await mount(info(mode));
    expectTalkTrack();
    view.unmount();
    document.body.innerHTML = '';
    await mount(info(mode), { readOnly: true });
    expectTalkTrack();
  });
});
