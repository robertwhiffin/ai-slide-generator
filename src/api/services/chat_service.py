"""Chat service wrapper around the agent.

All session state is stored in the database (PostgreSQL in dev, Lakebase in prod).
Sessions are auto-created on first message if they don't exist.

Scripts are stored directly on Slide objects. When a slide is replaced,
its scripts are automatically replaced with it - no separate cleanup needed.
"""

import contextvars
import copy
import logging
import queue
import re
import threading
import time
import uuid
from datetime import datetime
from typing import Any, Callable, Dict, Generator, List, Optional, Sequence

from langchain_community.chat_message_histories import ChatMessageHistory
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from src.api.schemas.streaming import StreamEvent, StreamEventType
from src.api.services.session_manager import (
    MessageNotFoundError,
    SessionNotFoundError,
    VersionConflictError,
    earliest_user_message,
    get_session_manager,
)
from src.api.services.session_naming import generate_session_title
from src.core.databricks_client import (
    get_current_username,
    get_service_principal_folder,
    get_system_client,
)
from src.domain.conversation_engine import (
    ENGINE_MODE_MARKER_MESSAGE_TYPE,
    engine_mode_for_deck_mode,
)
from src.domain.conversation_turns import turn_message_ids
# BLANK_SLIDE_HTML is re-exported: callers and tests import it from here.
from src.domain.deck_spec_slides import (
    BLANK_DECK_SPEC_ENTRY,
    BLANK_SLIDE_HTML as BLANK_SLIDE_HTML,
    blank_slide_shell,
    renumber_spec_slides,
)
from src.domain.slide import Slide, has_slide_wrapper
from src.domain.slide_deck import SlideDeck
from src.api.schemas.agent_config import resolve_agent_config
from src.services.agent_factory import build_agent_for_request
from src.services.conversation_pins import (
    ConversationPinMissingError,
    ConversationSessionNotFoundError,
)
from src.services.generation_fence import TurnFencedError, TurnStopped, turn_is_live
from src.services import htmlit_deck
from src.services.htmlit_deck import HtmlitStoryNotBuiltError
from src.services.graph.state import scoped_vals
from src.services.persisted_graph_release import (
    PersistedConfigurationUnavailableError,
    PersistedRuntimeError,
)
from src.services.streaming_callback import StreamingCallbackHandler
from src.utils.html_utils import (
    extract_canvas_ids_from_html,
    extract_presenter_text,
    split_script_by_canvas,
)
from src.utils.ds_asset_utils import (
    DS_ASSET_PLACEHOLDER_PATTERN,
    substitute_deck_dict_ds_assets,
    substitute_ds_asset_placeholders,
)
from src.utils.handle_memory import (
    handles_in,
    next_handle_memory,
    split_handle_memory,
    strip_deck_handle_memory,
    strip_handle_memory,
    with_handle_memory,
)
from src.utils.image_utils import (
    IMAGE_PLACEHOLDER_PATTERN,
    substitute_deck_dict_images,
    substitute_image_placeholders,
)
from src.utils.slide_hash import compute_slide_hash
from src.utils.slide_number_tokens import (
    retokenise_slide_numbers,
    substitute_deck_slide_numbers,
)

logger = logging.getLogger(__name__)

# The deck-spec entry a newly inserted slide gets (defined in
# src.domain.deck_spec_slides): contiguous with its neighbours (`DeckSpec.slide_at`
# depends on that) and deliberately undescribed.  The spliced entry is the blank's
# description; inventing a purpose here would put words in the architect's mouth.
# SessionManager.insert_slide splices it, in the same transaction as the rows; this
# alias stays so there is one definition and callers that import it from here work.
_BLANK_DECK_SPEC_ENTRY = BLANK_DECK_SPEC_ENTRY


def _pinned_graph_failure_release_id(
    exc: PersistedRuntimeError,
    session_id: str,
) -> Optional[int]:
    release_id = getattr(exc, "graph_release_id", None)
    if isinstance(release_id, int):
        return release_id
    if exc.args and isinstance(exc.args[0], int):
        return exc.args[0]
    try:
        from src.core.database import get_session_local
        from src.services.conversation_pins import load_conversation_pin

        return load_conversation_pin(get_session_local(), session_id)
    except Exception:
        return None


def resolve_active_design_system_id(session_id: Optional[str]) -> Optional[int]:
    """The session's pinned/active design-system id, or None.

    ``{{ds-asset:ID}}`` resolution is scoped to this id at every deck response
    boundary (render, export). A generated deck can only legitimately reference
    assets of the session's active design system, so scoping to it makes a
    foreign handle — e.g. one echoed from a crafted pinned template's HTML into
    the generated deck — go inert instead of leaking another system's bytes.
    Any lookup miss (no session, no pin) resolves to None, which the resolver
    treats as fail-closed (nothing resolves).
    """
    if not session_id:
        return None
    from src.api.services.session_manager import get_session_manager

    try:
        session = get_session_manager().get_session(session_id)
    except Exception:
        return None
    return resolve_agent_config(session.get("agent_config")).design_system_id


def _restore_asset_handles(
    html: str,
    original_html: str,
    session_id: str,
    *,
    remembered: Sequence[str] = (),
) -> str:
    """Turn the data URIs a slide's own image handles resolve to back into those handles.

    ``GET .../slides`` resolves each ``{{image:ID}}`` and ``{{ds-asset:ID}}`` handle to a
    ``data:<mime>;base64,<b64>`` URI, and a hand edit sends that html back. The stored form
    must keep the handles (base64 stays out of LLM prompts and save points). Only the handles
    in ``original_html``, and the ``remembered`` handles an earlier save of this slide dropped
    (``src.utils.handle_memory``: an undo of a hand delete sends their URIs back), are
    restored, each resolved exactly as the GET resolves it (images for the request's user,
    ds-assets scoped to the session's active design system), so a data URI that no handle of
    this slide produced is stored as it is. A handle that did not resolve reached the browser
    as the handle itself, so there is nothing to undo for it.

    Base64 has no character the browser's serialiser escapes, in an attribute or in text, so
    the URI comes back byte for byte and an exact replace finds it.
    """
    candidates = (original_html or "") + "".join(remembered)
    image_tokens = sorted(set(IMAGE_PLACEHOLDER_PATTERN.findall(candidates)))
    asset_ids = sorted({int(i) for i in DS_ASSET_PLACEHOLDER_PATTERN.findall(candidates)})
    if not (image_tokens or asset_ids) or "data:" not in html:
        return html

    from src.core.database import get_db_session

    handles = [f"{{{{image:{t}}}}}" for t in image_tokens]
    asset_handles = [f"{{{{ds-asset:{i}}}}}" for i in asset_ids]
    uri_to_handle: Dict[str, str] = {}
    with get_db_session() as db:
        for handle in handles:
            uri = substitute_image_placeholders(handle, db)
            if uri != handle:
                uri_to_handle.setdefault(uri, handle)
        if asset_handles:
            ds_id = resolve_active_design_system_id(session_id)
            for handle in asset_handles:
                uri = substitute_ds_asset_placeholders(handle, db, design_system_id=ds_id)
                if uri != handle:
                    uri_to_handle.setdefault(uri, handle)
    # Longest first, so a URI that is a prefix of another never splits the longer one.
    for uri in sorted(uri_to_handle, key=len, reverse=True):
        html = html.replace(uri, uri_to_handle[uri])
    return html


def _sanitize_replacement_info(replacement_info: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """Sanitize replacement_info for JSON serialization.
    
    Removes or converts non-serializable fields like Slide objects.
    The frontend doesn't need raw Slide objects since it gets the full deck.
    """
    if not replacement_info:
        return None
    
    # Create a copy without replacement_slides (contains Slide objects)
    sanitized = {
        k: v for k, v in replacement_info.items()
        if k != "replacement_slides"
    }
    return sanitized


# ---------------------------------------------------------------------------
# Engine-mode selection (ws4d D1)
# ---------------------------------------------------------------------------

def resolve_engine_mode(session_id: Optional[str]) -> str:
    """Return the engine this deck's turns run on: ``"graph"`` or ``"monolith"``.

    **Sticky, and read from the deck owner's stored Deck Mode.**  The engine is
    a property of the deck, held in ``user_sessions.deck_mode`` (``"agent"``,
    ``"legacy"`` or NULL = not chosen yet).  ``legacy`` resolves to
    ``"monolith"``; ``agent`` and NULL resolve to ``"graph"`` (the default).  The
    transcript is never consulted, so no message text can switch the engine.

    **Resolved on the OWNER DECK's session, not the calling session** (ruling
    W-3).  Decks are shared through ``UserSession.parent_session_id``; mode is
    per-deck, so a contributor inherits its owner's column.  The owner is
    resolved with the same ``_get_deck_owner_session`` hop ``read_deck_spec``
    uses.

    The answer is read from the database on every call, so it is multi-worker
    safe by construction.

    Args:
        session_id: The session whose turn is about to run.  May be a
            contributor session, an owner session, or ``None``.

    Returns:
        ``"monolith"`` when the owner deck's ``deck_mode`` is ``"legacy"``, else
        ``"graph"``.  A missing session or no session id resolves to
        ``"monolith"`` -- there is no deck and no pin to run a graph turn on.
        Those are answers.  An unexpected database error is not an answer and propagates;
        every call site goes through
        :func:`resolve_engine_mode_or_unavailable`, which fails the turn
        explicitly (#271 C24).
    """
    from src.core.database import get_db_session

    if not session_id:
        return "monolith"

    session_manager = get_session_manager()
    try:
        with get_db_session() as db:
            session = session_manager._get_session_or_raise(db, session_id)
            deck_owner = session_manager._get_deck_owner_session(db, session)
            deck_mode = deck_owner.deck_mode
            owner_session_id = deck_owner.session_id
    except SessionNotFoundError:
        logger.warning(
            "Engine-mode resolution found no session; defaulting to monolith",
            extra={"session_id": session_id},
        )
        return "monolith"

    mode = engine_mode_for_deck_mode(deck_mode)
    logger.info(
        "Resolved engine mode",
        extra={
            "session_id": session_id,
            "deck_owner_session_id": owner_session_id,
            "engine_mode": mode,
        },
    )
    return mode


def resolve_engine_mode_or_unavailable(session_id: Optional[str]) -> str:
    """:func:`resolve_engine_mode`, where a FAILURE to resolve fails the turn closed.

    ``resolve_engine_mode`` answers its three "no answer" cases itself (a
    missing session: ``"monolith"``; a deck with no user turn or an empty first
    message: ``"graph"``); those are answers and pass straight through.  Any other
    exception is a failure to read the database, and it is NOT an answer.

    ws4d shipped this wrapper as a fail-OPEN (``resolve_engine_mode_or``, which
    kept "the mode already in hand" -- ``"monolith"`` at both routes).  That ran
    a pinned graph conversation on the legacy monolith, with code-owned prompts
    and ``DEFAULT_CONFIG["llm"]``, whenever Lakebase blipped: the exact path
    spec §15 forbids ("Lakebase unavailable | Fail explicitly; no code defaults
    or latest-release substitution").  Failing only when the session is pinned
    is unimplementable, because the pin is behind the same read that just
    failed.  So every call site now fails explicitly (#271 C24/C47):

    * ``POST /chat/stream`` and ``POST /chat/async`` release the session lock
      and answer a typed 503 (``ENGINE_MODE_UNAVAILABLE_DETAIL``).

    The persisted user message (and the async ``chat_requests`` row) written
    before resolution stay: nothing else about the conversation changes.

    Raises:
        PersistedConfigurationUnavailableError: ``code="lakebase_unavailable"``,
            chained from the original error, which is logged by class only.
    """
    try:
        return resolve_engine_mode(session_id)
    except Exception as exc:
        logger.error(
            "Engine-mode resolution failed; failing the turn closed",
            extra={"session_id": session_id, "error_class": type(exc).__name__},
        )
        # The cause, for operators: DEBUG only, so the ERROR record stays redacted.
        logger.debug(
            "Engine-mode resolution failure cause",
            extra={"session_id": session_id},
            exc_info=True,
        )
        raise PersistedConfigurationUnavailableError(
            code="lakebase_unavailable"
        ) from exc


#: The one client-facing text for a graph turn that failed for any reason other
#: than a typed pinned-configuration failure.  Code-owned: the exception's own
#: text can carry model output (a parser error names the provider-chosen tool,
#: a ``ValidationError`` echoes the provider's arguments), so it never reaches
#: the stream event, the re-raised error or a route's error text (ws2a
#: follow-up A, fix round 1).
GRAPH_TURN_FAILED_MESSAGE = "The request could not be completed. Please try again."


class GraphTurnFailedError(RuntimeError):
    """A failed graph turn, re-raised with a code-owned message.

    The original exception is kept only as ``__cause__`` (for server logs).
    """

    def __init__(self) -> None:
        super().__init__(GRAPH_TURN_FAILED_MESSAGE)


class ArcReviewInFlightError(RuntimeError):
    """The deck's arc review is running a graph turn on this session's thread.

    Raised by :meth:`ChatService.clear_context` and
    :meth:`ChatService.delete_message` before anything changes; their routes
    answer 409 with ``CONVERSATION_BUSY_DETAIL``.
    """

    def __init__(self, session_id: str) -> None:
        super().__init__(f"An arc review is running on session {session_id}")
        self.session_id = session_id


def _refuse_during_an_arc_review(db: Any, session: Any) -> None:
    """Raise :class:`ArcReviewInFlightError` while an arc review runs on *session*.

    The arc-review sweeper (``spec_sync.run_arc_review``) runs a whole graph
    turn on the deck OWNER's thread (``thread_id`` is the session id) and takes
    no session lock, so the lock the clear route checks does not exclude it.
    That turn loaded the thread before its architect ran and writes a checkpoint
    after every superstep, each carrying every channel it holds; a thread
    deleted under it comes back with the pre-clear ``findings``, turn-scoped
    state and a reply written from the cleared conversation, and the next turn
    resumes it.  So a clear (or a message delete, which deletes the thread
    too) waits for the review, and the review's claim is the signal:
    :func:`spec_sync.review_in_flight`.

    The deck row is read ``FOR UPDATE`` (a no-op on SQLite, which serialises
    writers anyway): on PostgreSQL a claim that commits first is seen here, and
    a claim that comes second blocks on this row until the clear commits, so
    its review loads the already-deleted thread.  A contributor session owns no
    deck row and the sweeper never runs on its thread, so it is never refused.
    """
    from src.database.models.session import SessionSlideDeck
    from src.services.spec_sync import review_in_flight

    deck = (
        db.query(SessionSlideDeck)
        .filter(SessionSlideDeck.session_id == session.id)
        .with_for_update()
        .first()
    )
    if deck is not None and review_in_flight(deck, datetime.utcnow()):
        raise ArcReviewInFlightError(session.session_id)


def _pinned_graph_configuration_error_event() -> StreamEvent:
    """The one safe, typed event for an unavailable pinned graph configuration."""
    return StreamEvent(
        type=StreamEventType.ERROR,
        error="Pinned graph configuration is unavailable",
        metadata={"code": "pinned_graph_configuration_unavailable"},
    )


#: The graph limb's consumer read no event within its poll interval.
_NO_GRAPH_EVENT = object()


def _turn_still_live(request_id: str) -> bool:
    """:func:`turn_is_live`, where an unreadable status counts as live.

    The graph limb's consumer must not abandon a turn on a database blip: the
    fence still refuses a stopped turn's writes, and sealing re-checks.
    """
    try:
        return turn_is_live(request_id)
    except Exception:
        logger.warning(
            "Could not read the turn's status; still waiting on its graph",
            exc_info=True,
            extra={"request_id": request_id},
        )
        return True


_PRESENTER_FIELDS = ("speaker_notes", "talk_track")


def _carry_presenter_text(new_slide: Slide, orig: Any) -> None:
    """Carry a replaced slide's talk track and notes onto its replacement.

    Per field, on its own: user text always survives; model text is kept only
    when the replacement brought none (``None``).  An empty aside (``""``) from
    the replacement clears a model field.  *orig* is a ``Slide`` or a dict with
    the same keys.
    """
    for field in _PRESENTER_FIELDS:
        if isinstance(orig, dict):
            orig_text = orig.get(field)
            orig_src = orig.get(f"{field}_source")
        else:
            orig_text = getattr(orig, field, None)
            orig_src = getattr(orig, f"{field}_source", None)
        if orig_src == "user" or getattr(new_slide, field) is None:
            setattr(new_slide, field, orig_text)
            setattr(new_slide, f"{field}_source", orig_src)


class ChatService:
    """Service for managing chat interactions with the AI agent.

    All session state is persisted in the database via SessionManager.
    The agent is built per-request from the session's agent_config,
    replacing the previous singleton agent pattern.
    """

    def __init__(self):
        """Initialize the chat service.

        The agent is no longer a singleton — it is built per-request from the
        session's agent_config via build_agent_for_request().
        """
        logger.info("Initializing ChatService")

        # Thread lock for safe deck cache access
        self._cache_lock = threading.Lock()

        # In-memory cache of slide decks (keyed by session_id)
        # This avoids re-parsing HTML on every request
        self._deck_cache: Dict[str, SlideDeck] = {}

        # DB version each cached deck corresponds to. The cache is per-process
        # while prod runs multiple uvicorn workers sharing one database, so a
        # cache hit is only valid if the DB version hasn't moved on.
        self._deck_cache_versions: Dict[str, int] = {}

        logger.info("ChatService initialized successfully")

    def _substitute_images_for_response(self, deck_dict, raw_html=None, *, session_id):
        """Apply image + design-system asset substitution before sending to client.

        Converts {{image:ID}} placeholders (image_assets) and {{ds-asset:ID}}
        placeholders (design_system_asset) to base64 data URIs in deck dicts and
        raw HTML. Called at API response boundaries so that stored/cached HTML
        keeps lightweight placeholders (avoiding LLM context bloat). The two
        namespaces are resolved independently.

        ``session_id`` (keyword-only, mandatory) scopes ds-asset resolution to the
        session's active design system so a foreign ``{{ds-asset:ID}}`` handle
        cannot disclose another system's bytes.
        """
        from src.core.database import get_db_session

        # Page tokens need no DB, so they sit outside the asset gate below. The
        # knitted raw_html / html_content stay unsubstituted (see slide_number_tokens).
        # The handles a slide's saves dropped are the server's alone (handle_memory).
        if deck_dict:
            substitute_deck_slide_numbers(deck_dict)
            strip_deck_handle_memory(deck_dict)
        raw_html = strip_handle_memory(raw_html) if raw_html else raw_html

        needs_deck = deck_dict and any(
            "{{image:" in s.get("html", "") for s in deck_dict.get("slides", [])
        )
        needs_html = raw_html and "{{image:" in raw_html
        needs_deck_html = deck_dict and deck_dict.get("html_content") and "{{image:" in deck_dict.get("html_content", "")
        # background-image url() references live in the deck's top-level
        # ``css``, not in slide html — gate on it too, else a deck whose only
        # image reference is in css skips the resolver entirely (same gap the
        # ds-asset gate below closed; substitute_deck_dict_images covers the
        # css field).
        needs_deck_css = bool(
            deck_dict
            and deck_dict.get("css")
            and "{{image:" in deck_dict.get("css", "")
        )

        # Design-system brand assets ({{ds-asset:ID}}) — parallel, orthogonal namespace.
        ds_needs_deck = deck_dict and any(
            "{{ds-asset:" in s.get("html", "") for s in deck_dict.get("slides", [])
        )
        ds_needs_html = raw_html and "{{ds-asset:" in raw_html
        ds_needs_deck_html = bool(
            deck_dict
            and deck_dict.get("html_content")
            and "{{ds-asset:" in deck_dict.get("html_content", "")
        )
        # @font-face src url() fonts and background-image url() live in the deck's
        # top-level ``css``, not in slide html — gate on it too, else a deck whose
        # only brand-asset reference is in css skips the resolver entirely
        # (substitute_deck_dict_ds_assets covers the css field).
        ds_needs_deck_css = bool(
            deck_dict
            and deck_dict.get("css")
            and "{{ds-asset:" in deck_dict.get("css", "")
        )

        if (
            needs_deck or needs_html or needs_deck_html or needs_deck_css
            or ds_needs_deck or ds_needs_html or ds_needs_deck_html or ds_needs_deck_css
        ):
            with get_db_session() as db:
                if needs_deck or needs_deck_html or needs_deck_css:
                    substitute_deck_dict_images(deck_dict, db)
                if needs_html:
                    raw_html = substitute_image_placeholders(raw_html, db)
                if ds_needs_deck or ds_needs_deck_html or ds_needs_deck_css or ds_needs_html:
                    ds_id = resolve_active_design_system_id(session_id)
                    if ds_needs_deck or ds_needs_deck_html or ds_needs_deck_css:
                        substitute_deck_dict_ds_assets(deck_dict, db, design_system_id=ds_id)
                    if ds_needs_html:
                        raw_html = substitute_ds_asset_placeholders(
                            raw_html, db, design_system_id=ds_id
                        )
        return deck_dict, raw_html

    def _build_agent_for_session(
        self, session_id: str, db_session: Dict[str, Any], mode: str = "generate"
    ) -> tuple:
        """Build a per-request agent from session's agent_config.

        Also ensures the MLflow experiment exists and hydrates chat history.

        Args:
            session_id: Session identifier
            db_session: Session dict from session_manager.get_session()
            mode: ``"generate"`` or ``"edit"`` — forwarded to the agent
                factory so the system prompt includes only mode-relevant
                instructions.

        Returns:
            Tuple of (agent, session_data, experiment_url)
        """
        # Resolve agent config from session
        agent_config = resolve_agent_config(db_session.get("agent_config"))

        # Ensure user experiment
        try:
            username = get_current_username()
        except Exception as e:
            logger.warning(f"ChatService: Failed to get current username: {e}")
            username = "unknown"

        experiment_id, experiment_url = self._ensure_user_experiment(
            session_id, username
        )

        # No mlflow.set_experiment here: the active experiment is process-global and
        # several chat jobs share the process.  The generate span sets it under the
        # experiment lock (src/core/mlflow_tracing.start_span_in_experiment).

        # Persist experiment_id to database if newly created
        if experiment_id and experiment_id != db_session.get("experiment_id"):
            session_manager = get_session_manager()
            session_manager.set_experiment_id(session_id, experiment_id)

        # Build session_data for agent factory (mutable — Genie tool updates it)
        session_data = {
            "session_id": session_id,
            "genie_conversation_id": db_session.get("genie_conversation_id"),
            "experiment_id": experiment_id or db_session.get("experiment_id"),
        }

        # Build agent with mode-specific prompt
        agent = build_agent_for_request(agent_config, session_data, mode=mode)

        # Hydrate chat history from DB into the agent's session
        chat_history = ChatMessageHistory()
        message_count = self._hydrate_chat_history(session_id, chat_history)

        # Register session with the agent so it has conversation context
        agent.sessions[session_id] = {
            "chat_history": chat_history,
            "genie_conversation_id": session_data.get("genie_conversation_id"),
            "experiment_id": session_data.get("experiment_id"),
            "experiment_url": experiment_url,
            "username": username,
            "profile_name": "default",
            "message_count": message_count,
        }

        return agent, session_data, experiment_url

    def _persist_genie_conversation_ids(
        self, session_id: str, session_data: Dict[str, Any], original_genie_id: Optional[str]
    ) -> None:
        """Persist genie conversation_ids after a request completes.

        Updates both:
        1. The legacy genie_conversation_id column (backward compat)
        2. Per-space conversation_ids in the session's agent_config JSON

        The Genie tool closure updates session_data in-place when a new
        conversation is initialized. This method reads those updates and
        persists them to the database.
        """
        session_manager = get_session_manager()

        # 1. Legacy column persistence
        new_genie_id = session_data.get("genie_conversation_id")
        if new_genie_id != original_genie_id:
            session_manager.set_genie_conversation_id(session_id, new_genie_id)
            logger.info(
                "Persisted updated genie_conversation_id",
                extra={
                    "session_id": session_id,
                    "old_genie_id": original_genie_id,
                    "new_genie_id": new_genie_id,
                },
            )

        # 2. Per-space conversation_ids in agent_config
        self._persist_conversation_ids_to_agent_config(
            session_id, session_data, session_manager
        )

    def _persist_conversation_ids_to_agent_config(
        self,
        session_id: str,
        session_data: Dict[str, Any],
        session_manager: Any,
    ) -> None:
        """Write per-space conversation_ids from session_data back into agent_config.

        Reads the session's current agent_config, updates each GenieTool's
        conversation_id from session_data, and saves if any changed.
        """
        from src.api.schemas.agent_config import GenieTool

        try:
            session = session_manager.get_session(session_id)
            agent_config = resolve_agent_config(session.get("agent_config"))

            updated = False
            for tool in agent_config.tools:
                if isinstance(tool, GenieTool):
                    conv_key = f"genie_conversation_id:{tool.space_id}"
                    new_conv_id = session_data.get(conv_key)
                    if new_conv_id and new_conv_id != tool.conversation_id:
                        tool.conversation_id = new_conv_id
                        updated = True

            if updated:
                from src.core.database import get_db_session
                from src.database.models import UserSession

                with get_db_session() as db:
                    db_session = (
                        db.query(UserSession)
                        .filter(UserSession.session_id == session_id)
                        .first()
                    )
                    if db_session:
                        db_session.agent_config = agent_config.model_dump()

                logger.info(
                    "Persisted per-space conversation_ids to agent_config",
                    extra={
                        "session_id": session_id,
                        "tools_updated": [
                            t.space_id for t in agent_config.tools
                            if isinstance(t, GenieTool) and t.conversation_id
                        ],
                    },
                )
        except Exception as e:
            logger.error(
                f"Failed to persist conversation_ids to agent_config: {e}",
                extra={"session_id": session_id},
            )

    def send_message(
        self,
        session_id: str,
        message: str,
        slide_context: Optional[Dict[str, Any]] = None,
        image_ids: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        """Send a message to the agent and get response.

        Args:
            session_id: Session ID (auto-created if doesn't exist)
            message: User's message
            slide_context: Optional context for slide editing
            image_ids: Optional list of image IDs attached to this message

        Returns:
            Dictionary containing:
                - messages: List of message dicts for UI display
                - slide_deck: Parsed slide deck dict (if generated)
                - metadata: Execution metadata
                - session_id: The session ID used

        Raises:
            Exception: If agent fails to generate slides
        """
        # Inject image context if images are attached
        if image_ids:
            message = self._inject_image_context(message, image_ids)

        logger.info(
            "Processing message",
            extra={
                "message_length": len(message),
                "session_id": session_id,
                "has_slide_context": slide_context is not None,
                "attached_image_ids": image_ids,
            },
        )

        # Get or create session in database (auto-create on first message)
        session_manager = get_session_manager()

        try:
            db_session = session_manager.get_session(session_id)
        except SessionNotFoundError:
            # Auto-create session on first message
            db_session = session_manager.create_session(
                session_id=session_id,
                graph_capable=True,
            )
            logger.info(
                "Auto-created session on first message",
                extra={"session_id": session_id},
            )

        # Issue 2 FIX: Detect intent ONCE and store for reuse (sync path)
        _is_edit = self._detect_edit_intent(message)
        _is_generation = self._detect_generation_intent(message)
        _is_add = self._detect_add_intent(message)
        _slide_refs, _ref_position = self._parse_slide_references(message)
        _is_explicit_replace = self._detect_explicit_replace_intent(message)

        # RC10/RC12: Early clarification check BEFORE calling LLM (sync path)
        if not slide_context:
            existing_deck = self._get_or_load_deck(session_id)
            if existing_deck and len(existing_deck.slides) > 0:
                # RC12: Generation intent with existing deck - ask add or replace
                if _is_generation and not _is_add and not _is_explicit_replace:
                    logger.info(
                        "RC12: Clarification needed - generation intent with existing deck (sync)",
                        extra={"session_id": session_id, "existing_slides": len(existing_deck.slides)},
                    )
                    clarification_msg = (
                        f"You have {len(existing_deck.slides)} slides in this session. "
                        "Would you like to:\n"
                        "- Add new slides to the existing deck?\n"
                        "- Replace the entire deck with a new presentation?\n\n"
                        "Please reply with your full request, e.g., 'add 3 slides about X' or 'replace with new slides about X'."
                    )
                    session_manager.add_message(
                        session_id=session_id,
                        role="assistant",
                        content=clarification_msg,
                        message_type="clarification",
                    )
                    return {
                        "messages": [{
                            "role": "assistant",
                            "content": clarification_msg,
                            "timestamp": datetime.utcnow().isoformat(),
                        }],
                        "slide_deck": existing_deck.to_dict(),
                        "raw_html": existing_deck.knit(),
                        "metadata": {"clarification_needed": True},
                        "replacement_info": None,
                        "session_id": session_id,
                    }

                # RC10: Edit intent without clear target - ask for clarification
                if _is_edit and not _slide_refs and not _is_generation:
                    logger.info(
                        "RC10: Clarification needed - edit intent without slide reference (sync)",
                        extra={"session_id": session_id},
                    )
                    clarification_msg = (
                        "I'd like to help edit your slides. Could you please specify which slide? "
                        "You can either:\n"
                        "- Say the slide number (e.g., 'change slide 3 background to blue')\n"
                        "- Or select the slide from the panel on the left"
                    )
                    session_manager.add_message(
                        session_id=session_id,
                        role="assistant",
                        content=clarification_msg,
                        message_type="clarification",
                    )
                    return {
                        "messages": [{
                            "role": "assistant",
                            "content": clarification_msg,
                            "timestamp": datetime.utcnow().isoformat(),
                        }],
                        "slide_deck": existing_deck.to_dict(),
                        "raw_html": existing_deck.knit(),
                        "metadata": {"clarification_needed": True},
                        "replacement_info": None,
                        "session_id": session_id,
                    }

        # RC13: Auto-create slide_context from text reference (sync path)
        # Runs before agent build so mode can be determined accurately.
        logger.info(
            "RC13: Checking condition (sync)",
            extra={
                "session_id": session_id,
                "_is_edit": _is_edit,
                "_slide_refs": _slide_refs,
                "slide_context_is_none": slide_context is None,
                "slide_context_indices": slide_context.get("indices") if slide_context else None,
                "rc13_will_run": _is_edit and bool(_slide_refs) and not slide_context,
            },
        )
        if _is_edit and _slide_refs and not slide_context:
            existing_deck = self._get_or_load_deck(session_id)
            if existing_deck and len(existing_deck.slides) > 0:
                valid_refs = [i for i in _slide_refs if 0 <= i < len(existing_deck.slides)]
                if valid_refs:
                    slide_htmls = [existing_deck.slides[i].html for i in valid_refs]
                    slide_context = {
                        "indices": valid_refs,
                        "slide_htmls": slide_htmls
                    }
                    logger.info(
                        "RC13: Auto-created slide_context from text reference (sync)",
                        extra={
                            "session_id": session_id,
                            "parsed_refs": _slide_refs,
                            "valid_refs": valid_refs,
                        },
                    )

        # Build per-request agent with mode-specific prompt
        _mode = "edit" if slide_context else "generate"
        original_genie_id = db_session.get("genie_conversation_id")
        agent, session_data, experiment_url = self._build_agent_for_session(
            session_id, db_session, mode=_mode
        )

        # Capture deck version BEFORE LLM runs so we can detect concurrent edits.
        _deck_version_before_llm = self._get_deck_version(session_id)
        _skip_save_point = False  # Set True only on VersionConflictError

        try:
            # Replace frontend base64 HTML with lightweight backend cache versions
            if slide_context:
                slide_context = self._replace_slide_htmls_from_cache(session_id, slide_context)

            # Call per-request agent to generate slides
            result = agent.generate_slides(
                question=message,
                session_id=session_id,
                slide_context=slide_context,
            )

            # Persist genie_conversation_id if it changed during the request
            self._persist_genie_conversation_ids(session_id, session_data, original_genie_id)

            html_output = result.get("html")
            replacement_info = result.get("replacement_info")

            # Get deck from cache or restore from database (RC6: survive backend restarts)
            current_deck = self._get_or_load_deck(session_id)

            if slide_context and replacement_info:
                # Add position intent for add operations
                if replacement_info.get("is_add_operation"):
                    replacement_info["add_position"] = self._detect_add_position(message)
                slide_deck_dict = self._apply_slide_replacements(
                    replacement_info=result["parsed_output"],
                    session_id=session_id,
                )
                with self._cache_lock:
                    current_deck = self._deck_cache.get(session_id)
                raw_html = current_deck.knit() if current_deck else None
            elif slide_context and not replacement_info:
                # RC3 GUARD: slide_context was provided but parsing failed
                # Preserve existing deck, return error instead of destroying the deck
                logger.error(
                    "Slide replacement parsing failed, preserving existing deck",
                    extra={
                        "session_id": session_id,
                        "slide_context_indices": slide_context.get("indices", []),
                    },
                )
                # Get existing deck to return
                with self._cache_lock:
                    current_deck = self._deck_cache.get(session_id)
                if current_deck:
                    slide_deck_dict = current_deck.to_dict()
                    raw_html = current_deck.knit()
                else:
                    slide_deck_dict = None
                    raw_html = None
                raise ValueError(
                    "Failed to parse LLM response as slide replacements. "
                    "The existing deck has been preserved."
                )
            elif html_output and html_output.strip():
                raw_html = html_output

                try:
                    new_deck = SlideDeck.from_html_string(html_output)
                    
                    # RC2 FIX: Reuse _is_add from early detection (Issue 2 optimization)
                    existing_deck = self._get_or_load_deck(session_id)
                    
                    if _is_add and existing_deck and len(existing_deck.slides) > 0:
                        # ADD new slides to existing deck (at beginning or end)
                        position_type, absolute_position = self._detect_add_position(message)
                        
                        # RC7: Log script status for debugging
                        existing_scripts_info = [
                            {"idx": i, "has_script": bool(s.scripts), "script_len": len(s.scripts or "")}
                            for i, s in enumerate(existing_deck.slides)
                        ]
                        
                        # Determine insert position based on user intent
                        if position_type in ("beginning", "before"):
                            insert_position = 0  # Beginning of deck
                        else:
                            insert_position = len(existing_deck.slides)  # End of deck
                        
                        logger.info(
                            "Add intent detected without slide_context - inserting into deck",
                            extra={
                                "session_id": session_id,
                                "existing_slides": len(existing_deck.slides),
                                "existing_slides_with_scripts": sum(1 for s in existing_deck.slides if s.scripts),
                                "existing_scripts_detail": existing_scripts_info,
                                "new_slides": len(new_deck.slides),
                                "new_slides_with_scripts": sum(1 for s in new_deck.slides if s.scripts),
                                "position_type": position_type,
                                "insert_position": insert_position,
                            },
                        )
                        
                        try:
                            _add_user = get_current_username()
                        except Exception:
                            _add_user = None

                        for idx, slide in enumerate(new_deck.slides):
                            # A NEW slide gets no id here: _reindex_slide_ids
                            # below mints a unique one.  A POSITIONAL id would
                            # collide with a real slide further down the deck
                            # and, being earlier in the list, would WIN the
                            # collision and steal that slide's verdict.
                            slide.slide_id = None
                            if _add_user:
                                slide.stamp_created(_add_user)
                            existing_deck.insert_slide(slide, insert_position + idx)
                        
                        self._reindex_slide_ids(existing_deck)

                        if new_deck.css:
                            existing_deck.css = existing_deck.css + "\n" + new_deck.css

                        current_deck = existing_deck
                        # RC7: Log final script status
                        final_scripts_info = [
                            {"idx": i, "has_script": bool(s.scripts), "script_len": len(s.scripts or "")}
                            for i, s in enumerate(current_deck.slides)
                        ]
                        logger.info(
                            "Added slides to existing deck",
                            extra={
                                "session_id": session_id,
                                "final_slide_count": len(current_deck.slides),
                                "final_slides_with_scripts": sum(1 for s in current_deck.slides if s.scripts),
                                "final_scripts_detail": final_scripts_info,
                            },
                        )
                    else:
                        current_deck = new_deck
                    
                    with self._cache_lock:
                        self._deck_cache[session_id] = current_deck
                    slide_deck_dict = current_deck.to_dict()
                    logger.info(
                        "Parsed slide deck",
                        extra={
                            "slide_count": len(current_deck.slides),
                            "title": current_deck.title,
                            "session_id": session_id,
                        },
                    )
                except Exception as e:
                    logger.warning(
                        f"Failed to parse HTML into SlideDeck: {e}",
                        exc_info=True,
                    )
                    with self._cache_lock:
                        self._deck_cache.pop(session_id, None)
                    slide_deck_dict = None
            else:
                raw_html = None
                slide_deck_dict = None

            # Persist slide deck to database
            if current_deck and slide_deck_dict:
                # WB-1 backstop: re-emit the pinned template's token
                # stylesheet when the model dropped it, then rebuild the dict
                # so both persisted representations agree.
                if self._ensure_pinned_template_token_css(session_id, current_deck):
                    slide_deck_dict = current_deck.to_dict()
                try:
                    _user = get_current_username()
                except Exception:
                    _user = None

                # Stamp authorship on every slide that lacks it
                if _user:
                    for slide in current_deck.slides:
                        if not slide.created_by:
                            slide.stamp_created(_user)
                    # Regenerate dict so stamps are included
                    slide_deck_dict = current_deck.to_dict()

                try:
                    save_result = session_manager.save_slide_deck(
                        session_id=session_id,
                        title=current_deck.title,
                        html_content=current_deck.knit(),
                        scripts_content=current_deck.scripts,
                        slide_count=len(current_deck.slides),
                        deck_dict=slide_deck_dict,
                        modified_by=_user,
                        expected_version=_deck_version_before_llm,
                    )
                    self._record_deck_version(session_id, save_result)
                except VersionConflictError:
                    logger.warning(
                        "Chat save rejected: deck was edited during LLM call, reloading",
                        extra={"session_id": session_id},
                    )
                    self._invalidate_deck_cache(session_id)
                    current_deck = self._get_or_load_deck(session_id)
                    if current_deck:
                        slide_deck_dict = current_deck.to_dict()
                    _skip_save_point = True  # manual edit already has its own save point

                # Create save point immediately after persisting (sync path)
                if not _skip_save_point:
                    try:
                        if slide_context:
                            slide_nums = [i + 1 for i in slide_context.get("indices", [])]
                            sp_desc = f"Edited slide {', '.join(map(str, slide_nums))}"
                        else:
                            sp_desc = f"Generated {len(current_deck.slides)} slide(s)"
                        self.create_save_point(
                            session_id=session_id,
                            description=sp_desc,
                            deck=current_deck,
                        )
                    except Exception as e:
                        logger.warning(f"Failed to create save point (sync): {e}")

            # Update session activity
            session_manager.update_last_activity(session_id)

            # RC11: Check for conflict between selection and text reference (sync path)
            conflict_note = None
            text_refs, _ = self._parse_slide_references(message)
            logger.info(
                "RC11: Checking for selection/text conflict (sync)",
                extra={
                    "session_id": session_id,
                    "has_slide_context": slide_context is not None,
                    "slide_context_indices": slide_context.get("indices", []) if slide_context else None,
                    "text_refs": text_refs,
                    "message_preview": message[:100] if message else None,
                },
            )
            if slide_context:
                if text_refs:
                    selected_indices = slide_context.get("indices", [])
                    if set(text_refs) != set(selected_indices):
                        selected_display = [i + 1 for i in selected_indices]
                        text_display = [i + 1 for i in text_refs]
                        conflict_note = (
                            f"📝 Applied changes to slide {', '.join(map(str, selected_display))} (your selection). "
                            f"Note: you mentioned slide {', '.join(map(str, text_display))} in your message."
                        )
                        logger.info(
                            "RC11: Selection/text conflict detected (sync)",
                            extra={"session_id": session_id, "selected": selected_indices, "text_refs": text_refs},
                        )
                        session_manager.add_message(
                            session_id=session_id,
                            role="assistant",
                            content=conflict_note,
                            message_type="info",
                        )
                    else:
                        logger.info(
                            "RC11: No conflict - indices match (sync)",
                            extra={"session_id": session_id, "selected_indices": selected_indices, "text_refs": text_refs},
                        )
                else:
                    logger.info(
                        "RC11: Skipped - no text reference found in message (sync)",
                        extra={"session_id": session_id},
                    )

            # Substitute image placeholders before sending to client
            slide_deck_dict, raw_html = self._substitute_images_for_response(
                slide_deck_dict, raw_html, session_id=session_id
            )

            # Build response. Appended notices need a timestamp — MessageResponse
            # requires it, and omitting it raises a Pydantic ValidationError that
            # surfaces as a 500 with internal detail (AISEC-248 finding #10).
            messages = result["messages"]
            notice_ts = (result.get("metadata") or {}).get("timestamp") or datetime.utcnow().isoformat()
            if conflict_note:
                messages = messages + [
                    {"role": "assistant", "content": conflict_note, "timestamp": notice_ts}
                ]

            # AISEC-248: surface a chat message if the safety gate rebuilt the deck.
            safety_notice = (result.get("metadata") or {}).get("safety_notice")
            if safety_notice:
                session_manager.add_message(
                    session_id=session_id,
                    role="assistant",
                    content=safety_notice,
                    message_type="info",
                )
                messages = messages + [
                    {"role": "assistant", "content": safety_notice, "timestamp": notice_ts}
                ]

            response = {
                "messages": messages,
                "slide_deck": slide_deck_dict,
                "raw_html": raw_html,
                "metadata": result["metadata"],
                "replacement_info": _sanitize_replacement_info(replacement_info),
                "session_id": session_id,
                "experiment_url": experiment_url or result.get("experiment_url"),
            }

            logger.info(
                "Message processed successfully",
                extra={
                    "message_count": len(response["messages"]),
                    "has_slide_deck": response["slide_deck"] is not None,
                    "session_id": session_id,
                    "had_conflict_note": conflict_note is not None,
                },
            )

            return response

        except Exception as e:
            logger.error(f"Failed to process message: {e}", exc_info=True)
            raise

    def send_message_streaming(
        self,
        session_id: str,
        message: str,
        slide_context: Optional[Dict[str, Any]] = None,
        request_id: Optional[str] = None,
        image_ids: Optional[List[str]] = None,
        is_first_message_override: Optional[bool] = None,
        engine_mode: str = "monolith",
        user_message_persisted: bool = False,
        stage_slide: Optional[Dict[str, Any]] = None,
        stage_elements: Optional[List[Dict[str, Any]]] = None,
    ) -> Generator[StreamEvent, None, None]:
        """Send a message and yield streaming events.

        This method:
        1. Persists the user message to database
        2. Yields streaming events as the agent executes
        3. Processes the final result and yields a complete event

        Args:
            session_id: Session ID (auto-created if doesn't exist)
            message: User's message
            slide_context: Optional context for slide editing
            request_id: Optional request ID for async polling support
            image_ids: Optional list of image IDs attached to this message
            is_first_message_override: If set, overrides the DB-based first-message
                detection. Used by the async path and ``POST /chat/stream``,
                which both persist the user message before this method runs.
            engine_mode: ``"graph"`` runs the turn on the LangGraph engine,
                ``"monolith"`` (the default) on the shipped agent. Resolved by
                the CHAT ROUTES and passed in — never resolved here. The default
                is what keeps MCP on the monolith: MCP reaches this method
                through the same job queue as ``POST /chat/async`` but builds a
                payload with no ``engine_mode`` key.
            user_message_persisted: True when the caller (``POST /chat/stream``)
                already saved the user message, so it is not saved again here.
            stage_slide: Optional ``{"slide_number", "slide_id"}`` snapshot of
                the slide on stage when the message was sent.  Graph-only: it
                is handed to the graph limb and seeded on the graph's initial
                state; the monolith path ignores it.
            stage_elements: Optional list of the elements the user pointed at
                on the stage slide (``{path, tag, label, text}`` dicts).
                Graph-only, like ``stage_slide``; the monolith path ignores it.

        Yields:
            StreamEvent objects for real-time display

        Raises:
            Exception: If agent fails to generate slides
        """
        # Inject image context if images are attached
        if image_ids:
            message = self._inject_image_context(message, image_ids)

        logger.info(
            "Processing streaming message",
            extra={
                "message_length": len(message),
                "session_id": session_id,
                "has_slide_context": slide_context is not None,
                "request_id": request_id,
            },
        )

        # Get or create session in database
        session_manager = get_session_manager()

        # Load settings for LLM endpoint (used by run_title_gen below)
        from src.core.settings_db import get_settings
        settings = get_settings()

        try:
            db_session = session_manager.get_session(session_id)
        except SessionNotFoundError:
            db_session = session_manager.create_session(
                session_id=session_id,
                graph_capable=True,
            )
            logger.info(
                "Auto-created session on first streaming message",
                extra={"session_id": session_id},
            )

        # Capture first-message flag BEFORE add_message increments the count.
        # The async path pre-persists the user message before the job runs,
        # so the DB count is already incremented; use the override in that case.
        if is_first_message_override is not None:
            is_first_message = is_first_message_override
        else:
            is_first_message = db_session.get("message_count", 0) == 0

        # Persist user message to database FIRST (only if neither the async
        # endpoint nor the stream route already did)
        if not request_id and not user_message_persisted:
            user_msg = session_manager.add_message(
                session_id=session_id,
                role="user",
                content=message,
                message_type="user_input",
            )
            logger.info(
                "Persisted user message",
                extra={"session_id": session_id, "message_id": user_msg.get("id")},
            )

        # ws4d D2 — the graph branch.  Placed AFTER the user message is
        # persisted (the resolver upstream reads the owner's deck_mode column) and BEFORE anything
        # monolith-specific runs, so intent detection, the clarification
        # checks and `_build_agent_for_session` are all skipped on a graph turn
        # and the monolith path below is left byte-identical: it is this PR's
        # comparison baseline.
        #
        # `engine_mode` arrives as a parameter and is never resolved here.  It
        # defaults to "monolith", which is what excludes MCP structurally.
        if engine_mode == "graph":
            logger.info(
                "Routing this turn through the LangGraph engine",
                extra={"session_id": session_id, "request_id": request_id},
            )
            yield from self._send_message_streaming_graph(
                session_id,
                message,
                is_first_message=is_first_message,
                request_id=request_id,
                stage_slide=stage_slide,
                stage_elements=stage_elements,
            )
            return

        # Issue 2 FIX: Detect intent ONCE and store for reuse throughout the function
        _is_edit = self._detect_edit_intent(message)
        _is_generation = self._detect_generation_intent(message)
        _is_add = self._detect_add_intent(message)
        _slide_refs, _ref_position = self._parse_slide_references(message)
        _is_explicit_replace = self._detect_explicit_replace_intent(message)

        # RC10: Early clarification check BEFORE calling LLM
        if not slide_context:
            existing_deck = self._get_or_load_deck(session_id)
            if existing_deck and len(existing_deck.slides) > 0:
                # Generation intent with existing deck - ask add or replace
                if _is_generation and not _is_add and not _is_explicit_replace:
                    logger.info(
                        "RC12: Clarification - generation intent with existing deck",
                        extra={
                            "session_id": session_id,
                            "existing_slides": len(existing_deck.slides),
                            "message_preview": message[:50],
                        },
                    )
                    clarification_msg = (
                        f"You have {len(existing_deck.slides)} slides in this session. "
                        "Would you like to:\n"
                        "- Add new slides to the existing deck?\n"
                        "- Replace the entire deck with a new presentation?\n\n"
                        "Please reply with your full request, e.g., 'add 3 slides about X' or 'replace with new slides about X'."
                    )
                    session_manager.add_message(
                        session_id=session_id,
                        role="assistant",
                        content=clarification_msg,
                        message_type="clarification",
                        request_id=request_id,
                    )
                    yield StreamEvent(
                        type=StreamEventType.ASSISTANT,
                        content=clarification_msg,
                    )
                    early_deck_dict, _ = self._substitute_images_for_response(
                        existing_deck.to_dict(), session_id=session_id
                    )
                    yield StreamEvent(
                        type=StreamEventType.COMPLETE,
                        slides=early_deck_dict,
                        metadata={"clarification_needed": True},
                    )
                    return

                # Edit intent without clear target - ask for clarification
                if _is_edit and not _slide_refs and not _is_generation:
                    logger.info(
                        "RC10: Early clarification - edit intent without slide reference",
                        extra={"session_id": session_id, "message_preview": message[:50]},
                    )
                    clarification_msg = (
                        "I'd like to help edit your slides. Could you please specify which slide? "
                        "You can either:\n"
                        "- Say the slide number (e.g., 'change slide 3 background to blue')\n"
                        "- Or select the slide from the panel on the left"
                    )
                    session_manager.add_message(
                        session_id=session_id,
                        role="assistant",
                        content=clarification_msg,
                        message_type="clarification",
                        request_id=request_id,
                    )
                    yield StreamEvent(
                        type=StreamEventType.ASSISTANT,
                        content=clarification_msg,
                    )
                    early_deck_dict, _ = self._substitute_images_for_response(
                        existing_deck.to_dict(), session_id=session_id
                    )
                    yield StreamEvent(
                        type=StreamEventType.COMPLETE,
                        slides=early_deck_dict,
                        metadata={"clarification_needed": True},
                    )
                    return

        # RC13: Auto-create slide_context from text reference (e.g., "edit slide 7")
        # Runs before agent build so mode can be determined accurately.
        logger.info(
            "RC13: Checking condition",
            extra={
                "session_id": session_id,
                "_is_edit": _is_edit,
                "_slide_refs": _slide_refs,
                "slide_context_is_none": slide_context is None,
                "slide_context_indices": slide_context.get("indices") if slide_context else None,
                "rc13_will_run": _is_edit and bool(_slide_refs) and not slide_context,
            },
        )
        if _is_edit and _slide_refs and not slide_context:
            existing_deck = self._get_or_load_deck(session_id)
            if existing_deck and len(existing_deck.slides) > 0:
                valid_refs = [i for i in _slide_refs if 0 <= i < len(existing_deck.slides)]
                if valid_refs:
                    slide_htmls = [existing_deck.slides[i].html for i in valid_refs]
                    slide_context = {
                        "indices": valid_refs,
                        "slide_htmls": slide_htmls
                    }
                    logger.info(
                        "RC13: Auto-created slide_context from text reference",
                        extra={
                            "session_id": session_id,
                            "parsed_refs": _slide_refs,
                            "valid_refs": valid_refs,
                            "deck_size": len(existing_deck.slides),
                        },
                    )

        # Build per-request agent with mode-specific prompt
        _mode = "edit" if slide_context else "generate"
        original_genie_id = db_session.get("genie_conversation_id")
        agent, session_data, experiment_url = self._build_agent_for_session(
            session_id, db_session, mode=_mode
        )

        # RC14: Validate slide_context indices against current backend deck state
        if slide_context:
            selected_indices = slide_context.get("indices", [])
            existing_deck = self._get_or_load_deck(session_id)
            if existing_deck and selected_indices:
                max_index = max(selected_indices)
                if max_index >= len(existing_deck.slides):
                    logger.error(
                        "RC14: Frontend/backend deck state mismatch detected",
                        extra={
                            "session_id": session_id,
                            "selected_indices": selected_indices,
                            "backend_slide_count": len(existing_deck.slides),
                            "max_selected_index": max_index,
                        },
                    )
                    error_msg = (
                        f"⚠️ Deck sync error: You selected slide {max_index + 1}, but only "
                        f"{len(existing_deck.slides)} slide(s) exist in the saved deck. "
                        "This can happen if a previous save failed. "
                        "Please refresh the page to resync your session."
                    )
                    early_deck_dict = existing_deck.to_dict() if existing_deck else None
                    if early_deck_dict:
                        early_deck_dict, _ = self._substitute_images_for_response(
                            early_deck_dict, session_id=session_id
                        )
                    # Include error in metadata for ReplacementFeedback display
                    yield StreamEvent(
                        type=StreamEventType.COMPLETE,
                        slides=early_deck_dict,
                        metadata={"sync_error": error_msg},
                    )
                    return

        # RC11: Detect conflict between selection and text reference
        conflict_note = None
        # Debug: Log RC11 inputs
        logger.info(
            "RC11: Checking for selection/text conflict",
            extra={
                "session_id": session_id,
                "has_slide_context": slide_context is not None,
                "slide_context_indices": slide_context.get("indices", []) if slide_context else None,
                "_slide_refs": _slide_refs,
                "message_preview": message[:100] if message else None,
            },
        )
        if slide_context:
            if _slide_refs:
                selected_indices = slide_context.get("indices", [])
                if set(_slide_refs) != set(selected_indices):
                    selected_display = [i + 1 for i in selected_indices]
                    text_display = [i + 1 for i in _slide_refs]
                    conflict_note = (
                        f"📝 Applied changes to slide {', '.join(map(str, selected_display))} (your selection). "
                        f"Note: you mentioned slide {', '.join(map(str, text_display))} in your message."
                    )
                    logger.info(
                        "RC11: Selection/text reference conflict detected",
                        extra={
                            "session_id": session_id,
                            "selected_indices": selected_indices,
                            "text_refs": _slide_refs,
                        },
                    )
                else:
                    logger.info(
                        "RC11: No conflict - indices match",
                        extra={
                            "session_id": session_id,
                            "selected_indices": selected_indices,
                            "_slide_refs": _slide_refs,
                        },
                    )
            else:
                logger.info(
                    "RC11: Skipped - no text reference found in message",
                    extra={"session_id": session_id},
                )

        # Capture deck version BEFORE LLM runs so we can detect concurrent edits.
        _deck_version_before_llm = self._get_deck_version(session_id)
        _skip_save_point = False  # Set True only on VersionConflictError

        # Replace frontend base64 HTML with lightweight backend cache versions
        if slide_context:
            slide_context = self._replace_slide_htmls_from_cache(session_id, slide_context)

        # Create event queue and callback handler
        event_queue: queue.Queue[StreamEvent] = queue.Queue()
        callback_handler = StreamingCallbackHandler(
            event_queue, session_id, request_id=request_id
        )

        # Run agent in thread and yield events
        result_container: Dict[str, Any] = {}
        error_container: Dict[str, Exception] = {}
        title_container: Dict[str, str] = {}

        # Capture context BEFORE starting thread to preserve user auth
        ctx = contextvars.copy_context()

        def run_agent():
            try:
                result = agent.generate_slides_streaming(
                    question=message,
                    session_id=session_id,
                    callback_handler=callback_handler,
                    slide_context=slide_context,
                )
                result_container["result"] = result
                # Persist genie_conversation_id if it changed during the request
                self._persist_genie_conversation_ids(session_id, session_data, original_genie_id)
            except Exception as e:
                error_container["error"] = e
                callback_handler.event_queue.put(
                    StreamEvent(type=StreamEventType.ERROR, error=str(e))
                )
            finally:
                # Signal completion by putting None
                event_queue.put(None)

        def run_title_gen():
            """Generate a session title in parallel with the main agent."""
            try:
                from src.api.services.session_naming import build_session_title_model

                naming_model = build_session_title_model()
                generated_title = generate_session_title(message, naming_model)
                if generated_title:
                    session_manager.rename_session(session_id, generated_title)
                    title_container["title"] = generated_title
                    logger.info(
                        "Auto-named session from first message",
                        extra={
                            "session_id": session_id,
                            "generated_title": generated_title,
                        },
                    )
            except Exception:
                logger.warning(
                    "Failed to auto-name session",
                    extra={"session_id": session_id},
                    exc_info=True,
                )

        # Start agent thread with context preserved for user auth
        agent_thread = threading.Thread(target=lambda: ctx.run(run_agent), daemon=True)
        agent_thread.start()

        # Start title generation in parallel on first message
        # Uses a separate context copy since ctx.run() can only be entered by one thread at a time
        title_thread: Optional[threading.Thread] = None
        if is_first_message:
            title_ctx = contextvars.copy_context()
            title_thread = threading.Thread(target=lambda: title_ctx.run(run_title_gen), daemon=True)
            title_thread.start()

        # Yield events as they arrive
        while True:
            event = event_queue.get()
            if event is None:
                break
            yield event

        # Check for errors
        if "error" in error_container:
            raise error_container["error"]

        # Process final result
        result = result_container.get("result")
        if not result:
            return

        html_output = result.get("html")
        replacement_info = result.get("replacement_info")

        # Get deck from cache or restore from database (RC6: survive backend restarts)
        current_deck = self._get_or_load_deck(session_id)

        slide_deck_dict = None
        raw_html = None

        if slide_context and replacement_info:
            # Add position intent for add operations
            if replacement_info.get("is_add_operation"):
                replacement_info["add_position"] = self._detect_add_position(message)
            slide_deck_dict = self._apply_slide_replacements(
                replacement_info=replacement_info,
                session_id=session_id,
            )
            with self._cache_lock:
                current_deck = self._deck_cache.get(session_id)
            raw_html = current_deck.knit() if current_deck else None
        elif slide_context and not replacement_info:
            # RC3 GUARD: slide_context was provided but parsing failed (streaming path)
            # Preserve existing deck, return error instead of destroying the deck
            logger.error(
                "Slide replacement parsing failed (streaming), preserving existing deck",
                extra={
                    "session_id": session_id,
                    "slide_context_indices": slide_context.get("indices", []),
                },
            )
            with self._cache_lock:
                current_deck = self._deck_cache.get(session_id)
            if current_deck:
                slide_deck_dict = current_deck.to_dict()
                raw_html = current_deck.knit()
            else:
                slide_deck_dict = None
                raw_html = None
            raise ValueError(
                "Failed to parse LLM response as slide replacements. "
                "The existing deck has been preserved."
            )
        elif html_output and html_output.strip():
            raw_html = html_output
            try:
                new_deck = SlideDeck.from_html_string(html_output)
                existing_deck = self._get_or_load_deck(session_id)
                
                # RC8/RC9/RC10: Reuse intent from early detection (Issue 2 optimization)
                # No need to re-detect - use _is_edit, _is_generation, _is_add, _slide_refs, _ref_position
                
                # RC10 GUARD: Edit intent without clear target - ask for clarification
                if _is_edit and not slide_context and existing_deck and len(existing_deck.slides) > 0:
                    if _slide_refs:
                        # RC8: User said "edit slide 8" - create synthetic context
                        # Validate indices
                        valid_refs = [i for i in _slide_refs if 0 <= i < len(existing_deck.slides)]
                        if valid_refs:
                            logger.info(
                                "RC8: Creating synthetic slide_context from parsed reference",
                                extra={
                                    "session_id": session_id,
                                    "parsed_refs": _slide_refs,
                                    "valid_refs": valid_refs,
                                },
                            )
                            # Apply the edit to referenced slides
                            # For now, replace the referenced slides with LLM output
                            for idx, slide_idx in enumerate(valid_refs):
                                if idx < len(new_deck.slides):
                                    _orig = existing_deck.slides[slide_idx]
                                    _carry_presenter_text(new_deck.slides[idx], _orig)
                                    existing_deck.slides[slide_idx] = new_deck.slides[idx]
                            self._reindex_slide_ids(existing_deck)
                            current_deck = existing_deck
                            with self._cache_lock:
                                self._deck_cache[session_id] = current_deck
                            slide_deck_dict = current_deck.to_dict()
                            # Skip the rest of the elif block
                            logger.info(
                                "RC8: Applied edit to referenced slides",
                                extra={
                                    "session_id": session_id,
                                    "edited_indices": valid_refs,
                                    "final_count": len(current_deck.slides),
                                },
                            )
                        else:
                            # Invalid slide reference
                            logger.warning(
                                "RC8: Invalid slide reference - indices out of range",
                                extra={
                                    "session_id": session_id,
                                    "parsed_refs": _slide_refs,
                                    "deck_size": len(existing_deck.slides),
                                },
                            )
                            # Preserve deck, don't apply changes
                            current_deck = existing_deck
                            slide_deck_dict = current_deck.to_dict()
                    else:
                        # RC10: Edit intent but no slide reference - preserve deck
                        logger.warning(
                            "RC10: Edit intent without slide reference - preserving deck",
                            extra={
                                "session_id": session_id,
                                "message_preview": message[:50],
                            },
                        )
                        # Keep existing deck, don't replace
                        current_deck = existing_deck
                        slide_deck_dict = current_deck.to_dict()
                
                # RC9: Add with slide reference (e.g., "add after slide 3")
                elif _is_add and _slide_refs and _ref_position and existing_deck and len(existing_deck.slides) > 0:
                    valid_ref = _slide_refs[0] if _slide_refs else -1
                    if 0 <= valid_ref < len(existing_deck.slides):
                        # Calculate insert position
                        if _ref_position == "after":
                            insert_position = valid_ref + 1
                        else:  # "before"
                            insert_position = valid_ref
                        
                        logger.info(
                            "RC9: Adding slide at parsed reference position",
                            extra={
                                "session_id": session_id,
                                "ref_slide": valid_ref + 1,  # 1-based for logging
                                "position": _ref_position,
                                "insert_at": insert_position,
                            },
                        )

                        try:
                            _rc9_user = get_current_username()
                        except Exception:
                            _rc9_user = None
                        
                        for idx, slide in enumerate(new_deck.slides):
                            # A NEW slide gets no id here (see _reindex_slide_ids):
                            # a positional id can impersonate an existing slide.
                            slide.slide_id = None
                            if _rc9_user:
                                slide.stamp_created(_rc9_user)
                            existing_deck.insert_slide(slide, insert_position + idx)
                        
                        self._reindex_slide_ids(existing_deck)
                        
                        if new_deck.css:
                            existing_deck.css = existing_deck.css + "\n" + new_deck.css
                        
                        current_deck = existing_deck
                        with self._cache_lock:
                            self._deck_cache[session_id] = current_deck
                        slide_deck_dict = current_deck.to_dict()
                
                # Standard add intent (at beginning/end) - only if not already handled above
                elif _is_add and existing_deck and len(existing_deck.slides) > 0:
                    # ADD new slides to existing deck (at beginning or end)
                    position_type, absolute_position = self._detect_add_position(message)
                    
                    # RC7: Log script status for debugging
                    existing_scripts_info = [
                        {"idx": i, "has_script": bool(s.scripts), "script_len": len(s.scripts or "")}
                        for i, s in enumerate(existing_deck.slides)
                    ]
                    
                    # Determine insert position based on user intent
                    if position_type in ("beginning", "before"):
                        insert_position = 0  # Beginning of deck
                    else:
                        insert_position = len(existing_deck.slides)  # End of deck
                    
                    logger.info(
                        "Add intent detected without slide_context - inserting into deck",
                        extra={
                            "session_id": session_id,
                            "existing_slides": len(existing_deck.slides),
                            "existing_slides_with_scripts": sum(1 for s in existing_deck.slides if s.scripts),
                            "existing_scripts_detail": existing_scripts_info,
                            "new_slides": len(new_deck.slides),
                            "new_slides_with_scripts": sum(1 for s in new_deck.slides if s.scripts),
                            "position_type": position_type,
                            "insert_position": insert_position,
                        },
                    )

                    try:
                        _stream_add_user = get_current_username()
                    except Exception:
                        _stream_add_user = None
                    
                    for idx, slide in enumerate(new_deck.slides):
                        # A NEW slide gets no id here (see _reindex_slide_ids):
                        # a positional id can impersonate an existing slide.
                        slide.slide_id = None
                        if _stream_add_user:
                            slide.stamp_created(_stream_add_user)
                        existing_deck.insert_slide(slide, insert_position + idx)
                    
                    self._reindex_slide_ids(existing_deck)
                    
                    # Merge CSS if new deck has any
                    if new_deck.css:
                        existing_deck.css = existing_deck.css + "\n" + new_deck.css
                    
                    current_deck = existing_deck
                    # RC7: Log final script status
                    final_scripts_info = [
                        {"idx": i, "has_script": bool(s.scripts), "script_len": len(s.scripts or "")}
                        for i, s in enumerate(current_deck.slides)
                    ]
                    logger.info(
                        "Added slides to existing deck",
                        extra={
                            "session_id": session_id,
                            "final_slide_count": len(current_deck.slides),
                            "final_slides_with_scripts": sum(1 for s in current_deck.slides if s.scripts),
                            "final_scripts_detail": final_scripts_info,
                        },
                    )
                else:
                    # RC10 GUARD: Only replace deck for explicit generation intent
                    if _is_generation or not existing_deck or len(existing_deck.slides) == 0:
                        # Explicit generation or no existing deck - replace is OK
                        current_deck = new_deck
                        logger.info(
                            "Replacing deck (generation intent or no existing deck)",
                            extra={
                                "session_id": session_id,
                                "is_generation": _is_generation,
                                "had_existing_deck": existing_deck is not None,
                            },
                        )
                    else:
                        # GUARD: Not a clear generation, edit, or add - preserve deck
                        logger.warning(
                            "RC10 GUARD: Ambiguous request - preserving existing deck",
                            extra={
                                "session_id": session_id,
                                "message_preview": message[:50],
                                "is_edit": _is_edit,
                                "is_add": _is_add,
                                "is_generation": _is_generation,
                            },
                        )
                        current_deck = existing_deck
                
                with self._cache_lock:
                    self._deck_cache[session_id] = current_deck
                slide_deck_dict = current_deck.to_dict()
            except Exception as e:
                logger.warning(f"Failed to parse HTML into SlideDeck: {e}")
                with self._cache_lock:
                    self._deck_cache.pop(session_id, None)

        # Persist slide deck to database
        if current_deck and slide_deck_dict:
            # WB-1 backstop: re-emit the pinned template's token stylesheet
            # when the model dropped it, then rebuild the dict so both
            # persisted representations agree.
            if self._ensure_pinned_template_token_css(session_id, current_deck):
                slide_deck_dict = current_deck.to_dict()
            try:
                _user = get_current_username()
            except Exception:
                _user = None

            # Stamp authorship on every slide that lacks it
            if _user:
                for slide in current_deck.slides:
                    if not slide.created_by:
                        slide.stamp_created(_user)
                # Regenerate dict so stamps are included
                slide_deck_dict = current_deck.to_dict()

            try:
                save_result = session_manager.save_slide_deck(
                    session_id=session_id,
                    title=current_deck.title,
                    html_content=current_deck.knit(),
                    scripts_content=current_deck.scripts,
                    slide_count=len(current_deck.slides),
                    deck_dict=slide_deck_dict,
                    modified_by=_user,
                    expected_version=_deck_version_before_llm,
                )
                self._record_deck_version(session_id, save_result)
            except VersionConflictError:
                logger.warning(
                    "Chat save rejected: deck was edited during LLM call, reloading",
                    extra={"session_id": session_id},
                )
                self._invalidate_deck_cache(session_id)
                current_deck = self._get_or_load_deck(session_id)
                if current_deck:
                    slide_deck_dict = current_deck.to_dict()
                _skip_save_point = True  # manual edit already has its own save point

            # Create save point immediately after persisting (streaming path)
            if not _skip_save_point:
                try:
                    if slide_context:
                        slide_nums = [i + 1 for i in slide_context.get("indices", [])]
                        sp_desc = f"Edited slide {', '.join(map(str, slide_nums))}"
                    else:
                        sp_desc = f"Generated {len(current_deck.slides)} slide(s)"
                    self.create_save_point(
                        session_id=session_id,
                        description=sp_desc,
                        deck=current_deck,
                    )
                except Exception as e:
                    logger.warning(f"Failed to create save point (streaming): {e}")

        # Update session activity
        session_manager.update_last_activity(session_id)

        # Substitute image placeholders before sending to client
        slide_deck_dict, raw_html = self._substitute_images_for_response(
            slide_deck_dict, raw_html, session_id=session_id
        )

        # RC11: Include conflict note in metadata for ReplacementFeedback display
        complete_metadata = result.get("metadata") or {}
        if conflict_note:
            complete_metadata["conflict_note"] = conflict_note

        # AISEC-248: the safety-gate retry notice is emitted live (mid-stream) via
        # callback_handler.emit_notice during agent execution, so it appears in the
        # correct chat order (HTML attempt 1 → notice → rebuild). Nothing to do here.

        # Yield final complete event with slides and optional conflict note
        yield StreamEvent(
            type=StreamEventType.COMPLETE,
            slides=slide_deck_dict,
            raw_html=raw_html,
            replacement_info=_sanitize_replacement_info(replacement_info),
            metadata=complete_metadata if complete_metadata else None,
            experiment_url=experiment_url or result.get("experiment_url"),
        )

        logger.info(
            "Streaming message completed",
            extra={
                "session_id": session_id,
                "has_slide_deck": slide_deck_dict is not None,
                "had_conflict_note": conflict_note is not None,
            },
        )

        # Collect title generated in parallel (if applicable)
        if title_thread is not None:
            title_thread.join(timeout=10)
            if "title" in title_container:
                yield StreamEvent(
                    type=StreamEventType.SESSION_TITLE,
                    session_title=title_container["title"],
                )

    def _send_message_streaming_graph(
        self,
        session_id: str,
        message: str,
        *,
        is_first_message: bool = False,
        request_id: Optional[str] = None,
        stage_slide: Optional[Dict[str, Any]] = None,
        stage_elements: Optional[List[Dict[str, Any]]] = None,
    ) -> Generator[StreamEvent, None, None]:
        """Run one turn on the LangGraph engine, yielding events as they arrive.

        The graph limb of :meth:`send_message_streaming` (ws4d D2), reached only
        when the caller resolved ``engine_mode == "graph"``.

        Three things here are load-bearing, and each of the three fails
        SILENTLY when it is dropped — no exception, nothing in the logs:

        **``invoke_graph`` runs in a worker thread.**  It is synchronous and
        blocks until the whole turn completes, so calling it inline would mean
        this generator could yield nothing at all until the deck was finished:
        no event could reach the client as it happened, and incremental slide
        delivery would be impossible by construction.  The thread pushes into
        ``event_queue`` and signals completion with a ``None`` sentinel, which
        is exactly the shape the monolith's ``run_agent`` uses.

        **The context is copied BEFORE the thread is spawned.**  ``contextvars``
        do not cross a bare ``threading.Thread``, so without the copy
        ``get_current_user()`` inside ``invoke_graph`` returns ``None``,
        ``initiated_by`` is ``None``, and every ``session_slides`` row this turn
        INSERTs carries a NULL author.  (An UPDATE would *preserve* the author
        already on the row, so only a fresh INSERT shows the damage.)
        ``copy_context()`` snapshots at SPAWN — anything set after it is
        invisible inside the thread.

        **The title thread takes its OWN copy.**  One ``Context`` object cannot
        be entered by two threads at once, which is why the monolith takes a
        second copy for precisely this thread.

        The queue is created HERE and handed in as ``invoke_graph(emitter=...)``
        rather than installed in the ContextVar directly: ``invoke_graph`` owns
        that var's lifecycle and resets it on every invocation.  A
        ``queue.Queue`` also cannot travel through ``GraphState`` — it is not
        serialisable through the checkpointer, and undeclared state keys are
        silently dropped.

        Args:
            session_id: Session whose deck this turn builds.  Also the
                checkpointer's ``thread_id``.
            message: The user's request, seeded onto ``architect_message``.
                With ``stage_slide`` these are the ONLY keys this path puts in
                the initial state.  ``GraphState`` is an exhaustive contract:
                an undeclared key would be discarded silently, and nothing brand-related is resolved here because
                ``architect_node`` is the sole resolver of the design contract
                and the template bytes.
            is_first_message: Whether to generate a session title this turn.
            request_id: The async transport's ``ChatRequest.request_id``, handed
                to ``invoke_graph`` so a node persisting a chat message tags the
                row with it.  ``GET /chat/poll`` reads assistant text through
                ``get_messages_for_request``, which filters on that column, so
                without it the architect's reply is written but no polling client
                can see it — and polling is the transport the deployed app uses.
                ``None`` on the SSE path, which persists no request row: that
                client is reading the yielded events instead.
            stage_slide: The raw ``{"slide_number", "slide_id"}`` snapshot of
                the slide on stage, or ``None``.  It is ALWAYS seeded -- ``None``
                included -- because turn state accumulates across a
                checkpointed thread: omitting the key would let a stage-less
                turn inherit an earlier turn's stage.
            stage_elements: The elements the user pointed at on the stage slide,
                or ``None``.  Seeded the same way (``None`` included); an empty
                list counts as nothing.

        Yields:
            Every ``StreamEvent`` the graph emits, then ``COMPLETE`` carrying
            the deck and ``metadata`` (``engine_mode`` and the turn's
            ``architect_intent``, ``None`` when the graph returned no state),
            then ``SESSION_TITLE`` when a title was generated.
        """
        from src.services.graph.builder import invoke_graph

        session_manager = get_session_manager()

        event_queue: queue.Queue = queue.Queue()
        error_container: Dict[str, Exception] = {}
        title_container: Dict[str, str] = {}
        # invoke_graph's final state, kept per call (never on self) so the
        # COMPLETE event can carry the architect's intent.
        state_container: Dict[str, Any] = {}

        # Capture context BEFORE starting thread to preserve user auth
        ctx = contextvars.copy_context()

        def abandoned(e: Exception) -> bool:
            """Whether the graph ended after its turn was stopped or rolled back.

            Its consumer has gone (or is about to), and whoever ended the turn
            wrote its status, so the ending is not a failure: logged at INFO,
            with no ERROR event and no error recorded.  An unreadable status
            counts as live, so a real failure is never hidden.
            """
            if isinstance(e, TurnFencedError):
                ended = True
            else:
                ended = bool(request_id) and not _turn_still_live(request_id)
            if ended:
                logger.info(
                    "Abandoned graph turn ended",
                    extra={
                        "session_id": session_id,
                        "request_id": request_id,
                        "error_class": type(e).__name__,
                    },
                )
            return ended

        def run_graph():
            """Run the graph in a separate thread, pushing events to the queue."""
            try:
                state_container["state"] = invoke_graph(
                    session_id,
                    {
                        "architect_message": message,
                        "stage_slide": stage_slide,
                        "stage_elements": stage_elements or None,
                    },
                    emitter=event_queue,
                    request_id=request_id,
                )
            except (
                PersistedRuntimeError,
                ConversationPinMissingError,
                ConversationSessionNotFoundError,
            ) as e:
                if abandoned(e):
                    return
                graph_release_id = (
                    _pinned_graph_failure_release_id(e, session_id)
                    if isinstance(e, PersistedRuntimeError)
                    else None
                )
                logger.error(
                    "pinned_graph_configuration_unavailable",
                    extra={
                        "error_class": type(e).__name__,
                        "graph_release_id": graph_release_id,
                    },
                )
                if isinstance(
                    e,
                    (ConversationPinMissingError, ConversationSessionNotFoundError),
                ):
                    graph_error: PersistedRuntimeError = (
                        PersistedConfigurationUnavailableError(
                            code="conversation_pin_unavailable"
                        )
                    )
                else:
                    graph_error = e
                error_container["error"] = graph_error
                event_queue.put(_pinned_graph_configuration_error_event())
            except Exception as e:
                if abandoned(e):
                    return
                # The traceback (server-side only) keeps the cause; the client
                # gets the code-owned message, never ``str(e)`` (except
                # HtmlitStoryNotBuiltError below).
                logger.error(
                    "Graph turn failed",
                    extra={"session_id": session_id, "error_class": type(e).__name__},
                    exc_info=True,
                )
                if isinstance(e, SessionNotFoundError):
                    # The routes map this type to their own code-owned text.
                    error_container["error"] = e
                    client_text = GRAPH_TURN_FAILED_MESSAGE
                elif isinstance(e, HtmlitStoryNotBuiltError):
                    # The one exception to "never str(e)": this text is built by
                    # htmlit_deck from html-it's schema and build errors, at most
                    # eight, each cut to 300 characters. The only story text it can
                    # quote is the story's own values, the deck content the user
                    # asked for, so it carries no provider internals.
                    error_container["error"] = e
                    client_text = str(e)
                else:
                    failure = GraphTurnFailedError()
                    failure.__cause__ = e
                    error_container["error"] = failure
                    client_text = GRAPH_TURN_FAILED_MESSAGE
                event_queue.put(
                    StreamEvent(type=StreamEventType.ERROR, error=client_text)
                )
            finally:
                # Signal completion by putting None
                event_queue.put(None)

        def run_title_gen():
            """Generate a session title in parallel with the graph turn.

            The same step the monolith runs at its own first message.  Without
            it a graph-mode session would stay untitled forever, because the
            graph branch bypasses the monolith entirely.  Failing to name a
            session must never fail the turn, so this catches and logs.
            """
            try:
                from src.api.services.session_naming import build_session_title_model

                naming_model = build_session_title_model()
                generated_title = generate_session_title(message, naming_model)
                if generated_title:
                    # This thread's context was copied before invoke_graph bound
                    # the request id, so the id is passed explicitly.  A slow
                    # title can outlive the join below and arrive after the turn
                    # completed; it must still land then (allow_completed), but
                    # never after a stop.
                    session_manager.rename_session(
                        session_id,
                        generated_title,
                        request_id=request_id,
                        allow_completed=True,
                    )
                    title_container["title"] = generated_title
                    logger.info(
                        "Auto-named graph-mode session from first message",
                        extra={
                            "session_id": session_id,
                            "generated_title": generated_title,
                        },
                    )
            except TurnFencedError:
                # The turn was stopped: the title is dropped, not a failure.
                logger.info(
                    "Dropped the session title of a stopped turn",
                    extra={"session_id": session_id, "request_id": request_id},
                )
            except Exception:
                logger.warning(
                    "Failed to auto-name session",
                    extra={"session_id": session_id},
                    exc_info=True,
                )

        # Start the graph thread with context preserved for user auth
        graph_thread = threading.Thread(
            target=lambda: ctx.run(run_graph), daemon=True
        )
        graph_thread.start()

        # Start title generation in parallel on first message.
        # Uses a separate context copy since ctx.run() can only be entered by
        # one thread at a time.
        title_thread: Optional[threading.Thread] = None
        if is_first_message:
            title_ctx = contextvars.copy_context()
            title_thread = threading.Thread(
                target=lambda: title_ctx.run(run_title_gen), daemon=True
            )
            title_thread.start()

        # Yield events as they arrive.  A turn with a request id is also checked
        # for liveness at most once per STOP_POLL_SECONDS, whether or not events
        # are arriving: a stop, timeout or orphan rollback (from any process)
        # ends it in the database, and the job must free its runner then rather
        # than wait for a graph thread that may be blocked in a model call.
        # Sealing, below, is the final liveness check before the save point.
        from src.api.services.job_queue import STOP_POLL_SECONDS

        next_check = time.monotonic() + STOP_POLL_SECONDS
        while True:
            wait = (
                max(0.0, next_check - time.monotonic()) if request_id else STOP_POLL_SECONDS
            )
            try:
                event = event_queue.get(timeout=wait)
            except queue.Empty:
                event = _NO_GRAPH_EVENT
            if event is None:
                break
            if request_id and time.monotonic() >= next_check:
                if not _turn_still_live(request_id):
                    logger.info(
                        "Graph turn stopped; leaving its graph thread",
                        extra={"session_id": session_id, "request_id": request_id},
                    )
                    raise TurnStopped(request_id)
                next_check = time.monotonic() + STOP_POLL_SECONDS
            if event is not _NO_GRAPH_EVENT:
                yield event

        # Check for errors
        if "error" in error_container:
            raise error_container["error"]

        # The graph wrote session_slides rows behind this process's deck cache,
        # so drop the cached deck rather than serve a deck that predates the turn.
        self._invalidate_deck_cache(session_id)

        # THE COMMIT POINT: seal the turn's generation snapshot now, BEFORE the
        # save point and the title join.  A stop that wins this race rolled the
        # turn back, so it ends here: no save point, no COMPLETE.  A stop that
        # loses it is "already finished" and the turn completes, so a stop can
        # never restore the deck yet leave a "Generated N slide(s)" version behind.
        if request_id:
            from src.services.generation_rollback import seal_generation

            if not seal_generation(request_id):
                raise TurnStopped(request_id)

        # ONE save point per completed turn, matching the monolith — which makes
        # one here too, at `send_message_streaming`'s own post-persist step.
        # Without it a graph-built deck has EMPTY version history: nothing under
        # `src/services/graph/` touches `create_save_point`, `create_version` or
        # `SlideDeckVersion`, against eight call sites in this module.  Same class
        # of silent end-of-turn bypass as the title, and the plan names only the
        # title, so nobody owned it.  Task 6's "restore cancels a pending review"
        # would pass VACUOUSLY on a graph deck that has no versions to restore.
        #
        # PLACEMENT IS LOAD-BEARING: here, after the worker thread has finished
        # and the deck is committed — never inside a node.  Nodes fan out per
        # slide, so a save point in one would mint a version PER SLIDE, and
        # `SessionManager.VERSION_LIMIT` is 40: three turns of a 15-slide deck
        # would exhaust the whole history and start evicting the oldest.
        #
        # A save-point failure must not fail the turn, exactly as on the monolith
        # path — the deck is already committed by the time this runs.
        #
        # This thread never has the request id bound, so it is passed explicitly.
        # The turn is sealed, so a stop can no longer end it; the fence still
        # refuses the save point of a turn a failure path (a timeout) ended since.
        final = state_container.get("state") or {}
        try:
            if scoped_vals(final, "htmlit_deck"):
                # An html-it turn: its save point carries the story, and only a
                # turn that saved one mints it.  No kind lookup on this path.
                if scoped_vals(final, "htmlit_saved"):
                    loaded = htmlit_deck.load(session_id)
                    if loaded is not None:
                        get_session_manager().create_version(
                            session_id=session_id,
                            description=(
                                "html-it deck: wrote the story"
                                if loaded["version"] == 1
                                else "html-it deck: revised the story"
                            ),
                            deck_dict=htmlit_deck.save_point_snapshot(loaded["story"]),
                            verification_map={},
                            request_id=request_id,
                        )
            else:
                deck_for_save_point = self._get_or_load_deck(session_id)
                if deck_for_save_point is not None:
                    self.create_save_point(
                        session_id=session_id,
                        description=(
                            f"Generated {len(deck_for_save_point.slides)} slide(s)"
                        ),
                        deck=deck_for_save_point,
                        request_id=request_id,
                    )
        except TurnFencedError:
            # The turn was stopped: no save point, and not a turn failure.
            logger.info(
                "Skipped the save point of a stopped turn",
                extra={"session_id": session_id, "request_id": request_id},
            )
        except Exception as e:
            logger.warning(
                f"Failed to create save point (graph): {e}",
                extra={"session_id": session_id},
                exc_info=True,
            )

        complete_metadata = {
            "engine_mode": "graph",
            "architect_intent": final.get("architect_intent"),
        }
        if scoped_vals(final, "htmlit_deck"):
            complete_metadata["htmlit_deck"] = True
            complete_metadata["htmlit_saved"] = bool(scoped_vals(final, "htmlit_saved"))
        yield StreamEvent(
            type=StreamEventType.COMPLETE,
            slides=self.get_slides(session_id),
            metadata=complete_metadata,
        )

        logger.info(
            "Graph-mode streaming message completed",
            extra={"session_id": session_id},
        )

        # Collect title generated in parallel (if applicable)
        if title_thread is not None:
            title_thread.join(timeout=10)
            if "title" in title_container:
                yield StreamEvent(
                    type=StreamEventType.SESSION_TITLE,
                    session_title=title_container["title"],
                )

    def clear_context(self, session_id: str, *, cleared_by: str) -> Dict[str, Any]:
        """Drop this session's conversation context, keeping the deck and its spec.

        The deck spec is a structured compaction of the conversation: once it
        holds what was decided, the transcript is only the path taken to get
        there.  So clearing drops the transcript and the graph thread, keeps the
        deck and ``deck_spec_json``, and loses nothing that was agreed.

        **The earliest ``role='user'`` row survives.**  The deck's Deck Mode is
        stored on ``user_sessions.deck_mode`` and is unaffected by a clear; the
        row is kept so the deck still counts as started (``message_count``) and
        its title is not regenerated.  There is precedent:
        ``restore_version`` also prunes messages selectively -- it deletes this
        session's rows created after the save point, so the kept row survives a
        restore whenever it predates that save point (always true for a root
        deck's own first turn).  A contributor's kept row can be removed by a
        restore; that is harmless, because the mode lives on the deck OWNER's
        ``deck_mode`` column, not on any row.

        **The kept row is re-typed and hidden.**  Its ``message_type`` becomes
        :data:`ENGINE_MODE_MARKER_MESSAGE_TYPE`, which every transcript read
        drops (:meth:`SessionManager.get_messages` -- and so the chat panel,
        ``GET /messages``, the architect's conversation and the monolith's
        history -- and save-point capture), so a cleared conversation is empty
        to every reader and the old first prompt is never replayed.
        ``message_count`` still counts it, so the next turn is not a "first
        message" and the deck's title is not regenerated.  The re-type is part of
        this transaction.

        **The graph thread is deleted** through the repo's own
        ``SqlAlchemyCheckpointSaver.delete_thread``, whose ``thread_id`` is the
        session id ``invoke_graph`` runs under.  ``BaseCheckpointSaver``'s method
        body is ``raise NotImplementedError``, not a no-op, so a saver that
        cannot delete surfaces as a 500 on the route rather than skipping
        quietly.

        **The clear is one transaction.**  The transcript prune, the attribution
        row and the thread delete all run on this method's own ``db`` session:
        ``delete_thread(session_id, session=db)`` executes its two DELETEs on that
        session and does not commit, so they commit or roll back together with the
        rest.  Any failure -- a raise from ``delete_thread``, a failed insert, a
        failed commit -- leaves the transcript, the graph thread and the
        attribution exactly as they were, and the route 500s.  There is no
        half-state to recover from, and a retry is safe (deleting an absent thread
        is a no-op DELETE).

        The earlier shape was two transactions, and that is why this is one:
        ``delete_thread`` used to open its own session and commit while this one
        was still open.  The bulk ``delete(synchronize_session=False)`` below emits
        its DELETE immediately, so this connection held a write lock while the
        checkpointer wrote on a second connection -- on SQLite that
        self-deadlocks (``database is locked``), and on any database it left a
        real skew if this transaction's commit then failed (thread gone,
        transcript intact).  The ``db.flush()`` after the attribution insert
        makes a failed insert raise before the thread is touched.

        **Who cleared is recorded** as one ``usage_events`` row
        (``EVENT_CONTEXT_CLEARED``, ``username=cleared_by``, the session's internal
        id) written in the same transaction, so the row exists if and only if the
        clear committed.  ``cleared_by`` is required: a falsy value is refused
        before anything changes.

        No hidden agent state can survive: every non-architect agent is built
        fresh per invocation and the monolith's history is hydrated from these
        rows.

        Args:
            session_id: The session to clear.  A contributor session clears its
                own transcript; the owner's marker (and so the deck's mode) is
                untouched, because a contributor's rows are its own.
            cleared_by: Username of the caller doing the clear; recorded in
                ``usage_events`` and the log line.  Required and non-empty.

        Returns:
            ``{"status": "cleared", "session_id": ..., "deleted_messages": N,
            "preserved_message_id": id-or-None}``

        Raises:
            ValueError: ``cleared_by`` is empty or None (nothing is changed).
            SessionNotFoundError: session_id does not exist.
            ArcReviewInFlightError: the deck's arc review holds a live claim and
                is running a graph turn on this thread (nothing is changed); see
                :func:`_refuse_during_an_arc_review`.
        """
        if not cleared_by:
            raise ValueError("clear_context requires cleared_by: who cleared must be recorded")

        from src.core.database import get_db_session
        from src.database.models.session import SessionMessage
        from src.database.models.usage_event import EVENT_CONTEXT_CLEARED, UsageEvent

        session_manager = get_session_manager()
        with get_db_session() as db:
            session = session_manager._get_session_or_raise(db, session_id)
            # Before anything changes: an arc review in flight would write the
            # thread back after the delete below.
            _refuse_during_an_arc_review(db, session)

            marker = earliest_user_message(db, session.id)
            marker_id = marker.id if marker is not None else None

            doomed = db.query(SessionMessage).filter(
                SessionMessage.session_id == session.id
            )
            if marker_id is not None:
                doomed = doomed.filter(SessionMessage.id != marker_id)
            deleted_messages = doomed.delete(synchronize_session=False)
            if marker is not None:
                marker.message_type = ENGINE_MODE_MARKER_MESSAGE_TYPE

            db.add(
                UsageEvent(
                    username=cleared_by,
                    event_type=EVENT_CONTEXT_CLEARED,
                    session_id=session.id,
                )
            )
            # A failed insert raises here, before the thread is touched.
            db.flush()

            # On THIS session, so it commits or rolls back with the rest — see
            # the docstring.
            from src.core.checkpointer import get_checkpointer

            get_checkpointer().delete_thread(session_id, session=db)

        logger.info(
            "Cleared session context",
            extra={
                "session_id": session_id,
                "cleared_by": cleared_by,
                "deleted_messages": deleted_messages,
                "preserved_message_id": marker_id,
            },
        )

        return {
            "status": "cleared",
            "session_id": session_id,
            "deleted_messages": deleted_messages,
            "preserved_message_id": marker_id,
        }

    def delete_message(
        self, session_id: str, message_id: int, *, deleted_by: str
    ) -> Dict[str, Any]:
        """Delete one turn of this session's conversation: a user message and its replies.

        The turn is ``message_id`` (a user row of THIS session) and every later
        row up to the next ``role='user'`` row (``turn_message_ids``): replies,
        notices, reasoning and tool rows, whatever their type or request id.
        Deleting a prompt but keeping its reply would leave the architect an
        orphan reply in ``conversation``; the turn goes whole.

        **The session's earliest user row is never deleted** (#323): it keeps
        the deck started and its title stable (the mode is the ``deck_mode``
        column).  When the turn starts there, that row is re-typed
        ``ENGINE_MODE_MARKER_MESSAGE_TYPE`` (hidden from every transcript read)
        and the rest of its turn is deleted; ``hidden_message_id`` says so.

        **The graph thread is deleted.**  The checkpointer keeps every
        checkpoint of every turn, and each stores that turn's user message
        (``__start__``, ``architect_message``) and the architect's reply
        (``architect_message``).  Nothing replays them, but a deletion the
        checkpoint still holds is not a deletion.  The next turn starts a new
        thread and builds its payload from the database.

        **The deck is not rolled back**: slides, the Spec, save points and the
        Conversation Pin are untouched.

        **One transaction**, as in :meth:`clear_context`: the row delete, the
        re-type, the ``usage_events`` row and ``delete_thread(session=db)``
        commit or roll back together.

        Args:
            session_id: The session whose conversation to edit.  A contributor
                session edits only its own rows.
            message_id: The user message that starts the turn.
            deleted_by: Username of the caller; recorded in ``usage_events`` and
                the log line.  Required and non-empty.

        Returns:
            ``{"status": "deleted", "session_id", "message_id",
            "deleted_messages": N, "hidden_message_id": id-or-None}``

        Raises:
            ValueError: ``deleted_by`` is empty or None (nothing is changed).
            SessionNotFoundError: session_id does not exist.
            MessageNotFoundError: ``message_id`` is not a visible user message
                of this session (nothing is changed).
            ArcReviewInFlightError: the deck's arc review is running a graph
                turn on this thread (nothing is changed); see
                :func:`_refuse_during_an_arc_review`.
        """
        if not deleted_by:
            raise ValueError(
                "delete_message requires deleted_by: who deleted must be recorded"
            )

        from src.core.database import get_db_session
        from src.database.models.session import SessionMessage
        from src.database.models.usage_event import EVENT_MESSAGE_DELETED, UsageEvent

        session_manager = get_session_manager()
        with get_db_session() as db:
            session = session_manager._get_session_or_raise(db, session_id)
            # Before anything changes: an arc review in flight would write the
            # thread back after the delete below, as for a clear.
            _refuse_during_an_arc_review(db, session)

            # Columns only, in transcript order: grouping needs no content, and a
            # tool_result row's content can be large.
            rows = (
                db.query(
                    SessionMessage.id, SessionMessage.role, SessionMessage.message_type
                )
                .filter(SessionMessage.session_id == session.id)
                .order_by(SessionMessage.created_at.asc(), SessionMessage.id.asc())
                .all()
            )
            turn = turn_message_ids(rows, message_id)
            if not turn:
                raise MessageNotFoundError(message_id)

            doomed = list(turn)
            hidden_message_id = None
            earliest = earliest_user_message(db, session.id)
            if earliest is not None and earliest.id == message_id:
                # Never delete the engine-mode row: hide it, as a clear does.
                earliest.message_type = ENGINE_MODE_MARKER_MESSAGE_TYPE
                hidden_message_id = earliest.id
                doomed = turn[1:]

            deleted_messages = 0
            if doomed:
                deleted_messages = (
                    db.query(SessionMessage)
                    .filter(
                        SessionMessage.session_id == session.id,
                        SessionMessage.id.in_(doomed),
                    )
                    .delete(synchronize_session=False)
                )

            db.add(
                UsageEvent(
                    username=deleted_by,
                    event_type=EVENT_MESSAGE_DELETED,
                    session_id=session.id,
                )
            )
            # A failed insert or re-type raises here, before the thread is touched.
            db.flush()

            from src.core.checkpointer import get_checkpointer

            get_checkpointer().delete_thread(session_id, session=db)

        logger.info(
            "Deleted a conversation turn",
            extra={
                "session_id": session_id,
                "message_id": message_id,
                "deleted_by": deleted_by,
                "deleted_messages": deleted_messages,
                "hidden_message_id": hidden_message_id,
            },
        )
        return {
            "status": "deleted",
            "session_id": session_id,
            "message_id": message_id,
            "deleted_messages": deleted_messages,
            "hidden_message_id": hidden_message_id,
        }

    def _ensure_user_experiment(
        self, session_id: str, username: str
    ) -> tuple[Optional[str], Optional[str]]:
        """Ensure MLflow experiment exists for this user (one experiment per user).

        Creates an experiment if it doesn't exist, or returns the existing one.
        Experiment path:
        - Production: /Workspace/Users/{SP_CLIENT_ID}/{username}/ai-slide-generator
        - Local dev: /Workspace/Users/{username}/ai-slide-generator

        Args:
            session_id: Session identifier for logging
            username: User's email/username for path and permissions

        Returns:
            Tuple of (experiment_id, experiment_url) or (None, None) on failure
        """
        import os

        import mlflow

        from src.core.mlflow_tracing import (
            configure_tracing_environment,
            create_databricks_experiment,
            get_unity_catalog_trace_location,
        )

        # Determine experiment path based on environment
        sp_folder = get_service_principal_folder()
        
        if sp_folder:
            # Production: use service principal's folder
            experiment_path = f"{sp_folder}/{username}/ai-slide-generator"
        else:
            # Local development: use user's folder
            experiment_path = f"/Workspace/Users/{username}/ai-slide-generator"

        logger.info(
            f"ChatService: Ensuring user MLflow experiment at path: {experiment_path}",
            extra={
                "session_id": session_id,
                "username": username,
                "experiment_path": experiment_path,
                "using_sp_folder": sp_folder is not None,
            },
        )

        try:
            mlflow.set_tracking_uri("databricks")
            configure_tracing_environment()

            # Check if experiment already exists
            experiment = mlflow.get_experiment_by_name(experiment_path)
            
            if experiment:
                experiment_id = experiment.experiment_id
                logger.info(
                    f"Using existing user experiment: {experiment_id}",
                    extra={"session_id": session_id, "experiment_path": experiment_path},
                )
                if get_unity_catalog_trace_location() is not None:
                    logger.warning(
                        "TELLR_MLFLOW_UC_* is set but this experiment already existed; "
                        "UC trace_location only applies to newly created experiments. "
                        "Delete the experiment at %s and run Tellr again to bind UC traces.",
                        experiment_path,
                        extra={"session_id": session_id, "experiment_path": experiment_path},
                    )
            else:
                # Ensure parent folder exists before creating experiment
                # The folder structure is: {sp_folder}/{username}/ai-slide-generator
                # We need to create {sp_folder}/{username}/ first
                if sp_folder:
                    from src.core.databricks_client import ensure_workspace_folder
                    parent_folder = f"{sp_folder}/{username}"
                    try:
                        ensure_workspace_folder(parent_folder)
                    except Exception as e:
                        logger.warning(f"Failed to create parent folder {parent_folder}: {e}")
                        # Continue anyway - experiment creation might still work
                
                # Create new experiment for user (optional Unity Catalog trace location)
                experiment_id = create_databricks_experiment(experiment_path)
                logger.info(
                    f"Created new user experiment: {experiment_id}",
                    extra={"session_id": session_id, "experiment_path": experiment_path},
                )

                # Grant user CAN_MANAGE permission (only needed when using SP folder)
                if sp_folder:
                    self._grant_experiment_permission(experiment_id, username, session_id)

            # Construct experiment URL (ensure https:// prefix for proper linking)
            host = os.getenv("DATABRICKS_HOST", "").rstrip("/")
            if host and not host.startswith("http"):
                host = f"https://{host}"
            experiment_url = f"{host}/ml/experiments/{experiment_id}"

            return experiment_id, experiment_url

        except Exception as e:
            logger.warning(
                f"Failed to ensure user experiment, continuing without MLflow: {e}",
                extra={
                    "session_id": session_id,
                    "experiment_path": experiment_path,
                    "error": str(e),
                },
            )
            return None, None

    def _grant_experiment_permission(
        self, experiment_id: str, username: str, session_id: str
    ) -> None:
        """Grant CAN_MANAGE permission on experiment to user.

        Uses the Databricks SDK to set experiment permissions so users can
        view and manage their session's experiment data.

        Args:
            experiment_id: MLflow experiment ID
            username: User's email/username to grant permission to
            session_id: Session ID for logging context
        """
        from databricks.sdk.service.ml import (
            ExperimentAccessControlRequest,
            ExperimentPermissionLevel,
        )

        try:
            client = get_system_client()
            client.experiments.set_permissions(
                experiment_id=experiment_id,
                access_control_list=[
                    ExperimentAccessControlRequest(
                        user_name=username,
                        permission_level=ExperimentPermissionLevel.CAN_MANAGE,
                    )
                ],
            )
            logger.info(
                "Granted experiment permission",
                extra={
                    "session_id": session_id,
                    "experiment_id": experiment_id,
                    "username": username,
                    "permission": "CAN_MANAGE",
                },
            )
        except Exception as e:
            # Log warning but don't fail - user can still view via SP permissions
            logger.warning(
                f"Failed to grant experiment permission: {e}",
                extra={
                    "session_id": session_id,
                    "experiment_id": experiment_id,
                    "username": username,
                    "error": str(e),
                },
            )

    def _hydrate_chat_history(
        self, session_id: str, chat_history: ChatMessageHistory
    ) -> int:
        """Load messages from database into ChatHistory for agent context.

        This restores the conversation state when resuming a session,
        allowing the agent to maintain context across page reloads.

        Args:
            session_id: Session ID to load messages for
            chat_history: ChatMessageHistory instance to populate

        Returns:
            Number of messages hydrated
        """
        session_manager = get_session_manager()

        try:
            db_messages = session_manager.get_messages(session_id)
        except SessionNotFoundError:
            # Session doesn't exist yet (first message), no history to load
            return 0

        if not db_messages:
            return 0

        count = 0
        # Hydrate only real conversation turns. clarification IS kept — it is an
        # assistant turn the user answers; dropping it regresses "add or replace?"
        # flows. reasoning/info/tool_* are agent-internal noise and must not be
        # replayed to the LLM as turns. (Security note: after the on_llm_end guard
        # above, no *unsafe* HTML is ever persisted as llm_response.)
        HUMAN_TYPES = {"user_query", "user_input", "chat"}
        AI_TYPES = {"llm_response", "clarification"}
        for msg in db_messages:
            role = msg.get("role", "")
            content = msg.get("content", "")
            mtype = msg.get("message_type", "")
            if not content:
                continue
            if role == "user" and mtype in HUMAN_TYPES:
                chat_history.add_message(HumanMessage(content=content))
                count += 1
            elif role == "assistant" and mtype in AI_TYPES:
                chat_history.add_message(AIMessage(content=content))
                count += 1
            # Skip reasoning / info / tool_call / tool_result — agent-internal noise.

        logger.info(
            "Hydrated chat history from database",
            extra={"session_id": session_id, "message_count": count},
        )

        return count

    def _detect_add_intent(self, message: str) -> bool:
        """Detect if user wants to add a new slide (RC2 fix).
        
        This is used when no slide_context is provided to determine
        if we should append to existing deck vs replace it.
        
        Args:
            message: User's message
            
        Returns:
            True if message indicates adding/inserting a new slide
        """
        add_patterns = [
            r"\badd\b.*\bslide\b",
            r"\binsert\b.*\bslide\b",
            r"\bappend\b.*\bslide\b",
            r"\bnew\s+slide\b",
            r"\bcreate\b.*\bslide\b",
            r"\badd\b.*\bat\s+the\s+(bottom|end|top|beginning)\b",
            r"\bslide\b.*\bat\s+the\s+(bottom|end|top|beginning)\b",
            r"\badd\b.*\b(summary|conclusion|key\s*takeaway|thank\s*you)",
        ]
        
        lower_message = message.lower()
        for pattern in add_patterns:
            if re.search(pattern, lower_message):
                logger.info(
                    "Detected add slide intent in message",
                    extra={"user_message": message[:50], "matched_pattern": pattern},
                )
                return True
        return False
    
    def _detect_add_position(self, message: str) -> tuple:
        """Detect where the user wants to add the slide.
        
        Returns:
            tuple of (position_type, absolute_position)
            - ("beginning", 0) - Always insert at position 0
            - ("before", None) - Insert before selected slide
            - ("after", None) - Insert after selected slide or at end (default)
        """
        lower_message = message.lower()
        
        # Check for ABSOLUTE beginning (always position 0, ignores selection)
        beginning_patterns = [
            r"\bat\s+the\s+(top|beginning|start|first)\b",
            r"\b(top|beginning|start|first)\s+of\b",
            r"\btitle\s+slide\b.*\b(beginning|start|first)\b",
            r"\b(beginning|start|first)\b.*\btitle\s+slide\b",
        ]
        
        for pattern in beginning_patterns:
            if re.search(pattern, lower_message):
                logger.info(
                    "Detected 'beginning' position intent - absolute position 0",
                    extra={"user_message": message[:50], "matched_pattern": pattern},
                )
                return ("beginning", 0)
        
        # Check for RELATIVE "before" (before selected slide)
        before_patterns = [
            r"\bbefore\b.*\bslide\b",
            r"\bslide\b.*\bbefore\b",
            r"\bbefore\s+this\b",
        ]
        
        for pattern in before_patterns:
            if re.search(pattern, lower_message):
                logger.info(
                    "Detected 'before' position intent - relative to selection",
                    extra={"user_message": message[:50], "matched_pattern": pattern},
                )
                return ("before", None)
        
        return ("after", None)

    def _detect_generation_intent(self, message: str) -> bool:
        """Detect if user wants to generate NEW slides (replace deck).
        
        Only explicit generation requests should replace the entire deck.
        
        Returns:
            True if user wants to create new slides from scratch
        """
        generation_patterns = [
            r"\bgenerate\b.*\bslides?\b",
            r"\bcreate\b.*\b(presentation|deck)\b",
            r"\bcreate\b.*\bslides?\b",  # "create slides about X"
            r"\bmake\s+me\b.*\bslides?\b",
            r"\b\d+\s+slides?\s+(about|on|for)\b",  # "5 slides about X"
            r"\bcreate\b.*\b\d+\s+slides?\b",  # "create 3 slides"
            r"\bnew\s+(presentation|deck)\b",
            r"\bbuild\b.*\b(presentation|deck|slides)\b",
            r"\bprepare\b.*\bslides?\b",
        ]
        
        lower_message = message.lower()
        for pattern in generation_patterns:
            if re.search(pattern, lower_message):
                logger.info(
                    "Detected generation intent",
                    extra={"user_message": message[:50], "matched_pattern": pattern},
                )
                return True
        return False

    def _detect_explicit_replace_intent(self, message: str) -> bool:
        """Detect if user explicitly wants to replace the deck.
        
        Used after clarification to allow deck replacement.
        
        Returns:
            True if user explicitly confirms replacement
        """
        replace_patterns = [
            r"\breplace\b.*\b(deck|slides?|presentation)\b",
            r"\b(deck|slides?|presentation)\b.*\breplace\b",
            r"\bstart\s+fresh\b",
            r"\bstart\s+over\b",
            r"\bnew\s+deck\b",
            r"\bfrom\s+scratch\b",
            r"\byes,?\s*replace\b",
        ]
        
        lower_message = message.lower()
        for pattern in replace_patterns:
            if re.search(pattern, lower_message):
                logger.info(
                    "Detected explicit replace intent",
                    extra={"user_message": message[:50], "matched_pattern": pattern},
                )
                return True
        return False

    def _detect_edit_intent(self, message: str) -> bool:
        """Detect if user wants to edit/modify existing slides.
        
        Returns:
            True if message indicates editing existing content
        """
        edit_patterns = [
            r"\b(change|edit|modify|update|fix|adjust|replace)\b.*\bslide\b",
            r"\bslide\b.*\b(change|edit|modify|update|fix|adjust|replace)\b",
            r"\b(change|update|modify|fix|replace)\b.*(color|background|title|text|chart|font)",
            r"\bmake\s+slide\b.*\b(bigger|smaller|darker|lighter|brighter)",
            r"\b(change|update|replace)\b.*\bslide\s*\d+",
            r"\bslide\s*\d+\b.*\b(change|edit|modify|update|replace)\b",
        ]
        
        lower_message = message.lower()
        for pattern in edit_patterns:
            if re.search(pattern, lower_message):
                logger.info(
                    "Detected edit intent",
                    extra={"user_message": message[:50], "matched_pattern": pattern},
                )
                return True
        return False

    def _parse_slide_references(self, message: str) -> tuple:
        """Parse slide number references from message.
        
        Returns:
            tuple of (indices, position)
            - indices: List of 0-based slide indices, or empty list if none found
            - position: 'before', 'after', or None for direct reference
        
        Examples:
            "slide 8" → ([7], None)
            "slides 2-4" → ([1, 2, 3], None)
            "after slide 3" → ([2], "after")
            "before slide 5" → ([4], "before")
        """
        lower_message = message.lower()
        indices = []
        position = None
        
        # Check for "after slide X" pattern
        after_match = re.search(r"\bafter\s+slide\s*#?(\d+)\b", lower_message)
        if after_match:
            slide_num = int(after_match.group(1))
            return ([slide_num - 1], "after")  # Convert to 0-based
        
        # Check for "before slide X" pattern
        before_match = re.search(r"\bbefore\s+slide\s*#?(\d+)\b", lower_message)
        if before_match:
            slide_num = int(before_match.group(1))
            return ([slide_num - 1], "before")  # Convert to 0-based
        
        # Check for range "slides 2-4" or "slides 2 to 4"
        range_match = re.search(r"\bslides?\s*(\d+)\s*[-–to]+\s*(\d+)\b", lower_message)
        if range_match:
            start = int(range_match.group(1))
            end = int(range_match.group(2))
            indices = [i - 1 for i in range(start, end + 1)]  # Convert to 0-based
            return (indices, None)
        
        # Check for single "slide 8" or "slide #8"
        single_match = re.search(r"\bslide\s*#?(\d+)\b", lower_message)
        if single_match:
            slide_num = int(single_match.group(1))
            return ([slide_num - 1], None)  # Convert to 0-based
        
        # Check for ordinal "8th slide"
        ordinal_match = re.search(r"\b(\d+)(?:st|nd|rd|th)\s+slide\b", lower_message)
        if ordinal_match:
            slide_num = int(ordinal_match.group(1))
            return ([slide_num - 1], None)  # Convert to 0-based
        
        return ([], None)

    def _inject_image_context(self, message: str, image_ids: List[str]) -> str:
        """Append image metadata to user message so the agent knows about attached images.

        ``image_ids`` are opaque image tokens (SDR-4437 F-TM-7), not int PKs.
        """
        from src.core.database import get_db_session
        from src.services import image_service

        image_descriptions = []
        with get_db_session() as db:
            for img_token in image_ids:
                try:
                    img = db.query(image_service.ImageAsset).filter(
                        image_service.ImageAsset.token == img_token,
                        image_service.ImageAsset.is_active == True,
                    ).first()
                    if img and {"ai_generated", "chat"} <= set(img.tags or []):
                        # Made by the architect's generate_image tool: its description is
                        # the model's own prompt and its filename is built from it, so
                        # neither goes into the user's message (the card's "Use this"
                        # attaches these images).
                        image_descriptions.append(
                            f"- Image ID {img.token}: an image generated earlier in this "
                            f'chat. Use: <img src="{{{{image:{img.token}}}}}" '
                            'alt="Generated image" />'
                        )
                    elif img:
                        image_descriptions.append(
                            f'- Image ID {img.token}: "{img.original_filename}" '
                            f'({img.description or "no description"}). '
                            f'Use: <img src="{{{{image:{img.token}}}}}" alt="{img.description or img.original_filename}" />'
                        )
                except Exception as e:
                    logger.warning(f"Failed to load image {img_token} for context injection: {e}")

        if not image_descriptions:
            return message

        context = "\n\n[Attached images]\n" + "\n".join(image_descriptions)
        return message + context

    def _resolve_pinned_template_token_css(self, session_id: str) -> Optional[str]:
        """Token stylesheet of the session's pinned template, or ``None``.

        Mirrors ``agent_factory._get_prompt_content``'s resolution: the
        session's agent_config names the design system + template pin, the
        active DesignSystem row owns the template. Any miss (no pin, inactive
        system, stale template id) resolves to ``None`` — the guarantee only
        applies where a pin actually supplied a token stylesheet.
        """
        session_manager = get_session_manager()
        session = session_manager.get_session(session_id)
        config = resolve_agent_config(session.get("agent_config"))
        if config.design_system_id is None or config.template_id is None:
            return None

        from src.core.database import get_db_session
        from src.database.models import DesignSystem
        from src.services.design_system_templates import get_template_for_generation

        with get_db_session() as db:
            design_system = (
                db.query(DesignSystem)
                .filter_by(id=config.design_system_id, is_active=True)
                .first()
            )
            if design_system is None:
                return None
            template = get_template_for_generation(design_system, config.template_id)
            if template is None:
                return None
            return (getattr(template, "token_css", None) or "").strip() or None

    def _ensure_pinned_template_token_css(self, session_id: str, deck: SlideDeck) -> bool:
        """Deterministic WB-1 backstop, applied right before every deck save.

        The pinned-template prompt block ASKS the model to carry the TOKEN
        STYLESHEET into the deck CSS; the live battery proved it can refuse
        (57 var() references, zero definitions — washout in preview and both
        PPTX paths). When the session pins a template and the deck CSS lost
        the template's token definitions, they are re-emitted into
        ``deck.css`` (see ``ensure_deck_token_css``). Returns True when the
        deck changed so callers can rebuild derived representations. Never
        raises — a failed guarantee must not block saving the deck.
        """
        try:
            token_css = self._resolve_pinned_template_token_css(session_id)
            if not token_css:
                return False

            from src.services.design_system_templates import ensure_deck_token_css

            ensured = ensure_deck_token_css(deck.css, token_css)
            if ensured == (deck.css or ""):
                return False
            deck.css = ensured
            logger.info(
                "Re-emitted pinned template token stylesheet into deck CSS "
                "(model omitted its definitions)",
                extra={"session_id": session_id},
            )
            return True
        except Exception:
            logger.exception(
                "Token-css guarantee failed; saving deck unchanged",
                extra={"session_id": session_id},
            )
            return False

    def _deck_versions(self) -> Dict[str, int]:
        """Return the cached-deck version map, creating it if needed.

        Lazy creation keeps instances built without __init__ (test harnesses
        use ChatService.__new__) working. Callers must hold _cache_lock.
        """
        try:
            return self._deck_cache_versions
        except AttributeError:
            self._deck_cache_versions = {}
            return self._deck_cache_versions

    def _record_deck_version(self, session_id: str, save_result: Optional[Dict[str, Any]]) -> None:
        """Remember which DB version the cached deck now corresponds to.

        Call after save_slide_deck so the next _get_or_load_deck cache hit
        validates cleanly instead of reloading from the database.
        """
        version = (save_result or {}).get("version")
        with self._cache_lock:
            if version is not None:
                self._deck_versions()[session_id] = version
            else:
                self._deck_versions().pop(session_id, None)

    def _get_or_load_deck(self, session_id: str) -> Optional[SlideDeck]:
        """Get deck from cache or load from database.

        Thread-safe access to deck cache using _cache_lock.

        The cache is per-process while prod runs multiple uvicorn workers
        sharing one database, so a cached deck is only served if its recorded
        version matches the current DB version; otherwise it is reloaded.

        Uses deck_dict (slides array with individual scripts) when available,
        falling back to from_html_string for legacy data.
        """
        # Check cache first (with lock)
        with self._cache_lock:
            cached_deck = self._deck_cache.get(session_id)
            cached_version = self._deck_versions().get(session_id)

        if cached_deck is not None:
            db_version = self._get_deck_version(session_id)
            if db_version is None and self._deck_row_confirmed_absent(session_id):
                # Another process deleted the deck row (a first-generation
                # rollback): the cached deck no longer exists anywhere.
                logger.info(
                    "Deck row gone, dropping cached deck",
                    extra={"session_id": session_id, "cached_version": cached_version},
                )
                with self._cache_lock:
                    self._deck_cache.pop(session_id, None)
                    self._deck_versions().pop(session_id, None)
                return None
            if db_version is None or cached_version == db_version:
                return cached_deck
            logger.info(
                "Deck cache stale, reloading from database",
                extra={
                    "session_id": session_id,
                    "cached_version": cached_version,
                    "db_version": db_version,
                },
            )
            with self._cache_lock:
                self._deck_cache.pop(session_id, None)
                self._deck_versions().pop(session_id, None)

        # Try to load from database (outside lock to avoid blocking)
        session_manager = get_session_manager()
        deck_data = session_manager.get_slide_deck(session_id)

        if not deck_data:
            return None
            
        try:
            # Prefer reconstructing from slides array (preserves individual scripts)
            if deck_data.get("slides"):
                deck = self._reconstruct_deck_from_dict(deck_data)
                logger.info(
                    "Loaded deck from database using slides array",
                    extra={
                        "session_id": session_id,
                        "slide_count": len(deck.slides),
                        "slides_with_scripts": sum(1 for s in deck.slides if s.scripts),
                    },
                )
            elif deck_data.get("html_content"):
                # Fallback: parse from raw HTML (may lose scripts due to IIFE parsing)
                deck = SlideDeck.from_html_string(deck_data["html_content"])
                logger.warning(
                    "Loaded deck from database using HTML fallback (scripts may be lost)",
                    extra={"session_id": session_id},
                )
            else:
                return None
                
            # Store in cache (with lock)
            with self._cache_lock:
                self._deck_cache[session_id] = deck
                if deck_data.get("version") is not None:
                    self._deck_versions()[session_id] = deck_data["version"]
                else:
                    self._deck_versions().pop(session_id, None)
            return deck
        except Exception as e:
            logger.warning(f"Failed to load deck from database: {e}")

        return None

    def _get_deck_version(self, session_id: str) -> Optional[int]:
        """Read the current deck version from the database.

        Used on every deck-cache hit (multi-worker cache validation) and
        before LLM calls (optimistic locking), so it must stay cheap: a
        single-column indexed lookup, never a full deck fetch.

        Returns:
            Current deck version number, or None if no deck exists.
        """
        session_manager = get_session_manager()
        try:
            return session_manager.get_slide_deck_version(session_id)
        except Exception:
            return None

    def _deck_row_confirmed_absent(self, session_id: str) -> bool:
        """True only when the database confirms the session has no deck row.

        Asked only after :meth:`_get_deck_version` returned None, which also
        covers a read error.  Any error here, or any answer other than a plain
        ``False``, is "not confirmed", so the cached deck is served as before.
        """
        try:
            return get_session_manager().slide_deck_exists(session_id) is False
        except Exception:
            logger.warning(
                "Could not confirm whether the deck row exists; serving the cached deck",
                extra={"session_id": session_id},
                exc_info=True,
            )
            return False

    @staticmethod
    def _reindex_slide_ids(deck: "SlideDeck") -> None:
        """Ensure every slide has a UNIQUE slide_id, without taking one away.

        Must be called after ANY operation that changes the slide list
        (add, delete, reorder, duplicate, replace).

        UNIQUENESS IS THE INVARIANT.  SEQUENTIALITY WAS INCIDENTAL DAMAGE.
        -----------------------------------------------------------------
        This used to assign ``f"slide_{idx}"`` to every slide unconditionally, and
        that one line defeated ``slide_id`` as identity everywhere downstream:

        * ``session_manager._attribute_slide_records`` resolves which verdict and
          which spec fragment belong to each slide by ``slide_id`` FIRST, documented
          as "durable per-slide identity".  With positional ids on both sides of the
          comparison, matching by identity WAS matching by position, so pass 3's
          "unclaimed" guard — the whole of the F1/F2 fix — never ran and a reorder
          handed slide A's verdict to slide B.  Measured end to end through
          ``PUT /api/slides/reorder``: the HTML moved and the verdicts did not.
        * ``SlideViewer.tsx`` keys its verification Map AND its per-slide staleness
          Set on ``slide_id`` precisely "so deck mutations (delete, reorder) cannot
          shift the index → result mapping"; ``AppLayout.tsx`` matches slides across
          deck versions with ``findIndex(s => s.slide_id === ...)``.  Rewriting the
          ids reshuffled the frontend's own state too.

        Nothing in ``src/`` or ``frontend/src`` parses an index out of a slide_id, so
        the positional FORM was never load-bearing.  What is load-bearing is
        uniqueness — this function's original stated purpose (no duplicate React
        keys), plus ``ThumbnailRibbon.tsx``'s use of the id as the dnd-kit sortable
        item id, where a collision breaks drag-and-drop outright.

        So: preserve an id a slide already has, and mint a fresh uuid4 ONLY where one
        is missing, blank, or already taken by an earlier slide in this deck.  Ids
        that merely LOOK positional (``SlideDeck.from_html_string`` assigns
        ``slide_<idx>`` to freshly parsed slides) are left alone — they are unique,
        and once they stop being rewritten they bind to their slide and become real
        identities.
        """
        seen: set = set()
        for slide in deck.slides:
            slide_id = (slide.slide_id or "").strip()
            if not slide_id or slide_id in seen:
                # Missing, blank, or a collision (a clone carries its source's id):
                # this slide needs an identity of its own.
                slide_id = str(uuid.uuid4())
            slide.slide_id = slide_id
            seen.add(slide_id)

    def _invalidate_deck_cache(self, session_id: str) -> None:
        """Remove the cached deck for a session so the next read hits the DB."""
        with self._cache_lock:
            self._deck_cache.pop(session_id, None)
            self._deck_versions().pop(session_id, None)

    def _replace_slide_htmls_from_cache(self, session_id: str, slide_context: Dict[str, Any]) -> Dict[str, Any]:
        """Replace frontend-supplied slide_htmls with backend cache versions.

        The frontend has base64-substituted HTML (needed for rendering). The backend
        cache has {{image:ID}} placeholders (lightweight). We use the cache versions
        for the LLM prompt to avoid sending megabytes of base64 to the model.
        """
        indices = slide_context.get("indices", [])
        if not indices:
            return slide_context

        deck = self._get_or_load_deck(session_id)
        if not deck:
            return slide_context

        cache_htmls = []
        for i in indices:
            if 0 <= i < len(deck.slides):
                cache_htmls.append(deck.slides[i].html)
            else:
                # Index out of range — keep frontend HTML as fallback
                frontend_htmls = slide_context.get("slide_htmls", [])
                idx_in_list = indices.index(i)
                if idx_in_list < len(frontend_htmls):
                    cache_htmls.append(frontend_htmls[idx_in_list])

        if cache_htmls:
            slide_context = {**slide_context, "slide_htmls": cache_htmls}

        return slide_context

    def _reconstruct_deck_from_dict(self, deck_data: Dict[str, Any]) -> SlideDeck:
        """Reconstruct SlideDeck from stored dict (preserves individual slide scripts).

        Args:
            deck_data: Dictionary from get_slide_deck with slides array

        Returns:
            Reconstructed SlideDeck with proper per-slide scripts and metadata
        """
        return SlideDeck.from_dict(deck_data)

    def reload_deck_from_database(self, session_id: str) -> Optional[SlideDeck]:
        """Force reload deck from database (clears cache first).

        Used after restoring a version to ensure cache is updated.

        Args:
            session_id: Session to reload deck for

        Returns:
            Reloaded SlideDeck or None if not found
        """
        # Clear cache for this session
        with self._cache_lock:
            if session_id in self._deck_cache:
                del self._deck_cache[session_id]

        # Reload from database
        return self._get_or_load_deck(session_id)

    def create_save_point(
        self,
        session_id: str,
        description: str,
        deck: Optional[SlideDeck] = None,
        *,
        request_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Create a save point for the current deck state.

        Args:
            session_id: Session to create save point for
            description: Auto-generated description of the change
            deck: Optional deck to save (uses cached deck if not provided)
            request_id: The graph turn this save point belongs to; it is refused
                (``TurnFencedError``) once that turn is no longer live.

        Returns:
            Version info dictionary
        """
        if deck is None:
            deck = self._get_or_load_deck(session_id)

        if not deck:
            raise ValueError("No slide deck available to save")

        session_manager = get_session_manager()

        # Get current verification map
        verification_map = session_manager.get_verification_map(session_id)

        # Create the version
        version_info = session_manager.create_version(
            session_id=session_id,
            description=description,
            deck_dict=deck.to_dict(),
            verification_map=verification_map,
            request_id=request_id,
        )

        logger.info(
            "Created save point",
            extra={
                "session_id": session_id,
                "version_number": version_info.get("version_number"),
                "description": description,
            },
        )

        return version_info

    def fold_into_latest_save_point(
        self,
        session_id: str,
        deck: SlideDeck,
        *,
        slide_number: int,
    ) -> Dict[str, Any]:
        """Fold a hand edit into the session's latest save point, in place.

        Overwrites the latest save point's deck and verification map. When the
        session has no save point yet, creates one described
        ``Hand edits on slide {slide_number}`` (1-based). Never raises.

        Returns:
            Version info dictionary (empty if the fold failed).
        """
        try:
            session_manager = get_session_manager()
            version_number = session_manager.update_latest_version(
                session_id=session_id,
                deck_dict=deck.to_dict(),
                verification_map=session_manager.get_verification_map(session_id),
            )
            if version_number is None:
                return self.create_save_point(
                    session_id=session_id,
                    description=f"Hand edits on slide {slide_number}",
                    deck=deck,
                )
            return {"version_number": version_number}
        except Exception as e:
            logger.warning(f"Failed to fold hand edit into save point: {e}")
            return {}

    def _apply_slide_replacements(
        self,
        replacement_info: Dict[str, Any],
        session_id: str,
    ) -> Dict[str, Any]:
        """
        Apply slide replacements to the session's slide deck.

        Handles variable-length replacements by removing the original block
        and inserting the new Slide objects at the same start index.
        
        For add operations (RC2), new slides are appended without removing originals.
        
        Scripts are attached directly to Slide objects, so when a slide
        is removed its scripts go with it automatically.

        Args:
            replacement_info: Information about the replacement operation
                - replacement_slides: List of Slide objects (with scripts attached)
                - replacement_css: Optional CSS to merge
                - start_index, original_count: Position info
                - is_add_operation: (RC2) Whether this is an add operation
            session_id: Session ID
        """
        current_deck = self._get_or_load_deck(session_id)

        if current_deck is None:
            raise ValueError("No current deck to apply replacements to")

        start_idx = replacement_info["start_index"]
        original_count = replacement_info["original_count"]
        replacement_slides: List[Slide] = replacement_info["replacement_slides"]
        is_add_operation = replacement_info.get("is_add_operation", False)

        # Resolve current user for authorship stamping
        try:
            _user = get_current_username()
        except Exception:
            _user = None

        # RC2: For add operations, insert at appropriate position
        if is_add_operation:
            # Get position intent from replacement_info
            # Format: (position_type, absolute_position) or legacy string
            add_position_info = replacement_info.get("add_position", ("after", None))

            # Handle legacy string format for backward compatibility
            if isinstance(add_position_info, str):
                add_position_info = (add_position_info, None)

            position_type, absolute_position = add_position_info

            # STATE MISMATCH DETECTION: Check if frontend selection is valid for backend deck
            # This can happen if a previous save failed and frontend/backend are out of sync
            state_mismatch = start_idx >= len(current_deck.slides)
            if state_mismatch and start_idx >= 0:
                logger.warning(
                    "DECK STATE MISMATCH: Frontend selected index exceeds backend deck size",
                    extra={
                        "session_id": session_id,
                        "frontend_selected_index": start_idx,
                        "backend_slide_count": len(current_deck.slides),
                        "position_type": position_type,
                        "recommendation": "Frontend and backend decks may be out of sync. "
                                          "User should refresh to resync state.",
                    },
                )

            if position_type == "beginning":
                # ABSOLUTE position 0 (ignores selection)
                insert_position = 0
            elif position_type == "before":
                # Insert BEFORE selected slide, or at beginning if no selection/invalid index
                if start_idx >= 0 and start_idx < len(current_deck.slides):
                    insert_position = start_idx
                else:
                    # Fallback: insert at beginning, but log this as unexpected
                    insert_position = 0
                    if start_idx > 0:  # User had selected a slide but it's out of range
                        logger.warning(
                            "Add 'before' fallback to position 0 due to invalid start_index",
                            extra={
                                "session_id": session_id,
                                "start_idx": start_idx,
                                "deck_size": len(current_deck.slides),
                            },
                        )
            else:
                # Insert AFTER selected slide, or at end if no selection/invalid index
                if start_idx >= 0 and start_idx < len(current_deck.slides):
                    insert_position = start_idx + max(original_count, 1)
                else:
                    # Fallback: insert at end, but log this as unexpected
                    insert_position = len(current_deck.slides)
                    if start_idx > 0:  # User had selected a slide but it's out of range
                        logger.warning(
                            "Add 'after' fallback to end of deck due to invalid start_index",
                            extra={
                                "session_id": session_id,
                                "start_idx": start_idx,
                                "deck_size": len(current_deck.slides),
                            },
                        )
            
            logger.info(
                "Add operation detected - inserting slides",
                extra={
                    "session_id": session_id,
                    "current_slide_count": len(current_deck.slides),
                    "new_slides_count": len(replacement_slides),
                    "insert_position": insert_position,
                    "position_type": position_type,
                    "selected_start_idx": start_idx,
                    "original_count": original_count,
                },
            )
            
            # Insert new slides at the calculated position
            for idx, slide in enumerate(replacement_slides):
                # A NEW slide gets no id here (see _reindex_slide_ids):
                # a positional id can impersonate an existing slide.
                slide.slide_id = None
                if _user:
                    slide.stamp_created(_user)
                current_deck.insert_slide(slide, insert_position + idx)
                logger.info(
                    "Inserted new slide (add operation)",
                    extra={"slide_index": insert_position + idx, "session_id": session_id},
                )
            
            self._reindex_slide_ids(current_deck)
            
            # Merge CSS if provided
            new_css = replacement_info.get("replacement_css", "")
            if new_css:
                current_deck.css = current_deck.css + "\n" + new_css
            
            # Update cache and return
            with self._cache_lock:
                self._deck_cache[session_id] = current_deck
            
            logger.info(
                "Add operation completed successfully",
                extra={
                    "session_id": session_id,
                    "final_slide_count": len(current_deck.slides),
                },
            )
            
            return current_deck.to_dict()

        # Standard replacement logic (non-add operations)
        # Validate replacement range
        if start_idx < 0 or start_idx >= len(current_deck.slides):
            raise ValueError(f"Start index {start_idx} out of range")
        if start_idx + original_count > len(current_deck.slides):
            raise ValueError("Replacement range exceeds deck size")

        # Capture original authorship before removal so replacements inherit it
        original_authors = []
        # The identities being replaced, captured index-wise alongside the authors and
        # for the same reason: a REPLACEMENT of slide N is an edit of slide N, so it
        # must carry slide N's identity forward.  Losing it orphans that slide's
        # verdict, its spec fragment and the frontend's per-slide staleness flag —
        # which is the whole point of the id being durable.
        original_slide_ids = []
        for i in range(original_count):
            orig = current_deck.slides[start_idx + i]
            original_authors.append({
                "created_by": orig.created_by,
                "created_at": orig.created_at,
                "speaker_notes": orig.speaker_notes,
                "speaker_notes_source": orig.speaker_notes_source,
                "talk_track": orig.talk_track,
                "talk_track_source": orig.talk_track_source,
            })
            original_slide_ids.append(orig.slide_id)

        # Preserve scripts from original slides before removal
        # Map canvas IDs to their scripts for later re-attachment
        canvas_id_to_script: Dict[str, str] = {}
        for i in range(original_count):
            original_slide = current_deck.slides[start_idx + i]
            if original_slide.scripts:
                # Extract canvas IDs from original slide HTML
                original_canvas_ids = extract_canvas_ids_from_html(original_slide.html)
                # Split scripts by canvas and map to canvas IDs
                script_segments = split_script_by_canvas(original_slide.scripts)
                for segment_text, segment_canvas_ids in script_segments:
                    for canvas_id in segment_canvas_ids:
                        if canvas_id in original_canvas_ids:
                            # Store script for this canvas ID
                            if canvas_id not in canvas_id_to_script:
                                canvas_id_to_script[canvas_id] = ""
                            canvas_id_to_script[canvas_id] += segment_text.strip() + "\n"

        # Remove original slides (scripts go with them automatically)
        for _ in range(original_count):
            current_deck.remove_slide(start_idx)

        logger.info(
            "Removed slides for replacement",
            extra={"count": original_count, "start_index": start_idx},
        )

        # Insert replacement slides and preserve scripts if canvas IDs match
        for idx, slide in enumerate(replacement_slides):
            # Update slide_id to reflect new position
            # Carry the replaced slide's identity forward; a replacement beyond the
            # originals is a genuinely new slide, so it gets no id here and
            # _reindex_slide_ids mints a unique one below.  NEVER a positional id:
            # that can collide with a real slide and, winning the collision by being
            # earlier in the list, steal its verdict and spec fragment.
            slide.slide_id = (
                original_slide_ids[idx] if idx < len(original_slide_ids) else None
            )

            # Preserve original creator, stamp current user as modifier
            if idx < len(original_authors):
                slide.created_by = original_authors[idx]["created_by"]
                slide.created_at = original_authors[idx]["created_at"]
                _carry_presenter_text(slide, original_authors[idx])
            if _user:
                slide.stamp_modified(_user)
                if not slide.created_by:
                    slide.stamp_created(_user)
            
            # Extract canvas IDs from replacement slide HTML
            replacement_canvas_ids = extract_canvas_ids_from_html(slide.html)
            
            # Extract canvas IDs that replacement scripts reference
            replacement_script_canvas_ids = set()
            if slide.scripts:
                script_segments = split_script_by_canvas(slide.scripts)
                for _, segment_canvas_ids in script_segments:
                    replacement_script_canvas_ids.update(segment_canvas_ids)
            
            # Preserve original scripts for canvas IDs that exist in replacement but aren't in replacement scripts
            # RC15: Handle RC4 dedup suffix - try exact match first, then base ID fallback
            preserved_count = 0
            for canvas_id in replacement_canvas_ids:
                if canvas_id in replacement_script_canvas_ids:
                    # Script already provided for this canvas - skip preservation
                    continue
                
                script_to_preserve = None
                matched_id = None
                old_canvas_id = None  # Track the old ID for script update
                
                # 1. Try exact match first (normal case)
                if canvas_id in canvas_id_to_script:
                    script_to_preserve = canvas_id_to_script[canvas_id]
                    matched_id = canvas_id
                else:
                    # 2. Fallback: try without RC4 dedup suffix (optimize case)
                    # RC4 adds suffix like _a1b2c3 (6 hex chars)
                    base_id = re.sub(r'_[a-f0-9]{6}$', '', canvas_id)
                    if base_id != canvas_id and base_id in canvas_id_to_script:
                        script_to_preserve = canvas_id_to_script[base_id]
                        matched_id = f"{base_id} (base of {canvas_id})"
                        old_canvas_id = base_id  # Need to update script references
                
                if script_to_preserve:
                    # RC15: Update canvas ID references in script if they changed
                    if old_canvas_id and old_canvas_id != canvas_id:
                        # Update getElementById calls
                        script_to_preserve = re.sub(
                            rf"getElementById\s*\(\s*['\"]({re.escape(old_canvas_id)})['\"]\s*\)",
                            f"getElementById('{canvas_id}')",
                            script_to_preserve,
                        )
                        # Update querySelector calls
                        script_to_preserve = re.sub(
                            rf"querySelector\s*\(\s*['\"]#({re.escape(old_canvas_id)})['\"]\s*\)",
                            f"querySelector('#{canvas_id}')",
                            script_to_preserve,
                        )
                        logger.info(
                            "Updated canvas ID references in preserved script",
                            extra={"old_id": old_canvas_id, "new_id": canvas_id},
                        )
                    
                    if not slide.scripts:
                        slide.scripts = ""
                    slide.scripts += script_to_preserve
                    preserved_count += 1
                    logger.info(
                        "Preserved script for canvas",
                        extra={"canvas_id": matched_id, "slide_index": start_idx + idx},
                    )
            
            if preserved_count > 0:
                logger.info(
                    "Preserved scripts for replacement slide",
                    extra={
                        "slide_index": start_idx + idx,
                        "preserved_count": preserved_count,
                    },
                )
            
            current_deck.insert_slide(slide, start_idx + idx)

        # Re-index ALL slide IDs after replacement (prevents duplicate React keys)
        self._reindex_slide_ids(current_deck)

        logger.info(
            "Inserted replacement slides",
            extra={
                "replacement_count": len(replacement_slides),
                "net_change": len(replacement_slides) - original_count,
                "start_index": start_idx,
            },
        )

        # Merge replacement CSS into deck
        replacement_css = replacement_info.get("replacement_css", "")
        if replacement_css:
            current_deck.update_css(replacement_css)
            logger.info(
                "Merged replacement CSS",
                extra={"css_length": len(replacement_css)},
            )

        # Update cache (thread-safe)
        with self._cache_lock:
            self._deck_cache[session_id] = current_deck

        return current_deck.to_dict()

    def get_slides(self, session_id: str) -> Optional[Dict[str, Any]]:
        """Get slide deck for a session with verification merged.

        Uses session_manager.get_slide_deck() to ensure:
        - Verification is merged from verification_map by content hash
        - content_hash is added to each slide for frontend auto-verify

        Args:
            session_id: Session ID

        Returns:
            Slide deck dictionary with content_hash and verification, or None
        """
        from src.api.services.session_manager import get_session_manager
        
        session_manager = get_session_manager()
        try:
            # Use session_manager to get deck with verification merged
            deck_dict = session_manager.get_slide_deck(session_id)
            if deck_dict and deck_dict.get("slides"):
                deck_dict, _ = self._substitute_images_for_response(
                    deck_dict, session_id=session_id
                )
                return deck_dict
        except Exception as e:
            logger.warning(f"Failed to load deck from session_manager: {e}")

        # Fallback to internal cache (without verification/content_hash)
        deck = self._get_or_load_deck(session_id)
        if not deck:
            return None
        deck_dict = deck.to_dict()
        # Include version from DB even in fallback path (needed for frontend version gating)
        try:
            sm = get_session_manager()
            db_deck = sm.get_slide_deck(session_id)
            if db_deck and "version" in db_deck:
                deck_dict["version"] = db_deck["version"]
        except Exception:
            deck_dict.setdefault("version", 0)
        deck_dict, _ = self._substitute_images_for_response(deck_dict, session_id=session_id)
        return deck_dict

    def reorder_slides(self, session_id: str, new_order: List[int], *, expected_version: Optional[int] = None) -> Dict[str, Any]:
        """Reorder slides based on new index order.

        Args:
            session_id: Session ID
            new_order: List of indices in new order (e.g. [2, 0, 1])

        Returns:
            Updated slide deck

        Raises:
            ValueError: If no slide deck exists or invalid reorder
        """
        current_deck = self._get_or_load_deck(session_id)
        if not current_deck:
            raise ValueError("No slide deck available")

        # Validate indices with detailed logging
        expected_indices = set(range(len(current_deck.slides)))
        received_indices = set(new_order)
        
        if len(new_order) != len(current_deck.slides):
            logger.warning(
                "Reorder validation failed: wrong count",
                extra={
                    "session_id": session_id,
                    "deck_slide_count": len(current_deck.slides),
                    "new_order_count": len(new_order),
                    "new_order": new_order,
                },
            )
            raise ValueError(f"Invalid reorder: wrong number of indices (got {len(new_order)}, expected {len(current_deck.slides)})")

        if received_indices != expected_indices:
            logger.warning(
                "Reorder validation failed: invalid indices",
                extra={
                    "session_id": session_id,
                    "deck_slide_count": len(current_deck.slides),
                    "expected_indices": list(expected_indices),
                    "received_indices": list(received_indices),
                    "missing": list(expected_indices - received_indices),
                    "extra": list(received_indices - expected_indices),
                },
            )
            raise ValueError(f"Invalid reorder: invalid indices (missing: {expected_indices - received_indices}, extra: {received_indices - expected_indices})")

        # Reorder slides
        new_slides = [current_deck.slides[i] for i in new_order]
        current_deck.slides = new_slides

        self._reindex_slide_ids(current_deck)

        # Persist to database
        deck_dict = current_deck.to_dict()
        session_manager = get_session_manager()
        save_result = session_manager.save_slide_deck(
            session_id=session_id,
            title=current_deck.title,
            html_content=current_deck.knit(),
            scripts_content=current_deck.scripts,
            slide_count=len(current_deck.slides),
            deck_dict=deck_dict,
            expected_version=expected_version,
            mutation=session_manager.deck_mutation_context(
                session_id,
                operation="reorder_slides",
                object_type="deck",
            ),
        )
        self._record_deck_version(session_id, save_result)

        # The deck spec's slide list has to move with the deck's.  AFTER
        # save_slide_deck, never before: the spec write bumps deck.version, which
        # would make the caller's expected_version stale and 409 a legitimate save.
        spec_result = self._reorder_deck_spec_slides(session_id, new_order)
        if spec_result:
            self._record_deck_version(session_id, spec_result)

        # Create save point
        try:
            self.create_save_point(
                session_id=session_id,
                description=f"Reordered slides",
                deck=current_deck,
            )
        except Exception as e:
            logger.warning(f"Failed to create save point (reorder_slides): {e}")

        logger.info(
            "Reordered slides",
            extra={"new_order": new_order, "session_id": session_id},
        )

        deck_dict, _ = self._substitute_images_for_response(deck_dict, session_id=session_id)
        return deck_dict

    def update_slide(self, session_id: str, index: int, html: str, *, expected_version: Optional[int] = None) -> Dict[str, Any]:
        """Update a single slide's HTML.

        Args:
            session_id: Session ID
            index: Slide index to update
            html: New HTML content (must include <div class="slide">)

        Returns:
            Updated slide information

        Raises:
            ValueError: If no slide deck exists, invalid index, or invalid HTML
        """
        current_deck = self._get_or_load_deck(session_id)
        if not current_deck:
            raise ValueError("No slide deck available")

        if index < 0 or index >= len(current_deck.slides):
            raise ValueError(f"Invalid slide index: {index}")

        # Validate HTML has slide wrapper. Use the token-aware check so the
        # visual editor's DOMParser round-trip (which may reorder attributes,
        # switch quote style, or emit compound classes) doesn't trip a naive
        # substring match on otherwise-valid slides.
        if not has_slide_wrapper(html):
            raise ValueError("HTML must contain <div class='slide'> wrapper")
        # Only the server writes a slide's handle memory: one the client sends is dropped.
        html = strip_handle_memory(html)
        # Page-number markers a reader rendered go back to tokens before storing.
        html = retokenise_slide_numbers(html)
        # A talk track or notes the user typed into the HTML move out of it into
        # their own fields.
        html, _notes, _talk = extract_presenter_text(html)

        # Preserve original slide's metadata and scripts before updating
        original_slide = current_deck.slides[index]
        original_scripts = original_slide.scripts
        # The browser edits the slide as GET served it, with every image handle resolved to
        # base64; the stored form keeps the handles. The candidates are the handles the
        # stored slide holds and those its earlier saves dropped (an undo of a hand delete
        # sends their URIs back); the new memory is what this save leaves unheld.
        original_html, remembered = split_handle_memory(original_slide.html)
        html = _restore_asset_handles(html, original_html, session_id, remembered=remembered)
        memory = next_handle_memory(handles_in(original_html), remembered, html)

        # Update slide with preserved scripts, original creation metadata AND ITS
        # OWN IDENTITY.  An edit is the same slide with new HTML, so it must keep its
        # slide_id — this stamped `f"slide_{index}"` and was the most damaging of the
        # positional stamps for two compounding reasons:
        #
        #   * this is the ONLY one of the ten `_reindex_slide_ids` call sites with no
        #     reindex after it, so the stamp reached the database unresolved.  After an
        #     insert has shifted the deck, `slide_{index}` is an id belonging to a
        #     DIFFERENT slide further down: two rows then carried it, attribution
        #     tier 1 handed the edited slide the other slide's verdict and spec
        #     fragment, and that other slide lost both.  Measured end to end.
        #   * `SlideViewer.tsx:117` tracks per-slide staleness in a Set of slide_ids
        #     across exactly this operation, so renaming the slide mid-edit also drops
        #     its "edited since last verified" flag.
        new_slide = Slide(
            html=with_handle_memory(html, memory),
            slide_id=original_slide.slide_id,
            scripts=original_scripts,
            created_by=original_slide.created_by,
            created_at=original_slide.created_at,
        )
        # Per field: no aside keeps the old pair; an aside is the user's text
        # (an empty one clears the field).
        for field, typed in (("speaker_notes", _notes), ("talk_track", _talk)):
            if typed is None:
                setattr(new_slide, field, getattr(original_slide, field))
                setattr(
                    new_slide, f"{field}_source", getattr(original_slide, f"{field}_source")
                )
            else:
                setattr(new_slide, field, typed)
                setattr(new_slide, f"{field}_source", "user" if typed else None)
        try:
            _user = get_current_username()
        except Exception:
            _user = None
        if _user:
            new_slide.stamp_modified(_user)
        current_deck.slides[index] = new_slide

        # Persist to database. A failed save puts the original slide back in this worker's
        # cache, as update_slide_notes does: the cache must never serve (nor a later write
        # through this worker persist) html that was not stored.
        session_manager = get_session_manager()
        try:
            save_result = session_manager.save_slide_deck(
                session_id=session_id,
                title=current_deck.title,
                html_content=current_deck.knit(),
                scripts_content=current_deck.scripts,
                slide_count=len(current_deck.slides),
                deck_dict=current_deck.to_dict(),
                expected_version=expected_version,
                mutation=session_manager.deck_mutation_context(
                    session_id,
                    operation="update_slide",
                    object_type="deck",
                    object_id=new_slide.slide_id,
                ),
            )
        except Exception:
            current_deck.slides[index] = original_slide
            raise
        self._record_deck_version(session_id, save_result)

        # Fold the hand edit into the latest save point (creates the first one if none)
        try:
            self.fold_into_latest_save_point(
                session_id, current_deck, slide_number=index + 1
            )
        except Exception as e:
            logger.warning(f"Failed to fold hand edit into save point (update_slide): {e}")

        logger.info(
            "Updated slide",
            extra={"index": index, "session_id": session_id},
        )

        # The slide's REAL id, not its position: a caller handed a positional id will
        # store it and send it back, reintroducing the impersonation from outside. The
        # html is the stored form without the handle memory, which never leaves the server.
        return {"index": index, "slide_id": new_slide.slide_id, "html": html}

    def update_slide_notes(
        self,
        session_id: str,
        index: int,
        speaker_notes: Optional[str] = None,
        *,
        talk_track: Optional[str] = None,
        slide_id: Optional[str] = None,
        expected_version: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Save a slide's speaker notes and/or talk track alone (D8 and D10).

        Changes only the fields given (a field passed as ``None`` is left
        untouched) and their sources on the cached slide object: no HTML change,
        no Slide rebuild, no stamp_modified, no save point. Each saved field is
        the user's (source "user", or None when empty). If the save fails both
        old pairs are restored on the cached slide so the cache never serves text
        that was not persisted.

        Raises:
            ValueError: no deck, bad index, or ``slide_id`` does not match the slide.
        """
        current_deck = self._get_or_load_deck(session_id)
        if not current_deck:
            raise ValueError("No slide deck available")

        if index < 0 or index >= len(current_deck.slides):
            raise ValueError(f"Invalid slide index: {index}")

        slide = current_deck.slides[index]
        if slide_id is not None and slide.slide_id != slide_id:
            raise ValueError(
                f"Slide at index {index} is {slide.slide_id!r}, not {slide_id!r}"
            )

        old_pairs = {
            field: (getattr(slide, field), getattr(slide, f"{field}_source"))
            for field in _PRESENTER_FIELDS
        }
        for field, value in (("speaker_notes", speaker_notes), ("talk_track", talk_track)):
            if value is None:
                continue
            text = value if value.strip() else ""
            setattr(slide, field, text)
            setattr(slide, f"{field}_source", "user" if text else None)

        session_manager = get_session_manager()
        try:
            save_result = session_manager.save_slide_deck(
                session_id=session_id,
                title=current_deck.title,
                html_content=current_deck.knit(),
                scripts_content=current_deck.scripts,
                slide_count=len(current_deck.slides),
                deck_dict=current_deck.to_dict(),
                expected_version=expected_version,
                mutation=session_manager.deck_mutation_context(
                    session_id,
                    operation="update_slide",
                    object_type="deck",
                    object_id=slide.slide_id,
                ),
            )
        except Exception:
            for field, (old_text, old_src) in old_pairs.items():
                setattr(slide, field, old_text)
                setattr(slide, f"{field}_source", old_src)
            raise
        self._record_deck_version(session_id, save_result)

        logger.info(
            "Updated slide notes",
            extra={"index": index, "session_id": session_id},
        )
        return {
            "index": index,
            "slide_id": slide.slide_id,
            "speaker_notes": slide.speaker_notes or "",
            "talk_track": slide.talk_track or "",
            "version": (save_result or {}).get("version"),
        }

    def duplicate_slide(self, session_id: str, index: int, *, expected_version: Optional[int] = None) -> Dict[str, Any]:
        """Duplicate a slide.

        Args:
            session_id: Session ID
            index: Slide index to duplicate

        Returns:
            Updated slide deck

        Raises:
            ValueError: If no slide deck exists or invalid index
        """
        current_deck = self._get_or_load_deck(session_id)
        if not current_deck:
            raise ValueError("No slide deck available")

        if index < 0 or index >= len(current_deck.slides):
            raise ValueError(f"Invalid slide index: {index}")

        # Clone slide and stamp as newly created by current user
        cloned = current_deck.slides[index].clone()
        # A clone is a NEW slide, so it gets an identity of its own.  `Slide.clone()`
        # copies slide_id (deliberately — it is a deep copy, and two tests pin that),
        # and this used to rely on `_reindex_slide_ids` rewriting every id to pull the
        # two apart again, which is the rewrite that destroyed durability.
        #
        # MEASURED REDUNDANT, KEPT DELIBERATELY: removing this line reddens nothing,
        # because the clone is inserted at index+1 and `_reindex_slide_ids` resolves a
        # collision in favour of the FIRST holder — so the source keeps its id and the
        # clone is minted anyway.  That outcome depends entirely on the clone landing
        # AFTER its source: insert it before, and the collision pass would take the id
        # off the existing slide and leave it on the copy.  Assigning here states the
        # fact `duplicate_slide` actually knows — which of the two is new — instead of
        # leaving it to be inferred from list order.
        cloned.slide_id = str(uuid.uuid4())
        try:
            _user = get_current_username()
        except Exception:
            _user = None
        if _user:
            cloned.stamp_created(_user)
            cloned.created_by = _user  # override original author

        # Insert after original
        current_deck.insert_slide(cloned, index + 1)

        self._reindex_slide_ids(current_deck)

        # Persist to database
        deck_dict = current_deck.to_dict()
        session_manager = get_session_manager()
        save_result = session_manager.save_slide_deck(
            session_id=session_id,
            title=current_deck.title,
            html_content=current_deck.knit(),
            scripts_content=current_deck.scripts,
            slide_count=len(current_deck.slides),
            deck_dict=deck_dict,
            expected_version=expected_version,
            mutation=session_manager.deck_mutation_context(
                session_id,
                operation="duplicate_slide",
                object_type="deck",
                object_id=cloned.slide_id,
            ),
        )
        self._record_deck_version(session_id, save_result)

        # The deck spec's slide list has to move with the deck's.  AFTER
        # save_slide_deck, never before: the spec write bumps deck.version, which
        # would make the caller's expected_version stale and 409 a legitimate save.
        spec_result = self._duplicate_deck_spec_slide(session_id, index)
        if spec_result:
            self._record_deck_version(session_id, spec_result)

        # Create save point
        try:
            self.create_save_point(
                session_id=session_id,
                description=f"Duplicated slide {index + 1}",
                deck=current_deck,
            )
        except Exception as e:
            logger.warning(f"Failed to create save point (duplicate_slide): {e}")

        logger.info(
            "Duplicated slide",
            extra={
                "index": index,
                "new_count": len(current_deck.slides),
                "session_id": session_id,
            },
        )

        deck_dict, _ = self._substitute_images_for_response(deck_dict, session_id=session_id)
        return deck_dict

    def insert_slide(
        self,
        session_id: str,
        position: int,
        *,
        html: Optional[str] = None,
        expected_version: Optional[int] = None,
        inserted_by: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Insert a new slide at *position*, shifting every higher slide up.

        The write is ONE transaction in :meth:`SessionManager.insert_slide`: the
        rows (moved with the exact old-row map, so every existing slide keeps its
        identity, attribution, verdict and fragment), the deck spec's blank entry,
        the deck columns, one version bump and the evidence.  This method plans
        the insert against a COPY of the cached deck and hands the writer the rows
        it planned against (``expected_rows``): a cache that has drifted from the
        database is a ``SlideRowsChangedError`` (a 409 at the route) and writes
        nothing, never a write-back of the stale deck.

        WHAT THE NEW SLIDE IS
        ---------------------
        With *html* it is stored verbatim.  Without it, it is the deck's blank
        shell (:func:`blank_slide_shell` over this deck's slides at the landing
        position): the deck's own frame with nothing on it, so it looks like a
        blank slide of THIS deck.  Its ``slide_id`` is minted here, and it is
        stamped with the current user and one explicit ``created_at`` /
        ``modified_at``: the writer fabricates no timestamps, so a slide inserted
        while the username lookup fails still carries its creation time.  The
        other slides' ids are left alone (no reindex): an id-less legacy row stays
        id-less, and the writer's map depends on it.

        WHICH LAYER OWNS THE OUT-OF-RANGE CLAMP
        ---------------------------------------
        The DOMAIN does, and this method deliberately does not re-implement it.
        ``SlideDeck.insert_slide`` delegates to ``list.insert``, which clamps: a
        position past the end appends rather than raising, whatever that method's
        docstring used to claim about ``IndexError``.  So "insert beyond the end
        appends" is free, and the only thing left to decide here is the LOWER
        bound — where ``list.insert`` would silently count backwards from the end
        (``insert(-1, x)`` lands second-to-last, not last).  A negative position is
        therefore rejected rather than clamped: it almost certainly means the
        caller computed it wrongly, and quietly inserting somewhere else is worse
        than a 400.  The check comes BEFORE ``landed`` and the shell are computed:
        ``min(-1, n)`` is -1, which would feed the shell a negative scan index.

        ``landed`` is computed BEFORE the insert precisely because of that clamp —
        after it, ``position`` may not be where the slide actually is, and the
        shell is derived for where the slide really goes.

        THE CACHE
        ---------
        The cached deck is never mutated before the write (the insert is built on a
        ``copy.deepcopy``), and it is invalidated on EVERY exit, so a refused write
        leaves no ghost slide in this worker's cache and a stale-rows 409 heals on
        the next try.  After a successful write the deck is reloaded from the
        database, and that reloaded deck is what the save point snapshots and the
        response carries.

        Args:
            session_id: Session ID.  A contributor session resolves to its deck
                owner in the layers below, exactly as every other mutation does.
            position: 0-based position to insert at.  Beyond the end appends.
            html: HTML for the new slide.  Must carry a ``<div class="slide">``
                wrapper.  Omitted, the deck's blank shell is inserted for a human
                or the architect to fill.
            expected_version: If provided, reject the write when the deck has moved on.
            inserted_by: The editor, for the ``slide_inserted`` usage event; None
                writes none.

        Returns:
            The reloaded slide deck dictionary plus ``inserted_slide_id`` and
            ``inserted_position`` (where the slide landed), which the viewer uses
            to select the slide it just inserted.

        Raises:
            ValueError: If no slide deck exists, position is negative, or the
                supplied HTML has no slide wrapper.
            VersionConflictError: *expected_version* is stale.
            SlideRowsChangedError: The committed rows are not the rows this insert
                planned against (the cache was stale).
            ArcReviewInFlightError: The deck's arc review holds a live claim.
            DeckBusyError: A turn holds another session of this deck.
        """
        current_deck = self._get_or_load_deck(session_id)
        if not current_deck:
            raise ValueError("No slide deck available")

        if position < 0:
            raise ValueError(f"Invalid slide position: {position}")

        # Where the slide will ACTUALLY be, given the domain's clamp.
        landed = min(position, len(current_deck.slides))

        slide_html = (
            html
            if html is not None
            else blank_slide_shell([s.html for s in current_deck.slides], landed)
        )
        insert_notes: Optional[str] = None
        insert_talk: Optional[str] = None
        if html is not None:
            # Only the server writes a slide's handle memory: one the client sends is dropped.
            slide_html = strip_handle_memory(slide_html)
            slide_html = retokenise_slide_numbers(slide_html)
            slide_html, insert_notes, insert_talk = extract_presenter_text(slide_html)
        if not has_slide_wrapper(slide_html):
            raise ValueError("HTML must contain <div class='slide'> wrapper")

        # The rows this insert plans against, read off the cached deck BEFORE the
        # copy: the writer re-reads the committed rows and refuses (409) unless
        # they are exactly these.  The cached html equals the row's html.
        expected_rows = [
            (s.slide_id, compute_slide_hash(s.html or "")) for s in current_deck.slides
        ]

        # Never mutate the cached deck before the write: build on a copy.
        working = copy.deepcopy(current_deck)

        created = datetime.utcnow().isoformat() + "Z"
        new_slide = Slide(
            html=slide_html,
            slide_id=str(uuid.uuid4()),
            created_at=created,
            modified_at=created,
            speaker_notes=insert_notes,
            speaker_notes_source="user" if insert_notes else None,
            talk_track=insert_talk,
            talk_track_source="user" if insert_talk else None,
        )
        try:
            _user = get_current_username()
        except Exception:
            _user = None
        if _user:
            new_slide.stamp_created(_user)

        working.insert_slide(new_slide, position)

        deck_dict = working.to_dict()
        session_manager = get_session_manager()
        try:
            write_result = session_manager.insert_slide(
                session_id,
                position,
                slide=deck_dict["slides"][landed],
                expected_rows=expected_rows,
                deck_dict=deck_dict,
                title=working.title,
                html_content=working.knit(),
                scripts_content=working.scripts,
                mutation=session_manager.deck_mutation_context(
                    session_id,
                    operation="insert_slide",
                    object_type="deck",
                    object_id=new_slide.slide_id,
                ),
                expected_version=expected_version,
                inserted_by=inserted_by,
            )
        finally:
            # On every exit: a refused write leaves no ghost, and after a commit
            # the next load is the database's deck, not a plan.
            self._invalidate_deck_cache(session_id)

        # Prefer the writer's position: it is where the row actually landed.
        landed_at = write_result.get("position", landed)

        reloaded: Optional[SlideDeck] = None
        try:
            reloaded = self._get_or_load_deck(session_id)
        except Exception as e:
            logger.warning(f"Failed to reload deck after insert_slide: {e}")

        # ONE save point for the whole operation, after the work commits.
        # VERSION_LIMIT evicts the OLDEST version, so a save point per shifted
        # position would delete real history rather than merely bloat it.
        try:
            self.create_save_point(
                session_id=session_id,
                description=f"Inserted slide {landed_at + 1}",
                deck=reloaded if reloaded is not None else working,
            )
        except Exception as e:
            logger.warning(f"Failed to create save point (insert_slide): {e}")

        logger.info(
            "Inserted slide",
            extra={
                "requested_position": position,
                "position": landed_at,
                "new_count": write_result.get("slide_count", len(working.slides)),
                "session_id": session_id,
            },
        )

        result = reloaded.to_dict() if reloaded is not None else deck_dict
        result, _ = self._substitute_images_for_response(result, session_id=session_id)
        result["inserted_slide_id"] = new_slide.slide_id
        result["inserted_position"] = landed_at
        return result

    def _rewrite_deck_spec_slides(
        self,
        session_id: str,
        reorder: Callable[[List[Dict[str, Any]]], Optional[List[Dict[str, Any]]]],
        *,
        label: str,
    ) -> Optional[Dict[str, Any]]:
        """Re-order the deck spec's slide entries and re-stamp their positions.

        A deck spec describes the deck slide by slide, keyed on ``position``
        (``SlideSpec.position`` is the canonical identity, looked up by
        ``DeckSpec.slide_at`` and never by list index).  Any mutation that moves,
        adds or removes a slide must move its spec entry with it, or every entry
        past the change describes its neighbour.

        Before this existed, ``deck_spec_json`` was renumbered on INSERT and on
        nothing else (final review C1), so after a delete, a duplicate or a reorder
        the deck-level spec and the per-row ``deck_spec_slide`` fragments — two
        representations of the same thing — disagreed, and three consumers read the
        deck-level one: the builder brief, §4.6's re-review and ``architect_node``'s
        edit-turn fallback.  Measured: an edit turn dispatched a builder for a
        position with no slide and the deck gained one nobody asked for.

        WHY ONE PRIMITIVE AND NOT FOUR WRITERS
        --------------------------------------
        Four hand-copied row-writers diverging is the defect class the previous
        workstream's final review found, and C1 is itself an instance of it — insert
        renumbered, its three siblings did not.  So the three routes that still use
        this method (delete, duplicate, reorder) supply only *which entries end up in
        which order*; the position stamping, the raw-dict handling, the author stamp
        and the failure policy live here once.  The fourth, insert, no longer writes
        the spec through this method at all: ``SessionManager.insert_slide`` splices
        its blank entry in the same transaction as the rows, through the same pure
        core (``renumber_spec_slides``), so the two cannot disagree on the renumber.

        *reorder* receives the positioned entries **in position order** and returns
        the new list in the new order — it does not touch ``position`` at all, which
        this method re-stamps contiguously from 0.  Returning ``None`` leaves the
        spec untouched.

        Operates on the RAW spec dict rather than parsing a ``DeckSpec``: a spec that
        no longer validates (an older shape, a hand-edited column) must not be
        destroyed by a renumber, and nothing here reads a field other than
        ``position``.  Entries that are not dicts, or whose ``position`` is not an
        int, cannot be identified with a slide, so they are carried through
        **unchanged and last** rather than silently permuted.

        A spec write that fails must never fail the mutation: the slide change is
        already committed by the time this runs, and the route's spec-dirty marker
        still fires, so the sweeper re-describes the deck either way.

        Args:
            session_id: The mutating session.  Resolves to the deck owner in the
                layers below, exactly as every other mutation does.
            reorder: Takes the positioned entries in position order, returns them in
                their new order, or ``None`` to leave the spec alone.  Raises
                ``IndexError`` when the spec cannot answer the mutation.
            label: Route name, for the log lines only.

        Returns:
            The writer's result dict (carrying the new deck ``version``), or None
            when there was no spec to renumber, the spec was unreadable, or
            *reorder* declined — none of which is an error.  A deck built before the
            spec column existed has no spec.
        """
        # Imported here, not at module scope: src.api.services.__init__ imports
        # chat_service, so a module-level import of a sibling service is circular.
        from src.api.services.deck_level_writer import (
            read_deck_spec,
            write_deck_level_columns,
        )

        try:
            spec = read_deck_spec(session_id)
        except Exception as e:
            logger.warning(f"Failed to read deck spec ({label}): {e}")
            return None

        if not spec:
            return None

        slides = spec.get("slides")
        if not isinstance(slides, list):
            logger.warning(
                "deck_spec_json has no slides list; leaving it untouched",
                extra={"session_id": session_id, "route": label},
            )
            return None

        # The split, the reorder and the re-stamp are the pure core, shared with the
        # manual insert's transaction (src.domain.deck_spec_slides).
        try:
            spec = renumber_spec_slides(spec, reorder)
        except IndexError:
            # The route validated its index against the DECK, so an index the spec
            # cannot answer means the two have already drifted.  Leaving a drifted
            # spec alone is recoverable; renumbering it against the wrong slides is
            # not.  The count is the entries renumber_spec_slides handed to reorder.
            positioned = sum(
                1
                for entry in slides
                if isinstance(entry, dict) and isinstance(entry.get("position"), int)
            )
            logger.warning(
                "deck spec has %s entries and cannot answer this mutation; "
                "leaving it untouched",
                positioned,
                extra={"session_id": session_id, "route": label},
            )
            return None

        if spec is None:
            return None

        try:
            _user = get_current_username()
        except Exception:
            _user = None

        try:
            return write_deck_level_columns(
                session_id,
                deck_spec=spec,
                modified_by=_user,
            )
        except Exception as e:
            logger.warning(f"Failed to write deck spec ({label}): {e}")
            return None

    def _delete_deck_spec_slide(
        self,
        session_id: str,
        index: int,
    ) -> Optional[Dict[str, Any]]:
        """Drop the deleted slide's spec entry and shift every higher entry down."""

        def _drop(entries: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
            if index >= len(entries):
                raise IndexError(index)
            return entries[:index] + entries[index + 1 :]

        return self._rewrite_deck_spec_slides(
            session_id, _drop, label="delete_slide"
        )

    def _duplicate_deck_spec_slide(
        self,
        session_id: str,
        index: int,
    ) -> Optional[Dict[str, Any]]:
        """Copy the duplicated slide's spec entry in beside it.

        The clone gets its SOURCE's brief, not a blank one: a duplicate is a copy of
        a slide we already have a description for, so that description is known to be
        right, where insert's newcomer has none.  The route's spec-dirty marker fires
        either way, so the sweeper re-describes both — this decides which starting
        point is true, not who writes the final prose.
        """

        def _clone(entries: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
            if index >= len(entries):
                raise IndexError(index)
            return (
                entries[: index + 1]
                + [dict(entries[index])]
                + entries[index + 1 :]
            )

        return self._rewrite_deck_spec_slides(
            session_id, _clone, label="duplicate_slide"
        )

    def _reorder_deck_spec_slides(
        self,
        session_id: str,
        new_order: List[int],
    ) -> Optional[Dict[str, Any]]:
        """Permute the spec entries by the same permutation the slides took.

        ``new_order[j]`` is the OLD index of the slide that now sits at *j* — the
        route validates it is a true permutation of ``range(len(slides))`` before
        reaching here.

        This is the case the consumer-side guard structurally cannot cover: a reorder
        preserves the position SET, so ``_persisted_spec_describes_these_rows`` reads
        a reordered deck as aligned while every entry describes a different slide.
        Renumbering in the route is the only thing that closes it.
        """

        def _permute(entries: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
            if len(new_order) != len(entries):
                raise IndexError(len(new_order))
            return [entries[old] for old in new_order]

        return self._rewrite_deck_spec_slides(
            session_id, _permute, label="reorder_slides"
        )

    def delete_slide(self, session_id: str, index: int, *, expected_version: Optional[int] = None) -> Dict[str, Any]:
        """Delete a slide.

        Args:
            session_id: Session ID
            index: Slide index to delete

        Returns:
            Updated slide deck

        Raises:
            ValueError: If no slide deck exists, invalid index, or deleting last slide
        """
        current_deck = self._get_or_load_deck(session_id)
        if not current_deck:
            raise ValueError("No slide deck available")

        if index < 0 or index >= len(current_deck.slides):
            raise ValueError(f"Invalid slide index: {index}")

        if len(current_deck.slides) <= 1:
            raise ValueError("Cannot delete last slide")

        deleted_slide_id = current_deck.slides[index].slide_id

        # Remove slide
        current_deck.remove_slide(index)

        self._reindex_slide_ids(current_deck)

        # Persist to database
        deck_dict = current_deck.to_dict()
        session_manager = get_session_manager()
        save_result = session_manager.save_slide_deck(
            session_id=session_id,
            title=current_deck.title,
            html_content=current_deck.knit(),
            scripts_content=current_deck.scripts,
            slide_count=len(current_deck.slides),
            deck_dict=deck_dict,
            expected_version=expected_version,
            mutation=session_manager.deck_mutation_context(
                session_id,
                operation="delete_slide",
                object_type="deck",
                object_id=deleted_slide_id,
            ),
        )
        self._record_deck_version(session_id, save_result)

        # The deck spec's slide list has to move with the deck's.  AFTER
        # save_slide_deck, never before: the spec write bumps deck.version, which
        # would make the caller's expected_version stale and 409 a legitimate save.
        spec_result = self._delete_deck_spec_slide(session_id, index)
        if spec_result:
            self._record_deck_version(session_id, spec_result)

        # Create save point
        try:
            self.create_save_point(
                session_id=session_id,
                description=f"Deleted slide {index + 1}",
                deck=current_deck,
            )
        except Exception as e:
            logger.warning(f"Failed to create save point (delete_slide): {e}")

        logger.info(
            "Deleted slide",
            extra={
                "index": index,
                "new_count": len(current_deck.slides),
                "session_id": session_id,
            },
        )

        deck_dict, _ = self._substitute_images_for_response(deck_dict, session_id=session_id)
        return deck_dict


# Global service instance
_chat_service_instance: Optional[ChatService] = None


def get_chat_service() -> ChatService:
    """Get the global ChatService instance.

    Returns:
        ChatService instance
    """
    global _chat_service_instance

    if _chat_service_instance is None:
        _chat_service_instance = ChatService()

    return _chat_service_instance
