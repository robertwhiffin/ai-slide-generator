/**
 * Ask Tellr's gate in AppLayout (final branch review I1, fix F1).
 *
 * A conversation keeps the Graph Version it was pinned to. A conversation pinned to an older
 * version than the active one runs that release's prompts, which predate edit mode: there the
 * architect never writes an edit instruction, so a pointed request would rebuild the slide from
 * its plan. AppLayout therefore hands SlideViewer `onAskTellr` only when the conversation is
 * not on an older Graph Version (`isGraphVersionOlder` from SessionContext), as well as not
 * read-only and not a Legacy deck. Without `onAskTellr` the stage shows no Ask Tellr.
 *
 * Harness (as AppLayout.deckRestored.test.tsx): the REAL AppLayout under a MemoryRouter, with
 * SessionContext mocked so the test drives `isGraphVersionOlder`. SlideViewer is a stub that
 * records the props AppLayout renders it with; everything else is inert.
 *
 * SABOTAGE: drop `isGraphVersionOlder` from the gate -> "an older-version conversation gets no
 * Ask Tellr" RED. Gate on it the wrong way round -> both "current" tests RED.
 */
import type { ReactNode } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, render } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';

const h = vi.hoisted(() => ({
  /** The props AppLayout last rendered SlideViewer with. */
  viewer: null as Record<string, unknown> | null,
  session: {
    sessionTitle: 'Otters',
    sessionId: 'sess-1',
    experimentUrl: null,
    graphVersion: 1,
    activeGraphVersion: 1,
    isGraphVersionOlder: false,
    collaborationHistory: [],
    collaborationHistoryFailed: false,
    isSessionPersisted: true,
    createNewSession: vi.fn(),
    markSessionPersisted: vi.fn(),
    switchSession: vi.fn(),
    renameSession: vi.fn(),
    setConversationGraphVersion: vi.fn(),
    storedDeckMode: 'agent' as string | null,
    selectedDeckMode: 'agent' as string | null,
  },
  generation: { isGenerating: false, setIsGenerating: vi.fn() },
}));

// ── the child that matters ─────────────────────────────────────────────────────
vi.mock('../SlideViewer/SlideViewer', () => ({
  SlideViewer: (props: Record<string, unknown>) => {
    h.viewer = props;
    return <div data-testid="viewer" />;
  },
}));

// ── everything else AppLayout renders or calls: inert ──────────────────────────
vi.mock('../ChatPanel/ChatPanel', () => ({ ChatPanel: () => <div data-testid="chat-stub" /> }));
vi.mock('../SpecView/SpecView', () => ({ SpecView: () => null }));
vi.mock('../AgentConfigBar/AgentConfigBar', () => ({ AgentConfigBar: () => null }));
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
vi.mock('../SavePoints', () => ({ SavePointDropdown: () => null, PreviewBanner: () => null, RevertConfirmModal: () => null }));
vi.mock('../DeckContributorsManager', () => ({ DeckContributorsManager: () => null }));
vi.mock('../Feedback/FeedbackButton', () => ({ FeedbackButton: () => null }));
vi.mock('../Feedback/SurveyModal', () => ({ SurveyModal: () => null }));
vi.mock('../Conversation/GraphVersionStatus', () => ({ GraphVersionStatus: () => null }));
vi.mock('../Conversation/MixedReleaseWarning', () => ({ MixedReleaseWarning: () => null }));
vi.mock('./app-sidebar', () => ({ AppSidebar: () => null }));
vi.mock('./page-header', () => ({ PageHeader: () => null }));
vi.mock('./simple-page-header', () => ({ SimplePageHeader: () => null }));
vi.mock('./GenieDataButton', () => ({ GenieDataButton: () => null }));
vi.mock('@/ui/sidebar', () => ({
  SidebarProvider: ({ children }: { children?: ReactNode }) => <div>{children}</div>,
  SidebarInset: ({ children }: { children?: ReactNode }) => <div>{children}</div>,
}));
vi.mock('../../contexts/ProfileContext', () => ({
  ProfileProvider: ({ children }: { children?: ReactNode }) => <>{children}</>,
}));
vi.mock('../../contexts/SessionContext', () => ({ useSession: () => h.session }));
vi.mock('../../contexts/GenerationContext', () => ({ useGeneration: () => h.generation }));
vi.mock('../../contexts/ToastContext', () => ({ useToast: () => ({ showToast: vi.fn() }) }));
vi.mock('../../hooks/useVersionCheck', () => ({
  useVersionCheck: () => ({ updateAvailable: false, latestVersion: null, updateType: null, dismissed: false, dismiss: () => {} }),
}));
vi.mock('../../hooks/useGoogleOAuthPopup', () => ({ useGoogleOAuthPopup: () => ({ openOAuthPopup: vi.fn() }) }));
vi.mock('../../hooks/useSurveyTrigger', () => ({
  useSurveyTrigger: () => ({
    showSurvey: false,
    closeSurvey: () => {},
    onGenerationComplete: () => {},
    onGenerationStart: () => {},
  }),
}));
vi.mock('../../hooks/useDeckExport', () => ({
  useDeckExport: () => ({ handleExportPDF: () => {}, handleExportPPTX: () => {}, handleSaveAsHTML: () => {} }),
}));
vi.mock('../../hooks/useImageGenerationOptions', () => ({ useImageGenerationOptions: () => null }));
vi.mock('../../api/config', () => ({ configApi: { listDeckContributors: () => Promise.resolve({ contributors: [] }) } }));
vi.mock('../../services/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../services/api')>();
  return {
    ...actual,
    api: {
      listVersions: () => Promise.resolve({ versions: [], current_version: null }),
      getCurrentSessionId: () => 'sess-1',
      releaseEditingLock: () => Promise.resolve(),
      acquireEditingLock: () => Promise.resolve({ acquired: true, locked_by: null }),
    },
  };
});

import { AppLayout } from './AppLayout';

const settle = () => act(async () => { await new Promise((r) => setTimeout(r, 20)); });

function viewer(): Record<string, unknown> {
  expect(h.viewer, 'AppLayout did not render SlideViewer').not.toBeNull();
  return h.viewer as Record<string, unknown>;
}

async function mount() {
  render(
    <MemoryRouter>
      <AppLayout initialView="main" />
    </MemoryRouter>,
  );
  await settle();
}

beforeEach(() => {
  h.viewer = null;
  h.session.graphVersion = 1;
  h.session.activeGraphVersion = 1;
  h.session.isGraphVersionOlder = false;
  h.session.storedDeckMode = 'agent';
  h.session.selectedDeckMode = 'agent';
  vi.stubGlobal('fetch', vi.fn(() => Promise.resolve({ json: () => Promise.resolve({ username: 'me@example.com' }) })));
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe('AppLayout offers Ask Tellr only on a conversation on the active Graph Version (I1)', () => {
  it('a conversation on the active version gets Ask Tellr', async () => {
    await mount();
    // Control: the viewer is editable here, so the gate below is the only difference.
    expect(viewer().onSlideChange).toBeTypeOf('function');
    expect(viewer().onAskTellr).toBeTypeOf('function');
  });

  it('an older-version conversation gets no Ask Tellr, and the viewer stays editable', async () => {
    h.session.graphVersion = 1;
    h.session.activeGraphVersion = 2;
    h.session.isGraphVersionOlder = true;
    await mount();
    expect(viewer().onSlideChange, 'the viewer is still editable (control)').toBeTypeOf('function');
    expect(viewer().onSendMessage, 'Optimize layout and the chat still send (control)').toBeTypeOf('function');
    expect(viewer().onAskTellr).toBeUndefined();
  });

  it('once the conversation is on the active version again, Ask Tellr comes back', async () => {
    h.session.activeGraphVersion = 2;
    h.session.isGraphVersionOlder = true;
    const r = render(
      <MemoryRouter>
        <AppLayout initialView="main" />
      </MemoryRouter>,
    );
    await settle();
    expect(viewer().onAskTellr).toBeUndefined();

    // "Start latest" moved the conversation to the active version.
    h.session.graphVersion = 2;
    h.session.isGraphVersionOlder = false;
    r.rerender(
      <MemoryRouter>
        <AppLayout initialView="main" />
      </MemoryRouter>,
    );
    await settle();
    expect(viewer().onAskTellr).toBeTypeOf('function');
  });

  it('a Legacy deck gets no Ask Tellr on the active version either (control)', async () => {
    h.session.storedDeckMode = 'legacy';
    h.session.selectedDeckMode = 'legacy';
    await mount();
    expect(viewer().onSlideChange).toBeTypeOf('function');
    expect(viewer().onAskTellr).toBeUndefined();
  });
});

// Movable boxes, Task 7 (G15, spec §6.1): the hand tools follow the Ask Tellr gate exactly.
// AppLayout passes `handLayoutTools={!(isReadOnly || isLegacyDeck || isGraphVersionOlder)}` beside
// `onAskTellr`. Read-only here is AppLayout's own `viewOnly` prop (it makes `isReadOnly` true, as
// a save-point preview or a lost editing lock do).
describe('AppLayout passes handLayoutTools only for an editable Agent deck on the current graph (movable boxes Task 7)', () => {
  it('an editable Agent deck on the current graph gets handLayoutTools true, beside onAskTellr', async () => {
    await mount();
    expect(viewer().onAskTellr, 'the Ask Tellr gate is open here (control)').toBeTypeOf('function');
    expect(viewer().handLayoutTools).toBe(true);
  });

  it('a Legacy deck gets handLayoutTools false', async () => {
    h.session.storedDeckMode = 'legacy';
    h.session.selectedDeckMode = 'legacy';
    await mount();
    expect(viewer().onSlideChange, 'still editable (control)').toBeTypeOf('function');
    expect(viewer().handLayoutTools).toBe(false);
  });

  it('a stored Legacy deck gets false even when the selector says Agent', async () => {
    h.session.storedDeckMode = 'legacy';
    h.session.selectedDeckMode = 'agent';
    await mount();
    expect(viewer().onAskTellr).toBeUndefined();
    expect(viewer().handLayoutTools).toBe(false);
  });

  it('a read-only viewer gets handLayoutTools false', async () => {
    render(
      <MemoryRouter>
        <AppLayout initialView="main" viewOnly />
      </MemoryRouter>,
    );
    await settle();
    expect(viewer().readOnly, 'read-only (control)').toBe(true);
    expect(viewer().onSlideChange).toBeUndefined();
    expect(viewer().handLayoutTools).toBe(false);
  });

  it('a conversation on an older Graph Version gets handLayoutTools false, and the viewer stays editable', async () => {
    h.session.graphVersion = 1;
    h.session.activeGraphVersion = 2;
    h.session.isGraphVersionOlder = true;
    await mount();
    expect(viewer().onSlideChange, 'still editable (control)').toBeTypeOf('function');
    expect(viewer().handLayoutTools).toBe(false);
  });
});
