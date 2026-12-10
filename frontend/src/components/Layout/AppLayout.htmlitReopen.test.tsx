/**
 * Task 15 rework: reopening an html-it deck (a reload, its `/sessions/<id>/edit` link, the deck list).
 *
 * The defect (tellr_conversation/proto_run_default/LOCAL_TEST_FINDINGS.md): an html-it deck's deck row has no
 * deck_json and no slide rows, so the slides read's `slide_deck` has NO `slides` key. On a reopen
 * `switchSession` dropped the read's `htmlit` block, AppLayout put the slides-less deck in state with
 * `htmlit == null`, and `slideDeck.slides.length` (AppLayout.tsx `deckHasSlides`, then SlideViewer) threw
 * `TypeError: Cannot read properties of undefined (reading 'length')`. The page went blank.
 *
 * Contract (Task 15 rework binding rulings):
 *   R-b  `switchSession`'s restore result carries the slides read's `htmlit` block, and
 *        `loadSessionFromServer` sets AppLayout's `htmlit` from it in the same commit as the deck. So the
 *        frame shows from the first render after the restore, before AppLayout's own re-read lands.
 *   R-c  AppLayout's deck funnel (`setSlideDeckGated`: the restore, the chat refetch, the viewer reloads)
 *        keeps `slides` a list: a missing `slides` becomes `[]`. One normalisation at the funnel.
 *
 * Discriminating R-b from "the later re-read happens to land": the slides read for the reopened session
 * answers the restore (the FIRST read of that id: AppLayout's re-read effect cannot ask for the id before
 * `switchSession` commits it) and leaves every later read of it pending until the test releases it. So
 * while the re-read is pending, only the restore's block can show the frame.
 *
 * The `deckHasSlides` read (AppLayout.tsx `<AgentConfigBar deckHasSlides={...}>`) is on the executed path:
 * AppLayout computes the prop itself; the bar stub records what it receives.
 *
 * Arrange copied from AppLayout.htmlit.test.tsx and AppLayout.agentConfigBar.test.tsx: the REAL AppLayout
 * inside the REAL SessionProvider (so the real `switchSession` restores), GenerationProvider and
 * ToastProvider; the api module mocked (the rest spread from the real module, so the real `htmlitFileUrl`
 * comes through, and the real HtmlitDeckFrame renders); leaf UI stubbed. SlideViewer, PageHeader and
 * AgentConfigBar stubs record their props. The ChatPanel stub can hand AppLayout a refetched deck.
 *
 * SABOTAGE (for the reviewer):
 *   - switchSession still drops `result.htmlit`                    -> the reopen cases RED (SlideViewer, no frame).
 *   - loadSessionFromServer ignores the restore's `htmlit`          -> the same.
 *   - htmlit set from the restore in a later commit than the deck  -> "never offers slide exports" RED.
 *   - optional chaining at the readers instead of the funnel        -> the R-c cases RED (SlideViewer gets a
 *                                                                     deck whose `slides` is not a list).
 *   - normalise the restore only, not the funnel                    -> "a refetched deck" RED.
 */
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { ReactNode } from 'react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';

/** The slides read's `slide_deck` for an html-it deck: the third path's exact key set (no `slides`). */
const SLIDELESS_DECK = {
  title: 'Churn story',
  scripts_content: null,
  slide_count: 9,
  created_by: 'owner@example.com',
  created_at: '2026-12-07T10:00:00Z',
  modified_by: 'owner@example.com',
  modified_at: '2026-12-07T10:00:00Z',
  version: 1,
  deck_spec: null,
  findings: [],
};

type HtmlitBlock = { version: number; title?: string | null; mode?: string; updated_at?: string | null; kit_version?: string };

function block(version: number): HtmlitBlock {
  return { version, title: 'Churn story', mode: 'demo', updated_at: '2026-12-07T10:00:00Z', kit_version: '0.5.3' };
}

type SlidesAnswer = { deck: unknown; htmlit: unknown };
type Pending = { id: string; release: (answer: SlidesAnswer) => void };

const h = vi.hoisted(() => ({
  apiSessionId: null as string | null,
  /** Per session: what the slides read answers. */
  slides: {} as Record<string, { deck: unknown; htmlit: unknown }>,
  /** Ids whose reads after the first stay pending until the test releases them. */
  holdLaterReads: new Set<string>(),
  readsById: {} as Record<string, number>,
  pending: [] as Array<{ id: string; release: (answer: { deck: unknown; htmlit: unknown }) => void }>,
  headerProps: [] as Array<Record<string, unknown>>,
  exportHtmlitPPTX: null as unknown as import('vitest').Mock,
  exportPPTX: null as unknown as import('vitest').Mock,
  exportPDF: null as unknown as import('vitest').Mock,
  saveAsHTML: null as unknown as import('vitest').Mock,
  barProps: [] as Array<Record<string, unknown>>,
  viewerProps: [] as Array<Record<string, unknown>>,
  refetchDeck: null as unknown,
  /** The reopened session's getSession waits on this gate (see `reopen`). */
  openGate: null as null | (() => void),
  gate: Promise.resolve() as Promise<void>,
}));

vi.mock('../../services/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../services/api')>();
  const fn = vi.fn;
  return {
    ...actual,
    api: {
      getCurrentSessionId: () => h.apiSessionId,
      setCurrentSessionId: (id: string | null) => { h.apiSessionId = id; },
      getSession: fn(async (id: string) => (await h.gate, {
        session_id: id, title: 'Churn story', messages: [], my_permission: 'CAN_EDIT',
        has_slide_deck: true, experiment_url: null,
        graph_version: 1, active_graph_version: 1, is_older_than_active: false, deck_mode: 'agent',
      })),
      getSlides: fn((id: string) => {
        const n = (h.readsById[id] = (h.readsById[id] ?? 0) + 1);
        if (n > 1 && h.holdLaterReads.has(id)) {
          return new Promise((resolve) => {
            h.pending.push({
              id,
              release: (answer) => resolve({ session_id: id, slide_deck: answer.deck, htmlit: answer.htmlit }),
            });
          });
        }
        const s = h.slides[id] ?? { deck: null, htmlit: null };
        return Promise.resolve({ session_id: id, slide_deck: s.deck, htmlit: s.htmlit });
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

// The page header records every prop set it is rendered with.
vi.mock('./page-header', () => ({
  PageHeader: (props: Record<string, unknown>) => { h.headerProps.push(props); return <header />; },
}));

// The chat panel can hand AppLayout a refetched deck through its real `onDeckRefetched` (the funnel).
vi.mock('../ChatPanel/ChatPanel', () => ({
  ChatPanel: (props: { onDeckRefetched?: (deck: unknown) => void }) => (
    <div data-testid="chat-panel-stub">
      <button type="button" data-testid="refetch" onClick={() => props.onDeckRefetched?.(h.refetchDeck)}>
        refetch
      </button>
    </div>
  ),
}));

// SlideViewer records every prop set it is rendered with. It reads `slideDeck.slides` the way the real
// viewer does (SlideViewer.tsx reads `slideDeck.slides.length`), so a slides-less deck still throws here.
vi.mock('../SlideViewer/SlideViewer', async () => {
  const React = await import('react');
  return {
    SlideViewer: React.forwardRef((props: Record<string, unknown>, ref: React.Ref<unknown>) => {
      h.viewerProps.push(props);
      React.useImperativeHandle(ref, () => ({ openPresentationMode: () => {}, getStageSlide: () => undefined }));
      const deck = props.slideDeck as { slides: unknown[] } | null;
      return <div data-testid="viewer-stub" data-slide-count={deck ? deck.slides.length : -1} />;
    }),
  };
});

// The bar records every prop set it is rendered with (`deckHasSlides` is computed by AppLayout).
vi.mock('../AgentConfigBar/AgentConfigBar', () => ({
  AgentConfigBar: (props: Record<string, unknown>) => { h.barProps.push(props); return null; },
}));

// Leaf UI AppLayout hosts: inert.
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

/** Every error a render reported: React's console.error report, and anything that reached window. */
let reported: unknown[] = [];
const onWindowError = (e: ErrorEvent) => { reported.push(e.error ?? e.message); e.preventDefault(); };

function lengthTypeErrors(): string[] {
  return reported
    .map((r) => (r instanceof Error ? `${r.name}: ${r.message}` : String(r)))
    .filter((s) => /reading 'length'|Cannot read properties of undefined/.test(s));
}

/**
 * Mount AppLayout on `/sessions/<id>/edit`. A render that throws is recorded, not rethrown.
 *
 * Order, as in a browser: AppLayout mounts on the provider's fresh local session id and its re-read effect
 * reads that id (no deck, no block) and settles first; only then does the restore's getSession answer. In
 * jsdom every mocked read resolves in microtasks inside one `act`, so without the gate that first read's
 * stale `null` could land after the restore in the same batch, before React runs the effect's cleanup;
 * in a browser React re-renders on the new session id long before a network read returns.
 */
async function reopen(sessionId = 'sess-a') {
  h.gate = new Promise<void>((resolve) => { h.openGate = resolve; });
  try {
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
    await act(async () => { h.openGate?.(); });
    await settle();
    await settle();
  } catch (err) {
    reported.push(err);
  }
}

/** AppLayout is still on screen and no render threw the defect's TypeError. */
function expectAlive() {
  expect(lengthTypeErrors()).toEqual([]);
  expect(screen.queryByTestId('slide-viewer-pane'), 'AppLayout went blank').not.toBeNull();
}

function pane(): HTMLElement {
  const el = screen.queryByTestId('slide-viewer-pane');
  expect(el, `AppLayout went blank; errors: ${lengthTypeErrors().join(' | ')}`).not.toBeNull();
  return el!;
}

function deckFrame(): HTMLIFrameElement | null {
  return pane().querySelector('iframe[data-testid="htmlit-deck-frame"]');
}

function lastBar(): Record<string, unknown> {
  expect(h.barProps.length, 'AgentConfigBar was never rendered').toBeGreaterThan(0);
  return h.barProps[h.barProps.length - 1];
}

/** The decks SlideViewer was handed that were real decks (not the empty pre-restore null). */
function viewerDecks(): Array<Record<string, unknown>> {
  return h.viewerProps
    .map((p) => p.slideDeck as Record<string, unknown> | null)
    .filter((d): d is Record<string, unknown> => d != null);
}

async function releasePending(answer: SlidesAnswer) {
  const waiting: Pending[] = h.pending.splice(0);
  await act(async () => { waiting.forEach((p) => p.release(answer)); });
  await settle();
}

beforeEach(() => {
  vi.stubGlobal('localStorage', new MemoryStorage());
  reported = [];
  vi.spyOn(console, 'error').mockImplementation((...args: unknown[]) => {
    for (const a of args) if (a instanceof Error) reported.push(a);
    const text = args.map(String).join(' ');
    if (/Cannot read properties of undefined/.test(text)) reported.push(text);
  });
  window.addEventListener('error', onWindowError);
  vi.spyOn(window, 'open').mockImplementation(() => null);
  h.apiSessionId = null;
  h.exportHtmlitPPTX = vi.fn(async () => {});
  h.exportPPTX = vi.fn(async () => {});
  h.exportPDF = vi.fn(async () => {});
  h.saveAsHTML = vi.fn();
  h.slides = {};
  h.holdLaterReads = new Set();
  h.readsById = {};
  h.pending = [];
  h.headerProps = [];
  h.barProps = [];
  h.viewerProps = [];
  h.refetchDeck = null;
});
afterEach(() => {
  window.removeEventListener('error', onWindowError);
  cleanup();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

// ---------------------------------------------------------------------------------------------------------
describe('reopening an html-it deck (slides-less deck row plus an htmlit block)', () => {
  beforeEach(() => {
    h.slides['sess-a'] = { deck: SLIDELESS_DECK, htmlit: block(1) };
    // AppLayout's own re-read of sess-a stays pending: only the restore's block can show the frame.
    h.holdLaterReads.add('sess-a');
  });

  it('renders without throwing', async () => {
    await reopen();
    expectAlive();
  });

  it("shows the html-it frame from the restore's own block, while AppLayout's re-read is still pending", async () => {
    await reopen();
    const frame = deckFrame();
    // The discrimination is live: AppLayout's re-read of sess-a was made and is still unanswered.
    expect(h.pending.filter((p) => p.id === 'sess-a').length, "AppLayout's re-read of sess-a is pending").toBeGreaterThan(0);
    expect(frame, 'no html-it frame after the restore').not.toBeNull();
    expect(frame!.getAttribute('src')).toBe(`${htmlitFileUrl('sess-a', 'deck.html')}?v=1&builds=off`);
    expect(screen.queryByTestId('viewer-stub')).toBeNull();
    expectAlive();
  });

  it('never hands SlideViewer the reopened deck, not even for one render', async () => {
    await reopen();
    expectAlive();
    expect(viewerDecks()).toEqual([]);
    expect(deckFrame()).not.toBeNull();
  });

  it('never offers the slide exports: the block lands in the same commit as the deck', async () => {
    await reopen();
    expectAlive();
    // A render with the deck in state and `htmlit` still null would pass PageHeader the Tellr slides exports. An
    // html-it deck offers all four exports too (one export, Tellr's), so press every export any render offered and
    // check each ran html-it's, and none the slides deck's.
    vi.stubGlobal('fetch', vi.fn(async () => new Response('<html>deck</html>', { status: 200 })));
    vi.stubGlobal('URL', Object.assign(Object.create(URL), { createObjectURL: () => 'blob:deck', revokeObjectURL: () => {} }));
    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {});
    const names = ['onExportPPTX', 'onExportPDF', 'onExportHTML', 'onExportGoogleSlides'];
    const offered = new Set(h.headerProps.flatMap((p) => names.map((n) => p[n]).filter((f) => typeof f === 'function')));
    expect(offered.size).toBeGreaterThanOrEqual(names.length);
    for (const run of offered) await act(async () => { await (run as () => Promise<void>)(); });
    expect(h.exportHtmlitPPTX).toHaveBeenCalledWith('Churn story');
    expect(api.exportHtmlitToGoogleSlides).toHaveBeenCalledWith('sess-a');
    expect(h.exportPPTX).not.toHaveBeenCalled();
    expect(h.exportPDF).not.toHaveBeenCalled();
    expect(h.saveAsHTML).not.toHaveBeenCalled();
    expect(api.exportToGoogleSlides).not.toHaveBeenCalled();
    expect(h.headerProps[h.headerProps.length - 1].exportNote).toBeUndefined();
    expectAlive();
  });

  it("tells the Agent Config bar it is an html-it deck with no slides (the deckHasSlides read runs)", async () => {
    await reopen();
    expectAlive();
    expect(lastBar().htmlitDeck).toBe(true);
    expect(lastBar().deckHasSlides).toBe(false);
  });

  it('keeps the frame when the re-read lands with the same block', async () => {
    await reopen();
    expect(deckFrame()).not.toBeNull();
    await releasePending({ deck: SLIDELESS_DECK, htmlit: block(1) });
    expect(deckFrame()!.getAttribute('src')).toBe(`${htmlitFileUrl('sess-a', 'deck.html')}?v=1&builds=off`);
    expect(screen.queryByTestId('viewer-stub')).toBeNull();
    expectAlive();
  });
});

// ---------------------------------------------------------------------------------------------------------
describe('a slides-less deck with NO htmlit block (a slides deck between its architecture turn and its first slide)', () => {
  beforeEach(() => {
    h.slides['sess-a'] = { deck: { ...SLIDELESS_DECK, title: 'Architecture only', slide_count: 0 }, htmlit: null };
  });

  it('renders without throwing, and SlideViewer gets the deck with an empty slides list', async () => {
    await reopen();
    expectAlive();
    expect(deckFrame()).toBeNull();
    const decks = viewerDecks();
    expect(decks.length, 'SlideViewer never got the restored deck').toBeGreaterThan(0);
    for (const deck of decks) expect(deck.slides).toEqual([]);
    expect(decks[decks.length - 1].title).toBe('Architecture only');
  });

  it('tells the Agent Config bar the deck has no slides and is not html-it', async () => {
    await reopen();
    expectAlive();
    expect(viewerDecks().length, 'SlideViewer never got the restored deck, so the bar saw no deck').toBeGreaterThan(0);
    expect(lastBar().htmlitDeck).toBe(false);
    expect(lastBar().deckHasSlides).toBe(false);
  });
});

// ---------------------------------------------------------------------------------------------------------
describe("the deck funnel keeps slides a list for every entry, not only the restore (R-c)", () => {
  it('a refetched deck with no slides key reaches SlideViewer with an empty slides list', async () => {
    // A slides deck that restores normally ...
    h.slides['sess-a'] = {
      deck: {
        ...SLIDELESS_DECK, title: 'Deck', slide_count: 1, css: '', external_scripts: [], scripts: '',
        slides: [{ index: 0, slide_id: 's1', html: '<div class="slide"><h1>One</h1></div>', scripts: '' }],
      },
      htmlit: null,
    };
    await reopen();
    expect(viewerDecks().at(-1)?.slides).toHaveLength(1);

    // ... then the chat refetches a deck from an older server or a partial response: no `slides` key.
    h.refetchDeck = { ...SLIDELESS_DECK, title: 'Refetched', version: 2 };
    try {
      await act(async () => { fireEvent.click(screen.getByTestId('refetch')); });
      await settle();
    } catch (err) {
      reported.push(err);
    }
    expectAlive();
    const last = viewerDecks().at(-1)!;
    expect(last.title).toBe('Refetched');
    expect(last.slides).toEqual([]);
    expect(lastBar().deckHasSlides).toBe(false);
  });
});
