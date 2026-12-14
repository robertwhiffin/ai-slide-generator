"""Simplified profile routes — profiles are named snapshots of agent_config."""

import logging
from datetime import datetime
from typing import Any, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from src.api.routes._authz import _check_deck_permission_for_session, require_admin
from src.api.schemas.agent_config import (
    AgentConfig,
    resolve_agent_config,
    sanitize_agent_config_for_persist,
)
from src.api.services.session_manager import SessionNotFoundError, get_session_manager
from src.core.database import get_db_session
from src.core.permission_context import get_permission_context
from src.core.user_context import get_current_user
from src.database.models.profile import ConfigProfile
from src.database.models.profile_contributor import PermissionLevel
from src.database.models.session import UserSession
from src.services.permission_service import get_permission_service

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/profiles", tags=["profiles"])
load_router = APIRouter(prefix="/api/sessions", tags=["profiles"])


# ── request/response schemas ─────────────────────────────────────────────


class SaveProfileRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)
    description: Optional[str] = None
    agent_config: Optional[AgentConfig] = None  # Client-side config takes precedence over session


class CreateProfileRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)
    description: Optional[str] = None
    agent_config: AgentConfig


class UpdateProfileRequest(BaseModel):
    name: Optional[str] = Field(None, min_length=1, max_length=100)
    description: Optional[str] = None
    is_default: Optional[bool] = None


# ── helpers ───────────────────────────────────────────────────────────────


def _without_template_id(agent_config: Any) -> Optional[dict]:
    """Return the config with ``template_id`` nulled.

    Template selection is SESSION-SCOPED state (a per-session choice, like a
    Genie ``conversation_id``): profiles are user-global snapshots and must
    never carry it, or loading a profile would resurrect another session's
    template pin. Applied on READ too, so legacy profile rows that stored a
    ``template_id`` before this rule existed can never leak one.
    """
    if not isinstance(agent_config, dict):
        return agent_config
    if agent_config.get("template_id") is None and "template_id" in agent_config:
        return agent_config
    return {**agent_config, "template_id": None}


def _sanitize_profile_config(raw: Optional[dict | AgentConfig]) -> Optional[dict]:
    """Strip all session-scoped state before storing or comparing a profile."""
    sanitized = sanitize_agent_config_for_persist(raw)
    return _without_template_id(sanitized)


def _profile_to_dict(profile: ConfigProfile) -> dict:
    """Serialize a profile to a dict, eagerly reading all fields."""
    return {
        "id": profile.id,
        "name": profile.name,
        "description": profile.description,
        "is_default": profile.is_default,
        "agent_config": _without_template_id(profile.agent_config),
        "created_at": profile.created_at.isoformat() if profile.created_at else None,
        "created_by": profile.created_by,
        "updated_at": profile.updated_at.isoformat() if profile.updated_at else None,
    }


def _normalized_config_for_compare(raw: Optional[dict | AgentConfig]) -> dict:
    """Normalize agent_config for duplicate-profile comparison."""
    if isinstance(raw, AgentConfig):
        resolved = raw
    else:
        resolved = resolve_agent_config(raw)
    normalized = _sanitize_profile_config(resolved)
    return normalized if normalized is not None else AgentConfig().model_dump()


def _get_profile(db, profile_id: int) -> ConfigProfile:
    """Load a profile by ID, raising 404 if not found or deleted."""
    profile = (
        db.query(ConfigProfile)
        .filter(ConfigProfile.id == profile_id, ConfigProfile.is_deleted == False)  # noqa: E712
        .first()
    )
    if not profile:
        raise HTTPException(status_code=404, detail=f"Profile not found: {profile_id}")
    # Eagerly access agent_config to avoid DetachedInstanceError after session close
    _ = profile.agent_config
    return profile


# ── routes ────────────────────────────────────────────────────────────────


@router.get("")
async def list_profiles():
    """List non-deleted profiles accessible to the current user."""
    perm_ctx = get_permission_context()
    perm_service = get_permission_service()

    with get_db_session() as db:
        accessible_ids = set(perm_service.get_accessible_profile_ids(
            db,
            user_id=perm_ctx.user_id if perm_ctx else None,
            user_name=perm_ctx.user_name if perm_ctx else None,
            group_ids=perm_ctx.group_ids if perm_ctx else None,
        ))

        profiles = (
            db.query(ConfigProfile)
            .filter(
                ConfigProfile.is_deleted == False,  # noqa: E712
                ConfigProfile.id.in_(accessible_ids) if accessible_ids else False,
            )
            .order_by(ConfigProfile.name)
            .all()
        )
        return [_profile_to_dict(p) for p in profiles]


@router.post("", status_code=201)
async def create_profile(body: CreateProfileRequest):
    """Create a profile directly from a provided agent_config (no session required)."""
    config_dict = _sanitize_profile_config(body.agent_config)

    with get_db_session() as db:
        # Check for duplicate agent_config among non-deleted profiles
        existing_profiles = (
            db.query(ConfigProfile)
            .filter(ConfigProfile.is_deleted == False)  # noqa: E712
            .all()
        )
        for existing in existing_profiles:
            existing_config = _normalized_config_for_compare(existing.agent_config)
            if existing_config == config_dict:
                raise HTTPException(
                    status_code=409,
                    detail=f"A profile with this configuration already exists: '{existing.name}'",
                )

        current_user = get_current_user()
        profile = ConfigProfile(
            name=body.name,
            description=body.description,
            agent_config=config_dict,
            created_by=current_user,
        )
        db.add(profile)
        db.flush()
        result = _profile_to_dict(profile)

    return result


@router.post("/save-from-session/{session_id}", status_code=201)
async def save_from_session(session_id: str, body: SaveProfileRequest):
    """Snapshot a session's agent_config into a new named profile."""
    # Get agent_config from session
    try:
        mgr = get_session_manager()
        session = mgr.get_session(session_id)
    except SessionNotFoundError:
        raise HTTPException(status_code=404, detail=f"Session not found: {session_id}")

    # Permission check: caller must be session creator OR have deck access
    perm_ctx = get_permission_context()
    created_by = session.get("created_by")
    is_creator = perm_ctx and perm_ctx.user_name and perm_ctx.user_name == created_by
    if not is_creator:
        # Check deck-level access
        root_id = session.get("parent_session_internal_id") or session.get("id")
        perm_service = get_permission_service()
        with get_db_session() as db:
            deck_perm = perm_service.get_deck_permission(
                db, root_id,
                user_id=perm_ctx.user_id if perm_ctx else None,
                user_name=perm_ctx.user_name if perm_ctx else None,
                group_ids=perm_ctx.group_ids if perm_ctx else None,
            )
        if deck_perm is None:
            raise HTTPException(
                status_code=403,
                detail="You don't have permission to save a profile from this session",
            )

    # Prefer client-side config (has resolved defaults) over session's stored config
    if body.agent_config:
        config_dict = _sanitize_profile_config(body.agent_config)
    else:
        config_dict = _sanitize_profile_config(
            resolve_agent_config(session.get("agent_config"))
        )

    with get_db_session() as db:
        # Check for duplicate agent_config among non-deleted profiles
        existing_profiles = (
            db.query(ConfigProfile)
            .filter(ConfigProfile.is_deleted == False)  # noqa: E712
            .all()
        )
        for existing in existing_profiles:
            existing_config = _normalized_config_for_compare(existing.agent_config)
            if existing_config == config_dict:
                raise HTTPException(
                    status_code=409,
                    detail=f"A profile with this configuration already exists: '{existing.name}'",
                )

        current_user = get_current_user()
        profile = ConfigProfile(
            name=body.name,
            description=body.description,
            agent_config=config_dict,
            created_by=current_user,
        )
        db.add(profile)
        db.flush()  # get the id
        result = _profile_to_dict(profile)

    return result


@load_router.post("/{session_id}/load-profile/{profile_id}")
async def load_profile_into_session(session_id: str, profile_id: int):
    """Copy a profile's agent_config into a session. Requires CAN_USE on the profile."""
    # SDR-4437 HIGH-1 (found in plan verification): loading a profile writes
    # session.agent_config into an arbitrary session_id — same write as the
    # agent-config PUT, same gate: CAN_MANAGE on the session's deck.
    _check_deck_permission_for_session(session_id, PermissionLevel.CAN_MANAGE)
    perm_service = get_permission_service()
    with get_db_session() as db:
        perm_service.require_use_profile(db, profile_id)
        profile = _get_profile(db, profile_id)
        agent_config = profile.agent_config

        # Write to session
        session = (
            db.query(UserSession)
            .filter(UserSession.session_id == session_id)
            .first()
        )
        if not session:
            raise HTTPException(status_code=404, detail=f"Session not found: {session_id}")

        config = resolve_agent_config(agent_config)
        # Legacy profile rows may still carry a template_id from before the
        # session-scoped rule; never let it enter the target session.
        config.template_id = None
        # A Legacy deck never keeps the html-it row: strip against the owner's mode.
        from src.services import htmlit_deck

        owner = get_session_manager()._get_deck_owner_session(db, session)
        stored = htmlit_deck.strip_for_legacy(config.model_dump(), owner.deck_mode, db)
        session.agent_config = stored

    return {"status": "loaded", "agent_config": stored}


@router.put("/{profile_id}")
async def update_profile(profile_id: int, body: UpdateProfileRequest):
    """Update profile name, description, or is_default. Requires CAN_EDIT."""
    perm_service = get_permission_service()
    with get_db_session() as db:
        perm_service.require_edit_profile(db, profile_id)
        profile = _get_profile(db, profile_id)

        if body.is_default is not None:
            # is_default is workspace-wide; promoting or demoting it is an admin action.
            require_admin()

        if body.name is not None:
            profile.name = body.name
        if body.description is not None:
            profile.description = body.description
        if body.is_default is True:
            # Clear default flag on all other profiles
            from sqlalchemy import update

            db.execute(
                update(ConfigProfile)
                .where(ConfigProfile.id != profile_id)
                .values(is_default=False)
            )
            profile.is_default = True
        elif body.is_default is False:
            profile.is_default = False

        result = _profile_to_dict(profile)

    return result


@router.delete("/{profile_id}")
async def delete_profile(profile_id: int):
    """Soft-delete a profile. Requires CAN_MANAGE."""
    perm_service = get_permission_service()
    with get_db_session() as db:
        perm_service.require_manage_profile(db, profile_id)
        profile = _get_profile(db, profile_id)
        profile.is_deleted = True
        profile.deleted_at = datetime.utcnow()

    return {"status": "deleted", "id": profile_id}
