/**
 * Task 17b (phase 1): the Builds level select inside AppLayout. A saved level re-reads the whole html-it block, and
 * the reloaded frame goes back to the topic that was on screen.
 *
 * Contract (task-17b-constraints.md S6, S7, S8 "one AppLayout test"):
 *   - A change saves `api.saveHtmlitBuildsLevel(sessionId, level, blockVersion)`; after it answers, the frame calls
 *     `onBlockChanged` (AppLayout's `refreshHtmlitBlock`), which re-reads the block with `api.getSlides(sessionId)`.
 *   - That read brings `builds_level` and `version` together: the select shows the new level and the frame reloads at
 *     the new version (`?v=2&builds=off`).
 *   - The new frame, on its first `htmlit:host-state`, is sent `{type:'htmlit:host-cmd', cmd:'goto', id}` once, for the
 *     topic the old frame reported on screen (`htmlit:host-where`) at the change.
 *
 * Arrange copied from AppLayout.htmlitLook.test.tsx (the REAL AppLayout, providers and router; the api module mocked
 * at the network functions only; leaf UI stubbed). Neither `refreshHtmlitBlock`, `onBlockChanged` nor `onVersion` is
 * mocked: the only thing that changes the deck after the save is what `api.getSlides` answers.
 *
 * SABOTAGE (for the reviewer):
 *   - onBlockChanged not called after a builds save                   -> "re-reads the block" RED (no second read, v=1).
 *   - the saved version added to the frame's own versions              -> the frame src stays v=1, RED.
 *   - no goto, a goto to the old frame, or two                         -> the goto checks RED.
 */
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { ReactNode } from 'react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';

type Level = 'medium' | 'on' | 'off';
type HtmlitBlock = {
  version: number;
  title?: string | null;
  mode?: string;
  updated_at?: string | null;
  kit_version?: string;
  look?: { design_system_id: number; name: string } | null;
  builds_level?: Level;
};

const TITLE = 'Readmissions: from a spike to a plan';

function block(version: number, buildsLevel: Level): HtmlitBlock {
  return {
    version, title: TITLE, mode: 'demo', updated_at: '2026-12-07T10:00:00Z', kit_version: '0.5.3', look: null,
    builds_level: buildsLevel,
  };
}

const h = vi.hoisted(() => ({
  apiSessionId: null as string | null,
  /** Per session: what the slides read answers. */
  slides: {} as Record<string, { deck: unknown; htmlit: unknown }>,
  /** The builds-level save's answer, resolved by the test. */
  saveAnswer: null as unknown as Promise<{ builds_level: string; version: number }>,
  /** Every network call in order, to prove the re-read came after the save answered. */
  log: [] as string[],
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
        const s = h.slides[id] ?? { deck: null, htmlit: null };
        return { session_id: id, slide_deck: s.deck, htmlit: structuredClone(s.htmlit) };
      }),
      saveHtmlitBuildsLevel: fn(async () => {
        h.log.push('saveHtmlitBuildsLevel:start');
        const answer = await h.saveAnswer;
        h.log.push('saveHtmlitBuildsLevel:answered');
        return answer;
      }),
      saveHtmlitLook: fn(async () => {
        throw new Error('the look was saved');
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
    listDesignSystems: vi.fn(async () => ({ design_systems: [], total: 0 })),
  },
}));

vi.mock('./page-header', () => ({ PageHeader: () => <header /> }));
vi.mock('../ChatPanel/ChatPanel', () => ({ ChatPanel: () => <div data-testid="chat-panel-stub" /> }));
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

function buildsSelect(): HTMLSelectElement {
  const el = within(deckBar()).getByRole('combobox', { name: 'Builds' });
  expect(el.tagName).toBe('SELECT');
  return el as HTMLSelectElement;
}

function selectedText(select = buildsSelect()): string {
  return (select.options[select.selectedIndex]?.textContent ?? '').trim();
}

function fromDeck(source: MessageEventSource | null, data: Record<string, unknown>) {
  act(() => {
    window.dispatchEvent(new MessageEvent('message', { source, data }));
  });
}

function hostState(frame: HTMLIFrameElement) {
  fromDeck(frame.contentWindow, {
    type: 'htmlit:host-state', version: 1, theme: 'warm', notes: false, edit: false, present: false, builds: false,
  });
}

function errorToasts(): HTMLElement[] {
  return screen.queryAllByTestId('toast').filter((t) => t.classList.contains('bg-red-600'));
}

let resolveSave!: (answer: { builds_level: string; version: number }) => void;

beforeEach(() => {
  vi.stubGlobal('localStorage', new MemoryStorage());
  vi.spyOn(console, 'error').mockImplementation(() => {});
  vi.spyOn(window, 'open').mockImplementation(() => null);
  h.apiSessionId = null;
  h.log = [];
  h.slides = { 'sess-a': { deck: null, htmlit: block(1, 'medium') } };
  h.saveAnswer = new Promise((resolve) => { resolveSave = resolve; });
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe('choosing a builds level on an html-it deck', () => {
  it('saves it with the block version, re-reads the block, reloads the frame and sends it back to the topic', async () => {
    await mountOn();
    expect(within(deckBar()).getByText('Version 1')).toBeTruthy();
    const old = deckFrame();
    expect(old).not.toBeNull();
    expect(old!.getAttribute('src')).toBe(`${htmlitFileUrl('sess-a', 'deck.html')}?v=1&builds=off`);
    expect(buildsSelect().value).toBe('medium');
    expect(selectedText()).toBe('Medium');

    // The deck on screen reports where it is.
    const oldPost = vi.spyOn(old!.contentWindow!, 'postMessage');
    hostState(old!);
    fromDeck(old!.contentWindow, {
      type: 'htmlit:host-where', version: 1, slideId: 'story', title: 'The story', build: 'settled',
      sayId: 'story/settled', say: '', notesId: 'story/notes', notes: '',
    });

    const readsBefore = vi.mocked(api.getSlides).mock.calls.length;
    await act(async () => {
      fireEvent.change(buildsSelect(), { target: { value: 'on' } });
    });
    await settle();

    // In flight: the block's version was sent, and the block is not yet re-read.
    const save = vi.mocked((api as unknown as { saveHtmlitBuildsLevel: (...a: unknown[]) => unknown }).saveHtmlitBuildsLevel);
    expect(save).toHaveBeenCalledTimes(1);
    expect(save.mock.calls[0]).toEqual(['sess-a', 'on', 1]);
    expect(vi.mocked(api.getSlides).mock.calls.length).toBe(readsBefore);

    // The server stores the level: the slides read now answers it with a new version.
    h.slides['sess-a'] = { deck: null, htmlit: block(2, 'on') };
    await act(async () => {
      resolveSave({ builds_level: 'on', version: 2 });
    });
    await settle();
    await settle();

    expect(vi.mocked(api.getSlides).mock.calls.length).toBe(readsBefore + 1);
    expect(vi.mocked(api.getSlides)).toHaveBeenLastCalledWith('sess-a');
    const answered = h.log.indexOf('saveHtmlitBuildsLevel:answered');
    expect(answered).toBeGreaterThan(-1);
    expect(h.log.lastIndexOf('getSlides')).toBeGreaterThan(answered);

    await waitFor(() => expect(within(deckBar()).getByText('Version 2')).toBeTruthy());
    expect(buildsSelect().value).toBe('on');
    expect(selectedText()).toBe('On');
    const next = deckFrame();
    expect(next).not.toBeNull();
    expect(next).not.toBe(old);
    expect(next!.getAttribute('src')).toBe(`${htmlitFileUrl('sess-a', 'deck.html')}?v=2&builds=off`);

    // The new frame's first report brings exactly one goto for the topic that was on screen.
    const post = vi.spyOn(next!.contentWindow!, 'postMessage');
    hostState(next!);
    hostState(next!);
    const gotos = post.mock.calls.filter((c) => (c[0] as { cmd?: string })?.cmd === 'goto');
    expect(gotos).toEqual([[{ type: 'htmlit:host-cmd', cmd: 'goto', id: 'story' }, '*']]);
    expect(oldPost.mock.calls.filter((c) => (c[0] as { cmd?: string })?.cmd === 'goto')).toEqual([]);
    expect(oldPost.mock.calls.filter((c) => (c[0] as { cmd?: string })?.cmd === 'builds')).toEqual([]);
    expect(vi.mocked(api.saveHtmlitLook)).not.toHaveBeenCalled();
    expect(errorToasts()).toHaveLength(0);
  });
});
