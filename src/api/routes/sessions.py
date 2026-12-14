"""Session management endpoints.

Provides CRUD operations for managing user sessions with persistent storage.
All blocking database calls are wrapped with asyncio.to_thread to avoid blocking the event loop.

Session access is controlled by:
1. Being the session creator (created_by)
2. Having permission on the session's profile (CAN_VIEW, CAN_EDIT, CAN_MANAGE)
"""

import asyncio
import logging
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import HTMLResponse

from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from src.api.middleware.security_headers import HTMLIT_DECK_MARKER
from src.api.routes._authz import (
    _check_deck_permission_for_session,
    _require_conversation_creator,
    _require_session_access,
)
from src.api.schemas.requests import CreateSessionRequest, DuplicateSessionRequest
from src.api.services.chat_service import ArcReviewInFlightError, get_chat_service
from src.api.services.session_manager import (
    MessageNotFoundError,
    SessionAccessDeniedError,
    SessionNotFoundError,
    get_session_manager,
)
from src.api.services.usage_events import record_deck_retrieved
from src.core.database import get_db, get_db_session
from src.core.permission_context import get_permission_context
from src.core.user_context import get_current_user
from src.database.models.profile_contributor import PermissionLevel
from src.database.models.session import UserSession
from src.services.collaboration_history import (
    authorized_collaboration_root,
    get_collaboration_history,
)
from src.services import htmlit_deck
from src.services.conversation_pins import (
    ActiveGraphReleaseUnavailableError,
    ConversationGraphReleaseIntegrityError,
)
from src.services.permission_service import (
    VALID_DECK_GLOBAL_PERMISSIONS,
    get_permission_service,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/sessions", tags=["sessions"])

# Any holder of the session lock: a chat turn, or a slide operation (slides.py:187-195).
CONVERSATION_BUSY_DETAIL = (
    "Something is still running on this deck. "
    "Wait for it to finish, then try again."
)

# One text for every "no such message here" case (absent, another session's,
# not a user message, already hidden), so a 404 is no oracle for other ids.
MESSAGE_NOT_FOUND_DETAIL = "That message is not in this conversation."


class UpdateSessionRequest(BaseModel):
    """Optional body for PATCH /api/sessions/{session_id}."""

    title: Optional[str] = Field(None, description="Session/deck title")
    slide_count: Optional[int] = Field(None, ge=0, description="Deck slide count")


def _drop_knitted_html(deck_dict: dict) -> None:
    """Remove ``html_content`` from a deck dict bound for the browser.

    It is the whole deck knitted into one document, so it repeats every
    slide, the css and every image and font. On a real 18-slide deck it was
    1.56 MB of a 3.16 MB response, and no screen renders it. Server code that
    needs it reads ``SessionManager.get_slide_deck`` directly, which keeps it.
    Dropped before image substitution, so its placeholders are never resolved.
    """
    deck_dict.pop("html_content", None)


def _ensure_slides_key(deck_dict: dict) -> None:
    """Give a deck dict bound for the browser a ``slides`` list.

    ``SessionManager.get_slide_deck`` answers a deck row with no stored slides
    (an html-it deck, or a slides deck between its architecture turn and its
    first slide) without a ``slides`` key, and tests pin that key set. The
    browser's ``SlideDeck`` type makes ``slides`` non-optional, so the slides
    read adds the empty list here.
    """
    deck_dict.setdefault("slides", [])


def _substitute_deck_images(deck_dict: dict, session_id: str) -> None:
    """Substitute {{image:ID}} + {{ds-asset:ID}} placeholders in a deck dict with
    base64 data URIs.

    ds-asset resolution is scoped to the session's active design system so a
    foreign ``{{ds-asset:ID}}`` handle in the deck cannot disclose another
    system's asset bytes.
    """
    from src.api.services.chat_service import resolve_active_design_system_id
    from src.core.database import get_db_session
    from src.utils.ds_asset_utils import substitute_deck_dict_ds_assets
    from src.utils.handle_memory import strip_deck_handle_memory
    from src.utils.image_utils import substitute_deck_dict_images
    from src.utils.slide_number_tokens import substitute_deck_slide_numbers

    substitute_deck_slide_numbers(deck_dict)
    # The handles a slide's saves dropped are the server's alone (handle_memory).
    strip_deck_handle_memory(deck_dict)
    ds_id = resolve_active_design_system_id(session_id)
    with get_db_session() as db:
        substitute_deck_dict_images(deck_dict, db)
        substitute_deck_dict_ds_assets(deck_dict, db, design_system_id=ds_id)


@router.post("")
async def create_session(request: CreateSessionRequest = None):
    """Create a new session.

    The ``created_by`` field is set server-side from the authenticated user
    identity resolved by the middleware (never from the client request body).

    Args:
        request: Optional session creation parameters

    Returns:
        Created session info with session_id
    """
    request = request or CreateSessionRequest()
    current_user = get_current_user()

    if not current_user:
        raise HTTPException(status_code=401, detail="Authentication required")

    try:
        session_manager = get_session_manager()
        result = await asyncio.to_thread(
            session_manager.create_session,
            session_id=request.session_id,
            title=request.title,
            created_by=current_user,
            graph_capable=request.graph_capable,
        )

        logger.info(
            "Session created via API",
            extra={"session_id": result["session_id"], "created_by": current_user},
        )

        return result

    except ActiveGraphReleaseUnavailableError as e:
        logger.error(f"No active Graph Release available: {e}", exc_info=True)
        raise HTTPException(
            status_code=503,
            detail="No active Graph Release available",
        ) from e
    except Exception as e:
        logger.error(f"Failed to create session: {e}", exc_info=True)
        raise HTTPException(
            status_code=500,
            detail="Failed to create session",
        ) from e


@router.get("")
async def list_sessions(
    limit: int = Query(50, ge=1, le=100, description="Maximum sessions to return"),
    deck_only: bool = Query(
        False,
        description="When true, return only sessions that have a slide deck",
    ),
):
    """List sessions created by the current user (My Sessions).

    Sessions are scoped to the authenticated user only.
    Use /api/sessions/shared for sessions shared with you via profile access.

    Args:
        limit: Maximum number of sessions to return
        deck_only: When true, return only sessions with a slide deck

    Returns:
        List of session summaries with my_permission = CAN_MANAGE
    """
    current_user = get_current_user()

    if not current_user:
        raise HTTPException(status_code=401, detail="Authentication required")

    try:
        session_manager = get_session_manager()
        sessions = await asyncio.to_thread(
            session_manager.list_sessions,
            created_by=current_user,
            limit=limit,
            deck_only=deck_only,
        )
        
        # Add permission info (creator always has CAN_MANAGE)
        for session in sessions:
            session["my_permission"] = "CAN_MANAGE"

        return {"sessions": sessions, "count": len(sessions)}

    except Exception as e:
        logger.error(f"Failed to list sessions: {e}", exc_info=True)
        raise HTTPException(
            status_code=500,
            detail="Failed to list sessions",
        ) from e


@router.get("/shared")
async def list_shared_presentations(
    limit: int = Query(50, ge=1, le=100, description="Maximum presentations to return"),
    db: Session = Depends(get_db),
):
    """List presentations shared with the current user via deck_contributors or workspace global_permission.

    Returns presentation-only data from decks where the user has CAN_VIEW, CAN_EDIT,
    or CAN_MANAGE permission. Conversations (chat messages) are never exposed —
    contributors only see the slide decks.

    Args:
        limit: Maximum number of presentations to return

    Returns:
        List of presentation summaries with my_permission and slide metadata
    """
    ctx = get_permission_context()

    if not ctx:
        return {"presentations": [], "count": 0}

    try:
        perm_service = get_permission_service()
        shared_session_ids = perm_service.get_shared_session_ids(
            db,
            user_id=ctx.user_id,
            user_name=ctx.user_name,
            group_ids=ctx.group_ids,
        )

        if not shared_session_ids:
            return {"presentations": [], "count": 0}

        # Query the actual sessions from DB
        from src.database.models.session import UserSession as UserSessionModel

        sessions = (
            db.query(UserSessionModel)
            .filter(
                UserSessionModel.id.in_(shared_session_ids),
                UserSessionModel.parent_session_id.is_(None),  # Only root sessions
            )
            .order_by(UserSessionModel.last_activity.desc())
            .limit(limit)
            .all()
        )

        presentations = []
        for s in sessions:
            deck = s.slide_deck
            if not deck:
                continue

            permission = perm_service.get_deck_permission(
                db, s.id,
                user_id=ctx.user_id,
                user_name=ctx.user_name,
                group_ids=ctx.group_ids,
            )
            if permission is None:
                continue

            presentations.append({
                "session_id": s.session_id,
                "title": s.title,
                "created_by": s.created_by,
                "created_at": s.created_at.isoformat() if s.created_at else None,
                "last_activity": s.last_activity.isoformat() if s.last_activity else None,
                "has_slide_deck": True,
                "slide_count": deck.slide_count if deck else 0,
                "modified_by": getattr(deck, "modified_by", None) or s.created_by,
                "modified_at": deck.updated_at.isoformat() if deck and deck.updated_at else None,
                "my_permission": permission.value,
            })

        return {"presentations": presentations, "count": len(presentations)}

    except Exception as e:
        logger.error(f"Failed to list shared presentations: {e}", exc_info=True)
        raise HTTPException(
            status_code=500,
            detail="Failed to list shared presentations",
        ) from e


class DeckGlobalPermissionResponse(BaseModel):
    session_id: str
    global_permission: Optional[str] = None


@router.patch("/{session_id}/global", response_model=DeckGlobalPermissionResponse)
async def set_deck_global_permission(
    session_id: str,
    permission: Optional[str] = Query(
        None,
        description="CAN_VIEW, CAN_EDIT, or omit/null to clear workspace sharing",
    ),
    db: Session = Depends(get_db),
):
    """Set or clear workspace-wide sharing for a deck. Requires CAN_MANAGE."""
    from src.api.routes.deck_contributors import _get_root_session_or_400, _require_manage

    session = _get_root_session_or_400(db, session_id)
    perm_service = get_permission_service()
    _require_manage(perm_service, db, session)

    if permission is not None:
        try:
            level = PermissionLevel(permission)
        except ValueError as exc:
            raise HTTPException(
                status_code=400,
                detail=f"Invalid permission level: {permission}",
            ) from exc
        if level not in VALID_DECK_GLOBAL_PERMISSIONS:
            raise HTTPException(
                status_code=400,
                detail=(
                    "Workspace sharing supports CAN_VIEW or CAN_EDIT only. "
                    "Use individual contributors for CAN_MANAGE."
                ),
            )
        session.global_permission = level.value
    else:
        session.global_permission = None

    db.commit()
    db.refresh(session)

    logger.info(
        "Updated workspace sharing for session %s: global_permission=%s",
        session_id,
        session.global_permission,
    )

    return DeckGlobalPermissionResponse(
        session_id=session.session_id,
        global_permission=session.global_permission,
    )


def _active_graph_release_exists(db: Session) -> bool:
    """Whether any Graph Release is active (read-only; selects nothing)."""
    from src.database.models.graph_configuration import GraphRelease

    return (
        db.query(GraphRelease.id).filter(GraphRelease.effective_to.is_(None)).first()
        is not None
    )


@router.post("/{session_id}/contribute")
async def get_or_create_contributor_session(
    session_id: str,
    db: Session = Depends(get_db),
):
    """Get or create a contributor session for a shared presentation.

    When a contributor opens a shared presentation, this endpoint creates
    their private session that shares the parent's slide deck. The contributor
    can chat through this session to modify slides, but their conversation
    is private and never visible to other users.

    Requires at least CAN_VIEW permission on the parent session's profile.

    Args:
        session_id: The owner's session ID (parent)

    Returns:
        Contributor session info with session_id for chat/slide operations
    """
    current_user = get_current_user()

    if not current_user:
        raise HTTPException(status_code=401, detail="Authentication required")

    try:
        session_manager = get_session_manager()

        # Get parent session to check permissions.  Its public projection needs
        # an active release; with none it raises the projection's integrity
        # error before the creator below can raise the typed one, so map exactly
        # that case to the same typed refusal as every other creator (#271 Task
        # 8).  Any other integrity fault stays a generic failure.
        try:
            parent_session = await asyncio.to_thread(
                session_manager.get_session, session_id
            )
        except ConversationGraphReleaseIntegrityError as e:
            if not _active_graph_release_exists(db):
                raise ActiveGraphReleaseUnavailableError("no active Graph Release") from e
            raise

        # Don't allow creating contributor session on your own session
        if parent_session.get("created_by") == current_user:
            raise HTTPException(
                status_code=400,
                detail="You are the owner of this session. Use it directly.",
            )

        # Check deck-level permission on parent session
        permission = _require_session_access(parent_session, db, PermissionLevel.CAN_VIEW)

        # Create or retrieve contributor session
        result = await asyncio.to_thread(
            session_manager.get_or_create_contributor_session,
            parent_session_id=session_id,
            created_by=current_user,
        )
        result["my_permission"] = permission.value

        return result

    except SessionNotFoundError:
        raise HTTPException(status_code=404, detail=f"Session not found: {session_id}")
    except ActiveGraphReleaseUnavailableError as e:
        raise HTTPException(
            status_code=503,
            detail="No active Graph Release available",
        ) from e
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to create contributor session: {e}", exc_info=True)
        raise HTTPException(
            status_code=500,
            detail="Failed to create contributor session",
        ) from e


class CollaborationReleaseGroupResponse(BaseModel):
    """One opaque contributor's mutations on one exact Graph Release.

    Deliberately carries no actor session id, session name, collaboration UUID,
    internal release id, pin, prompt, content, user id or principal. A null
    ``graph_version`` means legacy / no graph release — never "active".
    """

    actor_label: str = Field(description="Response-local label, e.g. 'Contributor 1'")
    graph_version: Optional[int] = Field(
        description="Persisted Graph Version, or null for legacy / no graph release"
    )
    mutation_count: int = Field(description="Shared-deck mutations in this group")
    last_mutation_at: datetime = Field(description="Most recent mutation in this group")


class CollaborationHistoryResponse(BaseModel):
    """Privacy-safe collaboration summary plus its grouped evidence."""

    mixed_release_warning: bool = Field(
        description="True only when two or more persisted non-null Graph Versions appear"
    )
    has_legacy_evidence: bool = Field(
        description="True when any evidence has no persisted Graph Release"
    )
    groups: list[CollaborationReleaseGroupResponse]


@router.get(
    "/{session_id}/collaboration-history",
    response_model=CollaborationHistoryResponse,
)
async def get_collaboration_history_for_session(
    session_id: str,
    db: Session = Depends(get_db),
):
    """Grouped, privacy-safe collaboration history for a shared deck.

    ``authorized_collaboration_root`` is the only entry lookup: it resolves the
    requested session to its deck-owning root and authorizes the caller in one
    statement. When it returns ``None`` — unknown id, unauthorized caller,
    guessed contributor id, missing or deleted root, deckless root — this route
    returns the byte-identical 404 that ``GET /api/sessions/{session_id}``
    returns for an unknown id, before any history query runs. An unauthorized
    real id and a fabricated id are therefore indistinguishable.

    Args:
        session_id: Root or contributor session ID.

    Returns:
        The two summary flags and the newest-first contributor/release groups.
    """
    current_user = get_current_user()
    if not current_user:
        raise HTTPException(status_code=401, detail="Authentication required")

    permission_context = get_permission_context()

    try:
        root = await asyncio.to_thread(
            authorized_collaboration_root,
            db,
            requested_session_id=session_id,
            permission_context=permission_context,
        )
        if root is None:
            raise HTTPException(
                status_code=404,
                detail=f"Session not found: {session_id}",
            )

        warning, has_legacy, groups = await asyncio.to_thread(
            get_collaboration_history, db, root=root
        )
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to get collaboration history: {e}", exc_info=True)
        raise HTTPException(
            status_code=500,
            detail="Failed to get collaboration history",
        ) from e

    return CollaborationHistoryResponse(
        mixed_release_warning=warning,
        has_legacy_evidence=has_legacy,
        groups=[
            CollaborationReleaseGroupResponse(
                actor_label=group.actor_label,
                graph_version=group.graph_version,
                mutation_count=group.mutation_count,
                last_mutation_at=group.last_mutation_at,
            )
            for group in groups
        ],
    )


@router.get("/{session_id}")
async def get_session(
    session_id: str,
    include_deck: bool = Query(
        True,
        description="Include slide_deck. The web UI sends false and reads the deck from /slides.",
    ),
    db: Session = Depends(get_db),
):
    """Get session details including slides, and messages if user is session creator.

    Conversations are private: only the session creator can see chat messages.
    Contributors (via profile sharing) see the slide deck only.

    Requires at least CAN_VIEW permission (via ownership or profile access).

    Args:
        session_id: Session identifier
        include_deck: When false, the response has no ``slide_deck`` key and
            the deck is never loaded. ``has_slide_deck`` still says whether
            one exists.

    Returns:
        Session information with slide_deck (unless include_deck is false),
        user's permission level, and messages (only if user is the session
        creator)
    """
    try:
        session_manager = get_session_manager()
        current_user = get_current_user()

        # Get session info
        session = await asyncio.to_thread(session_manager.get_session, session_id)

        # Check permission
        permission = _require_session_access(session, db, PermissionLevel.CAN_VIEW)

        # Record deck-open usage event (deduped per user+deck, non-blocking)
        if current_user:
            record_deck_retrieved(current_user, session.get("id"))

        # Only the session creator sees chat messages — conversations are private
        is_creator = session.get("created_by") == current_user
        messages = []
        if is_creator:
            messages = await asyncio.to_thread(session_manager.get_messages, session_id)

        if not include_deck:
            return {
                **session,
                "messages": messages,
                "my_permission": permission.value,
            }

        # Get slide deck if it exists
        slide_deck = await asyncio.to_thread(session_manager.get_slide_deck, session_id)

        # Substitute {{image:ID}} placeholders with base64 before sending to client
        if slide_deck:
            _drop_knitted_html(slide_deck)
            await asyncio.to_thread(_substitute_deck_images, slide_deck, session_id)

        return {
            **session,
            "messages": messages,
            "slide_deck": slide_deck,
            "my_permission": permission.value,
        }

    except SessionNotFoundError:
        raise HTTPException(
            status_code=404,
            detail=f"Session not found: {session_id}",
        )
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to get session: {e}", exc_info=True)
        raise HTTPException(
            status_code=500,
            detail="Failed to get session",
        ) from e


@router.patch("/{session_id}")
async def update_session(
    session_id: str,
    title: Optional[str] = Query(None, description="Session title (legacy query)"),
    body: Optional[UpdateSessionRequest] = None,
    db: Session = Depends(get_db),
):
    """Update session metadata (title and/or slide_count).

    Requires CAN_EDIT permission (via ownership or profile access).
    At least one of title (query or body) or body.slide_count is required.
    """
    title_val = body.title if body else None
    if title_val is None and title is not None:
        title_val = title
    slide_count_val = body.slide_count if body else None
    if title_val is None and slide_count_val is None:
        raise HTTPException(
            status_code=400,
            detail="At least one of title or slide_count is required",
        )
    try:
        session_manager = get_session_manager()
        
        # Get session and check permission
        session = await asyncio.to_thread(session_manager.get_session, session_id)
        _require_session_access(session, db, PermissionLevel.CAN_EDIT)
        
        result = await asyncio.to_thread(
            session_manager.update_session,
            session_id,
            title=title_val,
            slide_count=slide_count_val,
        )

        logger.info(
            "Session updated via API",
            extra={"session_id": session_id, "title": title_val, "slide_count": slide_count_val},
        )

        return result

    except SessionNotFoundError:
        raise HTTPException(
            status_code=404,
            detail=f"Session not found: {session_id}",
        )
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to update session: {e}", exc_info=True)
        raise HTTPException(
            status_code=500,
            detail="Failed to update session",
        ) from e


@router.post("/{session_id}/duplicate", status_code=201)
async def duplicate_session(
    session_id: str,
    request: DuplicateSessionRequest = None,
):
    """Duplicate a slide deck into a new private session for the current user.

    Requires at least CAN_VIEW on the source deck. The copy includes slide
    content and agent configuration but not chat history, save points, or
    sharing settings.

    Args:
        session_id: Source session ID (root or contributor session)
        request: Optional title override for the copy

    Returns:
        New session info with ``source_session_id``
    """
    request = request or DuplicateSessionRequest()
    current_user = get_current_user()

    if not current_user:
        raise HTTPException(status_code=401, detail="Authentication required")

    try:
        session_manager = get_session_manager()
        result = await asyncio.to_thread(
            session_manager.duplicate_session,
            session_id,
            current_user,
            request.title,
            request.version_number,
            min_permission=PermissionLevel.CAN_VIEW,
        )

        logger.info(
            "Session duplicated via API",
            extra={
                "source_session_id": session_id,
                "new_session_id": result["session_id"],
                "created_by": current_user,
            },
        )
        return result

    except SessionNotFoundError:
        raise HTTPException(
            status_code=404,
            detail=f"Session not found: {session_id}",
        )
    except SessionAccessDeniedError as e:
        raise HTTPException(status_code=403, detail=e.message) from e
    except ActiveGraphReleaseUnavailableError as e:
        raise HTTPException(
            status_code=503,
            detail="No active Graph Release available",
        ) from e
    except HTTPException:
        raise
    except htmlit_deck.HtmlitKindUnavailableError:
        raise
    except ValueError as e:
        logger.warning(f"Validation error in duplicate_session: {e}")
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        logger.error(f"Failed to duplicate session: {e}", exc_info=True)
        raise HTTPException(
            status_code=500,
            detail="Failed to duplicate session",
        ) from e


@router.delete("/{session_id}")
async def delete_session(session_id: str, db: Session = Depends(get_db)):
    """Delete a session.

    Requires CAN_MANAGE permission (via ownership or profile access).

    Args:
        session_id: Session to delete

    Returns:
        Deletion confirmation
    """
    try:
        session_manager = get_session_manager()
        
        # Get session and check permission
        session = await asyncio.to_thread(session_manager.get_session, session_id)
        _require_session_access(session, db, PermissionLevel.CAN_MANAGE)
        
        await asyncio.to_thread(session_manager.delete_session, session_id)

        logger.info("Session deleted via API", extra={"session_id": session_id})

        return {"status": "deleted", "session_id": session_id}

    except SessionNotFoundError:
        raise HTTPException(
            status_code=404,
            detail=f"Session not found: {session_id}",
        )
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to delete session: {e}", exc_info=True)
        raise HTTPException(
            status_code=500,
            detail="Failed to delete session",
        ) from e


@router.get("/{session_id}/messages")
async def get_session_messages(
    session_id: str,
    limit: Optional[int] = Query(None, ge=1, le=1000, description="Limit messages returned"),
):
    """Get messages for a session.

    Conversations are private: only the session creator can read messages.

    Args:
        session_id: Session identifier
        limit: Optional limit on messages

    Returns:
        List of messages

    Raises:
        HTTPException 403: If user is not the session creator
    """
    current_user = get_current_user()

    try:
        session_manager = get_session_manager()
        session = await asyncio.to_thread(session_manager.get_session, session_id)

        if session.get("created_by") != current_user:
            raise HTTPException(
                status_code=403,
                detail="Conversations are private. Only the session creator can view messages.",
            )

        messages = await asyncio.to_thread(
            session_manager.get_messages,
            session_id,
            limit=limit,
        )

        return {"session_id": session_id, "messages": messages, "count": len(messages)}

    except SessionNotFoundError:
        raise HTTPException(
            status_code=404,
            detail=f"Session not found: {session_id}",
        )
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to get session messages: {e}", exc_info=True)
        raise HTTPException(
            status_code=500,
            detail="Failed to get messages",
        ) from e


class AddMessageRequest(BaseModel):
    """Request model for adding a message to a session."""

    role: str = Field(default="user", description="Message role (user, assistant, system)")
    content: str = Field(..., description="Message content")


@router.post("/{session_id}/messages")
async def add_message(session_id: str, request: AddMessageRequest):
    """Add a message to a session.

    Only the session creator can add messages — conversations are private.

    Args:
        session_id: Session to add message to
        request: Message role and content

    Returns:
        Created message info
    """
    current_user = get_current_user()

    try:
        session_manager = get_session_manager()
        session = await asyncio.to_thread(session_manager.get_session, session_id)

        if session.get("created_by") != current_user:
            raise HTTPException(
                status_code=403,
                detail="Only the session creator can add messages.",
            )

        result = await asyncio.to_thread(
            session_manager.add_message,
            session_id=session_id,
            role=request.role,
            content=request.content,
        )

        return result

    except SessionNotFoundError:
        raise HTTPException(
            status_code=404,
            detail=f"Session not found: {session_id}",
        )
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to add message: {e}", exc_info=True)
        raise HTTPException(
            status_code=500,
            detail="Failed to add message",
        ) from e


@router.delete("/{session_id}/context")
async def clear_session_context(session_id: str):
    """Clear the conversation context for a session, keeping the deck and its spec.

    Drops the transcript and the graph checkpoint thread; keeps the slide deck,
    ``deck_spec_json`` (the structured compaction of what was decided) and the
    earliest user message, which is what engine-mode resolution reads.

    Requires CAN_EDIT on the deck (the helper's default is CAN_VIEW, and taking
    the default would let a **viewer** wipe another user's transcript and graph
    thread) AND that the caller is the session's creator: conversations are
    private, and deck permission resolves on the root deck, so CAN_EDIT alone
    would let any editor of a shared deck clear the owner's (or another
    contributor's) conversation.

    Answers 409 while the session lock is held (a chat turn or a slide
    operation is running); the lock is released only if this request took it.
    The prune, the thread delete and the attribution row are one transaction.

    Args:
        session_id: Session whose context to clear

    Returns:
        Clear confirmation with the number of messages deleted

    Raises:
        HTTPException 401/403/404: not signed in, not an editor / not the
            session's creator, unknown session.
        HTTPException 409: a turn or slide operation holds the session lock,
            or the deck's arc review is running a turn on this thread.
    """
    # Permission check: require CAN_EDIT on the deck — NOT the helper's default.
    await asyncio.to_thread(
        _check_deck_permission_for_session, session_id, PermissionLevel.CAN_EDIT
    )
    # The deck gate resolves on the ROOT deck; the conversation is the
    # session's own, so its creator alone may clear it.
    await asyncio.to_thread(_require_conversation_creator, session_id)

    current_user = get_current_user()
    session_manager = get_session_manager()
    locked = await asyncio.to_thread(session_manager.acquire_session_lock, session_id)
    if not locked:
        # The lock belongs to whoever holds it: do not release it.
        raise HTTPException(status_code=409, detail=CONVERSATION_BUSY_DETAIL)

    try:
        chat_service = get_chat_service()
        result = await asyncio.to_thread(
            chat_service.clear_context, session_id, cleared_by=current_user
        )

        logger.info(
            "Session context cleared via API",
            extra={
                "session_id": session_id,
                "cleared_by": current_user,
                "deleted_messages": result.get("deleted_messages"),
            },
        )

        return result

    except ArcReviewInFlightError:
        # The arc-review sweeper is running a turn on this thread without the
        # session lock; the clear changed nothing and can be retried.
        raise HTTPException(status_code=409, detail=CONVERSATION_BUSY_DETAIL)
    except SessionNotFoundError:
        raise HTTPException(
            status_code=404,
            detail=f"Session not found: {session_id}",
        )
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to clear session context: {e}", exc_info=True)
        raise HTTPException(
            status_code=500,
            detail="Failed to clear session context",
        ) from e
    finally:
        # By now the clear has committed (or failed with its own error).  A
        # release failure must neither turn a committed clear into a 500 nor
        # mask the clear's own exception; the lock then goes stale on its own.
        try:
            await asyncio.to_thread(session_manager.release_session_lock, session_id)
        except Exception:
            logger.exception(
                "Failed to release session lock after clear",
                extra={"session_id": session_id},
            )


@router.delete("/{session_id}/messages/{message_id}")
async def delete_session_message(session_id: str, message_id: int):
    """Delete one message of this session's conversation, with the replies to it.

    The unit is the turn (``ChatService.delete_message``).  The session's
    earliest user message is hidden rather than deleted, the graph thread is
    deleted, and the deck, its Spec and its save points are NOT rolled back.

    Gates, in order, exactly as ``clear_session_context``: CAN_EDIT on the deck,
    then the session's creator (a contributor edits only their own session),
    then the session lock (409 while a turn or slide operation runs; released
    only if this request took it).

    Raises:
        HTTPException 401/403/404: not signed in, not an editor / not the
            session's creator, unknown session or a message not in it.
        HTTPException 409: a turn or slide operation holds the session lock,
            or the deck's arc review is running a turn on this thread.
        HTTPException 422: ``message_id`` is not an integer.
    """
    await asyncio.to_thread(
        _check_deck_permission_for_session, session_id, PermissionLevel.CAN_EDIT
    )
    await asyncio.to_thread(_require_conversation_creator, session_id)

    current_user = get_current_user()
    session_manager = get_session_manager()
    locked = await asyncio.to_thread(session_manager.acquire_session_lock, session_id)
    if not locked:
        # The lock belongs to whoever holds it: do not release it.
        raise HTTPException(status_code=409, detail=CONVERSATION_BUSY_DETAIL)

    try:
        chat_service = get_chat_service()
        result = await asyncio.to_thread(
            chat_service.delete_message, session_id, message_id, deleted_by=current_user
        )

        logger.info(
            "Conversation message deleted via API",
            extra={
                "session_id": session_id,
                "message_id": message_id,
                "deleted_by": current_user,
                "deleted_messages": result.get("deleted_messages"),
            },
        )

        return result

    except ArcReviewInFlightError:
        # The arc-review sweeper is running a turn on this thread without the
        # session lock; the delete changed nothing and can be retried.
        raise HTTPException(status_code=409, detail=CONVERSATION_BUSY_DETAIL)
    except MessageNotFoundError:
        raise HTTPException(status_code=404, detail=MESSAGE_NOT_FOUND_DETAIL)
    except SessionNotFoundError:
        raise HTTPException(
            status_code=404,
            detail=f"Session not found: {session_id}",
        )
    except HTTPException:
        raise
    except Exception as e:
        logger.error(
            f"Failed to delete message: {e}",
            exc_info=True,
            extra={"session_id": session_id, "message_id": message_id, "deleted_by": current_user},
        )
        raise HTTPException(
            status_code=500,
            detail="Failed to delete the message",
        ) from e
    finally:
        # As in clear_session_context: a release failure must neither turn a
        # committed delete into a 500 nor mask the delete's own exception.
        try:
            await asyncio.to_thread(session_manager.release_session_lock, session_id)
        except Exception:
            logger.exception(
                "Failed to release session lock after a message delete",
                extra={"session_id": session_id},
            )


@router.get("/{session_id}/slides")
async def get_session_slides(session_id: str):
    """Get slide deck for a session.

    Args:
        session_id: Session identifier

    Returns:
        Slide deck info or null if no deck
    """
    try:
        # Permission check: require CAN_VIEW on the deck
        await asyncio.to_thread(
            _check_deck_permission_for_session, session_id, PermissionLevel.CAN_VIEW
        )

        session_manager = get_session_manager()
        deck = await asyncio.to_thread(session_manager.get_slide_deck, session_id)

        if deck:
            _drop_knitted_html(deck)
            _ensure_slides_key(deck)
            await asyncio.to_thread(_substitute_deck_images, deck, session_id)

        htmlit = await asyncio.to_thread(_htmlit_block, session_id)

        return {"session_id": session_id, "slide_deck": deck, "htmlit": htmlit}

    except SessionNotFoundError:
        raise HTTPException(
            status_code=404,
            detail=f"Session not found: {session_id}",
        )
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to get session slides: {e}", exc_info=True)
        raise HTTPException(
            status_code=500,
            detail="Failed to get slides",
        ) from e


def _htmlit_topics(story: dict) -> list:
    """The deck's topics in order for the ribbon; a story the kit rejects has none."""
    try:
        return [{"id": t.id, "label": t.label} for t in htmlit_deck.topics(story)]
    except ValueError:
        return []


def _htmlit_look(story: dict) -> Optional[dict]:
    """``{design_system_id, name}`` for the story's look when that design system is usable, else None."""
    ds_id = htmlit_deck.look_id(story)
    if ds_id is None:
        return None
    try:
        from src.services import htmlit_brand

        with get_db_session() as db:
            brand = htmlit_brand.brand_from_design_system(db, ds_id)
        return {"design_system_id": ds_id, "name": brand.name} if brand else None
    except Exception:
        logger.warning("html-it look could not be read", exc_info=True)
        return None


def _htmlit_block(session_id: str) -> Optional[dict]:
    """The slides read's ``htmlit`` block: the deck owner's stored story, or None.

    Uses ``load_quietly``, so an html-it read error means "no html-it deck" and
    never fails the slides read."""
    loaded = htmlit_deck.load_quietly(session_id)
    if not loaded:
        return None
    try:
        story = loaded["story"]
        return {
            "version": loaded["version"],
            "title": story.get("title"),
            "mode": story.get("mode") or "demo",
            "updated_at": loaded["updated_at"],
            "kit_version": htmlit_deck.kit_version(),
            "topics": _htmlit_topics(story),
            "look": _htmlit_look(story),
            "builds_level": htmlit_deck.effective_builds_level(story),
        }
    except Exception:  # the kit version or a misshapen stored story
        logger.warning(
            "html-it deck block failed; showing the Tellr deck",
            exc_info=True,
            extra={"session_id": session_id},
        )
        return None


#: Served in place of a file when html-it's builder rejects a stored story (a
#: story an earlier kit wrote). Self-contained: no script, no link, no image.
_FALLBACK_PAGE = (
    "<!doctype html>\n"
    '<html lang="en"><head><meta charset="utf-8"><title>Deck</title>'
    "<style>body{font-family:system-ui,sans-serif;margin:48px;color:#1B3139;"
    "background:#F9F7F4}p{font-size:16px;line-height:1.5}</style></head>"
    "<body><p>This deck was made with an earlier html-it. "
    "Send any message in the chat to rebuild it.</p></body></html>\n"
)


@router.get("/{session_id}/htmlit/topics/{topic_id}.html", response_class=HTMLResponse)
async def get_htmlit_topic_preview(session_id: str, topic_id: str):
    """One topic of the session's html-it deck, settled and without chrome: a topic ribbon thumbnail's page.

    Served under the ``page`` policy, ``HTMLIT_PAGE_CSP``: the deck's sandbox policy plus ``frame-ancestors 'self'``
    (with ``X-Frame-Options: SAMEORIGIN``), so the ribbon's frame works. An id that is not a plain topic id is refused before any permission check or story
    read; an unknown topic is a 404; a story the kit no longer builds gets ``_FALLBACK_PAGE``.
    """
    if not htmlit_deck._TOPIC_ID.match(topic_id):
        raise HTTPException(status_code=404)
    await asyncio.to_thread(
        _check_deck_permission_for_session, session_id, PermissionLevel.CAN_VIEW
    )
    try:
        loaded = await asyncio.to_thread(htmlit_deck.load, session_id)
    except Exception as exc:  # fail closed: the app's handler answers 503
        raise htmlit_deck.HtmlitKindUnavailableError(str(exc)) from exc
    if loaded is None:
        raise HTTPException(status_code=404)
    story = loaded["story"]
    try:
        deck_html = await asyncio.to_thread(htmlit_deck.render, story, "deck.html")
    except ValueError:
        logger.warning(
            "html-it could not build the stored story; serving the fallback page",
            exc_info=True,
            extra={"session_id": session_id},
        )
        return HTMLResponse(
            _FALLBACK_PAGE, headers={HTMLIT_DECK_MARKER: "page", "Cache-Control": "no-store"}
        )
    if topic_id not in {t.id for t in htmlit_deck.topics_from_deck(deck_html)}:
        raise HTTPException(status_code=404)
    body = await asyncio.to_thread(htmlit_deck.topic_preview, story, topic_id)
    return HTMLResponse(body, headers={HTMLIT_DECK_MARKER: "page", "Cache-Control": "no-store"})


@router.get("/{session_id}/htmlit/{file_name}", response_class=HTMLResponse)
async def get_htmlit_file(session_id: str, file_name: str):
    """One built file of the session's html-it deck: the deck, its presenter, its runbook, or the single file.

    The first three share this folder path, so the deck opens its presenter by the
    relative name html-it wrote into ``data-notes-url``. The single file is the
    deck with its presenter inside, which Save as HTML downloads. The response carries
    ``HTMLIT_DECK_MARKER``, and ``SecurityHeadersMiddleware`` swaps in the
    sandboxed html-it policy and drops the marker. An unknown name is refused
    before any permission check or story read. A failed story read answers 503
    (fail closed); a story the kit no longer builds gets ``_FALLBACK_PAGE``.
    """
    if file_name not in htmlit_deck.FILES:
        raise HTTPException(status_code=404)
    await asyncio.to_thread(
        _check_deck_permission_for_session, session_id, PermissionLevel.CAN_VIEW
    )
    try:
        loaded = await asyncio.to_thread(htmlit_deck.load, session_id)
    except Exception as exc:  # fail closed: the app's handler answers 503
        raise htmlit_deck.HtmlitKindUnavailableError(str(exc)) from exc
    if loaded is None:
        raise HTTPException(status_code=404)
    marker = "deck" if file_name == "deck.html" else "page"
    try:
        body = await asyncio.to_thread(htmlit_deck.render, loaded["story"], file_name)
        if file_name in ("deck.html", htmlit_deck.SINGLE_FILE_NAME):
            body = await asyncio.to_thread(htmlit_deck.branded, loaded["story"], body)
    except ValueError:
        logger.warning(
            "html-it could not build the stored story; serving the fallback page",
            exc_info=True,
            extra={"session_id": session_id, "file_name": file_name},
        )
        body = _FALLBACK_PAGE
    return HTMLResponse(body, headers={HTMLIT_DECK_MARKER: marker, "Cache-Control": "no-store"})


# F-CR-16 (SDR-4437): the POST /cleanup endpoint was removed — it had no
# authorization check and allowed any authenticated CAN_USE user to delete all
# sessions older than 24h (cascading to decks, chat history, etc.). The endpoint
# was unused (no frontend caller, no scheduler, no script), so removal was safer
# than gating. See SDR-4437 for details.

# F-CR-10 (SDR-4437): the debug-only POST /{session_id}/export endpoint was
# removed — it was unused by the frontend and dumped full session data (all chat
# messages + deck) to logs/sessions/{id}.json.


# =========================================================================
# Editing lock endpoints — first user to open a shared session gets
# exclusive edit access; others see a read-only banner.
# =========================================================================

@router.post("/{session_id}/lock")
async def acquire_editing_lock(session_id: str):
    """Acquire the editing lock when opening a session."""
    current_user = get_current_user()
    if not current_user:
        raise HTTPException(status_code=401, detail="Authentication required")

    # Permission check: require CAN_EDIT on the deck
    await asyncio.to_thread(
        _check_deck_permission_for_session, session_id, PermissionLevel.CAN_EDIT
    )

    session_manager = get_session_manager()
    try:
        result = await asyncio.to_thread(
            session_manager.acquire_editing_lock,
            session_id,
            current_user,
        )
        return result
    except SessionNotFoundError:
        raise HTTPException(status_code=404, detail="Session not found")
    except Exception as e:
        logger.error(f"Failed to acquire editing lock: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to acquire editing lock")


@router.delete("/{session_id}/lock")
async def release_editing_lock(session_id: str):
    """Release the editing lock when leaving a session."""
    current_user = get_current_user()
    if not current_user:
        raise HTTPException(status_code=401, detail="Authentication required")

    # Permission check: require CAN_EDIT on the deck
    await asyncio.to_thread(
        _check_deck_permission_for_session, session_id, PermissionLevel.CAN_EDIT
    )

    session_manager = get_session_manager()
    try:
        await asyncio.to_thread(
            session_manager.release_editing_lock,
            session_id,
            current_user,
        )
        return {"status": "released"}
    except Exception as e:
        logger.error(f"Failed to release editing lock: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to release editing lock")


@router.get("/{session_id}/lock")
async def get_editing_lock_status(session_id: str):
    """Check who holds the editing lock."""
    # Permission check: require CAN_VIEW on the deck
    await asyncio.to_thread(
        _check_deck_permission_for_session, session_id, PermissionLevel.CAN_VIEW
    )

    session_manager = get_session_manager()
    try:
        return await asyncio.to_thread(
            session_manager.get_editing_lock_status,
            session_id,
        )
    except Exception as e:
        logger.error(f"Failed to check editing lock: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to check editing lock")


@router.put("/{session_id}/lock/heartbeat")
async def heartbeat_editing_lock(session_id: str):
    """Renew the editing lock timestamp (call every ~60s while session is open)."""
    current_user = get_current_user()
    if not current_user:
        raise HTTPException(status_code=401, detail="Authentication required")

    # Permission check: require CAN_EDIT on the deck
    await asyncio.to_thread(
        _check_deck_permission_for_session, session_id, PermissionLevel.CAN_EDIT
    )

    session_manager = get_session_manager()
    try:
        ok = await asyncio.to_thread(
            session_manager.heartbeat_editing_lock,
            session_id,
            current_user,
        )
        return {"renewed": ok}
    except Exception as e:
        logger.error(f"Failed to heartbeat editing lock: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to heartbeat editing lock")
