/**
 * Architect stage awareness, Task 1: ChatPanel captures the staged slide and sends it on Agent turns.
 *
 * Contract (task brief + PLAN-CORRECTIONS C3, global constraints):
 *   - ChatPanel takes an optional `getStageSlide?: () => StageSlideContext | undefined` prop.
 *   - An Agent-mode send (`storedDeckMode ?? selectedDeckMode` === 'agent') passes the captured stage as
 *     the argument APPENDED after deckMode on api.sendChatMessage (index 8). Legacy sends omit it and
 *     keep their slide_context exactly as before.
 *   - The stage is captured SYNCHRONOUSLY and COPIED before ensureGraphCapableRoot() or any other
 *     await: paging during a pending persistence, or a mutation of the object the getter returned,
 *     cannot retarget the send.
 *   - The visible user message is unchanged.
 *
 * Harness (as ChatPanel.deckMode.test.tsx): the REAL SessionProvider (so mode state is real), api
 * mocked, ChatInput mocked to a send button. Assertions read what reached api.sendChatMessage, the
 * transport boundary; api.stageContext.test.ts covers what the transport then POSTs.
 *
 * Mutations each guards:
 *   - stage not passed / passed in another slot                   -> "an Agent send carries the stage".
 *   - stage sent regardless of mode (Legacy too)                  -> the Legacy rows + "Legacy optimize".
 *   - mode read from the selection instead of stored ?? selection -> the locked-deck rows.
 *   - getter called after `await ensureGraphCapableRoot()`        -> "paging during persistence".
 *   - captured by reference, not copied                           -> "mutating the returned object".
 *   - Legacy slide_context dropped or replaced by the stage       -> "Legacy optimize".
 */
import type { ComponentProps } from 'react';
import { createRef } from 'react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, act, fireEvent } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import type { DeckMode } from '../../services/api';
import { SessionProvider, useSession, type OptionalSessionInfo } from '../../contexts/SessionContext';

/** Structural mirror of the StageSlideContext the task adds to types/slide.ts. */
interface StageSlide { slide_number: number; slide_id?: string }

const h = vi.hoisted(() => {
  const setIsGenerating = vi.fn();
  const refreshConfig = vi.fn();
  return {
    agentConfig: { agentConfig: null, refreshConfig, configOwnerSessionId: null, isPreSession: false },
    generation: { setIsGenerating },
    apiSessionId: null as string | null,
    getSession: vi.fn(),
    getSlides: vi.fn(),
    sendChatMessage: vi.fn(),
    getCollaborationHistory: vi.fn(),
    listMessages: vi.fn(),
  };
});

vi.mock('../../services/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../services/api')>();
  return {
    ...actual,
    api: {
      getSession: (...a: unknown[]) => h.getSession(...a),
      getSlides: (...a: unknown[]) => h.getSlides(...a),
      sendChatMessage: (...a: unknown[]) => h.sendChatMessage(...a),
      getCollaborationHistory: (...a: unknown[]) => h.getCollaborationHistory(...a),
      getCurrentSessionId: () => h.apiSessionId,
      setCurrentSessionId: (id: string | null) => { h.apiSessionId = id; },
    },
  };
});
vi.mock('../../api/conversation', () => ({
  conversationApi: { listMessages: (...a: unknown[]) => h.listMessages(...a) },
}));
vi.mock('../../contexts/AgentConfigContext', () => ({ useAgentConfig: () => h.agentConfig }));
vi.mock('../../contexts/GenerationContext', () => ({ useGeneration: () => h.generation }));
vi.mock('./ChatInput', () => ({
  ChatInput: ({ onSend, disabled }: { onSend: (message: string) => void; disabled: boolean }) => (
    <button type="button" data-testid="mock-send" disabled={disabled} onClick={() => onSend('Make the title bigger')}>
      send
    </button>
  ),
}));
// Task 7 (Ask Tellr): a pass-through spy on the real MessageList, so a test can read the messages the
// panel shows (the live row's `pointed`). It renders exactly what the real list renders.
const shown = vi.hoisted(() => ({ messages: [] as Array<Record<string, unknown>> }));
vi.mock('./MessageList', async (importOriginal) => {
  const actual = await importOriginal<typeof import('./MessageList')>();
  const Real = actual.MessageList;
  return {
    ...actual,
    MessageList: (props: Parameters<typeof Real>[0]) => {
      shown.messages = props.messages as unknown as Array<Record<string, unknown>>;
      return <Real {...props} />;
    },
  };
});

import { ChatPanel, type ChatPanelHandle } from './ChatPanel';
import type { PointedElement } from '../../services/pointing';
import type { RefObject } from 'react';

// ── harness ───────────────────────────────────────────────────────────────────

type Ctx = ReturnType<typeof useSession>;
let ctx: Ctx;
function Probe() {
  ctx = useSession();
  return null;
}

type PanelProps = Partial<ComponentProps<typeof ChatPanel>>;
/** The prop the task adds; passed through a cast so this file compiles before and after the change. */
const withGetter = (getStageSlide: () => StageSlide | undefined) => ({ getStageSlide }) as unknown as PanelProps;

let ensureGraphCapableRoot = vi.fn(async () => true);
const settle = () => act(async () => { await new Promise((r) => setTimeout(r, 30)); });

async function mount(extra: PanelProps = {}) {
  const ref = createRef<ChatPanelHandle>();
  render(
    <MemoryRouter>
      <SessionProvider>
        <Probe />
        <ChatPanel ref={ref} rawHtml={null} onSlidesGenerated={vi.fn()} ensureGraphCapableRoot={ensureGraphCapableRoot} {...extra} />
      </SessionProvider>
    </MemoryRouter>,
  );
  await settle();
  return ref;
}

/** Open a saved deck (persisted), as AppLayout's URL restore does. */
async function restore(id: string, deck_mode: DeckMode | null) {
  const info: OptionalSessionInfo = { title: 'Deck', has_slide_deck: true, deck_mode };
  await act(async () => { await ctx.switchSession(id, info); });
  await settle();
}

async function select(mode: DeckMode) {
  await act(async () => { ctx.setSelectedDeckMode(mode); });
}

async function clickSend() {
  await act(async () => { fireEvent.click(screen.getByTestId('mock-send')); });
}

/** The arguments of the one sendChatMessage call so far. */
function sent() {
  expect(h.sendChatMessage).toHaveBeenCalledTimes(1);
  const a = h.sendChatMessage.mock.calls[0];
  return { sessionId: a[0], content: a[1], slideContext: a[2], deckMode: a[7], stage: a[8] };
}

interface Deferred<T> { promise: Promise<T>; resolve: (v: T) => void }
function deferred<T>(): Deferred<T> {
  let resolve: (v: T) => void = () => {};
  const promise = new Promise<T>((res) => { resolve = res; });
  return { promise, resolve };
}

beforeEach(() => {
  vi.clearAllMocks();
  h.apiSessionId = null;
  ensureGraphCapableRoot = vi.fn(async () => {
    ctx.markSessionPersisted();
    return true;
  });
  h.getSession.mockImplementation(async (id: string) => ({
    session_id: id, title: 'Deck', messages: [], my_permission: 'CAN_EDIT', has_slide_deck: true,
    graph_version: 1, active_graph_version: 1, is_older_than_active: false, deck_mode: null,
  }));
  h.getSlides.mockImplementation(async (id: string) => ({ session_id: id, slide_deck: null }));
  h.getCollaborationHistory.mockResolvedValue({ mixed_release_warning: false, has_legacy_evidence: false, groups: [] });
  h.listMessages.mockResolvedValue({ messages: [], count: 0 });
  h.sendChatMessage.mockImplementation(() => () => {});
});

// ── which sends carry the stage ───────────────────────────────────────────────

describe('the stage an Agent send carries', () => {
  it('an Agent send carries the captured stage after deckMode, with no slide_context; the user message shows', async () => {
    await mount(withGetter(() => ({ slide_number: 2, slide_id: 's-two' })));
    await restore('sess-1', null);

    await clickSend();

    const s = sent();
    expect(s.sessionId).toBe('sess-1');
    expect(s.deckMode).toBe('agent');
    expect(s.stage).toEqual({ slide_number: 2, slide_id: 's-two' });
    expect(s.slideContext).toBeUndefined();
    expect(screen.getByText('Make the title bigger')).toBeInTheDocument();
  });

  it.each<{ label: string; stored: DeckMode | null; selection: DeckMode; mode: DeckMode; carries: boolean }>([
    { label: 'unlocked, Agent selected', stored: null, selection: 'agent', mode: 'agent', carries: true },
    { label: 'locked Agent, Legacy selected', stored: 'agent', selection: 'legacy', mode: 'agent', carries: true },
    { label: 'unlocked, Legacy selected', stored: null, selection: 'legacy', mode: 'legacy', carries: false },
    { label: 'locked Legacy, Agent selected', stored: 'legacy', selection: 'agent', mode: 'legacy', carries: false },
  ])('$label: the stage is sent only on an Agent turn', async ({ stored, selection, mode, carries }) => {
    await mount(withGetter(() => ({ slide_number: 3, slide_id: 's-three' })));
    await restore('sess-1', stored);
    await select(selection);

    await clickSend();

    const s = sent();
    expect(s.deckMode).toBe(mode);
    if (carries) expect(s.stage).toEqual({ slide_number: 3, slide_id: 's-three' });
    else expect(s.stage).toBeUndefined();
    expect(screen.getByText('Make the title bigger')).toBeInTheDocument();
  });

  it('an id-less stage is forwarded as just its number', async () => {
    await mount(withGetter(() => ({ slide_number: 1 })));
    await restore('sess-1', 'agent');

    await clickSend();

    expect(sent().stage).toEqual({ slide_number: 1 });
  });

  it('no stage on view (the getter answers undefined): nothing is sent for it (control)', async () => {
    await mount(withGetter(() => undefined));
    await restore('sess-1', 'agent');
    await clickSend();
    expect(sent().stage).toBeUndefined();
  });

  it('a panel mounted without the prop still sends Agent turns (control)', async () => {
    await mount();
    await restore('sess-1', 'agent');
    await clickSend();
    const s = sent();
    expect(s.deckMode).toBe('agent');
    expect(s.stage).toBeUndefined();
  });
});

describe('the imperative send path (stage toolbar actions) keeps Legacy slide_context', () => {
  const OPTIMIZE_CONTEXT = { indices: [1], slide_htmls: ['<div class="slide">two</div>'] };

  it('Legacy: slide_context is sent exactly as before and no stage is added', async () => {
    const ref = await mount(withGetter(() => ({ slide_number: 2, slide_id: 's-two' })));
    await restore('sess-1', 'legacy');

    await act(async () => { ref.current!.sendMessage('Optimize the layout', OPTIMIZE_CONTEXT); });

    const s = sent();
    expect(s.deckMode).toBe('legacy');
    expect(s.slideContext).toEqual({ indices: [1], slide_htmls: ['<div class="slide">two</div>'] });
    expect(s.stage).toBeUndefined();
  });

  it('Agent: the same call keeps its slide_context and also carries the stage', async () => {
    const ref = await mount(withGetter(() => ({ slide_number: 2, slide_id: 's-two' })));
    await restore('sess-1', 'agent');

    await act(async () => { ref.current!.sendMessage('Optimize the layout', OPTIMIZE_CONTEXT); });

    const s = sent();
    expect(s.slideContext).toEqual({ indices: [1], slide_htmls: ['<div class="slide">two</div>'] });
    expect(s.stage).toEqual({ slide_number: 2, slide_id: 's-two' });
  });
});

// ── captured before the first await ───────────────────────────────────────────

describe('the stage is captured before ensureGraphCapableRoot resolves', () => {
  /** A landing deck (browser-local id): the send awaits persistence first. */
  async function mountLandingWithPendingPersistence(getter: () => StageSlide | undefined) {
    const persisted = deferred<boolean>();
    ensureGraphCapableRoot = vi.fn(async () => {
      const ok = await persisted.promise;
      if (ok) ctx.markSessionPersisted();
      return ok;
    });
    await mount(withGetter(getter));
    expect(ctx.isSessionPersisted).toBe(false);
    return persisted;
  }

  it('paging during the pending persistence does not retarget the send', async () => {
    let onStage: StageSlide = { slide_number: 2, slide_id: 's-two' };
    const persisted = await mountLandingWithPendingPersistence(() => onStage);
    const landingId = ctx.sessionId;

    await clickSend();
    expect(ensureGraphCapableRoot).toHaveBeenCalledTimes(1);
    expect(h.sendChatMessage).not.toHaveBeenCalled();

    // The user pages to slide 4 while the root is being persisted.
    onStage = { slide_number: 4, slide_id: 's-four' };
    await act(async () => { persisted.resolve(true); });
    await settle();

    const s = sent();
    expect(s.sessionId).toBe(landingId);
    expect(s.deckMode).toBe('agent');
    expect(s.stage).toEqual({ slide_number: 2, slide_id: 's-two' });
    expect(screen.getByText('Make the title bigger')).toBeInTheDocument();
  });

  it('mutating the object the getter returned, during the pending persistence, does not retarget the send', async () => {
    const staged: StageSlide = { slide_number: 2, slide_id: 's-two' };
    const persisted = await mountLandingWithPendingPersistence(() => staged);

    await clickSend();
    staged.slide_number = 4;
    staged.slide_id = 's-four';
    await act(async () => { persisted.resolve(true); });
    await settle();

    expect(sent().stage).toEqual({ slide_number: 2, slide_id: 's-two' });
  });

  it('a send whose persistence fails sends nothing (control)', async () => {
    const persisted = await mountLandingWithPendingPersistence(() => ({ slide_number: 2, slide_id: 's-two' }));

    await clickSend();
    await act(async () => { persisted.resolve(false); });
    await settle();

    expect(h.sendChatMessage).not.toHaveBeenCalled();
  });
});

// ── Task 7: Ask Tellr ─────────────────────────────────────────────────────────
//
// Contract: task-7-brief.md (ChatPanel) and the supervisor's rulings Y9 and Y10:
//   - ChatPanelHandle.sendMessage(content, slideContext?, options?: { stageElements? }) puts the
//     list into SendOptions.stageElements; handleSendMessage copies it at capture time, like the
//     stage slide, and passes it to api.sendChatMessage as the argument after the stage (index 9),
//     as `deckMode === 'agent' ? stageElements : undefined`.
//   - The live user row gets `pointed: { slide_number, labels }` only when the sent list is
//     non-empty AND the captured stage slide has a slide_id; one label per element, in order,
//     duplicates kept.
//   - toUiMessage maps metadata.pointed only when slide_number is an integer >= 1 and labels is a
//     non-empty array of strings; anything else gives no `pointed`.
// The rows the panel shows are read through the pass-through MessageList spy (`shown`).

const TITLE_EL: PointedElement = { path: '0.0', tag: 'h1', label: 'Title', text: 'Quarterly review', name: 'Quarterly review' };
const TEXT_EL: PointedElement = { path: '0.1', tag: 'p', label: 'Text', text: 'Revenue grew 12%', name: 'Revenue grew 12%' };
const BULLET_EL: PointedElement = { path: '0.2.1', tag: 'li', label: 'Text', text: 'Two', name: 'Two' };
const CHART_EL: PointedElement = { path: '0.3', tag: 'canvas', label: 'Chart', text: '', name: '' };

/** The stage elements of the one sendChatMessage call so far: the argument after the stage. */
function sentElements(): unknown {
  expect(h.sendChatMessage).toHaveBeenCalledTimes(1);
  return h.sendChatMessage.mock.calls[0][9];
}

/** Ask Tellr's send, as AppLayout makes it: the handle, no slide context, the elements as options. */
async function askSend(ref: RefObject<ChatPanelHandle | null>, content: string, stageElements: PointedElement[]) {
  await act(async () => { ref.current!.sendMessage(content, undefined, { stageElements }); });
}

const lastUserRow = () => shown.messages.filter((m) => m.role === 'user').at(-1);

describe('Ask Tellr: the stage elements an Agent send carries (Y9)', () => {
  it("the handle's stage elements reach api.sendChatMessage after the stage, with no slide_context", async () => {
    const ref = await mount(withGetter(() => ({ slide_number: 2, slide_id: 's-two' })));
    await restore('sess-1', 'agent');

    await askSend(ref, 'Make it punchier', [TITLE_EL, BULLET_EL]);

    const s = sent();
    expect(s.content).toBe('Make it punchier');
    expect(s.deckMode).toBe('agent');
    expect(s.slideContext).toBeUndefined();
    expect(s.stage).toEqual({ slide_number: 2, slide_id: 's-two' });
    expect(sentElements()).toEqual([TITLE_EL, BULLET_EL]);
  });

  it.each<{ label: string; stored: DeckMode | null; selection: DeckMode; carries: boolean }>([
    { label: 'unlocked, Agent selected', stored: null, selection: 'agent', carries: true },
    { label: 'locked Agent, Legacy selected', stored: 'agent', selection: 'legacy', carries: true },
    { label: 'unlocked, Legacy selected', stored: null, selection: 'legacy', carries: false },
    { label: 'locked Legacy, Agent selected', stored: 'legacy', selection: 'agent', carries: false },
  ])('$label: the elements are sent only on an Agent turn', async ({ stored, selection, carries }) => {
    const ref = await mount(withGetter(() => ({ slide_number: 3, slide_id: 's-three' })));
    await restore('sess-1', stored);
    await select(selection);

    await askSend(ref, 'Make it punchier', [TITLE_EL]);

    if (carries) expect(sentElements()).toEqual([TITLE_EL]);
    else expect(sentElements()).toBeUndefined();
    expect(screen.getByText('Make it punchier')).toBeInTheDocument();
  });

  it("the list is copied when the send is captured: changing the caller's array while the root persists does not change the send", async () => {
    const persisted = deferred<boolean>();
    ensureGraphCapableRoot = vi.fn(async () => {
      const ok = await persisted.promise;
      if (ok) ctx.markSessionPersisted();
      return ok;
    });
    const ref = await mount(withGetter(() => ({ slide_number: 2, slide_id: 's-two' })));
    expect(ctx.isSessionPersisted).toBe(false);

    const elements = [TITLE_EL];
    await askSend(ref, 'Make it punchier', elements);
    expect(h.sendChatMessage).not.toHaveBeenCalled();
    elements.push(BULLET_EL);
    elements[0] = TEXT_EL;
    await act(async () => { persisted.resolve(true); });
    await settle();

    expect(sentElements()).toEqual([TITLE_EL]);
  });

  it("the chat box's own send carries no stage elements (control)", async () => {
    await mount(withGetter(() => ({ slide_number: 2, slide_id: 's-two' })));
    await restore('sess-1', 'agent');
    await clickSend();
    expect(sentElements()).toBeUndefined();
  });
});

describe('Ask Tellr: the live user row carries the chip data (Y10)', () => {
  it('one element: the row has pointed { slide_number, labels: [label] } and the bubble shows the chip', async () => {
    const ref = await mount(withGetter(() => ({ slide_number: 2, slide_id: 's-two' })));
    await restore('sess-1', 'agent');

    await askSend(ref, 'Make it punchier', [TITLE_EL]);

    const row = lastUserRow();
    expect(row?.content).toBe('Make it punchier');
    expect(row?.pointed).toStrictEqual({ slide_number: 2, labels: ['Title'], names: ['Quarterly review'] });
    expect(screen.getByTestId('message-pointed-chip').textContent).toBe('Slide 2 · “Quarterly review”');
  });

  it('several elements: one label per element, in order, duplicates kept', async () => {
    const ref = await mount(withGetter(() => ({ slide_number: 4, slide_id: 's-four' })));
    await restore('sess-1', 'agent');

    await askSend(ref, 'Make these consistent', [TEXT_EL, TITLE_EL, BULLET_EL]);

    expect(lastUserRow()?.pointed).toStrictEqual({
      slide_number: 4,
      labels: ['Text', 'Title', 'Text'],
      names: ['Revenue grew 12%', 'Quarterly review', 'Two'],
    });
    expect(screen.getByTestId('message-pointed-chip').textContent).toBe('Slide 4 · 3 items');
  });

  it('a nameless element keeps its place with an empty name', async () => {
    const ref = await mount(withGetter(() => ({ slide_number: 4, slide_id: 's-four' })));
    await restore('sess-1', 'agent');

    await askSend(ref, 'Line these up', [CHART_EL, TITLE_EL]);
    expect(lastUserRow()?.pointed).toStrictEqual({
      slide_number: 4,
      labels: ['Chart', 'Title'],
      names: ['', 'Quarterly review'],
    });
  });

  it('nothing named at all carries no names, and the chip shows the label', async () => {
    const ref = await mount(withGetter(() => ({ slide_number: 4, slide_id: 's-four' })));
    await restore('sess-1', 'agent');

    await askSend(ref, 'Explain the chart', [CHART_EL]);
    expect(lastUserRow()?.pointed).toStrictEqual({ slide_number: 4, labels: ['Chart'] });
    expect(screen.getByTestId('message-pointed-chip').textContent).toBe('Slide 4 · Chart');
  });

  it.each<{ label: string; stage: () => StageSlide | undefined; mode: DeckMode; elements: PointedElement[] }>([
    { label: 'the stage slide has no slide_id', stage: () => ({ slide_number: 2 }), mode: 'agent', elements: [TITLE_EL] },
    { label: 'the list is empty', stage: () => ({ slide_number: 2, slide_id: 's-two' }), mode: 'agent', elements: [] },
    { label: 'no slide is on stage', stage: () => undefined, mode: 'agent', elements: [TITLE_EL] },
    { label: 'the deck is Legacy', stage: () => ({ slide_number: 2, slide_id: 's-two' }), mode: 'legacy', elements: [TITLE_EL] },
  ])('no chip data when $label (control)', async ({ stage, mode, elements }) => {
    const ref = await mount(withGetter(stage));
    await restore('sess-1', mode);

    await askSend(ref, 'Make it punchier', elements);

    expect(screen.getByText('Make it punchier')).toBeInTheDocument();
    const row = lastUserRow();
    expect(row?.content).toBe('Make it punchier');
    expect(row?.pointed).toBeUndefined();
    expect(screen.queryByTestId('message-pointed-chip')).toBeNull();
  });

  it("the turn's id refresh keeps pointed on the live row", async () => {
    let onEvent: (event: unknown) => void = () => {};
    h.sendChatMessage.mockImplementation((...a: unknown[]) => {
      onEvent = a[3] as (event: unknown) => void;
      return () => {};
    });
    h.listMessages.mockResolvedValue({
      messages: [
        {
          id: 41,
          role: 'user',
          content: 'Make it punchier',
          created_at: '2026-12-03T10:00:00Z',
          metadata: { pointed: { slide_number: 2, labels: ['Title'], names: ['Quarterly review'] } },
        },
      ],
      count: 1,
    });
    const ref = await mount(withGetter(() => ({ slide_number: 2, slide_id: 's-two' })));
    await restore('sess-1', 'agent');

    await askSend(ref, 'Make it punchier', [TITLE_EL]);
    await act(async () => { onEvent({ type: 'complete' }); });
    await settle();

    const row = lastUserRow();
    expect(row?.id).toBe(41);
    expect(row?.pointed).toStrictEqual({ slide_number: 2, labels: ['Title'], names: ['Quarterly review'] });
    expect(screen.getByTestId('message-pointed-chip').textContent).toBe('Slide 2 · “Quarterly review”');
  });
});

describe('Ask Tellr: a session load maps metadata.pointed (Y10, toUiMessage)', () => {
  const storedRow = (metadata: Record<string, unknown>) => ({
    id: 11,
    role: 'user',
    content: 'Tighten this',
    created_at: '2026-12-03T10:00:00Z',
    metadata,
  });

  function sessionWith(messages: unknown[]) {
    h.getSession.mockImplementation(async (id: string) => ({
      session_id: id, title: 'Deck', messages, my_permission: 'CAN_EDIT', has_slide_deck: true,
      graph_version: 1, active_graph_version: 1, is_older_than_active: false, deck_mode: 'agent',
    }));
  }

  it.each<{ label: string; pointed: { slide_number: number; labels: string[]; names?: string[] }; chip: string }>([
    { label: 'one label', pointed: { slide_number: 3, labels: ['List'] }, chip: 'Slide 3 · List' },
    { label: 'several labels', pointed: { slide_number: 3, labels: ['List', 'Title', 'List'] }, chip: 'Slide 3 · 3 items' },
    { label: 'a name', pointed: { slide_number: 4, labels: ['Box'], names: ['Drukhari'] }, chip: 'Slide 4 · “Drukhari”' },
  ])('a stored row with well-formed pointed ($label) shows it', async ({ pointed, chip }) => {
    sessionWith([storedRow({ pointed })]);
    await mount();
    await restore('sess-1', 'agent');

    expect(screen.getByText('Tighten this')).toBeInTheDocument();
    expect(lastUserRow()?.pointed).toStrictEqual(pointed);
    expect(screen.getByTestId('message-pointed-chip').textContent).toBe(chip);
  });

  it.each<[string, unknown]>([
    ['slide_number 0', { slide_number: 0, labels: ['Title'] }],
    ['a negative slide_number', { slide_number: -2, labels: ['Title'] }],
    ['a fractional slide_number', { slide_number: 2.5, labels: ['Title'] }],
    ['a string slide_number', { slide_number: '3', labels: ['Title'] }],
    ['no slide_number', { labels: ['Title'] }],
    ['empty labels', { slide_number: 3, labels: [] }],
    ['labels as a string', { slide_number: 3, labels: 'Title' }],
    ['a non-string label', { slide_number: 3, labels: ['Title', 7] }],
    ['no labels', { slide_number: 3 }],
    ['pointed null', null],
    ['pointed a string', 'Slide 3 · Title'],
  ])('a malformed pointed (%s) gives no chip data; a well-formed row beside it keeps its own', async (_label, pointed) => {
    const good = { ...storedRow({ pointed: { slide_number: 1, labels: ['Title'] } }), id: 10, content: 'Well formed' };
    sessionWith([good, { id: 9, role: 'assistant', content: 'Done.', created_at: '2026-12-03T10:00:30Z', metadata: {} }, storedRow({ pointed })]);
    await mount();
    await restore('sess-1', 'agent');

    expect(screen.getByText('Tighten this')).toBeInTheDocument();
    const users = shown.messages.filter((m) => m.role === 'user');
    expect(users.map((m) => m.content)).toEqual(['Well formed', 'Tighten this']);
    expect(users[0].pointed).toStrictEqual({ slide_number: 1, labels: ['Title'] });
    expect(users[1].pointed).toBeUndefined();
    expect(screen.getAllByTestId('message-pointed-chip').map((c) => c.textContent)).toEqual(['Slide 1 · Title']);
  });

  it.each<[string, unknown]>([
    ['names of another length', ['Drukhari', 'Necrons']],
    ['a non-string name', [7]],
    ['names as a string', 'Drukhari'],
  ])('malformed names (%s) are dropped and the labels still show', async (_label, names) => {
    sessionWith([storedRow({ pointed: { slide_number: 4, labels: ['Box'], names } })]);
    await mount();
    await restore('sess-1', 'agent');

    expect(lastUserRow()?.pointed).toStrictEqual({ slide_number: 4, labels: ['Box'] });
    expect(screen.getByTestId('message-pointed-chip').textContent).toBe('Slide 4 · Box');
  });
});
