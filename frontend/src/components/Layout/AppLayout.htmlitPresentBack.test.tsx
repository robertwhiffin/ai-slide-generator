/**
 * Present for an html-it deck, from every Present button, and the way back from the presenter's "deck: linked"
 * (html-it tally items 52 and 53).
 *
 * Contract:
 *   - The page header's Present and the deck's own Present (`htmlit:present` from the deck's frame) both run
 *     AppLayout's one Present: Tellr asks the deck for state and opens the presenter itself. The deck header bar has
 *     no Present (Morgan, 2026-12-09: one Present, Tellr's).
 *   - Before it opens the presenter, Tellr names its window `htmlit-deck-<token>`, and the presenter URL carries
 *     `home=<Tellr origin>/sessions/<id>/edit`, URL-encoded.
 *   - `htmlit:host-back` from that presenter window brings Tellr back to `/sessions/<id>/edit` when it shows another
 *     session. From any other window it does nothing.
 *
 * The setup (mocks, providers, storage) is AppLayout.htmlit.test.tsx's, plus a probe that shows the router's path.
 *
 * SABOTAGE (for the reviewer):
 *   - drop onPresent from <HtmlitDeckFrame>          -> "deck's own Present" RED.
 *   - put a Present button back in the deck's bar    -> "no Present of its own" RED.
 *   - pass no options to openHtmlitPresenter         -> "home" and "names" and "back" RED.
 *   - navigate on a host-back from any window        -> "another window" RED.
 */
import { act, cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { ReactNode } from 'react';
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom';

/** The kit's own presenter link (DEMO_DECK.html host protocol, 0.5.3) for a frame named `htmlit-deck`. */
const KIT_LINK = 'deck_presenter.html?htmlit=tok123&deck=htmlit-deck';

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
import { SessionProvider } from '../../contexts/SessionContext';
import { GenerationProvider } from '../../contexts/GenerationContext';
import { ToastProvider } from '../../contexts/ToastContext';
import { htmlitFileUrl } from '../../services/api';
import { stopWatchingPresenterBack } from '../HtmlitDeck/presentBridge';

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

function WhereAmI() {
  return <div data-testid="where">{useLocation().pathname}</div>;
}

async function mountOn(sessionId = 'sess-a') {
  render(
    <MemoryRouter initialEntries={[`/sessions/${sessionId}/edit`]}>
      <WhereAmI />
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

function pane() {
  return screen.getByTestId('slide-viewer-pane');
}

function deckFrame(): HTMLIFrameElement | null {
  return pane().querySelector('iframe[name="htmlit-deck"]');
}

function windowOpen() {
  return vi.mocked(window.open);
}

beforeEach(() => {
  vi.stubGlobal('localStorage', new MemoryStorage());
  vi.spyOn(console, 'error').mockImplementation(() => {});
  vi.spyOn(window, 'open').mockImplementation(() => null);
  h.apiSessionId = null;
  h.slides = {};
  h.headerProps = [];
  h.openPresentationMode = vi.fn();
});
afterEach(() => {
  stopWatchingPresenterBack();
  window.name = '';
  cleanup();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

/** Answer the deck's state request the way the kit does, from the frame's window. */
async function answerState(frame: HTMLIFrameElement) {
  await act(async () => {
    window.dispatchEvent(new MessageEvent('message', {
      source: frame.contentWindow,
      data: { type: 'htmlit:host-state', version: 1, presenter: KIT_LINK },
    }));
  });
  await settle();
}

/** window.open returns a real window object, so its messages can carry it as their source. */
function fakePresenter() {
  const holder = document.createElement('iframe');
  document.body.appendChild(holder);
  const presenter = holder.contentWindow!;
  const names: string[] = [];
  windowOpen().mockImplementation(() => {
    names.push(window.name);
    return presenter;
  });
  return { presenter, names };
}

function expectedUrl() {
  const home = `${window.location.origin}/sessions/sess-a/edit`;
  return `${new URL(KIT_LINK, `${htmlitFileUrl('sess-a', 'deck.html')}?v=1`).toString()}&home=${encodeURIComponent(home)}`;
}

describe('Present on an html-it deck', () => {
  beforeEach(() => {
    window.name = '';
    h.slides['sess-a'] = { deck: null, htmlit: block(1) };
    h.slides['sess-b'] = { deck: null, htmlit: block(1) };
  });

  it("the page header's Present names Tellr's window and opens the presenter with home=", async () => {
    await mountOn();
    const { names } = fakePresenter();
    await act(async () => { fireEvent.click(screen.getByTestId('present')); });
    await answerState(deckFrame()!);
    expect(windowOpen()).toHaveBeenCalledTimes(1);
    expect(windowOpen().mock.calls[0][0]).toBe(expectedUrl());
    expect(windowOpen().mock.calls[0][1]).toBe('htmlit-presenter');
    expect(names).toEqual(['htmlit-deck-tok123']);
  });

  // The deck bar's Present is gone: the page header's Present (above) and the deck's own Present (below) open the
  // presenter, and the bar has none of its own.
  it('the deck header bar has no Present of its own; the page header is the one Present', async () => {
    await mountOn();
    const bar = screen.getByRole('toolbar', { name: 'Deck toolbar' });
    expect(within(bar).queryByRole('button', { name: 'Present' })).toBeNull();
    expect(screen.getAllByRole('button', { name: 'Present' })).toEqual([screen.getByTestId('present')]);
  });

  it("the deck's own Present (htmlit:present from its frame) opens the presenter from Tellr", async () => {
    await mountOn();
    fakePresenter();
    const frame = deckFrame()!;
    await act(async () => {
      window.dispatchEvent(new MessageEvent('message', { source: frame.contentWindow, data: { type: 'htmlit:present', version: 1 } }));
    });
    await answerState(frame);
    expect(windowOpen()).toHaveBeenCalledTimes(1);
    expect(windowOpen().mock.calls[0][0]).toBe(expectedUrl());
  });

  it('"deck: linked" brings Tellr back to the presented session after it moved to another one', async () => {
    await mountOn();
    const { presenter } = fakePresenter();
    await act(async () => { fireEvent.click(screen.getByTestId('present')); });
    await answerState(deckFrame()!);

    await act(async () => { fireEvent.click(screen.getByTestId('go-sess-b')); });
    await settle();
    expect(screen.getByTestId('where').textContent).toBe('/sessions/sess-b/edit');

    await act(async () => {
      window.dispatchEvent(new MessageEvent('message', { source: presenter, data: { type: 'htmlit:host-back', version: 1 } }));
    });
    await settle();
    expect(screen.getByTestId('where').textContent).toBe('/sessions/sess-a/edit');
  });

  it('a host-back from another window moves nothing', async () => {
    await mountOn();
    fakePresenter();
    await act(async () => { fireEvent.click(screen.getByTestId('present')); });
    await answerState(deckFrame()!);
    await act(async () => { fireEvent.click(screen.getByTestId('go-sess-b')); });
    await settle();

    const other = document.createElement('iframe');
    document.body.appendChild(other);
    await act(async () => {
      window.dispatchEvent(new MessageEvent('message', { source: other.contentWindow, data: { type: 'htmlit:host-back' } }));
      window.dispatchEvent(new MessageEvent('message', { source: deckFrame()!.contentWindow, data: { type: 'htmlit:host-back' } }));
    });
    await settle();
    expect(screen.getByTestId('where').textContent).toBe('/sessions/sess-b/edit');
  });
});
