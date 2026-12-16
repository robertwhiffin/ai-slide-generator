import type {
  ImageAsset,
  ImageListResponse,
  ImageDataResponse,
  ImageEditRequest,
  ImageGenerationJob,
  ImageGenerationOptions,
  ImageGenerationRequest,
} from '../types/image';
import type { SlideDeck, Slide, SlideContext, StageSlideContext, StageElementRef, ReplacementInfo } from '../types/slide';
import type { VerificationResult } from '../types/verification';
import type { AgentConfig, ToolEntry, AvailableTool, ProfileSummary, DiscoveryResponse, ColumnDiscoveryResponse, GatewayItem, GatewayMcpStatus, GatewayConnection, GatewayConnectionCreate, GatewayConnectionUpdate } from '../types/agentConfig';
import type { TurnProgress } from '../types/turnProgress';
import { presenterPaneText } from './presenterText';

// Use relative URLs in production, explicit IPv4 in development
// Note: Using 127.0.0.1 instead of localhost to avoid IPv6 resolution issues in CI
const API_BASE_URL = import.meta.env.VITE_API_URL || (
  import.meta.env.MODE === 'production' ? '' : 'http://127.0.0.1:8000'
);

// Polling interval in milliseconds (higher = fewer requests during generation; 3s is a balance)
const POLL_INTERVAL_MS = 3000;

export class ApiError extends Error {
  status: number;
  
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
    this.name = 'ApiError';
  }
}

/** The built html-it deck behind a session, from the slides read; null for a slides deck. */
export interface HtmlitDeckInfo {
  version: number;
  title?: string | null;
  /** 'general' for a deck built from a topics list; a preset deck is 'pov' or 'demo'. */
  mode?: string;
  updated_at?: string | null;
  kit_version?: string;
  /** The deck's topics in order, for the topic ribbon; empty when the kit cannot build the story. */
  topics?: { id: string; label: string }[];
  /** The design system whose look the deck wears, or none for html-it's own. */
  look?: { design_system_id: number; name: string } | null;
  /** The builds level the deck builds at and the Builds select shows. */
  builds_level?: 'medium' | 'on' | 'off';
}

/** A file of a session's html-it deck, served sandboxed by the backend. */
export function htmlitFileUrl(
  sessionId: string,
  file: 'deck.html' | 'deck_presenter.html' | 'runbook.html' | 'deck_single_file.html',
): string {
  return `${API_BASE_URL}/api/sessions/${encodeURIComponent(sessionId)}/htmlit/${file}`;
}

/** One topic of the deck, settled and without chrome: a topic ribbon thumbnail's page. */
export function htmlitTopicUrl(sessionId: string, topicId: string): string {
  return `${API_BASE_URL}/api/sessions/${encodeURIComponent(sessionId)}/htmlit/topics/${encodeURIComponent(topicId)}.html`;
}

/** The `detail` of the session lock's 409 (slides.py): another request is running, so the save never started. */
const HTMLIT_BUSY_DETAIL = 'Session is currently processing another request.';

/** The body's `detail`, or undefined when the body is not JSON. */
async function responseDetail(response: Response): Promise<unknown> {
  try {
    const body = await response.json();
    return body?.detail;
  } catch {
    return undefined;
  }
}

/**
 * The error every html-it save throws for a refusal. A 409 is busy (the session lock's detail) or stale (any other);
 * 423 is the editing lock; a 400's non-empty string `detail` is the server's reason, when `reason400` is set.
 * Anything else is `fallback`.
 */
async function htmlitSaveError(response: Response, fallback: string, reason400 = true): Promise<ApiError> {
  let message = fallback;
  if (response.status === 409) {
    const detail = await responseDetail(response);
    message =
      typeof detail === 'string' && detail.startsWith(HTMLIT_BUSY_DETAIL)
        ? 'Tellr is busy with this deck. Try again in a moment.'
        : 'The deck changed. Reload it and try again.';
  } else if (response.status === 423) {
    message = 'Someone else is editing this deck.';
  } else if (response.status === 400 && reason400) {
    const detail = await responseDetail(response);
    if (typeof detail === 'string' && detail) message = detail;
  }
  return new ApiError(response.status, message);
}

export type RollbackOutcome = 'rolled_back' | 'kept_foreign_change' | 'restore_failed';

/** A failed chat turn; `rollback` says what happened to the deck (null: nothing to report, e.g. Legacy). */
/** A failed turn's message when the server sent none. */
export const CHAT_TURN_FALLBACK_ERROR = 'Request failed';

export class ChatTurnError extends Error {
  rollback: RollbackOutcome | null;

  constructor(message: string, rollback: RollbackOutcome | null = null) {
    super(message);
    this.rollback = rollback;
    this.name = 'ChatTurnError';
  }
}

export type CancelChatResult = {
  outcome: 'cancelled' | 'already_finished' | 'refused_foreign_change' | 'not_stoppable';
  status?: string;
  detail?: string;
};

/** FastAPI `detail` is a string, or (422) an array of `{loc, msg}` objects. */
async function throwGatewayAdminError(response: Response, fallback: string): Promise<never> {
  let detail: unknown;
  try {
    detail = (await response.json())?.detail;
  } catch {
    detail = undefined;
  }
  let message = fallback;
  if (typeof detail === 'string') {
    message = detail;
  } else if (Array.isArray(detail)) {
    const parts = detail
      .map((d) => (d && typeof d.msg === 'string' ? d.msg : typeof d === 'string' ? d : ''))
      .filter(Boolean);
    if (parts.length) message = parts.join('; ');
  }
  throw new ApiError(response.status, message);
}

/**
 * Detect if we should use polling instead of SSE streaming.
 *
 * Databricks Apps runs behind a reverse proxy that ends a request after
 * about 300 seconds (measured on a plain request: 185 s returned, 310 s got
 * a 502 at 300 s), and an agent turn can run longer than that, so a turn is
 * never held open as one request there.
 *
 * In production mode, we always use polling to be safe.
 * In development, we use SSE for faster feedback.
 */
export const isPollingMode = (): boolean => {
  // Explicit override via environment variable
  if (import.meta.env.VITE_USE_POLLING === 'true') {
    return true;
  }
  
  // In production mode, always use polling (Databricks Apps has proxy timeouts)
  if (import.meta.env.MODE === 'production') {
    return true;
  }
  
  // Auto-detect Databricks Apps environment (for dev builds deployed to Databricks)
  if (typeof window !== 'undefined') {
    const hostname = window.location.hostname;
    if (
      hostname.includes('.cloud.databricks.com') ||
      hostname.includes('.databricks.com') ||
      hostname.includes('.azuredatabricks.net')
    ) {
      return true;
    }
  }
  
  return false;
};

// Streaming event types matching backend StreamEventType
export type StreamEventType = 'assistant' | 'tool_call' | 'tool_result' | 'error' | 'complete' | 'session_title' | 'session_created' | 'slide_ready' | 'turn_progress';

/** Events the client derives itself: 'queued' comes from the poll's `pending` status. */
export type ClientEventType = 'queued' | 'request_accepted' | 'cancelled';

export interface StreamEvent {
  type: StreamEventType | ClientEventType;
  content?: string;
  tool_name?: string;
  tool_input?: Record<string, any>;
  tool_output?: string;
  slides?: SlideDeck;
  error?: string;
  message_id?: number;
  raw_html?: string;
  replacement_info?: ReplacementInfo;
  metadata?: Record<string, any>;
  experiment_url?: string;
  session_title?: string;
  session_id?: string;
  // ws4d D3 — carried on a `slide_ready` event: one committed slide released by
  // the reorder buffer, delivered as it lands instead of only on `complete`.
  // Rendering these is ws4e's; `handleStreamEvent` deliberately has no
  // `slide_ready` case yet and falls through its default path.
  position?: number;
  html?: string;
  scripts?: string;
  /** Which agent this event is attributed to (spec §7.3). */
  agent?: string;
  /** Next slide position not yet released; hand back as `slide_cursor` when polling. */
  slide_cursor?: number;
  /** #319: the graph turn's stage summary, on a 'turn_progress' event. */
  turn_progress?: TurnProgress | null;
  /** On a 'queued' event: the turn is waiting for a free job runner (true), or no longer is. */
  queued?: boolean;
  /** On a 'request_accepted' event: the id of the chat request, for cancelChat. */
  request_id?: string;
  /** On a 'cancelled' event: what the stop did to the deck. */
  rollback?: RollbackOutcome | null;
}

export interface SessionMessage {
  id: number;
  role: 'user' | 'assistant' | 'tool';
  content: string;
  message_type?: string;
  created_at: string;
  metadata?: Record<string, any>;
}

export type DeckMode = 'agent' | 'legacy';

/** The request's `stage_elements`: Agent turns only, and absent (undefined) when there are none. */
function agentStageElements(
  deckMode: DeckMode | undefined,
  elements: StageElementRef[] | undefined,
): StageElementRef[] | undefined {
  return deckMode === 'agent' && elements && elements.length > 0 ? elements : undefined;
}

export interface Session {
  session_id: string;
  user_id: string | null;
  created_by: string | null;
  title: string;
  created_at: string;
  last_activity?: string;
  message_count?: number;
  has_slide_deck?: boolean;
  /** Slide count from list response; may also be on slide_deck when present */
  slide_count?: number;
  messages?: SessionMessage[];
  slide_deck?: SlideDeck | null;
  google_slides_url?: string | null;
  google_slides_presentation_id?: string | null;
  experiment_url?: string | null;
  /** User's permission level on this session (CAN_VIEW, CAN_EDIT, CAN_MANAGE) */
  my_permission?: 'CAN_VIEW' | 'CAN_EDIT' | 'CAN_MANAGE';
  /** True if this is a contributor session (shares parent's slide deck) */
  is_contributor_session?: boolean;
  /** Parent session ID for contributor sessions */
  parent_session_id?: string | null;
  /** Workspace-wide share level (root sessions only); null = private */
  global_permission?: 'CAN_VIEW' | 'CAN_EDIT' | null;
  /** Public conversation graph version pinned to this session, if any. */
  graph_version: number | null;
  /** Public graph version newly-created graph-capable sessions receive. */
  active_graph_version: number;
  /** Whether this session remains pinned to an older graph version. */
  is_older_than_active: boolean;
  /** The deck's engine mode; null/absent means not yet locked by a first message. */
  deck_mode?: DeckMode | null;
}

/**
 * One opaque contributor's mutations on one exact Graph Release.
 *
 * These four fields are the ENTIRE privacy-safe contract of
 * `GET /api/sessions/{id}/collaboration-history`. The endpoint deliberately
 * emits no actor session id, session name, collaboration UUID, internal
 * release id, pin, prompt, content, user id or principal, and
 * `api.getCollaborationHistory` deliberately NARROWS the response to exactly
 * these four keys so that a future server-side widening cannot reach the UI
 * without a deliberate change here.
 *
 * `graph_version === null` means legacy / no graph release. It is never
 * "active". The API emits no display vocabulary at all — no "Legacy" string
 * exists in the payload, and a backend privacy test forbids one — so the
 * wording is owned by MixedReleaseWarning, not by the server.
 */
export interface CollaborationReleaseGroup {
  /** Response-local opaque label, e.g. "Contributor 1". Never a username. */
  actor_label: string;
  /** Persisted Graph Version, or null for legacy / no graph release. */
  graph_version: number | null;
  mutation_count: number;
  last_mutation_at: string;
}

/**
 * Privacy-safe collaboration summary plus its grouped evidence.
 *
 * `groups` arrives newest first. One actor spanning two releases keeps ONE
 * `actor_label` across two groups, so `actor_label` is not a unique key —
 * `actor_label` + `graph_version` is.
 */
export interface CollaborationHistory {
  /** True only when two or more persisted non-null Graph Versions appear. */
  mixed_release_warning: boolean;
  /** True when any evidence has no persisted Graph Release. */
  has_legacy_evidence: boolean;
  groups: CollaborationReleaseGroup[];
}

export interface DuplicateSessionResult {
  session_id: string;
  title: string;
  created_by: string;
  created_at: string;
  slide_count: number;
  source_session_id: string;
  source_version_number?: number;
}

export interface SharedPresentation {
  session_id: string;
  title: string | null;
  created_by: string | null;
  created_at: string | null;
  last_activity: string | null;
  modified_by: string | null;
  modified_at: string | null;
  my_permission: 'CAN_VIEW' | 'CAN_EDIT' | 'CAN_MANAGE';
}

/**
 * Response from the poll endpoint
 */
interface PollResponse {
  status: 'pending' | 'running' | 'completed' | 'error' | 'cancelled';
  events: StreamEvent[];
  last_message_id: number;
  /** E10: released slides delivered batch-style on the polling path */
  slides?: Array<{ position: number; html: string; scripts: string; agent?: string }>;
  /** E10: next slide position not yet released; advance slidesCursor from this */
  slide_cursor?: number;
  /**
   * Already-delivered slides rewritten since the last poll's revision_mark — a
   * builder draft replaced by its reviewed or fixed version.  Replace by position.
   */
  slide_revisions?: Array<{ position: number; html: string; scripts: string; agent?: string }>;
  /** Hand back as `revisions_after` on the next poll. */
  revision_mark?: number;
  /** #319: the running turn's latest stage summary; null when finished or legacy. */
  turn_progress?: TurnProgress | null;
  /** What a failed turn did to the deck; null/absent for Legacy. */
  rollback?: RollbackOutcome | null;
  result?: {
    slides?: SlideDeck;
    raw_html?: string;
    replacement_info?: ReplacementInfo;
    experiment_url?: string;
    session_title?: string;
    metadata?: Record<string, any>;
  };
  error?: string;
}

// Session management
let currentSessionId: string | null = null;

// =========================================================================
// Shared export helpers (used by PPTX and Google Slides exporters)
// =========================================================================

type ChartImageArray = Array<Array<{ canvas_id: string; base64_data: string }>>;
type ProgressCallback = (progress: number, total: number, status: string) => void;

interface ExportJobStatus {
  job_id: string;
  status: 'pending' | 'running' | 'completed' | 'error';
  progress: number;
  total_slides: number;
  error?: string;
  status_message?: string;
  // Google Slides specific
  presentation_id?: string;
  presentation_url?: string;
}

/**
 * Capture chart images from all slides in a deck.
 * Returns the images in API-ready format, or undefined on failure.
 */
async function captureChartImages(
  slideDeck: SlideDeck,
  onProgress?: ProgressCallback,
): Promise<ChartImageArray | undefined> {
  try {
    onProgress?.(0, slideDeck.slides.length, 'Capturing charts...');
    const { captureSlideDeckCharts } = await import('./pptx_client');
    const perSlide = await captureSlideDeckCharts(slideDeck);

    const slidesWithCharts = perSlide.filter(s => Object.keys(s).length > 0).length;
    console.log(`[EXPORT] Captured charts: ${slidesWithCharts} of ${perSlide.length} slides have charts`);

    return perSlide.map((slideCharts) =>
      Object.entries(slideCharts).map(([canvas_id, base64_data]) => ({
        canvas_id,
        base64_data,
      }))
    );
  } catch (error) {
    console.error('[EXPORT] Chart capture failed:', error);
    return undefined;
  }
}

/**
 * Poll an export job until it reaches a terminal state (completed / error).
 *
 * @param pollUrl - Full URL to poll (e.g. /api/export/pptx/poll/{job_id})
 * @param label  - Log label for console output (e.g. "PPTX" or "GSLIDES")
 * @param onProgress - Optional progress callback
 * @returns The final job status object when completed
 */
async function pollExportJob(
  pollUrl: string,
  label: string,
  onProgress?: ProgressCallback,
  onEarlyUrl?: (url: string) => void,
): Promise<ExportJobStatus> {
  const pollIntervalMs = 2000;
  const maxAttempts = 600; // 20 minutes safety net
  let earlyUrlOpened = false;

  for (let i = 0; i < maxAttempts; i++) {
    await new Promise((resolve) => setTimeout(resolve, pollIntervalMs));

    const response = await fetch(pollUrl);
    if (!response.ok) {
      throw new ApiError(response.status, 'Failed to poll export status');
    }

    const status: ExportJobStatus = await response.json();
    console.log(`[${label}] Poll ${i + 1}: ${status.status} (${status.progress}/${status.total_slides})`);

    // Surface the Google Slides URL as soon as it appears (even while still running)
    if (!earlyUrlOpened && status.presentation_url && onEarlyUrl) {
      earlyUrlOpened = true;
      onEarlyUrl(status.presentation_url);
    }

    const progressText = status.status_message
      || (earlyUrlOpened
        ? `Building slide ${status.progress} of ${status.total_slides}…`
        : `Processing slide ${status.progress} of ${status.total_slides}…`);
    onProgress?.(status.progress, status.total_slides, progressText);

    if (status.status === 'completed') {
      return status;
    }

    if (status.status === 'error') {
      throw new ApiError(500, status.error || 'Export failed');
    }
  }

  throw new ApiError(408, 'Export timed out');
}

/** Shared tail of generate/edit: validate the 202, poll the job, return its image. */
async function runImageGenerationJob(
  startResponse: Response,
  onProgress?: ProgressCallback,
): Promise<ImageAsset> {
  if (!startResponse.ok) {
    await throwGatewayAdminError(startResponse, 'Image generation failed');
  }
  const started = (await startResponse.json()) as ImageGenerationJob;
  const final = (await pollExportJob(
    `${API_BASE_URL}/api/images/generate/jobs/${started.job_id}`,
    'IMAGEGEN',
    onProgress,
  )) as unknown as ImageGenerationJob;
  if (!final.image) {
    throw new ApiError(500, 'No image returned');
  }
  return final.image;
}

// --- Admin Usage Analytics types ---

/** Reporting window: preset/custom days, an explicit date range, or all data. */
export interface UsageWindowParams {
  days?: number;
  start?: string; // YYYY-MM-DD, inclusive (must be paired with end)
  end?: string;   // YYYY-MM-DD, inclusive
  all?: boolean;
}

export interface UsageWindowMeta {
  days: number | null;
  start: string | null;
  end: string;
  all: boolean;
}

function usageWindowQuery(window: UsageWindowParams): string {
  const qs = new URLSearchParams();
  if (window.all) {
    qs.set('all', 'true');
  } else if (window.start && window.end) {
    qs.set('start', window.start);
    qs.set('end', window.end);
  } else if (window.days !== undefined) {
    qs.set('days', String(window.days));
  }
  const s = qs.toString();
  return s ? `?${s}` : '';
}

export interface UsageSummary {
  total_users_ever: number;
  total_decks_ever: number;
  window: UsageWindowMeta & {
    active_users: number;
    decks_created: number;
    avg_decks_per_active_user: number | null;
    logins: number;
  };
}

export interface UsageDailyRow {
  date: string;
  logins: number;
  logins_proxy: boolean;
  distinct_users: number;
  new_users: number;
  returning_users: number;
  decks_created: number;
  decks_retrieved: number;
  retrievals_proxy: number | null;
}

export interface UsageTopUser {
  username: string;
  logins: number;
  sessions_created: number;
  decks_created: number;
}

export interface UsageFunnel {
  logins: number;
  users_who_logged_in: number;
  users_who_created_deck: number;
  decks_created: number;
  proxy: boolean;
}

export interface UsageRetentionRow {
  week_start: string;
  active_users: number;
  retained_from_prev: number | null;
  retention_pct: number | null;
}

export interface UsageHeatmap {
  matrix: number[][];
  max: number;
}

export interface FeedbackItem {
  id: number;
  created_at: string;
  category: string;
  severity: string;
  summary: string;
  raw_conversation: Array<{ role: string; content: string }>;
}

export interface FeedbackListResponse {
  items: FeedbackItem[];
  total: number;
  page: number;
  page_size: number;
}

export const api = {
  /**
   * Create a new session
   */
  async createSession(options?: { sessionId?: string; title?: string; graphCapable?: boolean }): Promise<Session> {
    const response = await fetch(`${API_BASE_URL}/api/sessions`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
      },
      body: JSON.stringify({
        session_id: options?.sessionId,
        title: options?.title,
        // Graph is the default engine (2026-10-12), so a root is pinned unless
        // a caller explicitly opts out.
        graph_capable: options?.graphCapable ?? true,
      }),
    });

    if (!response.ok) {
      const error = await response.json().catch(() => ({}));
      throw new ApiError(
        response.status,
        error.detail || 'Failed to create session'
      );
    }

    const session = await response.json();
    currentSessionId = session.session_id;
    return session;
  },

  /**
   * Get or create the current session
   */
  async getOrCreateSession(): Promise<string> {
    if (currentSessionId) {
      return currentSessionId;
    }
    const session = await this.createSession();
    return session.session_id;
  },

  /**
   * Get current session ID (may be null if not initialized)
   */
  getCurrentSessionId(): string | null {
    return currentSessionId;
  },

  /**
   * Set the current session ID (for restoring sessions)
   */
  setCurrentSessionId(sessionId: string | null): void {
    currentSessionId = sessionId;
  },

  /**
   * List user's own sessions (My Sessions)
   */
  async listSessions(
    limit = 50,
    options?: { deckOnly?: boolean },
  ): Promise<{ sessions: Session[]; count: number }> {
    const params = new URLSearchParams({ limit: String(limit) });
    if (options?.deckOnly) {
      params.set('deck_only', 'true');
    }
    const response = await fetch(`${API_BASE_URL}/api/sessions?${params.toString()}`);

    if (!response.ok) {
      throw new ApiError(response.status, 'Failed to list sessions');
    }

    return response.json();
  },

  /**
   * List presentations shared with the user via profile access (Shared with Me).
   * Returns slide deck metadata only — conversations are never exposed.
   */
  async listSharedPresentations(limit = 50): Promise<{ presentations: SharedPresentation[]; count: number }> {
    const response = await fetch(`${API_BASE_URL}/api/sessions/shared?limit=${limit}`);

    if (!response.ok) {
      throw new ApiError(response.status, 'Failed to list shared presentations');
    }

    return response.json();
  },

  /**
   * Get or create a contributor session for a shared presentation.
   * The contributor session shares the parent's slide deck but has its own private chat.
   */
  async getOrCreateContributorSession(parentSessionId: string): Promise<{
    session_id: string;
    created_by: string;
    title: string;
    parent_session_id: string;
    is_contributor_session: boolean;
    my_permission: string;
  }> {
    const response = await fetch(`${API_BASE_URL}/api/sessions/${parentSessionId}/contribute`, {
      method: 'POST',
    });

    if (!response.ok) {
      throw new ApiError(response.status, 'Failed to create contributor session');
    }

    return response.json();
  },

  /**
   * Get a specific session: metadata, messages (creator only) and the caller's permission.
   *
   * Without its deck (`include_deck=false`): no caller reads `slide_deck`, the deck comes from
   * `getSlides`, and the deck copy was the bulk of this response (a 3.16 MB download per call on a
   * real deck, twice per deck open, once of them ahead of the chat). `has_slide_deck` still says
   * whether one exists.
   */
  async getSession(sessionId: string): Promise<Session> {
    const response = await fetch(`${API_BASE_URL}/api/sessions/${sessionId}?include_deck=false`);

    if (!response.ok) {
      throw new ApiError(response.status, 'Failed to get session');
    }

    return response.json();
  },

  /**
   * Grouped, privacy-safe collaboration history for one shared deck.
   *
   * THE 404 CONTRACT. Every denied and no-row path — unknown id, unauthorized
   * caller, guessed contributor id, missing or deleted root, deckless root —
   * returns the byte-identical 404 that `GET /api/sessions/{id}` returns for
   * an unknown id, emitted before any history query runs. An unauthorized real
   * id and a fabricated id are therefore indistinguishable, and this client
   * must not defeat that: it never reads the error detail, never branches on
   * it, and never retries to probe existence. One generic failure covers every
   * non-ok response, so the UI can only ever show one generic unavailable
   * state.
   *
   * The response is narrowed to the four documented group keys rather than
   * passed through, so a server that later grew an identifying field could not
   * reach a consumer through this function.
   */
  async getCollaborationHistory(sessionId: string): Promise<CollaborationHistory> {
    const response = await fetch(
      `${API_BASE_URL}/api/sessions/${sessionId}/collaboration-history`,
    );

    if (!response.ok) {
      // Deliberately does NOT read response.json().detail: the detail is the
      // byte-identical "Session not found" for both a real-but-unauthorized id
      // and a fabricated one, and branching on it is how a client turns an
      // indistinguishable 404 into an existence oracle.
      throw new ApiError(response.status, 'Failed to get collaboration history');
    }

    const payload = (await response.json()) as CollaborationHistory;
    return {
      mixed_release_warning: payload.mixed_release_warning === true,
      has_legacy_evidence: payload.has_legacy_evidence === true,
      groups: (payload.groups ?? []).map((group) => ({
        actor_label: group.actor_label,
        graph_version: group.graph_version ?? null,
        mutation_count: group.mutation_count,
        last_mutation_at: group.last_mutation_at,
      })),
    };
  },

  /**
   * Rename a session (optionally update slide count for sidebar/list).
   */
  async renameSession(sessionId: string, title: string, slideCount?: number): Promise<Session> {
    const body: { title: string; slide_count?: number } = { title };
    if (slideCount !== undefined && slideCount !== null) body.slide_count = slideCount;
    const response = await fetch(`${API_BASE_URL}/api/sessions/${sessionId}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    });

    if (!response.ok) {
      throw new ApiError(response.status, 'Failed to rename session');
    }

    return response.json();
  },

  /**
   * Update session metadata (title and/or slide_count). Used when only slide_count changes.
   */
  async updateSession(
    sessionId: string,
    updates: { title?: string; slide_count?: number },
  ): Promise<Session> {
    const body: { title?: string; slide_count?: number } = {};
    if (updates.title !== undefined) body.title = updates.title;
    if (updates.slide_count !== undefined && updates.slide_count !== null)
      body.slide_count = updates.slide_count;
    if (Object.keys(body).length === 0) return this.getSession(sessionId);
    const response = await fetch(`${API_BASE_URL}/api/sessions/${sessionId}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    });

    if (!response.ok) {
      throw new ApiError(response.status, 'Failed to update session');
    }

    return response.json();
  },

  /**
   * Delete a session
   */
  async deleteSession(sessionId: string): Promise<void> {
    const response = await fetch(`${API_BASE_URL}/api/sessions/${sessionId}`, {
      method: 'DELETE',
    });

    if (!response.ok) {
      const detail = response.status === 403
        ? 'You do not have permission to delete this session'
        : response.status === 404
          ? 'Session no longer exists'
          : 'Failed to delete session';
      throw new ApiError(response.status, detail);
    }

    if (currentSessionId === sessionId) {
      currentSessionId = null;
    }
  },

  /**
   * Duplicate a slide deck into a new private session for the current user.
   */
  async duplicateSession(
    sessionId: string,
    options?: { title?: string; versionNumber?: number },
  ): Promise<DuplicateSessionResult> {
    const body: Record<string, unknown> = {};
    if (options?.title) {
      body.title = options.title;
    }
    if (options?.versionNumber != null) {
      body.version_number = options.versionNumber;
    }
    const response = await fetch(`${API_BASE_URL}/api/sessions/${sessionId}/duplicate`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    });

    if (!response.ok) {
      const detail = response.status === 403
        ? 'You do not have permission to duplicate this deck'
        : response.status === 400
          ? 'This session has no slide deck to duplicate'
          : 'Failed to duplicate session';
      throw new ApiError(response.status, detail);
    }

    return response.json();
  },

  async healthCheck(): Promise<{ status: string }> {
    const response = await fetch(`${API_BASE_URL}/api/health`);
    if (!response.ok) {
      throw new ApiError(response.status, 'Health check failed');
    }
    return response.json();
  },

  /**
   * Get slide deck for a session
   */
  async getSlides(
    sessionId: string,
  ): Promise<{ session_id: string; slide_deck: SlideDeck | null; htmlit?: HtmlitDeckInfo | null }> {
    const response = await fetch(`${API_BASE_URL}/api/sessions/${sessionId}/slides`);

    if (!response.ok) {
      throw new ApiError(response.status, 'Failed to fetch slides');
    }

    return response.json();
  },

  async createTourDemoDeck(): Promise<{ session_id: string; title: string }> {
    const response = await fetch(`${API_BASE_URL}/api/tour/demo-deck`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
    });

    if (!response.ok) {
      throw new ApiError(response.status, 'Failed to create tour demo deck');
    }

    return response.json();
  },

  async runTourDemoStage(
    sessionId: string,
    stage: 'plan' | 'build' | 'review' | 'edit',
  ): Promise<{ session_id: string; stage: string; applied: boolean; slide_count: number }> {
    const response = await fetch(
      `${API_BASE_URL}/api/tour/demo-deck/${sessionId}/stages/${stage}`,
      { method: 'POST', headers: { 'Content-Type': 'application/json' } },
    );
    if (!response.ok) {
      throw new ApiError(response.status, `Failed to run tour demo stage ${stage}`);
    }
    return response.json();
  },

  /**
   * Reorder slides
   */
  async reorderSlides(
    newOrder: number[],
    sessionId: string,
    expectedVersion?: number
  ): Promise<SlideDeck> {
    const response = await fetch(`${API_BASE_URL}/api/slides/reorder`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ new_order: newOrder, session_id: sessionId, expected_version: expectedVersion }),
    });

    if (!response.ok) {
      throw new ApiError(response.status, response.status === 409 ? 'Deck was modified by another user' : 'Failed to reorder slides');
    }

    return response.json();
  },

  /**
   * Update a single slide
   */
  async updateSlide(
    index: number,
    html: string,
    sessionId: string,
    expectedVersion?: number
  ): Promise<Slide> {
    const response = await fetch(`${API_BASE_URL}/api/slides/${index}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ html, session_id: sessionId, expected_version: expectedVersion }),
    });

    if (!response.ok) {
      throw new ApiError(response.status, response.status === 409 ? 'Deck was modified by another user' : 'Failed to update slide');
    }

    return response.json();
  },

  /**
   * Save a slide's talk track and/or speaker notes (never touches the slide HTML).
   * Only the keys present in `fields` are sent; an empty string is a real save.
   */
  async updateSlideNotes(
    index: number,
    fields: { speaker_notes?: string; talk_track?: string },
    sessionId: string,
    slideId?: string,
    expectedVersion?: number
  ): Promise<{ index: number; slide_id: string; speaker_notes: string; talk_track: string; version: number }> {
    const response = await fetch(`${API_BASE_URL}/api/slides/${index}/notes`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        session_id: sessionId,
        ...(fields.speaker_notes !== undefined ? { speaker_notes: fields.speaker_notes } : {}),
        ...(fields.talk_track !== undefined ? { talk_track: fields.talk_track } : {}),
        slide_id: slideId,
        expected_version: expectedVersion,
      }),
    });

    if (!response.ok) {
      throw new ApiError(response.status, response.status === 409 ? 'Deck was modified by another user' : 'Failed to save speaker notes');
    }

    return response.json();
  },

  /**
   * Save one of a person's own lines on an html-it deck: a Read aloud line or a topic's notes, as plain text.
   * `id` is `<slide id>/<n>`, `/settled`, `/whole` or `/notes`; `""` deletes the line. No model call.
   */
  async saveHtmlitLine(
    sessionId: string,
    id: string,
    text: string,
    expectedVersion?: number
  ): Promise<{ id: string; text: string; version: number }> {
    const response = await fetch(`${API_BASE_URL}/api/slides/htmlit/lines`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ session_id: sessionId, id, text, expected_version: expectedVersion }),
    });

    if (!response.ok) {
      throw await htmlitSaveError(response, 'Could not save the line.');
    }

    return response.json();
  },

  /**
   * Save a person's typed text for one element of an html-it slide (`id` is `<topic id>/<child-index path>`), with no
   * model call. `old` is html-it's own text there, so the deck shows the text only while the element still holds it;
   * an empty `text` puts back html-it's own. Answers the saved `{id, text, version}`.
   */
  async saveHtmlitText(
    sessionId: string,
    id: string,
    old: string,
    text: string,
    expectedVersion?: number
  ): Promise<{ id: string; text: string; version: number }> {
    const response = await fetch(`${API_BASE_URL}/api/slides/htmlit/text`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ session_id: sessionId, id, old, text, expected_version: expectedVersion }),
    });

    if (!response.ok) {
      throw await htmlitSaveError(response, 'Could not save the text.');
    }

    return response.json();
  },

  /**
   * Save a person's moved or resized box on an html-it slide (`id` is `<topic id>/<child-index path>`), with no model
   * call. `styles` holds its `translate`, `width` and `height` in whole canvas px, or is `null` to put the box back
   * where html-it put it. Answers the saved `{id, styles, version}`.
   */
  async saveHtmlitLayout(
    sessionId: string,
    id: string,
    styles: Record<string, string> | null,
    expectedVersion?: number
  ): Promise<{ id: string; styles: Record<string, string> | null; version: number }> {
    const response = await fetch(`${API_BASE_URL}/api/slides/htmlit/layout`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ session_id: sessionId, id, styles, expected_version: expectedVersion }),
    });

    if (!response.ok) {
      throw await htmlitSaveError(response, 'Could not save the layout.');
    }

    return response.json();
  },

  /**
   * Save one hand layout gesture that changed several elements (2 to 20) of an html-it deck in one request: each item
   * is `{id, styles}`, `styles` the element's `translate`, `width` and `height`, or `null` to put it back. The server
   * saves all of them or none. Answers the saved `{items, version}`.
   */
  async saveHtmlitLayouts(
    sessionId: string,
    items: { id: string; styles: Record<string, string> | null }[],
    expectedVersion?: number
  ): Promise<{ items: { id: string; styles: Record<string, string> | null }[]; version: number }> {
    const response = await fetch(`${API_BASE_URL}/api/slides/htmlit/layouts`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ session_id: sessionId, items, expected_version: expectedVersion }),
    });

    if (!response.ok) {
      throw await htmlitSaveError(response, 'Could not save the layout.');
    }

    return response.json();
  },

  /**
   * Save one hand gesture on an html-it deck (a Duplicate or a Delete: its layouts, copies and deletes) in one request.
   * Answers the stored `{layout, added, deleted, version}`. Errors as `saveHtmlitLayouts`.
   */
  async saveHtmlitHand(
    sessionId: string,
    hand: {
      layout: { id: string; styles: Record<string, string> | null }[];
      added: { id: string; entry: Record<string, unknown> | null }[];
      deleted: { id: string; entry: Record<string, unknown> | null }[];
    },
    expectedVersion?: number
  ): Promise<{
    layout: { id: string; styles: Record<string, string> | null }[];
    added: { id: string; entry: Record<string, unknown> | null }[];
    deleted: { id: string; entry: Record<string, unknown> | null }[];
    version: number;
  }> {
    const response = await fetch(`${API_BASE_URL}/api/slides/htmlit/hand`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        session_id: sessionId,
        layout: hand.layout,
        added: hand.added,
        deleted: hand.deleted,
        expected_version: expectedVersion,
      }),
    });

    if (!response.ok) {
      throw await htmlitSaveError(response, 'Could not save the layout.');
    }

    return response.json();
  },

  /**
   * Give an html-it deck a design system's look (`designSystemId`), or html-it's own look (`null`). Answers the saved
   * `{design_system_id, version}`.
   */
  async saveHtmlitLook(
    sessionId: string,
    designSystemId: number | null,
    expectedVersion?: number
  ): Promise<{ design_system_id: number | null; version: number }> {
    const response = await fetch(`${API_BASE_URL}/api/slides/htmlit/look`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ session_id: sessionId, design_system_id: designSystemId, expected_version: expectedVersion }),
    });

    if (!response.ok) {
      throw await htmlitSaveError(response, 'Could not save the look.');
    }

    return response.json();
  },

  /** Save an html-it deck's builds level (`medium`, `on` or `off`). Answers the saved `{builds_level, version}`. */
  async saveHtmlitBuildsLevel(
    sessionId: string,
    level: 'medium' | 'on' | 'off',
    expectedVersion?: number
  ): Promise<{ builds_level: 'medium' | 'on' | 'off'; version: number }> {
    const response = await fetch(`${API_BASE_URL}/api/slides/htmlit/builds`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ session_id: sessionId, level, expected_version: expectedVersion }),
    });

    if (!response.ok) {
      throw await htmlitSaveError(response, 'Could not save the builds level.');
    }

    return response.json();
  },

  /** Read an html-it deck's story (without a person's own edits) and the deck version it belongs to. */
  async getHtmlitStory(sessionId: string): Promise<{ story: Record<string, unknown>; version: number }> {
    const response = await fetch(
      `${API_BASE_URL}/api/slides/htmlit/story?session_id=${encodeURIComponent(sessionId)}`
    );
    if (!response.ok) {
      throw new ApiError(response.status, 'Could not load the story.');
    }
    return response.json();
  },

  /** Save an edited story; the server checks it, rebuilds the deck and answers with the new version. */
  async saveHtmlitStory(
    sessionId: string,
    story: Record<string, unknown>,
    expectedVersion?: number
  ): Promise<{ version: number }> {
    const response = await fetch(`${API_BASE_URL}/api/slides/htmlit/story`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ session_id: sessionId, story, expected_version: expectedVersion }),
    });

    if (!response.ok) {
      const fallback = 'Could not save the story.';
      if (response.status !== 400 && response.status !== 413) throw await htmlitSaveError(response, fallback, false);
      let message = fallback;
      if (response.status === 413) message = 'The story is too long to save.';
      else {
        try {
          const body = await response.json();
          const detail = body?.detail;
          if (
            Array.isArray(detail) &&
            detail.length > 0 &&
            detail.every((item: unknown) => typeof item === 'string')
          ) {
            message = detail.join('\n');
          }
        } catch {
          // not JSON: keep the fallback
        }
      }
      throw new ApiError(response.status, message);
    }

    return response.json();
  },

  /**
   * Duplicate a slide
   */
  async duplicateSlide(
    index: number,
    sessionId: string,
    expectedVersion?: number
  ): Promise<SlideDeck> {
    const response = await fetch(`${API_BASE_URL}/api/slides/${index}/duplicate`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ session_id: sessionId, expected_version: expectedVersion }),
    });

    if (!response.ok) {
      throw new ApiError(response.status, response.status === 409 ? 'Deck was modified by another user' : 'Failed to duplicate slide');
    }

    return response.json();
  },

  /**
   * Delete a slide
   */
  async deleteSlide(
    index: number,
    sessionId: string,
    expectedVersion?: number
  ): Promise<SlideDeck> {
    const params = new URLSearchParams({ session_id: sessionId });
    if (expectedVersion !== undefined) params.set('expected_version', String(expectedVersion));
    const response = await fetch(`${API_BASE_URL}/api/slides/${index}?${params}`, {
      method: 'DELETE',
    });

    if (!response.ok) {
      throw new ApiError(response.status, response.status === 409 ? 'Deck was modified by another user' : 'Failed to delete slide');
    }

    return response.json();
  },

  /**
   * Insert a blank slide at `position` (0..n; n appends).
   *
   * No `html` is sent: the server builds the deck's own blank shell. The response is the deck plus
   * `inserted_slide_id` / `inserted_position`, which the viewer uses to select the new slide once the
   * refetched deck has rendered.
   *
   * On a failure the server's own text is surfaced when it sent one (FastAPI's 409 / 423 body is
   * `{"detail": "<sentence>"}`); a validation list, an object, or a non-JSON body (a proxy page)
   * falls back to a generic message.
   */
  async insertSlide(
    position: number,
    sessionId: string,
    expectedVersion?: number
  ): Promise<SlideDeck & { inserted_slide_id?: string; inserted_position?: number }> {
    const response = await fetch(`${API_BASE_URL}/api/slides`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        session_id: sessionId,
        position,
        expected_version: expectedVersion,
      }),
    });

    if (!response.ok) {
      let detail: unknown;
      try {
        detail = (await response.json())?.detail;
      } catch {
        detail = undefined;
      }
      throw new ApiError(
        response.status,
        typeof detail === 'string' ? detail : 'Failed to insert slide'
      );
    }

    return response.json();
  },

  /**
   * Update a slide's verification result
   * Persists verification with the session so it survives refresh/restore
   */
  async updateSlideVerification(
    index: number,
    sessionId: string,
    verification: VerificationResult | null
  ): Promise<SlideDeck> {
    const response = await fetch(`${API_BASE_URL}/api/slides/${index}/verification`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ session_id: sessionId, verification }),
    });

    if (!response.ok) {
      throw new ApiError(response.status, 'Failed to update slide verification');
    }

    return response.json();
  },

  /**
   * Stream chat messages via Server-Sent Events
   * 
   * @param sessionId - Session ID
   * @param message - User message
   * @param slideContext - Optional slide context for editing
   * @param onEvent - Callback for each streaming event
   * @param onError - Callback for errors
   * @returns Function to cancel the stream
   */
  streamChat(
    sessionId: string,
    message: string,
    slideContext: SlideContext | undefined,
    onEvent: (event: StreamEvent) => void,
    onError: (error: Error) => void,
    imageIds?: string[],
    agentConfig?: AgentConfig,
    deckMode?: DeckMode,
    stageSlide?: StageSlideContext,
    stageElements?: StageElementRef[],
  ): () => void {
    const controller = new AbortController();

    const runStream = async () => {
      try {
        const response = await fetch(`${API_BASE_URL}/api/chat/stream`, {
          method: 'POST',
          headers: {
            'Content-Type': 'application/json',
          },
          body: JSON.stringify({
            session_id: sessionId || undefined,
            message,
            slide_context: slideContext,
            image_ids: imageIds,
            agent_config: agentConfig,
            deck_mode: deckMode,
            stage_slide: stageSlide,
            stage_elements: agentStageElements(deckMode, stageElements),
          }),
          signal: controller.signal,
        });

        if (!response.ok) {
          const error = await response.json().catch(() => ({}));
          const det = error.detail;
          throw new ApiError(
            response.status,
            (typeof det === 'object' && det !== null && typeof det.message === 'string')
              ? det.message
              : (det || 'Failed to start streaming'),
          );
        }

        const reader = response.body?.getReader();
        if (!reader) {
          throw new Error('No response body');
        }

        const decoder = new TextDecoder();
        let buffer = '';

        while (true) {
          const { done, value } = await reader.read();
          if (done) break;

          buffer += decoder.decode(value, { stream: true });

          // Process complete SSE events
          const lines = buffer.split('\n');
          buffer = lines.pop() || ''; // Keep incomplete line in buffer
          
          for (const line of lines) {
            if (line.startsWith('event: ')) {
              // Event type is embedded in the JSON data, skip this line
              continue;
            } else if (line.startsWith('data: ')) {
              const data = line.slice(6);
              try {
                const event = JSON.parse(data) as StreamEvent;
                onEvent(event);
              } catch (e) {
                console.warn('Failed to parse SSE data:', data, e);
              }
            }
          }
        }
      } catch (error) {
        if (error instanceof Error && error.name === 'AbortError') {
          // Stream was cancelled, don't report as error
          return;
        }
        onError(error instanceof Error ? error : new Error(String(error)));
      }
    };

    runStream();

    // Return cancel function
    return () => {
      controller.abort();
    };
  },

  /**
   * Submit a chat request for async processing (polling-based)
   * 
   * @param sessionId - Session ID
   * @param message - User message
   * @param slideContext - Optional slide context for editing
   * @returns Promise with request_id
   */
  async submitChatAsync(
    sessionId: string,
    message: string,
    slideContext?: SlideContext,
    imageIds?: string[],
    agentConfig?: AgentConfig,
    deckMode?: DeckMode,
    stageSlide?: StageSlideContext,
    stageElements?: StageElementRef[],
  ): Promise<{ request_id: string }> {
    const response = await fetch(`${API_BASE_URL}/api/chat/async`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        session_id: sessionId || undefined,
        message,
        slide_context: slideContext,
        image_ids: imageIds,
        agent_config: agentConfig,
        deck_mode: deckMode,
        stage_slide: stageSlide,
        stage_elements: agentStageElements(deckMode, stageElements),
      }),
    });

    if (!response.ok) {
      const error = await response.json().catch(() => ({}));
      const det = error.detail;
      throw new ApiError(
        response.status,
        (typeof det === 'object' && det !== null && typeof det.message === 'string')
          ? det.message
          : (det || 'Failed to submit chat'),
      );
    }

    return response.json();
  },

  /**
   * Poll for chat request status and new messages
   * 
   * @param requestId - Request ID from submitChatAsync
   * @param afterMessageId - Return messages after this ID
   * @returns Promise with poll response
   */
  async pollChat(
    requestId: string,
    afterMessageId: number = 0,
    slideCursor?: number,
    revisionsAfter?: number,
  ): Promise<PollResponse> {
    // E0: hand slide_cursor back when polling so the backend delivers only
    // the slides not yet seen by the client.  Only appended when > 0 to
    // avoid changing the URL shape for requests that carry no cursor.
    const cursorParam = slideCursor != null && slideCursor > 0 ? `&slide_cursor=${slideCursor}` : '';
    // The previous response's revision_mark, so the backend returns only the
    // delivered slides rewritten since then.  Absent on the first poll.
    const revisionsParam = revisionsAfter != null ? `&revisions_after=${revisionsAfter}` : '';
    const response = await fetch(
      `${API_BASE_URL}/api/chat/poll/${requestId}?after_message_id=${afterMessageId}${cursorParam}${revisionsParam}`,
    );

    if (!response.ok) {
      const error = await response.json().catch(() => ({}));
      throw new ApiError(response.status, error.detail || 'Failed to poll chat');
    }

    return response.json();
  },

  /**
   * Ask the backend to stop a running chat turn.  200 and 409 resolve with the
   * body's outcome (a 409 is a refusal, not a failure); anything else rejects.
   */
  async cancelChat(requestId: string): Promise<CancelChatResult> {
    const response = await fetch(`${API_BASE_URL}/api/chat/cancel/${requestId}`, { method: 'POST' });
    if (response.ok) {
      return response.json();
    }
    if (response.status === 409) {
      const body = await response.json().catch(() => ({}));
      if (!body.outcome) throw new ApiError(409, body.detail || 'Failed to cancel chat');
      return { outcome: body.outcome, detail: body.detail };
    }
    const error = await response.json().catch(() => ({}));
    throw new ApiError(response.status, error.detail || 'Failed to cancel chat');
  },

  /**
   * Start polling for chat messages
   * 
   * @param sessionId - Session ID
   * @param message - User message
   * @param slideContext - Optional slide context
   * @param onEvent - Callback for each event
   * @param onError - Callback for errors
   * @returns Function to cancel polling
   */
  startPolling(
    sessionId: string,
    message: string,
    slideContext: SlideContext | undefined,
    onEvent: (event: StreamEvent) => void,
    onError: (error: Error) => void,
    imageIds?: string[],
    agentConfig?: AgentConfig,
    deckMode?: DeckMode,
    stageSlide?: StageSlideContext,
    stageElements?: StageElementRef[],
  ): () => void {
    let cancelled = false;
    let pollInterval: ReturnType<typeof setInterval> | null = null;

    (async () => {
      try {
        const { request_id } = await this.submitChatAsync(sessionId, message, slideContext, imageIds, agentConfig, deckMode, stageSlide, stageElements);

        if (cancelled) return;
        onEvent({ type: 'request_accepted', request_id });

        let lastMessageId = 0;
        // E0: track the next-slide cursor so we hand it back on each poll,
        // letting the backend deliver only slides not yet released to this client.
        let slidesCursor = 0;
        // The server's revision_mark from the last poll; undefined until one arrives.
        let revisionMark: number | undefined;
        // #319: the highest turn_progress seq forwarded so far.
        let lastProgressSeq = 0;
        // Whether this turn was last reported as waiting for a free job runner.
        let queued = false;
        // Whether a poll is waiting for its answer.  A tick that finds one does
        // nothing: a poll slower than the interval used to be overlapped by polls
        // carrying the same stale lastMessageId, each forwarding the same rows.
        let polling = false;
        // The persisted messages already forwarded, by id, so a row the server
        // sends again (its cursor is the last row by created_at, not the highest
        // id) is not drawn twice.
        const forwardedMessageIds = new Set<number>();

        pollInterval = setInterval(async () => {
          if (cancelled) {
            if (pollInterval) clearInterval(pollInterval);
            return;
          }
          if (polling) return;
          polling = true;

          try {
            const response = await this.pollChat(
              request_id,
              lastMessageId,
              slidesCursor > 0 ? slidesCursor : undefined,
              revisionMark,
            );

            // A stop pressed while this poll was in flight: forward nothing.
            if (cancelled) return;

            // A turn waiting for a free job runner: pending, and not started (no
            // progress yet).  Forwarded once when it starts waiting and once when it
            // stops, so a turn that never waits forwards nothing.
            const waiting = response.status === 'pending' && !response.turn_progress;
            if (waiting !== queued) {
              queued = waiting;
              onEvent({ type: 'queued', queued });
            }

            // Process new events (streaming path emits real slide_ready events here)
            for (const event of response.events) {
              if (event.message_id != null) {
                if (forwardedMessageIds.has(event.message_id)) continue;
                forwardedMessageIds.add(event.message_id);
              }
              onEvent(event);
              // E0: keep the cursor up-to-date as slide_ready events arrive
              if (event.type === 'slide_ready' && event.slide_cursor != null) {
                slidesCursor = event.slide_cursor;
              }
            }

            // E10: translate top-level slides batch (polling path) into slide_ready events.
            // The streaming path delivers slides as events above; the polling path delivers
            // them as response.slides + response.slide_cursor.  Both must reach onEvent as
            // slide_ready before the complete event so the deck builds incrementally.
            if (response.slides && response.slides.length > 0) {
              for (const slide of response.slides) {
                onEvent({
                  type: 'slide_ready',
                  position: slide.position,
                  html: slide.html,
                  scripts: slide.scripts,
                  agent: slide.agent,
                  slide_cursor: response.slide_cursor,
                });
              }
            }
            // E10: advance the cursor from the top-level response field (polling path).
            // The streaming path advances it from events above; here we take the max so
            // whichever path fired last wins and we never go backwards.
            if (response.slide_cursor != null && response.slide_cursor > slidesCursor) {
              slidesCursor = response.slide_cursor;
            }

            // A delivered draft replaced by its reviewed or fixed version.  These
            // positions are all below the cursor, so they reach the same
            // slide_ready handler, which replaces a slide that already exists.
            for (const slide of response.slide_revisions ?? []) {
              onEvent({
                type: 'slide_ready',
                position: slide.position,
                html: slide.html,
                scripts: slide.scripts,
                agent: slide.agent,
                slide_cursor: slidesCursor,
              });
            }
            if (response.revision_mark != null) {
              revisionMark = response.revision_mark;
            }

            // #319: the graph's stage summary.  Re-sent on every poll while the turn
            // runs; forward it only when it is newer than the last one forwarded.
            const progress = response.turn_progress;
            if (progress && typeof progress.seq === 'number' && progress.seq > lastProgressSeq) {
              lastProgressSeq = progress.seq;
              onEvent({ type: 'turn_progress', turn_progress: progress });
            }

            lastMessageId = response.last_message_id;

            // Stop polling on completion
            if (response.status === 'completed' || response.status === 'error' || response.status === 'cancelled') {
              if (pollInterval) clearInterval(pollInterval);

              if (response.status === 'cancelled') {
                onEvent({ type: 'cancelled', rollback: response.rollback ?? null });
              } else if (response.status === 'error') {
                onError(new ChatTurnError(response.error || CHAT_TURN_FALLBACK_ERROR, response.rollback ?? null));
              } else if (response.result) {
                // Emit session_title event if title was generated
                if (response.result.session_title) {
                  onEvent({
                    type: 'session_title',
                    session_title: response.result.session_title,
                  });
                }
                // Emit complete event
                onEvent({
                  type: 'complete',
                  slides: response.result.slides,
                  raw_html: response.result.raw_html,
                  replacement_info: response.result.replacement_info,
                  experiment_url: response.result.experiment_url,
                  metadata: response.result.metadata,
                });
              }
            }
          } catch (err) {
            console.error('Poll error:', err);
            // Don't stop polling on transient errors
          } finally {
            polling = false;
          }
        }, POLL_INTERVAL_MS);

      } catch (err) {
        if (!cancelled) onError(err instanceof Error ? err : new Error('Failed to start chat'));
      }
    })();

    // Return cancel function
    return () => {
      cancelled = true;
      if (pollInterval) clearInterval(pollInterval);
    };
  },

  /**
   * Send a chat message using the appropriate method (SSE or polling)
   * 
   * Automatically detects the environment and uses:
   * - SSE streaming for local development
   * - Polling for Databricks Apps (its proxy ends a request after about 300 s,
   *   and a turn can run longer)
   * 
   * @param sessionId - Session ID
   * @param message - User message
   * @param slideContext - Optional slide context
   * @param onEvent - Callback for each event
   * @param onError - Callback for errors
   * @returns Function to cancel the request
   */
  sendChatMessage(
    sessionId: string,
    message: string,
    slideContext: SlideContext | undefined,
    onEvent: (event: StreamEvent) => void,
    onError: (error: Error) => void,
    imageIds?: string[],
    agentConfig?: AgentConfig,
    deckMode?: DeckMode,
    stageSlide?: StageSlideContext,
    stageElements?: StageElementRef[],
  ): () => void {
    if (isPollingMode()) {
      return this.startPolling(sessionId, message, slideContext, onEvent, onError, imageIds, agentConfig, deckMode, stageSlide, stageElements);
    } else {
      return this.streamChat(sessionId, message, slideContext, onEvent, onError, imageIds, agentConfig, deckMode, stageSlide, stageElements);
    }
  },

  // ============ Image API ============

  async uploadImage(
    file: File,
    metadata: { tags?: string[]; description?: string; category?: string; saveToLibrary?: boolean } = {}
  ): Promise<ImageAsset> {
    const formData = new FormData();
    formData.append('file', file);
    if (metadata.tags) formData.append('tags', JSON.stringify(metadata.tags));
    if (metadata.description) formData.append('description', metadata.description);
    if (metadata.category) formData.append('category', metadata.category);
    if (metadata.saveToLibrary === false) formData.append('save_to_library', 'false');

    const response = await fetch(`${API_BASE_URL}/api/images/upload`, {
      method: 'POST',
      body: formData,
    });
    if (!response.ok) {
      const error = await response.json().catch(() => ({}));
      throw new ApiError(response.status, error.detail || 'Upload failed');
    }
    return response.json();
  },

  async listImages(params?: { category?: string; query?: string }): Promise<ImageListResponse> {
    const searchParams = new URLSearchParams();
    if (params?.category) searchParams.set('category', params.category);
    if (params?.query) searchParams.set('query', params.query);

    const url = `${API_BASE_URL}/api/images${searchParams.toString() ? '?' + searchParams : ''}`;
    const response = await fetch(url);
    if (!response.ok) throw new ApiError(response.status, 'Failed to list images');
    return response.json();
  },

  async getImage(token: string): Promise<ImageAsset> {
    const response = await fetch(`${API_BASE_URL}/api/images/${encodeURIComponent(token)}`);
    if (!response.ok) throw new ApiError(response.status, 'Failed to get image');
    return response.json();
  },

  async getImageData(imageId: string): Promise<ImageDataResponse> {
    const response = await fetch(`${API_BASE_URL}/api/images/${imageId}/data`);
    if (!response.ok) throw new ApiError(response.status, 'Failed to get image data');
    return response.json();
  },

  async updateImage(
    imageId: string,
    updates: { tags?: string[]; description?: string; category?: string }
  ): Promise<ImageAsset> {
    const response = await fetch(`${API_BASE_URL}/api/images/${imageId}`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(updates),
    });
    if (!response.ok) throw new ApiError(response.status, 'Failed to update image');
    return response.json();
  },

  async deleteImage(imageId: string): Promise<void> {
    const response = await fetch(`${API_BASE_URL}/api/images/${imageId}`, {
      method: 'DELETE',
    });
    if (!response.ok) throw new ApiError(response.status, 'Failed to delete image');
  },

  // ---- AI image generation ----

  /** Never throws: any failure resolves to "unavailable" so the UI just hides the feature. */
  async imageGenerationOptions(): Promise<ImageGenerationOptions> {
    const unavailable: ImageGenerationOptions = {
      available: false,
      max_prompt_chars: 0,
      default_preset: null,
      presets: [],
      edit: null,
    };
    try {
      const response = await fetch(`${API_BASE_URL}/api/images/generate/available`);
      if (!response.ok) return unavailable;
      return (await response.json()) as ImageGenerationOptions;
    } catch {
      return unavailable;
    }
  },

  async generateImage(
    req: ImageGenerationRequest,
    onProgress?: ProgressCallback,
  ): Promise<ImageAsset> {
    const response = await fetch(`${API_BASE_URL}/api/images/generate`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(req),
    });
    return runImageGenerationJob(response, onProgress);
  },

  async editImageWithPrompt(
    imageId: string,
    req: ImageEditRequest,
    onProgress?: ProgressCallback,
  ): Promise<ImageAsset> {
    const response = await fetch(`${API_BASE_URL}/api/images/${imageId}/edit`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(req),
    });
    return runImageGenerationJob(response, onProgress);
  },

  // ============ Verification API ============

  /**
   * Verify a slide's numerical accuracy against source data.
   *
   * Verification rides on LLM/Genie backends that intermittently 5xx under
   * load; a transient failure retries with backoff (2 retries: 1s, 3s)
   * before surfacing — callers then render their graceful error state
   * instead of failing the whole pass on a blip.
   */
  async verifySlide(
    sessionId: string,
    slideIndex: number
  ): Promise<{
    score: number;
    rating: string;
    explanation: string;
    issues: Array<{ type: string; detail: string }>;
    duration_ms: number;
    trace_id?: string;
    genie_conversation_id?: string;
    error: boolean;
    error_message?: string;
  }> {
    const RETRY_DELAYS_MS = [1000, 3000];
    for (let attempt = 0; ; attempt++) {
      let response: Response;
      try {
        response = await fetch(`${API_BASE_URL}/api/verification/${slideIndex}`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ session_id: sessionId }),
        });
      } catch (networkErr) {
        // Network blip — retry like a 5xx.
        if (attempt < RETRY_DELAYS_MS.length) {
          console.warn(
            `[verify] slide ${slideIndex} network error, retrying in ${RETRY_DELAYS_MS[attempt]}ms`,
          );
          await new Promise((r) => setTimeout(r, RETRY_DELAYS_MS[attempt]));
          continue;
        }
        throw networkErr;
      }

      if (response.status >= 500 && attempt < RETRY_DELAYS_MS.length) {
        console.warn(
          `[verify] slide ${slideIndex} got HTTP ${response.status}, retrying in ${RETRY_DELAYS_MS[attempt]}ms`,
        );
        await new Promise((r) => setTimeout(r, RETRY_DELAYS_MS[attempt]));
        continue;
      }

      if (!response.ok) {
        const error = await response.json().catch(() => ({}));
        throw new ApiError(response.status, error.detail || 'Failed to verify slide');
      }

      return response.json();
    }
  },

  /**
   * Submit feedback on a verification result
   * Feedback is linked to the original verification trace for labeling/review
   */
  async submitVerificationFeedback(
    sessionId: string,
    slideIndex: number,
    isPositive: boolean,
    rationale?: string,
    traceId?: string  // Links feedback to the verification trace in MLflow
  ): Promise<{ status: string; message: string; linked_to_trace: boolean }> {
    const response = await fetch(`${API_BASE_URL}/api/verification/${slideIndex}/feedback`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        session_id: sessionId,
        slide_index: slideIndex,
        is_positive: isPositive,
        rationale,
        trace_id: traceId,
      }),
    });

    if (!response.ok) {
      const error = await response.json().catch(() => ({}));
      throw new ApiError(response.status, error.detail || 'Failed to submit feedback');
    }

    return response.json();
  },

  /**
   * Get the Genie conversation link for viewing source data
   */
  async getGenieLink(sessionId: string, spaceId?: string): Promise<{
    has_genie_conversation: boolean;
    conversation_id?: string;
    url?: string;
    message: string;
  }> {
    let url = `${API_BASE_URL}/api/verification/genie-link?session_id=${encodeURIComponent(sessionId)}`;
    if (spaceId) {
      url += `&space_id=${encodeURIComponent(spaceId)}`;
    }
    const response = await fetch(url);

    if (!response.ok) {
      const error = await response.json().catch(() => ({}));
      throw new ApiError(response.status, error.detail || 'Failed to get Genie link');
    }

    return response.json();
  },

  // ============ PPTX Export (polling-based for large decks) ============

  /**
   * Response from async export endpoints
   */


  /**
   * Start async PPTX export
   * 
   * @param sessionId - Session ID
   * @param useScreenshot - Whether to use screenshots for chart rendering
   * @param chartImages - Pre-captured chart images
   * @returns Promise with job_id
   */
  async startPPTXExport(
    sessionId: string,
    useScreenshot: boolean = true,
    chartImages?: Array<Array<{ canvas_id: string; base64_data: string }>>,
  ): Promise<{ job_id: string; status: string; total_slides: number }> {
    const response = await fetch(`${API_BASE_URL}/api/export/pptx/async`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        session_id: sessionId,
        use_screenshot: useScreenshot,
        chart_images: chartImages,
      }),
    });

    if (!response.ok) {
      const error = await response.json().catch(() => ({}));
      throw new ApiError(response.status, error.detail || 'Failed to start export');
    }

    return response.json();
  },

  /**
   * Poll for PPTX export status
   * 
   * @param jobId - Job ID from startPPTXExport
   * @returns Promise with export status
   */
  async pollPPTXExport(jobId: string): Promise<{
    job_id: string;
    status: 'pending' | 'running' | 'completed' | 'error';
    progress: number;
    total_slides: number;
    error?: string;
  }> {
    const response = await fetch(`${API_BASE_URL}/api/export/pptx/poll/${jobId}`);

    if (!response.ok) {
      const error = await response.json().catch(() => ({}));
      throw new ApiError(response.status, error.detail || 'Failed to poll export');
    }

    return response.json();
  },

  /**
   * Download completed PPTX export
   * 
   * @param jobId - Job ID from startPPTXExport
   * @returns Promise with PPTX file as Blob
   */
  async downloadPPTX(jobId: string): Promise<Blob> {
    const response = await fetch(`${API_BASE_URL}/api/export/pptx/download/${jobId}`);

    if (!response.ok) {
      const error = await response.json().catch(() => ({}));
      throw new ApiError(response.status, error.detail || 'Failed to download PPTX');
    }

    return response.blob();
  },

  /**
   * Probe whether the editable-PPTX sidecar is installed on the backend.
   * Returned `available: false` means the button should not render / be disabled.
   */
  async editableExportAvailable(): Promise<{ available: boolean }> {
    try {
      const response = await fetch(`${API_BASE_URL}/api/export/pptx/editable/available`);
      if (!response.ok) return { available: false };
      return response.json();
    } catch {
      return { available: false };
    }
  },

  /**
   * Editable-PPTX export — four modes matching Claude Design's picker:
   *   'universal'     (default) - substitute to Arial/Consolas
   *   'custom'        - keep authored brand fonts (best if user has them)
   *   'google_slides' - keep brand names; Google Slides pulls from Google Fonts
   *   'screenshot'    - render each slide to PNG via html2canvas and embed
   *                     as a picture per slide (pixel-perfect, not editable)
   */
  async exportPptxEditable(
    deck: import('../types/slide').SlideDeck,
    sessionId?: string,
    fontMode: 'universal' | 'custom' | 'google_slides' | 'screenshot' = 'universal',
  ): Promise<Blob> {
    if (fontMode === 'screenshot') {
      return this._exportPptxScreenshot(deck, sessionId);
    }
    const { extractSlideRecordsForExport } = await import('./domWalker');
    const slides = await extractSlideRecordsForExport(deck, fontMode);
    const response = await fetch(`${API_BASE_URL}/api/export/pptx/editable/from-records`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        session_id: sessionId || null,
        title: deck.title || 'slides',
        slides,
        font_mode: fontMode,
      }),
    });
    if (!response.ok) {
      const error = await response.json().catch(() => ({}));
      throw new ApiError(response.status, error.detail || 'Editable PPTX export failed');
    }
    return response.blob();
  },

  /**
   * The "huashu" editable PPTX export. Sends session_id; backend fetches the
   * deck and runs the snapshot engine (server-side Playwright reads each
   * slide's complete HTML as the browser laid it out, pptxgenjs writes it).
   * Returns the .pptx blob plus per-slide validation failures (parsed
   * from the X-Huashu-Failures response header) so the UI can surface
   * what the export rejected.
   */
  async huashuExportAvailable(): Promise<{ available: boolean }> {
    try {
      const response = await fetch(`${API_BASE_URL}/api/export/pptx/editable/huashu/available`);
      if (!response.ok) return { available: false };
      return response.json();
    } catch {
      return { available: false };
    }
  },

  async exportPptxHuashu(sessionId: string, route: 'from-html' | 'htmlit' = 'from-html'): Promise<{
    blob: Blob;
    totalSlides: number;
    succeeded: number;
    failures: Array<{ slide_index: number; error: string }>;
  }> {
    // 'htmlit' builds an html-it deck's topics on the server (one slide per topic).
    const response = await fetch(`${API_BASE_URL}/api/export/pptx/editable/huashu/${route}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ session_id: sessionId }),
    });
    if (!response.ok) {
      let detail: any = null;
      try { detail = await response.json(); } catch { /* binary or empty */ }
      const msg = detail?.detail?.message || detail?.detail || `huashu export failed (HTTP ${response.status})`;
      const err = new ApiError(response.status, typeof msg === 'string' ? msg : JSON.stringify(msg));
      (err as any).failures = detail?.detail?.failures || [];
      throw err;
    }
    const failuresHeader = response.headers.get('X-Huashu-Failures');
    const totalSlides = parseInt(response.headers.get('X-Huashu-Total-Slides') || '0', 10);
    const succeeded = parseInt(response.headers.get('X-Huashu-Succeeded') || '0', 10);
    let failures: Array<{ slide_index: number; error: string }> = [];
    if (failuresHeader) {
      try { failures = JSON.parse(failuresHeader); } catch { /* malformed header */ }
    }
    const blob = await response.blob();
    return { blob, totalSlides, succeeded, failures };
  },

  async _exportPptxScreenshot(
    deck: import('../types/slide').SlideDeck,
    sessionId?: string,
  ): Promise<Blob> {
    // Reuse the html2canvas + iframe capture already proven by pdf_client.ts.
    const { captureDeckAsPngDataUrls } = await import('./screenshotCapture');
    const images = await captureDeckAsPngDataUrls(deck);
    const response = await fetch(`${API_BASE_URL}/api/export/pptx/editable/from-images`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        session_id: sessionId || null,
        title: deck.title || 'slides',
        images,
        notes: deck.slides.map((s) => presenterPaneText(s)),
        width_px: 1280,
        height_px: 720,
      }),
    });
    if (!response.ok) {
      const error = await response.json().catch(() => ({}));
      throw new ApiError(response.status, error.detail || 'Screenshot PPTX export failed');
    }
    return response.blob();
  },

  /**
   * Export slides to PowerPoint format using async polling
   * 
   * This method handles the full export flow:
   * 1. Capture charts client-side
   * 2. Start async export
   * 3. Poll until complete
   * 4. Download the file
   * 
   * @param sessionId - Session ID
   * @param useScreenshot - Whether to use screenshots for chart rendering
   * @param slideDeck - Slide deck to capture charts from
   * @param onProgress - Optional callback for progress updates
   * @returns Promise with PPTX file as Blob
   */
  async exportToPPTX(
    sessionId: string, 
    useScreenshot: boolean = true,
    slideDeck?: import('../types/slide').SlideDeck,
    onProgress?: (progress: number, total: number, status: string) => void,
  ): Promise<Blob> {
    // Step 1: Capture chart images client-side
    const chartImages = (useScreenshot && slideDeck)
      ? await captureChartImages(slideDeck, onProgress)
      : undefined;

    // Step 2: Start async export
    onProgress?.(0, slideDeck?.slides.length || 0, 'Starting export...');
    const { job_id } = await this.startPPTXExport(sessionId, useScreenshot, chartImages);
    console.log(`[PPTX_EXPORT] Job started: ${job_id}`);

    // Step 3: Poll until complete
    const status = await pollExportJob(
      `${API_BASE_URL}/api/export/pptx/poll/${job_id}`,
      'PPTX_EXPORT',
      onProgress,
    );

    // Step 4: Download the file
    onProgress?.(status.total_slides, status.total_slides, 'Downloading...');
    return this.downloadPPTX(job_id);
  },

  // =========================================================================
  // Google Slides Export API
  // =========================================================================

  /**
   * Check if the current user has a valid Google OAuth token.
   */
  async checkGoogleSlidesAuth(): Promise<{ authorized: boolean; has_credentials: boolean }> {
    const response = await fetch(
      `${API_BASE_URL}/api/export/google-slides/auth/status`
    );
    if (!response.ok) {
      return { authorized: false, has_credentials: false };
    }
    const data = await response.json();
    return {
      authorized: Boolean(data.authorized),
      has_credentials: Boolean(data.has_credentials),
    };
  },

  /**
   * Drop the current user's stored Google OAuth token (Tellr-side disconnect).
   */
  async revokeGoogleSlidesAuth(): Promise<void> {
    const response = await fetch(
      `${API_BASE_URL}/api/export/google-slides/auth`,
      { method: 'DELETE' }
    );
    if (!response.ok) {
      const error = await response.json().catch(() => ({}));
      throw new ApiError(response.status, error.detail || 'Failed to disconnect Google account');
    }
  },

  /**
   * Get the Google OAuth consent URL.
   */
  async getGoogleSlidesAuthUrl(): Promise<{ url: string }> {
    const response = await fetch(
      `${API_BASE_URL}/api/export/google-slides/auth/url`
    );
    if (!response.ok) {
      const error = await response.json().catch(() => ({}));
      throw new ApiError(response.status, error.detail || 'Failed to get auth URL');
    }
    return response.json();
  },

  /**
   * Export slides to Google Slides via the snapshot engine (server-side
   * Playwright + Chromium read each slide as the browser laid it out, and
   * the deck is written for Google Slides) → Drive auto-convert.
   *
   * Tries the high-fidelity pipeline first. On 503 ("not available" — the
   * deployment hasn't been bootstrapped yet, the one status the route answers
   * for that alone) falls back to the records pipeline (DOM walker →
   * pptxgenjs) so deployments without the runtime artifacts keep working in
   * slow-but-functional mode. Any other error is thrown with the route's
   * message for the UI to show, never fallen back on: a 429 when the worker's
   * exports are busy, a 504 when the export ran past its timeout, a 500 when
   * it failed otherwise.
   *
   * Drive auto-converts on upload (mimeType=application/vnd.google-apps.
   * presentation). Single synchronous round-trip — no polling.
   */
  async exportToGoogleSlides(
    sessionId: string,
    slideDeck?: import('../types/slide').SlideDeck,
    onProgress?: (progress: number, total: number, status: string) => void,
  ): Promise<{
    presentation_id: string;
    presentation_url: string;
    alreadyOpened: boolean;
    totalSlides: number | null;
    succeeded: number | null;
    failures: Array<{ slide_index: number; error: string }>;
  }> {
    const total = slideDeck?.slides.length ?? 0;
    onProgress?.(0, total, 'Rendering slides server-side…');

    // Try Claude Design path first.
    let response = await fetch(`${API_BASE_URL}/api/export/google-slides/from-huashu`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ session_id: sessionId }),
    });

    // Fallback: if Claude Design path is unavailable on this deployment
    // (lib bundle / chromium not bootstrapped), retry with the records
    // pipeline so the user still gets a working export.
    if (response.status === 503 && slideDeck) {
      onProgress?.(0, total, 'Falling back to records pipeline (slower)…');
      const { extractSlideRecordsForExport } = await import('./domWalker');
      const slides = await extractSlideRecordsForExport(slideDeck, 'google_slides');
      response = await fetch(`${API_BASE_URL}/api/export/google-slides/from-records`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          session_id: sessionId,
          title: slideDeck.title || 'Presentation',
          slides,
          font_mode: 'google_slides',
        }),
      });
    }

    if (!response.ok) {
      const error = await response.json().catch(() => ({}));
      throw new ApiError(response.status, error.detail || 'Google Slides export failed');
    }

    const { presentation_id, presentation_url, total_slides, succeeded, failures } =
      await response.json();
    onProgress?.(total, total, 'Done!');
    return {
      presentation_id,
      presentation_url,
      alreadyOpened: false,
      totalSlides: total_slides ?? null,
      succeeded: succeeded ?? null,
      failures: Array.isArray(failures) ? failures : [],
    };
  },

  /**
   * Google Slides export of an html-it deck: one slide per topic, built on the server and converted by Drive,
   * the same way exportToGoogleSlides converts a Tellr slides deck. No records fallback: an html-it deck has none.
   */
  async exportHtmlitToGoogleSlides(sessionId: string): Promise<{
    presentation_id: string;
    presentation_url: string;
    alreadyOpened: boolean;
    totalSlides: number | null;
    succeeded: number | null;
    failures: Array<{ slide_index: number; error: string }>;
  }> {
    const response = await fetch(`${API_BASE_URL}/api/export/google-slides/from-htmlit`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ session_id: sessionId }),
    });
    if (!response.ok) {
      const error = await response.json().catch(() => ({}));
      throw new ApiError(response.status, error.detail || 'Google Slides export failed');
    }
    const { presentation_id, presentation_url, total_slides, succeeded, failures } = await response.json();
    return {
      presentation_id,
      presentation_url,
      alreadyOpened: false,
      totalSlides: total_slides ?? null,
      succeeded: succeeded ?? null,
      failures: Array.isArray(failures) ? failures : [],
    };
  },

  // =========================================================================
  // Version / Save Point API
  // =========================================================================

  /**
   * List all save points for a session.
   */
  async listVersions(sessionId: string): Promise<{
    versions: Array<{
      version_number: number;
      description: string;
      created_at: string;
      slide_count: number;
    }>;
    current_version: number | null;
  }> {
    const response = await fetch(
      `${API_BASE_URL}/api/slides/versions?session_id=${encodeURIComponent(sessionId)}`
    );

    if (!response.ok) {
      const error = await response.json().catch(() => ({ detail: 'Failed to list versions' }));
      throw new ApiError(response.status, error.detail || 'Failed to list versions');
    }

    return response.json();
  },

  /**
   * Preview a specific save point (returns full deck snapshot).
   */
  async previewVersion(
    sessionId: string,
    versionNumber: number
  ): Promise<{
    version_number: number;
    description: string;
    created_at: string;
    deck: SlideDeck;
    verification_map: Record<string, unknown>;
    chat_history?: Record<string, unknown>[];
  }> {
    const response = await fetch(
      `${API_BASE_URL}/api/slides/versions/${versionNumber}?session_id=${encodeURIComponent(sessionId)}`
    );

    if (!response.ok) {
      const error = await response.json().catch(() => ({ detail: 'Failed to preview version' }));
      throw new ApiError(response.status, error.detail || 'Failed to preview version');
    }

    return response.json();
  },

  /**
   * Restore to a specific save point (deletes newer versions).
   */
  async restoreVersion(
    sessionId: string,
    versionNumber: number
  ): Promise<{
    version_number: number;
    description: string;
    deck: SlideDeck;
    verification_map: Record<string, unknown>;
    deleted_versions: number;
  }> {
    const response = await fetch(
      `${API_BASE_URL}/api/slides/versions/${versionNumber}/restore`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ session_id: sessionId }),
      }
    );

    if (!response.ok) {
      const error = await response.json().catch(() => ({ detail: 'Failed to restore version' }));
      throw new ApiError(response.status, error.detail || 'Failed to restore version');
    }

    return response.json();
  },

  /**
   * Get the current (latest) version number.
   */
  async getCurrentVersion(sessionId: string): Promise<{ current_version: number | null }> {
    const response = await fetch(
      `${API_BASE_URL}/api/slides/versions/current?session_id=${encodeURIComponent(sessionId)}`
    );

    if (!response.ok) {
      const error = await response.json().catch(() => ({ detail: 'Failed to get current version' }));
      throw new ApiError(response.status, error.detail || 'Failed to get current version');
    }

    return response.json();
  },

  /**
   * Create a save point for the current deck state.
   * Called after auto-verification completes to capture verification results.
   */
  async createSavePoint(
    sessionId: string,
    description: string
  ): Promise<{
    version_number: number;
    description: string;
    created_at: string;
    slide_count: number;
  }> {
    const response = await fetch(
      `${API_BASE_URL}/api/slides/versions/create`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ session_id: sessionId, description }),
      }
    );

    if (!response.ok) {
      const error = await response.json().catch(() => ({ detail: 'Failed to create save point' }));
      throw new ApiError(response.status, error.detail || 'Failed to create save point');
    }

    return response.json();
  },

  /**
   * Sync the current verification results onto the latest save point.
   * Called after auto-verification completes.
   */
  async syncVersionVerification(sessionId: string): Promise<void> {
    const response = await fetch(
      `${API_BASE_URL}/api/slides/versions/sync-verification`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ session_id: sessionId }),
      }
    );

    if (!response.ok) {
      const error = await response.json().catch(() => ({ detail: 'Failed to sync verification' }));
      throw new ApiError(response.status, error.detail || 'Failed to sync verification');
    }
  },

  // --- Feedback ---

  async feedbackChat(messages: Array<{ role: string; content: string }>): Promise<{ content: string; summary_ready: boolean }> {
    const response = await fetch(`${API_BASE_URL}/api/feedback/chat`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ messages }),
    });

    if (!response.ok) {
      const error = await response.json().catch(() => ({}));
      throw new ApiError(response.status, error.detail || 'Failed to send feedback message');
    }

    return response.json();
  },

  async submitFeedback(data: {
    category: string;
    summary: string;
    severity: string;
    raw_conversation: Array<{ role: string; content: string }>;
  }): Promise<{ id: number; message: string }> {
    const response = await fetch(`${API_BASE_URL}/api/feedback/submit`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(data),
    });

    if (!response.ok) {
      const error = await response.json().catch(() => ({}));
      throw new ApiError(response.status, error.detail || 'Failed to submit feedback');
    }

    return response.json();
  },

  async submitSurvey(data: {
    star_rating: number;
    time_saved_minutes?: number;
    nps_score?: number;
  }): Promise<{ id: number; message: string }> {
    const response = await fetch(`${API_BASE_URL}/api/feedback/survey`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(data),
    });

    if (!response.ok) {
      const error = await response.json().catch(() => ({}));
      throw new ApiError(response.status, error.detail || 'Failed to submit survey');
    }

    return response.json();
  },

  // --- Feedback Reports ---

  async getReportStats(weeks: number = 12): Promise<{
    weeks: Array<{
      week_start: string;
      week_end: string;
      responses: number;
      avg_star_rating: number | null;
      avg_nps_score: number | null;
      total_time_saved_minutes: number;
      time_saved_display: string;
    }>;
    totals: {
      total_responses: number;
      avg_star_rating: number | null;
      avg_nps_score: number | null;
      total_time_saved_minutes: number;
      time_saved_display: string;
    };
    usage: {
      total_sessions: number;
      distinct_users: number;
    };
  }> {
    const response = await fetch(`${API_BASE_URL}/api/feedback/report/stats?weeks=${weeks}`);

    if (!response.ok) {
      const error = await response.json().catch(() => ({}));
      throw new ApiError(response.status, error.detail || 'Failed to fetch stats report');
    }

    return response.json();
  },

  async getReportSummary(weeks: number = 4): Promise<{
    period: string;
    feedback_count: number;
    summary: string;
    category_breakdown: Record<string, number>;
    top_themes: string[];
  }> {
    const response = await fetch(`${API_BASE_URL}/api/feedback/report/summary?weeks=${weeks}`);

    if (!response.ok) {
      const error = await response.json().catch(() => ({}));
      throw new ApiError(response.status, error.detail || 'Failed to fetch feedback summary');
    }

    return response.json();
  },

  // --- Admin Usage Analytics ---

  async getUsageSummary(window: UsageWindowParams = {}): Promise<UsageSummary> {
    const response = await fetch(`${API_BASE_URL}/api/admin/usage/summary${usageWindowQuery(window)}`);
    if (!response.ok) throw new ApiError(response.status, 'Failed to fetch usage summary');
    return response.json();
  },

  async getUsageDaily(window: UsageWindowParams = {}): Promise<{ history_boundary: string | null; window: UsageWindowMeta; days: UsageDailyRow[] }> {
    const response = await fetch(`${API_BASE_URL}/api/admin/usage/daily${usageWindowQuery(window)}`);
    if (!response.ok) throw new ApiError(response.status, 'Failed to fetch daily usage');
    return response.json();
  },

  async getUsageTopUsers(window: UsageWindowParams = {}): Promise<UsageTopUser[]> {
    const response = await fetch(`${API_BASE_URL}/api/admin/usage/top-users${usageWindowQuery(window)}`);
    if (!response.ok) throw new ApiError(response.status, 'Failed to fetch top users');
    return response.json();
  },

  async getUsageFunnel(window: UsageWindowParams = {}): Promise<UsageFunnel> {
    const response = await fetch(`${API_BASE_URL}/api/admin/usage/funnel${usageWindowQuery(window)}`);
    if (!response.ok) throw new ApiError(response.status, 'Failed to fetch usage funnel');
    return response.json();
  },

  async getUsageRetention(): Promise<UsageRetentionRow[]> {
    const response = await fetch(`${API_BASE_URL}/api/admin/usage/retention`);
    if (!response.ok) throw new ApiError(response.status, 'Failed to fetch retention');
    return response.json();
  },

  async getUsageHeatmap(window: UsageWindowParams = {}): Promise<UsageHeatmap> {
    const response = await fetch(`${API_BASE_URL}/api/admin/usage/heatmap${usageWindowQuery(window)}`);
    if (!response.ok) throw new ApiError(response.status, 'Failed to fetch heatmap');
    return response.json();
  },

  async listFeedback(params: {
    weeks?: number;
    category?: string;
    severity?: string;
    page?: number;
    pageSize?: number;
  } = {}): Promise<FeedbackListResponse> {
    const qs = new URLSearchParams();
    qs.set('weeks', String(params.weeks ?? 12));
    if (params.category) qs.set('category', params.category);
    if (params.severity) qs.set('severity', params.severity);
    qs.set('page', String(params.page ?? 1));
    qs.set('page_size', String(params.pageSize ?? 20));
    const response = await fetch(`${API_BASE_URL}/api/feedback/list?${qs.toString()}`);
    if (!response.ok) throw new ApiError(response.status, 'Failed to list feedback');
    return response.json();
  },

  // ============ Editing Lock API ============

  async acquireEditingLock(sessionId: string): Promise<{ acquired: boolean; locked_by: string | null }> {
    const response = await fetch(`${API_BASE_URL}/api/sessions/${sessionId}/lock`, { method: 'POST' });
    if (!response.ok) throw new ApiError(response.status, 'Failed to acquire editing lock');
    return response.json();
  },

  releaseEditingLock(sessionId: string): void {
    // Use keepalive so the request survives page unload
    try {
      fetch(`${API_BASE_URL}/api/sessions/${sessionId}/lock`, {
        method: 'DELETE',
        keepalive: true,
      });
    } catch {
      // Best-effort — lock will expire via timeout if this fails
    }
  },

  async getEditingLockStatus(sessionId: string): Promise<{ locked: boolean; locked_by: string | null; locked_by_email?: string | null }> {
    const response = await fetch(`${API_BASE_URL}/api/sessions/${sessionId}/lock`);
    if (!response.ok) throw new ApiError(response.status, 'Failed to check editing lock');
    return response.json();
  },

  async heartbeatEditingLock(sessionId: string): Promise<{ renewed: boolean }> {
    const response = await fetch(`${API_BASE_URL}/api/sessions/${sessionId}/lock/heartbeat`, { method: 'PUT' });
    if (!response.ok) throw new ApiError(response.status, 'Failed to renew editing lock');
    return response.json();
  },

  // =========================================================================
  // Agent Config API
  // =========================================================================

  /**
   * Get the agent config for a session.
   */
  async getAgentConfig(sessionId: string): Promise<AgentConfig> {
    const response = await fetch(
      `${API_BASE_URL}/api/sessions/${sessionId}/agent-config`
    );

    if (!response.ok) {
      const error = await response.json().catch(() => ({}));
      throw new ApiError(response.status, error.detail || 'Failed to fetch agent config');
    }

    return response.json();
  },

  /**
   * Replace the full agent config for a session.
   */
  async updateAgentConfig(sessionId: string, config: AgentConfig): Promise<AgentConfig> {
    const response = await fetch(
      `${API_BASE_URL}/api/sessions/${sessionId}/agent-config`,
      {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(config),
      }
    );

    if (!response.ok) {
      const error = await response.json().catch(() => ({}));
      throw new ApiError(response.status, error.detail || 'Failed to update agent config');
    }

    return response.json();
  },

  /**
   * Add or remove a single tool from the session's agent config.
   */
  async patchTools(sessionId: string, action: 'add' | 'remove', tool: ToolEntry): Promise<AgentConfig> {
    const response = await fetch(
      `${API_BASE_URL}/api/sessions/${sessionId}/agent-config/tools`,
      {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ action, tool }),
      }
    );

    if (!response.ok) {
      const error = await response.json().catch(() => ({}));
      throw new ApiError(response.status, error.detail || 'Failed to update tools');
    }

    return response.json();
  },

  // =========================================================================
  // Tools Discovery API
  // =========================================================================

  /**
   * List all available tools (Genie spaces, MCP servers, etc.).
   */
  async getAvailableTools(): Promise<AvailableTool[]> {
    const response = await fetch(`${API_BASE_URL}/api/tools/available`);

    if (!response.ok) {
      const error = await response.json().catch(() => ({}));
      throw new ApiError(response.status, error.detail || 'Failed to fetch available tools');
    }

    return response.json();
  },

  /**
   * Discover Genie spaces available in the workspace.
   */
  async discoverGenieSpaces(): Promise<DiscoveryResponse> {
    const response = await fetch(`${API_BASE_URL}/api/tools/discover/genie`);
    if (!response.ok) return { items: [] };
    return response.json();
  },

  /**
   * Discover Vector Search endpoints.
   */
  async discoverVectorEndpoints(): Promise<DiscoveryResponse> {
    const response = await fetch(`${API_BASE_URL}/api/tools/discover/vector`);
    if (!response.ok) return { items: [] };
    return response.json();
  },

  /**
   * Discover indexes for a given Vector Search endpoint.
   */
  async discoverVectorIndexes(endpointName: string): Promise<DiscoveryResponse> {
    const response = await fetch(`${API_BASE_URL}/api/tools/discover/vector/${encodeURIComponent(endpointName)}/indexes`);
    if (!response.ok) return { items: [] };
    return response.json();
  },

  /**
   * Discover columns for a given Vector Search index.
   */
  async discoverVectorColumns(endpointName: string, indexName: string): Promise<ColumnDiscoveryResponse> {
    const response = await fetch(`${API_BASE_URL}/api/tools/discover/vector/${encodeURIComponent(endpointName)}/${encodeURIComponent(indexName)}/columns`);
    if (!response.ok) return { columns: [] };
    return response.json();
  },

  /**
   * Discover MCP (Unity Catalog HTTP) connections.
   */
  async discoverMCPConnections(): Promise<DiscoveryResponse> {
    const response = await fetch(`${API_BASE_URL}/api/tools/discover/mcp`);
    if (!response.ok) {
      const fallback = `Could not list MCP connections (${response.status}).`;
      try {
        const body = await response.json();
        return {
          items: body?.items ?? [],
          error: body?.error ?? fallback,
          error_code: body?.error_code,
        };
      } catch {
        return { items: [], error: fallback };
      }
    }
    return response.json();
  },

  /**
   * The enabled admin-registered AI Gateway connections (one pill each in the Tools row).
   * A non-OK answer gives no pills rather than an error.
   */
  async discoverGatewayConnections(): Promise<GatewayItem[]> {
    const response = await fetch(`${API_BASE_URL}/api/tools/discover/gateway-mcp`);
    if (!response.ok) return [];
    const body = await response.json();
    return body?.items ?? [];
  },

  /**
   * Whether a new deck starts with the Genie One tool (the admin setting).
   * Any failure reads as off, so a new deck never waits on it or errors.
   */
  async getGenieOneDefault(): Promise<boolean> {
    try {
      const response = await fetch(`${API_BASE_URL}/api/tools/genie-one-default`);
      if (!response.ok) return false;
      const body = await response.json();
      return body?.enabled === true;
    } catch {
      return false;
    }
  },

  /**
   * Per-user sign-in / access status of one AI Gateway MCP connection.
   */
  async getGatewayMcpStatus(serviceName: string): Promise<GatewayMcpStatus> {
    const response = await fetch(
      `${API_BASE_URL}/api/tools/gateway-mcp/status?service_name=${encodeURIComponent(serviceName)}`,
    );
    if (!response.ok) {
      throw new Error(`Could not get Gateway MCP status (${response.status}).`);
    }
    return response.json();
  },

  /** Admin: list registered AI Gateway MCP connections. */
  async listGatewayConnections(): Promise<GatewayConnection[]> {
    const response = await fetch(`${API_BASE_URL}/api/admin/gateway-mcp-connections`);
    if (!response.ok) await throwGatewayAdminError(response, 'Failed to load connections');
    return response.json();
  },

  /** Admin: register a connection. */
  async createGatewayConnection(body: GatewayConnectionCreate): Promise<GatewayConnection> {
    const response = await fetch(`${API_BASE_URL}/api/admin/gateway-mcp-connections`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    });
    if (!response.ok) await throwGatewayAdminError(response, 'Failed to create connection');
    return response.json();
  },

  /** Admin: update a connection (only the six editable fields). */
  async updateGatewayConnection(id: number, body: GatewayConnectionUpdate): Promise<GatewayConnection> {
    const response = await fetch(`${API_BASE_URL}/api/admin/gateway-mcp-connections/${id}`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    });
    if (!response.ok) await throwGatewayAdminError(response, 'Failed to update connection');
    return response.json();
  },

  /** Admin: delete a connection. */
  async deleteGatewayConnection(id: number): Promise<void> {
    const response = await fetch(`${API_BASE_URL}/api/admin/gateway-mcp-connections/${id}`, {
      method: 'DELETE',
    });
    if (!response.ok) await throwGatewayAdminError(response, 'Failed to delete connection');
  },

  /** Admin: run tools/list against a service as the admin. */
  async testGatewayConnection(serviceName: string): Promise<GatewayMcpStatus> {
    const response = await fetch(`${API_BASE_URL}/api/admin/gateway-mcp-connections/test`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ service_name: serviceName }),
    });
    if (!response.ok) await throwGatewayAdminError(response, 'Connection test failed');
    return response.json();
  },

  /**
   * Discover Model Serving endpoints (non-agent).
   */
  async discoverModelEndpoints(): Promise<DiscoveryResponse> {
    const response = await fetch(`${API_BASE_URL}/api/tools/discover/model-endpoints`);
    if (!response.ok) return { items: [] };
    return response.json();
  },

  /**
   * Discover Agent Bricks (agent-type serving endpoints).
   */
  async discoverAgentBricks(): Promise<DiscoveryResponse> {
    const response = await fetch(`${API_BASE_URL}/api/tools/discover/agent-bricks`);
    if (!response.ok) return { items: [] };
    return response.json();
  },

  // =========================================================================
  // Profiles API (simplified)
  // =========================================================================

  /**
   * List all profiles.
   */
  async listProfiles(): Promise<ProfileSummary[]> {
    const response = await fetch(`${API_BASE_URL}/api/profiles`);

    if (!response.ok) {
      const error = await response.json().catch(() => ({}));
      throw new ApiError(response.status, error.detail || 'Failed to fetch profiles');
    }

    return response.json();
  },

  /**
   * Save the current session's agent config as a named profile.
   */
  async saveAsProfile(sessionId: string, name: string, description?: string, agentConfig?: AgentConfig): Promise<ProfileSummary> {
    const response = await fetch(
      `${API_BASE_URL}/api/profiles/save-from-session/${sessionId}`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ name, description, agent_config: agentConfig }),
      }
    );

    if (!response.ok) {
      const error = await response.json().catch(() => ({}));
      throw new ApiError(response.status, error.detail || 'Failed to save profile');
    }

    return response.json();
  },

  /**
   * Create a profile directly from config (no session required).
   */
  async createProfile(name: string, description?: string, agentConfig?: AgentConfig): Promise<ProfileSummary> {
    const response = await fetch(
      `${API_BASE_URL}/api/profiles`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ name, description, agent_config: agentConfig }),
      }
    );

    if (!response.ok) {
      const error = await response.json().catch(() => ({}));
      throw new ApiError(response.status, error.detail || 'Failed to create profile');
    }

    return response.json();
  },

  /**
   * Load a profile's agent config into a session.
   */
  async loadProfile(sessionId: string, profileId: number): Promise<{ status: string; agent_config: AgentConfig }> {
    const response = await fetch(
      `${API_BASE_URL}/api/sessions/${sessionId}/load-profile/${profileId}`,
      {
        method: 'POST',
      }
    );

    if (!response.ok) {
      const error = await response.json().catch(() => ({}));
      throw new ApiError(response.status, error.detail || 'Failed to load profile');
    }

    return response.json();
  },

  /**
   * Delete a profile.
   */
  async deleteProfile(profileId: number): Promise<void> {
    const response = await fetch(
      `${API_BASE_URL}/api/profiles/${profileId}`,
      {
        method: 'DELETE',
      }
    );

    if (!response.ok) {
      const error = await response.json().catch(() => ({}));
      throw new ApiError(response.status, error.detail || 'Failed to delete profile');
    }
  },
};
