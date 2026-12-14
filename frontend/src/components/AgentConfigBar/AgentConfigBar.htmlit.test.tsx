/**
 * Task 15: the Agent Config selectors on html-it, slides and Legacy decks.
 *
 * Contract (spec "New sessions and the dropdown" and "Legacy decks never keep the html-it design system";
 * Task 15 binding rulings 1, 3 and 4):
 *   - `DesignSystemSummary.deck_kind?: 'htmlit' | null` (`api/config.ts`). The html-it entry is the one with
 *     `deck_kind === 'htmlit'`, never found by name. The design-system list shows it FIRST; the rest keep the
 *     server's order.
 *   - `AgentConfigBar` takes two optional props from AppLayout:
 *       `htmlitDeck?: boolean`    the session's slides read carries an `htmlit` block (a built html-it deck);
 *       `deckHasSlides?: boolean` the session's slide deck has one or more slides.
 *     With the props absent the bar behaves as today (every existing `<AgentConfigBar />` render).
 *   - html-it deck: every other design system, the design-system "None", every slide style and the
 *     slide-style "None" are disabled, each `<option>` titled
 *     "Start a new deck to switch between html-it and Tellr slides.". The html-it entry itself stays enabled.
 *   - Slides deck with slides: the html-it entry is disabled with that title; nothing else is.
 *   - Legacy deck (`storedDeckMode ?? selectedDeckMode` is 'legacy', the same expression ChatPanel sends):
 *     the html-it entry is disabled, titled "html-it decks run on Agent mode.". With slides too, the Legacy
 *     title wins.
 *   - New empty session (no slides, no html-it deck, Agent mode): nothing is disabled and no option has a title.
 *   - The Deck Prompt selector never changes a deck's kind, so it is never disabled (a control).
 *
 * Harness: the REAL SessionProvider, AgentConfigProvider and ToastProvider on the session route
 * `/sessions/sess-1/edit`, with only the network mocked (`api`, `configApi`), as
 * AgentConfigContext.genieOneDefault.test.tsx and ChatPanel.deckMode.test.tsx do. The deck mode is set the
 * way the app sets it: `switchSession` with the server's `deck_mode`, and `setSelectedDeckMode`.
 * Options are read from the real `<select>` elements: `disabled` and the exact `title` attribute.
 *
 * SABOTAGE (each turns at least one test RED):
 *   - html-it entry not moved first, or found by name ("html-it")      -> the order test.
 *   - forget the design-system None or the slide-style None            -> the html-it deck test.
 *   - forget to disable slide styles on an html-it deck                -> the html-it deck test.
 *   - disable the html-it entry on its own deck                        -> the html-it deck test.
 *   - read the Legacy rule from storedDeckMode only (or selection only) -> one of the two Legacy tests.
 *   - slides title over the Legacy title                               -> "Legacy wins".
 *   - disable anything on a new empty session or without props         -> the negative controls.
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
      listDesignSystemTemplates: vi.fn(async () => ({ templates: [], total: 0 })),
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

const KIND_TITLE = 'Start a new deck to switch between html-it and Tellr slides.';
const AGENT_TITLE = 'html-it decks run on Agent mode.';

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
const HTMLIT_NAME = 'Databricks deck (built in)';
const OTHER_DS_NAMES = ['Acme Brand', 'html-it', 'Contoso'];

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
const promptOptions = () => optionsOf('deck-prompt-selector');
const dsOption = (name: string) => {
  const found = dsOptions().find((o) => o.textContent === name);
  expect(found, `no design-system option "${name}"`).toBeDefined();
  return found!;
};
/** Design-system names in the order the dropdown lists them, without "None". */
const dsNames = () => dsOptions().filter((o) => o.value !== '').map((o) => o.textContent);

function expectEnabled(option: HTMLOptionElement) {
  expect(option.disabled, `"${option.textContent}" is disabled`).toBe(false);
  expect(option.getAttribute('title'), `"${option.textContent}" has a title`).toBeNull();
}
function expectDisabled(option: HTMLOptionElement, title: string) {
  expect(option.disabled, `"${option.textContent}" is enabled`).toBe(true);
  expect(option.getAttribute('title')).toBe(title);
}
function expectNothingDisabled() {
  for (const option of [...dsOptions(), ...styleOptions(), ...promptOptions()]) expectEnabled(option);
}

beforeEach(() => {
  vi.stubGlobal('localStorage', new MemoryStorage());
  h.apiSessionId = null;
  h.designSystems = SYSTEMS;
  h.serverConfig = config();
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

// ── the list ──────────────────────────────────────────────────────────────────

describe('the design-system list', () => {
  it('lists the deck_kind "htmlit" entry first and keeps the rest in the server order', async () => {
    await mount({ barProps: { htmlitDeck: false, deckHasSlides: false } });
    expect(dsOptions()[0].value).toBe(''); // "None" stays the first option
    expect(dsNames()).toEqual([HTMLIT_NAME, 'Acme Brand', 'html-it', 'Contoso']);
    expect(dsOptions()[1].value).toBe(String(HTMLIT_ID));
  });
});

// ── an html-it deck ───────────────────────────────────────────────────────────

describe('an html-it deck (the slides read has an htmlit block)', () => {
  beforeEach(() => {
    h.serverConfig = config({ design_system_id: HTMLIT_ID });
  });

  it('disables every other design system, None, every slide style and the slide-style None, each with the kind title', async () => {
    await mount({ barProps: { htmlitDeck: true, deckHasSlides: false } });

    const none = dsOptions().find((o) => o.value === '')!;
    expectDisabled(none, KIND_TITLE);
    for (const name of OTHER_DS_NAMES) expectDisabled(dsOption(name), KIND_TITLE);

    const styles = styleOptions();
    expect(styles.map((o) => o.textContent)).toEqual(['None (default)', 'Corporate', 'Minimal']);
    for (const option of styles) expectDisabled(option, KIND_TITLE);
  });

  it('keeps the html-it entry itself, and the Deck Prompt selector, enabled', async () => {
    await mount({ barProps: { htmlitDeck: true, deckHasSlides: false } });
    expectEnabled(dsOption(HTMLIT_NAME));
    expect((screen.getByTestId('design-system-selector') as HTMLSelectElement).value).toBe(String(HTMLIT_ID));
    for (const option of promptOptions()) expectEnabled(option);
  });
});

// ── a slides deck ─────────────────────────────────────────────────────────────

describe('a slides deck with slides', () => {
  beforeEach(() => {
    h.serverConfig = config({ design_system_id: 2 });
  });

  it('disables only the html-it entry, with the kind title', async () => {
    await mount({ barProps: { htmlitDeck: false, deckHasSlides: true } });

    expectDisabled(dsOption(HTMLIT_NAME), KIND_TITLE);
    expectEnabled(dsOptions().find((o) => o.value === '')!);
    for (const name of OTHER_DS_NAMES) expectEnabled(dsOption(name));
    for (const option of [...styleOptions(), ...promptOptions()]) expectEnabled(option);
  });
});

// ── a Legacy deck ─────────────────────────────────────────────────────────────

describe('a Legacy deck', () => {
  it('a deck locked as Legacy disables the html-it entry with the Agent-mode title, and nothing else', async () => {
    await mount({ storedMode: 'legacy', barProps: { htmlitDeck: false, deckHasSlides: false } });

    expectDisabled(dsOption(HTMLIT_NAME), AGENT_TITLE);
    expectEnabled(dsOptions().find((o) => o.value === '')!);
    for (const name of OTHER_DS_NAMES) expectEnabled(dsOption(name));
    for (const option of [...styleOptions(), ...promptOptions()]) expectEnabled(option);
  });

  it('an unlocked deck with Legacy selected disables the html-it entry with the Agent-mode title', async () => {
    await mount({ storedMode: null, selectedMode: 'legacy', barProps: { htmlitDeck: false, deckHasSlides: false } });
    expect(session.selectedDeckMode).toBe('legacy');

    expectDisabled(dsOption(HTMLIT_NAME), AGENT_TITLE);
    for (const name of OTHER_DS_NAMES) expectEnabled(dsOption(name));
  });

  it('a deck locked as Agent, with Legacy selected, keeps the html-it entry enabled (the lock wins)', async () => {
    await mount({ storedMode: 'agent', selectedMode: 'legacy', barProps: { htmlitDeck: false, deckHasSlides: false } });
    expectNothingDisabled();
  });

  it('a Legacy deck with slides shows the Agent-mode title (Legacy wins over the slides rule)', async () => {
    h.serverConfig = config({ slide_style_id: 7 });
    await mount({ storedMode: 'legacy', barProps: { htmlitDeck: false, deckHasSlides: true } });
    expectDisabled(dsOption(HTMLIT_NAME), AGENT_TITLE);
  });
});

// ── negative controls ─────────────────────────────────────────────────────────

describe('nothing is disabled where a deck kind is not fixed', () => {
  it('a new empty session (no slides, no html-it deck, Agent mode) disables nothing and titles nothing', async () => {
    await mount({ barProps: { htmlitDeck: false, deckHasSlides: false } });
    expect(session.selectedDeckMode).toBe('agent');
    expectNothingDisabled();
  });

  it('a new empty session on html-it (the org default seeded it) disables nothing', async () => {
    h.serverConfig = config({ design_system_id: HTMLIT_ID });
    await mount({ barProps: { htmlitDeck: false, deckHasSlides: false } });
    expectNothingDisabled();
  });

  it('with no props the bar disables nothing (it behaves as today)', async () => {
    await mount();
    expectNothingDisabled();
  });
});

// ── the Deck Prompt note (stopgap S5) ─────────────────────────────────────────

describe('the Deck Prompt note', () => {
  it('says the prompt is not used on Agent decks yet, and that html-it decks ignore it', async () => {
    await mount();
    expect(screen.getByTestId('deck-prompt-note').textContent)
      .toBe('Not used on Agent decks yet. html-it decks ignore it.');
  });
});
