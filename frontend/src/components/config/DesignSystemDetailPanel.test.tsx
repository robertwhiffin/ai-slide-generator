/**
 * Task 15: the Settings detail panel for the built-in html-it design system.
 *
 * Contract (spec "The off switch, and admin actions on the row" > "The panel" and "What an admin can
 * change"; Task 15 binding rulings 1 and 6):
 *   - An item with `deck_kind: 'htmlit'` shows the one line
 *     "Built in. html-it builds these decks with its own Databricks look."
 *     in place of its (empty) colors, fonts and templates: no Templates heading or "No templates" text, no
 *     Color tokens section, no Fonts section, and the panel does NOT fetch the template list for it.
 *   - Rename (the panel's `ds-rename-button`) still works on it.
 *   - Set as default, Clear default and Delete (DesignSystemLibrary's card actions) still work on it.
 *   - A Tellr design system (`deck_kind` null or absent) is unchanged: no line, its templates fetched, its
 *     sections shown (the negative controls).
 *
 * Harness: the REAL DesignSystemDetailPanel (and, for the card actions, the REAL DesignSystemLibrary inside
 * the REAL AgentConfigProvider on the pre-session route "/") with the REAL ToastProvider. Only the network
 * is mocked (`configApi`, `api`), as AgentConfigContext.genieOneDefault.test.tsx does.
 *
 * SABOTAGE (each turns at least one test RED):
 *   - the line missing or reworded                                  -> the html-it tests.
 *   - the line keyed on the name, not deck_kind                     -> "keyed on deck_kind".
 *   - templates still fetched, or the sections still shown          -> "in place of".
 *   - Rename / default / delete hidden for the html-it row          -> the action tests.
 *   - the line shown for a Tellr design system                      -> the negative controls.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import type { DesignSystemDetail } from '../../api/config';

const h = vi.hoisted(() => ({
  details: {} as Record<number, unknown>,
}));

vi.mock('../../api/config', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../api/config')>();
  const fn = vi.fn;
  return {
    ...actual,
    configApi: {
      listDesignSystems: fn(async () => ({ design_systems: Object.values(h.details), total: Object.keys(h.details).length })),
      getDesignSystem: fn(async (id: number) => h.details[id]),
      listDesignSystemTemplates: fn(async () => ({
        templates: [{ id: 31, name: 'Title slide', description: null, entry_path: 'title.html', thumbnail_url: null, is_default: false }],
        total: 1,
      })),
      listDesignSystemFiles: fn(async () => ({ files: [], total: 0 })),
      getDesignSystemFileText: fn(async () => ''),
      updateDesignSystem: fn(async (id: number, data: { name?: string }) => ({ ...(h.details[id] as object), ...data })),
      deleteDesignSystem: fn(async () => undefined),
      listSlideStyles: fn(async () => ({ styles: [], total: 0 })),
      listDeckPrompts: fn(async () => ({ prompts: [], total: 0 })),
    },
  };
});
vi.mock('../../services/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../services/api')>();
  return {
    ...actual,
    api: {
      ...actual.api,
      listProfiles: vi.fn(async () => []),
      getGenieOneDefault: vi.fn(async () => false),
      getAgentConfig: vi.fn(async () => ({ tools: [], slide_style_id: null, design_system_id: null, template_id: null, deck_prompt_id: null })),
      updateAgentConfig: vi.fn(async (_id: string, config: unknown) => config),
    },
  };
});
// TemplateThumbnail renders a sandboxed preview frame; keep it inert (it is not under test here).
vi.mock('./TemplateThumbnail', () => ({
  TemplateThumbnail: () => <div data-testid="template-thumbnail" />,
  LazyMount: ({ children }: { children: React.ReactNode }) => <>{children}</>,
}));

import { configApi } from '../../api/config';
import { DesignSystemDetailPanel } from './DesignSystemDetailPanel';
import { DesignSystemLibrary } from './DesignSystemLibrary';
import { AgentConfigProvider, USER_DEFAULT_DESIGN_SYSTEM_KEY } from '../../contexts/AgentConfigContext';
import { ToastProvider } from '../../contexts/ToastContext';

const LINE = 'Built in. html-it builds these decks with its own Databricks look.';
const HTMLIT_ID = 9;
const TELLR_ID = 2;

function detail(id: number, name: string, deck_kind: 'htmlit' | null, over: Partial<DesignSystemDetail> = {}): DesignSystemDetail {
  return {
    id,
    name,
    description: null,
    created_by: deck_kind === 'htmlit' ? 'system:htmlit' : 'someone@example.com',
    published: true,
    is_default: false,
    is_active: true,
    version: 1,
    token_count: 0,
    asset_count: 0,
    template_count: 0,
    created_at: '2026-12-01T00:00:00Z',
    updated_at: '2026-12-01T00:00:00Z',
    manifest_json: null,
    compiled_style_content: null,
    tokens: [],
    assets: [],
    deck_kind,
    ...over,
  };
}

/** The seeded html-it row: no tokens, no assets, no templates. */
const HTMLIT = detail(HTMLIT_ID, 'html-it', 'htmlit');
/** A Tellr design system with a color token and a font. */
const TELLR = detail(TELLR_ID, 'Acme Brand', null, {
  token_count: 1,
  asset_count: 1,
  template_count: 1,
  tokens: [{ id: 1, group: 'color', name: 'primary', value: '#FF3621' }],
  assets: [{ id: 1, kind: 'font', filename: 'Acme.woff2', mime: 'font/woff2', size_bytes: 2048, width: null, height: null, url: '/a', thumbnail_url: null }],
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

const settle = () => act(async () => { await new Promise((r) => setTimeout(r, 30)); });

async function renderPanel(d: DesignSystemDetail, onRenamed = vi.fn()) {
  render(
    <ToastProvider>
      <DesignSystemDetailPanel detail={d} loading={false} error={null} onRenamed={onRenamed} />
    </ToastProvider>,
  );
  await settle();
  return onRenamed;
}

async function renderLibrary() {
  render(
    <MemoryRouter initialEntries={['/']}>
      <ToastProvider>
        <AgentConfigProvider>
          <DesignSystemLibrary />
        </AgentConfigProvider>
      </ToastProvider>
    </MemoryRouter>,
  );
  await settle();
}

const cardOf = (name: string) => {
  const card = screen.getAllByTestId('design-system-card').find((c) => within(c).queryByRole('button', { name }) != null);
  expect(card, `no card for "${name}"`).toBeDefined();
  return card!;
};

const templateFetchesFor = (id: number) =>
  vi.mocked(configApi.listDesignSystemTemplates).mock.calls.filter((c) => c[0] === id).length;

beforeEach(() => {
  vi.stubGlobal('localStorage', new MemoryStorage());
  vi.spyOn(console, 'error').mockImplementation(() => {});
  vi.mocked(configApi.listDesignSystemTemplates).mockClear();
  vi.mocked(configApi.updateDesignSystem).mockClear();
  vi.mocked(configApi.deleteDesignSystem).mockClear();
  h.details = { [TELLR_ID]: TELLR, [HTMLIT_ID]: HTMLIT };
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

// ── the html-it row ───────────────────────────────────────────────────────────

describe('the html-it design system (deck_kind "htmlit")', () => {
  it('shows the built-in line', async () => {
    await renderPanel(HTMLIT);
    const panel = screen.getByTestId('design-system-detail');
    expect(within(panel).getByText(LINE)).toBeInTheDocument();
  });

  it('shows the line in place of colors, fonts and templates, and does not fetch the template list', async () => {
    await renderPanel(HTMLIT);
    const panel = screen.getByTestId('design-system-detail');
    expect(within(panel).getByText(LINE)).toBeInTheDocument();
    expect(within(panel).queryByRole('heading', { name: 'Templates' })).toBeNull();
    expect(within(panel).queryByText('No templates in this design system.')).toBeNull();
    expect(within(panel).queryByTestId('ds-detail-section-colors')).toBeNull();
    expect(within(panel).queryByText('No color tokens.')).toBeNull();
    expect(within(panel).queryByTestId('ds-detail-section-fonts')).toBeNull();
    expect(templateFetchesFor(HTMLIT_ID)).toBe(0);
  });

  it('is keyed on deck_kind: a Tellr design system NAMED "html-it" shows no line', async () => {
    await renderPanel(detail(5, 'html-it', null));
    expect(screen.queryByText(LINE)).toBeNull();
    expect(screen.getByRole('heading', { name: 'Templates' })).toBeInTheDocument();
  });

  it('keeps Rename: the new name is saved through PUT and handed to the parent', async () => {
    const onRenamed = await renderPanel(HTMLIT);

    await act(async () => { fireEvent.click(screen.getByTestId('ds-rename-button')); });
    fireEvent.change(screen.getByTestId('ds-rename-input'), { target: { value: 'Databricks decks' } });
    await act(async () => { fireEvent.click(screen.getByTestId('ds-rename-save')); });
    await settle();

    expect(configApi.updateDesignSystem).toHaveBeenCalledTimes(1);
    expect(configApi.updateDesignSystem).toHaveBeenCalledWith(HTMLIT_ID, { name: 'Databricks decks' });
    expect(onRenamed).toHaveBeenCalledTimes(1);
  });
});

describe('the html-it row in the Settings library', () => {
  it('selecting it shows the line, and Rename, Set as default and Delete stay on it', async () => {
    await renderLibrary();
    const card = cardOf('html-it');

    await act(async () => { fireEvent.click(within(card).getByRole('button', { name: 'html-it' })); });
    await settle();

    expect(screen.getByText(LINE)).toBeInTheDocument();
    expect(screen.getByTestId('ds-rename-button')).toBeInTheDocument();
    expect(within(card).getByRole('button', { name: 'Set as default' })).toBeInTheDocument();
    expect(within(card).getByRole('button', { name: 'Delete' })).toBeInTheDocument();
    expect(templateFetchesFor(HTMLIT_ID)).toBe(0);
  });

  it('Set as default, then Clear default, work on it', async () => {
    await renderLibrary();

    await act(async () => { fireEvent.click(within(cardOf('html-it')).getByRole('button', { name: 'Set as default' })); });
    await settle();
    expect(localStorage.getItem(USER_DEFAULT_DESIGN_SYSTEM_KEY)).toBe(String(HTMLIT_ID));

    await act(async () => { fireEvent.click(within(cardOf('html-it')).getByRole('button', { name: 'Clear default' })); });
    await settle();
    expect(localStorage.getItem(USER_DEFAULT_DESIGN_SYSTEM_KEY)).toBeNull();
    expect(within(cardOf('html-it')).getByRole('button', { name: 'Set as default' })).toBeInTheDocument();
  });

  it('Delete works on it, after the confirmation', async () => {
    await renderLibrary();

    await act(async () => { fireEvent.click(within(cardOf('html-it')).getByRole('button', { name: 'Delete' })); });
    // The library's ConfirmDialog (config/ConfirmDialog.tsx): a title heading and a "Confirm" button.
    expect(await screen.findByRole('heading', { name: 'Delete Design System' })).toBeInTheDocument();
    expect(configApi.deleteDesignSystem).not.toHaveBeenCalled();
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Confirm' })); });
    await settle();

    await waitFor(() => expect(configApi.deleteDesignSystem).toHaveBeenCalledTimes(1));
    expect(vi.mocked(configApi.deleteDesignSystem).mock.calls[0][0]).toBe(HTMLIT_ID);
  });
});

// ── negative controls ─────────────────────────────────────────────────────────

describe('a Tellr design system is unchanged', () => {
  it('shows no line, fetches its templates, and shows its templates, colors and fonts', async () => {
    await renderPanel(TELLR);
    expect(screen.queryByText(LINE)).toBeNull();
    expect(templateFetchesFor(TELLR_ID)).toBe(1);
    expect(screen.getByRole('heading', { name: 'Templates' })).toBeInTheDocument();
    expect(await screen.findByText('Title slide')).toBeInTheDocument();
    expect(screen.getByTestId('ds-detail-section-colors')).toBeInTheDocument();
    expect(screen.getByTestId('ds-detail-section-fonts')).toBeInTheDocument();
  });

  it('a summary with no deck_kind field at all shows no line', async () => {
    const withoutKind: Record<string, unknown> = { ...TELLR };
    delete withoutKind.deck_kind;
    expect('deck_kind' in withoutKind).toBe(false);
    await renderPanel(withoutKind as unknown as DesignSystemDetail);
    expect(screen.queryByText(LINE)).toBeNull();
    expect(screen.getByRole('heading', { name: 'Templates' })).toBeInTheDocument();
  });
});
