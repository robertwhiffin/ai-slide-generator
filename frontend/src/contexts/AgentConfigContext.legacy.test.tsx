/**
 * Task 15: the browser follows the server after the first Legacy send.
 *
 * Contract (spec "Legacy decks never keep the html-it design system": "After the first message it sends with
 * 'legacy', it re-reads the session's config (`GET /api/sessions/{id}/agent-config`), so it stops resending
 * the html-it row"; Task 15 binding ruling 5):
 *   - The lock strips the stored config at the START of the first Legacy turn (`add_user_message`), so the
 *     server's config has no html-it row whether that turn completes or fails.
 *   - When the first send that locks the deck as Legacy ENDS, by `complete` or by failure (the transport's
 *     onError, or an SSE `error` event), the browser re-reads the session's config EXACTLY ONCE and adopts
 *     it. On `complete` the existing refresh may be that one read: no second GET.
 *   - The next send's `agent_config` (api.sendChatMessage's 7th argument) is the adopted config: no html-it
 *     design system, and the default slide style the server seeded.
 *   - An Agent-mode first send adds no re-read beyond today's (one on `complete`, none on failure), and a
 *     send on a deck that was ALREADY locked as Legacy adds none either (its config was stripped at the lock).
 *
 * Where the behaviour lives is the implementer's choice (AgentConfigContext, or ChatPanel where the turn's
 * end is known). This file tests it through both: the REAL AgentConfigProvider, SessionProvider,
 * GenerationProvider and ToastProvider, with the REAL ChatPanel and ChatInput on `/sessions/sess-1/edit`.
 * Only the network is mocked (`api`, `conversationApi`, `configApi`), with the arrange of
 * ChatPanel.deckMode.test.tsx (sendChatMessage hands each turn's onEvent/onError to the test) and
 * AgentConfigContext.genieOneDefault.test.tsx. The mocked server strips its config when a Legacy send locks
 * an unlocked deck, as `add_user_message` does. The GET is counted as `api.getAgentConfig` calls for
 * `sess-1` (the mount's load is the first).
 *
 * SABOTAGE (each turns at least one test RED):
 *   - no re-read after a failed first Legacy send (today)               -> the two failure tests.
 *   - a re-read added on top of the `complete` refresh                  -> "completes: exactly one".
 *   - the re-read's answer not adopted                                  -> "next send" assertions.
 *   - a re-read after every failure, Agent mode included                -> the Agent-mode control.
 *   - a re-read after every Legacy failure, not only the locking send   -> the already-locked control.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import type { DeckMode, StreamEvent } from '../services/api';

type OnEvent = (event: StreamEvent) => void;
type OnError = (error: Error) => void;

const HTMLIT_ID = 9;
const DEFAULT_STYLE_ID = 7;

const h = vi.hoisted(() => ({
  apiSessionId: null as string | null,
  /** The server's stored config for sess-1. */
  serverConfig: {} as Record<string, unknown>,
  /** The server's deck_mode for sess-1 (null = unlocked). */
  serverDeckMode: null as 'agent' | 'legacy' | null,
  turns: [] as Array<{ sentTo: string; agentConfig: Record<string, unknown> | undefined; mode: unknown; onEvent: (e: unknown) => void; onError: (e: Error) => void }>,
  getAgentConfig: null as unknown as import('vitest').Mock,
}));

vi.mock('../services/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../services/api')>();
  const fn = vi.fn;
  h.getAgentConfig = fn(async () => ({ ...h.serverConfig, is_configured: true }));
  return {
    ...actual,
    isPollingMode: () => true,
    api: {
      ...actual.api,
      isPollingMode: () => true,
      getCurrentSessionId: () => h.apiSessionId,
      setCurrentSessionId: (id: string | null) => { h.apiSessionId = id; },
      getAgentConfig: (...a: unknown[]) => h.getAgentConfig(...a),
      updateAgentConfig: fn(async (_id: string, config: Record<string, unknown>) => { h.serverConfig = { ...config }; return config; }),
      listProfiles: fn(async () => []),
      getGenieOneDefault: fn(async () => false),
      getSession: fn(async (id: string) => ({
        session_id: id, title: 'Deck', messages: [], my_permission: 'CAN_EDIT', has_slide_deck: false,
        graph_version: 1, active_graph_version: 1, is_older_than_active: false, deck_mode: h.serverDeckMode,
      })),
      getSlides: fn(async (id: string) => ({ session_id: id, slide_deck: null, htmlit: null })),
      getCollaborationHistory: fn(async () => ({ mixed_release_warning: false, has_legacy_evidence: false, groups: [] })),
      imageGenerationOptions: fn(async () => ({ available: false, max_prompt_chars: 0, default_preset: null, presets: [], edit: null })),
      cancelChat: fn(async () => ({ outcome: 'cancelled', status: 'cancelled' })),
      sendChatMessage: fn((sentTo: string, _message: string, _ctx: unknown, onEvent: OnEvent, onError: OnError,
        _imageIds: unknown, agentConfig: Record<string, unknown> | undefined, mode: DeckMode | undefined) => {
        // The lock (add_user_message): the first Legacy message strips the html-it row from the stored config
        // and seeds the default slide style, at the start of the turn.
        if (h.serverDeckMode === null) {
          h.serverDeckMode = mode ?? 'agent';
          if (mode === 'legacy' && h.serverConfig.design_system_id === HTMLIT_ID) {
            h.serverConfig = { ...h.serverConfig, design_system_id: null, template_id: null, slide_style_id: DEFAULT_STYLE_ID };
          }
        }
        h.turns.push({ sentTo, agentConfig: agentConfig ? { ...agentConfig } : agentConfig, mode, onEvent: onEvent as (e: unknown) => void, onError });
        return () => {};
      }),
    },
  };
});
vi.mock('../api/conversation', () => ({
  conversationApi: {
    listMessages: vi.fn(async (id: string) => ({ session_id: id, messages: [], count: 0 })),
    clearChat: vi.fn(async () => undefined),
    deleteMessage: vi.fn(async () => undefined),
  },
}));
vi.mock('../api/config', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../api/config')>();
  return {
    ...actual,
    configApi: {
      listSlideStyles: vi.fn(async () => ({ styles: [{ id: DEFAULT_STYLE_ID, name: 'Corporate', is_active: true, is_default: true }], total: 1 })),
      listDesignSystems: vi.fn(async () => ({ design_systems: [], total: 0 })),
      listDesignSystemTemplates: vi.fn(async () => ({ templates: [], total: 0 })),
      listDeckPrompts: vi.fn(async () => ({ prompts: [], total: 0 })),
    },
  };
});

import { AgentConfigProvider, useAgentConfig } from './AgentConfigContext';
import { SessionProvider, useSession } from './SessionContext';
import { GenerationProvider } from './GenerationContext';
import { ToastProvider } from './ToastContext';
import { ChatPanel } from '../components/ChatPanel/ChatPanel';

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

let session: ReturnType<typeof useSession>;
function Probe() {
  session = useSession();
  const { agentConfig } = useAgentConfig();
  return (
    <>
      <output data-testid="design-system">{String(agentConfig.design_system_id)}</output>
      <output data-testid="slide-style">{String(agentConfig.slide_style_id)}</output>
    </>
  );
}

const settle = () => act(async () => { await new Promise((r) => setTimeout(r, 30)); });
const ensureGraphCapableRoot = async () => true;

/** GET /api/sessions/sess-1/agent-config calls so far. */
const configReads = () => h.getAgentConfig.mock.calls.filter((c) => c[0] === 'sess-1').length;

/** Open sess-1 (locked as `storedMode`, or unlocked) with `selectedMode` chosen, and wait for its config. */
async function mount(opts: { storedMode: DeckMode | null; selectedMode?: DeckMode }) {
  h.serverDeckMode = opts.storedMode;
  render(
    <MemoryRouter initialEntries={['/sessions/sess-1/edit']}>
      <ToastProvider>
        <SessionProvider>
          <GenerationProvider>
            <AgentConfigProvider>
              <Probe />
              <ChatPanel rawHtml={null} onSlidesGenerated={vi.fn()} ensureGraphCapableRoot={ensureGraphCapableRoot} />
            </AgentConfigProvider>
          </GenerationProvider>
        </SessionProvider>
      </ToastProvider>
    </MemoryRouter>,
  );
  await settle();
  await act(async () => {
    await session.switchSession('sess-1', { title: 'Deck', has_slide_deck: false, deck_mode: opts.storedMode });
  });
  if (opts.selectedMode) await act(async () => { session.setSelectedDeckMode(opts.selectedMode!); });
  await settle();
  // The arrange: the session's own config is loaded (one GET) and shows the html-it design system.
  expect(configReads()).toBe(1);
  expect(screen.getByTestId('design-system').textContent).toBe(String(HTMLIT_ID));
}

/** Type into the real ChatInput and press Enter. */
async function send(text: string) {
  const before = h.turns.length;
  const box = screen.getByTestId('chat-input') as HTMLTextAreaElement;
  fireEvent.change(box, { target: { value: text } });
  await act(async () => { fireEvent.keyDown(box, { key: 'Enter' }); });
  expect(h.turns.length, 'the message was not sent').toBe(before + 1);
  return h.turns[h.turns.length - 1];
}

const lastTurn = () => h.turns[h.turns.length - 1];
const complete = () => act(async () => { lastTurn().onEvent({ type: 'complete' }); });
const failTransport = () => act(async () => { lastTurn().onError(new Error('Request failed')); });
const emitError = () => act(async () => { lastTurn().onEvent({ type: 'error', error: 'The turn failed' }); });

type Ending = [string, () => Promise<void>];
const FAILURES: Ending[] = [
  ['the transport fails (onError)', failTransport],
  ['an SSE error event ends the turn', emitError],
];

beforeEach(() => {
  vi.stubGlobal('localStorage', new MemoryStorage());
  vi.spyOn(console, 'error').mockImplementation(() => {});
  h.apiSessionId = null;
  h.turns = [];
  h.serverDeckMode = null;
  h.serverConfig = {
    tools: [], slide_style_id: null, design_system_id: HTMLIT_ID, template_id: null, deck_prompt_id: null, style_source: 'user',
  };
  h.getAgentConfig.mockClear();
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

// ── the first Legacy send ─────────────────────────────────────────────────────

describe('after the first send that locks the deck as Legacy', () => {
  it('completes: the config is re-read exactly once and adopted, and the next send carries no html-it design system', async () => {
    await mount({ storedMode: null, selectedMode: 'legacy' });

    const first = await send('Build me a deck');
    expect(first.mode).toBe('legacy');
    expect(first.agentConfig?.design_system_id).toBe(HTMLIT_ID); // the browser still held the html-it row

    await complete();
    await settle();

    expect(configReads()).toBe(2);
    expect(screen.getByTestId('design-system').textContent).toBe('null');
    expect(screen.getByTestId('slide-style').textContent).toBe(String(DEFAULT_STYLE_ID));

    const second = await send('Add a slide');
    expect(second.mode).toBe('legacy');
    expect(second.agentConfig).toBeDefined();
    expect(second.agentConfig!.design_system_id).toBeNull();
    expect(second.agentConfig!.slide_style_id).toBe(DEFAULT_STYLE_ID);
  });

  it.each(FAILURES)('fails (%s): the config is re-read exactly once and adopted, and the next send carries no html-it design system', async (_how, end) => {
    await mount({ storedMode: null, selectedMode: 'legacy' });

    const first = await send('Build me a deck');
    expect(first.mode).toBe('legacy');
    expect(first.agentConfig?.design_system_id).toBe(HTMLIT_ID);

    await end();
    await settle();

    expect(configReads()).toBe(2);
    expect(screen.getByTestId('design-system').textContent).toBe('null');
    expect(screen.getByTestId('slide-style').textContent).toBe(String(DEFAULT_STYLE_ID));

    const second = await send('Try again');
    expect(second.mode).toBe('legacy');
    expect(second.agentConfig).toBeDefined();
    expect(second.agentConfig!.design_system_id).toBeNull();
    expect(second.agentConfig!.slide_style_id).toBe(DEFAULT_STYLE_ID);
  });
});

// ── negative controls ─────────────────────────────────────────────────────────

describe('no extra re-read where none is needed', () => {
  it("an Agent-mode first send that completes reads the config once, as today, and keeps html-it", async () => {
    await mount({ storedMode: null });
    expect(session.selectedDeckMode).toBe('agent');

    await send('Build me a deck');
    await complete();
    await settle();

    expect(configReads()).toBe(2);
    expect(screen.getByTestId('design-system').textContent).toBe(String(HTMLIT_ID));
    const second = await send('Add a topic');
    expect(second.agentConfig?.design_system_id).toBe(HTMLIT_ID);
  });

  it.each(FAILURES)('an Agent-mode first send that fails (%s) adds no re-read', async (_how, end) => {
    await mount({ storedMode: null });

    await send('Build me a deck');
    await end();
    await settle();

    expect(configReads()).toBe(1);
  });

  it.each(FAILURES)('a send on a deck already locked as Legacy that fails (%s) adds no re-read', async (_how, end) => {
    // Its config was stripped at the lock: the server answers with the default slide style.
    h.serverConfig = { ...h.serverConfig, design_system_id: null, slide_style_id: DEFAULT_STYLE_ID };
    h.serverDeckMode = 'legacy';
    render(
      <MemoryRouter initialEntries={['/sessions/sess-1/edit']}>
        <ToastProvider>
          <SessionProvider>
            <GenerationProvider>
              <AgentConfigProvider>
                <Probe />
                <ChatPanel rawHtml={null} onSlidesGenerated={vi.fn()} ensureGraphCapableRoot={ensureGraphCapableRoot} />
              </AgentConfigProvider>
            </GenerationProvider>
          </SessionProvider>
        </ToastProvider>
      </MemoryRouter>,
    );
    await settle();
    await act(async () => {
      await session.switchSession('sess-1', { title: 'Deck', has_slide_deck: false, deck_mode: 'legacy' });
    });
    await settle();
    expect(configReads()).toBe(1);
    expect(session.storedDeckMode).toBe('legacy');

    const turn = await send('Add a slide');
    expect(turn.mode).toBe('legacy');
    await end();
    await settle();

    expect(configReads()).toBe(1);
  });
});
