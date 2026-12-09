import {
  forwardRef,
  useCallback,
  useEffect,
  useImperativeHandle,
  useMemo,
  useRef,
  useState,
} from 'react';
import { LayoutGrid, Loader2, Plus, Square, Trash2, Type, WandSparkles } from 'lucide-react';
import { Button } from '@/ui/button';
import { Tooltip } from '../common/Tooltip';
import type { SlideDeck, StageElementRef, StageSlideContext } from '../../types/slide';
import type { VerificationResult } from '../../types/verification';
import { DECK_LEVEL_CRITERIA, type DrawerCallbacks, type SlideFinding } from '../../types/finding';
import { ViewerProvider, useViewer, type DrawerTab } from '../../contexts/ViewerContext';
import { SlideStage, type SlideStageHandle, type TextCommitResult } from './SlideStage';
import { isTypingTarget } from './typingTarget';
import { ThumbnailRibbon } from './ThumbnailRibbon';
import { FeedbackDrawer } from './FeedbackDrawer';
import { loadSeen, markSeen } from './seenState';
import { diffNewSlides, NEW_SLIDE_INDICATOR_MS } from './newSlides';
import { VerificationBadge } from '../SlidePanel/VerificationBadge';
import { ConfirmDialog } from '../ConfirmDialog';
import { GenerateImageRequestDialog } from '../ChatPanel/GenerateImageRequestDialog';
import { PresentationMode } from '../PresentationMode';
import { api, ApiError } from '../../services/api';
import { useToast } from '../../contexts/ToastContext';
import { useAutoVerification } from '../../hooks/useAutoVerification';

interface SlideContext {
  indices: number[];
  slide_htmls: string[];
}

/** Stable empty set: clearing the chips with it is a no-op render when nothing was flagged. */
const NO_FRESH_IDS: ReadonlySet<string> = new Set();

/** How long Optimize / Generate image wait for an open text box to close (the stage's C5 grace). */
const EDIT_BOX_WAIT_MS = 1000;

function stopTimer(timer: { current: ReturnType<typeof setTimeout> | null }) {
  if (timer.current !== null) {
    clearTimeout(timer.current);
    timer.current = null;
  }
}

interface SlideViewerProps {
  slideDeck: SlideDeck | null;
  deckKey: string;                 // scopes seen-state; use the session id
  findings: SlideFinding[];
  callbacks: DrawerCallbacks;
  onReorder: (from: number, to: number) => void;
  // CRUD props (optional — absent in read-only contexts)
  onSlideChange?: (slideDeck: SlideDeck) => void;
  onSendMessage?: (content: string, slideContext?: SlideContext) => void;
  /** Ask Tellr: a message about the elements pointed at on the stage. Offered only on an editable stage. */
  onAskTellr?: (message: string, elements: StageElementRef[]) => void;
  /**
   * Hand layout on the stage (move, resize, nudge). AppLayout gives it under the Ask Tellr gate (an
   * Agent deck on the current graph); the stage also needs to be editable and offer Ask Tellr.
   */
  handLayoutTools?: boolean;
  readOnly?: boolean;
  lockedBy?: string | null;
  onVerificationComplete?: () => void;
  sessionId?: string | null;
  /** Disables the insert controls (AppLayout passes `isGenerating`: a turn is running on this deck). */
  insertDisabled?: boolean;
  /** Offers "Generate image for this slide" on the stage toolbar (AppLayout: the feature is on and the deck is not legacy). */
  imageGenerationAvailable?: boolean;
  /**
   * The user did something inside the editable slide frame (typed, selected, pressed a key, used
   * the wheel). Those events never reach the window, so AppLayout's idle clock reads this too.
   */
  onStageActivity?: () => void;
}

export interface SlideViewerHandle {
  openPresentationMode: () => void;
  /** The slide on stage (1-based number + stable id), read synchronously; undefined when nothing is shown. */
  getStageSlide: () => StageSlideContext | undefined;
}

// Internal: renders the viewer body, always within a ViewerProvider.
const ViewerBody = forwardRef<
  SlideViewerHandle,
  Omit<SlideViewerProps, 'slideDeck'> & { slideDeck: SlideDeck }
>(({
  slideDeck, deckKey, findings, callbacks, onReorder,
  onSlideChange, onSendMessage, onAskTellr, handLayoutTools, readOnly = false, lockedBy = null,
  onVerificationComplete, sessionId, insertDisabled = false, imageGenerationAvailable = false,
  onStageActivity,
}, ref) => {
  const { showToast } = useToast();
  const [isImageDialogOpen, setIsImageDialogOpen] = useState(false);
  const {
    currentIndex, next, prev, first, last, activeTab, drawerOpen,
    setCurrentIndex, setDrawerOpen, setActiveTab,
  } = useViewer();

  // App tour bridge: the tour sets (never toggles) viewer state so a user whose
  // drawer was already open, or who sits on another slide, lands where the
  // step expects. ViewerContext exists only inside this subtree.
  useEffect(() => {
    const handler = (e: Event) => {
      const { index, drawerOpen: open, tab } =
        (e as CustomEvent<{ index?: number; drawerOpen?: boolean; tab?: DrawerTab }>).detail ?? {};
      if (typeof index === 'number') setCurrentIndex(index);
      if (typeof open === 'boolean') setDrawerOpen(open);
      if (tab) setActiveTab(tab);
    };
    window.addEventListener('tour:viewer', handler);
    return () => window.removeEventListener('tour:viewer', handler);
  }, [setCurrentIndex, setDrawerOpen, setActiveTab]);
  const [seen, setSeen] = useState<Set<string>>(() => loadSeen(deckKey));
  const [dismissed, setDismissed] = useState<Set<string>>(new Set());
  const stageRef = useRef<HTMLDivElement | null>(null);
  /** The stage's hand ops (movable boxes U4): the toolbar's Add text box and Add box call them. */
  const stageHandleRef = useRef<SlideStageHandle | null>(null);

  // Stage CRUD state
  const [showDeleteConfirm, setShowDeleteConfirm] = useState(false);
  // Capture the slide index at the moment the dialog is opened so that concurrent
  // paging (Finding 4) cannot redirect the delete onto a different slide.
  const [indexWhenOpened, setIndexWhenOpened] = useState<number>(0);

  // Verification results keyed by slide_id (not array index) so deck mutations
  // (delete, reorder) cannot shift the index → result mapping (Finding 6).
  const [verificationResults, setVerificationResults] = useState<
    Map<string, VerificationResult | undefined>
  >(() => {
    const m = new Map<string, VerificationResult | undefined>();
    slideDeck.slides.forEach((s) => { m.set(s.slide_id, s.verification); });
    return m;
  });
  const [isManualVerifying, setIsManualVerifying] = useState(false);
  const [isOptimizing, setIsOptimizing] = useState(false);
  // Per-slide stale tracking: a Set of slide_ids edited after their last verification.
  const [staleSlideIds, setStaleSlideIds] = useState<Set<string>>(new Set());
  const [isPresentationMode, setIsPresentationMode] = useState(false);
  const deckEditCounterRef = useRef(0);
  // Manual "insert blank slide": `inserting` drives the disabled state, the ref is the synchronous
  // re-entry guard (two clicks inside one tick both see the pre-render state).
  const [inserting, setInserting] = useState(false);
  const insertingRef = useRef(false);
  // The slide_id of the slide a manual insert just created. Set only once the insert's refetched deck
  // is about to be handed up, consumed by the effect below after that deck has rendered.
  const pendingSelectionRef = useRef<string | null>(null);
  // New-slide indicator (#314 D10). The baseline is the last SERVER deck's slide_ids (mid-turn views
  // with synthetic ids never replace it); `lastDeckKeyRef` detects a session switch.
  const baselineRef = useRef<ReadonlySet<string> | null>(null);
  const lastDeckKeyRef = useRef(deckKey);
  const [freshIds, setFreshIds] = useState<ReadonlySet<string>>(NO_FRESH_IDS);
  const freshTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const slideDeckRef = useRef(slideDeck);
  slideDeckRef.current = slideDeck;
  // The deck version a text save sends (the server's optimistic lock). It follows each new deck prop,
  // and a save's refetch, which can land before React renders that deck.
  const deckVersionRef = useRef(slideDeck.version);
  const versionDeckRef = useRef(slideDeck);
  if (versionDeckRef.current !== slideDeck) {
    versionDeckRef.current = slideDeck;
    deckVersionRef.current = slideDeck.version;
  }

  // Latest props for the async text-save and wait paths, which outlive the render that made them.
  const latestRef = useRef({ sessionId, onSlideChange, onVerificationComplete, onSendMessage, onAskTellr, insertDisabled, deckKey, showToast });
  latestRef.current = { sessionId, onSlideChange, onVerificationComplete, onSendMessage, onAskTellr, insertDisabled, deckKey, showToast };
  const mountedRef = useRef(true);
  useEffect(() => {
    mountedRef.current = true;
    return () => { mountedRef.current = false; };
  }, []);
  // Inline text editing: the tail of the serialised save chain, whether a text box is open on the
  // stage, who is waiting for it to close, and the re-entry guards of the actions that wait.
  const pendingTextSaveRef = useRef<Promise<void> | null>(null);
  // How many saves of each slide (by session and slide id) the chain answered `rejected`: refused by
  // the server, or the slide found gone. A save queued before its slide's refusal was built from the
  // copy the refusal showed to be stale, so it is dropped unsent (spec §8: a hand edit never
  // overwrites an AI edit the stage had not loaded); saves queued after it carry the refetched deck.
  const refusalsRef = useRef(new Map<string, number>());
  const boxOpenRef = useRef(false);
  // A format menu (size or colour) is holding the open box: no paging (see the key handler).
  const boxHeldRef = useRef(false);
  const boxCloseWaitersRef = useRef(new Set<() => void>());
  const isOptimizingRef = useRef(false);
  const optimizeWaitingRef = useRef(false);
  const imageWaitingRef = useRef(false);

  const isVersionConflict = (error: unknown): boolean =>
    error instanceof Error && 'status' in error && (error as { status: unknown }).status === 409;

  const refreshDeck = async () => {
    if (!sessionId || !onSlideChange) return;
    const result = await api.getSlides(sessionId);
    if (result.slide_deck) onSlideChange(result.slide_deck);
  };

  // Sync verification results (keyed by slide_id) when deck changes.
  // Build a fresh Map from the incoming slides so stale entries for deleted
  // (or reindexed) slides are automatically pruned — a key that isn't in the
  // current slide list simply won't appear in the new Map.
  // Also clear all stale flags — a fresh deck fetch means verifications are current.
  useEffect(() => {
    const m = new Map<string, VerificationResult | undefined>();
    slideDeck.slides.forEach((s) => { m.set(s.slide_id, s.verification); });
    setVerificationResults(m);
    setStaleSlideIds(new Set());
    // Release the optimize guard: the agent's edit has landed. Keyed to the deck
    // rather than a timer so the control stays disabled for the whole run.
    setIsOptimizing(false);
    isOptimizingRef.current = false;
  }, [slideDeck]);

  // The new-slide indicator and the selection that goes with it, in ONE effect so the order is fixed.
  // Runs after the deck has rendered (a child effect, before ViewerProvider's own): `setCurrentIndex`
  // clamps to the slide count of the render it was created in, so selecting from the insert handler
  // would clamp an append (index n) to the old last slide.
  //   1. A deckKey change (session switch, e.g. to a duplicate sharing slide_ids) resets the baseline
  //      BEFORE diffing, drops a pending selection and the current chips: nothing is new in a deck we
  //      have only just switched to. It also supersedes every in-flight CRUD refetch (insert, delete,
  //      update, auto-verify): the old session's deck must not reach the new one, and AppLayout's
  //      version gate, reset on a switch, would accept it.
  //   2. Diff against the baseline (newSlides.ts). Mid-turn views and non-growth flag nothing.
  //   3. Select: the slide a manual insert just created whenever it is in the deck (matched by slide_id,
  //      whatever else the refetch changed; cleared only once found), else the first new slide.
  //   4. Chips for every new slide, for NEW_SLIDE_INDICATOR_MS from the latest growth.
  useEffect(() => {
    if (deckKey !== lastDeckKeyRef.current) {
      lastDeckKeyRef.current = deckKey;
      deckEditCounterRef.current += 1;
      // The old stage is gone with its open box; nothing will report it closed.
      boxOpenRef.current = false;
      baselineRef.current = null;
      pendingSelectionRef.current = null;
      stopTimer(freshTimerRef);
      setFreshIds(NO_FRESH_IDS);
    }

    const { baseline, fresh } = diffNewSlides(baselineRef.current, slideDeck.slides);
    baselineRef.current = baseline;

    let selectId: string | null = null;
    const pendingId = pendingSelectionRef.current;
    if (pendingId && slideDeck.slides.some((s) => s.slide_id === pendingId)) {
      pendingSelectionRef.current = null;
      selectId = pendingId;
    } else if (fresh.length > 0) {
      selectId = fresh[0];
    }
    if (selectId !== null) {
      setCurrentIndex(slideDeck.slides.findIndex((s) => s.slide_id === selectId));
    }

    if (fresh.length > 0) {
      stopTimer(freshTimerRef);
      setFreshIds(new Set(fresh));
      freshTimerRef.current = setTimeout(() => {
        freshTimerRef.current = null;
        setFreshIds(NO_FRESH_IDS);
      }, NEW_SLIDE_INDICATOR_MS);
    }
  }, [slideDeck, deckKey, setCurrentIndex]);

  // No timer outlives the viewer.
  useEffect(() => () => stopTimer(freshTimerRef), []);

  // Nor does an in-flight CRUD refetch: unmounting supersedes it, as a later deck edit does.
  useEffect(() => () => {
    deckEditCounterRef.current += 1;
  }, []);

  // When the deck changes, reload persisted seen-state and clear transient dismissals.
  // dismissed must also reset: a finding dismissed in deck A must not suppress a
  // finding with the same id in deck B (or leave ghost entries filtering findings
  // that don't exist in the new deck).
  useEffect(() => {
    setSeen(loadSeen(deckKey));
    setDismissed(new Set());
  }, [deckKey]);

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      // The stage handled it (an arrow that nudged the armed selection on its root, G11).
      if (e.defaultPrevented) return;
      if (isTypingTarget(document.activeElement)) return;
      // Finding 4: suppress paging while the delete confirm dialog is open.
      if (showDeleteConfirm) return;
      // Never page while a format menu holds a text box open: focus is on the page (a menu
      // button), the held box ignores the blur, and paging would unmount its frame before it
      // commits.
      if (boxHeldRef.current) return;
      switch (e.key) {
        case 'ArrowRight': case 'ArrowDown': case 'PageDown': e.preventDefault(); next(); break;
        case 'ArrowLeft':  case 'ArrowUp':   case 'PageUp':   e.preventDefault(); prev(); break;
        case 'Home': e.preventDefault(); first(); break;
        case 'End':  e.preventDefault(); last();  break;
        // Escape returns focus from the drawer (or anywhere outside the stage) to the stage.
        // `=== false` is intentional here: when stageRef is null, optional chaining yields
        // `undefined`, and `undefined !== false`, so the body is skipped — correct, because
        // there is nothing to focus. Using `!stageRef.current?.contains(...)` would be wrong:
        // `!undefined === true` would attempt focus on a null ref. When focus IS inside the
        // stage, contains() returns `true` → `true === false` → skip (already focused). When
        // focus is elsewhere, contains() returns `false` → `false === false` → focus moves.
        case 'Escape':
          if (stageRef.current?.contains(document.activeElement) === false) {
            stageRef.current?.focus();
          }
          break;
        default: break;
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [next, prev, first, last, showDeleteConfirm]);

  const visible = useMemo(
    // Grain-routing guard: findings with deck-level criteria are routed to chat,
    // not the drawer.  Filter them out here as defence-in-depth — the backend
    // should never include them in slideDeck.findings, but if one slips through
    // (e.g. slideIndex set to a real index instead of -1) it must not render.
    () => findings.filter(f => !dismissed.has(f.id) && !DECK_LEVEL_CRITERIA.has(f.criterion)),
    [findings, dismissed],
  );

  // Risk: if the parent passes a fresh array literal for `findings` on every render,
  // `visible` (and therefore `currentFindings`) will be a new array every render.
  // The seen-marking effect below would re-run every render, though the early-return
  // guard prevents an infinite loop. Task 8 wires the parent — flag this to ensure
  // the findings prop is stabilised (e.g. via useMemo or useRef) at the call site.
  const currentFindings = useMemo(
    () => visible.filter(f => f.slideIndex === currentIndex),
    [visible, currentIndex],
  );

  const unseenSlideIndices = useMemo(() => {
    const set = new Set<number>();
    for (const f of visible) if (f.status !== 'fixed' && !seen.has(f.id)) set.add(f.slideIndex);
    return set;
  }, [visible, seen]);

  // Viewing the feedback tab for a slide marks that slide's findings as read (spec §5.1.1).
  //
  // Why `seen` is absent from the dependency array:
  //   This effect SETS `seen` via setSeen — including `seen` directly would cause the
  //   effect to re-run every time it marks something, producing an update loop.
  //   The current value is read through the functional-update callback (`prev`), which
  //   is safe: React guarantees `prev` is the latest committed value. The early-return
  //   `if (unread.length === 0) return prev` returns the SAME Set reference, so React
  //   does not schedule a re-render — the loop is genuinely broken, not just throttled.
  //
  // `seen` is never referenced in this effect body (only `prev` inside the setter), so
  // eslint's react-hooks/exhaustive-deps does not flag it as missing — no disable needed.
  useEffect(() => {
    if (!drawerOpen || activeTab !== 'feedback') return;
    const ids = currentFindings.map(f => f.id);
    if (ids.length === 0) return;
    setSeen(prev => {
      const unread = ids.filter(id => !prev.has(id));
      if (unread.length === 0) return prev;      // same reference → no re-render
      markSeen(deckKey, unread);
      return new Set([...prev, ...unread]);
    });
  }, [drawerOpen, activeTab, currentFindings, deckKey]);

  const handleDismiss = useCallback((findingId: string) => {
    setDismissed(prev => new Set(prev).add(findingId));
    markSeen(deckKey, [findingId]);
    setSeen(prev => new Set(prev).add(findingId));
    callbacks.onDismissFinding(findingId);
  }, [callbacks, deckKey]);

  // CRUD handlers for the stage toolbar.
  // Both use `indexWhenOpened` (captured at modal-open time) rather than `currentIndex`
  // so that paging after the modal opens cannot redirect the operation to a different slide.
  const handleDeleteConfirm = async () => {
    if (!sessionId || !onSlideChange) return;
    setShowDeleteConfirm(false);
    const editId = ++deckEditCounterRef.current;
    try {
      await api.deleteSlide(indexWhenOpened, sessionId);
      const result = await api.getSlides(sessionId);
      if (result.slide_deck && deckEditCounterRef.current === editId) {
        onSlideChange(result.slide_deck);
      }
    } catch (error) {
      console.error('Failed to delete:', error);
      if (isVersionConflict(error)) {
        alert('This deck was modified by another user. Refreshing to latest version.');
        await refreshDeck();
      } else {
        alert('Failed to delete slide');
      }
    }
  };

  // Insert a blank slide at `position` (0..n). The server builds the deck's blank shell; the viewer
  // refetches and hands the refetched deck up, like delete/update. Same drop-if-superseded rule as
  // those handlers: a later deck edit (or a session switch, or unmount) makes this refetch stale.
  const handleInsertSlide = async (position: number) => {
    if (readOnly || !sessionId || !onSlideChange || insertingRef.current) return;
    insertingRef.current = true;
    setInserting(true);
    const editId = ++deckEditCounterRef.current;
    try {
      let inserted: Awaited<ReturnType<typeof api.insertSlide>>;
      try {
        inserted = await api.insertSlide(position, sessionId);
      } catch (error) {
        console.error('Failed to insert slide:', error);
        const status = error instanceof Error && 'status' in error
          ? (error as { status: unknown }).status
          : undefined;
        if (status === 409 || status === 423) {
          // Busy / deck changed / locked: the server's own sentence says what to do. Refetch so the
          // view is not stale.
          showToast((error as Error).message, 'error');
          try {
            await refreshDeck();
          } catch (refreshError) {
            console.error('Failed to refresh after insert refusal:', refreshError);
          }
        } else {
          showToast('Failed to insert slide', 'error');
        }
        return;
      }

      // The slide is in the deck from here on. A failed refetch must not read as a failed insert: the
      // user would click again and get a second blank. Retry the refetch once; never re-send the insert.
      let result: Awaited<ReturnType<typeof api.getSlides>> | null = null;
      for (let attempt = 1; attempt <= 2 && result === null; attempt += 1) {
        try {
          result = await api.getSlides(sessionId);
        } catch (refetchError) {
          console.error(`Failed to refetch the deck after an insert (attempt ${attempt} of 2):`, refetchError);
        }
      }
      if (deckEditCounterRef.current !== editId) return;
      if (result === null) {
        // Keep the pending selection: the next deck that holds the slide selects it.
        pendingSelectionRef.current = inserted.inserted_slide_id ?? null;
        showToast('Slide added. Refresh to see it.', 'info');
      } else if (result.slide_deck) {
        // Only now, immediately before the deck goes up: a superseded insert never leaves a pending
        // id behind, and an unrelated deck arriving earlier cannot consume it.
        pendingSelectionRef.current = inserted.inserted_slide_id ?? null;
        onSlideChange(result.slide_deck);
      }
    } finally {
      insertingRef.current = false;
      setInserting(false);
    }
  };

  // ── Inline text editing ──

  /** The stage reports a text box opening or closing. */
  const handleEditingChange = useCallback((open: boolean) => {
    boxOpenRef.current = open;
    if (!open) {
      const waiters = Array.from(boxCloseWaitersRef.current);
      boxCloseWaitersRef.current.clear();
      waiters.forEach((w) => w());
    }
  }, []);

  /** Resolves when no text box is open, or after EDIT_BOX_WAIT_MS at the latest. */
  const waitForBoxClosed = (): Promise<void> => {
    if (!boxOpenRef.current) return Promise.resolve();
    return new Promise<void>((resolve) => {
      const done = () => {
        clearTimeout(timer);
        boxCloseWaitersRef.current.delete(done);
        resolve();
      };
      const timer = setTimeout(() => {
        // The stage caps an open box at the same grace; do not let a lost "closed" report stick.
        boxOpenRef.current = false;
        done();
      }, EDIT_BOX_WAIT_MS);
      boxCloseWaitersRef.current.add(done);
    });
  };

  /**
   * Resolves once the text-save chain is empty. Stops as soon as the tail it awaited is still the
   * tail, so a leftover ref can never make this spin.
   */
  const waitForTextSaves = async (): Promise<void> => {
    for (;;) {
      const tail = pendingTextSaveRef.current;
      if (!tail) return;
      await tail.catch(() => undefined);
      if (pendingTextSaveRef.current === tail) return;
    }
  };

  /** Nothing to wait for: no text box open and no text save pending. */
  const textEditIdle = () => !boxOpenRef.current && pendingTextSaveRef.current === null;

  const waitForTextEdits = async (): Promise<void> => {
    await waitForBoxClosed();
    await waitForTextSaves();
  };

  /**
   * The toast for a PATCH answer that a Retry of the same html cannot change, or null when a later
   * try can pass (network errors, 5xx, 401 after signing in again, 408, 429). The route answers 409
   * (busy or version conflict), 423 (another editor holds the lock), 403 (no edit permission) and
   * 400 (bad index or html); a proxy can add 404, 413 or 422.
   */
  const refusalCopy = (status: number | undefined, n: number): string | null => {
    if (status === 409) {
      return `Your edit to slide ${n} wasn't saved because the deck was busy or had changed. Showing the latest version.`;
    }
    if (status === 423) return `Your edit to slide ${n} wasn't saved because someone else is editing this deck.`;
    if (status === 403) return `Your edit to slide ${n} wasn't saved because you don't have permission to edit this deck.`;
    if (status === undefined || status < 400 || status >= 500 || [401, 408, 429].includes(status)) return null;
    return `Your edit to slide ${n} wasn't saved because the server could not accept it. Showing the latest version.`;
  };

  /** The key of a slide's count in refusalsRef: the session and the slide (duplicated decks share ids). */
  const refusalKey = (saveSessionId: string, slideId: string) => JSON.stringify([saveSessionId, slideId]);
  const refusalsOf = (saveSessionId: string, slideId: string) =>
    refusalsRef.current.get(refusalKey(saveSessionId, slideId)) ?? 0;
  const noteRefusal = (saveSessionId: string, slideId: string) => {
    refusalsRef.current.set(refusalKey(saveSessionId, slideId), refusalsOf(saveSessionId, slideId) + 1);
  };

  // One text save: look the slide up by id in the latest deck, PATCH it, refresh. `refusalsSeen` is
  // the slide's refusal count when the save was queued.
  const saveText = async (
    slideId: string, html: string, saveSessionId: string, saveDeckKey: string, typedAt: number,
    refusalsSeen: number,
  ): Promise<TextCommitResult> => {
    const { showToast: toast } = latestRef.current;
    // A session switch while this save waited: do not send the old deck's text to the new session.
    // `typedAt` is the slide's position in the deck the box was typed in.
    if (latestRef.current.deckKey !== saveDeckKey || latestRef.current.sessionId !== saveSessionId) {
      toast(
        typedAt >= 0
          ? `Your edit to slide ${typedAt + 1} wasn't saved because you left the deck.`
          : "Your edit wasn't saved because you left the deck.",
        'error',
      );
      return { status: 'failed' };
    }
    // The slide was refused (or found gone) after this save was queued: it was built from the copy
    // that refusal showed to be stale, and the user was told then. The stage drops it.
    if (refusalsOf(saveSessionId, slideId) !== refusalsSeen) return { status: 'rejected' };
    const index = slideDeckRef.current.slides.findIndex((s) => s.slide_id === slideId);
    if (index === -1) {
      noteRefusal(saveSessionId, slideId);
      toast("Your edit wasn't saved because the slide was removed.", 'error');
      return { status: 'rejected' };
    }
    const editId = ++deckEditCounterRef.current;
    // The deck after this save (or its refusal), unless a later deck edit, a session switch or an
    // unmount superseded it. A failed refetch is logged only: it decides nothing about the save.
    const refetch = async (what: string) => {
      const { onSlideChange: change } = latestRef.current;
      if (!change) return;
      try {
        const result = await api.getSlides(saveSessionId);
        // Only this session's deck versions the next save (a session switch leaves the old deck's version).
        if (result.slide_deck && latestRef.current.deckKey === saveDeckKey && latestRef.current.sessionId === saveSessionId) {
          deckVersionRef.current = result.slide_deck.version;
        }
        if (result.slide_deck && deckEditCounterRef.current === editId) change(result.slide_deck);
      } catch (refetchError) {
        console.error(`Failed to refetch the deck after ${what}:`, refetchError);
      }
    };
    try {
      await api.updateSlide(index, html, saveSessionId, deckVersionRef.current);
    } catch (error) {
      const copy = refusalCopy(error instanceof ApiError ? error.status : undefined, index + 1);
      if (copy !== null) {
        noteRefusal(saveSessionId, slideId);
        toast(copy, 'error');
        await refetch('a refused text save');
        return { status: 'rejected' };
      }
      console.error('Failed to save slide text:', error);
      return { status: 'failed' };
    }
    // The text is stored from here on: a failed refetch must not read as a failed save.
    await refetch('a text save');
    latestRef.current.onVerificationComplete?.();
    return { status: 'saved', html };
  };

  // Saves run one at a time, in commit order: the server's session lock does not wait, so a second
  // PATCH in flight would 409. The ref holds the tail and is cleared only by that tail.
  const handleCommitText = (slideId: string, html: string): Promise<TextCommitResult> => {
    // G7: the session of the render that made this callback, not the latest. The stage is keyed by
    // deckKey, so in one stage instance the two are always equal; but a session switch unmounts the
    // old stage after this viewer re-rendered with the new session, and that stage's unmount flush
    // of a pending nudge must meet saveText's "you left the deck" guard, not write the old slide
    // into the new session (a duplicated deck shares slide ids).
    const saveSessionId = sessionId;
    const saveDeckKey = deckKey;
    if (!saveSessionId) return Promise.resolve({ status: 'failed' });
    const typedAt = slideDeckRef.current.slides.findIndex((s) => s.slide_id === slideId);
    const refusalsSeen = refusalsOf(saveSessionId, slideId);
    const previous = pendingTextSaveRef.current;
    const link = (async () => {
      if (previous) await previous.catch(() => undefined);
      return saveText(slideId, html, saveSessionId, saveDeckKey, typedAt, refusalsSeen);
    })();
    const tail: Promise<void> = link
      .then(() => undefined, () => undefined)
      .then(() => {
        if (pendingTextSaveRef.current === tail) pendingTextSaveRef.current = null;
      });
    pendingTextSaveRef.current = tail;
    return link;
  };

  /** The stage's Retry could not put a failed edit back: the box it was typed in has changed. */
  const handleRetryConflict = (slideId: string) => {
    const index = slideDeckRef.current.slides.findIndex((s) => s.slide_id === slideId);
    latestRef.current.showToast(
      index >= 0
        ? `Your edit to slide ${index + 1} couldn't be reapplied because the slide changed. Retype it if you still want it.`
        : "Your edit couldn't be reapplied because the slide changed. Retype it if you still want it.",
      'error',
    );
  };

  // Notes-only save (D8): never touches the slide HTML. Refreshes like the other slide
  // writes (guarded by the edit counter), and rethrows so the drawer shows its error.
  const handleSaveNotes = async (index: number, slideId: string, fields: { speaker_notes?: string; talk_track?: string }) => {
    if (!sessionId || !onSlideChange) return;
    const editId = ++deckEditCounterRef.current;
    try {
      await api.updateSlideNotes(index, fields, sessionId, slideId);
      const result = await api.getSlides(sessionId);
      if (result.slide_deck && deckEditCounterRef.current === editId) {
        onSlideChange(result.slide_deck);
      }
    } catch (error) {
      console.error('Failed to save notes:', error);
      if (isVersionConflict(error)) {
        alert('This deck was modified by another user. Refreshing to latest version.');
        await refreshDeck();
      }
      throw error;
    }
  };

  const handleVerify = async () => {
    // readOnly must gate this: the toolbar now renders for read-only viewers so
    // the badge stays visible, and VerificationBadge exposes a verify affordance
    // whenever there is no result yet. Without this guard a save-point preview or
    // a CAN_EDIT user who does not hold the editing lock could bill an LLM-judge
    // run and mutate shared verification state from a surface that is supposed to
    // be read-only (and while previewing, key it to the previewed deck's hash).
    // A true share-link viewer is stopped by the backend's CAN_EDIT check, but
    // those two cases pass it, so the UI has to say no.
    if (readOnly || !sessionId || isManualVerifying) return;
    const slideId = slideDeck.slides[currentIndex]?.slide_id;
    setIsManualVerifying(true);
    try {
      const result = await api.verifySlide(sessionId, currentIndex);
      const verification: VerificationResult = {
        ...result,
        rating: result.rating as VerificationResult['rating'],
        timestamp: new Date().toISOString(),
      };
      if (slideId) {
        setVerificationResults(prev => new Map(prev).set(slideId, verification));
        setStaleSlideIds(prev => {
          const next = new Set(prev);
          next.delete(slideId);
          return next;
        });
      }
      // Persist to server
      try {
        await api.updateSlideVerification(currentIndex, sessionId, verification);
        const currentDeck = slideDeckRef.current;
        if (onSlideChange && currentDeck) {
          const updatedSlides = [...currentDeck.slides];
          updatedSlides[currentIndex] = { ...updatedSlides[currentIndex], verification };
          onSlideChange({ ...currentDeck, slides: updatedSlides });
        }
      } catch {
        // Non-fatal — UI already updated
      }
      onVerificationComplete?.();
    } catch (error) {
      console.error('Verification failed:', error);
    } finally {
      setIsManualVerifying(false);
    }
  };

  const sendOptimize = (slideId: string) => {
    const { onSendMessage: send, insertDisabled: busy } = latestRef.current;
    // insertDisabled: a turn is running, and a second send would leave it unstoppable.
    if (!send || isOptimizingRef.current || busy) return;
    const latest = slideDeckRef.current.slides;
    const index = latest.findIndex((s) => s.slide_id === slideId);
    if (index === -1) return;
    // Held until the deck actually changes (see the release effect above), NOT
    // on a timer: an agent run takes 20-30s, so a short timer would reopen the
    // double-spend window for most of the run. This matches what the pre-viewer
    // SlidePanel did — it held optimizingSlideIndex until the deck arrived and
    // disabled the control meanwhile.
    isOptimizingRef.current = true;
    setIsOptimizing(true);
    const slideContext: SlideContext = {
      indices: [index],
      slide_htmls: [latest[index].html],
    };
    const message = `Optimize the layout of this slide to make good use of the slide real estate whilst preventing content overflow. Return only the HTML for this slide, no other text.

      CRITICAL REQUIREMENTS:
      1. Preserve ALL <canvas> elements exactly - do NOT modify, remove, rename, or change their id attributes
      2. Keep all canvas elements in the same positions relative to their containers
      3. Do NOT modify any chart-related HTML structure
      4. Only adjust spacing, padding, margins, font sizes, and positioning of text and container elements
      5. Maintain the 1280x720px slide dimensions
      6. Do NOT add, remove, or modify any <script> tags - chart scripts are handled separately

      Focus on optimizing text layout, container sizing, and spacing while keeping all chart elements completely unchanged.`;
    send(message, slideContext);
  };

  // Finding 3: "Optimize layout" for the current slide via the chat agent.
  // Guarded against re-entry: this triggers a full LLM slide regeneration, the
  // most expensive operation in the app, and without a guard N clicks queue N
  // agent runs. The pre-viewer SlidePanel guarded on optimizingSlideIndex and
  // disabled its button while in flight; keep that behaviour.
  // With an open text box or a text save pending it waits for them first (the turn would otherwise
  // take the session lock and the save would 409). `isOptimizing` is set only when the message goes.
  const handleOptimizeLayout = () => {
    if (!onSendMessage || isOptimizing || insertDisabled || optimizeWaitingRef.current) return;
    const slide = slideDeck.slides[currentIndex];
    if (!slide) return;
    const slideId = slide.slide_id;
    if (textEditIdle()) {
      sendOptimize(slideId);
      return;
    }
    optimizeWaitingRef.current = true;
    const startedKey = deckKey;
    void waitForTextEdits().then(() => {
      optimizeWaitingRef.current = false;
      if (!mountedRef.current || latestRef.current.deckKey !== startedKey) return;
      sendOptimize(slideId);
    });
  };

  const handleOpenImageDialog = () => {
    if (imageWaitingRef.current) return;
    if (textEditIdle()) {
      setIsImageDialogOpen(true);
      return;
    }
    imageWaitingRef.current = true;
    const startedKey = deckKey;
    void waitForTextEdits().then(() => {
      imageWaitingRef.current = false;
      if (!mountedRef.current || latestRef.current.deckKey !== startedKey) return;
      const { onSendMessage: send, insertDisabled: busy } = latestRef.current;
      if (!send || busy) return;
      setIsImageDialogOpen(true);
    });
  };

  // Ask Tellr waits the same way (final review m8): the turn takes the session lock, so an ask
  // sent while a text box is open or its save is in flight would 409 the save or the send. What
  // was pointed at is described when the user sends, so the wait changes nothing in the ask.
  const handleAskTellr = (message: string, elements: StageElementRef[]) => {
    if (textEditIdle()) {
      onAskTellr?.(message, elements);
      return;
    }
    const startedKey = deckKey;
    void waitForTextEdits().then(() => {
      if (!mountedRef.current || latestRef.current.deckKey !== startedKey) return;
      const { onAskTellr: ask, insertDisabled: busy } = latestRef.current;
      if (!ask || busy) return;
      ask(message, elements);
    });
  };

  // Finding 2: auto-verify newly-generated slides on the viewer path.
  useAutoVerification({
    slideDeck,
    sessionId: sessionId ?? null,
    onVerificationComplete,
    onSlideChange,
    deckEditCounterRef,
  });

  // Expose presentation mode control via ref
  useImperativeHandle(ref, () => ({
    openPresentationMode: () => setIsPresentationMode(true),
    getStageSlide: () => {
      const slides = slideDeck.slides;
      if (slides.length === 0) return undefined;
      const position = Math.min(Math.max(currentIndex, 0), slides.length - 1);
      const slide = slides[position];
      return slide.slide_id
        ? { slide_number: position + 1, slide_id: slide.slide_id }
        : { slide_number: position + 1 };
    },
  }));

  const currentSlide = slideDeck.slides[currentIndex];

  // 1-based numbers of the slides still flagged new, for the screen-reader line.
  const freshNumbers = slideDeck.slides.flatMap((s, i) => (freshIds.has(s.slide_id) ? [i + 1] : []));

  const stageEditable = !readOnly && !!onSlideChange && !!sessionId && !insertDisabled;

  return (
    <div data-testid="slide-viewer" className="flex h-full min-h-0 flex-1">
      {freshNumbers.length > 0 && (
        <span role="status" className="sr-only" data-testid="new-slide-status">
          {freshNumbers.length === 1
            ? `Slide ${freshNumbers[0]} added`
            : `Slides ${freshNumbers.join(', ')} added`}
        </span>
      )}
      {/* Delete confirm dialog */}
      <ConfirmDialog
        open={showDeleteConfirm}
        title="Delete Slide"
        message={`Delete slide ${indexWhenOpened + 1}?`}
        onConfirm={handleDeleteConfirm}
        onCancel={() => setShowDeleteConfirm(false)}
      />

      {isImageDialogOpen && onSendMessage && (
        <GenerateImageRequestDialog
          slideCount={slideDeck.slides.length}
          forSlide={currentIndex + 1}
          onClose={() => setIsImageDialogOpen(false)}
          onSubmit={(message) => {
            setIsImageDialogOpen(false);
            onSendMessage(message);
          }}
        />
      )}

      {/* Presentation mode */}
      {isPresentationMode && (
        <PresentationMode
          slideDeck={slideDeck}
          onExit={() => setIsPresentationMode(false)}
          startIndex={currentIndex}
          sessionId={sessionId ?? undefined}
        />
      )}

      <ThumbnailRibbon
        slideDeck={slideDeck}
        unseenSlideIndices={unseenSlideIndices}
        onReorder={onReorder}
        onInsert={readOnly || !onSlideChange ? undefined : handleInsertSlide}
        insertDisabled={insertDisabled || inserting}
        newSlideIds={freshIds}
      />
      {/* min-w-0 is load-bearing: a flex item defaults to min-width:auto, so this
          column refused to shrink below its content width and overflowed past the
          ribbon — pushing the stage (and its right-hand next arrow) off-screen. */}
      <div className="flex min-h-0 min-w-0 flex-1 flex-col">
        {/* Stage toolbar. Rendered for read-only viewers too: the verification
            badge and the "X is editing" lock notice must stay visible on the
            share-link/view route and during save-point preview, matching the
            old SlideTile, which gated only the mutating controls (edit, delete,
            optimize) and kept the badge outside the gate. */}
        {currentSlide && (
          <div
            data-testid="stage-toolbar"
            className="flex shrink-0 items-center justify-between border-b border-border bg-card px-3 py-1.5"
          >
            {lockedBy && (
              <span className="text-xs text-amber-700">
                <span className="font-medium">{lockedBy}</span> is editing
              </span>
            )}
            <div className="ml-auto flex items-center gap-1">
              {/* Finding 5: wrap VerificationBadge so data-testid reaches the DOM */}
              <span data-testid="stage-verification-badge">
                <VerificationBadge
                  slideIndex={currentIndex}
                  sessionId={sessionId ?? ''}
                  verificationResult={verificationResults.get(currentSlide.slide_id)}
                  isVerifying={isManualVerifying}
                  onVerify={handleVerify}
                  isStale={staleSlideIds.has(currentSlide.slide_id)}
                />
              </span>
              {/* Finding 3: Optimize layout button */}
              {!readOnly && onSendMessage && (
                <Tooltip text={isOptimizing ? 'Optimizing layout…' : 'Optimize layout'}>
                  <Button
                    data-testid="stage-optimize-layout"
                    variant="ghost"
                    size="icon"
                    onClick={handleOptimizeLayout}
                    // Disabled for the whole run, so the user gets feedback
                    // instead of a dead-looking button they reasonably re-click;
                    // and while any other turn runs (it sends a chat message).
                    disabled={isOptimizing || insertDisabled}
                    className="h-7 w-7"
                    aria-label="Optimize slide layout"
                  >
                    {isOptimizing
                      ? <Loader2 className="size-3.5 animate-spin" />
                      : <LayoutGrid className="size-3.5" />}
                  </Button>
                </Tooltip>
              )}
              {!readOnly && onSendMessage && imageGenerationAvailable && (
                <Tooltip text="Generate image for this slide">
                  <Button
                    data-testid="stage-generate-image"
                    variant="ghost"
                    size="icon"
                    onClick={handleOpenImageDialog}
                    // Sends a chat message, so it waits for a running turn like the other stage actions.
                    disabled={insertDisabled}
                    className="h-7 w-7"
                    aria-label="Generate image for this slide"
                  >
                    <WandSparkles className="size-3.5" />
                  </Button>
                </Tooltip>
              )}
              {!readOnly && (
                <>
                  {onSlideChange && handLayoutTools && (
                    <>
                      {/* Movable boxes U4: hand-made elements, added in the middle of the slide on stage. */}
                      <Tooltip text="Add a text box to this slide">
                        <Button
                          data-testid="stage-add-text"
                          variant="ghost"
                          size="sm"
                          onClick={() => stageHandleRef.current?.add('text')}
                          disabled={insertDisabled}
                          className="h-7 gap-1 px-2 text-xs"
                          aria-label="Add text box"
                        >
                          <Type className="size-3.5" />
                          Add text box
                        </Button>
                      </Tooltip>
                      <Tooltip text="Add a box to this slide">
                        <Button
                          data-testid="stage-add-box"
                          variant="ghost"
                          size="sm"
                          onClick={() => stageHandleRef.current?.add('box')}
                          disabled={insertDisabled}
                          className="h-7 gap-1 px-2 text-xs"
                          aria-label="Add box"
                        >
                          <Square className="size-3.5" />
                          Add box
                        </Button>
                      </Tooltip>
                    </>
                  )}
                  {onSlideChange && (
                    <Tooltip text="New slide after this one">
                      <Button
                        data-testid="stage-insert-slide"
                        variant="ghost"
                        size="sm"
                        onClick={() => handleInsertSlide(currentIndex + 1)}
                        disabled={insertDisabled || inserting}
                        className="h-7 gap-1 px-2 text-xs"
                        aria-label="New slide after this one"
                      >
                        <Plus className="size-3.5" />
                        New slide
                      </Button>
                    </Tooltip>
                  )}
                  <Tooltip text="Delete slide" align="end">
                    <Button
                      data-testid="stage-delete-slide"
                      variant="ghost"
                      size="icon"
                      onClick={() => {
                        setIndexWhenOpened(currentIndex);
                        setShowDeleteConfirm(true);
                      }}
                      className="h-7 w-7 text-destructive hover:text-destructive"
                      aria-label="Delete slide"
                    >
                      <Trash2 className="size-3.5" />
                    </Button>
                  </Tooltip>
                </>
              )}
            </div>
          </div>
        )}

        {/* tabIndex makes the stage a focus target so Escape can return focus here. */}
        <div ref={stageRef} tabIndex={-1} className="flex min-h-0 flex-1 outline-none">
          <SlideStage
            key={deckKey}
            ref={stageHandleRef}
            slides={slideDeck.slides}
            css={slideDeck.css}
            externalScripts={slideDeck.external_scripts}
            editable={stageEditable}
            onAsk={stageEditable && onAskTellr ? handleAskTellr : undefined}
            layoutTools={handLayoutTools}
            onCommitText={handleCommitText}
            onEditingChange={handleEditingChange}
            onHoldChange={(held) => {
              boxHeldRef.current = held;
            }}
            onActivity={onStageActivity}
            onRetryConflict={handleRetryConflict}
            onNotice={(message) => showToast(message, 'info')}
          />
        </div>
        <FeedbackDrawer
          findings={currentFindings}
          hasUnseen={currentFindings.some(f => f.status !== 'fixed' && !seen.has(f.id))}
          callbacks={{ ...callbacks, onDismissFinding: handleDismiss }}
          actionsDisabled={insertDisabled}
          speakerNotes={currentSlide?.speaker_notes ?? ''}
          talkTrack={currentSlide?.talk_track ?? ''}
          slideKey={currentSlide?.slide_id}
          onSaveNotes={
            readOnly || !sessionId || !onSlideChange || !currentSlide
              ? undefined
              : (fields) => handleSaveNotes(currentIndex, currentSlide.slide_id, fields)
          }
        />
      </div>
    </div>
  );
});

ViewerBody.displayName = 'ViewerBody';

export const SlideViewer = forwardRef<SlideViewerHandle, SlideViewerProps>(
  ({ slideDeck, ...rest }, ref) => {
    if (!slideDeck || slideDeck.slides.length === 0) {
      return (
        <div
          data-testid="slide-viewer-empty"
          className="flex flex-1 items-center justify-center"
        >
          {/* Copy preserved from the pre-viewer SlidePanel empty state: this
              workstream replaced the slide surface, not its wording. */}
          <div className="text-center text-muted-foreground">
            <p className="text-lg font-medium">No slides yet</p>
            <p className="mt-2 text-sm">Send a message to generate slides</p>
          </div>
        </div>
      );
    }
    return (
      <ViewerProvider slideCount={slideDeck.slides.length}>
        <ViewerBody ref={ref} slideDeck={slideDeck} {...rest} />
      </ViewerProvider>
    );
  }
);

SlideViewer.displayName = 'SlideViewer';
