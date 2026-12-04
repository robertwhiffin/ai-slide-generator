"""FastAPI application for AI Slide Generator.

This module initializes the FastAPI app with CORS middleware and routes.
In production, also serves the React frontend as static files.
"""

import asyncio
import logging
import os
from contextlib import AsyncExitStack, ExitStack, asynccontextmanager
from importlib import resources
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool

from src.api.routes import (
    admin,
    admin_gateway_mcp,
    admin_permissions,
    admin_usage,
    agent_config,
    agent_definitions,
    chat,
    export,
    feedback,
    google_slides,
    graph_shipping,
    image_generation,
    images,
    local_version,
    profiles,
    sessions,
    setup,
    slides,
    tools,
    tour,
    verification,
    version,
)
from src.api.routes.deck_contributors import router as deck_contributors_router
from src.api.routes.settings import (
    contributors_router,
    deck_prompts_router,
    design_systems_router,
    identities_router,
    slide_styles_router,
)
from src.api.services.export_job_queue import (
    start_export_cleanup_worker,
    start_export_worker,
)
from src.api.services.job_queue import recover_stuck_requests, start_workers, stop_workers
from src.core.mlflow_tracing import disable_autologging_unless_opted_in
from src.api.services.slide_style_preview_queue import start_preview_worker
from src.core.database import (
    is_lakebase_environment,
    start_token_refresh,
    stop_token_refresh,
)
from src.core.databricks_client import get_or_create_user_client_and_identity, set_user_client
from src.core.permission_context import build_permission_context, set_permission_context
from src.core.user_context import get_current_user as get_ctx_user
from src.core.user_context import set_current_user

logger = logging.getLogger(__name__)

# Detect environment
ENVIRONMENT = os.getenv("ENVIRONMENT", "development")
IS_PRODUCTION = ENVIRONMENT == "production"
IS_TESTING = ENVIRONMENT == "test"

# Worker task references for cleanup
_worker_tasks: list[asyncio.Task] = []
_export_worker_task = None
_export_cleanup_task: asyncio.Task | None = None
_preview_worker_task = None
_cleanup_task = None
_timeout_task = None
_spec_sweeper_task = None
_can_manage_sync_task = None
_frontend_assets_stack: ExitStack | None = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Lifespan context manager for startup/shutdown events."""
    global _worker_tasks, _export_worker_task, _export_cleanup_task, _preview_worker_task
    global _cleanup_task, _timeout_task, _spec_sweeper_task, _frontend_assets_stack
    global _can_manage_sync_task

    # Startup
    logger.info(f"Starting AI Slide Generator API (environment: {ENVIRONMENT})")

    # The PPTX and Google Slides export's per-worker sidecar bounds. Loading the
    # wrapper warns about any bound that defeats what it is for (a wait past the
    # Apps proxy's limit, as many export places as the threadpool has threads),
    # so a misconfiguration shows when a worker starts, not on its first export.
    from src.services.pptx_from_html_huashu import log_sidecar_bounds

    log_sidecar_bounds()

    # The FastMCP streamable-HTTP transport spawns per-session async tasks
    # inside a task group owned by its StreamableHTTPSessionManager. That
    # task group is initialised by ``session_manager.run()`` and is
    # required before ``handle_request`` will accept any POST. When the
    # MCP app is nested under FastAPI via ``app.mount("/mcp", ...)``,
    # Starlette does NOT run the nested app's lifespan, so we have to
    # enter the session manager context here. AsyncExitStack guarantees
    # clean teardown of the task group on shutdown alongside the other
    # worker tasks below.
    #
    # Skipped under pytest: ``StreamableHTTPSessionManager.run()`` can
    # only be entered once per process, and unit-test suites instantiate
    # the ``TestClient`` (and therefore the lifespan) multiple times
    # against the same module-level FastMCP singleton. MCP endpoint
    # coverage lives in the integration tests, which set up their own
    # session manager lifecycle.
    mcp_lifespan_stack = AsyncExitStack()
    if os.getenv("PYTEST_CURRENT_TEST") is None:
        from src.api.mcp_server import mcp as tellr_mcp

        await mcp_lifespan_stack.enter_async_context(
            tellr_mcp.session_manager.run()
        )
        logger.info("MCP session manager started")
    else:
        logger.info("Pytest detected: skipping MCP session manager startup")

    # Start Lakebase token refresh if running in Databricks Apps. Workers serve
    # DB-backed requests, so they need fresh OAuth tokens.
    if is_lakebase_environment():
        try:
            await start_token_refresh()
            logger.info("Lakebase token refresh started")
        except Exception as e:
            logger.error(f"Failed to start Lakebase token refresh: {e}")
            raise

    # NOTE: database migrations run ONCE before the server starts, in
    # run.py::init_database (invoked as its own step by the Databricks Apps boot
    # command, and by scripts/init_database.py locally) — NOT here. This lifespan
    # runs in every uvicorn worker, and having 4 workers race the migration chain
    # on boot wedged startup. Workers must never run migration code.

    if IS_PRODUCTION:
        logger.info("Production mode: serving frontend from package assets")
        frontend_result = _resolve_frontend_dist()
        if frontend_result:
            _frontend_assets_stack, frontend_dist = frontend_result
            _mount_frontend(app, frontend_dist)
        else:
            logger.warning("Frontend assets not found in package")

    # Skip background workers and recovery in test mode
    if not IS_TESTING:
        # Before any job runs: mlflow.genai.evaluate (verification) would otherwise
        # enable tracing autolog process-wide and trace other turns into its experiment.
        disable_autologging_unless_opted_in()

        # Start the job queue runners for async chat processing (per process:
        # TELLR_CHAT_JOB_CONCURRENCY, default 8)
        _worker_tasks = await start_workers()
        logger.info("Chat job queue started with %d runners", len(_worker_tasks))

        # Start the export worker for async PPTX export processing
        _export_worker_task = await start_export_worker()
        logger.info("Export job queue worker started")

        # Start the export job TTL cleanup worker
        _export_cleanup_task = await start_export_cleanup_worker()
        logger.info("Export job cleanup worker started")

        # Start the slide-style preview generation worker
        _preview_worker_task = await start_preview_worker()
        logger.info("Slide-style preview worker started")

        # Pre-warm previews for active styles so viewers hit a warm cache instead
        # of a cold LLM generation. Bounded + deduplicated; runs off the event loop.
        try:
            from src.api.services.slide_style_preview_queue import warm_missing_previews

            warmed = await asyncio.to_thread(warm_missing_previews)
            logger.info("Slide-style preview warm backfill enqueued", extra={"enqueued": warmed})
        except Exception:  # noqa: BLE001 — warming must never block startup
            logger.warning("Slide-style preview warm backfill failed", exc_info=True)

        # Start the MCP job timeout sweeper
        from src.api.services.job_queue import mark_timed_out_jobs_loop
        _timeout_task = asyncio.create_task(mark_timed_out_jobs_loop())
        logger.info("MCP job timeout sweeper started")

        # Start the request log cleanup task
        from src.api.middleware.request_logging import request_log_cleanup_loop
        _cleanup_task = asyncio.create_task(request_log_cleanup_loop())
        logger.info("Request log cleanup task started")

        # Start the spec-dirty arc-review sweeper. A PERIODIC LOOP, so it belongs
        # here beside the two above and NOT in run.py::init_database: the
        # pre-fork rule there is for migrations and backfills, which must run
        # exactly once, and a loop started in that step would die with it. It
        # runs in every uvicorn worker (UVICORN_WORKERS defaults to 4), which is
        # why claim_due_marker takes an atomic lease rather than trusting a read.
        from src.services.spec_sync import spec_review_sweeper_loop
        _spec_sweeper_task = asyncio.create_task(spec_review_sweeper_loop())
        logger.info("Spec-review arc sweeper started")

        # Sync the app's direct CAN_MANAGE holders into the permissions table.
        if IS_PRODUCTION and os.getenv("DATABRICKS_APP_NAME"):
            from src.services.can_manage_sync import can_manage_sync_loop
            _can_manage_sync_task = asyncio.create_task(can_manage_sync_loop())
            logger.info("App CAN_MANAGE admin sync started")

        # Recover any stuck requests from previous crashes
        try:
            recovered = await recover_stuck_requests()
            if recovered > 0:
                logger.info(f"Recovered {recovered} stuck chat requests")
        except Exception as e:
            logger.warning(f"Failed to recover stuck requests: {e}")
    else:
        logger.info("Test mode: skipping background workers and recovery")

    yield

    # Shutdown
    logger.info("Shutting down AI Slide Generator API")

    # Stop Lakebase token refresh
    await stop_token_refresh()

    # Cancel the worker tasks
    if _worker_tasks:
        await stop_workers(_worker_tasks)
        _worker_tasks = []
        logger.info("Chat job queue runners stopped")

    if _export_worker_task:
        _export_worker_task.cancel()
        try:
            await _export_worker_task
        except asyncio.CancelledError:
            pass
        logger.info("Export job queue worker stopped")

    if _export_cleanup_task:
        _export_cleanup_task.cancel()
        try:
            await _export_cleanup_task
        except asyncio.CancelledError:
            pass
        logger.info("Export job cleanup worker stopped")

    if _preview_worker_task:
        _preview_worker_task.cancel()
        try:
            await _preview_worker_task
        except asyncio.CancelledError:
            pass
        logger.info("Slide-style preview worker stopped")

    if _cleanup_task:
        _cleanup_task.cancel()
        try:
            await _cleanup_task
        except asyncio.CancelledError:
            pass
        logger.info("Request log cleanup task stopped")

    if _timeout_task:
        _timeout_task.cancel()
        try:
            await _timeout_task
        except asyncio.CancelledError:
            pass
        logger.info("MCP job timeout sweeper stopped")

    if _spec_sweeper_task:
        _spec_sweeper_task.cancel()
        try:
            await _spec_sweeper_task
        except asyncio.CancelledError:
            pass
        logger.info("Spec-review arc sweeper stopped")

    if _can_manage_sync_task:
        _can_manage_sync_task.cancel()
        try:
            await _can_manage_sync_task
        except asyncio.CancelledError:
            pass
        logger.info("App CAN_MANAGE admin sync stopped")

    # Tear down the FastMCP session manager's task group. Safe to call
    # unconditionally — the stack was entered unconditionally at startup.
    await mcp_lifespan_stack.aclose()
    logger.info("MCP session manager stopped")

    if _frontend_assets_stack:
        _frontend_assets_stack.close()
        _frontend_assets_stack = None


# Initialize FastAPI app
app = FastAPI(
    title="AI Slide Generator API",
    description="Generate presentation slides from natural language using AI",
    version="0.3.0 (Phase 3 - Databricks Apps)",
    lifespan=lifespan,
)


@app.middleware("http")
async def normalize_mcp_path(request: Request, call_next):
    """Make POST /mcp behave like POST /mcp/.

    The SPA catch-all (``@app.get("/{full_path:path}")`` added by
    ``_mount_frontend``) intercepts non-GET requests to ``/mcp`` and
    causes Starlette to return 405 instead of routing to the FastMCP
    Mount. Rewriting the ASGI scope path before route resolution
    sidesteps that interaction and avoids emitting a 307 the client
    has to follow (which can drop ``Authorization`` or method-downgrade
    in misbehaving HTTP clients — Claude Code v2.1.123 via stdio→HTTP
    proxy was the original report).

    GET is left alone so ``/mcp`` continues to render the SPA in a
    browser. The match is exact so ``/mcp/``, ``/mcp/anything``, and
    ``/mcp-something`` are all unaffected; query strings live in
    ``scope["query_string"]`` and are not touched.
    """
    if request.url.path == "/mcp" and request.method != "GET":
        request.scope["path"] = "/mcp/"
        request.scope["raw_path"] = b"/mcp/"
    return await call_next(request)


def _resolve_frontend_dist() -> tuple[ExitStack, Path] | None:
    """Resolve frontend assets bundled in the app package."""
    try:
        assets_root = resources.files("databricks_tellr_app") / "_assets" / "frontend"
    except ModuleNotFoundError:
        return None

    if not assets_root.is_dir():
        return None

    stack = ExitStack()
    resolved_path = stack.enter_context(resources.as_file(assets_root))
    return stack, Path(resolved_path)


def _mount_frontend(app: FastAPI, frontend_dist: Path) -> None:
    """Mount static assets and SPA routes from the packaged frontend."""
    logger.info(f"Serving frontend from: {frontend_dist}")

    app.mount(
        "/assets",
        StaticFiles(directory=str(frontend_dist / "assets")),
        name="assets",
    )

    @app.get("/favicon.svg")
    async def serve_favicon():
        """Serve favicon."""
        favicon_path = frontend_dist / "favicon.svg"
        if favicon_path.exists():
            return FileResponse(str(favicon_path), media_type="image/svg+xml")
        raise HTTPException(status_code=404, detail="Favicon not found")

    @app.get("/{full_path:path}")
    async def serve_spa(full_path: str):
        """Serve React SPA for all non-API routes."""
        if full_path.startswith("api/"):
            raise HTTPException(status_code=404, detail="Not found")

        index_path = frontend_dist / "index.html"
        if not index_path.exists():
            raise HTTPException(status_code=500, detail="Frontend not bundled in package")

        return FileResponse(str(index_path))


# Configure CORS only for development
if not IS_PRODUCTION:
    logger.info("Development mode: enabling CORS")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[
            "http://localhost:3000",  # React dev server
            "http://localhost:5173",  # Vite default port
            "http://127.0.0.1:3000",
            "http://127.0.0.1:5173",
        ],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=[
            "X-Huashu-Failures",
            "X-Huashu-Total-Slides",
            "X-Huashu-Succeeded",
        ],
    )


# User authentication middleware for on-behalf-of-user authorization
@app.middleware("http")
async def user_auth_middleware(request: Request, call_next):
    """
    Extract user token from Databricks Apps proxy and create user-scoped client.

    When running as a Databricks App, the proxy forwards the authenticated user's
    token in the x-forwarded-access-token header. This middleware extracts that
    token and creates a request-scoped WorkspaceClient for Genie/LLM/MLflow calls.

    It also populates:
    - Request-scoped user identity (``set_current_user``) for username access
    - Permission context (``set_permission_context``) with user ID and group IDs
      for permission checks on profiles/sessions

    In local development (no token header), the identity falls back to the
    ``DEV_USER_ID`` environment variable.
    """
    token = request.headers.get("x-forwarded-access-token")
    client_id = os.getenv("DATABRICKS_CLIENT_ID", "")

    user_id = None
    user_name = None

    if token:
        # Diagnostic logging: flag SP-vs-user tokens. F-CR-9 (SDR-4437): never log
        # any part of the bearer token (no prefix, no length) — only derived booleans.
        is_sp_token = client_id and token.startswith(client_id)
        logger.debug(
            "OBO auth: extracted token from header",
            extra={
                "is_service_principal": is_sp_token,
                "header_present": True,
            },
        )
        if is_sp_token:
            logger.warning("OBO auth: token appears to be service principal ID, not user token!")
        try:
            # Cached per token (one SCIM /Me per TTL) and run off the event loop:
            # a throttled /Me retries for minutes and would otherwise freeze the worker.
            user_client, me = await run_in_threadpool(
                get_or_create_user_client_and_identity, token
            )
            set_user_client(user_client)
            logger.debug("OBO auth: user client set successfully")
            if me is not None:
                user_id = me.id
                user_name = me.user_name
                set_current_user(user_name)
            else:
                logger.warning("OBO auth: failed to resolve user info from token")
        except Exception as e:
            logger.warning(f"Failed to create user client from token: {e}")
    else:
        # Local / dev fallback: use DEV_USER_ID env var
        dev_user = os.getenv("DEV_USER_ID", "dev@local.dev")
        user_name = dev_user
        user_id = os.getenv("DEV_USER_DATABRICKS_ID")  # Optional: set for testing
        set_current_user(dev_user)
        logger.debug("OBO auth: no token header — using dev identity %s", dev_user)

    # Build and set permission context
    # Group fetching disabled — deck sharing uses user identities only, not groups
    permission_ctx = build_permission_context(
        user_id=user_id,
        user_name=user_name,
        fetch_groups=False,
    )
    set_permission_context(permission_ctx)

    # Record login usage-event (visit-deduped, non-blocking, all envs)
    if user_name:
        try:
            from src.api.services.usage_events import record_login
            record_login(user_name)
        except Exception as e:
            logger.debug(f"Failed to record login usage event: {e}")

    # Record user login for local identity table (non-blocking)
    if user_id and user_name and IS_PRODUCTION:
        try:
            from src.services.identity_provider import get_identity_provider
            provider = get_identity_provider()
            provider.record_user_login(
                user_id=user_id,
                user_name=user_name,
                display_name=user_name,  # Could get from me.display_name if available
            )
        except Exception as e:
            logger.debug(f"Failed to record user login: {e}")

    try:
        response = await call_next(request)
        return response
    finally:
        # Always clean up request-scoped state
        set_user_client(None)
        set_current_user(None)
        set_permission_context(None)


# Response compression. A deck read is mostly HTML, css and base64 fonts and
# images; on a real deck gzip halved it, and over a ~0.5 MB/s link the
# download, not the server, was most of a deck open. Level 6 compresses that
# deck as well as Starlette's default 9 at ~60% of the CPU. Starlette leaves
# text/event-stream uncompressed, so the SSE chat stream is not held back.
# Registered before RequestLoggingMiddleware so the logged duration includes it.
from starlette.middleware.gzip import GZipMiddleware  # noqa: E402

app.add_middleware(GZipMiddleware, compresslevel=6)

# Request logging middleware - registered after auth middleware so it wraps outermost
from src.api.middleware.request_logging import RequestLoggingMiddleware

app.add_middleware(RequestLoggingMiddleware)

# === SDR-4437 Track A security middleware (PR-1a/PR-1b) ==================
# Keep ALL security-middleware registration inside this delimited block
# (PR-2 adds an exception handler below the middleware block — do not edit
# outside these markers). Starlette wraps later-added middleware outermost;
# ordering here is deliberate:
#   SecurityHeaders (outermost, added last) -> CSRF -> RequestLogging ->
#   GZip -> user_auth -> CORS(dev) -> normalize_mcp_path -> routes
# Headers must stamp EVERY response (including CSRF 403s); CSRF must reject
# forged cross-site requests before OBO auth work and before request_logs
# DB writes. CSRF runs outside normalize_mcp_path, so it sees the raw
# un-rewritten /mcp path (its exemption handles both /mcp and /mcp/).
from src.api.middleware.csrf import CSRFProtectionMiddleware  # noqa: E402
from src.api.middleware.security_headers import SecurityHeadersMiddleware  # noqa: E402

app.add_middleware(CSRFProtectionMiddleware)
app.add_middleware(SecurityHeadersMiddleware)
# === end SDR-4437 Track A security middleware =============================

# ---------------------------------------------------------------------------
# Exception handlers — keep BELOW the middleware-registration block above
# (Track A of SDR-4437 owns that block; do not reorder or interleave).
#
# HIGH-6: when user_auth_middleware fails to build the OBO client, the request
# used to proceed silently as the SP; now the first user-scoped call raises
# UserClientRequiredError, mapped here to a clean 401 instead of a 500 from
# deep inside a tool call.
# ---------------------------------------------------------------------------
from src.core.databricks_client import UserClientRequiredError


@app.exception_handler(UserClientRequiredError)
async def user_client_required_handler(request: Request, exc: UserClientRequiredError):
    logger.warning("User-scoped call without a bound OBO client: %s", exc)
    return JSONResponse(
        status_code=401,
        content={
            "detail": "Your Databricks identity could not be resolved for this "
            "request. Please refresh the page to re-authenticate."
        },
    )


# A deck's kind (html-it or Tellr slides) could not be read: the lookup fails
# closed, and the route answers 503 rather than guessing.
from src.services import htmlit_deck  # noqa: E402


@app.exception_handler(htmlit_deck.HtmlitKindUnavailableError)
async def htmlit_kind_unavailable_handler(
    request: Request, exc: htmlit_deck.HtmlitKindUnavailableError
):
    logger.warning("html-it kind lookup failed: %s", exc)
    return JSONResponse(
        status_code=503, content={"detail": htmlit_deck.KIND_UNAVAILABLE_DETAIL}
    )

# Include API routers
app.include_router(admin.router)
app.include_router(admin_usage.router)
app.include_router(admin_gateway_mcp.router)
app.include_router(admin_permissions.router)
app.include_router(agent_config.router)
app.include_router(agent_definitions.router)
app.include_router(graph_shipping.router)
app.include_router(chat.router)
app.include_router(feedback.router)
app.include_router(image_generation.router)
app.include_router(images.router)
app.include_router(slides.router)
app.include_router(tools.router)
app.include_router(export.router)
app.include_router(sessions.router)
app.include_router(verification.router)
app.include_router(version.router)
app.include_router(google_slides.router)
app.include_router(setup.router)
app.include_router(local_version.router)
app.include_router(tour.router)
app.include_router(profiles.router)
app.include_router(profiles.load_router)
app.include_router(deck_contributors_router)

# Configuration management routers (slide_styles and deck_prompts are global libraries, still needed)
app.include_router(contributors_router, prefix="/api/settings", tags=["settings"])
app.include_router(deck_prompts_router, prefix="/api/settings", tags=["settings"])
app.include_router(identities_router, prefix="/api/settings", tags=["settings"])
app.include_router(slide_styles_router, prefix="/api/settings", tags=["settings"])
app.include_router(design_systems_router, prefix="/api/settings", tags=["settings"])

# MCP server — mount the FastMCP streamable-HTTP ASGI app at /mcp.
# Must be registered before the SPA catch-all (which is added lazily by
# ``_mount_frontend`` inside the lifespan when running in production),
# otherwise JSON-RPC POSTs to /mcp would be swallowed by the SPA route
# and return index.html instead of reaching the tool handlers.
#
# Set ``streamable_http_path = "/"`` so the sub-app's internal route is
# ``/``; when Starlette mounts the sub-app at ``/mcp`` it strips the
# ``/mcp`` prefix before forwarding, so an external POST to ``/mcp``
# lands on the sub-app's ``/`` route. Without this, the sub-app's
# default internal route would be ``/mcp`` and external requests would
# need to hit ``/mcp/mcp``.
from src.api.mcp_server import mcp as tellr_mcp  # noqa: E402

tellr_mcp.settings.streamable_http_path = "/"
app.mount("/mcp", tellr_mcp.streamable_http_app())
logger.info("MCP server mounted at /mcp")


@app.get("/api/health")
async def health():
    """Health check endpoint.

    ``encryption_key_source`` is load-bearing for deployment: ``tellr.update``
    polls it to confirm a relocated app is reading the secret before it deletes
    the Lakebase key row. Reports the source only — never the key.

    ``version`` comes from the installed wheel's metadata, so it tracks the
    deployed release; it reads "unknown" from a source checkout.
    """
    from src.api.routes.version import get_installed_version
    from src.core.encryption import key_source

    return {
        "status": "healthy",
        "environment": ENVIRONMENT,
        "version": get_installed_version(),
        "encryption_key_source": key_source(),
    }


@app.get("/api/user/current")
async def get_current_user():
    """Return the current user's identity and permission context.

    The middleware already resolved the username (from the Databricks token in
    production, or ``DEV_USER_ID`` in local dev) and stored it via
    ``set_current_user``.  This endpoint simply reads that value, avoiding an
    extra Databricks API call.
    
    Also includes the user's Databricks ID and group IDs from the permission
    context, which are used for profile permission checks.

    ``is_admin`` is a UX-only signal so the frontend can hide admin surfaces
    the caller cannot use; it is NOT authorization. Every admin route keeps
    ``Depends(require_admin)`` and those 403s remain the real protection. It
    is derived from that same primitive (``is_caller_admin``), so it cannot
    advertise access the server would refuse, and it fails closed.
    """
    from src.api.routes._authz import is_caller_admin
    from src.core.permission_context import get_permission_context

    ctx_user = get_ctx_user()
    perm_ctx = get_permission_context()

    # Never raises (fails closed to False), so it cannot break identity resolution.
    is_admin = is_caller_admin()

    if ctx_user:
        result = {
            "username": ctx_user,
            "display_name": ctx_user,
            "is_admin": is_admin,
        }
        # Include permission context info if available
        if perm_ctx:
            result["user_id"] = perm_ctx.user_id
            result["group_count"] = len(perm_ctx.group_ids)
        return result

    # Fallback: resolve from Databricks client (production without middleware hit)
    try:
        from src.core.databricks_client import get_user_client

        client = get_user_client()
        user = client.current_user.me()
        return {
            "username": user.user_name,
            "display_name": user.display_name or user.user_name,
            "user_id": user.id,
            "is_admin": is_admin,
        }
    except Exception as e:
        logger.warning(f"Failed to get current user: {e}")
        return {
            "username": "user",
            "display_name": "User",
            "is_admin": is_admin,
        }


# Development: API info at root
if not IS_PRODUCTION:

    @app.get("/")
    async def root():
        """Root endpoint with API information (development only)."""
        return {
            "name": "AI Slide Generator API",
            "version": "0.3.0",
            "environment": "development",
            "status": "operational",
            "message": "Frontend should be running on http://localhost:3000",
        }
