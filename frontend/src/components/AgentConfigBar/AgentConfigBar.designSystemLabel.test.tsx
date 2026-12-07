/**
 * The design-system selector's first option reads "Tellr slides", not "None".
 *
 * Choosing no design system builds a Tellr slides deck, so the empty option is named for what it makes.
 * Only that option changes:
 *   - while design systems load it still reads "Loading design systems…";
 *   - the Template selector keeps "None", and Slide Style keeps "None (default)".
 *
 * Harness copied from AgentConfigBar.htmlit.test.tsx (the REAL SessionProvider, AgentConfigProvider and
 * ToastProvider, only the network mocked), with templates answerable so the Template picker shows.
 */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import type { FC } from 'react';
import type { DesignSystemSummary } from '../../api/config';
import type { DeckMode } from '../../services/api';

const h = vi.hoisted(() => ({
  apiSessionId: null as string | null,
  /** What GET /api/sessions/{id}/agent-config answers. */
  serverConfig: null as Record<string, unknown> | null,
  designSystems: [] as unknown[],
  templates: [] as unknown[],
}));

vi.mock('../../services/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../services/api')>();
  return {
    ...actual,
    api: {
      ...actual.api,
      getCurrentSessionId: () => h.apiSessionId,
      setCurrentSessionId: (id: string | null) => { h.apiSessionId = id; },
      getAgentConfig: vi.fn(async () => ({ ...h.serverConfig, is_configured: true })),
      updateAgentConfig: vi.fn(async (_id: string, config: unknown) => config),
      listProfiles: vi.fn(async () => []),
      getGenieOneDefault: vi.fn(async () => false),
      getSession: vi.fn(async (id: string) => ({ session_id: id, title: 'Deck', messages: [], deck_mode: null })),
      getSlides: vi.fn(async (id: string) => ({ session_id: id, slide_deck: null, htmlit: null })),
      getCollaborationHistory: vi.fn(async () => ({ mixed_release_warning: false, has_legacy_evidence: false, groups: [] })),
    },
  };
});

vi.mock('../../api/config', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../api/config')>();
  return {
    ...actual,
    configApi: {
      listSlideStyles: vi.fn(async () => ({
        styles: [
          { id: 7, name: 'Corporate', is_active: true, is_default: true },
          { id: 8, name: 'Minimal', is_active: true, is_default: false },
        ],
        total: 2,
      })),
      listDesignSystems: vi.fn(async () => ({ design_systems: h.designSystems, total: h.designSystems.length })),
      listDesignSystemTemplates: vi.fn(async () => ({ templates: h.templates, total: h.templates.length })),
      listDeckPrompts: vi.fn(async () => ({ prompts: [{ id: 4, name: 'Quarterly review' }], total: 1 })),
      getSlideStylePreview: vi.fn(async () => ({ html: '' })),
    },
  };
});

import { AgentConfigBar } from './AgentConfigBar';
import { SessionProvider, useSession } from '../../contexts/SessionContext';
import { AgentConfigProvider } from '../../contexts/AgentConfigContext';
import { ToastProvider } from '../../contexts/ToastContext';

// ── copy (literals) ───────────────────────────────────────────────────────────



// ── fixtures ──────────────────────────────────────────────────────────────────

const HTMLIT_ID = 9;

function ds(id: number, name: string, deck_kind: 'htmlit' | null): DesignSystemSummary {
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
    font_families: [],
    created_at: '2026-12-01T00:00:00Z',
    updated_at: '2026-12-01T00:00:00Z',
    deck_kind,
  };
}

/** The server's order: the html-it row is NOT first, and a decoy is NAMED "html-it" but is a Tellr system. */
const SYSTEMS: DesignSystemSummary[] = [
  ds(2, 'Acme Brand', null),
  ds(5, 'html-it', null),
  ds(HTMLIT_ID, 'Databricks deck (built in)', 'htmlit'),
  ds(3, 'Contoso', null),
];



const config = (over: Record<string, unknown> = {}) => ({
  tools: [],
  slide_style_id: null,
  design_system_id: null,
  template_id: null,
  deck_prompt_id: null,
  style_source: 'user',
  ...over,
});

// ── harness ───────────────────────────────────────────────────────────────────

class MemoryStorage implements Storage {
  private store = new Map<string, string>();
  get length() { return this.store.size; }
  clear() { this.store.clear(); }
  getItem(key: string) { return this.store.has(key) ? this.store.get(key)! : null; }
  key(i: number) { return Array.from(this.store.keys())[i] ?? null; }
  removeItem(key: string) { this.store.delete(key); }
  setItem(key: string, value: string) { this.store.set(key, String(value)); }
}

type Session = ReturnType<typeof useSession>;
let session: Session;
function SessionProbe() {
  session = useSession();
  return null;
}

const settle = () => act(async () => { await new Promise((r) => setTimeout(r, 30)); });

type BarProps = Record<string, unknown>;

/**
 * Mount the bar on `/sessions/sess-1/edit`. `storedMode` is the server's `deck_mode` (the lock);
 * `selectedMode` is the Mode control's selection on an unlocked deck. `barProps` undefined = no props.
 */
async function mount(opts: { storedMode?: DeckMode | null; selectedMode?: DeckMode; barProps?: BarProps } = {}) {
  // The props do not exist on the type yet; the cast keeps this file the same before and after they land.
  const Bar = AgentConfigBar as unknown as FC<BarProps>;
  const bar = opts.barProps === undefined ? <Bar /> : <Bar {...opts.barProps} />;
  render(
    <MemoryRouter initialEntries={['/sessions/sess-1/edit']}>
      <ToastProvider>
        <SessionProvider>
          <AgentConfigProvider>
            <SessionProbe />
            {bar}
          </AgentConfigProvider>
        </SessionProvider>
      </ToastProvider>
    </MemoryRouter>,
  );
  await settle();
  await act(async () => {
    await session.switchSession('sess-1', { title: 'Deck', has_slide_deck: false, deck_mode: opts.storedMode ?? null });
  });
  if (opts.selectedMode) {
    await act(async () => { session.setSelectedDeckMode(opts.selectedMode!); });
  }
  await settle();
  // Expand the bar: the selectors render only when it is open.
  await act(async () => { fireEvent.click(screen.getByTestId('agent-config-toggle')); });
  await settle();
  expect(session.storedDeckMode).toBe(opts.storedMode ?? null);
}

const optionsOf = (testId: string): HTMLOptionElement[] =>
  Array.from((screen.getByTestId(testId) as HTMLSelectElement).options);
const dsOptions = () => optionsOf('design-system-selector');
const styleOptions = () => optionsOf('style-selector');







beforeEach(() => {
  vi.stubGlobal('localStorage', new MemoryStorage());
  h.apiSessionId = null;
  h.designSystems = SYSTEMS;
  h.serverConfig = config();
  h.templates = [];
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});


describe('the design-system selector names its empty option "Tellr slides"', () => {
  it('reads "Tellr slides" once design systems have loaded', async () => {
    await mount({ barProps: {} });
    const [first] = dsOptions();
    expect(first.value).toBe('');
    expect(first.textContent).toBe('Tellr slides');
    expect(dsOptions().some((o) => o.textContent === 'None')).toBe(false);
  });

  it('the Slide Style selector keeps "None (default)"', async () => {
    await mount({ barProps: {} });
    expect(styleOptions()[0].textContent).toBe('None (default)');
  });

  it('the Template selector keeps "None"', async () => {
    h.templates = [{ id: 31, design_system_id: 2, name: 'Title slide', is_default: false }];
    h.serverConfig = config({ design_system_id: 2, slide_style_id: null });
    await mount({ barProps: {} });
    expect(dsOptions()[0].textContent).toBe('Tellr slides');
    const templates = optionsOf('template-selector');
    expect(templates[0].value).toBe('');
    expect(templates[0].textContent).toBe('None');
  });
});

describe('while design systems load', () => {
  it('the empty option reads "Loading design systems…"', async () => {
    const { configApi } = await import('../../api/config');
    const list = vi.mocked(configApi.listDesignSystems);
    const answer = list.getMockImplementation()!;
    list.mockImplementation(() => new Promise(() => {}));
    try {
      await mount({ barProps: {} });
      expect(dsOptions()[0].textContent).toBe('Loading design systems…');
    } finally {
      list.mockImplementation(answer);
    }
  });
});
