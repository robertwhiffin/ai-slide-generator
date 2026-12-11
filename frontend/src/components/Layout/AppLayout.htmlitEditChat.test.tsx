/**
 * Task 12b, rule 9 (Morgan, 2026-12-11): Edit never affects the chat. The Edit toggle covers only the person's own
 * on-slide editing (typing and box moves). With Edit off or on, the chat input, Send, Generate image and the Mode
 * selector stay as they are today; a chat turn still starts with Edit on, and its start turns Edit off (rule 6), but
 * Edit never disables, blocks or gates the chat.
 *
 * Contract pinned here (TASK-12b-edit-toggle.md rules 6 and 9; task-12b-constraints.md items 6, 11 and 12):
 *   - An editor's html-it deck: the chat input (`data-testid="chat-input"`, placeholder "Ask to generate or modify
 *     slides..."), Send (`aria-label="Send"`), Generate image and the Mode select (`aria-label="Mode"`) are enabled with
 *     Edit off; they stay enabled, with the typed draft kept, after Edit is pressed on (and the deck reports
 *     `tellrEdit: true`) and off again.
 *   - Send works with Edit on: `api.sendChatMessage` is called with the typed text. The turn's start makes the frame
 *     post `{type:'htmlit:host-cmd', cmd:'edit', value:false}` and disables Edit, and the chat panel's controls during
 *     that turn are exactly what they are during a turn started with Edit never pressed.
 *
 * Arrange copied from AppLayout.htmlitReviewFixes.test.tsx (the REAL AppLayout, providers and router; the api module
 * mocked at the network functions only; leaf UI stubbed), except that the chat panel is the REAL ChatPanel with the
 * REAL ChatInput and DeckModeSelect (the selectors above are theirs). `useAgentConfig` answers a fixed value (the
 * panel only reads it) and image generation is available, so Generate image shows. `getSession` answers
 * `deck_mode: null`, so the Mode select is unlocked as on a deck before its first message; the equality checks hold
 * for any mode.
 *
 * SABOTAGE (for the reviewer):
 *   - Edit disables the chat (pass Edit into ChatPanel's `disabled`, or gate `isGenerating` on it) -> "stays enabled" RED.
 *   - Edit swallows or clears the draft                                                       -> "draft kept" RED.
 *   - Edit blocks a send                                                                      -> "Send works" RED.
 *   - a turn does not turn Edit off                                                           -> "turns Edit off" RED.
 */
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { ReactNode } from 'react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';

const TITLE = 'Readmissions: from a spike to a plan';
const PLACEHOLDER = 'Ask to generate or modify slides...';
const DRAFT = 'Make the second slide shorter';

const h = vi.hoisted(() => ({
  apiSessionId: null as string | null,
  agentConfig: {
    agentConfig: null, refreshConfig: () => {}, configOwnerSessionId: null, isPreSession: false,
  } as Record<string, unknown>,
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
      getSlides: fn(async (id: string) => ({
        session_id: id, slide_deck: null,
        htmlit: { version: 1, title: TITLE, mode: 'demo', updated_at: '2026-12-07T10:00:00Z', kit_version: '0.5.3', look: null },
      })),
      // The turn stays open: the test reads the panel while it runs.
      sendChatMessage: fn(() => () => {}),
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
vi.mock('../../api/conversation', () => ({
  conversationApi: { listMessages: vi.fn(async () => ({ messages: [] })) },
}));
vi.mock('../../services/domWalker', () => ({ extractSlideRecordsForExport: vi.fn(async () => []) }));
vi.mock('../../api/config', () => ({
  configApi: {
    listDeckContributors: vi.fn(async () => ({ contributors: [] })),
    listDesignSystems: vi.fn(async () => ({ design_systems: [], total: 0 })),
  },
}));
vi.mock('../../contexts/AgentConfigContext', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../contexts/AgentConfigContext')>();
  return { ...actual, useAgentConfig: () => h.agentConfig };
});

vi.mock('./page-header', () => ({ PageHeader: () => <header /> }));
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
vi.mock('../../hooks/useImageGenerationOptions', () => ({
  useImageGenerationOptions: () => ({ available: true, max_prompt_chars: 2000, default_preset: null, presets: [], edit: null }),
}));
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

function deckFrame(): HTMLIFrameElement {
  const frame = screen.getByTestId('slide-viewer-pane').querySelector('iframe[name="htmlit-deck"]');
  expect(frame).not.toBeNull();
  return frame as HTMLIFrameElement;
}

function deckBar(): HTMLElement {
  return within(screen.getByTestId('htmlit-deck')).getByRole('toolbar', { name: 'Deck toolbar' });
}

function editButton(): HTMLButtonElement {
  return within(deckBar()).getByRole('button', { name: 'Edit' }) as HTMLButtonElement;
}

function fromDeck(data: Record<string, unknown>) {
  act(() => {
    window.dispatchEvent(new MessageEvent('message', { source: deckFrame().contentWindow, data }));
  });
}

function hostState(data: Record<string, unknown> = {}) {
  fromDeck({ type: 'htmlit:host-state', version: 1, theme: 'warm', notes: false, edit: false, present: false, builds: false, ...data });
}

function chatInput(): HTMLTextAreaElement {
  const input = screen.getByTestId('chat-input') as HTMLTextAreaElement;
  expect(input.getAttribute('placeholder')).toBe(PLACEHOLDER);
  return input;
}

/** The chat panel's controls as the person sees them: what each is, and whether it can be used. */
function chatState() {
  const form = chatInput().closest('form') as HTMLFormElement;
  const buttons = within(form).getAllByRole('button').map((b) => ({
    name: b.getAttribute('aria-label') || b.getAttribute('title') || (b.textContent ?? '').trim(),
    disabled: (b as HTMLButtonElement).disabled,
  }));
  const mode = within(form).getByRole('combobox', { name: 'Mode' }) as HTMLSelectElement;
  return {
    input: { disabled: chatInput().disabled, value: chatInput().value, placeholder: chatInput().placeholder },
    buttons,
    mode: { disabled: mode.disabled, value: mode.value },
  };
}

function send(): HTMLButtonElement {
  return within(chatInput().closest('form') as HTMLFormElement).getByRole('button', { name: 'Send' }) as HTMLButtonElement;
}

function generateImage(): HTMLButtonElement {
  return within(chatInput().closest('form') as HTMLFormElement).getByRole('button', { name: /Generate image/ }) as HTMLButtonElement;
}

function modeSelect(): HTMLSelectElement {
  return within(chatInput().closest('form') as HTMLFormElement).getByRole('combobox', { name: 'Mode' }) as HTMLSelectElement;
}

function editPosts(post: ReturnType<typeof vi.spyOn>) {
  return post.mock.calls.filter((c) => (c[0] as { cmd?: string } | undefined)?.cmd === 'edit');
}

async function typeDraft() {
  await act(async () => {
    fireEvent.change(chatInput(), { target: { value: DRAFT } });
  });
}

/** The deck is on screen, its first report is in, and the chat is ready for the person. */
async function ready() {
  await mountOn();
  await waitFor(() => expect(screen.getByTestId('chat-input')).toBeTruthy());
  const frame = deckFrame();
  const post = vi.spyOn(frame.contentWindow!, 'postMessage');
  hostState();
  await settle();
  return { frame, post };
}

beforeEach(() => {
  vi.stubGlobal('localStorage', new MemoryStorage());
  vi.spyOn(console, 'error').mockImplementation(() => {});
  vi.spyOn(console, 'warn').mockImplementation(() => {});
  vi.spyOn(window, 'open').mockImplementation(() => null);
  h.apiSessionId = null;
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe('Edit never affects the chat (rule 9)', () => {
  it('the chat input, Send, Generate image and Mode are enabled with Edit off, and stay so with Edit on and off', async () => {
    const { post } = await ready();
    expect(editButton().disabled).toBe(false);
    expect(editButton().getAttribute('aria-pressed')).toBe('false');
    await typeDraft();

    expect(chatInput().disabled).toBe(false);
    expect(send().disabled).toBe(false);
    expect(generateImage().disabled).toBe(false);
    expect(modeSelect().disabled).toBe(false);
    const off = chatState();
    expect(off.input.value).toBe(DRAFT);

    // Edit on: the frame asks the deck, and the deck reports it
    await act(async () => { fireEvent.click(editButton()); });
    await settle();
    expect(editPosts(post)).toEqual([[{ type: 'htmlit:host-cmd', cmd: 'edit', value: true }, '*']]);
    hostState({ tellrEdit: true });
    await settle();
    expect(editButton().getAttribute('aria-pressed')).toBe('true');
    expect(chatState()).toEqual(off);
    expect(chatInput().disabled).toBe(false);
    expect(send().disabled).toBe(false);
    expect(generateImage().disabled).toBe(false);
    expect(modeSelect().disabled).toBe(false);

    // and off again: still the same
    await act(async () => { fireEvent.click(editButton()); });
    hostState({ tellrEdit: false });
    await settle();
    expect(editButton().getAttribute('aria-pressed')).toBe('false');
    expect(chatState()).toEqual(off);
    expect(api.sendChatMessage).not.toHaveBeenCalled();
  });

  it('with Edit on, Send starts a turn with the typed text, and the turn turns Edit off', async () => {
    const { post } = await ready();
    await act(async () => { fireEvent.click(editButton()); });
    hostState({ tellrEdit: true });
    await settle();
    expect(editPosts(post)).toEqual([[{ type: 'htmlit:host-cmd', cmd: 'edit', value: true }, '*']]);
    await typeDraft();
    expect(send().disabled).toBe(false);

    await act(async () => { fireEvent.click(send()); });
    await settle();
    expect(vi.mocked(api.sendChatMessage)).toHaveBeenCalledTimes(1);
    expect(vi.mocked(api.sendChatMessage).mock.calls[0][0]).toBe('sess-a');
    expect(vi.mocked(api.sendChatMessage).mock.calls[0][1]).toBe(DRAFT);
    // the turn's start turns Edit off (rule 6), and Edit is unavailable during it
    expect(editPosts(post)).toEqual([
      [{ type: 'htmlit:host-cmd', cmd: 'edit', value: true }, '*'],
      [{ type: 'htmlit:host-cmd', cmd: 'edit', value: false }, '*'],
    ]);
    expect(editButton().disabled).toBe(true);
  });

  it('a turn started with Edit on leaves the chat exactly as a turn started with Edit never pressed', async () => {
    const during: ReturnType<typeof chatState>[] = [];
    for (const pressEdit of [false, true]) {
      await ready();
      if (pressEdit) {
        await act(async () => { fireEvent.click(editButton()); });
        hostState({ tellrEdit: true });
        await settle();
        expect(editButton().getAttribute('aria-pressed')).toBe('true');
      }
      await typeDraft();
      await act(async () => { fireEvent.click(send()); });
      await settle();
      expect(vi.mocked(api.sendChatMessage)).toHaveBeenCalledTimes(1);
      hostState({ tellrEdit: false });
      await settle();
      // the turn runs in both: Edit is unavailable and unpressed, and the draft has gone with the send
      expect(editButton().disabled).toBe(true);
      expect(editButton().getAttribute('aria-pressed')).toBe('false');
      expect(chatInput().value).toBe('');
      during.push(chatState());
      cleanup();
      vi.mocked(api.sendChatMessage).mockClear();
      h.apiSessionId = null;
    }
    expect(during[1]).toEqual(during[0]);
  });
});
