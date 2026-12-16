/**
 * The Slides / Spec toggle on an html-it deck.
 *
 * An html-it deck never saves the architect's plan (`deck_spec_json`) by design, so the Spec view could only
 * ever say "No deck spec yet". When the slides read carries the `htmlit` block (the same signal AppLayout
 * passes to AgentConfigBar as `htmlitDeck`):
 *   - the Spec toggle is not rendered, and the Slides view stays shown;
 *   - the app tour's `tour:show-view` switch to 'spec' is a no-op;
 *   - a session that was on Spec and moves to an html-it deck shows the slides pane.
 * A Tellr slides deck (no `htmlit`) keeps Spec unchanged: the negative controls.
 *
 * Task 6 (Requirement 5, Robert's point 4): Story takes Spec's place on an html-it deck. There:
 *   - a Story toggle (`view-toggle-story`) shows, and still no Spec toggle;
 *   - clicking Story shows the second pane (`spec-view-pane`) holding the Story view, not SpecView, and hides
 *     the deck pane; Slides brings the deck back with the SAME frame element (hidden, never unmounted);
 *   - the tour's switch to 'spec' stays a no-op (Story is not pressed);
 *   - a slides deck shows Spec and no Story.
 * The api mock gains `getHtmlitStory` (the Story view reads the story on mount) and `saveHtmlitStory`.
 *
 * Arrange copied from AppLayout.htmlit.test.tsx (the REAL AppLayout, providers and router; the api module
 * mocked; leaf UI stubbed), with SpecView stubbed to a marker.
 *
 * SABOTAGE: render the Spec button unconditionally -> "no Spec toggle" RED; drop the htmlit guard in the tour
 * handler -> "tour switch is a no-op" RED; drop the reset when the deck becomes html-it -> "moves to" RED.
 * Task 6: no Story toggle -> "shows a Story toggle" RED; Story on a slides deck -> "Spec unchanged" RED; SpecView
 * kept in the second pane on an html-it deck -> "shows the story" RED; the deck pane conditionally rendered -> "same
 * frame" RED.
 */
import { act, cleanup, fireEvent, render, screen, within } from '@testing-library/react';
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

/** A small story, as the story read answers it. */
const STORY = {
  title: 'Churn story',
  audience: 'Retention leaders',
  decision: 'Which customers need a call this week?',
  story: { company: 'Acme Telecom (fictional)', journey: ['The churn rate rose.', 'Genie found the cause.'] },
  deck: { title_lead: 'From churn', title_accent: 'to a plan' },
};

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
      getHtmlitStory: fn(async () => ({ story: STORY, version: 1 })),
      saveHtmlitStory: fn(async () => ({ version: 2 })),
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
  cleanup();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});


function specPane() {
  return screen.getByTestId('spec-view-pane');
}

async function tourShow(view: 'slides' | 'spec') {
  await act(async () => {
    window.dispatchEvent(new CustomEvent('tour:show-view', { detail: { view } }));
  });
  await settle();
}

function expectSlidesShown() {
  expect(pane().className).not.toContain('hidden');
  expect(specPane().className).toContain('hidden');
}

function expectSpecShown() {
  expect(specPane().className).not.toContain('hidden');
  expect(pane().className).toContain('hidden');
}

describe('a slides deck (no htmlit block): Spec unchanged', () => {
  beforeEach(() => {
    h.slides['sess-a'] = { deck: DECK, htmlit: null };
  });

  it('shows the Spec toggle, and clicking it shows the spec', async () => {
    await mountOn();
    expect(screen.getByTestId('view-toggle-slides')).toBeTruthy();
    expect(screen.getByTestId('view-toggle-spec')).toBeTruthy();
    expect(screen.queryByTestId('view-toggle-story')).toBeNull();
    expectSlidesShown();
    await click('view-toggle-spec');
    expectSpecShown();
    expect(screen.getByTestId('spec-view-stub')).toBeTruthy();
    expect(screen.queryByTestId('htmlit-story-view')).toBeNull();
    await click('view-toggle-slides');
    expectSlidesShown();
  });

  it("the tour's switch to 'spec' shows the spec", async () => {
    await mountOn();
    await tourShow('spec');
    expectSpecShown();
    await tourShow('slides');
    expectSlidesShown();
  });
});

describe('an html-it deck: no Spec view', () => {
  beforeEach(() => {
    h.slides['sess-a'] = { deck: null, htmlit: block(1) };
  });

  it('renders no Spec toggle and keeps the Slides view', async () => {
    await mountOn();
    expect(deckFrame()).not.toBeNull();
    expect(screen.queryByTestId('view-toggle-spec')).toBeNull();
    const slides = screen.getByTestId('view-toggle-slides');
    expect(slides.getAttribute('aria-pressed')).toBe('true');
    expectSlidesShown();
  });

  it("the tour's switch to 'spec' is a no-op", async () => {
    await mountOn();
    await tourShow('spec');
    expectSlidesShown();
    expect(screen.queryByTestId('view-toggle-spec')).toBeNull();
    expect(screen.getByTestId('view-toggle-story').getAttribute('aria-pressed')).toBe('false');
    expect(screen.getByTestId('view-toggle-slides').getAttribute('aria-pressed')).toBe('true');
  });

  it('shows a Story toggle where Spec would be, and still no Spec toggle', async () => {
    await mountOn();
    expect(screen.queryByTestId('view-toggle-spec')).toBeNull();
    const story = screen.getByTestId('view-toggle-story');
    expect(story.textContent?.trim()).toBe('Story');
    expect(story.getAttribute('aria-pressed')).toBe('false');
    // After Slides, in the view controls.
    const controls = screen.getByTestId('main-view-controls');
    expect(controls.contains(story)).toBe(true);
    const slides = screen.getByTestId('view-toggle-slides');
    expect(slides.compareDocumentPosition(story) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it('clicking Story shows the story and hides the deck; Slides brings back the same frame', async () => {
    await mountOn();
    const frame = deckFrame();
    expect(frame).not.toBeNull();
    await click('view-toggle-story');
    expectSpecShown();
    expect(screen.getByTestId('view-toggle-story').getAttribute('aria-pressed')).toBe('true');
    expect(screen.getByTestId('view-toggle-slides').getAttribute('aria-pressed')).toBe('false');
    const storyView = within(specPane()).getByTestId('htmlit-story-view');
    expect(within(storyView).getByRole('heading', { level: 3, name: 'The deck' })).toBeTruthy();
    expect(within(storyView).getByText(STORY.decision)).toBeTruthy();
    expect(screen.queryByTestId('spec-view-stub')).toBeNull();
    // The deck pane is hidden, not unmounted: the frame is still in the document.
    expect(frame!.isConnected).toBe(true);

    await click('view-toggle-slides');
    expectSlidesShown();
    expect(deckFrame()).toBe(frame);
    expect(screen.getByTestId('view-toggle-slides').getAttribute('aria-pressed')).toBe('true');
    expect(screen.getByTestId('view-toggle-story').getAttribute('aria-pressed')).toBe('false');
  });

  it('the Story view stays mounted while the deck is shown', async () => {
    await mountOn();
    await click('view-toggle-story');
    const storyView = screen.getByTestId('htmlit-story-view');
    await click('view-toggle-slides');
    expectSlidesShown();
    expect(screen.getByTestId('htmlit-story-view')).toBe(storyView);
  });
});

describe('moving from a slides deck on Spec to an html-it deck', () => {
  it('shows the slides pane and no Spec toggle', async () => {
    h.slides['sess-a'] = { deck: DECK, htmlit: null };
    h.slides['sess-b'] = { deck: null, htmlit: block(1) };
    await mountOn();
    await click('view-toggle-spec');
    expectSpecShown();
    await click('go-sess-b');
    await settle();
    expect(screen.queryByTestId('view-toggle-spec')).toBeNull();
    expectSlidesShown();
    expect(screen.getByTestId('view-toggle-story').getAttribute('aria-pressed')).toBe('false');
  });
});
