/**
 * Task 15: AppLayout tells the Agent Config bar what kind of deck it is on.
 *
 * Contract (Task 15 binding ruling 3): AppLayout renders `<AgentConfigBar htmlitDeck deckHasSlides />` with
 *   `htmlitDeck`    = the slides read carries an `htmlit` block (AppLayout's own `htmlit` state, Task 14; null on
 *                     a failed read, the spec's quiet fallback "through it, the dropdown");
 *   `deckHasSlides` = the session's `slideDeck` has one or more slides.
 * The bar's own rules are pinned in AgentConfigBar.htmlit.test.tsx; this file pins only the wiring, so the
 * bar's props can never be left unset in the app.
 *
 * Arrange copied verbatim from AppLayout.htmlit.test.tsx (the REAL AppLayout, SessionProvider,
 * GenerationProvider and ToastProvider; the network mocked; leaf UI stubbed), except that the AgentConfigBar
 * stub records its props.
 *
 * SABOTAGE (each turns at least one test RED):
 *   - AgentConfigBar still rendered with no props                     -> every test.
 *   - htmlitDeck from slideDeck, or not refreshed when a turn ends      -> "html-it deck" / "first build".
 *   - deckHasSlides true for a deck with no slides                     -> "an empty slide deck".
 */
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { ReactNode } from 'react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import type { SlideDeck } from '../../types/slide';


const DECK = {
  title: 'Deck',
  slide_count: 1,
  css: '',
  external_scripts: [],
  scripts: '',
  version: 1,
  findings: [],
  slides: [{ index: 0, slide_id: 's1', html: '<div class="slide"><h1>One</h1></div>', scripts: '' }],
} as unknown as SlideDeck;

type HtmlitBlock = { version: number; title?: string | null; mode?: string; updated_at?: string | null; kit_version?: string };

function block(version: number): HtmlitBlock {
  return { version, title: 'Churn story', mode: 'demo', updated_at: '2026-12-07T10:00:00Z', kit_version: '0.5.3' };
}

type HeaderProps = Record<string, unknown> & { onPresent?: () => void };

const h = vi.hoisted(() => ({
  apiSessionId: null as string | null,
  /** Per session: what the slides read answers. `htmlitFails` makes the read reject. */
  slides: {} as Record<string, { deck: unknown; htmlit: unknown; htmlitFails?: boolean }>,
  headerProps: [] as Array<Record<string, unknown>>,
  openPresentationMode: null as unknown as import('vitest').Mock,
  barProps: [] as Array<Record<string, unknown>>,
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
        const s = h.slides[id] ?? { deck: null, htmlit: null };
        if (s.htmlitFails) throw new Error('slides read failed');
        return { session_id: id, slide_deck: s.deck, htmlit: s.htmlit };
      }),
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
  configApi: { listDeckContributors: vi.fn(async () => ({ contributors: [] })) },
}));

// The page header: records every prop set it is rendered with, and exposes Present.
vi.mock('./page-header', () => ({
  PageHeader: (props: HeaderProps) => {
    h.headerProps.push(props);
    return (
      <header>
        {props.onPresent && (
          <button type="button" data-testid="present" onClick={props.onPresent}>
            Present
          </button>
        )}
      </header>
    );
  },
}));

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

// SlideViewer: a stub whose presentation mode is a spy, so a fallback to it is observable.
vi.mock('../SlideViewer/SlideViewer', async () => {
  const React = await import('react');
  return {
    SlideViewer: React.forwardRef((_props: unknown, ref: React.Ref<unknown>) => {
      React.useImperativeHandle(ref, () => ({
        openPresentationMode: () => h.openPresentationMode(),
        getStageSlide: () => undefined,
      }));
      return <div data-testid="viewer-stub" />;
    }),
  };
});

// Leaf UI AppLayout hosts: inert. SidebarTrigger is here for the real PageHeader rendered below.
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
vi.mock('../SpecView/SpecView', () => ({ SpecView: () => null }));
// The bar records every prop set it is rendered with (Task 15: how it learns the deck's kind).
vi.mock('../AgentConfigBar/AgentConfigBar', () => ({
  AgentConfigBar: (props: Record<string, unknown>) => { h.barProps.push(props); return null; },
}));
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

async function click(testId: string) {
  await act(async () => { fireEvent.click(screen.getByTestId(testId)); });
  await settle();
}

beforeEach(() => {
  vi.stubGlobal('localStorage', new MemoryStorage());
  vi.spyOn(console, 'error').mockImplementation(() => {});
  vi.spyOn(window, 'open').mockImplementation(() => null);
  h.apiSessionId = null;
  h.slides = {};
  h.headerProps = [];
  h.barProps = [];
  h.openPresentationMode = vi.fn();
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

const EMPTY_DECK = { ...(DECK as unknown as Record<string, unknown>), slide_count: 0, slides: [] } as unknown as SlideDeck;

function lastBar(): Record<string, unknown> {
  expect(h.barProps.length, 'AgentConfigBar was never rendered').toBeGreaterThan(0);
  return h.barProps[h.barProps.length - 1];
}

describe('the deck kind AppLayout hands the Agent Config bar', () => {
  it('an html-it deck: htmlitDeck true', async () => {
    h.slides['sess-a'] = { deck: null, htmlit: block(1) };
    await mountOn();
    expect(lastBar().htmlitDeck).toBe(true);
    expect(lastBar().deckHasSlides).toBe(false);
  });

  it('a slides deck with slides: deckHasSlides true, htmlitDeck false', async () => {
    h.slides['sess-a'] = { deck: DECK, htmlit: null };
    await mountOn();
    expect(lastBar().htmlitDeck).toBe(false);
    expect(lastBar().deckHasSlides).toBe(true);
  });

  it('a new empty session: both false', async () => {
    h.slides['sess-a'] = { deck: null, htmlit: null };
    await mountOn();
    expect(lastBar().htmlitDeck).toBe(false);
    expect(lastBar().deckHasSlides).toBe(false);
  });

  it('an empty slide deck (no slides): deckHasSlides false', async () => {
    h.slides['sess-a'] = { deck: EMPTY_DECK, htmlit: null };
    await mountOn();
    expect(lastBar().deckHasSlides).toBe(false);
  });

  it('a failed slides read falls back quietly: htmlitDeck false', async () => {
    h.slides['sess-a'] = { deck: null, htmlit: block(1), htmlitFails: true };
    await mountOn();
    expect(lastBar().htmlitDeck).toBe(false);
  });

  it('the first build: htmlitDeck turns true when the turn that built it ends', async () => {
    h.slides['sess-a'] = { deck: null, htmlit: null };
    await mountOn();
    expect(lastBar().htmlitDeck).toBe(false);

    await click('turn-start');
    h.slides['sess-a'] = { deck: null, htmlit: block(1) };
    await click('turn-end');
    expect(lastBar().htmlitDeck).toBe(true);
  });
});
