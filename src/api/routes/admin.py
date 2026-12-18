"""Admin endpoints for app-wide configuration.

Includes global Google OAuth credentials management.
"""

import logging

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from src.api.routes._authz import require_admin
from src.api.utils.validation import validate_credentials_json
from src.core.database import get_db
from src.core.encryption import decrypt_data, encrypt_data
from src.core.settings_db import (
    normalize_llm_judge_backend,
    reload_settings,
    resolve_config_profile_for_judge_backend,
)
from src.core.user_context import get_current_user
from src.database.models import GoogleGlobalCredentials
from src.database.models.google_oauth_token import GoogleOAuthToken
from src.services import workspace_settings
from src.services.image_generation import is_enabled as image_generation_available

logger = logging.getLogger(__name__)

# SDR-4437 HIGH-2: entire admin surface requires App CAN_MANAGE.
router = APIRouter(
    prefix="/api/admin", tags=["admin"], dependencies=[Depends(require_admin)]
)

_MAX_CREDENTIALS_SIZE = 100 * 1024


class JudgeBackendUpdate(BaseModel):
    """Request body for PUT /api/admin/judge-backend."""

    backend: str = Field(..., description="mlflow or direct")


@router.get("/judge-backend")
def get_judge_backend(db: Session = Depends(get_db)):
    """Return the workspace LLM-as-judge backend (default profile, else oldest active)."""
    p = resolve_config_profile_for_judge_backend(db)
    if not p:
        return {"backend": "mlflow"}
    return {
        "backend": normalize_llm_judge_backend(getattr(p, "llm_judge_backend", None)),
    }


@router.put("/judge-backend")
def put_judge_backend(body: JudgeBackendUpdate, db: Session = Depends(get_db)):
    """Set the workspace LLM-as-judge backend on the resolved config profile row."""
    raw = (body.backend or "").strip().lower()
    if raw not in ("mlflow", "direct"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="backend must be 'mlflow' or 'direct'",
        )
    p = resolve_config_profile_for_judge_backend(db)
    if not p:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=(
                "No configuration profile found. Create at least one Tellr "
                "configuration profile before saving judge settings."
            ),
        )
    p.llm_judge_backend = raw
    db.commit()
    reload_settings()
    logger.info("Admin updated llm_judge_backend", extra={"llm_judge_backend": raw})
    return {"backend": raw}


class GenieOneDefaultUpdate(BaseModel):
    """Request body for PUT /api/admin/genie-one-default."""

    enabled: bool = Field(..., description="Add the Genie One tool to every new deck")


@router.get("/genie-one-default")
def get_genie_one_default_setting(db: Session = Depends(get_db)):
    """Whether new decks start with the Genie One tool (off until an admin turns it on)."""
    return {"enabled": workspace_settings.genie_one_default(db)}


@router.put("/genie-one-default")
def put_genie_one_default_setting(body: GenieOneDefaultUpdate, db: Session = Depends(get_db)):
    """Turn "Add Genie One to new decks" on or off. Existing decks are not changed."""
    user = get_current_user() or "unknown"
    enabled = workspace_settings.set_genie_one_default(db, enabled=body.enabled, user=user)
    logger.info("Admin updated genie_one_default", extra={"genie_one_default": enabled})
    return {"enabled": enabled}


class HtmlitVisualsUpdate(BaseModel):
    """Request body for PUT /api/admin/htmlit-visuals."""

    enabled: bool = Field(..., description="Let the html-it writer add visuals to general decks")


@router.get("/htmlit-visuals")
def get_htmlit_visuals_setting(db: Session = Depends(get_db)):
    """Whether the html-it writer adds visuals to general decks in this workspace (off until an admin turns it on)."""
    return {"enabled": workspace_settings.htmlit_visuals_enabled(db)}


@router.put("/htmlit-visuals")
def put_htmlit_visuals_setting(body: HtmlitVisualsUpdate, db: Session = Depends(get_db)):
    """Turn the html-it visuals on or off. Read once per writer turn, so the next turn follows the change."""
    user = get_current_user() or "unknown"
    enabled = workspace_settings.set_htmlit_visuals_enabled(db, enabled=body.enabled, user=user)
    logger.info("Admin updated htmlit_visuals", extra={"htmlit_visuals": enabled})
    return {"enabled": enabled}


class ImageGenerationUpdate(BaseModel):
    """Request body for PUT /api/admin/image-generation."""

    enabled: bool = Field(..., description="Let users generate images with AI")


@router.get("/image-generation")
def get_image_generation_setting(db: Session = Depends(get_db)):
    """Whether this deployment offers AI images, and whether an admin has turned them on."""
    return {
        "available": image_generation_available(),
        "enabled": workspace_settings.image_generation_enabled(db),
    }


@router.put("/image-generation")
def put_image_generation_setting(body: ImageGenerationUpdate, db: Session = Depends(get_db)):
    """Turn AI image generation on or off. Refused when the deployment opted out."""
    if not image_generation_available():
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "Image generation is not available on this deployment. "
                "It is turned off with TELLR_IMAGE_GENERATION_ENABLED=0."
            ),
        )
    user = get_current_user() or "unknown"
    enabled = workspace_settings.set_image_generation_enabled(db, enabled=body.enabled, user=user)
    logger.info(
        "Admin updated image_generation_enabled",
        extra={"image_generation_enabled": enabled},
    )
    return {"available": True, "enabled": enabled}


@router.post("/google-credentials")
async def upload_google_credentials(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
):
    """Upload app-wide Google OAuth credentials.json.

    Validates structure, encrypts, and upserts into GoogleGlobalCredentials.
    Replaces any existing credentials.
    """
    content = await file.read()
    if len(content) > _MAX_CREDENTIALS_SIZE:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="File too large (max 100 KB)",
        )

    raw = content.decode("utf-8")
    try:
        validate_credentials_json(raw)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc

    encrypted = encrypt_data(raw)
    uploaded_by = get_current_user() or "unknown"

    existing = db.query(GoogleGlobalCredentials).first()
    if existing:
        existing.credentials_encrypted = encrypted
        existing.uploaded_by = uploaded_by
    else:
        db.add(
            GoogleGlobalCredentials(
                credentials_encrypted=encrypted,
                uploaded_by=uploaded_by,
            )
        )
    # Invalidate all existing user tokens — they were authorized under the old
    # client credentials and must re-authenticate with the new ones.
    deleted = db.query(GoogleOAuthToken).delete()
    db.commit()

    if deleted:
        logger.info("Cleared %d user OAuth token(s) after credential upload", deleted)

    logger.info(
        "Google OAuth credentials uploaded (admin)",
        extra={"uploaded_by": uploaded_by},
    )
    return {"success": True, "has_credentials": True}


@router.get("/google-credentials/status")
def get_google_credentials_status(db: Session = Depends(get_db)):
    """Check whether app-wide Google OAuth credentials exist and are decryptable."""
    row = db.query(GoogleGlobalCredentials).first()
    has_credentials = False
    if row and row.credentials_encrypted:
        try:
            decrypt_data(row.credentials_encrypted)
            has_credentials = True
        except Exception:
            logger.warning(
                "Stored global credentials cannot be decrypted (key mismatch); "
                "removing stale row"
            )
            db.delete(row)
            db.commit()

    return {"has_credentials": has_credentials}


@router.delete("/google-credentials", status_code=status.HTTP_204_NO_CONTENT)
def delete_google_credentials(db: Session = Depends(get_db)):
    """Remove app-wide Google OAuth credentials."""
    row = db.query(GoogleGlobalCredentials).first()
    if row:
        db.delete(row)
        db.commit()
        logger.info("Google OAuth credentials deleted (admin)")
