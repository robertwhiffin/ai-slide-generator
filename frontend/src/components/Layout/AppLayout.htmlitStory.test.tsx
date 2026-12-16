/**
 * Task 6: the Story view inside AppLayout, and `refreshHtmlitBlock`.
 *
 * Contract (task-6-brief.md; task-6-constraints.md "AppLayout", Correction 14):
 *   - On an html-it deck the second pane holds the Story view, with `readOnly={isReadOnly || isGenerating}` and
 *     `onSaved={refreshHtmlitBlock}`.
 *   - `refreshHtmlitBlock` re-reads the WHOLE block with `api.getSlides(sessionId)` and sets it, so a Story save
 *     that changes the title brings the new title, version and topics into the deck bar, and the frame reloads the
 *     rebuilt deck (its src carries the new version).
 *   - On a failed re-read it keeps the current block (the frame and the deck bar stay), shows the error toast
 *     "Could not reload the deck.", and never rejects.
 *   - While a chat turn runs (isGenerating), the Story pane has no Edit; an edit already open keeps its typed
 *     text with Save disabled until the turn ends. Someone else holding the editing lock (isReadOnly) means no Edit.
 *
 * Arrange copied from AppLayout.htmlitSpec.test.tsx (the REAL AppLayout, providers and router; the api module
 * mocked at the network functions only; leaf UI stubbed). Neither `refreshHtmlitBlock` nor `onSaved` is mocked:
 * the only thing that changes the deck bar after a save is what `api.getSlides` answers.
 *
 * SABOTAGE (for the reviewer):
 *   - onSaved wired to a no-op, or to handleHtmlitLineVersion            -> "brings the new title" RED.
 *   - refreshHtmlitBlock setting the block to null on a failed read        -> "keeps the block" RED.
 *   - no toast on a failed read                                            -> "keeps the block" RED.
 *   - readOnly={isReadOnly} without isGenerating                           -> the turn tests RED.
 *   - readOnly={isGenerating} without isReadOnly                           -> "someone else holds the lock" RED.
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
  topics?: { id: string; label: string }[];
};

const OLD_TITLE = 'Readmissions: from a spike to a plan';
const NEW_TITLE = 'Readmissions: a plan in one morning';

function block(version: number, title: string, topics?: HtmlitBlock['topics']): HtmlitBlock {
  return { version, title, mode: 'demo', updated_at: '2026-12-07T10:00:00Z', kit_version: '0.5.3', ...(topics ? { topics } : {}) };
}

const h = vi.hoisted(() => ({
  apiSessionId: null as string | null,
  /** Per session: what the slides read answers. `htmlitFails` makes the read reject. */
  slides: {} as Record<string, { deck: unknown; htmlit: unknown; htmlitFails?: boolean }>,
  /** What the story read answers. */
  story: null as unknown as { story: Record<string, unknown>; version: number },
  /** Run when a story save arrives (the "server"): returns the answer and may move the slides read on. */
  onSave: null as unknown as (sessionId: string, story: Record<string, unknown>, expected?: number) => { version: number },
  contributors: [] as Array<Record<string, unknown>>,
  lockAcquired: true,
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
      getHtmlitStory: fn(async () => structuredClone(h.story)),
      saveHtmlitStory: fn(async (id: string, story: Record<string, unknown>, expected?: number) =>
        h.onSave(id, story, expected)),
      getCollaborationHistory: fn(async () => ({ mixed_release_warning: false, has_legacy_evidence: false, groups: [] })),
      listVersions: fn(async () => ({ versions: [], current_version: 1 })),
      createSession: fn(async ({ sessionId }: { sessionId?: string }) => ({
        session_id: sessionId ?? 'created', graph_version: 1, active_graph_version: 1, is_older_than_active: false,
      })),
      acquireEditingLock: fn(async () => (h.lockAcquired
        ? { acquired: true, locked_by: null }
        : { acquired: false, locked_by: 'Someone Else' })),
      releaseEditingLock: fn(async () => undefined),
      heartbeatEditingLock: fn(async () => undefined),
      getEditingLockStatus: fn(async () => (h.lockAcquired
        ? { locked: false, locked_by: null }
        : { locked: true, locked_by: 'Someone Else', locked_by_email: 'someone@example.com' })),
      verifySlide: fn(async () => ({})),
      syncVersionVerification: fn(async () => undefined),
      checkGoogleSlidesAuth: fn(async () => ({ authorized: true, has_credentials: true })),
    },
  };
});
vi.mock('../../services/domWalker', () => ({ extractSlideRecordsForExport: vi.fn(async () => []) }));
vi.mock('../../api/config', () => ({
  configApi: { listDeckContributors: vi.fn(async () => ({ contributors: h.contributors })) },
}));

vi.mock('./page-header', () => ({ PageHeader: () => <header /> }));

// The chat panel drives the real GenerationContext (a turn starts and ends).
vi.mock('../ChatPanel/ChatPanel', async () => {
  const { useGeneration } = await import('../../contexts/GenerationContext');
  return {
    ChatPanel: () => {
      const { setIsGenerating } = useGeneration();
      return (
        <div data-testid="chat-panel-stub">
          <button type="button" data-testid="turn-start" onClick={() => setIsGenerating(true)}>start</button>
          <button type="button" data-testid="turn-end" onClick={() => setIsGenerating(false)}>end</button>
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
import { api } from '../../services/api';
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

/** A story as the story read answers it (a slice of the html-it demo story). */
function storyOf(title: string): Record<string, unknown> {
  return {
    title,
    audience: 'Health system leaders: Chief Medical Officer, quality, and clinical operations',
    decision: 'Which discharged patients need outreach now to prevent a readmission?',
    story: {
      company: 'Meridian Regional Health, a 450-bed regional hospital system (fictional)',
      journey: ['The dashboard shows the spike is concentrated in cardiology.'],
    },
    acts: [{ name: 'Something is wrong', surface: 'AI/BI dashboard', minutes: 2 }],
    deck: { title_lead: 'From a readmission spike', title_accent: 'to a plan' },
  };
}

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

function storyView(): HTMLElement {
  return within(screen.getByTestId('spec-view-pane')).getByTestId('htmlit-story-view');
}

async function click(el: HTMLElement) {
  await act(async () => { fireEvent.click(el); });
  await settle();
}

async function openStory() {
  await click(screen.getByTestId('view-toggle-story'));
  await waitFor(() => expect(within(storyView()).getByRole('heading', { level: 3, name: 'The deck' })).toBeTruthy());
}

async function editTitle(value: string) {
  await click(within(storyView()).getByRole('button', { name: 'Edit' }));
  await act(async () => {
    fireEvent.change(within(storyView()).getByLabelText('Title', { selector: 'textarea' }), { target: { value } });
  });
}

function errorToasts(): HTMLElement[] {
  return screen.queryAllByTestId('toast').filter((t) => t.classList.contains('bg-red-600'));
}

beforeEach(() => {
  vi.stubGlobal('localStorage', new MemoryStorage());
  vi.spyOn(console, 'error').mockImplementation(() => {});
  vi.spyOn(window, 'open').mockImplementation(() => null);
  h.apiSessionId = null;
  h.slides = { 'sess-a': { deck: null, htmlit: block(1, OLD_TITLE) } };
  h.story = { story: storyOf(OLD_TITLE), version: 1 };
  h.contributors = [];
  h.lockAcquired = true;
  // The server: a save writes the story, rebuilds the deck (new version, title from the story, its topics), and the
  // slides read answers the rebuilt block from then on.
  h.onSave = (id, story) => {
    const title = String(story.title);
    h.slides[id] = {
      deck: null,
      htmlit: block(2, title, [
        { id: 'big-picture', label: 'The big picture' },
        { id: 'one-decision', label: 'One decision' },
      ]),
    };
    h.story = { story: structuredClone(story), version: 2 };
    return { version: 2 };
  };
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe('a Story save that changes the title', () => {
  it('brings the new title, version and topics from the slides read into the deck bar, and reloads the frame', async () => {
    await mountOn();
    expect(within(deckBar()).getByText(OLD_TITLE)).toBeTruthy();
    expect(deckFrame()?.getAttribute('src')).toContain('?v=1');
    expect(screen.queryByTestId('htmlit-topic-ribbon')).toBeNull();

    await openStory();
    await editTitle(NEW_TITLE);
    const readsBefore = vi.mocked(api.getSlides).mock.calls.length;
    await click(within(storyView()).getByRole('button', { name: 'Save' }));
    await settle();

    expect(vi.mocked(api.saveHtmlitStory)).toHaveBeenCalledTimes(1);
    expect(vi.mocked(api.saveHtmlitStory).mock.calls[0][0]).toBe('sess-a');
    expect(vi.mocked(api.saveHtmlitStory).mock.calls[0][2]).toBe(1);
    expect(vi.mocked(api.getSlides).mock.calls.length).toBeGreaterThan(readsBefore);
    expect(vi.mocked(api.getSlides)).toHaveBeenLastCalledWith('sess-a');

    // The deck bar and the frame follow the slides read.
    await waitFor(() => expect(within(deckBar()).getByText(NEW_TITLE)).toBeTruthy());
    expect(within(deckBar()).queryByText(OLD_TITLE)).toBeNull();
    expect(within(deckBar()).getByText('Version 2')).toBeTruthy();
    const frame = deckFrame();
    expect(frame).not.toBeNull();
    expect(frame!.getAttribute('src')).toContain('?v=2');
    expect(frame!.getAttribute('src')).not.toContain('?v=1');
    expect(frame!.getAttribute('title')).toBe(NEW_TITLE);
    const ribbon = screen.getByTestId('htmlit-topic-ribbon');
    expect(within(ribbon).getByTitle('The big picture')).toBeTruthy();
    expect(within(ribbon).getByTitle('One decision')).toBeTruthy();

    // The Story view says Saved, shows the saved title, and no error toast appeared.
    expect(within(storyView()).getByText('Saved')).toBeTruthy();
    expect(within(storyView()).queryAllByRole('textbox')).toHaveLength(0);
    expect(errorToasts()).toHaveLength(0);
  });

  it('when the re-read fails, keeps the deck as it was and says "Could not reload the deck."', async () => {
    await mountOn();
    await openStory();
    await editTitle(NEW_TITLE);
    // The save succeeds, but the slides read that follows fails.
    h.onSave = (id) => {
      h.slides[id] = { deck: null, htmlit: block(2, NEW_TITLE), htmlitFails: true };
      return { version: 2 };
    };
    const readsBefore = vi.mocked(api.getSlides).mock.calls.length;
    await click(within(storyView()).getByRole('button', { name: 'Save' }));
    await settle();

    expect(vi.mocked(api.getSlides).mock.calls.length).toBeGreaterThan(readsBefore);
    await waitFor(() => {
      const toasts = errorToasts();
      expect(toasts).toHaveLength(1);
      expect(toasts[0].textContent).toContain('Could not reload the deck.');
    });
    // The html-it deck is still there: the frame, the deck bar and its title, and the Story toggle.
    expect(deckFrame()).not.toBeNull();
    expect(within(deckBar()).getByText(OLD_TITLE)).toBeTruthy();
    expect(screen.getByTestId('view-toggle-story')).toBeTruthy();
    expect(screen.queryByTestId('viewer-stub')).toBeNull();
    // The save itself went through, so the view says Saved.
    expect(within(storyView()).getByText('Saved')).toBeTruthy();
  });
});

describe('while a chat turn runs', () => {
  it('the Story pane has no Edit, and Edit comes back when the turn ends', async () => {
    await mountOn();
    await openStory();
    expect(within(storyView()).getByRole('button', { name: 'Edit' })).toBeTruthy();
    await click(screen.getByTestId('turn-start'));
    expect(within(storyView()).queryByRole('button', { name: 'Edit' })).toBeNull();
    await click(screen.getByTestId('turn-end'));
    await settle();
    expect(within(storyView()).getByRole('button', { name: 'Edit' })).toBeTruthy();
  });

  it('an open edit keeps its typed text with Save disabled until the turn ends', async () => {
    await mountOn();
    await openStory();
    await editTitle(NEW_TITLE);
    const save = () => within(storyView()).getByRole('button', { name: 'Save' });
    const title = () => within(storyView()).getByLabelText('Title', { selector: 'textarea' }) as HTMLTextAreaElement;
    expect(save()).toBeEnabled();
    await click(screen.getByTestId('turn-start'));
    expect(title().value).toBe(NEW_TITLE);
    expect(title().readOnly).toBe(true);
    expect(save()).toBeDisabled();
    await click(screen.getByTestId('turn-end'));
    await settle();
    expect(title().value).toBe(NEW_TITLE);
    expect(save()).toBeEnabled();
    expect(vi.mocked(api.saveHtmlitStory)).not.toHaveBeenCalled();
  });
});

describe('someone else holds the editing lock', () => {
  it('the Story pane shows the story with no Edit', async () => {
    h.contributors = [{ identity_name: 'someone@example.com', permission_level: 'CAN_EDIT' }];
    h.lockAcquired = false;
    await mountOn();
    await openStory();
    expect(within(storyView()).getByText(OLD_TITLE)).toBeTruthy();
    expect(within(storyView()).queryByRole('button', { name: 'Edit' })).toBeNull();
  });
});
