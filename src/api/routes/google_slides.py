"""Google Slides export endpoints.

Provides user-scoped OAuth2 authorization flow and presentation creation
using the V3 LLM code-gen approach.

Credentials come from the global ``GoogleGlobalCredentials`` table;
user tokens are stored per-user in the ``google_oauth_tokens`` table.
"""

import asyncio
import json
import logging
import os
import secrets
from typing import Any, Optional
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from fastapi.responses import HTMLResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from src.api.routes._htmlit_guard import refuse_if_htmlit
from src.api.routes._authz import (
    _check_deck_permission_for_session,
    _require_export_job_access,
)
from src.api.routes.export import ExportJobResponse, exports_busy, slide_notes_text
from src.api.services.chat_service import get_chat_service
from src.core.database import get_db
from src.core.encryption import decrypt_data
from src.database.models.google_global_credentials import GoogleGlobalCredentials
from src.database.models.google_oauth_token import GoogleOAuthToken
from src.database.models.profile_contributor import PermissionLevel
from src.services.drive_uploader import replace_presentation, upload_pptx_as_slides
from src.services.google_slides_auth import GoogleSlidesAuth, GoogleSlidesAuthError
from src.services.pptx_from_records import EmitError, build_pptx

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/export/google-slides", tags=["google-slides"])

# F-CR-3 (SDR-4437): the OAuth "state" carries an unguessable nonce that is also
# stored in this short-lived cookie; the callback requires them to match before
# exchanging the authorization code (anti-CSRF / anti-login-CSRF double-submit).
_OAUTH_STATE_COOKIE = "g_oauth_state"
_OAUTH_COOKIE_PATH = "/api/export/google-slides"


# -------------------------------------------------------------------------
# Helpers
# -------------------------------------------------------------------------


def _get_user_identity() -> str:
    """Return the current user's identity string.

    In production (Databricks Apps) this is the authenticated user's email.
    In local dev it falls back to ``"local_dev"``.

    HIGH-6 (SDR-4437): no except-Exception fallback in production — a
    missing/failed OBO client must fail closed (UserClientRequiredError,
    mapped to 401 in main.py), never store Google OAuth tokens under a
    fallback identity.
    """
    if os.getenv("ENVIRONMENT") in ("development", "test"):
        return "local_dev"
    from src.core.databricks_client import require_request_username

    return require_request_username()


def _get_auth(db: Session) -> GoogleSlidesAuth:
    """Build a DB-backed ``GoogleSlidesAuth`` for the current user."""
    user_identity = _get_user_identity()
    return GoogleSlidesAuth.from_global(user_identity, db)


def _has_global_credentials(db: Session) -> bool:
    """True if app-wide OAuth client credentials exist and decrypt.

    Does not mutate the row (unlike the admin status endpoint, which
    deletes stale ciphertext). Callers only need a boolean to decide
    whether user-level connect UI is available.
    """
    row = db.query(GoogleGlobalCredentials).first()
    if not row or not row.credentials_encrypted:
        return False
    try:
        decrypt_data(row.credentials_encrypted)
        return True
    except Exception:
        logger.debug("Global Google credentials present but not decryptable")
        return False


# -------------------------------------------------------------------------
# Request / Response schemas
# -------------------------------------------------------------------------


class ChartImage(BaseModel):
    """Chart image data from client-side capture."""
    canvas_id: str
    base64_data: str


class ExportGoogleSlidesRequest(BaseModel):
    """Request to export slides to Google Slides."""
    session_id: str
    chart_images: Optional[list[list[ChartImage]]] = None


class AuthStatusResponse(BaseModel):
    authorized: bool
    has_credentials: bool


class AuthUrlResponse(BaseModel):
    url: str




# -------------------------------------------------------------------------
# OAuth2 auth endpoints
# -------------------------------------------------------------------------


def _build_app_origin(request: Request) -> str:
    """Return the public origin (``scheme://host``) serving the app.

    Behind a reverse proxy (e.g. Databricks Apps), ``request.base_url``
    returns the internal address (``http://localhost:8000``).  We use the
    ``X-Forwarded-Host`` / ``X-Forwarded-Proto`` headers set by the proxy
    to reconstruct the public URL instead. For localhost, force ``http``.

    ``DATABRICKS_APP_URL`` (platform-injected on Databricks Apps) takes
    precedence over any request header (F-CR-28): ``X-Forwarded-Host`` is
    client-influenceable, and this origin feeds both the OAuth
    ``redirect_uri`` and the callback ``postMessage`` target. This mirrors
    ``CSRFProtectionMiddleware._expected_origin``. The header-based path
    remains only as a fallback for local dev where the env var is unset.
    """
    app_url = os.getenv("DATABRICKS_APP_URL", "").strip()
    if app_url:
        if "://" not in app_url:
            app_url = f"https://{app_url}"
        parts = urlsplit(app_url)
        if parts.scheme and parts.netloc:
            # scheme://host[:port] only; drop any path/query/fragment.
            return f"{parts.scheme.lower()}://{parts.netloc.lower()}"
        logger.warning("DATABRICKS_APP_URL is set but unparseable; falling back to request headers")

    forwarded_host = request.headers.get("x-forwarded-host")
    forwarded_proto = request.headers.get("x-forwarded-proto")

    if forwarded_host:
        scheme = forwarded_proto or "https"
        return f"{scheme}://{forwarded_host.split(',')[0].strip()}"

    base = str(request.base_url).rstrip("/")
    if "://localhost" in base or "://127.0.0.1" in base:
        base = base.replace("https://", "http://")
    return base


def _build_redirect_uri(request: Request) -> str:
    """Build the OAuth callback redirect URI from the current request.

    Google requires redirect URIs to match *exactly* what's registered in GCP,
    with no query parameters.
    """
    return f"{_build_app_origin(request)}/api/export/google-slides/auth/callback"


# Callback page template. The JS object braces are intentionally literal; the
# %TOKENS% are substituted below so the postMessage targets the explicit app
# origin (F-CR-3) instead of the wildcard '*'.
_CALLBACK_TEMPLATE = """
<html><body>
    <h2>%TITLE%</h2>
    <p>%MESSAGE%</p>
    <script>
        if (window.opener) {
            window.opener.postMessage({ type: 'google-slides-auth', success: %SUCCESS% }, %ORIGIN%);
        }
        setTimeout(() => window.close(), %DELAY%);
    </script>
</body></html>
"""


def _callback_response(app_origin: str, *, success: bool) -> HTMLResponse:
    """Render the popup callback page and clear the anti-CSRF state cookie.

    ``postMessage`` targets ``app_origin`` explicitly (F-CR-3); ``json.dumps``
    yields a safely-quoted JS string literal for the origin.
    """
    if success:
        title, message, delay = "Authorization Successful", "You can close this window.", "1500"
    else:
        title = "Authorization Failed"
        message = "Authorization could not be completed. Please close this window and try again."
        delay = "3000"
    body = (
        _CALLBACK_TEMPLATE
        .replace("%TITLE%", title)
        .replace("%MESSAGE%", message)
        .replace("%SUCCESS%", "true" if success else "false")
        .replace("%ORIGIN%", json.dumps(app_origin))
        .replace("%DELAY%", delay)
    )
    resp = HTMLResponse(content=body, status_code=200)
    resp.delete_cookie(_OAUTH_STATE_COOKIE, path=_OAUTH_COOKIE_PATH)
    return resp


@router.get("/auth/status", response_model=AuthStatusResponse)
async def auth_status(db: Session = Depends(get_db)):
    """Check whether the current user has a valid Google OAuth token.

    ``has_credentials`` is a non-secret probe so user Settings can tell
    "admin has not uploaded client JSON" from "this user is not connected"
    without calling the admin credentials API.
    """
    has_credentials = _has_global_credentials(db)
    try:
        auth = _get_auth(db)
        return AuthStatusResponse(
            authorized=auth.is_authorized(),
            has_credentials=has_credentials,
        )
    except (GoogleSlidesAuthError, Exception) as exc:
        # No credentials, bad encryption key, or any other issue → not authorized
        logger.debug("auth_status check failed: %s", exc)
        return AuthStatusResponse(authorized=False, has_credentials=has_credentials)


@router.delete("/auth", status_code=status.HTTP_204_NO_CONTENT)
async def revoke_auth(db: Session = Depends(get_db)):
    """Drop the current user's stored Google OAuth token.

    Idempotent: 204 whether or not a row existed. Does not call Google's
    remote revoke endpoint. Does not remove app-wide client credentials.
    """
    user_identity = _get_user_identity()
    row = (
        db.query(GoogleOAuthToken)
        .filter_by(user_identity=user_identity)
        .first()
    )
    if row:
        db.delete(row)
        db.commit()
        logger.info("Google OAuth token revoked", extra={"user": user_identity})


@router.get("/auth/url", response_model=AuthUrlResponse)
async def auth_url(
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
):
    """Generate the Google OAuth consent URL.

    The frontend should open this URL in a popup window.  User identity is
    passed via the OAuth ``state`` parameter so the callback can persist the
    token for the correct user — the redirect URI itself stays clean
    (no query params) to satisfy Google's exact-match requirement.

    F-CR-3: an unguessable nonce is bound into both the ``state`` and a
    short-lived cookie; the callback requires them to match.
    """
    try:
        auth = _get_auth(db)
        redirect_uri = _build_redirect_uri(request)
        nonce = secrets.token_urlsafe(32)
        state = json.dumps({"user": _get_user_identity(), "nonce": nonce})
        url = auth.get_auth_url(redirect_uri=redirect_uri, state=state)

        response.set_cookie(
            key=_OAUTH_STATE_COOKIE,
            value=nonce,
            max_age=600,
            httponly=True,
            secure=True,
            samesite="lax",  # sent on Google's top-level redirect back to us
            path=_OAUTH_COOKIE_PATH,
        )
        return AuthUrlResponse(url=url)
    except GoogleSlidesAuthError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        logger.error("Failed to generate auth URL: %s", exc)
        raise HTTPException(
            status_code=500,
            detail="Failed to generate authorization URL. Credentials may be corrupt — try re-uploading.",
        ) from exc


@router.get("/auth/callback", response_class=HTMLResponse)
async def auth_callback(
    request: Request,
    code: str,
    state: str = Query("", description="OAuth state carrying user identity"),
    db: Session = Depends(get_db),
):
    """Handle the OAuth callback from Google.

    User identity is extracted from the ``state`` parameter that was set
    during the consent URL generation.  The redirect URI used here must
    match exactly what was registered in GCP (no query params).

    Exchanges the authorization code for tokens, encrypts them, and stores
    them in the ``google_oauth_tokens`` table.  Returns a small HTML page
    that notifies the opener window and closes itself.
    """
    app_origin = _build_app_origin(request)
    cookie_nonce = request.cookies.get(_OAUTH_STATE_COOKIE)
    try:
        state_data = json.loads(state) if state else {}
        user = state_data.get("user")
        if not user:
            raise ValueError("Missing user in OAuth state")

        # F-CR-3: verify the anti-CSRF nonce BEFORE exchanging the code. The
        # state nonce must match the cookie set when the auth URL was issued.
        state_nonce = state_data.get("nonce")
        if not cookie_nonce or not state_nonce or not secrets.compare_digest(
            str(cookie_nonce), str(state_nonce)
        ):
            raise ValueError("OAuth state nonce mismatch")

        auth = _get_auth(db)
        redirect_uri = _build_redirect_uri(request)
        code_verifier = state_data.get("code_verifier")
        auth.authorize(code=code, redirect_uri=redirect_uri, code_verifier=code_verifier)
        logger.info(
            "Google Slides OAuth callback successful",
            extra={"user": _get_user_identity()},
        )
    except Exception:
        # F-CR-2 (SDR-4437): never reflect the raw exception into the HTML page —
        # it is logged server-side above. Show a static, generic failure message.
        logger.error("OAuth callback failed", exc_info=True)
        return _callback_response(app_origin, success=False)

    return _callback_response(app_origin, success=True)


# -------------------------------------------------------------------------
# Export endpoint
# -------------------------------------------------------------------------


def _build_slide_html(slide: dict, slide_deck: dict) -> str:
    """Build complete HTML for a slide."""
    from src.api.routes.export import build_slide_html
    return build_slide_html(slide, slide_deck)


@router.post("", response_model=ExportJobResponse)
async def start_google_slides_export(
    request_body: ExportGoogleSlidesRequest,
    db: Session = Depends(get_db),
):
    """Start an async Google Slides export job.

    Returns immediately with a job_id.  The frontend polls
    ``GET .../poll/{job_id}`` for progress until completion.

    Flow:
    1. Validate auth, fetch slides, build HTML (fast).
    2. Enqueue background job for the slow LLM conversion.
    3. Return job_id so the frontend can poll.
    """
    # SDR-4437 HIGH-1: caller must hold CAN_VIEW on the deck being exported.
    _check_deck_permission_for_session(request_body.session_id, PermissionLevel.CAN_VIEW)
    await asyncio.to_thread(refuse_if_htmlit, request_body.session_id, export=True)

    from src.api.services.export_job_queue import (
        enqueue_export_job,
        generate_job_id,
    )

    try:
        auth = _get_auth(db)
    except GoogleSlidesAuthError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    if not auth.is_authorized():
        raise HTTPException(
            status_code=401,
            detail="Not authorized with Google. Complete the OAuth flow first.",
        )

    # Fetch slide deck
    try:
        chat_service = get_chat_service()
        slide_deck = chat_service.get_slides(request_body.session_id)
    except Exception as exc:
        logger.error("Failed to fetch slides", exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to fetch slides") from exc

    if not slide_deck or not slide_deck.get("slides"):
        raise HTTPException(status_code=404, detail="No slides available")

    # Substitute {{image:ID}} + {{ds-asset:ID}} placeholders with base64 data URIs.
    # ds-asset resolution is scoped to the session's active design system.
    from src.api.services.chat_service import resolve_active_design_system_id
    from src.core.database import get_db_session
    from src.utils.ds_asset_utils import substitute_deck_dict_ds_assets
    from src.utils.image_utils import substitute_deck_dict_images
    ds_id = resolve_active_design_system_id(request_body.session_id)
    with get_db_session() as db:
        substitute_deck_dict_images(slide_deck, db)
        substitute_deck_dict_ds_assets(slide_deck, db, design_system_id=ds_id)

    slides_data = slide_deck.get("slides", [])
    total = len(slides_data)
    title = slide_deck.get("title", "Presentation")

    # Build complete HTML for each slide (fast — no LLM calls)
    slides_html: list[str] = []
    for slide in slides_data:
        slides_html.append(_build_slide_html(slide, slide_deck))

    # Prepare chart images
    chart_images_per_slide: Optional[list[dict[str, str]]] = None
    if request_body.chart_images:
        chart_images_per_slide = [
            {img.canvas_id: img.base64_data for img in slide_charts}
            for slide_charts in request_body.chart_images
        ]

    # Check for existing presentation on this session (re-export overwrites)
    from src.api.services.session_manager import get_session_manager
    session_manager = get_session_manager()
    existing_info = session_manager.get_google_slides_info(request_body.session_id)
    existing_presentation_id = existing_info["presentation_id"] if existing_info else None

    # Enqueue background job
    job_id = generate_job_id()
    payload = {
        "session_id": request_body.session_id,
        "user_identity": _get_user_identity(),
        "slides_html": slides_html,
        "title": title,
        "total_slides": total,
        "chart_images_per_slide": chart_images_per_slide,
        "job_type": "google_slides",
        "existing_presentation_id": existing_presentation_id,
    }
    await enqueue_export_job(job_id, payload)

    logger.info(
        "Google Slides export job enqueued",
        extra={"job_id": job_id, "session_id": request_body.session_id, "total_slides": total},
    )

    return ExportJobResponse(
        job_id=job_id,
        status="pending",
        total_slides=total,
    )


@router.get("/poll/{job_id}", response_model=ExportJobResponse)
async def poll_google_slides_export(job_id: str):
    """Poll for Google Slides export status and progress.

    When ``status`` is ``completed``, the response includes
    ``presentation_id`` and ``presentation_url``.
    """
    # SDR-4437: job-ID IDOR — possession of a job_id must not grant access.
    _require_export_job_access(job_id)

    from src.api.services.export_job_queue import build_export_job_response

    try:
        return ExportJobResponse(**build_export_job_response(job_id))
    except ValueError:
        raise HTTPException(status_code=404, detail="Export job not found")


# -------------------------------------------------------------------------
# Records-based export — PPTX → Drive auto-convert to Slides
# -------------------------------------------------------------------------


class GoogleSlidesFromRecordsRequest(BaseModel):
    """Records-based Google Slides export request.

    Mirrors the editable-PPTX ``/from-records`` route shape so the
    frontend can reuse ``extractSlideRecordsForExport``.
    """
    session_id: str
    title: str
    slides: list[dict[str, Any]]
    font_mode: str = "google_slides"


class GoogleSlidesExportResponse(BaseModel):
    presentation_id: str
    presentation_url: str
    # Per-slide export failures (huashu path). A non-empty list means the
    # uploaded deck is missing those slides — the frontend must tell the
    # user which ones instead of silently presenting a partial deck.
    total_slides: int | None = None
    succeeded: int | None = None
    failures: list[dict] = []


def _upload_session_deck(
    auth: GoogleSlidesAuth, session_id: str, pptx_bytes: bytes, title: str, *, route: str
) -> tuple[str, str, bool]:
    """Upload ``pptx_bytes`` to Drive as the session's Google Slides deck, and record it.

    A re-export replaces the presentation the session already has. Returns
    ``(presentation_id, url, replaced)``; a Drive failure is a 502 "Drive
    upload failed", logged with ``route``. Blocking (Drive's HTTP calls), so it
    runs in the threadpool with the plain ``def`` routes that call it.
    """
    from src.api.services.session_manager import get_session_manager

    session_manager = get_session_manager()
    existing_info = session_manager.get_google_slides_info(session_id)
    existing_id = existing_info["presentation_id"] if existing_info else None

    try:
        if existing_id:
            presentation_id, url = replace_presentation(auth, existing_id, pptx_bytes, title)
        else:
            presentation_id, url = upload_pptx_as_slides(auth, pptx_bytes, title)
    except Exception as exc:
        logger.error("Drive upload failed (%s)", route, exc_info=True)
        raise HTTPException(status_code=502, detail="Drive upload failed") from exc

    session_manager.set_google_slides_info(
        session_id=session_id,
        presentation_id=presentation_id,
        presentation_url=url,
    )
    return presentation_id, url, bool(existing_id)


# A plain def: FastAPI runs it in its threadpool, so its blocking work (the
# PPTX build, the Drive upload) holds no event loop.
@router.post("/from-records", response_model=GoogleSlidesExportResponse)
def export_google_slides_from_records(
    request: GoogleSlidesFromRecordsRequest,
    db: Session = Depends(get_db),
):
    """Build a PPTX from DOM-walker records and upload to Drive.

    Drive's ``files.create`` with ``mimeType=application/vnd.google-apps.
    presentation`` triggers automatic conversion to a native Google
    Slides deck — no per-element Slides API calls needed.

    Re-exports on the same session overwrite the previous presentation.
    """
    # SDR-4437 HIGH-1: caller must hold CAN_VIEW on the deck being exported.
    _check_deck_permission_for_session(request.session_id, PermissionLevel.CAN_VIEW)
    refuse_if_htmlit(request.session_id, export=True)

    try:
        auth = _get_auth(db)
    except GoogleSlidesAuthError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    if not auth.is_authorized():
        raise HTTPException(
            status_code=401,
            detail="Not authorized with Google. Complete the OAuth flow first.",
        )

    try:
        pptx_bytes = build_pptx(
            title=request.title,
            slides=request.slides,
            font_mode=request.font_mode,
        )
    except EmitError as exc:
        logger.error("PPTX build failed for Google Slides export", exc_info=True)
        raise HTTPException(status_code=500, detail=f"PPTX build failed: {exc}") from exc

    presentation_id, url, replaced = _upload_session_deck(
        auth, request.session_id, pptx_bytes, request.title, route="records path"
    )

    logger.info(
        "Google Slides export complete",
        extra={
            "session_id": request.session_id,
            "presentation_id": presentation_id,
            "replaced": replaced,
        },
    )

    return GoogleSlidesExportResponse(
        presentation_id=presentation_id,
        presentation_url=url,
    )


# -------------------------------------------------------------------------
# Huashu-based export — server-side Chromium → PPTX → Drive auto-convert
# -------------------------------------------------------------------------


class GoogleSlidesFromHuashuRequest(BaseModel):
    """Huashu-based Google Slides export request.

    No client-side records needed — the backend fetches the deck from
    session storage and builds complete HTML server-side.
    """
    session_id: str


# A plain def: FastAPI runs it in its threadpool, so its blocking work (the
# database and token reads, the sidecar, the Drive upload) holds no event loop.
@router.post("/from-huashu", response_model=GoogleSlidesExportResponse)
def export_google_slides_from_huashu(
    request: GoogleSlidesFromHuashuRequest,
    db: Session = Depends(get_db),
):
    """Build a PPTX via the huashu (Playwright + Chromium) pipeline and
    upload to Drive.

    Trade-offs vs. ``/from-records``:
      * Higher fidelity — server-side Chromium re-renders the actual deck
        HTML and walks the rendered DOM, getting exact positions/fonts/
        colors instead of relying on the client-side walker's records.
      * Slower — ~20-30s for a 10-slide deck because Chromium spawns per
        slide. Acceptable for a one-shot Drive upload.
      * ``bypass_validation=True`` is set so every slide makes it into the
        output PPTX even if it violates huashu's design rules. Without
        this, failing slides would be silently dropped from the deck on
        Drive (e.g. slide 7 missing, numbering shifted) — terrible UX.

    Re-exports on the same session overwrite the previous presentation
    (same as ``/from-records``).
    """
    # SDR-4437 HIGH-1: caller must hold CAN_VIEW on the deck being exported.
    _check_deck_permission_for_session(request.session_id, PermissionLevel.CAN_VIEW)
    refuse_if_htmlit(request.session_id, export=True)

    from src.services.pptx_from_html_huashu import (
        HuashuBusyError,
        HuashuExportError,
        HuashuTimeoutError,
        HuashuUnavailableError,
        build_pptx_huashu,
    )

    try:
        auth = _get_auth(db)
    except GoogleSlidesAuthError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    if not auth.is_authorized():
        raise HTTPException(
            status_code=401,
            detail="Not authorized with Google. Complete the OAuth flow first.",
        )

    chat_service = get_chat_service()
    slide_deck = chat_service.get_slides(request.session_id)
    if not slide_deck or not slide_deck.get("slides"):
        raise HTTPException(status_code=404, detail="No slides available")

    # Substitute {{image:ID}} placeholders with base64 data URIs (same as the
    # legacy /export route). Use a fresh session because the request's `db`
    # is held by the route's transaction context. ds-asset resolution is scoped
    # to the session's active design system.
    from src.api.services.chat_service import resolve_active_design_system_id
    from src.core.database import get_db_session
    from src.utils.ds_asset_utils import substitute_deck_dict_ds_assets
    from src.utils.image_utils import substitute_deck_dict_images
    ds_id = resolve_active_design_system_id(request.session_id)
    with get_db_session() as imdb:
        substitute_deck_dict_images(slide_deck, imdb)
        substitute_deck_dict_ds_assets(slide_deck, imdb, design_system_id=ds_id)

    title = slide_deck.get("title") or "Presentation"
    slides_data = slide_deck.get("slides") or []

    slides_html = [
        {
            "html": _build_slide_html(slide, slide_deck),
            "notes": slide_notes_text(slide),
        }
        for slide in slides_data
    ]

    try:
        pptx_bytes, failures = build_pptx_huashu(
            title=title,
            slides_html=slides_html,
            bypass_validation=True,
            # Written for Google Slides' own placement of script runs.
            target="gslides",
        )
    except HuashuBusyError as exc:
        # Not a 503: the frontend answers that by falling back to the records pipeline.
        raise exports_busy(exc, route="Google Slides") from exc
    except HuashuUnavailableError as exc:
        # The one failure the frontend falls back to the records pipeline on.
        logger.error("Huashu pipeline unavailable for Google Slides export: %s", exc)
        raise HTTPException(
            status_code=503,
            detail=f"Huashu pipeline unavailable: {exc}",
        ) from exc
    except HuashuTimeoutError as exc:
        # Shown, not fallen back on: the pipeline is installed and ran.
        logger.error("Huashu pipeline timed out for Google Slides export: %s", exc)
        raise HTTPException(
            status_code=504,
            detail=f"The Google Slides export took too long and was stopped: {exc}",
        ) from exc
    except HuashuExportError as exc:
        logger.error("Huashu pipeline error for Google Slides export", exc_info=True)
        raise HTTPException(
            status_code=500,
            detail=f"The Google Slides export failed: {exc}",
        ) from exc

    if not pptx_bytes:
        # With bypass_validation=True the only way this happens is if every
        # slide hit a non-validation error (e.g. chromium failed to launch
        # for all of them). Surface the failures so the user can debug. The log
        # gets their count alone: a failure's message can quote the deck, and
        # the app's log is read outside its permissions.
        logger.error(
            "Huashu produced no output even with bypass: %d slide failure(s)", len(failures)
        )
        raise HTTPException(
            status_code=500,
            detail=f"Huashu produced no output. failures={failures}",
        )

    presentation_id, url, replaced = _upload_session_deck(
        auth, request.session_id, pptx_bytes, title, route="huashu path"
    )

    logger.info(
        "Google Slides huashu export complete",
        extra={
            "session_id": request.session_id,
            "presentation_id": presentation_id,
            "replaced": replaced,
            "huashu_failures": len(failures),
        },
    )

    return GoogleSlidesExportResponse(
        presentation_id=presentation_id,
        presentation_url=url,
        total_slides=len(slides_html),
        succeeded=len(slides_html) - len(failures),
        failures=failures,
    )


# -------------------------------------------------------------------------
# html-it decks: one topic per Google Slides slide
# -------------------------------------------------------------------------


class GoogleSlidesFromHtmlitRequest(BaseModel):
    """An html-it deck's Google Slides export: the session only, the deck is read server-side."""

    session_id: str


# A plain def, as the routes above: the sidecar, the database and the Drive upload hold no event loop.
@router.post("/from-htmlit", response_model=GoogleSlidesExportResponse)
def export_google_slides_from_htmlit(
    request: GoogleSlidesFromHtmlitRequest,
    db: Session = Depends(get_db),
):
    """Export an html-it deck to Google Slides: the same topic documents as the PowerPoint route
    (``htmlit_deck.export_documents``), written for Google Slides (``target="gslides"``) and converted by Drive."""
    from src.services import htmlit_deck
    from src.services.pptx_from_html_huashu import (
        HuashuBusyError,
        HuashuExportError,
        HuashuTimeoutError,
        HuashuUnavailableError,
        build_pptx_huashu,
    )

    # SDR-4437 HIGH-1: caller must hold CAN_VIEW on the deck being exported.
    _check_deck_permission_for_session(request.session_id, PermissionLevel.CAN_VIEW)
    if htmlit_deck.session_kind(request.session_id) != "htmlit":
        raise HTTPException(status_code=409, detail="This is a slides deck. Use its Google Slides export.")

    try:
        auth = _get_auth(db)
    except GoogleSlidesAuthError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not auth.is_authorized():
        raise HTTPException(
            status_code=401,
            detail="Not authorized with Google. Complete the OAuth flow first.",
        )

    loaded = htmlit_deck.load(request.session_id)
    # load() answers the stored row: the story sits under "story", beside its version.
    story = loaded.get("story") if loaded else None
    if not story:
        raise HTTPException(status_code=404, detail="No html-it deck available")
    try:
        documents = htmlit_deck.export_documents(story)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    title = story.get("title") or "Presentation"
    try:
        pptx_bytes, failures = build_pptx_huashu(
            title=title,
            slides_html=documents,
            bypass_validation=True,
            target="gslides",
        )
    except HuashuBusyError as exc:
        raise exports_busy(exc, route="Google Slides") from exc
    except HuashuUnavailableError as exc:
        logger.error("Huashu pipeline unavailable for html-it Google Slides export: %s", exc)
        raise HTTPException(status_code=503, detail=f"Huashu pipeline unavailable: {exc}") from exc
    except HuashuTimeoutError as exc:
        logger.error("Huashu pipeline timed out for html-it Google Slides export: %s", exc)
        raise HTTPException(
            status_code=504,
            detail=f"The Google Slides export took too long and was stopped: {exc}",
        ) from exc
    except HuashuExportError as exc:
        logger.error("Huashu pipeline error for html-it Google Slides export", exc_info=True)
        raise HTTPException(status_code=500, detail=f"The Google Slides export failed: {exc}") from exc

    if not pptx_bytes:
        logger.error("Huashu produced no output for html-it Google Slides: %d topic failure(s)", len(failures))
        raise HTTPException(status_code=500, detail=f"Huashu produced no output. failures={failures}")

    presentation_id, url, replaced = _upload_session_deck(
        auth, request.session_id, pptx_bytes, title, route="html-it path"
    )
    logger.info(
        "Google Slides html-it export complete",
        extra={
            "session_id": request.session_id,
            "presentation_id": presentation_id,
            "replaced": replaced,
            "huashu_failures": len(failures),
        },
    )
    return GoogleSlidesExportResponse(
        presentation_id=presentation_id,
        presentation_url=url,
        total_slides=len(documents),
        succeeded=len(documents) - len(failures),
        failures=failures,
    )
