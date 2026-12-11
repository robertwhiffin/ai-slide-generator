"""Chat endpoint for sending messages to the AI agent.

Supports:
- POST /api/chat/stream - Server-Sent Events for real-time updates
- POST /api/chat/async - Submit for async processing (polling-based)
- GET /api/chat/poll/{request_id} - Poll for async request status
- POST /api/chat/cancel/{request_id} - Stop an Agent deck's async turn and roll it back

When session_id is omitted, a new session is created automatically.

Chat access is controlled by session permissions:
- CAN_EDIT or CAN_MANAGE required to send messages (creates/modifies slides)
"""

import asyncio
import contextvars
import logging
import time
from dataclasses import dataclass
from typing import AsyncGenerator, Optional, Tuple

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import JSONResponse, StreamingResponse
from sqlalchemy.orm import Session as DBSession

from src.api.routes._authz import _check_deck_permission_for_session
from src.api.schemas.agent_config import GenieOneTool, normalize_style_source_exclusivity
from src.api.schemas.requests import ChatRequest
from src.api.schemas.responses import CancelChatResponse
from src.api.schemas.streaming import StreamEvent, StreamEventType
from src.utils.handle_memory import strip_handle_memory
from src.utils.slide_number_tokens import substitute_slide_numbers
from src.api.services.chat_service import (
    get_chat_service,
    resolve_engine_mode_or_unavailable,
)
from src.api.services.job_queue import (
    PINNED_GRAPH_CONFIGURATION_ERROR,
    enqueue_job,
    is_pinned_graph_configuration_error_event,
    pinned_graph_configuration_error_event_payload,
)
from src.api.services.session_manager import (
    DeckModeLockedError,
    GenerationRefusedError,
    SessionNotFoundError,
    get_session_manager,
)
from src.core.attribution import set_entrypoint
from src.core.database import get_db
from src.core.permission_context import get_permission_context
from src.core.settings_db import (
    get_default_design_system_id,
    get_default_slide_style_id,
    get_default_template_id,
    get_genie_one_default,
)
from src.core.user_context import get_current_user
from src.database.models.profile_contributor import PermissionLevel
from src.domain.conversation_engine import engine_mode_for_deck_mode
from src.services.agent import UnsafeContentError
from src.services.conversation_pins import ActiveGraphReleaseUnavailableError
from src.services.generation_fence import LIVE_STATUSES
from src.services.generation_rollback import (
    RESTORE_PENDING_MESSAGE,
    RollbackResult,
    has_generation_snapshot,
    roll_back_generation,
)
from src.services.permission_service import PERMISSION_PRIORITY, get_permission_service
from src.services.persisted_graph_release import (
    PersistedConfigurationUnavailableError,
    PersistedRuntimeError,
)
from src.utils.pi_filter import scan_for_injection

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api", tags=["chat"])

#: The typed 503 body both chat routes answer when the turn's engine cannot be
#: resolved because the database is unavailable (#271 C24/C47).  A stable code
#: and a fixed message: no exception text, class name or identifier.
ENGINE_MODE_UNAVAILABLE_DETAIL = {
    "code": "lakebase_unavailable",
    "message": "Conversation configuration is temporarily unavailable. Please retry.",
}


class EngineModeUnresolvedError(Exception):
    """The async route's engine-mode resolution (and nothing else) failed closed."""


class EngineRaceError(Exception):
    """Enter decided the monolith but the saved message resolves the graph."""


class SessionBusyError(Exception):
    """Enter found the session lock held: nothing was written."""


@dataclass(frozen=True)
class EnteredTurn:
    """A turn ``enter_chat_turn`` queued."""

    request_id: str
    #: ``"graph"`` or ``"monolith"``.
    engine_mode: str


#: The 409 details of an Agent deck's Enter and stop (Global Constraints copy, exact).
ARC_REVIEW_BUSY_DETAIL = (
    "This deck is being updated in the background. Try again in a few seconds."
)
ENGINE_RACE_DETAIL = "This deck changed while you sent your message. Try again."
NOT_STOPPABLE_DETAIL = "This generation can't be stopped."
REFUSED_STOP_DETAIL = (
    "Someone else has edited this deck since you sent this, so it can't be rolled back."
)

_GENERATION_REFUSED_DETAILS = {
    GenerationRefusedError.RESTORE_PENDING: RESTORE_PENDING_MESSAGE,
    GenerationRefusedError.ARC_REVIEW_IN_FLIGHT: ARC_REVIEW_BUSY_DETAIL,
}

#: ``chat_requests.error_message`` of a request the engine race ended.
ENGINE_RACE_CODE = "engine_race"


async def _roll_back_failed_enter(request_id: str) -> Optional[RollbackResult]:
    """Undo an Agent deck's Enter whose submit failed after its snapshot.

    Best effort: the submit's own error answer must still go out, so a failure
    here is logged, never raised.
    """
    try:
        return await asyncio.to_thread(
            roll_back_generation,
            request_id,
            terminal_status="error",
            error_message=None,
            refuse_on_foreign_change=False,
        )
    except Exception:
        logger.exception(
            "Could not roll back a failed chat submit", extra={"request_id": request_id}
        )
        return None


async def _discard_snapshot_or_end_request(session_manager, request_id: str) -> None:
    """Drop an Enter's snapshot without restoring it (the turn will not run on the
    graph after all).

    If the discard itself raises, the request is ended (``error``) before the
    error goes on, so no ``active`` snapshot is left on a live request: the orphan
    sweep would otherwise "roll it back" and undo another person's change (C13).
    """
    try:
        await asyncio.to_thread(session_manager.discard_generation_snapshot, request_id)
    except Exception:
        logger.exception(
            "Could not discard a generation snapshot at submit; ending the request",
            extra={"request_id": request_id},
        )
        try:
            await asyncio.to_thread(session_manager.fail_chat_request, request_id, None)
        except Exception:
            logger.exception(
                "Could not end a chat request whose snapshot discard failed",
                extra={"request_id": request_id},
            )
        raise


DECK_MODE_LOCKED_CODE = "deck_mode_locked"

_DECK_MODE_LABELS = {"agent": "Agent mode", "legacy": "Legacy mode"}


def _deck_mode_locked(exc: DeckModeLockedError) -> HTTPException:
    """The 409 for a message asking for a Deck Mode other than the deck's locked one."""
    label = _DECK_MODE_LABELS.get(exc.deck_mode, exc.deck_mode)
    return HTTPException(
        status_code=409,
        detail={
            "code": DECK_MODE_LOCKED_CODE,
            "message": f"This deck's mode is already set to {label}, and it can't be changed.",
            "deck_mode": exc.deck_mode,
        },
    )


async def _mark_chat_request_error(session_manager, request_id: str, code: str) -> None:
    """Best effort: a failed status write must never mask the 409/503 being raised."""
    try:
        await asyncio.to_thread(
            session_manager.update_chat_request_status, request_id, "error", code
        )
    except Exception:
        logger.warning("Failed to mark chat request %s as errored", request_id, exc_info=True)


def _engine_mode_unavailable() -> HTTPException:
    return HTTPException(status_code=503, detail=dict(ENGINE_MODE_UNAVAILABLE_DETAIL))


def _reject_if_injection(message: str) -> None:
    """Block user input that matches known prompt-injection patterns."""
    matches = scan_for_injection(message)
    if matches:
        logger.warning("Blocked chat message (injection patterns)", extra={"patterns": matches})
        raise HTTPException(
            status_code=400,
            detail="Your message was blocked because it resembles a prompt-injection attempt. "
                   "Please rephrase your request.",
        )


def _blank_injected_stage_text(request: ChatRequest) -> None:
    """AISEC-248 for what the user pointed at: scan each element's ``text`` and ``name``.

    Both are the slide's own words, not something the user typed, so a match
    does not reject the turn (a block would make pointing at such a slide
    impossible): the matching field becomes ``""`` and its path, tag and label
    stay.  Runs once, before the elements are used, so the chip, the graph seed
    and the job payload all see the cleaned list.
    """
    if not request.stage_elements:
        return
    cleaned = []
    for element in request.stage_elements:
        for field in ("text", "name"):
            matches = scan_for_injection(getattr(element, field))
            if matches:
                logger.warning(
                    f"Blanked a pointed element's {field} (injection patterns)",
                    extra={"patterns": matches},
                )
                element = element.model_copy(update={field: ""})
        cleaned.append(element)
    request.stage_elements = cleaned


def _check_chat_permission(
    session_id: str, db: DBSession, *, gate_owner_on_generation: bool = False
) -> None:
    """Verify user can send chat messages in this session.

    Conversations are always private. A user can chat only if:
    1. They are the session creator (owner session), OR
    2. This is their own contributor session AND they have CAN_EDIT or CAN_MANAGE
       on the parent deck via deck_contributors.

    Viewers get a contributor session so they can see the shared slide deck,
    but they cannot chat (which would modify slides).

    Args:
        session_id: Session identifier
        db: Database session

    Raises:
        HTTPException 403: If user doesn't have permission
        HTTPException 423: ``gate_owner_on_generation`` (the async route only) and
            another user's live generation holds the root owner's deck
    """
    session_manager = get_session_manager()
    current_user = get_current_user()

    try:
        session_info = session_manager.get_session(session_id)
    except SessionNotFoundError:
        return

    is_creator = session_info.get("created_by") == current_user
    is_contributor = session_info.get("is_contributor_session", False)

    # Owner of a root session can always chat
    if is_creator and not is_contributor:
        if gate_owner_on_generation:
            # Only a LIVE generation by someone else blocks the owner; an idle
            # contributor's heartbeat lock never does, and a failed restore falls
            # through to submit's restore-pending 409.
            holder = session_manager.live_generation_holder(session_id, live_only=True)
            if holder and holder != current_user:
                from src.services.identity_provider import resolve_display_name

                raise HTTPException(
                    status_code=423,
                    detail=f"Session is locked by {resolve_display_name(holder)}",
                )
        return

    # Contributor session: must be the creator AND have at least CAN_EDIT on the parent deck
    if is_creator and is_contributor:
        parent_internal_id = session_info.get("parent_session_internal_id")
        ctx = get_permission_context()
        if parent_internal_id is not None and ctx:
            perm_service = get_permission_service()
            permission = perm_service.get_deck_permission(
                db,
                session_id=parent_internal_id,
                user_id=ctx.user_id,
                user_name=ctx.user_name,
                group_ids=ctx.group_ids,
            )
            if permission and PERMISSION_PRIORITY.get(permission, 0) >= PERMISSION_PRIORITY.get(PermissionLevel.CAN_EDIT, 0):
                # Permission OK — now check editing lock on the parent deck
                try:
                    session_manager.require_editing_lock(session_id)
                except PermissionError as e:
                    raise HTTPException(status_code=423, detail=str(e))
                return

        raise HTTPException(
            status_code=403,
            detail="You have view-only access to this presentation. Editors and managers can use chat to modify slides.",
        )

    raise HTTPException(
        status_code=403,
        detail="You can only chat in your own session. Use your contributor session for shared presentations.",
    )


def _require_chat_request_owner(session_id: str) -> None:
    """Allow polling only for the session that owns the chat request.

    ChatRequest rows are bound to a session, and conversations are private
    (same rule as ``GET /api/sessions/{id}/messages``): only the session
    creator may read them. A viewer's contributor session is a different
    session with a different creator, so deck-level CAN_VIEW is not enough.

    Raises:
        HTTPException 404: Session no longer exists.
        HTTPException 403: Caller is not the session creator.
    """
    session_manager = get_session_manager()
    try:
        session_info = session_manager.get_session(session_id)
    except SessionNotFoundError:
        raise HTTPException(status_code=404, detail="Request not found")

    current_user = get_current_user()
    if not current_user or session_info.get("created_by") != current_user:
        raise HTTPException(
            status_code=403,
            detail="Conversations are private. Only the session creator can view chat events.",
        )


def _apply_org_default_style_source(
    agent_config_data: dict,
    *,
    client_set_fields: frozenset[str] = frozenset(),
) -> None:
    """Fill in the org-default style SOURCE for a new session, in place.

    Precedence (product decision): an org-default DESIGN SYSTEM outranks the
    legacy default slide style. A design system is the richer, more specific
    instruction, and seeding both would inject two competing style sources into
    the same prompt — so when a default design system resolves, the slide-style
    default is deliberately NOT applied.

    Only ever fills a GAP, where "gap" means a field the CLIENT DID NOT SEND.
    *client_set_fields* is the request's ``model_fields_set``, so an explicit
    ``null`` is a choice ("no style source") and is left alone, while an omitted
    key is seeded. Value inspection cannot tell those apart — both read as
    ``None`` — which is why presence is passed in rather than inferred.
    ``template_id`` is untouched: it is session-scoped, a session-creating
    request's own pin is dropped (see ``_without_template_pin``), and the only pin
    seeded is the design system's default template (``_with_default_template_pin``).
    """
    # An explicit style choice closes BOTH slots. A user who picked a slide style
    # must not also get a brand layered over it, and one who explicitly cleared
    # the style ("no style source") must not have a design system substituted for
    # it — that was the original defect, in the other direction.
    if "slide_style_id" in client_set_fields:
        return
    if agent_config_data.get("design_system_id") is not None:
        return

    # The DS slot may be closed BY CHOICE (explicit null) while the style slot is
    # still unspecified; the DS default is then off the table but the legacy style
    # default may still fill the slot the client never mentioned.
    design_system_chosen = "design_system_id" in client_set_fields
    if not design_system_chosen:
        default_ds_id = get_default_design_system_id()
        if default_ds_id is not None:
            agent_config_data["design_system_id"] = default_ds_id
            return
    default_style_id = get_default_slide_style_id()
    if default_style_id is not None:
        agent_config_data["slide_style_id"] = default_style_id


def _apply_genie_one_default(
    agent_config_data: dict,
    *,
    client_set_fields: frozenset[str] = frozenset(),
) -> None:
    """Add Genie One to a new session's tools when an admin turned that on, in place.

    The same gap rule as :func:`_apply_org_default_style_source`: a ``tools`` list
    the client sent is its decision (the browser adds the pill itself, and a user
    who removed it sends ``[]``), so only a request that never mentioned ``tools``
    is seeded.
    """
    if "tools" in client_set_fields:
        return
    if not get_genie_one_default():
        return
    tools = list(agent_config_data.get("tools") or [])
    if not any(t.get("type") == "genie_one" for t in tools):
        tools.append(GenieOneTool().model_dump())
    agent_config_data["tools"] = tools


def apply_new_deck_tool_defaults(
    agent_config_data: dict,
    *,
    client_set_fields: frozenset[str] = frozenset(),
) -> None:
    """Seed a new deck's tool defaults, in place. The one place a new-deck tool default goes.

    Shared by the browser's new-session path and MCP's ``create_deck`` so both
    start a deck with the same tools. Today that is the admin's Genie One default.
    """
    _apply_genie_one_default(agent_config_data, client_set_fields=client_set_fields)


def _pointed_elements(stage_slide: Optional[dict], elements) -> Optional[list]:
    """The elements to carry for this turn, as plain dicts, or None.

    Carried only when something was pointed at AND the stage slide has a
    ``slide_id``; an empty list counts as nothing.  Items may be ``StageElement``
    models (a route) or dicts (already dumped).
    """
    if not elements or not stage_slide or not stage_slide.get("slide_id"):
        return None
    # ``name`` is the chat chip's alone (``_pointed_metadata``): the graph never sees it.
    return [
        {k: v for k, v in e.items() if k != "name"}
        if isinstance(e, dict)
        else e.model_dump(exclude={"name"})
        for e in elements
    ]


def _pointed_metadata(stage_slide: Optional[dict], elements) -> Optional[dict]:
    """The chat chip's metadata for the user's row, or None when nothing was pointed.

    ``names`` (one per label, ``""`` for a nameless element) is stored only when at
    least one element has a name, so a row from a client that sends none is as before.
    """
    pointed = _pointed_elements(stage_slide, elements)
    if pointed is None:
        return None
    chip: dict = {
        "slide_number": stage_slide["slide_number"],
        "labels": [e["label"] for e in pointed],
    }
    names = [
        (e.get("name") if isinstance(e, dict) else getattr(e, "name", "")) or ""
        for e in elements
    ]
    if any(names):
        chip["names"] = names
    return {"pointed": chip}


def _maybe_create_session(request: ChatRequest, session_manager) -> bool:
    """Create a session if request.session_id is missing, or sync agent_config if provided.

    Mutates request.session_id in place.
    Returns True if a new session was created, False otherwise.
    """
    from src.api.schemas.agent_config import AgentConfig

    # Parse the client's agent_config, distinguishing three different things that
    # truthiness conflates: NOT SENT (None), sent-but-empty, and sent with keys.
    # ``if request.agent_config:`` treated ``{}`` as not-sent — so ``{}`` got the
    # org default seeded while ``{"tools": []}``, which expresses exactly the same
    # thing, did not. Presence is a property of the REQUEST, never of a value.
    config_sent = request.agent_config is not None
    explicit_config = None
    # Which style keys the client GENUINELY SET. Pydantic's ``model_fields_set``
    # records the keys present in the payload, so an explicit ``null`` counts as
    # set while an omitted key does not — a distinction no inspection of the
    # defaulted VALUE can make (both read as None).
    client_set_fields: frozenset[str] = frozenset()
    if config_sent:
        config = AgentConfig.model_validate(request.agent_config)
        # ONE style authority, enforced by the SHARED chokepoint rather than a
        # second copy of the rule here. Exclusivity used to be applied only on the
        # agent-config PUT, so this path — which validates the client's config and
        # then persists the DUMPED DICT directly, on both the create and the
        # existing-session sync branch — happily stored BOTH slide_style_id and
        # design_system_id while generation silently applied design-system
        # precedence: a stored row that disagreed with the deck it produced. Now
        # that MCP sets design_system_id, that is a real caller shape.
        #
        # Restating the rule locally is what keeps reopening this class, so this
        # calls the same helper the PUT does and inherits its semantics:
        # NORMALISE to design-system-wins, never 422 (a 422 would wedge legacy
        # both-set rows on every save — the regression that already happened once).
        #
        # Applied to the parsed model BEFORE the dump, so every downstream branch
        # (create, client-generated-id create, existing-session sync) writes an
        # already-exclusive config; no branch can be added later that skips it.
        # There is no reference validation on this path to order against — chat
        # never clears a dangling pin — so the PUT's "validate first" ordering
        # constraint does not apply here.
        normalize_style_source_exclusivity(config, session_id=request.session_id)
        explicit_config = config.model_dump()
        client_set_fields = frozenset(config.model_fields_set)

    agent_config_data = explicit_config or AgentConfig().model_dump()

    def _seeded_for_new_session(config_data: dict) -> dict:
        """The org-default style source, applied ONLY when creating a session.

        Default seeding is a NEW-SESSION default. It used to run here for every
        request, before the branch on ``request.session_id`` below, with two
        consequences: an EXISTING session whose config was explicitly null got
        rewritten to the org default and PERSISTED — silently discarding a saved
        "Design System = None" — and an org-default change became retroactive to
        old sessions instead of session-isolated.

        Seeding is per-FIELD, not per-request: a style key the client actually
        sent is that client's decision (including an explicit ``null``, i.e. "no
        style source") and is never overwritten, while a key the client never
        mentioned is a genuine gap the org default may fill. This is why a config
        carrying only ``tools`` still gets a style source seeded — it expressed no
        opinion about one — and why a config sending ``slide_style_id: null``
        keeps that null.

        See ``TestNewSessionSeedingTruthTable`` for the full documented table.
        The admin's Genie One default fills a ``tools`` gap the same way.
        """
        seeded = dict(config_data)
        _apply_org_default_style_source(seeded, client_set_fields=client_set_fields)
        apply_new_deck_tool_defaults(seeded, client_set_fields=client_set_fields)
        return seeded

    def _without_template_pin(config_data: dict) -> dict:
        """Session-CREATING requests never seed a template pin.

        template_id is session-scoped: a pin is chosen IN a session (via the
        agent-config PUT, or a chat sync onto an EXISTING session). A pin
        arriving on the request that CREATES the session can only be another
        surface's in-memory carryover (the new-session race), so it is
        dropped; the design system and everything else carries over as
        configured.
        """
        if config_data.get("template_id") is None:
            return config_data
        return {**config_data, "template_id": None}

    def _with_default_template_pin(config_data: dict) -> dict:
        """Pin the design system's default template on a new session.

        Runs AFTER ``_without_template_pin``: the carried-over pin is dropped, and
        the only pin a creating request seeds is the server-resolved default of
        the session's own design system. The frontend adopts it from the
        session's stored config, so the picker shows it and the user can change
        it. No default template -> no pin, as before.
        """
        design_system_id = config_data.get("design_system_id")
        if design_system_id is None or config_data.get("template_id") is not None:
            return config_data
        template_id = get_default_template_id(design_system_id)
        if template_id is None:
            return config_data
        return {**config_data, "template_id": template_id}

    if request.session_id:
        # Existence is independent of agent_config presence. A supplied browser
        # ID that has not been persisted yet is still a creation boundary and
        # must take the same message-aware graph-release lock as a generated ID.
        try:
            session_manager.get_session(request.session_id)
        except SessionNotFoundError:
            current_user = get_current_user()
            session_manager.create_session(
                session_id=request.session_id,
                agent_config=_with_default_template_pin(
                    _without_template_pin(_seeded_for_new_session(agent_config_data))
                ),
                created_by=current_user,
                graph_capable=True,
            )
            logger.info(
                "Created session from client-generated ID",
                extra={"session_id": request.session_id},
            )
            return True
        except Exception as e:
            logger.warning(f"Failed to load session before agent_config sync: {e}")
            return False

        # The row exists. Sync config only when the client supplied it.
        if explicit_config:
            try:
                # Session exists — update agent_config via DB
                from src.core.database import get_db_session
                from src.database.models import UserSession

                with get_db_session() as db:
                    session = db.query(UserSession).filter(
                        UserSession.session_id == request.session_id
                    ).first()
                    if session:
                        from src.services import htmlit_deck

                        # A Legacy deck never keeps the html-it row. An unlocked
                        # deck sent with deck_mode "legacy" counts as Legacy: the
                        # lock runs later in this same request.
                        owner = get_session_manager()._get_deck_owner_session(db, session)
                        agent_config_data = htmlit_deck.strip_for_legacy(
                            agent_config_data, owner.deck_mode or request.deck_mode, db
                        )
                        session.agent_config = agent_config_data
                        logger.info(
                            "Synced agent_config from chat request",
                            extra={"session_id": request.session_id},
                        )
            except Exception as e:
                logger.warning(f"Failed to sync agent_config: {e}")
        return False

    current_user = get_current_user()
    session = session_manager.create_session(
        agent_config=_with_default_template_pin(
            _without_template_pin(_seeded_for_new_session(agent_config_data))
        ),
        created_by=current_user,
        graph_capable=True,
    )
    request.session_id = session["session_id"]
    return True


@router.post("/chat/stream")
async def send_message_streaming(
    request: ChatRequest,
    db: DBSession = Depends(get_db),
) -> StreamingResponse:
    """Send a message and receive real-time streaming updates via SSE.

    If session_id is not provided, a new session is created and a
    SESSION_CREATED event is emitted as the first SSE event.

    This endpoint yields Server-Sent Events as the agent executes:
    - session_created: New session was created (includes session_id)
    - assistant: LLM text responses
    - tool_call: Tool invocation started
    - tool_result: Tool returned result
    - error: Error occurred
    - complete: Generation finished with final slides

    Requires CAN_EDIT or higher permission on the session.

    Args:
        request: Chat request with optional session_id and message

    Returns:
        StreamingResponse with SSE events

    Raises:
        HTTPException: 403 if no permission, 409 if session busy
    """
    logger.info(
        "Received streaming chat request",
        extra={
            "message_length": len(request.message),
            "session_id": request.session_id,
        },
    )

    # Check permission before processing
    _check_chat_permission(request.session_id, db)

    # AISEC-248: block prompt-injection attempts in inbound user input
    _reject_if_injection(request.message)
    _blank_injected_stage_text(request)

    session_manager = get_session_manager()
    current_user = get_current_user()

    # Create session on the fly if none provided
    try:
        created = await asyncio.to_thread(_maybe_create_session, request, session_manager)
    except ActiveGraphReleaseUnavailableError as e:
        raise HTTPException(
            status_code=503,
            detail="No active Graph Release available",
        ) from e
    new_session_id = request.session_id if created else None

    # Acquire session lock to prevent concurrent modifications
    locked = await asyncio.to_thread(
        session_manager.acquire_session_lock,
        request.session_id,
    )
    if not locked:
        raise HTTPException(
            status_code=409,
            detail="Session is currently processing another request. Please wait.",
        )

    # The user message is saved BEFORE the engine is resolved: the resolver
    # reads the deck's owner column, which this save locks atomically with the
    # message.  Nothing has started streaming yet, so every failure here must
    # release the lock taken above itself.
    try:
        session_data = await asyncio.to_thread(
            session_manager.get_session, request.session_id
        )
        is_first_message = session_data.get("message_count", 0) == 0
        await asyncio.to_thread(
            session_manager.add_user_message,
            request.session_id,
            request.message,
            message_type="user_input",
            requested_deck_mode=request.deck_mode,
            metadata=_pointed_metadata(
                request.stage_slide.model_dump() if request.stage_slide else None,
                request.stage_elements,
            ),
        )
    except SessionNotFoundError as e:
        await asyncio.to_thread(session_manager.release_session_lock, request.session_id)
        raise HTTPException(
            status_code=404,
            detail=f"Session not found: {request.session_id}",
        ) from e
    except DeckModeLockedError as e:
        await asyncio.to_thread(session_manager.release_session_lock, request.session_id)
        raise _deck_mode_locked(e) from e
    except ActiveGraphReleaseUnavailableError as e:
        await asyncio.to_thread(session_manager.release_session_lock, request.session_id)
        raise HTTPException(
            status_code=503,
            detail="No active Graph Release available",
        ) from e
    except Exception as e:
        await asyncio.to_thread(session_manager.release_session_lock, request.session_id)
        logger.error(f"Failed to save streaming chat message: {e}")
        raise HTTPException(status_code=500, detail="Internal server error") from e

    # ws4d D2 — the engine for this turn is resolved HERE, in the chat route,
    # and passed down.  Not in send_message_streaming and not in the job queue:
    # MCP's create_deck and edit_deck enter through enter_chat_turn and drain
    # through the same worker as POST /chat/async, so the choice of engine is made
    # at Enter, never downstream of enqueue_job.  Resolution reads the database,
    # so it runs off the event loop.
    #
    # FAIL CLOSED (#271 C24/C47): a failure to resolve is a 503, never a silent
    # monolith turn.  The response has not started, so the SSE generator's
    # `finally` below will never run: release the lock taken above HERE.
    try:
        engine_mode = await asyncio.to_thread(
            resolve_engine_mode_or_unavailable, request.session_id
        )
    except PersistedConfigurationUnavailableError as e:
        await asyncio.to_thread(
            session_manager.release_session_lock,
            request.session_id,
        )
        raise _engine_mode_unavailable() from e

    # Graph-only: the stage snapshot is forwarded only on the graph engine; a
    # Legacy (monolith) turn gets None even if a caller supplied one.
    stage_slide = (
        request.stage_slide.model_dump()
        if request.stage_slide and engine_mode == "graph"
        else None
    )

    # Graph-only, like the stage: a Legacy turn forwards no pointed elements.
    stage_elements = (
        _pointed_elements(stage_slide, request.stage_elements)
        if engine_mode == "graph"
        else None
    )

    async def generate_events() -> AsyncGenerator[str, None]:
        """Generate SSE events from the chat service."""
        import queue
        import threading

        # Emit SESSION_CREATED event first if we just created a session
        if new_session_id:
            session_created_event = StreamEvent(
                type=StreamEventType.SESSION_CREATED,
                session_id=new_session_id,
            )
            yield session_created_event.to_sse()

        event_queue: queue.Queue = queue.Queue()
        error_holder: list = []

        # Capture context BEFORE starting thread to preserve user auth
        ctx = contextvars.copy_context()

        def run_streaming():
            """Run streaming in a separate thread, pushing events to queue."""
            try:
                chat_service = get_chat_service()
                for event in chat_service.send_message_streaming(
                    session_id=request.session_id,
                    message=request.message,
                    slide_context=request.slide_context.model_dump()
                    if request.slide_context
                    else None,
                    image_ids=request.image_ids,
                    engine_mode=engine_mode,
                    is_first_message_override=is_first_message,
                    user_message_persisted=True,
                    # Graph-only: a Legacy turn forwards no stage.
                    stage_slide=stage_slide,
                    stage_elements=stage_elements,
                ):
                    event_queue.put(event)
            except Exception as e:
                error_holder.append(e)
            finally:
                event_queue.put(None)  # Signal completion

        # Start streaming thread with context preserved
        thread = threading.Thread(target=lambda: ctx.run(run_streaming), daemon=True)
        thread.start()

        pinned_graph_configuration_error_emitted = False

        try:
            # Yield events as they arrive
            while True:
                # Use asyncio to check queue without blocking event loop
                event = await asyncio.to_thread(event_queue.get)
                if event is None:
                    break
                if is_pinned_graph_configuration_error_event(event):
                    pinned_graph_configuration_error_emitted = True
                yield event.to_sse()

            # Check for errors after completion
            if error_holder:
                error = error_holder[0]
                if isinstance(error, UnsafeContentError):
                    error_event = StreamEvent(
                        type=StreamEventType.ERROR,
                        error="The generated slides were blocked for containing "
                              "disallowed content (external network/resource access).",
                    )
                elif isinstance(error, SessionNotFoundError):
                    error_event = StreamEvent(
                        type=StreamEventType.ERROR,
                        error=f"Session not found: {request.session_id}",
                    )
                elif (
                    isinstance(error, PersistedRuntimeError)
                    and pinned_graph_configuration_error_emitted
                ):
                    return
                else:
                    logger.error(f"Streaming chat request failed: {error}", exc_info=True)
                    error_event = StreamEvent(
                        type=StreamEventType.ERROR,
                        error=f"Failed to process message: {str(error)}",
                    )
                yield error_event.to_sse()

        finally:
            await asyncio.to_thread(
                session_manager.release_session_lock,
                request.session_id,
            )

    return StreamingResponse(
        generate_events(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",  # Disable nginx buffering
        },
    )



async def enter_chat_turn(
    *,
    session_id: str,
    message: str,
    requested_deck_mode: Optional[str],
    slide_context: Optional[dict] = None,
    image_ids: Optional[list[str]] = None,
    stage_slide: Optional[dict] = None,
    stage_elements: Optional[list] = None,
    extra_payload: Optional[dict] = None,
) -> EnteredTurn:
    """Enter one async chat turn: from the session lock to the queued job.

    The caller has already checked permission, screened the message and made
    the session.  An Agent deck's turn is all-or-nothing.  The engine is decided
    read-only first; on the graph, Enter (under the deck row's lock) refuses
    while a failed restore is pending or an arc review holds the deck, and
    otherwise takes the generation snapshot BEFORE the user message.  Any
    failure after that rolls the turn back.  A Legacy deck's turn never touches
    the snapshot.

    The job payload is ``extra_payload`` overlaid by the turn's own keys, so
    ``extra_payload`` can add keys but never replace one.  ``stage_slide``
    reaches only a graph turn, and so do ``stage_elements`` (which also need a
    ``stage_slide`` that carries a ``slide_id``).

    Every failure is cleaned up here (lock release, the request's error mark,
    rollback or discard) and then raised for the caller to answer:
    ``SessionBusyError`` (nothing was written), ``GenerationRefusedError``,
    ``EngineRaceError``, ``SessionNotFoundError``, ``EngineModeUnresolvedError``
    (its ``__cause__`` is the resolver's error), ``DeckModeLockedError``,
    ``ActiveGraphReleaseUnavailableError``, or the original error.
    """
    session_manager = get_session_manager()
    current_user = get_current_user()

    # Check session lock first
    locked = await asyncio.to_thread(
        session_manager.acquire_session_lock, session_id
    )
    if not locked:
        raise SessionBusyError()

    request_id = None
    # Set only once the bind succeeded: a release matched on an id the lock was
    # never bound to would leave it held, so before then release unconditionally.
    lock_owner = None
    # True from the moment an Agent deck's Enter committed its generation
    # snapshot until it is discarded: a failure in between rolls the turn back.
    snapshot_taken = False
    # A rollback whose restore failed (or that could not run) keeps the deck
    # locked to this request until the orphan sweep restores it, so the exits
    # below must not release the lock.
    keep_lock = False

    async def release_lock() -> None:
        if not keep_lock:
            await asyncio.to_thread(
                session_manager.release_session_lock, session_id, lock_owner
            )

    try:
        # Create request record
        request_id = await asyncio.to_thread(
            session_manager.create_chat_request,
            session_id,
            current_user,
        )
        # Record which request owns the lock, so a stale release cannot free a
        # newer request's lock.
        await asyncio.to_thread(
            session_manager.bind_session_lock, session_id, request_id
        )
        lock_owner = request_id

        # The engine this turn will run on, decided READ-ONLY before anything is
        # written: only an Agent deck's (graph) turn takes a snapshot, and it must
        # take it before the user message locks the deck mode.  The deck owner's
        # stored Deck Mode decides or, on a deck not locked yet, the mode this
        # message asks for.  A failed read fails closed, as resolution does.
        try:
            stored_deck_mode = await asyncio.to_thread(
                session_manager.get_deck_mode, session_id
            )
        except SessionNotFoundError:
            raise
        except Exception as e:
            logger.error(
                "Deck-mode read at Enter failed; failing the turn closed",
                extra={"session_id": session_id, "error_class": type(e).__name__},
            )
            raise EngineModeUnresolvedError() from e
        entered_engine = engine_mode_for_deck_mode(stored_deck_mode or requested_deck_mode)

        if entered_engine == "graph":
            await asyncio.to_thread(
                session_manager.begin_generation, session_id, request_id
            )
            snapshot_taken = True

        try:
            # Capture first-message flag BEFORE persisting the user message,
            # because saving the message increments message_count.
            session_data = await asyncio.to_thread(
                session_manager.get_session, session_id
            )
            is_first_message = session_data.get("message_count", 0) == 0

            # Persist user message (locks the deck's mode atomically with it)
            await asyncio.to_thread(
                session_manager.add_user_message,
                session_id,
                message,
                message_type="user_query",
                request_id=request_id,
                requested_deck_mode=requested_deck_mode,
                metadata=_pointed_metadata(stage_slide, stage_elements),
            )

            # ws4d D2 — resolved AFTER the user message is persisted just above,
            # because resolve_engine_mode reads the deck owner's `deck_mode`
            # column, which that save locks: on turn 1 the column has to be set
            # already or a legacy first message would resolve to the NULL default
            # (graph) engine.
            #
            # FAIL CLOSED (#271 C24/C47): a failure of THIS call (and only this
            # call) becomes `EngineModeUnresolvedError`, which the clause below
            # re-raises after releasing the lock, for the caller to answer with a
            # 503 (not the generic 500).  On a Legacy deck the chat_requests row
            # and the user message persisted above stay; an Agent deck's Enter is
            # rolled back first.
            try:
                engine_mode = await asyncio.to_thread(
                    resolve_engine_mode_or_unavailable, session_id
                )
            except PersistedConfigurationUnavailableError as e:
                raise EngineModeUnresolvedError() from e

            # Only a concurrent first message (another person's, on a shared
            # deck) can lock the deck to another mode between the two decisions.
            if snapshot_taken and engine_mode != "graph":
                # The turn runs on the monolith: drop the snapshot, never restore
                # it (that would undo the other message's lock), even if this
                # fails (then the request is ended and the answer is a 500).
                snapshot_taken = False
                await _discard_snapshot_or_end_request(session_manager, request_id)
            elif not snapshot_taken and engine_mode == "graph":
                # Fail closed: a graph turn never runs without a snapshot.
                await asyncio.to_thread(
                    session_manager.abandon_chat_request, request_id, ENGINE_RACE_CODE
                )
                raise EngineRaceError()

            # Queue for processing
            await enqueue_job(
                request_id,
                {
                    **(extra_payload or {}),
                    "session_id": session_id,
                    "message": message,
                    "slide_context": slide_context,
                    "is_first_message": is_first_message,
                    "image_ids": image_ids,
                    # `engine_mode`, NEVER `mode`: an older payload's `mode` was a
                    # generate/edit flag whose values are neither "graph" nor
                    # "monolith". MCP sends no `mode` key.
                    "engine_mode": engine_mode,
                    # Graph-only: None on a Legacy turn, even if one was supplied.
                    "stage_slide": stage_slide if engine_mode == "graph" else None,
                    # Graph-only too; always present, None when nothing was pointed.
                    "stage_elements": (
                        _pointed_elements(stage_slide, stage_elements)
                        if engine_mode == "graph"
                        else None
                    ),
                },
            )
        except DeckModeLockedError:
            # Nothing was saved, and another first message locked the mode (or
            # this message asked for a different one): rolling back would undo
            # that other lock and its pins, so the snapshot is only dropped (C9).
            # A discard that raises ends the request and answers 500 (C13).
            if snapshot_taken:
                await _discard_snapshot_or_end_request(session_manager, request_id)
            raise
        except Exception:
            if snapshot_taken:
                outcome = await _roll_back_failed_enter(request_id)
                # A failed restore keeps the deck locked for its retry.  So does a
                # rollback that could not run at all (None): the request is still
                # pending with its active snapshot, and the lock stays bound to it
                # so no new turn starts before the orphan sweep rolls it back.
                keep_lock = outcome is None or outcome is RollbackResult.RESTORE_FAILED
            raise

        return EnteredTurn(request_id=request_id, engine_mode=engine_mode)

    except GenerationRefusedError as e:
        # Refused before the snapshot: nothing else was written.
        await release_lock()
        await _mark_chat_request_error(session_manager, request_id, e.reason)
        raise
    except EngineRaceError:
        await release_lock()
        raise
    except SessionNotFoundError:
        await release_lock()
        raise
    except EngineModeUnresolvedError:
        await release_lock()
        raise
    except DeckModeLockedError:
        await release_lock()
        await _mark_chat_request_error(session_manager, request_id, DECK_MODE_LOCKED_CODE)
        raise
    except ActiveGraphReleaseUnavailableError:
        await release_lock()
        # A rollback whose restore failed already marked the request with the
        # restore-pending copy; that must not be overwritten.
        if not keep_lock:
            await _mark_chat_request_error(
                session_manager, request_id, "no_active_graph_release"
            )
        raise
    except Exception:
        # Release lock on failure
        await release_lock()
        raise


@router.post("/chat/async")
async def submit_chat_async(
    request: ChatRequest,
    db: DBSession = Depends(get_db),
):
    """Submit a chat request for async processing (polling-based).

    If session_id is not provided, a new session is created automatically.

    Use this endpoint when SSE streaming is not available (e.g., Databricks Apps
    behind a reverse proxy with connection timeouts).

    Requires CAN_EDIT or higher permission on the session.

    Flow:
    1. POST /api/chat/async -> returns request_id (and session_id if created)
    2. Poll GET /api/chat/poll/{request_id} until status is completed/error

    An Agent deck's turn is all-or-nothing.  The engine is decided read-only
    first; on the graph, Enter (under the deck row's lock) refuses while a failed
    restore is pending or an arc review holds the deck, and otherwise takes the
    generation snapshot BEFORE the user message.  Any failure after that rolls
    the turn back before the usual error answer.  A Legacy deck's turn never
    touches the snapshot and takes the path it always has.

    Args:
        request: Chat request with optional session_id and message

    Returns:
        Dictionary with request_id, status, and session_id (if created)

    Raises:
        HTTPException: 403 if no permission, 409 if session busy, a restore is
            pending, an arc review is running or the deck's engine changed
            under the message
    """
    logger.info(
        "Received async chat request",
        extra={
            "message_length": len(request.message),
            "session_id": request.session_id,
        },
    )

    # Check permission before processing
    await asyncio.to_thread(
        _check_chat_permission, request.session_id, db, gate_owner_on_generation=True
    )
    _reject_if_injection(request.message)
    _blank_injected_stage_text(request)

    session_manager = get_session_manager()

    # Create session on the fly if none provided
    try:
        created = await asyncio.to_thread(_maybe_create_session, request, session_manager)
    except ActiveGraphReleaseUnavailableError as e:
        raise HTTPException(
            status_code=503,
            detail="No active Graph Release available",
        ) from e
    new_session_id = request.session_id if created else None

    set_entrypoint("app")
    try:
        entered = await enter_chat_turn(
            session_id=request.session_id,
            message=request.message,
            requested_deck_mode=request.deck_mode,
            slide_context=(
                request.slide_context.model_dump() if request.slide_context else None
            ),
            image_ids=request.image_ids,
            stage_slide=request.stage_slide.model_dump() if request.stage_slide else None,
            stage_elements=(
                [e.model_dump() for e in request.stage_elements]
                if request.stage_elements
                else None
            ),
        )
    except SessionBusyError:
        raise HTTPException(
            status_code=409,
            detail="Session is already processing a request",
        ) from None
    except GenerationRefusedError as e:
        if e.reason == GenerationRefusedError.GENERATION_IN_FLIGHT:
            # Another Enter on this deck won the deck lock: the same answer as
            # the holder gate this one passed just before that Enter committed.
            from src.services.identity_provider import resolve_display_name

            name = await asyncio.to_thread(resolve_display_name, e.holder)
            raise HTTPException(
                status_code=423, detail=f"Session is locked by {name}"
            ) from e
        raise HTTPException(
            status_code=409, detail=_GENERATION_REFUSED_DETAILS[e.reason]
        ) from e
    except EngineRaceError as e:
        raise HTTPException(status_code=409, detail=ENGINE_RACE_DETAIL) from e
    except SessionNotFoundError as e:
        raise HTTPException(
            status_code=404,
            detail=f"Session not found: {request.session_id}",
        ) from e
    except EngineModeUnresolvedError as e:
        raise _engine_mode_unavailable() from e.__cause__
    except DeckModeLockedError as e:
        raise _deck_mode_locked(e) from e
    except ActiveGraphReleaseUnavailableError as e:
        raise HTTPException(
            status_code=503,
            detail="No active Graph Release available",
        ) from e
    except Exception as e:
        logger.error(f"Failed to submit async chat: {e}")
        raise HTTPException(status_code=500, detail="Internal server error")

    result = {"request_id": entered.request_id, "status": "pending"}
    if new_session_id:
        result["session_id"] = new_session_id
    return result


@router.get("/chat/poll/{request_id}")
async def poll_chat(
    request_id: str,
    after_message_id: int = Query(default=0, description="Return messages after this ID"),
    slide_cursor: int = Query(
        default=0, description="Lowest slide position not yet delivered"
    ),
    revisions_after: Optional[float] = Query(
        default=None,
        ge=0,
        le=4102444800,  # 2100-01-01: utcfromtimestamp overflows far beyond this
        allow_inf_nan=False,
        description="The previous response's revision_mark; omit on the first poll",
    ),
):
    """Poll for chat request status, new messages, and newly released slides.

    Returns the current request status, any new messages since the last poll
    (based on after_message_id), and any slides the reorder buffer has released
    since ``slide_cursor``.

    **The slides do NOT come through ``msg_to_stream_event``.**  ws4d D3 does not
    persist slide-ready as a ``SessionMessage``: that converter returns a fixed
    message projection that carries no slide payload, with nowhere to put
    ``position``/``html``/``scripts``, so a
    converter that learned the type still could not carry the data — and build
    mechanics in the transcript pollute a view that is now user-visible and
    clearable.  This reads **committed rows** instead, via
    ``SessionManager.slides_since_cursor``, which is the same reorder-buffer prefix
    rule the graph applies to state on the SSE transport.

    Args:
        request_id: Request ID from submit_chat_async
        after_message_id: Return messages with ID greater than this
        slide_cursor: Lowest slide position the caller has NOT been sent.  ``0``
            (the default) asks for every released slide.  Positions are 0-based,
            so this is inclusive — unlike ``after_message_id``, whose ids start
            at 1.  Hand back the ``slide_cursor`` from the previous response.
        revisions_after: The previous response's ``revision_mark``.  A slide's
            builder draft is committed before its review, so a slide the client
            already holds can be replaced later in the turn; ``slide_revisions``
            carries those replacements (positions below ``slide_cursor`` whose
            row changed since the mark).  The client replaces by position.

    Returns:
        Dictionary with status, events, last_message_id, result, error, slides,
        slide_cursor, slide_revisions, revision_mark, turn_progress and
        rollback.  ``status`` may be ``"cancelled"`` (a stopped turn).

    Raises:
        HTTPException: 404 if request not found, 403 if caller is not the
            session creator
    """
    session_manager = get_session_manager()
    # Taken BEFORE any read, so a row rewritten while this poll runs is newer
    # than the mark the client hands back and is returned on the next poll.
    revision_mark = time.time()

    # SDR-4437 (chat-poll IDOR): a request_id must not grant access to another
    # user's chat events/result. ChatRequest rows are session-bound — resolve
    # the session and require the caller to be its creator (F-CR-31: same
    # privacy rule as /messages; deck CAN_VIEW must not expose chat events).
    session_id = await asyncio.to_thread(
        session_manager.get_session_id_for_request, request_id
    )
    if session_id is None:
        raise HTTPException(status_code=404, detail="Request not found")
    await asyncio.to_thread(_require_chat_request_owner, session_id)

    chat_request = await asyncio.to_thread(
        session_manager.get_chat_request, request_id
    )

    if not chat_request:
        raise HTTPException(status_code=404, detail="Request not found")

    messages = await asyncio.to_thread(
        session_manager.get_messages_for_request, request_id, after_message_id
    )

    # Exclude the user's own message from the streamed events. It is persisted
    # under this request_id (so it appears here), but the frontend already shows
    # it optimistically when sent. Echoing it back would render the user's own
    # text as an instant "AI Assistant" response. Only stream assistant/tool
    # activity generated during processing.
    events = [
        session_manager.msg_to_stream_event(m)
        for m in messages
        if m["role"] != "user"
    ]
    if (
        chat_request["status"] == "error"
        and chat_request.get("error_message") == PINNED_GRAPH_CONFIGURATION_ERROR
    ):
        events.append(pinned_graph_configuration_error_event_payload())

    # ws4d D3 — incremental slides on the polling transport.  Projected into an
    # explicit response shape rather than returned as-is: the row query knows
    # about columns this endpoint has no business shipping, and the four keys
    # below are the contract ws4e consumes.  An edit turn releases every committed
    # row, the slides it never touched too, so each html drops the handle memory
    # its saves left (handle_memory), which never leaves the server.
    released_slides = [
        {
            "position": row["position"],
            "html": strip_handle_memory(row["html"]),
            "scripts": row["scripts"],
            "agent": row["agent"],
        }
        for row in await asyncio.to_thread(
            session_manager.slides_since_cursor, session_id, slide_cursor
        )
    ]

    slide_revisions = [
        {
            "position": row["position"],
            "html": strip_handle_memory(row["html"]),
            "scripts": row["scripts"],
            "agent": row["agent"],
        }
        for row in await asyncio.to_thread(
            session_manager.slide_revisions_since,
            session_id,
            slide_cursor,
            revisions_after,
        )
    ]

    # Live page-number tokens: the count is the persisted spec's slide count (the
    # deck's slide_count is stale mid-build).  Read it once, and only when some
    # row carries a token, so a legacy deck's 3-second poll costs nothing extra.
    _all_rows = [*released_slides, *slide_revisions]
    _token_rows = [r for r in _all_rows if "{{slide:" in (r["html"] or "")]
    if _token_rows:
        count = None
        try:
            from src.api.services.deck_level_writer import read_deck_spec

            spec = await asyncio.to_thread(read_deck_spec, session_id)
            if spec and isinstance(spec.get("slides"), list):
                count = len(spec["slides"])
        except Exception:
            logger.warning("Could not read deck spec for page numbers", exc_info=True)
        if count is None:
            # No readable spec: highest released position + 1, so no literal
            # token ships.
            count = max(r["position"] for r in _all_rows) + 1
        for r in _token_rows:
            r["html"] = substitute_slide_numbers(r["html"], r["position"] + 1, count)

    # Brand assets after the page tokens, as the REST readers order them: one asset
    # read for every row this poll returns, and none when no row carries a handle.
    _asset_rows = [r for r in _all_rows if "{{ds-asset:" in (r["html"] or "")]
    if _asset_rows:
        from src.api.services.session_manager import resolve_streamed_ds_assets

        resolved = await asyncio.to_thread(
            resolve_streamed_ds_assets, session_id, [r["html"] for r in _asset_rows]
        )
        for r, html in zip(_asset_rows, resolved):
            r["html"] = html

    return {
        "status": chat_request["status"],
        "events": events,
        "last_message_id": messages[-1]["id"] if messages else after_message_id,
        "result": chat_request.get("result") if chat_request["status"] == "completed" else None,
        "error": chat_request.get("error_message") if chat_request["status"] == "error" else None,
        "slides": released_slides,
        # The next position NOT yet delivered.  Unchanged when nothing was
        # released, so a client that keeps handing this back never re-receives a
        # slide it already has.
        "slide_cursor": (
            released_slides[-1]["position"] + 1 if released_slides else slide_cursor
        ),
        "slide_revisions": slide_revisions,
        "revision_mark": revision_mark,
        # #319 — the graph turn's latest stage summary, read off this request's
        # row, so any worker serves the same value.  Null once the request is
        # terminal (a finished turn never shows a stale stage) and null for a
        # monolith turn, which never writes one.
        "turn_progress": (
            chat_request.get("turn_progress")
            if chat_request["status"] not in ("completed", "error", "cancelled")
            else None
        ),
        # How a stopped or failed Agent-deck turn ended ("rolled_back",
        # "kept_foreign_change", "restore_failed"), else null.
        "rollback": chat_request.get("rollback_outcome"),
    }


@router.post("/chat/cancel/{request_id}", response_model=CancelChatResponse)
async def cancel_chat(request_id: str):
    """Stop an Agent deck's async turn and roll it back to the moment Enter was pressed.

    Only the person who sent the message may stop it (the poll's owner rule:
    404 for an unknown request, 403 for anyone else).  The stop works through
    the database, so it reaches the turn whichever process runs it.

    Returns:
        ``{"outcome": "cancelled", "status": "cancelled"}`` once the turn is
        rolled back, or ``{"outcome": "already_finished", "status": <status>}``
        when it ended first (completed, failed or already stopped): the deck is
        then left as it is.

    A refused stop is a 409 whose body carries ``detail`` and ``outcome``:
    ``"not_stoppable"`` for a live turn with no snapshot (a Legacy deck's), and
    ``"refused_foreign_change"`` when someone else has edited the deck since
    Enter (the turn carries on).  A restore that fails is a 500, and the deck
    stays locked until a retry restores it.
    """
    session_manager = get_session_manager()

    session_id = await asyncio.to_thread(
        session_manager.get_session_id_for_request, request_id
    )
    if session_id is None:
        raise HTTPException(status_code=404, detail="Request not found")
    await asyncio.to_thread(_require_chat_request_owner, session_id)

    # The snapshot first, then the status: a turn that completes in between has
    # no snapshot AND a terminal status, so it is "already finished", never
    # "not stoppable".
    if not await asyncio.to_thread(has_generation_snapshot, request_id):
        chat_request = await asyncio.to_thread(session_manager.get_chat_request, request_id)
        if chat_request is None:
            raise HTTPException(status_code=404, detail="Request not found")
        if chat_request["status"] in LIVE_STATUSES:
            return JSONResponse(
                status_code=409,
                content={"detail": NOT_STOPPABLE_DETAIL, "outcome": "not_stoppable"},
            )

    # The rollback's own claim decides: a turn that is not live is not touched.
    result = await asyncio.to_thread(
        roll_back_generation,
        request_id,
        terminal_status="cancelled",
        error_message=None,
        refuse_on_foreign_change=True,
    )

    if result is RollbackResult.ROLLED_BACK:
        return CancelChatResponse(outcome="cancelled", status="cancelled")
    if result is RollbackResult.NOT_LIVE:
        chat_request = await asyncio.to_thread(session_manager.get_chat_request, request_id)
        return CancelChatResponse(
            outcome="already_finished",
            status=chat_request["status"] if chat_request else None,
        )
    if result is RollbackResult.REFUSED_FOREIGN_CHANGE:
        return JSONResponse(
            status_code=409,
            content={"detail": REFUSED_STOP_DETAIL, "outcome": "refused_foreign_change"},
        )
    if result is RollbackResult.NO_SNAPSHOT:
        # Its snapshot went between the check above and the claim: the request
        # was ended (cancelled) with nothing to restore.
        logger.warning(
            "Stopped a chat request whose snapshot had gone",
            extra={"request_id": request_id},
        )
        return CancelChatResponse(outcome="cancelled", status="cancelled")
    # RESTORE_FAILED: the request is marked and the deck stays locked for a retry.
    logger.error(
        "Stopping a generation failed",
        extra={"request_id": request_id, "rollback_result": result.value},
    )
    raise HTTPException(status_code=500, detail="Internal server error")
