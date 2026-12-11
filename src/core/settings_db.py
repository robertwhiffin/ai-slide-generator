"""
Database-backed application settings.

This module provides settings loaded from the database configuration system.
Configuration profiles are stored in PostgreSQL/Lakebase and managed via the
settings API endpoints.
"""

import logging
import os
from functools import lru_cache
from typing import Any, Literal, Optional

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from sqlalchemy.orm import Session

from src.core.database import get_db_session
from src.database.models import (
    ConfigGenieSpace,
    ConfigProfile,
    ConfigPrompts,
)

logger = logging.getLogger(__name__)

# Global variable to track the currently active profile
_active_profile_id: Optional[int] = None

LLMJudgeBackend = Literal["mlflow", "direct"]


def normalize_llm_judge_backend(value: Optional[str]) -> LLMJudgeBackend:
    """Return ``direct`` only when value is exactly that; otherwise ``mlflow`` (default)."""
    if (value or "").strip().lower() == "direct":
        return "direct"
    return "mlflow"


def resolve_config_profile_for_judge_backend(db: Session) -> Optional[ConfigProfile]:
    """Row that stores ``llm_judge_backend`` for the workspace.

    Prefer ``is_default=True`` among non-deleted profiles. If none (for example
    Databricks deploys that never ran YAML seed), use the oldest non-deleted
    profile by id so a single user-created profile still works.
    """
    p = (
        db.query(ConfigProfile)
        .filter(
            ConfigProfile.is_default == True,  # noqa: E712
            ConfigProfile.is_deleted == False,  # noqa: E712
        )
        .order_by(ConfigProfile.id)
        .first()
    )
    if p is not None:
        return p
    return (
        db.query(ConfigProfile)
        .filter(ConfigProfile.is_deleted == False)  # noqa: E712
        .order_by(ConfigProfile.id)
        .first()
    )


def get_default_slide_style_id() -> Optional[int]:
    """Return the ID of the tellr-configured default slide style, or ``None``.

    Resolves the primary ``is_default=True`` row from ``slide_style_library``;
    falls back to ``is_system=True`` as a defensive mid-migration safety net.
    Used by both the browser chat flow and the MCP ``create_deck`` tool so new
    sessions pick up the user-configured default when no explicit
    ``slide_style_id`` is supplied.

    BOTH queries order by id, so when several rows tie the LOWEST id wins. That
    is not cosmetic: the frontend applies exactly this rule
    (``AgentConfigContext.pickSeededDefaultStyle`` sorts by id), and an unordered
    ``.first()`` has no defined row order — so with more than one candidate the
    two sides could resolve DIFFERENT styles, non-deterministically. Ordering by
    id is stable and unaffected by renaming a style.
    """
    from src.database.models import SlideStyleLibrary

    try:
        with get_db_session() as db:
            # Primary: explicit default (lowest id among ties)
            style = (
                db.query(SlideStyleLibrary.id)
                .filter(
                    SlideStyleLibrary.is_default == True,  # noqa: E712
                    SlideStyleLibrary.is_active == True,  # noqa: E712
                )
                .order_by(SlideStyleLibrary.id)
                .first()
            )
            if style:
                return style.id

            # Fallback: system style (defensive, for mid-migration)
            style = (
                db.query(SlideStyleLibrary.id)
                .filter(
                    SlideStyleLibrary.is_system == True,  # noqa: E712
                    SlideStyleLibrary.is_active == True,  # noqa: E712
                )
                .order_by(SlideStyleLibrary.id)
                .first()
            )
            return style.id if style else None
    except Exception:
        # Column may not exist yet (pre-migration)
        return None


def get_default_design_system_id() -> Optional[int]:
    """Return the ID of the org-default design system, or ``None``.

    The design-system counterpart of :func:`get_default_slide_style_id`:
    resolves the ``is_default=True`` row from ``design_system``, restricted to
    ACTIVE (non-soft-deleted) rows so a deleted default never resolves. Used by
    both the browser chat flow and the MCP ``create_deck`` tool so new sessions
    pick up the configured org default when no explicit ``design_system_id`` is
    supplied.

    There is deliberately no ``is_system`` fallback (the slide-style helper's
    mid-migration safety net): every design system is user-uploaded except the one
    built-in html-it row (``created_by = "system:htmlit"``), which the startup seed
    makes the default once and an admin may un-default or delete like any other.
    So "no default configured" is a normal state that must resolve to ``None``
    rather than to an arbitrary bundle. Swallows errors for pre-migration databases
    where the column may not exist yet, matching the slide-style helper.
    """
    from src.database.models import DesignSystem

    try:
        with get_db_session() as db:
            row = (
                db.query(DesignSystem.id)
                .filter(
                    DesignSystem.is_default == True,  # noqa: E712
                    DesignSystem.is_active == True,  # noqa: E712
                )
                .order_by(DesignSystem.id)
                .first()
            )
            return row.id if row else None
    except Exception:
        # Column/table may not exist yet (pre-migration)
        return None


def get_default_template_id(design_system_id: Optional[int]) -> Optional[int]:
    """Return the default template of *design_system_id*, or ``None``.

    The template counterpart of :func:`get_default_design_system_id`: resolves the
    ``is_default=True`` template row of that design system, only while the system
    itself is ACTIVE. Used to seed the template pin of a new session and as the
    architect's fallback for an unpinned session, so a deck on a design system
    binds to a template's sections instead of improvising markup.

    Like the design-system default there is no fallback to an arbitrary template:
    "no default template" is a normal state and resolves to ``None``. Swallows
    errors for pre-migration databases where the column may not exist yet.
    """
    if design_system_id is None:
        return None

    from src.database.models import DesignSystem, DesignSystemTemplate

    try:
        with get_db_session() as db:
            row = (
                db.query(DesignSystemTemplate.id)
                .join(DesignSystem, DesignSystem.id == DesignSystemTemplate.design_system_id)
                .filter(
                    DesignSystemTemplate.design_system_id == design_system_id,
                    DesignSystemTemplate.is_default == True,  # noqa: E712
                    DesignSystem.is_active == True,  # noqa: E712
                )
                .order_by(DesignSystemTemplate.id)
                .first()
            )
            return row.id if row else None
    except Exception:
        # Column/table may not exist yet (pre-migration)
        return None


def get_genie_one_default() -> bool:
    """Whether an admin has turned on "Add Genie One to new decks".

    Read fresh on every call (never cached in-process), so a change made on one
    worker reaches every worker's next new session. Used by the browser chat flow
    to seed a new session's tools and by ``GET /api/tools/genie-one-default``.
    Off when unset, and when the table does not exist yet.
    """
    from src.services.workspace_settings import genie_one_default

    try:
        with get_db_session() as db:
            return genie_one_default(db)
    except Exception:
        # Table may not exist yet (pre-migration)
        return False


class GenieSettings(BaseSettings):
    """Genie configuration settings."""

    model_config = SettingsConfigDict(extra="allow", populate_by_name=True)

    space_id: str = Field(alias="default_space_id")
    description: str = Field(default="")


class APISettings(BaseSettings):
    """API configuration settings (from environment/defaults)."""

    host: str = "0.0.0.0"
    port: int = 8000
    cors_enabled: bool = True
    cors_origins: list[str] = Field(default_factory=lambda: [
        "http://localhost:3000",
        "http://localhost:5173",
    ])
    request_timeout: int = 180
    max_concurrent_requests: int = 10


class OutputSettings(BaseSettings):
    """Output configuration settings (from environment/defaults)."""

    html_template: str = "professional"
    include_metadata: bool = True
    include_source_citations: bool = True


class LoggingSettings(BaseSettings):
    """Logging configuration settings (from environment/defaults)."""

    level: str = "INFO"
    format: str = "json"
    include_request_id: bool = True
    log_file: str = "logs/app.log"
    max_file_size_mb: int = 10
    backup_count: int = 5


class FeatureFlags(BaseSettings):
    """Feature flags for optional functionality."""

    enable_caching: bool = False
    enable_streaming: bool = False
    enable_batch_processing: bool = False


class AppSettings(BaseSettings):
    """
    Main application settings loaded from database.

    This replaces the YAML-based configuration with database-backed profiles.
    Secrets still come from environment variables.
    """

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="allow",
    )

    # Database connection
    database_url: str = Field(default="")

    # Profile info
    profile_id: int
    profile_name: str

    # Secrets from environment variables
    databricks_host: str = Field(default="", description="Databricks workspace URL")
    databricks_token: str = Field(default="", description="Databricks access token")

    # Configuration from database
    genie: Optional[GenieSettings] = None  # Optional - enables data queries when configured

    # Prompts (from database)
    prompts: dict[str, Any] = Field(default_factory=dict)

    # Static configuration (from defaults/environment)
    api: APISettings = Field(default_factory=APISettings)
    output: OutputSettings = Field(default_factory=OutputSettings)
    logging: LoggingSettings = Field(default_factory=LoggingSettings)
    features: FeatureFlags = Field(default_factory=FeatureFlags)

    # Environment identifier
    environment: str = "development"

    # Slide verification judge (from default config profile; see Admin Judge panel)
    llm_judge_backend: LLMJudgeBackend = "mlflow"

    @field_validator("databricks_host")
    @classmethod
    def validate_databricks_host(cls, v: str) -> str:
        if not v:
            return ""
        # Automatically add https:// if missing
        if not v.startswith(("https://", "http://")):
            v = f"https://{v}"
        return v.rstrip("/")


def get_active_profile_id() -> Optional[int]:
    """Return the currently active profile ID."""
    return _active_profile_id


def load_settings_from_database(profile_id: Optional[int] = None) -> AppSettings:
    """
    Load settings from database profile.

    Args:
        profile_id: Specific profile ID to load, or None for default (or active profile)

    Returns:
        AppSettings instance with database-backed configuration

    Raises:
        ValueError: If profile not found or required settings missing
    """
    global _active_profile_id

    try:
        with get_db_session() as db:
            # Get profile (priority: specified > active > default)
            if profile_id is None and _active_profile_id is not None:
                # Use the currently active profile
                profile = db.query(ConfigProfile).filter_by(id=_active_profile_id).first()
                if not profile:
                    # Fallback to default if active profile not found
                    logger.warning(
                        f"Active profile {_active_profile_id} not found, falling back to default"
                    )
                    profile = db.query(ConfigProfile).filter_by(is_default=True).first()
            elif profile_id is None:
                # No profile specified and no active profile - use default
                profile = db.query(ConfigProfile).filter_by(is_default=True).first()
                if not profile:
                    # No default profile — return settings built from defaults
                    logger.info("No default profile found in database, using built-in defaults")
                    return AppSettings(
                        database_url=os.getenv("DATABASE_URL", ""),
                        profile_id=0,
                        profile_name="default",
                        genie=None,
                        prompts={},
                        environment=os.getenv("ENVIRONMENT", "development"),
                        llm_judge_backend="mlflow",
                    )
            else:
                # Specific profile requested
                profile = db.query(ConfigProfile).filter_by(id=profile_id).first()
                if not profile:
                    raise ValueError(f"Profile {profile_id} not found")

            logger.info(
                "Loading configuration from database",
                extra={"profile_id": profile.id, "profile_name": profile.name},
            )

            # Get the Genie space for this profile (optional - one per profile)
            genie_space = db.query(ConfigGenieSpace).filter_by(
                profile_id=profile.id
            ).first()
            # Genie space is optional - profiles without Genie run in prompt-only mode

            prompts = db.query(ConfigPrompts).filter_by(profile_id=profile.id).first()
            if not prompts:
                raise ValueError(f"Prompts settings not found for profile {profile.id}")

            # Load deck prompt content if selected
            deck_prompt_content = None
            if prompts.selected_deck_prompt_id:
                from src.database.models import SlideDeckPromptLibrary
                deck_prompt = db.query(SlideDeckPromptLibrary).filter_by(
                    id=prompts.selected_deck_prompt_id,
                    is_active=True
                ).first()
                if deck_prompt:
                    deck_prompt_content = deck_prompt.prompt_content
                    logger.info(
                        "Loaded deck prompt",
                        extra={
                            "deck_prompt_name": deck_prompt.name,
                            "deck_prompt_id": deck_prompt.id,
                        },
                    )

            # Load slide style content if selected
            slide_style_content = None
            image_guidelines = None
            if prompts.selected_slide_style_id:
                from src.database.models import SlideStyleLibrary
                slide_style = db.query(SlideStyleLibrary).filter_by(
                    id=prompts.selected_slide_style_id,
                    is_active=True
                ).first()
                if slide_style:
                    slide_style_content = slide_style.style_content
                    image_guidelines = slide_style.image_guidelines
                    logger.info(
                        "Loaded slide style",
                        extra={
                            "slide_style_name": slide_style.name,
                            "slide_style_id": slide_style.id,
                        },
                    )

            # Create Genie settings only if configured
            genie_settings = None
            if genie_space:
                genie_settings = GenieSettings(
                    default_space_id=genie_space.space_id,
                    description=genie_space.description or "",
                )

            judge_prof = resolve_config_profile_for_judge_backend(db)
            judge_backend: LLMJudgeBackend = "mlflow"
            if judge_prof is not None:
                judge_backend = normalize_llm_judge_backend(
                    getattr(judge_prof, "llm_judge_backend", None)
                )

            settings = AppSettings(
                database_url=os.getenv("DATABASE_URL", ""),
                profile_id=profile.id,
                profile_name=profile.name,
                genie=genie_settings,
                prompts={
                    "deck_prompt": deck_prompt_content or "",
                    "slide_style": slide_style_content or "",
                    "image_guidelines": image_guidelines or "",
                    # The retired system_prompt / slide_editing_instructions
                    # override columns are no longer read: prompts are assembled
                    # from src.core.prompt_modules via agent_factory.
                },
                environment=os.getenv("ENVIRONMENT", "development"),
                llm_judge_backend=judge_backend,
            )

            logger.info(
                "Configuration loaded successfully",
                extra={
                    "profile_id": profile.id,
                    "profile_name": profile.name,
                    "genie_space": genie_space.space_name if genie_space else None,
                    "prompt_only_mode": genie_space is None,
                },
            )

            return settings

    except Exception as e:
        logger.error(f"Failed to load settings from database: {e}", exc_info=True)
        raise


@lru_cache(maxsize=1)
def get_settings() -> AppSettings:
    """
    Get the application settings singleton (database-backed).

    This function is cached, so subsequent calls return the same instance.
    Use reload_settings() to force a reload.

    Returns:
        Cached AppSettings instance from database

    Raises:
        ValueError: If configuration cannot be loaded
    """
    return load_settings_from_database()


def reload_settings(profile_id: Optional[int] = None) -> AppSettings:
    """
    Reload settings from database.

    Clears the cache and loads fresh settings from the specified profile
    or the default profile.

    Args:
        profile_id: Profile ID to load, or None for default

    Returns:
        New AppSettings instance
    """
    logger.info("Reloading settings from database", extra={"profile_id": profile_id})

    # Log cache state before clearing
    cache_info_before = get_settings.cache_info()
    logger.info(f"Cache info BEFORE clear: {cache_info_before}")

    # Store the active profile ID globally BEFORE clearing cache
    # This ensures get_settings() knows which profile to load
    if profile_id is not None:
        global _active_profile_id
        _active_profile_id = profile_id
        logger.info(f"Set active profile ID to {profile_id}")

    # Clear the cache
    get_settings.cache_clear()
    cache_info_after_clear = get_settings.cache_info()
    logger.info(f"Cache info AFTER clear: {cache_info_after_clear}")

    # Force immediate cache repopulation by calling get_settings()
    # This ensures the cache contains the correct profile
    settings = get_settings()
    cache_info_after_reload = get_settings.cache_info()
    logger.info(f"Cache info AFTER reload: {cache_info_after_reload}")

    logger.info(
        "Settings reloaded successfully",
        extra={
            "profile_id": settings.profile_id,
            "profile_name": settings.profile_name,
            "genie_space_id": settings.genie.space_id if settings.genie else None,
            "prompt_only_mode": settings.genie is None,
        },
    )

    return settings

