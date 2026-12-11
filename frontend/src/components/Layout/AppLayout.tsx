import React, { useState, useCallback, useRef, useEffect, useMemo } from 'react';
import { useParams, useNavigate } from 'react-router-dom';
import type { SlideDeck, Slide, StageElementRef, StageSlideContext } from '../../types/slide';
import { ChatPanel, type ChatPanelHandle } from '../ChatPanel/ChatPanel';
import { SlideViewer, type SlideViewerHandle } from '../SlideViewer/SlideViewer';
import { syntheticSlideId } from '../SlideViewer/newSlides';
import { SpecView } from '../SpecView/SpecView';
import { useDeckExport } from '../../hooks/useDeckExport';
import { useImageGenerationOptions } from '../../hooks/useImageGenerationOptions';
import { AgentConfigBar } from '../AgentConfigBar/AgentConfigBar';
import { ProfileList } from '../config/ProfileList';
import { DeckPromptList } from '../config/DeckPromptList';
import { SlideStyleList } from '../config/SlideStyleList';
import { DesignSystemLibrary } from '../config/DesignSystemLibrary';
import { SessionHistory } from '../History/SessionHistory';
import { SaveAsDialog } from '../History/SaveAsDialog';
import { ImageLibrary } from '../ImageLibrary/ImageLibrary';
import { HelpPage } from '../Help';
import { SettingsPage } from '../config/SettingsPage';
import { UpdateBanner } from '../UpdateBanner';
import { SavePointDropdown, PreviewBanner, RevertConfirmModal } from '../SavePoints';
import type { SavePointVersion } from '../SavePoints';
import { DeckContributorsManager } from '../DeckContributorsManager';
import { FeedbackButton } from '../Feedback/FeedbackButton';
import { SurveyModal } from '../Feedback/SurveyModal';
import { useSurveyTrigger } from '../../hooks/useSurveyTrigger';
import { useSession } from '../../contexts/SessionContext';
import { useGeneration } from '../../contexts/GenerationContext';
import { ProfileProvider } from '../../contexts/ProfileContext';
import { useVersionCheck } from '../../hooks/useVersionCheck';
import { useToast } from '../../contexts/ToastContext';
import { useGoogleOAuthPopup } from '../../hooks/useGoogleOAuthPopup';
import { api, htmlitFileUrl, type HtmlitDeckInfo } from '../../services/api';
import { HtmlitDeckFrame } from '../HtmlitDeck/HtmlitDeckFrame';
import { HtmlitStoryView } from '../HtmlitDeck/HtmlitStoryView';
import { openHtmlitPresenter } from '../HtmlitDeck/presentBridge';
import { configApi } from '../../api/config';
import { applyFindingRequest, discussFindingRequest } from '../../utils/findingText';
import { Button } from '@/ui/button';
import { SidebarProvider, SidebarInset } from '@/ui/sidebar';
import { AppSidebar } from './app-sidebar';
import { PageHeader } from './page-header';
import { SimplePageHeader } from './simple-page-header';
import { GenieDataButton } from './GenieDataButton';
import { ConfirmDialog } from '../ConfirmDialog';
import { GraphVersionStatus } from '../Conversation/GraphVersionStatus';
import { MixedReleaseWarning } from '../Conversation/MixedReleaseWarning';

type ViewMode = 'main' | 'profiles' | 'deck_prompts' | 'design_systems' | 'slide_styles' | 'images' | 'settings' | 'history' | 'help';

interface AppLayoutProps {
  initialView?: ViewMode;
  viewOnly?: boolean;
}

/**
 * E0 — pure helper for handleSlideReady.  Exported for unit testing only.
 *
 * Inserts `newSlide` at the correct ascending-index position in `slides`.
 * If a slide with the same `index` already exists it is replaced in place.
 * A later-arriving lower-index slide must appear BEFORE a higher-index one —
 * this is what makes incremental rendering display the deck in the correct order
 * even when the graph's reorder buffer releases slides out of sequence.
 *
 * Sabotage target (E0 unit test):
 *   Replace the `findIndex(s => s.index > newSlide.index)` branch with a
 *   simple `push`.  Out-of-order arrival then produces arrival-order output
 *   rather than ascending order, and the unit test goes red.
 */
export function _insertSlideAscending<T extends { index: number }>(
  slides: T[],
  newSlide: T,
): T[] {
  const result = [...slides];
  const existingIdx = result.findIndex(s => s.index === newSlide.index);
  if (existingIdx >= 0) {
    result[existingIdx] = newSlide;
  } else {
    const insertIdx = result.findIndex(s => s.index > newSlide.index);
    if (insertIdx < 0) result.push(newSlide);
    else result.splice(insertIdx, 0, newSlide);
  }
  return result;
}

/**
 * E2b — pure helper for the "agentic deck review in progress" flag.
 * Exported for unit testing only.
 *
 * The deck reviewer is the ONLY work left after every position has been
 * released; once all slides are out and the turn is still running, the
 * graph topology guarantees the only remaining node is deck_reviewer.
 *
 * Null guard: deckSpec is null until the architect has run, and is absent
 * on client-side decks.  A null/undefined specSlideCount returns false so
 * the flag stays off on a fresh session or a specless deck.
 *
 * Zero guard: if specSlideCount === 0 and releasedCount === 0, both sides
 * match but nothing has been released, so the flag must stay off.
 *
 * Sabotage target (E2b unit test):
 *   Replace `&& isGenerating` with `&& !isGenerating`.  The "on while turn
 *   is still open" and "off when turn completes" assertions both invert and
 *   go red.
 */
export function _isReviewInProgress(
  releasedCount: number,
  specSlideCount: number | null,
  isGenerating: boolean,
): boolean {
  if (specSlideCount === null) return false;
  if (releasedCount === 0) return false;
  return releasedCount === specSlideCount && isGenerating;
}

export const AppLayout: React.FC<AppLayoutProps> = ({ initialView = 'help', viewOnly = false }) => {
  const { sessionId: urlSessionId } = useParams<{ sessionId?: string }>();
  const navigate = useNavigate();
  const [slideDeck, setSlideDeck] = useState<SlideDeck | null>(null);
  // E0: tracks which slide positions have been released via slide_ready events in the
  // current turn.  Resets when a new generation starts.  E2b reads this alongside
  // isGenerating from GenerationContext: releasedPositions.size === deckSpec.slides.length && isGenerating
  const [releasedPositions, setReleasedPositions] = useState<Set<number>>(new Set());
  const [rawHtml, setRawHtml] = useState<string | null>(null);
  const [viewMode, setViewMode] = useState<ViewMode>(initialView);
  const [showSaveDialog, setShowSaveDialog] = useState(false);
  const [showShareDialog, setShowShareDialog] = useState(false);
  const [lastSavedTime, setLastSavedTime] = useState<Date | null>(null);
  const [sessionsRefreshKey, setSessionsRefreshKey] = useState<number>(0);
  const [exportStatus, setExportStatus] = useState<string | null>(null);
  const [isDuplicating, setIsDuplicating] = useState(false);
  const [isStartingLatest, setIsStartingLatest] = useState(false);
  const isDuplicatingRef = useRef(false);
  // Save Points / versioning
  const [versions, setVersions] = useState<SavePointVersion[]>([]);
  const [currentVersion, setCurrentVersion] = useState<number | null>(null);
  const [previewVersion, setPreviewVersion] = useState<number | null>(null);
  const [previewDeck, setPreviewDeck] = useState<SlideDeck | null>(null);
  const [previewDescription, setPreviewDescription] = useState<string>('');
  const [previewMessages, setPreviewMessages] = useState<import('../../types/message').Message[] | null>(null);
  const [showRevertModal, setShowRevertModal] = useState(false);
  const [revertTargetVersion, setRevertTargetVersion] = useState<number | null>(null);
  const [showDuplicateConfirm, setShowDuplicateConfirm] = useState(false);
  const chatPanelRef = useRef<ChatPanelHandle>(null);
  const slideViewerRef = useRef<SlideViewerHandle>(null);
  const slideDeckRef = useRef(slideDeck);
  slideDeckRef.current = slideDeck;
  const deckVersionRef = useRef<number>(0);
  // Separate counter for reorder staleness guard — must NOT alias deckVersionRef
  // (which is reserved exclusively for server-version gating in setSlideDeckGated).
  const deckEditCounterRef = useRef<number>(0);

  const loadVersionsRef = useRef<(() => Promise<void>) | null>(null);

  const setSlideDeckGated = useCallback((newDeck: SlideDeck, serverVersion?: number, force = false) => {
    if (!force && serverVersion != null && serverVersion < deckVersionRef.current) {
      console.log(`[deckVersionGuard] Rejected stale deck: server v${serverVersion} < local v${deckVersionRef.current}`);
      return;
    }
    const versionBumped = serverVersion != null && serverVersion > deckVersionRef.current;
    if (serverVersion != null) {
      deckVersionRef.current = serverVersion;
    }
    // A deck always carries a slides list, so no reader can crash on a partial response.
    setSlideDeck(Array.isArray(newDeck.slides) ? newDeck : { ...newDeck, slides: [] });
    // Refresh version list whenever deck version bumps (covers reorder, delete, duplicate)
    if (versionBumped || force) {
      loadVersionsRef.current?.();
    }
  }, []);

  // E0: incremental slide delivery — called by ChatPanel on each slide_ready event.
  // Inserts the released slide at the correct ascending-position slot in slideDeck,
  // creating a minimal deck when slideDeck is null (first slide of a fresh build).
  // One list of slides, updated in place — no parallel pending-slides structure.
  const handleSlideReady = useCallback((position: number, html: string, scripts: string) => {
    setReleasedPositions(prev => {
      const next = new Set(prev);
      next.add(position);
      return next;
    });
    const newSlide: Slide = {
      index: position,
      slide_id: syntheticSlideId(position),
      html,
      scripts,
    };
    setSlideDeck(prev => {
      if (!prev) {
        return {
          title: '',
          slide_count: 1,
          css: '',
          external_scripts: [],
          scripts: '',
          slides: [newSlide],
        };
      }
      const slides = _insertSlideAscending(prev.slides, newSlide);
      return { ...prev, slides, slide_count: slides.length };
    });
  }, []);

  const {
    sessionTitle,
    sessionId,
    experimentUrl,
    graphVersion,
    activeGraphVersion,
    isGraphVersionOlder,
    collaborationHistory,
    collaborationHistoryFailed,
    isSessionPersisted,
    createNewSession,
    markSessionPersisted,
    switchSession,
    renameSession,
    setConversationGraphVersion,
    storedDeckMode,
    selectedDeckMode,
  } = useSession();
  // Legacy decks have no graph version or release-mix status to show.
  const isLegacyDeck = (storedDeckMode ?? selectedDeckMode) === 'legacy';
  const imageGenerationOptions = useImageGenerationOptions();
  const imageGenerationAvailable = imageGenerationOptions?.available === true && !isLegacyDeck;
  const { isGenerating } = useGeneration();
  /** Ref-tracked sessionId so the URL effect guard doesn't need sessionId as a dep (which would cause it to re-fire when switchSession internally calls setSessionId). */
  const sessionIdRef = useRef(sessionId);
  sessionIdRef.current = sessionId;
  const { updateAvailable, latestVersion, updateType, dismissed, dismiss } = useVersionCheck();
  const { showToast } = useToast();
  // The built html-it deck behind this session (null for a slides deck). Re-read when a turn ends,
  // because a turn may have built a new version.
  const [htmlit, setHtmlit] = useState<HtmlitDeckInfo | null>(null);
  const htmlitFrameRef = useRef<HTMLIFrameElement>(null);
  useEffect(() => {
    if (!sessionId) {
      setHtmlit(null);
      return;
    }
    if (isGenerating) return;
    let cancelled = false;
    // Wrapped in a promise chain so a synchronous failure also lands in the catch.
    Promise.resolve()
      .then(() => api.getSlides(sessionId))
      .then((result) => {
        if (!cancelled) setHtmlit(result?.htmlit ?? null);
      })
      .catch(() => {
        if (!cancelled) setHtmlit(null);
      });
    return () => {
      cancelled = true;
    };
  }, [sessionId, isGenerating]);
  const { openOAuthPopup } = useGoogleOAuthPopup();
  const { showSurvey, closeSurvey, onGenerationComplete, onGenerationStart } = useSurveyTrigger();

  // Editing lock state (default false until acquire succeeds)
  const [editingLockHolder, setEditingLockHolder] = useState<string | null>(null);
  const [isLockHolder, setIsLockHolder] = useState(false);
  const lockSessionRef = useRef<string | null>(null);
  const currentUserEmailRef = useRef<string | null>(null);
  const lastActivityRef = useRef<number>(Date.now());
  const IDLE_TIMEOUT_MS = 5 * 60 * 1000;

  // Fetch current user email once for lock comparison
  useEffect(() => {
    fetch('/api/user/current').then(r => r.json()).then(data => {
      currentUserEmailRef.current = data.username || null;
    }).catch(() => {});
  }, []);

  // Typing, keys and wheel inside the editable slide frame never reach the window listeners below;
  // the stage reports them instead (SlideViewer onStageActivity).
  const markStageActivity = useCallback(() => { lastActivityRef.current = Date.now(); }, []);

  // Track user activity (mouse, keyboard, scroll) to detect idle
  useEffect(() => {
    const markActive = () => { lastActivityRef.current = Date.now(); };
    window.addEventListener('mousemove', markActive);
    window.addEventListener('keydown', markActive);
    window.addEventListener('scroll', markActive, true);
    return () => {
      window.removeEventListener('mousemove', markActive);
      window.removeEventListener('keydown', markActive);
      window.removeEventListener('scroll', markActive, true);
    };
  }, []);

  // Main lock lifecycle: acquire on open, heartbeat, idle release, poll status.
  // Skipped entirely for unshared sessions (no contributors) to avoid idle API traffic.
  useEffect(() => {
    if (!sessionId || initialView !== 'main') return;

    // New session (no URL session ID) — not persisted to DB yet, so no lock needed.
    if (!urlSessionId) {
      setIsLockHolder(true);
      setEditingLockHolder(null);
      return;
    }

    const isViewer = false;
    let cancelled = false;

    const isSelf = (status: { locked_by_email?: string | null }) =>
      lockSessionRef.current === sessionId ||
      (currentUserEmailRef.current != null && status.locked_by_email === currentUserEmailRef.current);

    const applyStatus = (status: { locked: boolean; locked_by: string | null; locked_by_email?: string | null }) => {
      if (!status.locked) {
        if (lockSessionRef.current === sessionId) lockSessionRef.current = null;
        setIsLockHolder(!isViewer);
        setEditingLockHolder(null);
      } else if (isSelf(status)) {
        lockSessionRef.current = sessionId;
        setIsLockHolder(true);
        setEditingLockHolder(null);
      } else {
        setIsLockHolder(false);
        setEditingLockHolder(isViewer ? null : status.locked_by);
      }
    };

    const tryAcquire = async () => {
      if (isViewer) return;
      try {
        const result = await api.acquireEditingLock(sessionId);
        if (!cancelled) {
          if (result.acquired) {
            lockSessionRef.current = sessionId;
            setIsLockHolder(true);
            setEditingLockHolder(null);
          } else {
            setIsLockHolder(false);
            setEditingLockHolder(result.locked_by);
          }
        }
      } catch { /* ignore */ }
    };

    const timers: ReturnType<typeof setInterval>[] = [];

    // Check if session is shared before starting lock polling
    configApi.listDeckContributors(sessionId).then(({ contributors }) => {
      if (cancelled) return;

      if (contributors.length === 0) {
        // Unshared session — no contention possible, grant lock immediately
        setIsLockHolder(true);
        setEditingLockHolder(null);
        return;
      }

      // Shared session — full lock lifecycle
      tryAcquire();

      timers.push(setInterval(async () => {
        if (cancelled) return;

        if (!isViewer && lockSessionRef.current === sessionId) {
          const idleMs = Date.now() - lastActivityRef.current;
          if (idleMs >= IDLE_TIMEOUT_MS) {
            try { await api.releaseEditingLock(sessionId); } catch { /* ignore */ }
            lockSessionRef.current = null;
            setIsLockHolder(true);
            setEditingLockHolder(null);
            return;
          }
          try { await api.heartbeatEditingLock(sessionId); } catch { /* ignore */ }
        }

        try {
          const status = await api.getEditingLockStatus(sessionId);
          if (cancelled) return;

          applyStatus(status);

          if (!isViewer && !status.locked && lockSessionRef.current !== sessionId) {
            const idleMs = Date.now() - lastActivityRef.current;
            if (idleMs < IDLE_TIMEOUT_MS) {
              await tryAcquire();
            }
          }
        } catch { /* ignore */ }
      }, 10_000));

    }).catch(() => {
      // If contributor check fails, fall back to full lock lifecycle for safety
      if (cancelled) return;
      tryAcquire();

      timers.push(setInterval(async () => {
        if (cancelled) return;

        if (!isViewer && lockSessionRef.current === sessionId) {
          const idleMs = Date.now() - lastActivityRef.current;
          if (idleMs >= IDLE_TIMEOUT_MS) {
            try { await api.releaseEditingLock(sessionId); } catch { /* ignore */ }
            lockSessionRef.current = null;
            setIsLockHolder(true);
            setEditingLockHolder(null);
            return;
          }
          try { await api.heartbeatEditingLock(sessionId); } catch { /* ignore */ }
        }

        try {
          const status = await api.getEditingLockStatus(sessionId);
          if (cancelled) return;
          applyStatus(status);

          if (!isViewer && !status.locked && lockSessionRef.current !== sessionId) {
            const idleMs = Date.now() - lastActivityRef.current;
            if (idleMs < IDLE_TIMEOUT_MS) {
              await tryAcquire();
            }
          }
        } catch { /* ignore */ }
      }, 10_000));
    });

    return () => {
      cancelled = true;
      timers.forEach(t => clearInterval(t));
      if (lockSessionRef.current === sessionId) {
        api.releaseEditingLock(sessionId);
        lockSessionRef.current = null;
      }
    };
  }, [sessionId, initialView, urlSessionId]);

  // Release lock on page unload (tab close, refresh)
  useEffect(() => {
    const handleUnload = () => {
      if (lockSessionRef.current) {
        api.releaseEditingLock(lockSessionRef.current);
        lockSessionRef.current = null;
      }
    };
    window.addEventListener('beforeunload', handleUnload);
    return () => window.removeEventListener('beforeunload', handleUnload);
  }, []);

  // Sync viewMode when initialView changes (e.g. route change)
  useEffect(() => {
    setViewMode(initialView);
  }, [initialView]);

  // Allow the app tour to navigate back to the main view via a custom DOM event
  useEffect(() => {
    const handler = () => {
      setViewMode('main');
      navigate('/');
    };
    window.addEventListener('tour:navigate-main', handler);
    return () => window.removeEventListener('tour:navigate-main', handler);
  }, [navigate]);

  // Allow the app tour to load a pre-built demo deck via a custom DOM event
  useEffect(() => {
    const handler = (e: Event) => {
      const { sessionId } = (e as CustomEvent).detail;
      if (sessionId) {
        setViewMode('main');
        navigate(`/sessions/${sessionId}/edit`);
      }
    };
    window.addEventListener('tour:load-demo-deck', handler);
    return () => window.removeEventListener('tour:load-demo-deck', handler);
  }, [navigate]);

  // Tour finished: leave the demo session in the UI, then the tour deletes it in the background
  useEffect(() => {
    const handler = (e: Event) => {
      const { sessionId: deletedId } = (e as CustomEvent<{ sessionId: string }>).detail;
      if (!deletedId) return;

      const viewingDeleted = urlSessionId === deletedId || sessionId === deletedId;
      if (viewingDeleted) {
        api.releaseEditingLock(deletedId);
        const leaveSessionRoute = urlSessionId === deletedId;
        if (leaveSessionRoute) {
          navigate('/', { replace: true });
        }
        const resetWorkspace = () => {
          createNewSession();
          setSlideDeck(null);
          setRawHtml(null);
          setLastSavedTime(null);
          deckVersionRef.current = 0;
        };
        // Defer reset until after the URL drops /sessions/:id so the restore effect does not reload the demo row (often 0 slides if phase 2 never ran).
        if (leaveSessionRoute) {
          setTimeout(resetWorkspace, 0);
        } else {
          resetWorkspace();
        }
      }
    };
    window.addEventListener('tour:demo-session-deleted', handler);
    return () => window.removeEventListener('tour:demo-session-deleted', handler);
  }, [navigate, createNewSession, urlSessionId, sessionId]);

  // After tour demo DELETE completes — refetch session lists (sidebar / history). Must run after server removal, not when the tour ends.
  useEffect(() => {
    const handler = () => setSessionsRefreshKey(k => k + 1);
    window.addEventListener('tour:sessions-list-refresh', handler);
    return () => window.removeEventListener('tour:sessions-list-refresh', handler);
  }, []);

  // Fetch a session and apply its deck to the workspace. Shared by the URL-restore effect and the
  // explicit tour refresh below, so both yield the same deck shape (findings, deck_spec, verification).
  const loadSessionFromServer = useCallback(async (id: string, isCancelled: () => boolean) => {
    // Fetch session info first so we can pass it to switchSession as existingSessionInfo
    // to avoid a second getSession call.
    const sessionInfo = await api.getSession(id);
    if (isCancelled()) return;

    const { slideDeck: restoredDeck, rawHtml: restoredRawHtml, htmlit: restoredHtmlit } = await switchSession(
      id,
      {
        title: sessionInfo.title,
        has_slide_deck: sessionInfo.has_slide_deck,
        experiment_url: sessionInfo.experiment_url,
        graph_version: sessionInfo.graph_version,
        active_graph_version: sessionInfo.active_graph_version,
        is_older_than_active: sessionInfo.is_older_than_active,
        deck_mode: sessionInfo.deck_mode,
      },
      isCancelled,
    );
    if (!isCancelled()) {
      if (restoredDeck) {
        setSlideDeckGated(restoredDeck, (restoredDeck as SlideDeck)?.version, true);
      } else {
        setSlideDeck(null);
      }
      setHtmlit(restoredHtmlit);
      setRawHtml(restoredRawHtml);
      setLastSavedTime(new Date());
      setViewMode('main');
    }
  }, [switchSession, setSlideDeckGated]);

  // After a tour stage adds slides+messages, reload the deck (and ChatPanel reloads its messages)
  useEffect(() => {
    const handler = (e: Event) => {
      const { sessionId: sid } = (e as CustomEvent).detail;
      if (!sid) return;
      if (sid !== sessionIdRef.current) {
        navigate(`/sessions/${sid}/edit`, { replace: true });
        return;
      }
      // Same session: reload its deck in place. A route bounce would not re-fetch (the restore
      // effect's guard skips a loaded deck). ChatPanel reloads its own messages on this event.
      // Cancelled if the session changes mid-load (endDemo -> createNewSession on Skip/finish), so a
      // slow refresh cannot re-commit the deleted demo session over the fresh workspace.
      loadSessionFromServer(sid, () => api.getCurrentSessionId() !== sid).catch(err =>
        console.error('Failed to refresh tour session:', err));
    };
    window.addEventListener('tour:refresh-session', handler);
    return () => window.removeEventListener('tour:refresh-session', handler);
  }, [navigate, loadSessionFromServer]);

  // When URL has sessionId, restore that session (load deck if we don't have it yet).
  // sessionId is intentionally NOT in deps — we use sessionIdRef.current in the guard instead.
  // This prevents the effect from re-firing when switchSession internally calls setSessionId,
  // which would cancel the in-flight load and trigger another one, causing chat to reload 3×.
  useEffect(() => {
    if (!urlSessionId) return;
    if (urlSessionId === sessionIdRef.current && slideDeckRef.current != null) return;
    let cancelled = false;
    (async () => {
      try {
        await loadSessionFromServer(urlSessionId, () => cancelled);
      } catch (err: unknown) {
        if (!cancelled && err && typeof err === 'object' && 'status' in err) {
          const status = (err as { status: number }).status;
          if (status === 404) {
            showToast('Session not found', 'error');
            navigate('/help');
            return;
          }
          if (status === 403) {
            showToast('You no longer have access to this presentation', 'error');
            setSlideDeck(null);
            setRawHtml(null);
            navigate('/history', { replace: true });
            return;
          }
        }
        console.error('Failed to restore session from URL:', err);
      }
    })();
    return () => { cancelled = true; };
  }, [urlSessionId, showToast, navigate, loadSessionFromServer]);

  // Load save point versions when session or deck changes
  const loadVersions = useCallback(async () => {
    if (!sessionId) {
      setVersions([]);
      setCurrentVersion(null);
      return;
    }
    try {
      const { versions: v, current_version: cv } = await api.listVersions(sessionId);
      setVersions(v);
      setCurrentVersion(cv);
    } catch (err) {
      console.warn('Failed to list versions:', err);
      setVersions([]);
      setCurrentVersion(null);
    }
  }, [sessionId]);
  loadVersionsRef.current = loadVersions;

  useEffect(() => {
    loadVersions();
  }, [loadVersions]);

  // Clear preview when leaving session or switching deck
  useEffect(() => {
    setPreviewVersion(null);
    setPreviewDeck(null);
    setPreviewDescription('');
    deckVersionRef.current = 0;
  }, [sessionId]);

  const handleSendMessage = useCallback((content: string, slideContext?: { indices: number[]; slide_htmls: string[] }) => {
    chatPanelRef.current?.sendMessage(content, slideContext);
  }, []);

  // Ask Tellr: an ordinary Agent chat turn that also carries what the user pointed at.
  const handleAskTellr = useCallback((message: string, stageElements: StageElementRef[]) => {
    chatPanelRef.current?.sendMessage(message, undefined, { stageElements });
  }, []);

  const handleSessionRestore = useCallback(
    (restoredSessionId: string) => {
      navigate(`/sessions/${restoredSessionId}/edit`);
    },
    [navigate],
  );

  // Handle title change from header
  const handleTitleChange = useCallback(async (newTitle: string) => {
    try {
      await renameSession(newTitle);
      setLastSavedTime(new Date());
      if (slideDeck) {
        setSlideDeck({ ...slideDeck, title: newTitle });
      }
      setSessionsRefreshKey(prev => prev + 1);
    } catch (err) {
      console.error('Failed to update title:', err);
      alert('Failed to update title');
    }
  }, [renameSession, slideDeck]);

  // Interrupt generation: the server's deck after a rollback replaces whatever the viewer showed mid-turn.
  // Forced, because it can be older than the mid-turn view. With no deck, reset the version guard as
  // handleNewSession does, or the next first generation's version-1 deck would be rejected.
  const handleDeckRestored = useCallback((deck: SlideDeck | null) => {
    if (deck) {
      setSlideDeckGated(deck, deck.version, true);
    } else {
      deckVersionRef.current = 0;
      setSlideDeck(null);
    }
  }, [setSlideDeckGated]);

  const handleNewSession = useCallback(async () => {
    deckVersionRef.current = 0;
    setSlideDeck(null);
    setRawHtml(null);
    setLastSavedTime(null);
    const newId = createNewSession();
    setViewMode('main');
    try {
      const created = await api.createSession({ sessionId: newId, graphCapable: true });
      markSessionPersisted();
      setConversationGraphVersion(created);
      setSessionsRefreshKey(prev => prev + 1);
      navigate(`/sessions/${newId}/edit`);
    } catch (err) {
      console.error('Failed to create session:', err);
      showToast('Failed to create a new session', 'error');
    }
  }, [createNewSession, markSessionPersisted, navigate, setConversationGraphVersion, showToast]);

  const ensureGraphCapableRoot = useCallback(async (): Promise<boolean> => {
    if (!sessionId) return false;

    try {
      const created = await api.createSession({ sessionId, graphCapable: true });
      markSessionPersisted();
      setConversationGraphVersion(created);
      setSessionsRefreshKey(prev => prev + 1);
      navigate(`/sessions/${created.session_id}/edit`, { replace: true });
      return true;
    } catch (err) {
      console.error('Failed to create graph-capable root session:', err);
      showToast('Failed to create a new session', 'error');
      return false;
    }
  }, [markSessionPersisted, navigate, sessionId, setConversationGraphVersion, showToast]);

  const handleStartLatest = useCallback(async () => {
    setIsStartingLatest(true);
    try {
      const latest = await api.createSession({ graphCapable: true });
      const restored = await switchSession(latest.session_id, latest);
      setSlideDeck(restored.slideDeck);
      setHtmlit(restored.htmlit);
      setRawHtml(restored.rawHtml);
      setLastSavedTime(new Date());
      setSessionsRefreshKey(prev => prev + 1);
      setViewMode('main');
      navigate(`/sessions/${latest.session_id}/edit`);
    } catch (err) {
      console.error('Failed to start latest conversation:', err);
      showToast('Failed to start the latest conversation', 'error');
    } finally {
      setIsStartingLatest(false);
    }
  }, [navigate, showToast, switchSession]);

  const handleSaveAs = useCallback(async (title: string) => {
    try {
      await renameSession(title);
      setShowSaveDialog(false);
      setLastSavedTime(new Date());
      setSessionsRefreshKey((k) => k + 1);
    } catch (err) {
      console.error('Failed to save session:', err);
      alert('Failed to save session name');
    }
  }, [renameSession]);

  const handleShare = useCallback(() => {
    if (!sessionId) return;
    setShowShareDialog(true);
  }, [sessionId]);

  const handleCopyLink = useCallback(() => {
    if (!sessionId) return;
    const viewUrl = `${window.location.origin}/sessions/${sessionId}/view`;
    navigator.clipboard.writeText(viewUrl).then(
      () => showToast('Link copied to clipboard', 'success'),
      () => showToast('Failed to copy link', 'error')
    );
  }, [sessionId, showToast]);

  const performDuplicate = useCallback(async () => {
    if (!sessionId || !slideDeck) return;
    if (isDuplicatingRef.current) return;
    isDuplicatingRef.current = true;
    try {
      setIsDuplicating(true);
      const result = await api.duplicateSession(sessionId, {
        versionNumber: previewVersion ?? undefined,
      });
      setSessionsRefreshKey((k) => k + 1);
      showToast(`Created "${result.title}"`, 'success');
      navigate(`/sessions/${result.session_id}/edit`);
    } catch (err) {
      console.error('Failed to duplicate deck:', err);
      const message = err && typeof err === 'object' && 'message' in err
        ? String((err as { message: string }).message)
        : 'Failed to duplicate deck';
      showToast(message, 'error');
    } finally {
      isDuplicatingRef.current = false;
      setIsDuplicating(false);
    }
  }, [sessionId, slideDeck, previewVersion, navigate, showToast]);

  const handleDuplicateClick = useCallback(() => {
    if (!sessionId || !slideDeck) return;
    if (
      previewVersion != null
      && currentVersion != null
      && previewVersion < currentVersion
    ) {
      setShowDuplicateConfirm(true);
      return;
    }
    void performDuplicate();
  }, [sessionId, slideDeck, previewVersion, currentVersion, performDuplicate]);

  // Save Points: preview a version
  const handlePreviewVersion = useCallback(async (versionNumber: number) => {
    if (!sessionId) return;
    try {
      const result = await api.previewVersion(sessionId, versionNumber);
      setPreviewVersion(result.version_number);
      setPreviewDeck(result.deck);
      setPreviewDescription(result.description || '');
      // Map backend chat_history to Message[] for preview
      const chatHistory = result.chat_history;
      if (Array.isArray(chatHistory) && chatHistory.length > 0) {
        setPreviewMessages(chatHistory.map((m: any) => ({
          role: m.role || 'assistant',
          content: m.content || '',
          timestamp: m.created_at || new Date().toISOString(),
        })));
      } else {
        setPreviewMessages(null);
      }
    } catch (err) {
      console.error('Failed to preview version:', err);
      showToast('Failed to load version', 'error');
    }
  }, [sessionId, showToast]);

  const handleRevertClick = useCallback(() => {
    if (previewVersion == null) return;
    setRevertTargetVersion(previewVersion);
    setShowRevertModal(true);
  }, [previewVersion]);

  const handlePreviewCancel = useCallback(() => {
    setPreviewVersion(null);
    setPreviewDeck(null);
    setPreviewDescription('');
    setPreviewMessages(null);
  }, []);

  const handleRevertConfirm = useCallback(async () => {
    if (!sessionId || revertTargetVersion == null || !isLockHolder) return;

    try {
      const result = await api.restoreVersion(sessionId, revertTargetVersion);
      setSlideDeckGated(result.deck, undefined, true);
      setPreviewVersion(null);
      setPreviewDeck(null);
      setPreviewDescription('');
      setPreviewMessages(null);
      setShowRevertModal(false);
      setRevertTargetVersion(null);
      setLastSavedTime(new Date());
      setSessionsRefreshKey((k) => k + 1);
      // A restore can put back an html-it deck's story (a new story version), and the frame is
      // keyed on that version, so re-read the html-it block. The restore itself already
      // succeeded: a failed re-read keeps the current frame rather than reporting a failed revert.
      try {
        const slides = await api.getSlides(sessionId);
        setHtmlit(slides?.htmlit ?? null);
      } catch (readErr) {
        console.error('Failed to re-read the html-it deck after a revert:', readErr);
      }
      await loadVersions();
    } catch (err) {
      console.error('Failed to revert:', err);
      showToast('Failed to revert to version', 'error');
    }
  }, [sessionId, revertTargetVersion, isLockHolder, loadVersions, showToast]);

  const handleVerificationComplete = useCallback(async () => {
    if (!sessionId) return;
    try {
      await api.syncVersionVerification(sessionId);
      const { versions: v, current_version: cv } = await api.listVersions(sessionId);
      setVersions(v);
      setCurrentVersion(cv);
    } catch (err) {
      console.error('Failed to sync verification to save point:', err);
    }
  }, [sessionId]);

  const versionKey = previewVersion != null
    ? `preview-v${previewVersion}`
    : 'current';

  const effectiveReadOnly = !!previewVersion || viewOnly || !isLockHolder;
  const isReadOnly = effectiveReadOnly;

  const getTimeAgo = (date: Date) => {
    const seconds = Math.floor((new Date().getTime() - date.getTime()) / 1000);
    if (seconds < 60) return 'Just now';
    const minutes = Math.floor(seconds / 60);
    if (minutes < 60) return `${minutes}m ago`;
    const hours = Math.floor(minutes / 60);
    if (hours < 24) return `${hours}h ago`;
    const days = Math.floor(hours / 24);
    return `${days}d ago`;
  };

  // Generate subtitle for page header with status
  const getSubtitle = (): React.ReactNode | undefined => {
    if (!slideDeck) return undefined;
    const slideCount = `${slideDeck.slide_count} slide${slideDeck.slide_count !== 1 ? 's' : ''}`;
    const saved = lastSavedTime ? `Saved ${getTimeAgo(lastSavedTime)}` : null;

    return (
      <>
        {slideCount}
        {experimentUrl && (
          <>
            {' \u2022 '}
            <a href={experimentUrl} target="_blank" rel="noopener noreferrer" className="hover:underline text-primary">
              Agent Trace
            </a>
          </>
        )}
        {saved && ` \u2022 ${saved}`}
        {isGenerating && ' \u2022 Generating...'}
      </>
    );
  };

  const displayDeck = previewVersion != null && previewDeck ? previewDeck : slideDeck;

  // E2b: "agentic deck review in progress" flag.
  // True only while all slide positions have been released AND the turn is still
  // running — the only work left at that point is the whole-deck reviewer node.
  // Null guard: slideDeck?.deck_spec can be absent (client-side deck) or null
  // (specless / unparseable).  _isReviewInProgress returns false for null.
  const reviewInProgress = _isReviewInProgress(
    releasedPositions.size,
    slideDeck?.deck_spec?.slides.length ?? null,
    isGenerating,
  );

  const {
    handleExportPDF,
    handleExportPPTX,
    handleExportHtmlitPPTX,
    handleSaveAsHTML: handleExportHTML,
  } = useDeckExport({
    slideDeck: displayDeck,
    sessionId,
    onExportStatusChange: setExportStatus,
  });

  // The html-it deck's PowerPoint: one slide per topic, named for the deck.
  const handleExportHtmlitPptx = useCallback(
    () => handleExportHtmlitPPTX(htmlit?.title || 'slides'),
    [handleExportHtmlitPPTX, htmlit?.title],
  );

  // The html-it deck's PDF: the deck prints itself. Tellr's PDF export reads slide records, and an html-it deck has
  // none, so Tellr's menu item asks the deck frame (its host listener presses the deck's own PDF).
  const handleExportHtmlitPdf = useCallback(async () => {
    htmlitFrameRef.current?.contentWindow?.postMessage({ type: 'htmlit:host-cmd', cmd: 'pdf' }, '*');
  }, []);

  // The html-it deck's HTML: one file with its presenter inside, so it opens and presents from file://, named for the deck.
  const handleExportHtmlitHtml = useCallback(async () => {
    if (!sessionId) return;
    try {
      const response = await fetch(htmlitFileUrl(sessionId, 'deck_single_file.html'));
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      const url = URL.createObjectURL(await response.blob());
      const a = document.createElement('a');
      a.href = url;
      a.download = `${(htmlit?.title || 'deck').replace(/[^a-z0-9]+/gi, '_')}.html`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
    } catch (err) {
      console.error('[htmlit] HTML download failed:', err);
      showToast('Could not download the deck as HTML. Please try again.', 'error');
    }
  }, [sessionId, htmlit?.title, showToast]);

  // One Google Slides export for both deck kinds: a Tellr slides deck from its records, an html-it deck from its topics.
  const runGoogleSlidesExport = useCallback(async (kind: 'slides' | 'htmlit') => {
    if (!sessionId || (kind === 'slides' && !slideDeck)) return;
    try {
      const { authorized } = await api.checkGoogleSlidesAuth();
      if (!authorized) {
        setExportStatus('Waiting for Google authorization...');
        const authResult = await openOAuthPopup();
        if (!authResult) {
          setExportStatus(null);
          showToast('Google authorization was not completed. Please try again.', 'error');
          return;
        }
      }

      setExportStatus('Exporting to Google Slides…');
      const { presentation_url, totalSlides, succeeded, failures } = kind === 'htmlit'
        ? await api.exportHtmlitToGoogleSlides(sessionId)
        : await api.exportToGoogleSlides(
            sessionId,
            slideDeck ?? undefined,
            (_progress, _total, status) => setExportStatus(status || 'Exporting…')
          );
      setExportStatus(null);

      // Partial export must be loud: the uploaded deck is missing slides,
      // so name exactly which ones failed (persistent, with the link so the
      // user can still inspect what did make it).
      if (failures.length > 0) {
        console.warn('[google-slides] per-slide failures:', failures);
        const failedSlideNumbers = failures
          .map((f) => f.slide_index + 1)
          .sort((a, b) => a - b)
          .join(', ');
        const firstError = failures[0]?.error?.split('\n')[0] || 'unknown error';
        showToast(
          `Google Slides incomplete: only ${succeeded ?? '?'} of ${totalSlides ?? '?'} slides uploaded. ` +
            `Slide${failures.length > 1 ? 's' : ''} ${failedSlideNumbers} failed (${firstError}).`,
          'error',
          presentation_url
            ? { link: { text: 'Open partial deck', url: presentation_url } }
            : { persistent: true },
        );
        return;
      }

      if (!presentation_url) {
        showToast('Slides ready (no URL returned)', 'success');
        return;
      }
      // Try to auto-open the Slides URL in a new tab. Modern browsers
      // typically block `window.open` after the long await chain (the user
      // gesture from the click expires after a few seconds, and huashu
      // takes 20-30s). Detect block and fall back to a persistent toast
      // carrying a clickable link so the URL is never lost.
      const opened = window.open(presentation_url, '_blank');
      if (!opened || opened.closed || typeof opened.closed === 'undefined') {
        showToast('Slides ready', 'success', {
          link: { text: 'Open in Google Slides', url: presentation_url },
        });
      } else {
        showToast('Slides ready', 'success');
      }
    } catch (err) {
      console.error('Google Slides export failed:', err);
      setExportStatus(null);
      const msg = err instanceof Error ? err.message : 'Export to Google Slides failed';
      showToast(msg, 'error');
    }
  }, [sessionId, slideDeck, showToast, openOAuthPopup]);
  const handleExportGoogleSlides = useCallback(() => runGoogleSlidesExport('slides'), [runGoogleSlidesExport]);
  const handleExportHtmlitGoogleSlides = useCallback(() => runGoogleSlidesExport('htmlit'), [runGoogleSlidesExport]);

  // A line saved from the drawer or the presenter made a new story version: keep it, so the next save is not stale.
  const handleHtmlitLineVersion = useCallback((version: number) => {
    setHtmlit((current) => (current ? { ...current, version } : current));
  }, []);

  // A story edit can change the title and topics as well as the version: read the whole block again.
  // A failed read keeps the block that is showing. A read that answers after the person has moved to another
  // session is dropped, so it never shows the old session's deck.
  const refreshHtmlitBlock = useCallback(async () => {
    const sid = sessionId;
    if (!sid) return;
    try {
      const result = await api.getSlides(sid);
      if (sessionIdRef.current !== sid) return;
      setHtmlit(result?.htmlit ?? null);
    } catch {
      if (sessionIdRef.current !== sid) return;
      showToast('Could not reload the deck.', 'error');
    }
  }, [sessionId, showToast]);

  const handlePresent = useCallback(() => {
    if (htmlit) {
      // An html-it deck presents from its own presenter; never fall back to Tellr's presentation mode.
      const frame = htmlitFrameRef.current;
      if (!frame) {
        showToast('The deck is not loaded yet.', 'error');
        return;
      }
      // The presenter's "deck: linked" comes back to this tab, and opens this session again if the tab has moved on.
      const homePath = sessionId
        ? `/sessions/${encodeURIComponent(sessionId)}/${viewOnly ? 'view' : 'edit'}`
        : undefined;
      // canEdit: the presenter shows its Read aloud and notes editor, which saves through the deck frame.
      openHtmlitPresenter(
        frame,
        homePath ? { homePath, onBack: (path) => navigate(path), canEdit: !isReadOnly } : undefined,
      ).catch(
        (err: unknown) => {
          showToast(err instanceof Error ? err.message : 'Could not open the presenter.', 'error');
        },
      );
      return;
    }
    slideViewerRef.current?.openPresentationMode();
  }, [htmlit, showToast, sessionId, viewOnly, navigate, isReadOnly]);

  const handleViewChange = useCallback(
    (view: ViewMode) => {
      setViewMode(view);
      if (view === 'help') navigate('/help');
      else if (view === 'profiles') navigate('/profiles');
      else if (view === 'deck_prompts') navigate('/deck-prompts');
      else if (view === 'design_systems') navigate('/design-systems');
      else if (view === 'slide_styles') navigate('/slide-styles');
      else if (view === 'images') navigate('/images');
      else if (view === 'settings') navigate('/settings');
      else if (view === 'history') navigate('/history');
    },
    [navigate]
  );

  // Derive findings from the displayed deck.  get_slide_deck populates the
  // findings key on all three of its read paths (session_manager.py :1827,
  // :1916, :1943), so slideDeck.findings is never undefined on a deck returned
  // from the API.  Memoised so SlideViewer does not see a new array reference
  // on every render that does not change the deck.
  const stableFindings = useMemo(
    () => displayDeck?.findings ?? [],
    [displayDeck],
  );

  // Reorder handler — lifted from SlidePanel so SlideViewer can call it.
  const handleReorderSlides = useCallback(async (from: number, to: number) => {
    if (!displayDeck || !sessionId || isReadOnly) return;
    if (!sessionId) {
      alert('Session not initialized');
      return;
    }
    const newSlides = [...displayDeck.slides];
    const [moved] = newSlides.splice(from, 1);
    newSlides.splice(to, 0, moved);
    // Optimistic update
    setSlideDeckGated({ ...displayDeck, slides: newSlides }, displayDeck.version);
    const editId = ++deckEditCounterRef.current;
    try {
      const newOrder = newSlides.map((_, idx) =>
        displayDeck.slides.findIndex(s => s.slide_id === newSlides[idx].slide_id)
      );
      await api.reorderSlides(newOrder, sessionId);
      const result = await api.getSlides(sessionId);
      if (result.slide_deck && deckEditCounterRef.current === editId) {
        setSlideDeckGated(result.slide_deck, result.slide_deck.version);
      }
    } catch (error) {
      console.error('Failed to reorder slides:', error);
      const isVersionConflict =
        error instanceof Error && 'status' in error && (error as { status: unknown }).status === 409;
      if (isVersionConflict) {
        alert('This deck was modified by another user. Refreshing to latest version.');
        try {
          const result = await api.getSlides(sessionId);
          if (result.slide_deck) setSlideDeckGated(result.slide_deck, result.slide_deck.version, true);
        } catch (refreshErr) {
          console.error('Failed to refresh after conflict:', refreshErr);
        }
      } else {
        // Revert optimistic update
        setSlideDeckGated(displayDeck, displayDeck.version, true);
        alert('Failed to reorder slides');
      }
    }
  }, [displayDeck, sessionId, isReadOnly, setSlideDeckGated]);

  // Nav sidebar collapse is owned by SidebarProvider, which persists to the
  // `sidebar_state` cookie but never reads it back. Read it here so the nav
  // panel's collapsed state survives a reload like the chat panel's does.
  // Computed once per mount: the provider only consumes defaultOpen initially.
  const navSidebarDefaultOpen = useMemo(() => {
    const match = document.cookie.match(/(?:^|;\s*)sidebar_state=(true|false)/);
    return match ? match[1] === 'true' : true;
  }, []);

  // Collapsible panel state, persisted across reloads.
  const PANEL_STATE_KEY = 'tellr-panel-collapsed';
  const [collapsed, setCollapsed] = useState<{ nav: boolean; chat: boolean }>(() => {
    try {
      const raw = localStorage.getItem(PANEL_STATE_KEY);
      return raw ? { nav: false, chat: false, ...JSON.parse(raw) } : { nav: false, chat: false };
    } catch {
      return { nav: false, chat: false };
    }
  });
  useEffect(() => {
    try { localStorage.setItem(PANEL_STATE_KEY, JSON.stringify(collapsed)); } catch { /* non-fatal */ }
  }, [collapsed]);

  // Which panel the main view shows on the right: the slides, or the deck spec.
  //
  // LOCAL STATE, NOT A ViewMode MEMBER, AND NOT PERSISTED.
  //   - Not a ViewMode member, because ViewMode drives navigate() and a route
  //     change unmounts both the ChatPanel and the SlideViewer.  That is the
  //     hazard the chat-panel comment further down already warns about; adding
  //     'spec' to the union walks straight into it.
  //   - Not persisted (unlike `collapsed`), and the flag itself is never sent.
  //     The view is a HINT, never a mode: intent comes from language, so "tighten
  //     the arc" edits the spec and "make slide 5 bolder" edits the slide whichever
  //     panel is open.  Its one effect on a request is indirect: while Spec is
  //     shown no slide is on stage, so getStageSlide below omits `stage_slide`.
  const [showSpec, setShowSpec] = useState(false);

  // The slide on stage for the architect. Nothing is staged while the slides pane is hidden behind Spec
  // or the viewer shows a historical save-point preview.
  const getStageSlide = (): StageSlideContext | undefined =>
    showSpec || previewVersion != null ? undefined : slideViewerRef.current?.getStageSlide();

  // An html-it deck has no Spec view: it never saves the architect's plan
  // (`deck_spec_json`) by design, so Spec could only say "No deck spec yet".
  // The toggle is not rendered for it, and a deck that becomes html-it while
  // Spec is open goes back to the slides.
  const isHtmlitDeck = htmlit != null;
  useEffect(() => {
    if (isHtmlitDeck) setShowSpec(false);
  }, [isHtmlitDeck]);

  // App tour bridge: switch the main panel between Slides and Spec. On an
  // html-it deck the switch to 'spec' does nothing.
  useEffect(() => {
    const handler = (e: Event) => {
      const { view } = (e as CustomEvent<{ view?: 'slides' | 'spec' }>).detail ?? {};
      if (view === 'spec' && isHtmlitDeck) return;
      if (view === 'spec' || view === 'slides') setShowSpec(view === 'spec');
    };
    window.addEventListener('tour:show-view', handler);
    return () => window.removeEventListener('tour:show-view', handler);
  }, [isHtmlitDeck]);

  // The spec is read-only; every edit to it is conversational, so Discuss hands
  // the user to the conversation rather than opening an editor.  It expands the
  // chat if it is collapsed and does nothing else — in particular it sends no
  // message, so clicking it cannot mutate the deck or the spec.
  const handleDiscussSpec = useCallback(() => {
    setCollapsed((prev) => (prev.chat ? { ...prev, chat: false } : prev));
  }, []);

  // ── Finding action handlers ────────────────────────────────────────────────
  // The drawer calls these after its own internal state updates (dismiss updates
  // the dismissed set and seenState; apply/discuss pass through unchanged).

  // Apply: no dedicated backend endpoint today.  Route through chat so the agent
  // can construct and deliver the fix.  The message leads with a plain statement
  // and the reviewer's technical text (for the agent).  Message.tsx collapses the
  // details section. Expand the chat so the user sees the response.
  const handleApplyFinding = useCallback((findingId: string) => {
    const finding = displayDeck?.findings?.find(f => f.id === findingId);
    if (!finding) return;
    setCollapsed((prev) => prev.chat ? { ...prev, chat: false } : prev);
    handleSendMessage(applyFindingRequest(finding));
  }, [displayDeck, handleSendMessage]);

  // Dismiss: SlideViewer's handleDismiss already updates the dismissed set and
  // seenState.  No further server action for dismissal today.
  const handleDismissFinding = useCallback((_findingId: string) => {
    // intentional no-op — the drawer manages dismiss state internally
  }, []);

  // Discuss: expand the chat panel so the user can ask follow-up questions.
  // The message leads with a plain statement and the reviewer's technical text
  // (for the agent).  Message.tsx collapses the details section.
  const handleDiscussFinding = useCallback((findingId: string) => {
    const finding = displayDeck?.findings?.find(f => f.id === findingId);
    setCollapsed((prev) => prev.chat ? { ...prev, chat: false } : prev);
    if (finding) {
      handleSendMessage(discussFindingRequest(finding));
    }
  }, [displayDeck, handleSendMessage]);

  const viewOnlyReason =
    !isLockHolder && editingLockHolder
      ? `${editingLockHolder} is currently editing this session`
      : undefined;

  const duplicateHint =
    previewVersion != null
    && currentVersion != null
    && previewVersion < currentVersion
      ? `Save point v${previewVersion}, not latest (v${currentVersion})`
      : undefined;

  const duplicateTitle =
    previewVersion != null
      ? duplicateHint
        ? `Create a copy of save point v${previewVersion}. Latest save point is v${currentVersion}.`
        : `Create a copy of save point v${previewVersion}`
      : 'Create a private copy in My Sessions';

  return (
    // defaultOpen reads back the sidebar_state cookie that SidebarProvider
    // writes on every toggle (ui/sidebar.tsx). Without it the provider always
    // defaults to open, so the nav panel's collapsed state did not survive a
    // reload — spec §2/§10 require BOTH left panels to persist.
    <SidebarProvider className="h-svh max-h-svh" defaultOpen={navSidebarDefaultOpen}>
      <AppSidebar
        currentView={viewMode}
        onViewChange={handleViewChange}
        onSessionSelect={handleSessionRestore}
        onNewSession={handleNewSession}
        currentSessionId={sessionId}
        sessionsRefreshKey={sessionsRefreshKey}
      />
      <SidebarInset className="h-full overflow-hidden">
        {viewMode === 'main' && (
          <div className="flex h-full flex-col">
            <div className="shrink-0">
              <PageHeader
                title={sessionTitle || slideDeck?.title || 'Untitled session'}
                subtitle={getSubtitle()}
                onTitleChange={handleTitleChange}
                onSave={() => setShowSaveDialog(true)}
                onShare={!viewOnly && sessionId ? handleShare : undefined}
                onCopyLink={!viewOnly && sessionId ? handleCopyLink : undefined}
                onDuplicate={sessionId && slideDeck ? handleDuplicateClick : undefined}
                isDuplicating={isDuplicating}
                duplicateTitle={duplicateTitle}
                duplicateHint={duplicateHint}
                onExportPPTX={htmlit ? handleExportHtmlitPptx : slideDeck ? handleExportPPTX : undefined}
                onExportPDF={htmlit ? handleExportHtmlitPdf : slideDeck ? handleExportPDF : undefined}
                onExportHTML={htmlit ? handleExportHtmlitHtml : slideDeck ? handleExportHTML : undefined}
                onExportGoogleSlides={htmlit ? handleExportHtmlitGoogleSlides : slideDeck ? handleExportGoogleSlides : undefined}
                onPresent={slideDeck || htmlit ? handlePresent : undefined}
                isGenerating={isGenerating}
                viewOnly={viewOnly}
                exportStatus={exportStatus}
                centerSlot={<GenieDataButton />}
                savePointDropdown={
                  sessionId && slideDeck && versions.length > 0 ? (
                    <SavePointDropdown
                      versions={versions}
                      currentVersion={currentVersion}
                      previewVersion={previewVersion}
                      onPreview={handlePreviewVersion}
                      onRevert={handleRevertClick}
                      disabled={isGenerating || !isLockHolder}
                      minimal
                    />
                  ) : undefined
                }
              />

              {previewVersion != null && (
                <PreviewBanner
                  versionNumber={previewVersion}
                  description={previewDescription}
                  onRevert={isLockHolder ? handleRevertClick : () => {}}
                  onCancel={handlePreviewCancel}
                />
              )}

              {updateAvailable && !dismissed && latestVersion && updateType && (
                <UpdateBanner
                  latestVersion={latestVersion}
                  updateType={updateType}
                  onDismiss={dismiss}
                />
              )}
            </div>

            <div className="relative flex-1 overflow-hidden">
              <div className="absolute inset-0 flex">
                {/* Chat panel — collapse hides but does NOT unmount to preserve state */}
                <div
                  className={`border-r border-border bg-card flex flex-col transition-all duration-200 ${collapsed.chat ? 'w-10 min-w-[2.5rem] overflow-hidden' : 'w-[32%] min-w-[260px]'}`}
                  data-tour="chat-panel"
                >
                  {/* Chat collapse toggle */}
                  <button
                    data-testid="toggle-chat-panel"
                    onClick={() => setCollapsed(prev => ({ ...prev, chat: !prev.chat }))}
                    className="shrink-0 flex items-center justify-center h-8 border-b border-border bg-card hover:bg-accent text-muted-foreground"
                    title={collapsed.chat ? 'Expand chat' : 'Collapse chat'}
                    aria-expanded={!collapsed.chat}
                  >
                    <span className="text-xs">{collapsed.chat ? '›' : '‹'}</span>
                  </button>
                  {/* Stable key: React must reconcile this as the SAME element
                      across collapse toggles, or ChatPanel remounts and the
                      conversation state (and any in-flight stream) is lost. */}
                  <div
                    key="chat-panel-body"
                    className={collapsed.chat ? 'hidden' : 'flex flex-col flex-1 min-h-0'}
                  >
                    <div className="shrink-0 relative z-10 overflow-visible" data-tour="agent-config">
                      <AgentConfigBar
                        htmlitDeck={htmlit != null}
                        deckHasSlides={(slideDeck?.slides.length ?? 0) > 0}
                      />
                    </div>
                    {!isLegacyDeck && (
                      <GraphVersionStatus
                        graphVersion={graphVersion}
                        activeGraphVersion={activeGraphVersion ?? graphVersion ?? 0}
                        isOlder={isGraphVersionOlder}
                        onStartLatest={handleStartLatest}
                        isStartingLatest={isStartingLatest}
                      />
                    )}
                    {/* BESIDE the #261 badge, never inside it: a failed
                        collaboration-history load must not erase the pinned
                        Graph Version, and a sibling makes that structural
                        rather than a thing a future edit can regress.

                        Two instances exist in the app: this one
                        (surface="conversation") and a second in the Share Deck
                        dialog body (surface="collaboration", AppLayout ~line
                        1501).  They are safe to coexist because
                        SURFACE_VOCABULARY gives them wholly distinct wording
                        ("Change provenance" vs "Who changed this deck"),
                        distinct listLabels and testIds, and announce:false on
                        the dialog copy — the accessible-name collision that
                        cost this epic twice cannot occur.  Do not consolidate
                        them into one instance: the conversation copy lives
                        here (always visible), the collaboration copy lives in
                        the share dialog (scoped to one deck), and each surface
                        answers AC5 for its own context. */}
                    {!isLegacyDeck && (
                      <MixedReleaseWarning
                        surface="conversation"
                        history={collaborationHistory}
                        loadFailed={collaborationHistoryFailed}
                        isSessionPersisted={isSessionPersisted}
                      />
                    )}
                    <ChatPanel
                      key="chat-panel"
                      ref={chatPanelRef}
                      rawHtml={rawHtml}
                      getStageSlide={getStageSlide}
                      disabled={isReadOnly}
                      hasDeckSpec={!!slideDeck?.deck_spec}
                      slideCount={slideDeck?.slides.length ?? 0}
                      onGenerationStart={() => {
                        onGenerationStart();
                        // E0: reset released-position tracking for the new turn.
                        // Guarded BEHAVIOURALLY by the cross-turn test in
                        // tests/e2e/deck-review-flag.spec.ts ("releasedPositions
                        // resets between turns"): the source-text guard in
                        // slideReadyEvent.test.ts is satisfied by a comment
                        // containing this very line, so it is not the guard.
                        setReleasedPositions(new Set());
                      }}
                      onSlideReady={handleSlideReady}
                      ensureGraphCapableRoot={ensureGraphCapableRoot}
                      previewMessages={previewVersion != null ? previewMessages : null}
                      onSlidesGenerated={async (deck, raw) => {
                        onGenerationComplete();
                        setSlideDeckGated(deck, deck.version);
                        setRawHtml(raw);
                        setLastSavedTime(new Date());
                        setSessionsRefreshKey((prev) => prev + 1);
                        if (sessionId) {
                          try {
                            await loadVersions();
                          } catch (e) {
                            console.warn('Failed to refresh versions:', e);
                          }
                        }
                      }}
                      onDeckRefetched={(deck) => setSlideDeckGated(deck, deck.version)}
                      onDeckRestored={handleDeckRestored}
                      viewOnlyReason={viewOnlyReason}
                    />
                  </div>
                </div>

                <div
                  className="flex flex-1 flex-col bg-background min-w-0"
                  data-tour="slide-viewer"
                  data-released-count={releasedPositions.size}
                >
                  {/* View controls: slides ⇄ spec.
                      `showSpec` is LOCAL state of the main view, deliberately NOT
                      an entry in ViewMode. ViewMode drives route-level navigation
                      through navigate(), so a 'spec' member would unmount the
                      ChatPanel and the SlideViewer below — destroying the
                      conversation, any in-flight stream, and the viewer's
                      dismissed-findings set. The same hazard the chat-panel
                      comment above warns about, arriving by a different door.
                      AppLayoutSpecToggle.test.ts pins both halves. */}
                  <div
                    data-testid="main-view-controls"
                    className="flex shrink-0 items-center gap-1 border-b border-border bg-card px-3 py-1.5"
                    role="group"
                    aria-label="View controls"
                  >
                    <Button
                      data-testid="view-toggle-slides"
                      size="sm"
                      variant={showSpec ? 'ghost' : 'secondary'}
                      aria-pressed={!showSpec}
                      onClick={() => setShowSpec(false)}
                    >
                      Slides
                    </Button>
                    {/* An html-it deck shows its Story where Spec would be. */}
                    {isHtmlitDeck && (
                      <Button
                        data-testid="view-toggle-story"
                        size="sm"
                        variant={showSpec ? 'secondary' : 'ghost'}
                        aria-pressed={showSpec}
                        onClick={() => setShowSpec(true)}
                      >
                        Story
                      </Button>
                    )}
                    {!isHtmlitDeck && (
                      <Button
                        data-testid="view-toggle-spec"
                        size="sm"
                        variant={showSpec ? 'secondary' : 'ghost'}
                        aria-pressed={showSpec}
                        onClick={() => setShowSpec(true)}
                      >
                        Spec
                      </Button>
                    )}
                  </div>

                  {/* HIDDEN, NEVER UNMOUNTED — the same rule as the chat panel,
                      for the same reason. SlideViewer holds `dismissed` in
                      useState (reset on deckKey change), so conditionally
                      rendering it away here would resurrect every dismissed
                      finding on the round trip back from the spec. The stable key
                      keeps React reconciling this as the SAME element across
                      toggles; `versionKey` on SlideViewer itself is the ONLY
                      thing entitled to remount it. */}
                  <div
                    key="slide-viewer-body"
                    data-testid="slide-viewer-pane"
                    // BLOCK, not a flex container. SlideViewer's own root is
                    // `flex h-full min-h-0 flex-1` with no min-w-0, so making this
                    // wrapper a flex container turns that root into a flex item
                    // whose default min-width:auto refuses to shrink below its
                    // content width: measured at 1072px inside a 778px column,
                    // pushing the stage and its next arrow off-screen and failing
                    // slide-viewer.spec.ts's "the viewer fits the viewport". A
                    // block wrapper reproduces the containment SlideViewer already
                    // had — width from the block, height from h-full.
                    className={showSpec ? 'hidden' : 'min-h-0 flex-1'}
                  >
                    {htmlit && sessionId ? (
                      <HtmlitDeckFrame
                        ref={htmlitFrameRef}
                        sessionId={sessionId}
                        info={htmlit}
                        onPresent={handlePresent}
                        readOnly={isReadOnly}
                        onVersion={handleHtmlitLineVersion}
                        onBlockChanged={refreshHtmlitBlock}
                        textEditable={!isReadOnly && !isGenerating}
                        lookDisabled={isGenerating}
                        onNotice={(message, kind) => showToast(message, kind)}
                      />
                    ) : (
                    <SlideViewer
                      ref={slideViewerRef}
                      key={versionKey}
                      slideDeck={displayDeck}
                      deckKey={sessionId ?? 'no-session'}
                      findings={stableFindings}
                      callbacks={{
                        onApplyFinding: handleApplyFinding,
                        onDismissFinding: handleDismissFinding,
                        onDiscussFinding: handleDiscussFinding,
                      }}
                      onReorder={handleReorderSlides}
                      onSlideChange={isReadOnly ? undefined : (deck: SlideDeck) => {
                        setSlideDeckGated(deck, deck.version);
                      }}
                      onSendMessage={isReadOnly ? undefined : handleSendMessage}
                      // A conversation pinned to an older Graph Version runs prompts that
                      // predate edit mode, so a pointed request would rebuild the slide.
                      onAskTellr={isReadOnly || isLegacyDeck || isGraphVersionOlder ? undefined : handleAskTellr}
                      // Hand layout shows exactly when Ask Tellr does (spec §6.1).
                      handLayoutTools={!(isReadOnly || isLegacyDeck || isGraphVersionOlder)}
                      readOnly={isReadOnly}
                      lockedBy={!isLockHolder ? editingLockHolder : null}
                      onVerificationComplete={handleVerificationComplete}
                      sessionId={sessionId}
                      insertDisabled={isGenerating}
                      imageGenerationAvailable={imageGenerationAvailable}
                      onStageActivity={markStageActivity}
                    />
                    )}
                  </div>

                  {/* Also hidden rather than unmounted, so the two panes are
                      symmetric and neither can be the one that loses state. */}
                  <div
                    key="spec-view-body"
                    data-testid="spec-view-pane"
                    className={showSpec ? 'min-h-0 flex-1' : 'hidden'}
                  >
                    {htmlit && sessionId ? (
                      <HtmlitStoryView
                        sessionId={sessionId}
                        info={htmlit}
                        readOnly={isReadOnly || isGenerating}
                        onSaved={refreshHtmlitBlock}
                      />
                    ) : (
                      <SpecView slideDeck={displayDeck} onDiscuss={handleDiscussSpec} reviewInProgress={reviewInProgress} />
                    )}
                  </div>
                </div>
              </div>
            </div>
          </div>
        )}

        {viewMode === 'history' && (
          <div className="flex h-full flex-col">
            <div className="shrink-0">
              <SimplePageHeader title="Sessions" />
            </div>
            <div className="flex-1 overflow-y-auto">
              <div className="mx-auto w-full max-w-4xl px-4 py-8">
                <SessionHistory
                  onSessionSelect={handleSessionRestore}
                  onBack={() => setViewMode('main')}
                  refreshKey={sessionsRefreshKey}
                  onSessionsChange={() => setSessionsRefreshKey((k) => k + 1)}
                />
              </div>
            </div>
          </div>
        )}

        {viewMode === 'profiles' && (
          <div className="flex h-full flex-col" data-tour="page-profiles">
            <div className="shrink-0">
              <SimplePageHeader title="Agent Profiles" />
            </div>
            <div className="flex-1 overflow-y-auto">
              <div className="mx-auto w-full max-w-4xl px-4 py-8">
                <ProfileProvider>
                  <ProfileList />
                </ProfileProvider>
              </div>
            </div>
          </div>
        )}

        {viewMode === 'deck_prompts' && (
          <div className="flex h-full flex-col" data-tour="page-deck-prompts">
            <div className="shrink-0">
              <SimplePageHeader title="Deck Prompts" />
            </div>
            <div className="flex-1 overflow-y-auto">
              <div className="mx-auto w-full max-w-4xl px-4 py-8">
                <DeckPromptList />
              </div>
            </div>
          </div>
        )}

        {viewMode === 'design_systems' && (
          <div className="flex h-full flex-col" data-tour="page-design-systems">
            <div className="shrink-0">
              <SimplePageHeader title="Design Systems" />
            </div>
            <div className="flex-1 overflow-y-auto">
              <div className="mx-auto w-full max-w-5xl px-4 py-8">
                <DesignSystemLibrary />
              </div>
            </div>
          </div>
        )}

        {viewMode === 'slide_styles' && (
          <div className="flex h-full flex-col" data-tour="page-slide-styles">
            <div className="shrink-0">
              <SimplePageHeader title="Slide Styles" />
            </div>
            <div className="flex-1 overflow-y-auto">
              <div className="mx-auto w-full max-w-4xl px-4 py-8">
                <SlideStyleList />
              </div>
            </div>
          </div>
        )}

        {viewMode === 'images' && (
          <div className="flex h-full flex-col" data-tour="page-images">
            <div className="shrink-0">
              <SimplePageHeader title="Image library" />
            </div>
            <div className="flex-1 overflow-y-auto">
              <div className="mx-auto w-full max-w-4xl px-4 py-8">
                <ImageLibrary />
              </div>
            </div>
          </div>
        )}

        {viewMode === 'settings' && (
          <div className="flex h-full flex-col" data-tour="page-settings">
            <div className="shrink-0">
              <SimplePageHeader title="Settings" />
            </div>
            <div className="flex-1 overflow-y-auto">
              <div className="mx-auto w-full max-w-4xl px-4 py-8">
                <SettingsPage />
              </div>
            </div>
          </div>
        )}

        {viewMode === 'help' && (
          <div className="flex h-full flex-col" data-tour="page-help">
            <div className="shrink-0">
              <SimplePageHeader title="Help" />
            </div>
            <div className="flex-1 overflow-y-auto">
              <div className="mx-auto w-full max-w-4xl px-4 py-8">
                <HelpPage />
              </div>
            </div>
          </div>
        )}
      </SidebarInset>

      <SaveAsDialog
        isOpen={showSaveDialog}
        currentTitle={sessionTitle || slideDeck?.title || 'Untitled session'}
        onSave={handleSaveAs}
        onCancel={() => setShowSaveDialog(false)}
      />

      <RevertConfirmModal
        isOpen={showRevertModal}
        versionNumber={revertTargetVersion ?? 0}
        description={previewDescription}
        currentVersion={currentVersion ?? 0}
        onConfirm={handleRevertConfirm}
        onCancel={() => {
          setShowRevertModal(false);
          setRevertTargetVersion(null);
        }}
      />

      <ConfirmDialog
        open={showDuplicateConfirm}
        title="Duplicate older save point?"
        message={
          previewVersion != null && currentVersion != null
            ? `You're previewing save point v${previewVersion}. The latest save point is v${currentVersion}. Your copy will use v${previewVersion}, not the latest version.`
            : 'Your copy will use the save point you are previewing, not the latest version.'
        }
        confirmLabel={
          previewVersion != null ? `Duplicate v${previewVersion}` : 'Duplicate'
        }
        cancelLabel="Cancel"
        variant="default"
        onConfirm={() => {
          setShowDuplicateConfirm(false);
          void performDuplicate();
        }}
        onCancel={() => setShowDuplicateConfirm(false)}
      />

      {/* Share Deck Dialog */}
      {showShareDialog && sessionId && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 backdrop-blur-sm">
          <div
            role="dialog"
            aria-modal="true"
            aria-label="Share Deck"
            className="w-full max-w-lg mx-4 rounded-lg border border-border bg-card shadow-lg max-h-[80vh] flex flex-col"
          >
            <div className="flex items-center justify-between border-b border-border px-6 py-4">
              <h2 className="text-lg font-semibold text-foreground">Share Deck</h2>
              <button
                onClick={() => {
                  setShowShareDialog(false);
                  setSessionsRefreshKey((k) => k + 1);
                }}
                className="text-muted-foreground hover:text-foreground transition-colors"
              >
                ✕
              </button>
            </div>
            <div className="flex-1 overflow-y-auto px-6 py-4">
              {/* AC5's second surface. Its wording is wholly DISTINCT from the
                  conversation copy's, not suffixed: this overlay leaves the
                  conversation copy mounted behind it, and Playwright matches
                  accessible names by case-insensitive substring, so a suffix
                  would make the conversation locator ambiguous. The dialog copy
                  is also the only one that is CLICKABLE while the overlay is up
                  — the conversation copy fails a pointer-events check behind it,
                  which is why interactions here scope to a container. */}
              <MixedReleaseWarning
                surface="collaboration"
                history={collaborationHistory}
                loadFailed={collaborationHistoryFailed}
                isSessionPersisted={isSessionPersisted}
              />
              <DeckContributorsManager
                sessionId={sessionId}
                onSharingChange={() => setSessionsRefreshKey((k) => k + 1)}
              />
            </div>
          </div>
        </div>
      )}

      <FeedbackButton />
      <SurveyModal isOpen={showSurvey} onClose={closeSurvey} />
    </SidebarProvider>
  );
};
