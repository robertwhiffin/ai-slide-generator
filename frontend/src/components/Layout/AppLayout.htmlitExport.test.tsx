/**
 * The html-it deck's Export menu on AppLayout (AppLayout.tsx export props, useDeckExport.handleExportHtmlitPPTX,
 * api.exportHtmlitToGoogleSlides).
 *
 * Contract (Morgan, 2026-12-09: one export and one Present, Tellr's): on an html-it deck Tellr's Export menu offers
 * PowerPoint, PDF, HTML and Google Slides, and no note. PowerPoint and Google Slides go through their html-it routes;
 * PDF asks the deck to print itself (`{type:'htmlit:host-cmd', cmd:'pdf'}` to the deck frame); HTML downloads the
 * deck's single file, deck_single_file.html, which carries its presenter inside (Requirement 1, 2026-12-09).
 * Present is the page header's only: the deck's bar has none, for an editor or a viewer.
 *
 * Arrange copied from AppLayout.htmlit.test.tsx (the same real AppLayout, api and leaf stubs). The useDeckExport
 * and api mocks gain the html-it handlers as spies.
 *
 * SABOTAGE (for the reviewer):
 *   - send PowerPoint on an html-it deck to handleExportPPTX  -> "PowerPoint goes to the html-it route" RED.
 *   - send Google Slides to api.exportToGoogleSlides          -> "Google Slides goes to the html-it route" RED.
 *   - keep exportNote on an html-it deck                       -> "no note" RED.
 *   - send PDF on an html-it deck to handleExportPDF            -> "PDF asks the deck" RED.
 *   - download anything but deck_single_file.html for HTML       -> "HTML downloads the deck's own file" RED.
 *   - put a Present button back in the deck's bar                -> "Present is the header's only" RED.
 */
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { ReactNode } from 'react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import type { SlideDeck } from '../../types/slide';

const EXPORT_LINES = [
  'Export this deck from its Print menu: PowerPoint or PDF.',
  'For Google Slides, download the PowerPoint file, then open it in Google Slides.',
];
/** The kit's own presenter link (DEMO_DECK.html host protocol, 0.5.3) for a frame named `htmlit-deck`. */
const KIT_LINK = 'deck_presenter.html?htmlit=tok123&deck=htmlit-deck';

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
  exportHtmlitPPTX: null as unknown as import('vitest').Mock,
  exportPDF: null as unknown as import('vitest').Mock,
  saveAsHTML: null as unknown as import('vitest').Mock,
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
      exportHtmlitToGoogleSlides: fn(async () => ({
        presentation_id: 'pres', presentation_url: 'https://docs.google.com/presentation/d/pres',
        alreadyOpened: false, totalSlides: 3, succeeded: 3, failures: [],
      })),
      exportToGoogleSlides: fn(async () => ({
        presentation_id: 'pres', presentation_url: 'https://docs.google.com/presentation/d/pres',
        alreadyOpened: false, totalSlides: 1, succeeded: 1, failures: [],
      })),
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
    handleExportPDF: async () => h.exportPDF(), handleExportPPTX: async () => {},
    handleSaveAsHTML: () => h.saveAsHTML(),
    handleExportHtmlitPPTX: (title: string) => h.exportHtmlitPPTX(title),
  }),
}));

import { AppLayout } from './AppLayout';
import { SessionProvider } from '../../contexts/SessionContext';
import { GenerationProvider } from '../../contexts/GenerationContext';
import { ToastProvider } from '../../contexts/ToastContext';
import { api, htmlitFileUrl } from '../../services/api';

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

async function mountOn(sessionId = 'sess-a', { viewOnly = false }: { viewOnly?: boolean } = {}) {
  render(
    <MemoryRouter initialEntries={[`/sessions/${sessionId}/${viewOnly ? 'view' : 'edit'}`]}>
      <ToastProvider>
        <SessionProvider>
          <GenerationProvider>
            <Routes>
              <Route path="/sessions/:sessionId/edit" element={<AppLayout key="app-layout" initialView="main" />} />
              <Route path="/sessions/:sessionId/view" element={<AppLayout key="app-layout" initialView="main" viewOnly />} />
            </Routes>
          </GenerationProvider>
        </SessionProvider>
      </ToastProvider>
    </MemoryRouter>,
  );
  await settle();
  await settle();
}

function lastHeader(): HeaderProps {
  expect(h.headerProps.length).toBeGreaterThan(0);
  return h.headerProps[h.headerProps.length - 1] as HeaderProps;
}

function pane() {
  return screen.getByTestId('slide-viewer-pane');
}

function deckFrame(): HTMLIFrameElement | null {
  return pane().querySelector('iframe[name="htmlit-deck"]');
}

async function click(testId: string) {
  await act(async () => { fireEvent.click(screen.getByTestId(testId)); });
  await settle();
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
  h.exportHtmlitPPTX = vi.fn(async () => {});
  h.exportPDF = vi.fn(async () => {});
  h.saveAsHTML = vi.fn();
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

// ---------------------------------------------------------------------------------------------------------
// ---------------------------------------------------------------------------------------------------------
describe('the Export menu on an html-it deck', () => {
  beforeEach(() => {
    h.slides['sess-a'] = { deck: null, htmlit: block(1) };
  });

  it('offers PowerPoint, PDF, HTML and Google Slides, with no note', async () => {
    await mountOn();
    const props = lastHeader();
    expect(typeof props.onExportPPTX).toBe('function');
    expect(typeof props.onExportPDF).toBe('function');
    expect(typeof props.onExportHTML).toBe('function');
    expect(typeof props.onExportGoogleSlides).toBe('function');
    expect(props.exportNote).toBeUndefined();
  });

  it('PDF asks the deck to print itself, and not the Tellr deck PDF', async () => {
    await mountOn();
    const post = vi.spyOn(deckFrame()!.contentWindow!, 'postMessage');
    await act(async () => { await (lastHeader().onExportPDF as () => Promise<void>)(); });
    expect(post).toHaveBeenCalledWith({ type: 'htmlit:host-cmd', cmd: 'pdf' }, '*');
    expect(h.exportPDF).not.toHaveBeenCalled();
  });

  it("HTML downloads the deck's own file, named for the deck", async () => {
    await mountOn();
    const fetchSpy = vi.fn(async () => new Response('<html>deck</html>', { status: 200 }));
    vi.stubGlobal('fetch', fetchSpy);
    const created = vi.fn(() => 'blob:deck');
    vi.stubGlobal('URL', Object.assign(Object.create(URL), { createObjectURL: created, revokeObjectURL: vi.fn() }));
    const clicks: string[] = [];
    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (this: HTMLAnchorElement) {
      clicks.push(this.download);
    });
    await act(async () => { await (lastHeader().onExportHTML as () => Promise<void>)(); });
    // The single file, with the presenter inside, so the download's Present works from file:// (Requirement 1).
    expect(fetchSpy).toHaveBeenCalledTimes(1);
    expect(fetchSpy).toHaveBeenCalledWith(htmlitFileUrl('sess-a', 'deck_single_file.html'));
    expect(created).toHaveBeenCalledTimes(1);
    expect(clicks).toEqual(['Churn_story.html']);
    expect(h.saveAsHTML).not.toHaveBeenCalled();
  });

  it('PowerPoint goes to the html-it route, named for the deck, and not to the Tellr deck export', async () => {
    await mountOn();
    await act(async () => { await (lastHeader().onExportPPTX as () => Promise<void>)(); });
    expect(h.exportHtmlitPPTX).toHaveBeenCalledWith('Churn story');
  });

  it('Google Slides goes to the html-it route, and not to the records or huashu Tellr export', async () => {
    await mountOn();
    await act(async () => { await (lastHeader().onExportGoogleSlides as () => Promise<void>)(); });
    expect(api.exportHtmlitToGoogleSlides).toHaveBeenCalledWith('sess-a');
    expect(api.exportToGoogleSlides).not.toHaveBeenCalled();
  });
});

// One Present, Tellr's: the page header carries it, and the deck's bar has none. A viewer's header hides Present
// (PageHeader shows it only when not viewOnly), as it does on a Tellr slides deck.
describe("Present is the header's only", () => {
  beforeEach(() => {
    h.slides['sess-a'] = { deck: null, htmlit: block(1) };
  });

  const deckToolbarPresent = () =>
    within(screen.getByRole('toolbar', { name: 'Deck toolbar' })).queryByRole('button', { name: 'Present' });

  it('an editor gets Present in the page header and not in the deck toolbar', async () => {
    await mountOn();
    expect(typeof lastHeader().onPresent).toBe('function');
    expect(lastHeader().viewOnly).toBeFalsy();
    expect(deckToolbarPresent()).toBeNull();
  });

  it('a viewer gets no Present in the deck toolbar either, as on a Tellr slides deck', async () => {
    await mountOn('sess-a', { viewOnly: true });
    expect(lastHeader().viewOnly).toBe(true);
    expect(deckToolbarPresent()).toBeNull();
  });
});
