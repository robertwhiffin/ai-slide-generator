"""Slide manipulation endpoints for reordering, editing, duplicating, and deleting slides.

All blocking operations are wrapped with asyncio.to_thread for multi-user concurrency.
Mutation operations use session locking to prevent race conditions.

Slide access is controlled by session permissions:
- CAN_VIEW: Can view slides (via get_slides)
- CAN_EDIT: Can modify slides (reorder, update, duplicate, delete)
- CAN_MANAGE: Full control (same as owner)

The spec-dirty trigger lives in THIS module and nowhere else
------------------------------------------------------------
Five handlers below call ``spec_sync.mark_dirty`` after their mutation commits:
insert, reorder, update, duplicate and delete.  Insert marks only when it carries
``html``: a blank insert (the viewer's "New slide") splices a spec entry that is
already the exact description of the blank, in the same transaction as the rows, so
there is nothing for the sweeper to describe.  That is the whole of the trigger surface —
the LangGraph deck build calls the ``chat_service`` / ``slide_repository`` /
``deck_level_writer`` methods these handlers wrap, and never issues an HTTP
request, so "arrived via a route" *means* "a human did this" by construction.  No
``origin=`` parameter to forget, no ContextVar to leak.
``tests/unit/test_spec_sync_placement.py`` fails if any other module under ``src/``
references the name, and pins which routes do and do not trigger.  Read
``src/services/spec_sync.py``'s module docstring before adding or moving a call.

``get_current_user()`` is read in the handler's own request context and the author
passed explicitly into the worker thread — never re-read inside the thread.

Deliberately NOT triggers: the notes-only save (``PATCH /{index}/notes``; speaker
notes are not part of the spec), the two verification routes and the three version
routes (a version save does not change the live deck; a restore cancels the
pending review instead), and session-duplicate in ``sessions.py`` (a copied spec
is already correct for the HTML it carries).
"""

import asyncio
import json
import logging
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, model_validator
from sqlalchemy.orm import Session

from src.api.routes._authz import (
    _check_deck_permission_for_session,
    _require_slide_permission,
)
from src.api.routes._htmlit_guard import refuse_if_htmlit
from src.api.routes.sessions import CONVERSATION_BUSY_DETAIL
from src.api.services.chat_service import ArcReviewInFlightError, get_chat_service
from src.api.services.session_manager import (
    DeckBusyError,
    SessionNotFoundError,
    SlideRowsChangedError,
    VersionConflictError,
    get_session_manager,
)
from src.core.context_utils import run_in_thread_with_context
from src.core.database import get_db
from src.core.permission_context import get_permission_context  # noqa: F401 — patched by integration-test fixtures
from src.core.user_context import get_current_user  # noqa: F401 — patched by integration-test fixtures
from src.database.models.profile_contributor import PermissionLevel
from src.services import htmlit_deck
from src.services.spec_sync import mark_dirty

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/slides", tags=["slides"])

# The insert's rows moved between the viewer's deck and the write (another editor, or
# a stale worker cache): nothing was written, and a refresh followed by a retry works.
DECK_CHANGED_DETAIL = (
    "The deck changed while the slide was being added. Refresh and try again."
)


class ReorderRequest(BaseModel):
    """Request to reorder slides."""

    session_id: str
    new_order: List[int]
    expected_version: Optional[int] = None


class UpdateSlideNotesRequest(BaseModel):
    """Request to save a slide's speaker notes and/or talk track alone.

    A field left out (or ``null``) is not touched; ``""`` clears it.  At least
    one of the two must be given.
    """

    session_id: str
    speaker_notes: Optional[str] = Field(default=None, max_length=20000)
    talk_track: Optional[str] = Field(default=None, max_length=20000)
    slide_id: Optional[str] = None
    expected_version: Optional[int] = None

    @model_validator(mode="after")
    def _require_a_field(self) -> "UpdateSlideNotesRequest":
        if self.speaker_notes is None and self.talk_track is None:
            raise ValueError("Give speaker_notes, talk_track, or both")
        return self


class UpdateSlideRequest(BaseModel):
    """Request to update a slide's HTML."""

    session_id: str
    html: str
    expected_version: Optional[int] = None


class SlideActionRequest(BaseModel):
    """Request for slide actions (duplicate)."""

    session_id: str
    expected_version: Optional[int] = None


class InsertSlideRequest(BaseModel):
    """Request to insert a new slide at a position.

    ``position`` is 0-based and NOT bounded above: a position past the end appends,
    which is `SlideDeck.insert_slide`'s own behaviour and is deliberately not
    re-implemented here. The lower bound IS enforced — not by a pydantic
    constraint, but by `chat_service.insert_slide` raising ValueError, which this
    handler turns into a 400 — because `list.insert` would read a negative position
    as counting backwards from the end and land the slide somewhere the caller did
    not ask for.

    ``html`` is optional: omitted, the deck's blank shell (its own slide frame with
    nothing on it) is inserted for a human or the architect to fill.
    """

    session_id: str
    position: int
    html: Optional[str] = None
    expected_version: Optional[int] = None


class UpdateVerificationRequest(BaseModel):
    """Request to update a slide's verification result."""

    session_id: str
    verification: dict | None  # VerificationResult or None to clear


@router.get("")
async def get_slides(
    session_id: str = Query(..., description="Session ID"),
    db: Session = Depends(get_db),
):
    """Get current slide deck.

    Requires at least CAN_VIEW permission.

    Args:
        session_id: Session identifier

    Returns:
        Slide deck dictionary with user's permission level

    Raises:
        HTTPException: 403 if no permission, 404 if no slides available, 500 on error
    """
    try:
        # Check permission
        permission = _require_slide_permission(session_id, db, PermissionLevel.CAN_VIEW)
        
        chat_service = get_chat_service()
        result = await asyncio.to_thread(chat_service.get_slides, session_id)

        if not result:
            raise HTTPException(status_code=404, detail="No slides available")

        # Add permission level to response
        result["my_permission"] = permission.value

        logger.info(
            "Retrieved slides",
            extra={"slide_count": result.get("slide_count", 0), "session_id": session_id},
        )
        return result

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to get slides: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Internal server error")


@router.post("")
async def insert_slide(request: InsertSlideRequest, db: Session = Depends(get_db)):
    """Insert a new slide, shifting every slide above the insertion point up.

    Requires CAN_EDIT permission — the level is pinned by
    ``tests/unit/test_authz_slides_insert.py``, not by
    ``test_route_authz_coverage.py``, which checks that a route has *a* check and
    cannot detect a wrong LEVEL.
    Uses session locking to prevent concurrent modifications.

    Args:
        request: InsertSlideRequest with session_id, position and optional html

    Returns:
        Updated slide deck, plus ``inserted_slide_id`` and ``inserted_position``
        (the viewer selects the slide it just inserted from them)

    Raises:
        HTTPException: 403 if no permission, 400 for validation errors, 409 if
            something is running on the deck (``CONVERSATION_BUSY_DETAIL``), the
            deck's rows moved under the insert (``DECK_CHANGED_DETAIL``) or the
            version is stale, 423 if another user holds the editing lock, 500 on
            error
    """
    _require_slide_permission(request.session_id, db, PermissionLevel.CAN_EDIT)
    await asyncio.to_thread(refuse_if_htmlit, request.session_id)

    session_manager = get_session_manager()

    try:
        await run_in_thread_with_context(session_manager.require_editing_lock, request.session_id)
    except PermissionError as e:
        raise HTTPException(status_code=423, detail=str(e))

    locked = await asyncio.to_thread(
        session_manager.acquire_session_lock,
        request.session_id,
    )
    if not locked:
        # The lock belongs to whoever holds it: do not release it.
        raise HTTPException(status_code=409, detail=CONVERSATION_BUSY_DETAIL)

    try:
        chat_service = get_chat_service()
        result = await asyncio.to_thread(
            chat_service.insert_slide,
            request.session_id,
            request.position,
            html=request.html,
            expected_version=request.expected_version,
            inserted_by=get_current_user(),
        )

        logger.info(
            "Inserted slide",
            extra={"position": request.position, "session_id": request.session_id},
        )
        # A slide was added: the deck's slide list no longer matches the spec's.
        # An insert that carries HTML has no description yet (the spliced spec entry
        # is blank), so this is what schedules the arc review of it.  A blank insert
        # (no html) is already exactly described by that blank entry, so it
        # schedules nothing.
        if request.html is not None:
            await asyncio.to_thread(mark_dirty, request.session_id, get_current_user())
        return result

    except (ArcReviewInFlightError, DeckBusyError):
        # An arc review holds a claim on the deck, or a turn is running on another
        # session of it; nothing was written and the insert can be retried.
        raise HTTPException(status_code=409, detail=CONVERSATION_BUSY_DETAIL)
    except SlideRowsChangedError:
        raise HTTPException(status_code=409, detail=DECK_CHANGED_DETAIL)
    except VersionConflictError as e:
        raise HTTPException(status_code=409, detail=str(e))
    except PermissionError as e:
        raise HTTPException(status_code=423, detail=str(e))
    except ValueError as e:
        logger.warning(f"Validation error in insert_slide: {e}")
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        logger.error(f"Failed to insert slide: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Internal server error")
    finally:
        await asyncio.to_thread(
            session_manager.release_session_lock,
            request.session_id,
        )


@router.put("/reorder")
async def reorder_slides(request: ReorderRequest, db: Session = Depends(get_db)):
    """Reorder slides.

    Requires CAN_EDIT permission.
    Uses session locking to prevent concurrent modifications.

    Args:
        request: ReorderRequest with session_id and new slide order

    Returns:
        Updated slide deck

    Raises:
        HTTPException: 403 if no permission, 400 for validation errors, 409 if session busy, 500 on error
    """
    _require_slide_permission(request.session_id, db, PermissionLevel.CAN_EDIT)
    await asyncio.to_thread(refuse_if_htmlit, request.session_id)
    
    session_manager = get_session_manager()

    try:
        await run_in_thread_with_context(session_manager.require_editing_lock, request.session_id)
    except PermissionError as e:
        raise HTTPException(status_code=423, detail=str(e))

    locked = await asyncio.to_thread(
        session_manager.acquire_session_lock,
        request.session_id,
    )
    if not locked:
        raise HTTPException(
            status_code=409,
            detail="Session is currently processing another request. Please wait.",
        )

    try:
        chat_service = get_chat_service()
        result = await asyncio.to_thread(
            chat_service.reorder_slides,
            request.session_id,
            request.new_order,
            expected_version=request.expected_version,
        )

        logger.info(
            "Reordered slides",
            extra={"new_order": request.new_order, "session_id": request.session_id},
        )
        # A reorder mutates the narrative arc with NO HTML change, so a
        # content-hash trigger would miss it entirely.
        await asyncio.to_thread(mark_dirty, request.session_id, get_current_user())
        return result

    except VersionConflictError as e:
        raise HTTPException(status_code=409, detail=str(e))
    except PermissionError as e:
        raise HTTPException(status_code=423, detail=str(e))
    except ValueError as e:
        logger.warning(f"Validation error in reorder_slides: {e}")
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        logger.error(f"Failed to reorder slides: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Internal server error")
    finally:
        await asyncio.to_thread(
            session_manager.release_session_lock,
            request.session_id,
        )


@router.patch("/{index}")
async def update_slide(index: int, request: UpdateSlideRequest, db: Session = Depends(get_db)):
    """Update a single slide's HTML.

    Requires CAN_EDIT permission.
    Uses session locking to prevent concurrent modifications.

    Args:
        index: Slide index to update
        request: UpdateSlideRequest with session_id and new HTML

    Returns:
        Updated slide information

    Raises:
        HTTPException: 403 if no permission, 400 for validation errors, 409 if session busy, 500 on error
    """
    _require_slide_permission(request.session_id, db, PermissionLevel.CAN_EDIT)
    await asyncio.to_thread(refuse_if_htmlit, request.session_id)
    session_manager = get_session_manager()

    try:
        await run_in_thread_with_context(session_manager.require_editing_lock, request.session_id)
    except PermissionError as e:
        raise HTTPException(status_code=423, detail=str(e))

    locked = await asyncio.to_thread(
        session_manager.acquire_session_lock,
        request.session_id,
    )
    if not locked:
        raise HTTPException(
            status_code=409,
            detail="Session is currently processing another request. Please wait.",
        )

    try:
        chat_service = get_chat_service()
        result = await asyncio.to_thread(
            chat_service.update_slide,
            request.session_id,
            index,
            request.html,
            expected_version=request.expected_version,
        )

        logger.info(
            "Updated slide",
            extra={"index": index, "session_id": request.session_id},
        )
        # The human HTML edit — the reason the marker exists.
        await asyncio.to_thread(mark_dirty, request.session_id, get_current_user())
        return result

    except VersionConflictError as e:
        raise HTTPException(status_code=409, detail=str(e))
    except PermissionError as e:
        raise HTTPException(status_code=423, detail=str(e))
    except ValueError as e:
        logger.warning(f"Validation error in update_slide: {e}")
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        logger.error(f"Failed to update slide: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Internal server error")
    finally:
        await asyncio.to_thread(
            session_manager.release_session_lock,
            request.session_id,
        )


class HtmlitLineRequest(BaseModel):
    """One of a person's own lines on an html-it deck: a Read aloud line or a topic's notes, as plain text.

    ``id`` is ``<slide id>/<n>``, ``/settled``, ``/whole`` or ``/notes``; ``""`` deletes the line, so the deck
    reads the model's again."""

    session_id: str
    id: str = Field(max_length=100)
    text: str = Field(max_length=htmlit_deck.LINE_MAX)
    expected_version: Optional[int] = None


@router.patch("/htmlit/lines")
async def save_htmlit_line(request: HtmlitLineRequest):
    """Save one line of an html-it deck's presenter script or notes, with no model call (Option B).

    It lives beside ``update_slide_notes``, which it mirrors (PR #395's notes save): CAN_EDIT, the editing lock (423), the session lock (409 while busy), a stale
    ``expected_version`` (409), and no save point. A slides deck, or a deck with no story, is a 409. Answers
    ``{id, text, version}``; ``version`` is the story's new version.
    """
    session_id = request.session_id
    await asyncio.to_thread(_check_deck_permission_for_session, session_id, PermissionLevel.CAN_EDIT)
    if await asyncio.to_thread(htmlit_deck.session_kind, session_id) != htmlit_deck.DECK_KIND:
        raise HTTPException(status_code=409, detail="This is not an html-it deck.")
    session_manager = get_session_manager()
    try:
        await run_in_thread_with_context(session_manager.require_editing_lock, session_id)
    except PermissionError as e:
        raise HTTPException(status_code=423, detail=str(e))
    if not await asyncio.to_thread(session_manager.acquire_session_lock, session_id):
        raise HTTPException(status_code=409, detail="Session is currently processing another request. Please wait.")
    try:
        return await run_in_thread_with_context(
            htmlit_deck.save_line, session_id, request.id, request.text, expected_version=request.expected_version
        )
    except VersionConflictError as e:
        raise HTTPException(status_code=409, detail=str(e))
    except htmlit_deck.HtmlitStoryNotBuiltError as e:
        raise HTTPException(status_code=409, detail="; ".join(e.errors))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    finally:
        await asyncio.to_thread(session_manager.release_session_lock, session_id)


class HtmlitTextRequest(BaseModel):
    """One of a person's typed-text overrides on an html-it deck: ``id`` is ``<slide id>/<child path>``, ``old`` the
    element's own text, ``text`` the typed one-line text; a blank ``text`` deletes it."""

    session_id: str
    id: str = Field(max_length=200)
    old: str = Field(max_length=htmlit_deck.TEXT_MAX)
    text: str = Field(max_length=htmlit_deck.TEXT_MAX)
    expected_version: Optional[int] = None


@router.patch("/htmlit/text")
async def save_htmlit_text(request: HtmlitTextRequest):
    """Save one typed-text override of an html-it deck, with no model call, mirroring ``save_htmlit_line``: CAN_EDIT,
    the editing lock (423), the session lock (409 while busy), a stale ``expected_version`` (409), no save point.
    A slides deck, or a deck with no story, is a 409. Answers ``{id, text, version}``."""
    session_id = request.session_id
    await asyncio.to_thread(_check_deck_permission_for_session, session_id, PermissionLevel.CAN_EDIT)
    if await asyncio.to_thread(htmlit_deck.session_kind, session_id) != htmlit_deck.DECK_KIND:
        raise HTTPException(status_code=409, detail="This is not an html-it deck.")
    session_manager = get_session_manager()
    try:
        await run_in_thread_with_context(session_manager.require_editing_lock, session_id)
    except PermissionError as e:
        raise HTTPException(status_code=423, detail=str(e))
    if not await asyncio.to_thread(session_manager.acquire_session_lock, session_id):
        raise HTTPException(status_code=409, detail="Session is currently processing another request. Please wait.")
    try:
        return await run_in_thread_with_context(
            htmlit_deck.save_text, session_id, request.id, request.old, request.text,
            expected_version=request.expected_version,
        )
    except VersionConflictError as e:
        raise HTTPException(status_code=409, detail=str(e))
    except htmlit_deck.HtmlitStoryNotBuiltError as e:
        raise HTTPException(status_code=409, detail="; ".join(e.errors))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    finally:
        await asyncio.to_thread(session_manager.release_session_lock, session_id)


class HtmlitLayoutRequest(BaseModel):
    """One of a person's moved or resized boxes on an html-it deck: ``id`` is ``<slide id>/<child path>``, ``styles``
    its ``translate``, ``width`` and ``height`` (whole canvas px), or ``null`` to put the box back where html-it put
    it. ``styles`` is required."""

    session_id: str
    id: str = Field(max_length=200)
    styles: Optional[Dict[str, str]]
    expected_version: Optional[int] = None


@router.patch("/htmlit/layout")
async def save_htmlit_layout(request: HtmlitLayoutRequest):
    """Save one box's layout on an html-it deck, with no model call, mirroring ``save_htmlit_text``: CAN_EDIT, the
    editing lock (423), the session lock (409 while busy), a stale ``expected_version`` (409), no save point. A slides
    deck, or a deck with no story, is a 409. Answers ``{id, styles, version}``."""
    session_id = request.session_id
    await asyncio.to_thread(_check_deck_permission_for_session, session_id, PermissionLevel.CAN_EDIT)
    if await asyncio.to_thread(htmlit_deck.session_kind, session_id) != htmlit_deck.DECK_KIND:
        raise HTTPException(status_code=409, detail="This is not an html-it deck.")
    session_manager = get_session_manager()
    try:
        await run_in_thread_with_context(session_manager.require_editing_lock, session_id)
    except PermissionError as e:
        raise HTTPException(status_code=423, detail=str(e))
    if not await asyncio.to_thread(session_manager.acquire_session_lock, session_id):
        raise HTTPException(status_code=409, detail="Session is currently processing another request. Please wait.")
    try:
        return await run_in_thread_with_context(
            htmlit_deck.save_layout, session_id, request.id, request.styles,
            expected_version=request.expected_version,
        )
    except VersionConflictError as e:
        raise HTTPException(status_code=409, detail=str(e))
    except htmlit_deck.HtmlitStoryNotBuiltError as e:
        raise HTTPException(status_code=409, detail="; ".join(e.errors))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    finally:
        await asyncio.to_thread(session_manager.release_session_lock, session_id)


class HtmlitLayoutItem(BaseModel):
    """One box of a hand layout gesture: ``id`` and ``styles`` as in ``HtmlitLayoutRequest`` (``styles`` required)."""

    id: str = Field(max_length=200)
    styles: Optional[Dict[str, str]]


class HtmlitLayoutsRequest(BaseModel):
    """One hand layout gesture on an html-it deck that changed several boxes: ``items`` is 1 to 20 ``{id, styles}``
    with unique ids, saved together or not at all."""

    session_id: str
    items: List[HtmlitLayoutItem]
    expected_version: Optional[int] = None


@router.patch("/htmlit/layouts")
async def save_htmlit_layouts(request: HtmlitLayoutsRequest):
    """Save every box of one hand layout gesture in one story save, mirroring ``save_htmlit_layout``: CAN_EDIT, the
    editing lock (423), the session lock (409 while busy), a stale ``expected_version`` (409), no save point. A slides
    deck, or a deck with no story, is a 409; any refused item is a 400 for the whole batch. Answers
    ``{items: [{id, styles}], version}``."""
    session_id = request.session_id
    await asyncio.to_thread(_check_deck_permission_for_session, session_id, PermissionLevel.CAN_EDIT)
    if await asyncio.to_thread(htmlit_deck.session_kind, session_id) != htmlit_deck.DECK_KIND:
        raise HTTPException(status_code=409, detail="This is not an html-it deck.")
    session_manager = get_session_manager()
    try:
        await run_in_thread_with_context(session_manager.require_editing_lock, session_id)
    except PermissionError as e:
        raise HTTPException(status_code=423, detail=str(e))
    if not await asyncio.to_thread(session_manager.acquire_session_lock, session_id):
        raise HTTPException(status_code=409, detail="Session is currently processing another request. Please wait.")
    try:
        return await run_in_thread_with_context(
            htmlit_deck.save_layouts, session_id,
            [{"id": item.id, "styles": item.styles} for item in request.items],
            expected_version=request.expected_version,
        )
    except VersionConflictError as e:
        raise HTTPException(status_code=409, detail=str(e))
    except htmlit_deck.HtmlitStoryNotBuiltError as e:
        raise HTTPException(status_code=409, detail="; ".join(e.errors))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    finally:
        await asyncio.to_thread(session_manager.release_session_lock, session_id)


class HtmlitHandItem(BaseModel):
    """One copy or one deleted element of a hand gesture: ``id`` and its ``entry`` (``null`` removes it; required)."""

    id: str = Field(max_length=200)
    entry: Optional[Dict[str, Any]]


class HtmlitHandRequest(BaseModel):
    """One Duplicate or Delete gesture on an html-it deck: its ``layout`` items (``{id, styles}``), its copies
    (``added``) and its deleted elements (``deleted``), each list at most 20 items, saved together or not at all."""

    session_id: str
    layout: List[HtmlitLayoutItem] = Field(default_factory=list, max_length=20)
    added: List[HtmlitHandItem] = Field(default_factory=list, max_length=20)
    deleted: List[HtmlitHandItem] = Field(default_factory=list, max_length=20)
    expected_version: Optional[int] = None


@router.patch("/htmlit/hand")
async def save_htmlit_hand(request: HtmlitHandRequest):
    """Save one hand gesture (a Duplicate or a Delete) in one story save, mirroring ``save_htmlit_layouts``: CAN_EDIT,
    the editing lock (423), the session lock (409 while busy), a stale ``expected_version`` (409), no save point. A
    slides deck, or a deck with no story, is a 409; any refused item, or a gesture with no item, is a 400. Answers
    ``{layout: [{id, styles}], added: [{id, entry}], deleted: [{id, entry}], version}``."""
    session_id = request.session_id
    await asyncio.to_thread(_check_deck_permission_for_session, session_id, PermissionLevel.CAN_EDIT)
    if await asyncio.to_thread(htmlit_deck.session_kind, session_id) != htmlit_deck.DECK_KIND:
        raise HTTPException(status_code=409, detail="This is not an html-it deck.")
    session_manager = get_session_manager()
    try:
        await run_in_thread_with_context(session_manager.require_editing_lock, session_id)
    except PermissionError as e:
        raise HTTPException(status_code=423, detail=str(e))
    if not await asyncio.to_thread(session_manager.acquire_session_lock, session_id):
        raise HTTPException(status_code=409, detail="Session is currently processing another request. Please wait.")
    try:
        return await run_in_thread_with_context(
            htmlit_deck.save_hand_edits, session_id,
            layout=[{"id": item.id, "styles": item.styles} for item in request.layout],
            added=[{"id": item.id, "entry": item.entry} for item in request.added],
            deleted=[{"id": item.id, "entry": item.entry} for item in request.deleted],
            expected_version=request.expected_version,
        )
    except VersionConflictError as e:
        raise HTTPException(status_code=409, detail=str(e))
    except htmlit_deck.HtmlitStoryNotBuiltError as e:
        raise HTTPException(status_code=409, detail="; ".join(e.errors))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    finally:
        await asyncio.to_thread(session_manager.release_session_lock, session_id)


class HtmlitLookRequest(BaseModel):
    """Which design system dresses an html-it deck: ``design_system_id`` is required, and ``null`` clears the look."""

    session_id: str
    design_system_id: Optional[int]
    expected_version: Optional[int] = None


@router.patch("/htmlit/look")
async def save_htmlit_look(request: HtmlitLookRequest):
    """Save the deck's look with no model call, mirroring ``save_htmlit_layout``: CAN_EDIT, the editing lock (423),
    the session lock (409 while busy), a stale ``expected_version`` (409), no save point. A design system that is
    missing, inactive or the built-in html-it one is a 400. Answers ``{design_system_id, version}``."""
    session_id = request.session_id
    await asyncio.to_thread(_check_deck_permission_for_session, session_id, PermissionLevel.CAN_EDIT)
    if await asyncio.to_thread(htmlit_deck.session_kind, session_id) != htmlit_deck.DECK_KIND:
        raise HTTPException(status_code=409, detail="This is not an html-it deck.")
    session_manager = get_session_manager()
    try:
        await run_in_thread_with_context(session_manager.require_editing_lock, session_id)
    except PermissionError as e:
        raise HTTPException(status_code=423, detail=str(e))
    if not await asyncio.to_thread(session_manager.acquire_session_lock, session_id):
        raise HTTPException(status_code=409, detail="Session is currently processing another request. Please wait.")
    try:
        return await run_in_thread_with_context(
            htmlit_deck.save_look, session_id, request.design_system_id,
            expected_version=request.expected_version,
        )
    except VersionConflictError as e:
        raise HTTPException(status_code=409, detail=str(e))
    except htmlit_deck.HtmlitStoryNotBuiltError as e:
        raise HTTPException(status_code=409, detail="; ".join(e.errors))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    finally:
        await asyncio.to_thread(session_manager.release_session_lock, session_id)


class HtmlitBuildsLevelRequest(BaseModel):
    """Which builds level an html-it deck shows: ``medium``, ``on`` or ``off``."""

    session_id: str
    level: str
    expected_version: Optional[int] = None


@router.patch("/htmlit/builds")
async def save_htmlit_builds_level(request: HtmlitBuildsLevelRequest):
    """Save the deck's builds level with no model call, mirroring ``save_htmlit_look``: CAN_EDIT, the editing lock
    (423), the session lock (409 while busy), a stale ``expected_version`` (409), no save point. A bad level is a
    400. Answers ``{builds_level, version}``."""
    session_id = request.session_id
    await asyncio.to_thread(_check_deck_permission_for_session, session_id, PermissionLevel.CAN_EDIT)
    if await asyncio.to_thread(htmlit_deck.session_kind, session_id) != htmlit_deck.DECK_KIND:
        raise HTTPException(status_code=409, detail="This is not an html-it deck.")
    session_manager = get_session_manager()
    try:
        await run_in_thread_with_context(session_manager.require_editing_lock, session_id)
    except PermissionError as e:
        raise HTTPException(status_code=423, detail=str(e))
    if not await asyncio.to_thread(session_manager.acquire_session_lock, session_id):
        raise HTTPException(status_code=409, detail="Session is currently processing another request. Please wait.")
    try:
        return await run_in_thread_with_context(
            htmlit_deck.save_builds_level, session_id, request.level,
            expected_version=request.expected_version,
        )
    except VersionConflictError as e:
        raise HTTPException(status_code=409, detail=str(e))
    except htmlit_deck.HtmlitStoryNotBuiltError as e:
        raise HTTPException(status_code=409, detail="; ".join(e.errors))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    finally:
        await asyncio.to_thread(session_manager.release_session_lock, session_id)


class HtmlitStoryRequest(BaseModel):
    """Body of ``PUT /htmlit/story``: the whole edited story."""

    session_id: str
    story: dict
    expected_version: Optional[int] = None


@router.get("/htmlit/story")
async def get_htmlit_story(session_id: str = Query(...)):
    """The html-it deck's story without a person's own edits, and its version (CAN_VIEW)."""
    await asyncio.to_thread(_check_deck_permission_for_session, session_id, PermissionLevel.CAN_VIEW)
    if await asyncio.to_thread(htmlit_deck.session_kind, session_id) != htmlit_deck.DECK_KIND:
        raise HTTPException(status_code=409, detail="This is not an html-it deck.")
    loaded = await asyncio.to_thread(htmlit_deck.load, session_id)
    if loaded is None:
        raise HTTPException(status_code=404, detail="This deck has no html-it story yet.")
    return {"story": htmlit_deck.story_for_editing(loaded["story"]), "version": loaded["version"]}


@router.put("/htmlit/story")
async def save_htmlit_story(request: HtmlitStoryRequest):
    """Save an edited story outside any chat turn, with no model call, mirroring ``save_htmlit_line``.

    CAN_EDIT (403), not an html-it deck (409), too large (413), the editing lock (423), the session lock (409 while
    busy), a stale ``expected_version`` (409), a story that fails its checks (400, a list of reasons). No save point.
    Answers ``{version}``."""
    session_id = request.session_id
    await asyncio.to_thread(_check_deck_permission_for_session, session_id, PermissionLevel.CAN_EDIT)
    if await asyncio.to_thread(htmlit_deck.session_kind, session_id) != htmlit_deck.DECK_KIND:
        raise HTTPException(status_code=409, detail="This is not an html-it deck.")
    if len(json.dumps(request.story).encode("utf-8")) > htmlit_deck.STORY_EDIT_MAX_BYTES:
        raise HTTPException(status_code=413, detail="That story is too large to save.")
    session_manager = get_session_manager()
    try:
        await run_in_thread_with_context(session_manager.require_editing_lock, session_id)
    except PermissionError as e:
        raise HTTPException(status_code=423, detail=str(e))
    if not await asyncio.to_thread(session_manager.acquire_session_lock, session_id):
        raise HTTPException(status_code=409, detail="Session is currently processing another request. Please wait.")
    try:
        return await run_in_thread_with_context(
            htmlit_deck.save_story_edit, session_id, request.story, expected_version=request.expected_version
        )
    except VersionConflictError as e:
        raise HTTPException(status_code=409, detail=str(e))
    except htmlit_deck.HtmlitStoryNotBuiltError as e:
        raise HTTPException(status_code=409, detail="; ".join(e.errors))
    except ValueError as e:
        found = e.args[0] if e.args and isinstance(e.args[0], list) else [str(e)]
        raise HTTPException(
            status_code=400,
            detail=[str(x)[: htmlit_deck.MAX_ERROR_CHARS] for x in found][: htmlit_deck.MAX_FAIL_ERRORS],
        )
    finally:
        await asyncio.to_thread(session_manager.release_session_lock, session_id)


@router.patch("/{index}/notes")
async def update_slide_notes(index: int, request: UpdateSlideNotesRequest, db: Session = Depends(get_db)):
    """Save a slide's speaker notes alone (no HTML change, no spec-dirty mark).

    Requires CAN_EDIT permission. Uses session locking like ``update_slide``.
    """
    _require_slide_permission(request.session_id, db, PermissionLevel.CAN_EDIT)
    await asyncio.to_thread(refuse_if_htmlit, request.session_id)
    session_manager = get_session_manager()

    try:
        await run_in_thread_with_context(session_manager.require_editing_lock, request.session_id)
    except PermissionError as e:
        raise HTTPException(status_code=423, detail=str(e))

    locked = await asyncio.to_thread(
        session_manager.acquire_session_lock,
        request.session_id,
    )
    if not locked:
        raise HTTPException(
            status_code=409,
            detail="Session is currently processing another request. Please wait.",
        )

    try:
        chat_service = get_chat_service()
        result = await asyncio.to_thread(
            chat_service.update_slide_notes,
            request.session_id,
            index,
            request.speaker_notes,
            talk_track=request.talk_track,
            slide_id=request.slide_id,
            expected_version=request.expected_version,
        )
        logger.info(
            "Updated slide notes",
            extra={"index": index, "session_id": request.session_id},
        )
        return result

    except VersionConflictError as e:
        raise HTTPException(status_code=409, detail=str(e))
    except PermissionError as e:
        raise HTTPException(status_code=423, detail=str(e))
    except ValueError as e:
        logger.warning(f"Validation error in update_slide_notes: {e}")
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        logger.error(f"Failed to update slide notes: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Internal server error")
    finally:
        await asyncio.to_thread(
            session_manager.release_session_lock,
            request.session_id,
        )


@router.post("/{index}/duplicate")
async def duplicate_slide(index: int, request: SlideActionRequest, db: Session = Depends(get_db)):
    """Duplicate a slide.

    Requires CAN_EDIT permission.
    Uses session locking to prevent concurrent modifications.

    Args:
        index: Slide index to duplicate
        request: SlideActionRequest with session_id

    Returns:
        Updated slide deck

    Raises:
        HTTPException: 403 if no permission, 400 for validation errors, 409 if session busy, 500 on error
    """
    _require_slide_permission(request.session_id, db, PermissionLevel.CAN_EDIT)
    await asyncio.to_thread(refuse_if_htmlit, request.session_id)
    
    session_manager = get_session_manager()

    try:
        await run_in_thread_with_context(session_manager.require_editing_lock, request.session_id)
    except PermissionError as e:
        raise HTTPException(status_code=423, detail=str(e))

    locked = await asyncio.to_thread(
        session_manager.acquire_session_lock,
        request.session_id,
    )
    if not locked:
        raise HTTPException(
            status_code=409,
            detail="Session is currently processing another request. Please wait.",
        )

    try:
        chat_service = get_chat_service()
        result = await asyncio.to_thread(
            chat_service.duplicate_slide,
            request.session_id,
            index,
            expected_version=request.expected_version,
        )

        logger.info(
            "Duplicated slide",
            extra={"index": index, "session_id": request.session_id},
        )
        # A slide was added: the deck's slide list no longer matches the spec's.
        await asyncio.to_thread(mark_dirty, request.session_id, get_current_user())
        return result

    except VersionConflictError as e:
        raise HTTPException(status_code=409, detail=str(e))
    except PermissionError as e:
        raise HTTPException(status_code=423, detail=str(e))
    except ValueError as e:
        logger.warning(f"Validation error in duplicate_slide: {e}")
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        logger.error(f"Failed to duplicate slide: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Internal server error")
    finally:
        await asyncio.to_thread(
            session_manager.release_session_lock,
            request.session_id,
        )


@router.delete("/{index}")
async def delete_slide(
    index: int,
    session_id: str = Query(..., description="Session ID"),
    expected_version: Optional[int] = Query(None, description="Expected deck version for optimistic locking"),
    db: Session = Depends(get_db),
):
    """Delete a slide.

    Requires CAN_EDIT permission.
    Uses session locking to prevent concurrent modifications.

    Args:
        index: Slide index to delete
        session_id: Session identifier
        expected_version: If provided, reject when stale

    Returns:
        Updated slide deck

    Raises:
        HTTPException: 403 if no permission, 400 for validation errors, 409 if session busy or version conflict, 500 on error
    """
    _require_slide_permission(session_id, db, PermissionLevel.CAN_EDIT)
    await asyncio.to_thread(refuse_if_htmlit, session_id)
    
    session_manager = get_session_manager()

    try:
        await run_in_thread_with_context(session_manager.require_editing_lock, session_id)
    except PermissionError as e:
        raise HTTPException(status_code=423, detail=str(e))

    locked = await asyncio.to_thread(
        session_manager.acquire_session_lock,
        session_id,
    )
    if not locked:
        raise HTTPException(
            status_code=409,
            detail="Session is currently processing another request. Please wait.",
        )

    try:
        chat_service = get_chat_service()
        result = await asyncio.to_thread(
            chat_service.delete_slide,
            session_id,
            index,
            expected_version=expected_version,
        )

        logger.info(
            "Deleted slide",
            extra={"index": index, "session_id": session_id},
        )
        # A slide was removed.  Note this handler takes session_id from the query
        # string, not a request body.
        await asyncio.to_thread(mark_dirty, session_id, get_current_user())
        return result

    except VersionConflictError as e:
        raise HTTPException(status_code=409, detail=str(e))
    except PermissionError as e:
        raise HTTPException(status_code=423, detail=str(e))
    except ValueError as e:
        logger.warning(f"Validation error in delete_slide: {e}")
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        logger.error(f"Failed to delete slide: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Internal server error")
    finally:
        await asyncio.to_thread(
            session_manager.release_session_lock,
            session_id,
        )


@router.patch("/{index}/verification")
async def update_slide_verification(index: int, request: UpdateVerificationRequest):
    """Update a slide's verification result in verification_map.

    Note: With the content hash approach, verification is normally saved
    automatically by the verify_slide endpoint. This endpoint can be used
    to explicitly save or clear verification results.
    
    When verification is None (clearing), this is typically not needed
    because editing a slide changes its content hash, so the old verification
    naturally won't match.

    Args:
        index: Slide index to update
        request: UpdateVerificationRequest with session_id and verification result

    Returns:
        Updated slide deck with verification merged

    Raises:
        HTTPException: 400 for validation errors, 404 if slide not found, 500 on error
    """
    # SDR-4437 HIGH-1: version/verification writes require CAN_EDIT.
    _check_deck_permission_for_session(request.session_id, PermissionLevel.CAN_EDIT)
    await asyncio.to_thread(refuse_if_htmlit, request.session_id)

    from src.utils.slide_hash import compute_slide_hash

    session_manager = get_session_manager()

    try:
        # Get current deck
        deck = await asyncio.to_thread(
            session_manager.get_slide_deck,
            request.session_id,
        )

        if not deck:
            raise HTTPException(status_code=404, detail="No slide deck found")

        slides = deck.get("slides", [])
        if index < 0 or index >= len(slides):
            raise HTTPException(
                status_code=400,
                detail=f"Slide index {index} out of range (0-{len(slides)-1})",
            )

        slide = slides[index]
        slide_html = slide.get("html", "")
        content_hash = compute_slide_hash(slide_html)

        if request.verification is not None:
            # Save verification by content hash (row-level merge)
            await asyncio.to_thread(
                session_manager.write_slide_verification,
                request.session_id,
                index,
                {content_hash: request.verification},
            )
            
            logger.info(
                "Updated slide verification",
                extra={
                    "index": index,
                    "session_id": request.session_id,
                    "content_hash": content_hash,
                    "has_verification": True,
                },
            )
        else:
            # Clearing verification is typically not needed with hash-based approach
            # The old verification naturally won't match after content edit
            logger.info(
                "Clear verification request (no-op with hash-based storage)",
                extra={
                    "index": index,
                    "session_id": request.session_id,
                },
            )

        # Reload deck to get updated verification merged in
        updated_deck = await asyncio.to_thread(
            session_manager.get_slide_deck,
            request.session_id,
        )

        return updated_deck

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to update slide verification: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Internal server error")


# ============================================================================
# Version / Save Point Endpoints
# ============================================================================


class RestoreVersionRequest(BaseModel):
    """Request to restore a version."""

    session_id: str


class CreateVersionRequest(BaseModel):
    """Request to create a save point."""

    session_id: str
    description: str


class UpdateVersionVerificationRequest(BaseModel):
    """Request to update verification on an existing version."""

    session_id: str
    verification_map: dict


@router.post("/versions/create")
async def create_version(request: CreateVersionRequest):
    """Create a save point for the current deck state.

    Called by frontend after auto-verification completes to ensure
    the save point captures the verification results.

    Args:
        request: CreateVersionRequest with session_id and description

    Returns:
        Created version info

    Raises:
        HTTPException: 400 if no deck exists, 500 on error
    """
    # SDR-4437 HIGH-1: version/verification writes require CAN_EDIT.
    _check_deck_permission_for_session(request.session_id, PermissionLevel.CAN_EDIT)

    # Outside the try: a failed lookup raises HtmlitKindUnavailableError, which
    # the app's handler answers with 503 (the except below would make it a 500).
    # Both reads block on the database, so they run off the event loop as the
    # other html-it guard calls do.
    kind = await asyncio.to_thread(htmlit_deck.session_kind, request.session_id)

    try:
        if kind == "htmlit":
            loaded = await asyncio.to_thread(htmlit_deck.load, request.session_id)
            if loaded is None:
                raise ValueError("No html-it story available to save")
            version_info = await asyncio.to_thread(
                get_session_manager().create_version,
                session_id=request.session_id,
                description=request.description,
                deck_dict=htmlit_deck.save_point_snapshot(loaded["story"]),
                verification_map={},
            )
        else:
            chat_service = get_chat_service()
            version_info = await asyncio.to_thread(
                chat_service.create_save_point,
                request.session_id,
                request.description,
            )

        logger.info(
            "Created save point via API",
            extra={
                "session_id": request.session_id,
                "version_number": version_info.get("version_number"),
                "description": request.description,
            },
        )
        return version_info

    except ValueError as e:
        logger.warning(f"Validation error in create_version: {e}")
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        logger.error(f"Failed to create version: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Internal server error")


@router.patch("/versions/{version_number}/verification")
async def update_version_verification(
    version_number: int,
    request: UpdateVersionVerificationRequest,
):
    """Update verification results on an existing save point.

    Called by the frontend after auto-verification completes to backfill
    verification results onto a save point that was created before
    verification ran.

    Args:
        version_number: Version to update
        request: UpdateVersionVerificationRequest with session_id and verification_map

    Returns:
        Updated version info

    Raises:
        HTTPException: 400 if version not found, 500 on error
    """
    # SDR-4437 HIGH-1: version/verification writes require CAN_EDIT.
    _check_deck_permission_for_session(request.session_id, PermissionLevel.CAN_EDIT)
    await asyncio.to_thread(refuse_if_htmlit, request.session_id)

    try:
        session_manager = get_session_manager()
        result = await asyncio.to_thread(
            session_manager.update_version_verification,
            request.session_id,
            version_number,
            request.verification_map,
        )

        logger.info(
            "Updated version verification via API",
            extra={
                "session_id": request.session_id,
                "version_number": version_number,
            },
        )
        return result

    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        logger.error(f"Failed to update version verification: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Internal server error")


class SyncVerificationRequest(BaseModel):
    """Request to sync verification onto the latest save point."""

    session_id: str


@router.post("/versions/sync-verification")
async def sync_latest_version_verification(request: SyncVerificationRequest):
    """Sync the current session verification_map onto the latest save point.

    Called by the frontend after auto-verification completes. The backend
    reads the current verification_map from the session and updates the
    most recent version with it.

    Args:
        request: SyncVerificationRequest with session_id

    Returns:
        Updated version info, or empty dict if no versions exist
    """
    # SDR-4437 HIGH-1: version/verification writes require CAN_EDIT.
    _check_deck_permission_for_session(request.session_id, PermissionLevel.CAN_EDIT)
    await asyncio.to_thread(refuse_if_htmlit, request.session_id)

    try:
        session_manager = get_session_manager()

        # Get latest version number
        versions = await asyncio.to_thread(
            session_manager.list_versions,
            request.session_id,
        )
        if not versions:
            return {}

        latest_version = versions[0]["version_number"]

        # Get current verification map from session
        verification_map = await asyncio.to_thread(
            session_manager.get_verification_map,
            request.session_id,
        )

        if not verification_map:
            return {}

        # Update the latest version
        result = await asyncio.to_thread(
            session_manager.update_version_verification,
            request.session_id,
            latest_version,
            verification_map,
        )

        logger.info(
            "Synced verification to latest version",
            extra={
                "session_id": request.session_id,
                "version_number": latest_version,
                "verification_entries": len(verification_map),
            },
        )
        return result

    except Exception as e:
        logger.error(f"Failed to sync version verification: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Internal server error")


@router.get("/versions")
async def list_versions(session_id: str = Query(..., description="Session ID")):
    """List all save points for a session.

    Args:
        session_id: Session identifier

    Returns:
        List of version info dictionaries (newest first)

    Raises:
        HTTPException: 404 if session not found, 500 on error
    """
    # SDR-4437 HIGH-1: version reads require CAN_VIEW.
    _check_deck_permission_for_session(session_id, PermissionLevel.CAN_VIEW)

    session_manager = get_session_manager()

    try:
        versions = await asyncio.to_thread(
            session_manager.list_versions,
            session_id,
        )

        logger.info(
            "Listed versions",
            extra={"session_id": session_id, "count": len(versions)},
        )
        return {"versions": versions, "current_version": versions[0]["version_number"] if versions else None}

    except SessionNotFoundError:
        # Session hasn't been persisted yet (local UUID) - return empty list
        return {"versions": [], "current_version": None}
    except Exception as e:
        logger.error(f"Failed to list versions: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Internal server error")


# NOTE: must be registered BEFORE the parameterized "/versions/{version_number}"
# route below — otherwise "current" matches {version_number}, fails int parsing,
# and the request 422s before this handler (and its permission gate) ever runs.
@router.get("/versions/current")
async def get_current_version(session_id: str = Query(..., description="Session ID")):
    """Get the current (latest) version number.

    Args:
        session_id: Session identifier

    Returns:
        Current version number or null if no versions exist

    Raises:
        HTTPException: 500 on error
    """
    # SDR-4437 HIGH-1: version reads require CAN_VIEW.
    _check_deck_permission_for_session(session_id, PermissionLevel.CAN_VIEW)

    session_manager = get_session_manager()

    try:
        version_number = await asyncio.to_thread(
            session_manager.get_current_version_number,
            session_id,
        )

        return {"current_version": version_number}

    except SessionNotFoundError:
        # Session hasn't been persisted yet (local UUID) - no versions
        return {"current_version": None}
    except Exception as e:
        logger.error(f"Failed to get current version: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Internal server error")


@router.get("/versions/{version_number}")
async def preview_version(
    version_number: int,
    session_id: str = Query(..., description="Session ID"),
):
    """Preview a specific save point.

    Returns the full deck snapshot for the version without restoring it.
    Use this for the preview feature before deciding to revert.

    Args:
        version_number: Version number to preview
        session_id: Session identifier

    Returns:
        Version data including full deck snapshot

    Raises:
        HTTPException: 404 if version not found, 500 on error
    """
    # SDR-4437 HIGH-1: version reads require CAN_VIEW.
    _check_deck_permission_for_session(session_id, PermissionLevel.CAN_VIEW)

    session_manager = get_session_manager()

    try:
        version = await asyncio.to_thread(
            session_manager.get_version,
            session_id,
            version_number,
        )

        if not version:
            raise HTTPException(
                status_code=404,
                detail=f"Version {version_number} not found",
            )

        logger.info(
            "Previewed version",
            extra={"session_id": session_id, "version_number": version_number},
        )
        return version

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to preview version: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Internal server error")


@router.post("/versions/{version_number}/restore")
async def restore_version(version_number: int, request: RestoreVersionRequest):
    """Restore to a specific save point.

    This will:
    1. Restore the deck to the specified version
    2. Delete all versions newer than the restored one
    3. Update the current deck in the database

    Uses session locking to prevent concurrent modifications.

    Args:
        version_number: Version number to restore to
        request: RestoreVersionRequest with session_id

    Returns:
        Restored deck data

    Raises:
        HTTPException: 400 if version not found, 409 if session busy, 500 on error
    """
    # SDR-4437 HIGH-1: restore is destructive (deletes newer versions) — CAN_MANAGE.
    _check_deck_permission_for_session(request.session_id, PermissionLevel.CAN_MANAGE)

    session_manager = get_session_manager()

    locked = await asyncio.to_thread(
        session_manager.acquire_session_lock,
        request.session_id,
    )
    if not locked:
        raise HTTPException(
            status_code=409,
            detail="Session is currently processing another request. Please wait.",
        )

    try:
        result = await run_in_thread_with_context(
            session_manager.restore_version,
            request.session_id,
            version_number,
        )

        # Also update the in-memory cache in chat_service
        chat_service = get_chat_service()
        await asyncio.to_thread(
            chat_service.reload_deck_from_database,
            request.session_id,
        )

        logger.info(
            "Restored version",
            extra={
                "session_id": request.session_id,
                "version_number": version_number,
                "deleted_versions": result.get("deleted_versions", 0),
            },
        )
        return result

    except PermissionError as e:
        raise HTTPException(status_code=423, detail=str(e))
    except ValueError as e:
        logger.warning(f"Validation error in restore_version: {e}")
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        logger.error(f"Failed to restore version: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Internal server error")
    finally:
        await asyncio.to_thread(
            session_manager.release_session_lock,
            request.session_id,
        )


