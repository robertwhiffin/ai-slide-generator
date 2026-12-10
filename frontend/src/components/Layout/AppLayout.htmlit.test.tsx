/**
 * Task 14: AppLayout on an html-it deck.
 *
 * Contract (spec "Viewing, presenting, and editing", "Tellr's Export menu"; plan corrections C18; Task 14
 * binding rulings 1, 2, 5 and 6):
 *   - AppLayout reads the slides read's `htmlit` block with its own `api.getSlides(sessionId)` effect, on a
 *     session change and whenever `isGenerating` becomes false (a turn may have built a new version). A failed
 *     read sets it to null.
 *   - With the block present, the html-it frame renders inside the never-unmounted `slide-viewer-pane` and
 *     SlideViewer does not (that is how the per-slide tools are hidden: Edit slide HTML, reorder, duplicate
 *     slide, delete, insert, the notes editor, verification all live in SlideViewer).
 *   - PageHeader gets html-it's own onExportPPTX, onExportPDF, onExportHTML and onExportGoogleSlides, never the
 *     Tellr slides ones, even when the slides read also carries a deck, and no `exportNote` (Morgan, 2026-12-09:
 *     one export, Tellr's; the detail of each is AppLayout.htmlitExport.test.tsx). `onPresent` is set
 *     (`slideDeck || htmlit`).
 *   - Tellr's Present posts `{type:'htmlit:host-cmd', cmd:'state'}` to the frame's window, and opens the
 *     resolved presenter URL without noopener. If the deck never answers, it shows an error toast and never
 *     falls back to Tellr's slide presentation mode.
 *   - The Export menu (the real PageHeader) shows exactly the given lines as plain, non-action items when
 *     `exportNote` is set, and no export action.
 *   - A slides deck (no `htmlit`) is unchanged: SlideViewer, its export callbacks, and Tellr's presentation
 *     mode on Present (the negative controls, green today).
 *
 * Arrange copied from AppLayout.exportBusy.test.tsx: the REAL AppLayout inside the real SessionProvider,
 * GenerationProvider and ToastProvider; the api module mocked (the rest spread from the real module, so the
 * real `htmlitFileUrl` comes through); leaf UI stubbed. Three stubs differ:
 *   - PageHeader records its props and exposes Present as a button.
 *   - SlideViewer is a forwardRef stub whose `openPresentationMode` is a spy, so a fallback is observable.
 *   - ChatPanel drives the REAL GenerationContext (start/end a turn) and the router (switch session).
 *
 * SABOTAGE (for the reviewer):
 *   - keep `onExportPDF={slideDeck ? ...}` on an html-it deck            -> "also carries a deck" RED.
 *   - give an html-it deck an exportNote again                          -> "no note" cases RED.
 *   - leave onPresent as `slideDeck ? ...`                               -> "Present" cases RED.
 *   - fall back to slideViewerRef.openPresentationMode on a rejection    -> "error toast" RED.
 *   - read htmlit only on session change, not when a turn ends           -> "turn ends" cases RED.
 *   - render SlideViewer hidden next to the frame                        -> "SlideViewer does not" RED.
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
  exportPPTX: null as unknown as import('vitest').Mock,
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
        presentation_id: 'pres', presentation_url: '', alreadyOpened: false, totalSlides: 1, succeeded: 1, failures: [],
      })),
      exportToGoogleSlides: fn(async () => ({
        presentation_id: 'pres', presentation_url: '', alreadyOpened: false, totalSlides: 1, succeeded: 1, failures: [],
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
    handleExportPDF: async () => h.exportPDF(), handleExportPPTX: async () => h.exportPPTX(),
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
  h.exportPPTX = vi.fn(async () => {});
  h.exportPDF = vi.fn(async () => {});
  h.saveAsHTML = vi.fn();
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

// ---------------------------------------------------------------------------------------------------------
// Negative controls: a slides deck is unchanged. Green today; they prove the arrange sees each behaviour.
describe('a slides deck (no htmlit block): unchanged', () => {
  beforeEach(() => {
    h.slides['sess-a'] = { deck: DECK, htmlit: null };
  });

  it('renders SlideViewer and no html-it frame', async () => {
    await mountOn();
    expect(within(pane()).getByTestId('viewer-stub')).toBeInTheDocument();
    expect(pane().querySelector('iframe')).toBeNull();
  });

  it('still gives PageHeader every export callback, and no export note', async () => {
    await mountOn();
    const props = lastHeader();
    expect(typeof props.onExportPPTX).toBe('function');
    expect(typeof props.onExportPDF).toBe('function');
    expect(typeof props.onExportHTML).toBe('function');
    expect(typeof props.onExportGoogleSlides).toBe('function');
    expect(typeof props.onPresent).toBe('function');
    expect(props.exportNote).toBeUndefined();
  });

  it("Present opens Tellr's presentation mode and no window", async () => {
    await mountOn();
    await click('present');
    expect(h.openPresentationMode).toHaveBeenCalledTimes(1);
    expect(windowOpen()).not.toHaveBeenCalled();
  });

  it('a slides read with no htmlit key at all is a slides deck too', async () => {
    h.slides['sess-a'] = { deck: DECK, htmlit: undefined };
    await mountOn();
    expect(within(pane()).getByTestId('viewer-stub')).toBeInTheDocument();
    expect(pane().querySelector('iframe')).toBeNull();
  });
});

// ---------------------------------------------------------------------------------------------------------
describe('an html-it deck', () => {
  beforeEach(() => {
    h.slides['sess-a'] = { deck: null, htmlit: block(1) };
  });

  it('renders the frame in the slide-viewer pane, on the versioned deck URL, and no SlideViewer', async () => {
    await mountOn();
    const frame = deckFrame();
    expect(frame).not.toBeNull();
    expect(frame!.getAttribute('src')).toBe(`${htmlitFileUrl('sess-a', 'deck.html')}?v=1&builds=off`);
    expect(screen.queryByTestId('viewer-stub')).toBeNull();
  });

  it('renders the frame and no SlideViewer, and offers no slides export, even when the slides read also carries a deck', async () => {
    h.slides['sess-a'] = { deck: DECK, htmlit: block(2) };
    await mountOn();
    expect(deckFrame()!.getAttribute('src')).toBe(`${htmlitFileUrl('sess-a', 'deck.html')}?v=2&builds=off`);
    expect(screen.queryByTestId('viewer-stub')).toBeNull();
    // Every export the header offers runs html-it's own, and none reaches the Tellr slides deck the read carries.
    const props = lastHeader();
    expect(props.exportNote).toBeUndefined();
    vi.stubGlobal('fetch', vi.fn(async () => new Response('<html>deck</html>', { status: 200 })));
    vi.stubGlobal('URL', Object.assign(Object.create(URL), { createObjectURL: () => 'blob:deck', revokeObjectURL: () => {} }));
    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {});
    const post = vi.spyOn(deckFrame()!.contentWindow!, 'postMessage');
    for (const name of ['onExportPPTX', 'onExportPDF', 'onExportHTML', 'onExportGoogleSlides']) {
      expect(typeof props[name]).toBe('function');
      await act(async () => { await (props[name] as () => Promise<void>)(); });
    }
    expect(h.exportHtmlitPPTX).toHaveBeenCalledWith('Churn story');
    expect(post).toHaveBeenCalledWith({ type: 'htmlit:host-cmd', cmd: 'pdf' }, '*');
    expect(fetch).toHaveBeenCalledWith(htmlitFileUrl('sess-a', 'deck_single_file.html'));
    expect(api.exportHtmlitToGoogleSlides).toHaveBeenCalledWith('sess-a');
    expect(h.exportPPTX).not.toHaveBeenCalled();
    expect(h.exportPDF).not.toHaveBeenCalled();
    expect(h.saveAsHTML).not.toHaveBeenCalled();
    expect(api.exportToGoogleSlides).not.toHaveBeenCalled();
  });

  it("gives PageHeader html-it's four exports, no note, and a Present action", async () => {
    await mountOn();
    const props = lastHeader();
    expect(typeof props.onExportPPTX).toBe('function');
    expect(typeof props.onExportPDF).toBe('function');
    expect(typeof props.onExportHTML).toBe('function');
    expect(typeof props.onExportGoogleSlides).toBe('function');
    expect(props.exportNote).toBeUndefined();
    expect(typeof props.onPresent).toBe('function');
  });

  it("Present asks the frame for state and opens the deck's own presenter without noopener", async () => {
    await mountOn();
    const frame = deckFrame()!;
    const post = vi.spyOn(frame.contentWindow!, 'postMessage');
    windowOpen().mockImplementation(() => ({}) as Window);

    await act(async () => { fireEvent.click(screen.getByTestId('present')); });
    expect(post).toHaveBeenCalledWith({ type: 'htmlit:host-cmd', cmd: 'state' }, '*');

    await act(async () => {
      window.dispatchEvent(new MessageEvent('message', {
        source: frame.contentWindow,
        data: { type: 'htmlit:host-state', version: 1, presenter: KIT_LINK },
      }));
    });
    await settle();

    const expected = new URL(KIT_LINK, `${htmlitFileUrl('sess-a', 'deck.html')}?v=1`).toString();
    expect(windowOpen()).toHaveBeenCalledTimes(1);
    expect(windowOpen().mock.calls[0][0]).toBe(
      `${expected}&home=${encodeURIComponent(`${window.location.origin}/sessions/sess-a/edit`)}`,
    );
    expect(String(windowOpen().mock.calls[0][2] ?? '')).not.toMatch(/noopener|noreferrer/i);
    expect(h.openPresentationMode).not.toHaveBeenCalled();
    expect(screen.queryAllByTestId('toast').filter((t) => t.classList.contains('bg-red-600'))).toHaveLength(0);
  });

  it("Present shows an error toast, and never opens Tellr's presentation mode, when the deck never answers", async () => {
    await mountOn();
    await act(async () => { fireEvent.click(screen.getByTestId('present')); });

    await waitFor(
      () => {
        const toasts = screen.getAllByTestId('toast');
        expect(toasts).toHaveLength(1);
        expect(toasts[0]).toHaveClass('bg-red-600');
      },
      { timeout: 7000, interval: 100 },
    );
    expect(h.openPresentationMode).not.toHaveBeenCalled();
    expect(windowOpen()).not.toHaveBeenCalled();
  }, 12_000);

  it('a turn ending re-reads the block, and a new version reloads the frame', async () => {
    await mountOn();
    const first = deckFrame()!;
    expect(first.getAttribute('src')).toBe(`${htmlitFileUrl('sess-a', 'deck.html')}?v=1&builds=off`);

    await click('turn-start');
    // The turn builds version 2 on the server.
    h.slides['sess-a'] = { deck: null, htmlit: block(2) };
    await settle();
    // Nothing re-reads mid-turn: the frame still shows version 1.
    expect(deckFrame()!.getAttribute('src')).toBe(`${htmlitFileUrl('sess-a', 'deck.html')}?v=1&builds=off`);

    await click('turn-end');
    const second = deckFrame()!;
    expect(second.getAttribute('src')).toBe(`${htmlitFileUrl('sess-a', 'deck.html')}?v=2&builds=off`);
    expect(second).not.toBe(first);
  });

  it('a failed re-read drops the block', async () => {
    await mountOn();
    expect(deckFrame()).not.toBeNull();

    await click('turn-start');
    h.slides['sess-a'] = { deck: null, htmlit: block(2), htmlitFails: true };
    await click('turn-end');
    expect(deckFrame()).toBeNull();
  });

  it('switching to a slides session drops the frame and brings SlideViewer back', async () => {
    h.slides['sess-b'] = { deck: DECK, htmlit: null };
    await mountOn();
    expect(deckFrame()).not.toBeNull();

    await click('go-sess-b');
    await settle();
    expect(deckFrame()).toBeNull();
    expect(within(pane()).getByTestId('viewer-stub')).toBeInTheDocument();
    expect(typeof lastHeader().onExportPPTX).toBe('function');
    expect(lastHeader().exportNote).toBeUndefined();
  });
});

describe('the first build', () => {
  it('a turn that builds the first html-it deck swaps SlideViewer for the frame when it ends', async () => {
    h.slides['sess-a'] = { deck: null, htmlit: null };
    await mountOn();
    expect(deckFrame()).toBeNull();

    await click('turn-start');
    h.slides['sess-a'] = { deck: null, htmlit: block(1) };
    await click('turn-end');
    expect(deckFrame()!.getAttribute('src')).toBe(`${htmlitFileUrl('sess-a', 'deck.html')}?v=1&builds=off`);
    expect(screen.queryByTestId('viewer-stub')).toBeNull();
    expect(lastHeader().exportNote).toBeUndefined();
    expect(typeof lastHeader().onExportPPTX).toBe('function');
    expect(typeof lastHeader().onPresent).toBe('function');
  });
});

// ---------------------------------------------------------------------------------------------------------
// The real PageHeader's Export menu (ruling 6: `exportNote?: readonly string[]`).
describe('the Export menu (real PageHeader)', () => {
  // jsdom quirk, not product behaviour: Radix positions the open menu with floating-ui, whose top-layer check
  // calls `el.matches(':popover-open')` and `el.matches(':modal')` inside try/catch. jsdom 26's nwsapi 2.2.27
  // recurses on those until the stack overflows, about a second per ancestor, so every yield after the menu
  // opens stalls for ~10 s. No element is in the top layer in jsdom, so answering false is what a browser says.
  beforeEach(() => {
    const realMatches = Element.prototype.matches;
    vi.spyOn(Element.prototype, 'matches').mockImplementation(function (this: Element, selector: string) {
      if (selector === ':popover-open' || selector === ':modal') return false;
      return realMatches.call(this, selector);
    });
  });

  async function realPageHeader() {
    const mod = await vi.importActual<typeof import('./page-header')>('./page-header');
    return mod.PageHeader as unknown as (props: Record<string, unknown>) => JSX.Element;
  }

  // Radix opens the menu on a primary-button pointerdown. jsdom has no PointerEvent, so a MouseEvent of that
  // type carries `button`. The open menu is modal (the rest of the page is aria-hidden), so it is found by
  // its role attribute rather than a role query.
  async function openExportMenu(): Promise<HTMLElement> {
    const trigger = screen.getByRole('button', { name: /export/i });
    await act(async () => {
      fireEvent(trigger, new MouseEvent('pointerdown', { bubbles: true, cancelable: true, button: 0, ctrlKey: false }));
    });
    const menu = document.querySelector<HTMLElement>('[role="menu"]');
    expect(menu).not.toBeNull();
    return menu!;
  }

  it('opens the menu on the trigger, with the export actions, when there is no note (control)', async () => {
    const PageHeader = await realPageHeader();
    render(<PageHeader title="Deck" onExportPPTX={() => {}} onExportPDF={() => {}} />);
    const menu = await openExportMenu();
    expect(within(menu).getByText('Download PPTX')).toBeInTheDocument();
    expect(within(menu).getByText('Download PDF')).toBeInTheDocument();
  });

  it('shows exactly the two lines as plain items, and no export action', async () => {
    const PageHeader = await realPageHeader();
    const onPresent = vi.fn();
    render(<PageHeader title="Deck" exportNote={EXPORT_LINES} onPresent={onPresent} />);
    const menu = await openExportMenu();

    expect(within(menu).getByText(EXPORT_LINES[0])).toBeInTheDocument();
    expect(within(menu).getByText(EXPORT_LINES[1])).toBeInTheDocument();
    // Exactly those lines: the menu's whole text is the two lines and nothing else.
    expect((menu.textContent ?? '').replace(/\s+/g, '')).toBe(EXPORT_LINES.join('').replace(/\s+/g, ''));
    for (const action of ['Download PPTX', 'Download PDF', 'Save as HTML', 'Export to Google Slides']) {
      expect(within(menu).queryByText(action)).toBeNull();
    }
    // Plain, non-action items: no enabled menu item.
    const enabled = Array.from(menu.querySelectorAll('[role="menuitem"]')).filter(
      (el) => !el.hasAttribute('data-disabled') && el.getAttribute('aria-disabled') !== 'true',
    );
    expect(enabled).toHaveLength(0);
  });

  it('the note replaces export actions even if a callback slips through', async () => {
    const PageHeader = await realPageHeader();
    // Every one of the four callbacks slips through: the note still replaces all four actions.
    render(
      <PageHeader
        title="Deck"
        exportNote={EXPORT_LINES}
        onExportPPTX={vi.fn()}
        onExportPDF={vi.fn()}
        onExportHTML={vi.fn()}
        onExportGoogleSlides={vi.fn()}
      />,
    );
    const menu = await openExportMenu();
    for (const action of ['Download PPTX', 'Download PDF', 'Save as HTML', 'Export to Google Slides']) {
      expect(within(menu).queryByText(action)).toBeNull();
    }
    expect((menu.textContent ?? '').replace(/\s+/g, '')).toBe(EXPORT_LINES.join('').replace(/\s+/g, ''));
    expect(menu.querySelectorAll('[role="menuitem"]')).toHaveLength(0);
  });

  it('shows no Export menu in view-only mode', async () => {
    const PageHeader = await realPageHeader();
    render(<PageHeader title="Deck" exportNote={EXPORT_LINES} viewOnly />);
    expect(screen.queryByRole('button', { name: /export/i })).toBeNull();
  });
});
