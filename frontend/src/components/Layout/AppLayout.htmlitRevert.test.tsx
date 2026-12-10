/**
 * Final review I2: restoring a save point in the editor refreshes the html-it frame.
 *
 * The revert path (`handleRevertConfirm`) restores the save point, which can put back an html-it deck's
 * story under a NEW story version. The frame is keyed on that version (`HtmlitDeckFrame`), so after a
 * successful `api.restoreVersion` AppLayout re-reads the slides read and sets `htmlit` from it.
 *
 * Arrange copied from AppLayout.htmlit.test.tsx (the REAL AppLayout inside the real SessionProvider,
 * GenerationProvider and ToastProvider; the api module mocked; leaf UI stubbed), with two differences:
 *   - SavePoints is NOT stubbed: the real SavePointDropdown, PreviewBanner and RevertConfirmModal run.
 *   - PageHeader renders the `savePointDropdown` AppLayout hands it, so the real dropdown is clickable.
 *
 * SABOTAGE (for the reviewer): drop the re-read after `api.restoreVersion` -> "refreshes the frame" RED.
 */
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { ReactNode } from 'react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';

type HtmlitBlock = { version: number; title?: string | null; mode?: string; updated_at?: string | null; kit_version?: string };

function block(version: number, title: string): HtmlitBlock {
  return { version, title, mode: 'demo', updated_at: '2026-12-07T10:00:00Z', kit_version: '0.5.3' };
}

/** An html-it deck's slides read: the deck row (no slides) beside its htmlit block. */
const HTMLIT_DECK = {
  title: 'Churn story', slide_count: 9, css: '', external_scripts: [], scripts: '', version: 1, findings: [],
  slides: [],
};

const VERSIONS = [
  { version_number: 1, description: 'html-it deck: wrote the story', created_at: '2026-12-07T09:00:00Z', slide_count: 9 },
  { version_number: 2, description: 'html-it deck: revised the story', created_at: '2026-12-07T09:30:00Z', slide_count: 10 },
];

const h = vi.hoisted(() => ({
  apiSessionId: null as string | null,
  /** What the slides read answers, per session. */
  slides: {} as Record<string, { deck: unknown; htmlit: unknown }>,
  /** What the server holds after a restore (the restore mock moves it into `slides`). */
  afterRestore: {} as Record<string, { deck: unknown; htmlit: unknown }>,
  restoreVersion: null as unknown as import('vitest').Mock,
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
        return { session_id: id, slide_deck: s.deck, htmlit: s.htmlit };
      }),
      getCollaborationHistory: fn(async () => ({ mixed_release_warning: false, has_legacy_evidence: false, groups: [] })),
      listVersions: fn(async () => ({ versions: VERSIONS, current_version: 2 })),
      previewVersion: fn(async (_id: string, n: number) => ({
        version_number: n, description: VERSIONS[n - 1].description, created_at: VERSIONS[n - 1].created_at,
        deck: HTMLIT_DECK, verification_map: {}, chat_history: [],
      })),
      restoreVersion: fn(async (id: string, n: number) => h.restoreVersion(id, n)),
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

// The page header: renders the REAL save point dropdown AppLayout hands it.
vi.mock('./page-header', () => ({
  PageHeader: (props: Record<string, unknown> & { savePointDropdown?: ReactNode }) => (
    <header>{props.savePointDropdown}</header>
  ),
}));

// The chat panel: inert. No turn runs here, so `isGenerating` never changes and the effect's
// turn-end re-read cannot be what refreshes the frame.
vi.mock('../ChatPanel/ChatPanel', () => ({ ChatPanel: () => <div data-testid="chat-panel-stub" /> }));

// SlideViewer: inert (an html-it deck renders the frame in its place).
vi.mock('../SlideViewer/SlideViewer', async () => {
  const React = await import('react');
  return {
    SlideViewer: React.forwardRef((_props: unknown, ref: React.Ref<unknown>) => {
      React.useImperativeHandle(ref, () => ({
        openPresentationMode: () => {},
        getStageSlide: () => undefined,
      }));
      return <div data-testid="viewer-stub" />;
    }),
  };
});

// Leaf UI AppLayout hosts: inert.
vi.mock('./app-sidebar', () => ({ AppSidebar: () => <nav /> }));
// SavePoints is NOT stubbed: the real dropdown, preview banner and revert modal drive the revert.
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

function frameSrc(): string | null {
  const frame = screen.getByTestId('slide-viewer-pane').querySelector('iframe[name="htmlit-deck"]');
  return frame ? frame.getAttribute('src') : null;
}

async function press(el: HTMLElement) {
  await act(async () => { fireEvent.click(el); });
  await settle();
}

/** The real revert path: open Save Points, preview v1, Revert to This Version, Yes, Revert. */
async function revertToV1() {
  await press(screen.getByTitle('Save Points'));
  await press(screen.getByText('v1'));
  await press(screen.getByRole('button', { name: 'Revert to This Version' }));
  await press(screen.getByRole('button', { name: 'Yes, Revert' }));
}

beforeEach(() => {
  vi.stubGlobal('localStorage', new MemoryStorage());
  vi.spyOn(console, 'error').mockImplementation(() => {});
  h.apiSessionId = null;
  h.slides = { 'sess-a': { deck: HTMLIT_DECK, htmlit: block(2, 'Readmissions story') } };
  // Restoring v1 puts its story back as story version 3.
  h.afterRestore = { 'sess-a': { deck: HTMLIT_DECK, htmlit: block(3, 'Churn story') } };
  h.restoreVersion = vi.fn(async (id: string, n: number) => {
    h.slides[id] = h.afterRestore[id];
    return { version_number: n, description: VERSIONS[n - 1].description, deck: HTMLIT_DECK, verification_map: {}, deleted_versions: 1 };
  });
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe('restoring a save point on an html-it deck', () => {
  it('refreshes the frame to the restored story version', async () => {
    await mountOn();
    const deckUrl = htmlitFileUrl('sess-a', 'deck.html');
    expect(frameSrc()).toBe(`${deckUrl}?v=2&builds=off`);

    await revertToV1();

    expect(h.restoreVersion).toHaveBeenCalledWith('sess-a', 1);
    expect(frameSrc()).toBe(`${deckUrl}?v=3&builds=off`);
    expect(screen.getByText('Version 3')).toBeInTheDocument();
  });

  it('keeps the frame and reports no failed revert when the re-read fails', async () => {
    await mountOn();
    const deckUrl = htmlitFileUrl('sess-a', 'deck.html');
    const reads = vi.mocked(api.getSlides).mock.calls.length;
    h.restoreVersion = vi.fn(async (_id: string, n: number) => {
      vi.mocked(api.getSlides).mockRejectedValueOnce(new Error('slides read failed'));
      return { version_number: n, description: VERSIONS[n - 1].description, deck: HTMLIT_DECK, verification_map: {}, deleted_versions: 1 };
    });

    await revertToV1();

    expect(vi.mocked(api.getSlides).mock.calls.length).toBeGreaterThan(reads);
    expect(frameSrc()).toBe(`${deckUrl}?v=2&builds=off`);
    expect(screen.queryByText('Failed to revert to version')).toBeNull();
  });
});
