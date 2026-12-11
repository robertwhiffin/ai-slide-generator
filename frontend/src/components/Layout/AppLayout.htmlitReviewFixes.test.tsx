/**
 * The whole-branch review's AppLayout findings (final-review.md, 2026-12-11): M1 and M2.
 *
 * Contract:
 *   - M1. `refreshHtmlitBlock` drops a read that answers after the session has changed: a Look save made on one
 *     session whose block re-read ends after a switch to another session never shows the first session's block.
 *   - M2. While a chat turn runs (isGenerating), the Look select is disabled; it comes back when the turn ends.
 *
 * Arrange copied from AppLayout.htmlitLook.test.tsx (the REAL AppLayout, providers and router; the api module mocked
 * at the network functions only; leaf UI stubbed), with the chat panel stub of AppLayout.htmlit.test.tsx (turn start
 * and end, and a link to sess-b).
 *
 * SABOTAGE (for the reviewer):
 *   - no session check after the await in refreshHtmlitBlock -> the M1 test RED (sess-a's title on sess-b).
 *   - lookDisabled not passed, or not isGenerating           -> the M2 test RED.
 */
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { ReactNode } from 'react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';

type HtmlitBlock = {
  version: number;
  title?: string | null;
  mode?: string;
  updated_at?: string | null;
  kit_version?: string;
  look?: { design_system_id: number; name: string } | null;
};

const TITLE = 'Readmissions: from a spike to a plan';
const ACME_ID = 23;

function block(version: number, look: HtmlitBlock['look']): HtmlitBlock {
  return { version, title: TITLE, mode: 'demo', updated_at: '2026-12-07T10:00:00Z', kit_version: '0.5.3', look };
}

function ds(id: number, name: string, extra: Record<string, unknown> = {}) {
  return {
    id, name, description: null, created_by: 'someone@example.com', published: true, is_default: false,
    is_active: true, version: 1, token_count: 4, asset_count: 1, template_count: 0, deck_kind: null,
    created_at: '2026-12-01T10:00:00Z', updated_at: '2026-12-01T10:00:00Z', ...extra,
  };
}

const h = vi.hoisted(() => ({
  apiSessionId: null as string | null,
  /** Per session: what the slides read answers. */
  slides: {} as Record<string, { deck: unknown; htmlit: unknown }>,
  /** What the design-system list answers. */
  designSystems: [] as unknown[],
  /** The look save's answer, resolved by the test. */
  saveAnswer: null as unknown as Promise<{ design_system_id: number | null; version: number }>,
  /** Every network call in order, to prove the re-read came after the save answered. */
  log: [] as string[],
  /** Per session: a slides read waits for this promise. */
  hold: {} as Record<string, Promise<void> | undefined>,
}));

vi.mock('../../services/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../services/api')>();
  const fn = vi.fn;
  return {
    ...actual,
    api: {
      getCurrentSessionId: () => h.apiSessionId,
      setCurrentSessionId: (id: string | null) => { h.apiSessionId = id; },
      getSession: fn(async (id: string) => ({
        session_id: id, title: 'Deck', messages: [], my_permission: 'CAN_EDIT',
        has_slide_deck: true, experiment_url: null,
        graph_version: 1, active_graph_version: 1, is_older_than_active: false, deck_mode: null,
      })),
      getSlides: fn(async (id: string) => {
        h.log.push('getSlides');
        // Read the answer when asked, then wait if the test holds this session's reads.
        const s = h.slides[id] ?? { deck: null, htmlit: null };
        const answer = { session_id: id, slide_deck: s.deck, htmlit: structuredClone(s.htmlit) };
        const hold = h.hold[id];
        if (hold) await hold;
        return answer;
      }),
      saveHtmlitLook: fn(async () => {
        h.log.push('saveHtmlitLook:start');
        const answer = await h.saveAnswer;
        h.log.push('saveHtmlitLook:answered');
        return answer;
      }),
      getHtmlitStory: fn(async () => ({ story: { title: TITLE }, version: 1 })),
      getCollaborationHistory: fn(async () => ({ mixed_release_warning: false, has_legacy_evidence: false, groups: [] })),
      listVersions: fn(async () => ({ versions: [], current_version: 1 })),
      createSession: fn(async ({ sessionId }: { sessionId?: string }) => ({
        session_id: sessionId ?? 'created', graph_version: 1, active_graph_version: 1, is_older_than_active: false,
      })),
      acquireEditingLock: fn(async () => ({ acquired: true, locked_by: null })),
      releaseEditingLock: fn(async () => undefined),
      heartbeatEditingLock: fn(async () => undefined),
      getEditingLockStatus: fn(async () => ({ locked: false, locked_by: null })),
      verifySlide: fn(async () => ({})),
      syncVersionVerification: fn(async () => undefined),
      checkGoogleSlidesAuth: fn(async () => ({ authorized: true, has_credentials: true })),
    },
  };
});
vi.mock('../../services/domWalker', () => ({ extractSlideRecordsForExport: vi.fn(async () => []) }));
vi.mock('../../api/config', () => ({
  configApi: {
    listDeckContributors: vi.fn(async () => ({ contributors: [] })),
    listDesignSystems: vi.fn(async () => ({ design_systems: h.designSystems, total: h.designSystems.length })),
  },
}));

vi.mock('./page-header', () => ({ PageHeader: () => <header /> }));
// The chat panel drives the real GenerationContext (a turn starts and ends) and the router.
vi.mock('../ChatPanel/ChatPanel', async () => {
  const { useGeneration } = await import('../../contexts/GenerationContext');
  const { useNavigate } = await import('react-router-dom');
  return {
    ChatPanel: () => {
      const { setIsGenerating } = useGeneration();
      const navigate = useNavigate();
      return (
        <div data-testid="chat-panel-stub">
          <button type="button" data-testid="turn-start" onClick={() => setIsGenerating(true)}>start</button>
          <button type="button" data-testid="turn-end" onClick={() => setIsGenerating(false)}>end</button>
          <button type="button" data-testid="go-sess-b" onClick={() => navigate('/sessions/sess-b/edit')}>b</button>
        </div>
      );
    },
  };
});
vi.mock('../SlideViewer/SlideViewer', async () => {
  const React = await import('react');
  return {
    SlideViewer: React.forwardRef((_props: unknown, ref: React.Ref<unknown>) => {
      React.useImperativeHandle(ref, () => ({ openPresentationMode: () => {}, getStageSlide: () => undefined }));
      return <div data-testid="viewer-stub" />;
    }),
  };
});

vi.mock('./app-sidebar', () => ({ AppSidebar: () => <nav /> }));
vi.mock('../SavePoints', () => ({
  SavePointDropdown: () => null,
  PreviewBanner: () => null,
  RevertConfirmModal: () => null,
}));
vi.mock('@/ui/sidebar', () => ({
  SidebarProvider: ({ children }: { children: ReactNode }) => <div>{children}</div>,
  SidebarInset: ({ children }: { children: ReactNode }) => <main>{children}</main>,
  SidebarTrigger: () => null,
}));
vi.mock('./simple-page-header', () => ({ SimplePageHeader: () => null }));
vi.mock('./GenieDataButton', () => ({ GenieDataButton: () => null }));
vi.mock('../SpecView/SpecView', () => ({ SpecView: () => <div data-testid="spec-view-stub" /> }));
vi.mock('../AgentConfigBar/AgentConfigBar', () => ({ AgentConfigBar: () => null }));
vi.mock('../Conversation/GraphVersionStatus', () => ({ GraphVersionStatus: () => null }));
vi.mock('../Conversation/MixedReleaseWarning', () => ({ MixedReleaseWarning: () => null }));
vi.mock('../config/ProfileList', () => ({ ProfileList: () => null }));
vi.mock('../config/DeckPromptList', () => ({ DeckPromptList: () => null }));
vi.mock('../config/SlideStyleList', () => ({ SlideStyleList: () => null }));
vi.mock('../config/DesignSystemLibrary', () => ({ DesignSystemLibrary: () => null }));
vi.mock('../config/SettingsPage', () => ({ SettingsPage: () => null }));
vi.mock('../History/SessionHistory', () => ({ SessionHistory: () => null }));
vi.mock('../History/SaveAsDialog', () => ({ SaveAsDialog: () => null }));
vi.mock('../ImageLibrary/ImageLibrary', () => ({ ImageLibrary: () => null }));
vi.mock('../Help', () => ({ HelpPage: () => null }));
vi.mock('../UpdateBanner', () => ({ UpdateBanner: () => null }));
vi.mock('../DeckContributorsManager', () => ({ DeckContributorsManager: () => null }));
vi.mock('../Feedback/FeedbackButton', () => ({ FeedbackButton: () => null }));
vi.mock('../Feedback/SurveyModal', () => ({ SurveyModal: () => null }));
vi.mock('../../hooks/useVersionCheck', () => ({
  useVersionCheck: () => ({ updateAvailable: false, latestVersion: null, updateType: null, dismissed: false, dismiss: () => {} }),
}));
vi.mock('../../hooks/useSurveyTrigger', () => ({
  useSurveyTrigger: () => ({ showSurvey: false, closeSurvey: () => {}, onGenerationComplete: () => {}, onGenerationStart: () => {} }),
}));
vi.mock('../../hooks/useGoogleOAuthPopup', () => ({ useGoogleOAuthPopup: () => ({ openOAuthPopup: async () => false }) }));
vi.mock('../../hooks/useImageGenerationOptions', () => ({ useImageGenerationOptions: () => null }));
vi.mock('../../hooks/useDeckExport', () => ({
  useDeckExport: () => ({
    isExportingPDF: false, isExportingPPTX: false,
    handleExportPDF: async () => {}, handleExportPPTX: async () => {}, handleSaveAsHTML: () => {},
  }),
}));

import { AppLayout } from './AppLayout';
import { api, htmlitFileUrl } from '../../services/api';
import { configApi } from '../../api/config';
import { SessionProvider } from '../../contexts/SessionContext';
import { GenerationProvider } from '../../contexts/GenerationContext';
import { ToastProvider } from '../../contexts/ToastContext';

class MemoryStorage implements Storage {
  private store = new Map<string, string>();
  get length() { return this.store.size; }
  clear() { this.store.clear(); }
  getItem(key: string) { return this.store.has(key) ? this.store.get(key)! : null; }
  key(i: number) { return Array.from(this.store.keys())[i] ?? null; }
  removeItem(key: string) { this.store.delete(key); }
  setItem(key: string, value: string) { this.store.set(key, String(value)); }
}

const settle = () => act(async () => { await new Promise((resolve) => setTimeout(resolve, 30)); });

async function mountOn(sessionId = 'sess-a') {
  render(
    <MemoryRouter initialEntries={[`/sessions/${sessionId}/edit`]}>
      <ToastProvider>
        <SessionProvider>
          <GenerationProvider>
            <Routes>
              <Route path="/sessions/:sessionId/edit" element={<AppLayout key="app-layout" initialView="main" />} />
            </Routes>
          </GenerationProvider>
        </SessionProvider>
      </ToastProvider>
    </MemoryRouter>,
  );
  await settle();
  await settle();
}

function deckBar(): HTMLElement {
  return screen.getByTestId('htmlit-deck');
}

function deckFrame(): HTMLIFrameElement | null {
  return screen.getByTestId('slide-viewer-pane').querySelector('iframe[name="htmlit-deck"]');
}

function lookSelect(): HTMLSelectElement {
  const el = within(deckBar()).getByRole('combobox', { name: 'Look' });
  expect(el.tagName).toBe('SELECT');
  return el as HTMLSelectElement;
}

function selectedText(select = lookSelect()): string {
  return select.options[select.selectedIndex]?.textContent ?? '';
}

function errorToasts(): HTMLElement[] {
  return screen.queryAllByTestId('toast').filter((t) => t.classList.contains('bg-red-600'));
}

let resolveSave!: (answer: { design_system_id: number | null; version: number }) => void;

beforeEach(() => {
  vi.stubGlobal('localStorage', new MemoryStorage());
  vi.spyOn(console, 'error').mockImplementation(() => {});
  vi.spyOn(window, 'open').mockImplementation(() => null);
  h.apiSessionId = null;
  h.log = [];
  h.hold = {};
  h.slides = { 'sess-a': { deck: null, htmlit: block(1, null) } };
  h.designSystems = [
    ds(31, 'Zenith'),
    ds(ACME_ID, 'Acme'),
    ds(1, 'html-it', { deck_kind: 'htmlit', created_by: 'system:htmlit' }),
  ];
  h.saveAnswer = new Promise((resolve) => { resolveSave = resolve; });
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

async function click(testId: string) {
  await act(async () => { fireEvent.click(screen.getByTestId(testId)); });
  await settle();
}

describe('M1: a late block re-read', () => {
  it("a Look save's re-read that ends after a session switch never shows the old session's block", async () => {
    h.slides['sess-b'] = { deck: null, htmlit: { ...block(7, null), title: 'The other deck' } };
    await mountOn();
    await waitFor(() => expect([...lookSelect().options].map((o) => o.textContent)).toContain('Acme'));
    await act(async () => {
      fireEvent.change(lookSelect(), { target: { value: String(ACME_ID) } });
    });
    await settle();

    // The save answers; its block re-read for sess-a is asked, then held.
    let release!: () => void;
    h.hold['sess-a'] = new Promise<void>((resolve) => { release = resolve; });
    h.slides['sess-a'] = { deck: null, htmlit: block(2, { design_system_id: ACME_ID, name: 'Acme' }) };
    const reads = vi.mocked(api.getSlides).mock.calls.length;
    await act(async () => {
      resolveSave({ design_system_id: ACME_ID, version: 2 });
    });
    await settle();
    expect(vi.mocked(api.getSlides).mock.calls.slice(reads)).toEqual([['sess-a']]);

    // The person moves to sess-b before the read answers.
    await click('go-sess-b');
    await settle();
    await waitFor(() => expect(within(deckBar()).getByText('The other deck')).toBeTruthy());
    expect(deckFrame()!.getAttribute('src')).toBe(`${htmlitFileUrl('sess-b', 'deck.html')}?v=7&builds=off`);

    await act(async () => {
      release();
    });
    await settle();
    await settle();
    expect(within(deckBar()).getByText('The other deck')).toBeTruthy();
    expect(within(deckBar()).queryByText(TITLE)).toBeNull();
    expect(within(deckBar()).getByText('Version 7')).toBeTruthy();
    expect(deckFrame()!.getAttribute('src')).toBe(`${htmlitFileUrl('sess-b', 'deck.html')}?v=7&builds=off`);
    expect(errorToasts()).toHaveLength(0);
  });
});

describe('M2: the Look select during a chat turn', () => {
  it('is disabled while a turn runs and enabled again when it ends', async () => {
    await mountOn();
    await waitFor(() => expect([...lookSelect().options].map((o) => o.textContent)).toContain('Acme'));
    expect(lookSelect().disabled).toBe(false);
    await click('turn-start');
    expect(lookSelect().disabled).toBe(true);
    await click('turn-end');
    await waitFor(() => expect(lookSelect().disabled).toBe(false));
    expect(vi.mocked(api.saveHtmlitLook)).not.toHaveBeenCalled();
  });
});
