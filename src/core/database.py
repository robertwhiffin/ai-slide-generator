"""Database connection and session management.

Supports multiple database backends:
- PostgreSQL: Local development and staging
- Databricks Lakebase: Production on Databricks Apps (detected via PGHOST env var)

For Lakebase connections, implements automatic OAuth token refresh to handle
token expiration (tokens expire after 1 hour). Uses SQLAlchemy's do_connect
event to inject fresh tokens for new connections.

See: https://apps-cookbook.dev/docs/fastapi/getting_started/lakebase_connection/
"""
import asyncio
import logging
import os
import time
import uuid
from contextlib import contextmanager
from typing import Generator, Optional

from dotenv import load_dotenv
from sqlalchemy import create_engine, event, URL
from sqlalchemy.orm import Session, declarative_base, sessionmaker

logger = logging.getLogger(__name__)

# Load environment variables from .env file
load_dotenv()

# =============================================================================
# Lakebase Token Management
# =============================================================================

# Global token storage for Lakebase OAuth authentication
_postgres_token: Optional[str] = None
_last_token_refresh: float = 0
_token_refresh_task: Optional[asyncio.Task] = None

# Refresh interval: 50 minutes (tokens expire after 1 hour)
TOKEN_REFRESH_INTERVAL_SECONDS = 50 * 60


def _get_lakebase_type() -> str:
    """Get the Lakebase type: 'autoscaling', 'provisioned', or '' (not Lakebase)."""
    return os.getenv("LAKEBASE_TYPE", "")


def is_lakebase_environment() -> bool:
    """Check if running in a Lakebase environment (Databricks Apps).

    Returns:
        True if LAKEBASE_TYPE is set, or PGHOST and PGUSER are set (provisioned auto-inject)
    """
    if os.getenv("LAKEBASE_TYPE"):
        return True
    return bool(os.getenv("PGHOST") and os.getenv("PGUSER"))


def _generate_lakebase_token() -> str:
    """Generate a fresh OAuth token for Lakebase authentication.

    Routes to the correct API based on LAKEBASE_TYPE:
    - autoscaling: ws.postgres.generate_database_credential(endpoint=...)
    - provisioned: ws.database.generate_database_credential(instance_names=[...])

    Returns:
        OAuth token string to use as PostgreSQL password

    Raises:
        RuntimeError: If required env vars are missing or token generation fails
    """
    from src.core.databricks_client import get_system_client

    ws = get_system_client()
    lakebase_type = _get_lakebase_type()

    if lakebase_type == "autoscaling":
        endpoint_name = os.getenv("LAKEBASE_ENDPOINT_NAME")
        if not endpoint_name:
            raise RuntimeError(
                "LAKEBASE_ENDPOINT_NAME not set — cannot generate autoscaling Lakebase token."
            )
        cred = ws.postgres.generate_database_credential(endpoint=endpoint_name)
        logger.info("Generated Lakebase OAuth token via ws.postgres (autoscaling)")
        return cred.token

    instance_name = os.getenv("LAKEBASE_INSTANCE")
    if not instance_name:
        raise RuntimeError(
            "LAKEBASE_INSTANCE not set — cannot generate Lakebase token."
        )

    cred = ws.database.generate_database_credential(
        request_id=str(uuid.uuid4()),
        instance_names=[instance_name],
    )
    logger.info("Generated Lakebase OAuth token via ws.database (provisioned)")
    return cred.token


def _get_lakebase_token() -> str:
    """Get the current OAuth token for Lakebase authentication.

    Returns the cached token if available, otherwise generates a new one.
    For production use, the token is refreshed by the background task.

    Returns:
        OAuth token string
    """
    global _postgres_token, _last_token_refresh

    # If we have a cached token, return it
    if _postgres_token is not None:
        return _postgres_token

    # Generate initial token
    _postgres_token = _generate_lakebase_token()
    _last_token_refresh = time.time()
    logger.info("Generated initial Lakebase OAuth token")
    return _postgres_token


async def _refresh_token_background() -> None:
    """Background task to refresh Lakebase OAuth tokens periodically.

    Tokens expire after 1 hour, so we refresh at ~50 minutes with jitter
    (+-5 min) to avoid synchronized refresh spikes across replicas.
    """
    import random

    global _postgres_token, _last_token_refresh

    while True:
        try:
            # Add jitter: 45-55 minutes
            jitter = random.uniform(-5 * 60, 5 * 60)
            sleep_time = TOKEN_REFRESH_INTERVAL_SECONDS + jitter
            await asyncio.sleep(sleep_time)

            # Check remaining TTL — refresh early if under 10 min
            elapsed = time.time() - _last_token_refresh
            if elapsed < (TOKEN_REFRESH_INTERVAL_SECONDS - 10 * 60):
                continue  # Token still fresh enough

            logger.info("Background token refresh: Generating fresh Lakebase OAuth token")

            _postgres_token = _generate_lakebase_token()
            _last_token_refresh = time.time()
            logger.info("Background token refresh: Token updated successfully")

        except asyncio.CancelledError:
            logger.info("Background token refresh task cancelled")
            raise
        except Exception as e:
            logger.error(f"Background token refresh failed: {e}")
            # Continue running - will retry on next interval


async def start_token_refresh() -> None:
    """Start the background token refresh task.
    
    Should be called during FastAPI lifespan startup when running
    in a Lakebase environment.
    """
    global _token_refresh_task, _postgres_token, _last_token_refresh

    if not is_lakebase_environment():
        logger.debug("Not a Lakebase environment, skipping token refresh setup")
        return

    # Generate initial token before starting background refresh
    _postgres_token = _generate_lakebase_token()
    _last_token_refresh = time.time()
    logger.info("Initial Lakebase OAuth token generated")

    # Start background refresh task
    if _token_refresh_task is None or _token_refresh_task.done():
        _token_refresh_task = asyncio.create_task(_refresh_token_background())
        logger.info("Background token refresh task started (50-minute interval)")


async def stop_token_refresh() -> None:
    """Stop the background token refresh task.
    
    Should be called during FastAPI lifespan shutdown.
    """
    global _token_refresh_task

    if _token_refresh_task and not _token_refresh_task.done():
        _token_refresh_task.cancel()
        try:
            await _token_refresh_task
        except asyncio.CancelledError:
            pass
        logger.info("Background token refresh task stopped")


def _with_psycopg2_driver(url: str) -> str:
    """Pin PostgreSQL URLs to psycopg2, matching the declared dependency.

    SQLAlchemy 2.1 changed bare ``postgresql://`` to mean psycopg (v3). CI
    installs ``sqlalchemy>=2.0`` via pip, so that default now imports a
    package we do not ship (``psycopg2-binary`` is the driver). Explicit
    ``postgresql+psycopg2://`` keeps both 2.0 and 2.1 on the installed driver.
    URLs that already name a driver, and non-Postgres URLs, are left alone.
    """
    if url.startswith("postgresql://"):
        return "postgresql+psycopg2://" + url[len("postgresql://") :]
    return url


def _get_database_url() -> str:
    """
    Determine database URL based on environment.

    Priority:
    1. DATABASE_URL environment variable (explicit override)
    2. PGHOST (Lakebase on Databricks Apps - auto-set when database resource attached)
    3. Default local PostgreSQL

    For Lakebase, returns URL without password - the password is injected
    dynamically via the do_connect event to support token refresh.

    Returns:
        Database connection URL string
    """
    # Check for explicit DATABASE_URL first
    explicit_url = os.getenv("DATABASE_URL")
    if explicit_url and not explicit_url.startswith("jdbc:"):
        return _with_psycopg2_driver(explicit_url)

    # Check for autoscaling Lakebase (env vars set by deployment)
    lakebase_type = _get_lakebase_type()
    if lakebase_type == "autoscaling":
        pg_host = os.getenv("LAKEBASE_PG_HOST")
        if not pg_host:
            raise RuntimeError(
                "LAKEBASE_PG_HOST required when LAKEBASE_TYPE=autoscaling"
            )
        # Use PGUSER if set (from AppResourceDatabase), otherwise resolve from SDK
        pg_user = os.getenv("PGUSER")
        if not pg_user:
            from src.core.databricks_client import get_system_client
            ws = get_system_client()
            pg_user = ws.current_user.me().user_name

        database = "databricks_postgres"
        schema = os.getenv("LAKEBASE_SCHEMA", "app_data")
        logger.info(f"Detected autoscaling Lakebase environment (host: {pg_host}, user: {pg_user})")

        url = f"postgresql://{pg_user}@{pg_host}:5432/{database}?sslmode=require"
        if schema:
            url += f"&options=-csearch_path%3D{schema}"
        return _with_psycopg2_driver(url)

    # Check for provisioned Lakebase (PGHOST auto-set by Databricks Apps)
    pg_host = os.getenv("PGHOST")
    pg_user = os.getenv("PGUSER")

    if pg_host and pg_user:
        # Running on Databricks Apps with provisioned Lakebase
        logger.info(f"Detected provisioned Lakebase environment (PGHOST: {pg_host})")

        # Build PostgreSQL connection URL WITHOUT password
        # Password is injected dynamically via do_connect event for token refresh
        database = "databricks_postgres"
        schema = os.getenv("LAKEBASE_SCHEMA", "app_data")

        url = f"postgresql://{pg_user}@{pg_host}:5432/{database}?sslmode=require"

        # Add schema to search path
        if schema:
            url += f"&options=-csearch_path%3D{schema}"

        return _with_psycopg2_driver(url)

    # Default to local PostgreSQL for development
    return _with_psycopg2_driver("postgresql://localhost/ai_slide_generator")


def _create_engine():
    """Create SQLAlchemy engine based on database configuration.

    For Lakebase environments, registers a do_connect event listener to inject
    fresh OAuth tokens for each new connection. This supports automatic token
    refresh without recreating the engine.

    Returns:
        Engine configured for the appropriate database backend
    """
    import traceback
    database_url = _get_database_url()
    sql_echo = os.getenv("SQL_ECHO", "false").lower() == "true"
    
    # Debug: Log when engine is created and by whom
    pytest_test = os.getenv("PYTEST_CURRENT_TEST")
    logger.warning(
        f"DATABASE ENGINE CREATION: url={database_url[:50]}..., "
        f"PYTEST_CURRENT_TEST={pytest_test}, "
        f"ENVIRONMENT={os.getenv('ENVIRONMENT')}"
    )
    # Print stack trace to see what triggered engine creation
    if pytest_test or os.getenv("ENVIRONMENT") == "test":
        logger.warning(f"Engine creation stack trace:\n{''.join(traceback.format_stack()[-8:-1])}")

    logger.info("Configuring database connection")

    # sqlite:///:memory: with the default QueuePool gives each checkout a
    # different empty database. Unit tests use an in-memory URL; StaticPool
    # keeps one shared connection. Postgres keeps the production pool settings.
    if database_url.startswith("sqlite"):
        from sqlalchemy.pool import StaticPool

        engine = create_engine(
            database_url,
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
            echo=sql_echo,
        )
    else:
        engine = create_engine(
            database_url,
            pool_pre_ping=True,
            pool_size=80,
            max_overflow=20,
            echo=sql_echo,
        )

    # For Lakebase: register event listener to inject fresh tokens
    if is_lakebase_environment():
        @event.listens_for(engine, "do_connect")
        def provide_token(dialect, conn_rec, cargs, cparams):
            """Inject current OAuth token for new database connections."""
            global _postgres_token
            
            # Get token (generates if not yet available)
            token = _postgres_token if _postgres_token else _get_lakebase_token()
            cparams["password"] = token

        logger.info("Registered do_connect event for Lakebase token injection")

    return engine


# Create engine (lazy initialization to allow environment setup)
_engine = None


def get_engine():
    """Get or create the database engine."""
    global _engine
    if _engine is None:
        _engine = _create_engine()
    return _engine


# Session factory (lazy initialization)
_session_local = None


def get_session_local():
    """Get or create the session factory."""
    global _session_local
    if _session_local is None:
        _session_local = sessionmaker(autocommit=False, autoflush=False, bind=get_engine())
    return _session_local


# Base class for models
Base = declarative_base()

# Backwards compatibility aliases
engine = property(lambda self: get_engine())
SessionLocal = property(lambda self: get_session_local())


def get_db() -> Generator[Session, None, None]:
    """
    Dependency for FastAPI routes.
    Yields database session and ensures cleanup.
    """
    session_factory = get_session_local()
    db = session_factory()
    try:
        yield db
    finally:
        db.close()


@contextmanager
def get_db_session() -> Generator[Session, None, None]:
    """
    Context manager for database sessions.
    Use in standalone scripts and services.
    """
    session_factory = get_session_local()
    db = session_factory()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def init_db(databricks_install: bool = False):
    """Create all tables in the database.

    For Lakebase deployments, ensures the schema is set correctly before
    creating tables. The schema is read from LAKEBASE_SCHEMA env var.

    ``databricks_install`` is the deploy's Databricks flag. True writes the
    Databricks-install marker before the migrations run, so the built-in html-it
    design system seeds as the org default (see ``_seed_htmlit_design_system``).
    False writes nothing and never clears a marker already set.
    """
    # Import all models to ensure they're registered with Base.metadata
    # This is necessary for create_all() to create all tables
    import src.database.models  # noqa: F401

    engine = get_engine()
    schema = os.getenv("LAKEBASE_SCHEMA")
    
    if schema:
        # For Lakebase: set schema on all tables that don't have one
        # This ensures CREATE TABLE uses the correct schema
        logger.info(f"Setting schema '{schema}' for table creation")
        
        # Execute SET search_path before creating tables
        from sqlalchemy import text
        with engine.connect() as conn:
            conn.execute(text(f'SET search_path TO "{schema}"'))
            conn.commit()
        
        # Also set schema on metadata for table creation
        for table in Base.metadata.tables.values():
            if table.schema is None:
                table.schema = schema
    
    Base.metadata.create_all(bind=engine)

    # The marker is written after create_all (the table may not exist on a fresh
    # database until now) and before the migrations, which seed on it.
    if databricks_install:
        from src.services import workspace_settings

        with engine.begin() as conn:
            workspace_settings.record_databricks_install(conn, schema)

    # Run migrations for columns that create_all() won't add to existing tables
    _run_migrations(engine, schema)


def _run_migrations(engine, schema: str | None = None):
    """Add columns and run data migrations that create_all() won't handle.

    SQLAlchemy's create_all() only creates new tables; it does not alter
    existing ones. This function:
    - Adds missing columns via ALTER TABLE
    - Migrates google_credentials_encrypted from config_profiles to google_global_credentials
    - Removes profile_id from google_oauth_tokens (SQLite: recreate table)
    All steps are idempotent.
    """
    from sqlalchemy import inspect, text

    is_sqlite = engine.dialect.name == "sqlite"
    _qual = lambda t: f'"{schema}"."{t}"' if schema else f'"{t}"'

    # --- config_profiles: add is_deleted, deleted_at ---
    table_name = "config_profiles"
    qualified_table = _qual(table_name)

    with engine.begin() as conn:
        inspector = inspect(conn)
        try:
            columns = {c["name"] for c in inspector.get_columns(table_name, schema=schema)}
        except Exception:
            return
        if "is_deleted" not in columns:
            logger.info(f"Migration: adding is_deleted column to {table_name}")
            conn.execute(text(
                f"ALTER TABLE {qualified_table} ADD COLUMN is_deleted BOOLEAN DEFAULT FALSE NOT NULL"
            ))
        if "deleted_at" not in columns:
            logger.info(f"Migration: adding deleted_at column to {table_name}")
            conn.execute(text(
                f"ALTER TABLE {qualified_table} ADD COLUMN deleted_at TIMESTAMP NULL"
            ))

        # --- session_slide_decks: add modified_by ---
        decks_table = "session_slide_decks"
        try:
            deck_cols = {c["name"] for c in inspector.get_columns(decks_table, schema=schema)}
        except Exception:
            deck_cols = set()
        if deck_cols and "modified_by" not in deck_cols:
            logger.info(f"Migration: adding modified_by column to {decks_table}")
            conn.execute(text(
                f"ALTER TABLE {_qual(decks_table)} ADD COLUMN modified_by VARCHAR(255) NULL"
            ))

        # --- config_profiles: add global_permission ---
        if "global_permission" not in columns:
            logger.info(f"Migration: adding global_permission column to {table_name}")
            conn.execute(text(
                f"ALTER TABLE {qualified_table} ADD COLUMN global_permission VARCHAR(20) NULL"
            ))
        if "llm_judge_backend" not in columns:
            logger.info(f"Migration: adding llm_judge_backend column to {table_name}")
            conn.execute(text(
                f"ALTER TABLE {qualified_table} ADD COLUMN llm_judge_backend VARCHAR(32) "
                "DEFAULT 'mlflow' NOT NULL"
            ))
        else:
            _ensure_llm_judge_backend_default(
                conn, table_name, qualified_table, schema, is_sqlite
            )
        # --- config_profiles: migrate is_global bool to global_permission ---
        if "is_global" in columns:
            logger.info(f"Migration: migrating is_global to global_permission")
            conn.execute(text(
                f"UPDATE {qualified_table} SET global_permission = 'CAN_VIEW' WHERE is_global = TRUE AND global_permission IS NULL"
            ))

        # --- Migrate google_credentials_encrypted to google_global_credentials ---
        _migrate_google_credentials_to_global(conn, inspector, schema, _qual, is_sqlite)

        # --- Remove profile_id from google_oauth_tokens ---
        _migrate_drop_profile_id_from_oauth_tokens(conn, inspector, schema, _qual, is_sqlite)

        # --- v0.2 breaking changes: image_guidelines, session truncation, created_by ---
        _migrate_to_v0_2(conn, inspector, schema, _qual, is_sqlite)

        _migrate_slide_style_default(conn, inspector, schema, _qual, is_sqlite)

        # --- slide-style generated-preview cache columns (payload offloaded) ---
        _migrate_slide_style_preview_columns(conn, inspector, schema, _qual, is_sqlite)

        # --- permissions model: parent_session_id, locking, optimistic concurrency ---
        _migrate_permissions_columns(conn, inspector, schema, _qual, is_sqlite)

        # --- export_jobs: add status_message ---
        # The ExportJob ORM declared status_message in April 2026 but no
        # ALTER was shipped at the time. Lakebase Postgres tables provisioned
        # before that date are still missing the column, so every async
        # export INSERT fails with UndefinedColumn. Idempotent guard.
        export_jobs_table = "export_jobs"
        try:
            ej_cols = {c["name"] for c in inspector.get_columns(export_jobs_table, schema=schema)}
        except Exception:
            ej_cols = set()
        if ej_cols and "status_message" not in ej_cols:
            logger.info(f"Migration: adding status_message column to {export_jobs_table}")
            conn.execute(text(
                f"ALTER TABLE {_qual(export_jobs_table)} ADD COLUMN status_message TEXT NULL"
            ))

        # --- deck-centric permissions: drop profile_id, migrate CAN_VIEW → CAN_USE ---
        _migrate_deck_permissions_model(conn, inspector, schema, _qual, is_sqlite)

        # --- deck workspace sharing: global_permission on user_sessions ---
        _migrate_deck_workspace_sharing(conn, inspector, schema, _qual)

        # --- image_assets.tags: json → jsonb (PostgreSQL) for native @> queries ---
        _migrate_image_assets_tags_json_to_jsonb(conn, schema, _qual, is_sqlite)

        # --- image_assets.token: unguessable external id + backfill (SDR-4437 F-TM-7) ---
        _migrate_image_assets_add_token(conn, inspector, schema, _qual, is_sqlite)

        # --- stored decks: rewrite {{image:<int-id>}} -> {{image:<token>}} placeholders
        # --- (SDR-4437 F-TM-7). Runs AFTER the token backfill so every image has one. ---
        _migrate_rewrite_deck_image_placeholders(
            conn, inspector, schema, _qual, is_sqlite
        )
        # --- agent_config: style precedence in the DB, for the raw-SQL writers no
        # --- Python-side bind hook can see (PostgreSQL only; no-op on SQLite) ---
        _migrate_agent_config_precedence_trigger(
            conn, inspector, schema, _qual, is_sqlite
        )

        # --- design system library: additive design_system(+asset/+token) tables ---
        _migrate_design_system_tables(conn, schema)

        # --- design system: add is_active (soft-delete) to pre-existing tables ---
        _migrate_design_system_soft_delete(conn, inspector, schema, _qual, is_sqlite)

        # --- design system (v1): add font_mapping_json to pre-existing tables ---
        _migrate_design_system_font_mapping(conn, inspector, schema, _qual, is_sqlite)

        # --- design system template: add is_default (per-system default) ---
        _migrate_design_system_template_default(conn, inspector, schema, _qual, is_sqlite)

        # --- design system: free-form brand text -> UNCAPPED TEXT (no cap at all) ---
        # SUPERSEDES the two ``design_system_token`` widen migrations (name 100 ->
        # 255, group 50 -> 255). Their target columns are now unbounded ``TEXT``,
        # which is strictly wider than anything they could produce, so running them
        # can only ever move a column the WRONG way — see
        # :func:`_migrate_widen_token_name` for the oscillation and the startup
        # failure that caused. They are retained as documented no-ops rather than
        # deleted, so a reader of this list can see what happened to them.
        _migrate_uncap_brand_text_columns(conn, inspector, schema, _qual, is_sqlite)

        # --- design system: name uniqueness scoped to LIVE rows, so a soft delete
        # --- stops reserving the name forever (partial unique index) ---
        _migrate_design_system_partial_name_index(
            conn, inspector, schema, _qual, is_sqlite
        )

        # --- the built-in html-it design system: seeded once as the org default.
        # --- AFTER the partial name index, so a tombstoned name does not clash. ---
        # --- the Databricks-install marker, back-filled for installs made before it ---
        # BEFORE the seed below, which reads the marker.
        _backfill_databricks_install_marker(conn, inspector, schema, _qual, is_sqlite)
        _seed_htmlit_design_system(conn, inspector, schema, _qual, is_sqlite)
        # --- on a Databricks install, html-it replaces the org default ONE time ---
        # AFTER the back-fill (it reads the marker) and the seed (it needs the row).
        _replace_default_with_htmlit_once(conn, inspector, schema, _qual, is_sqlite)

        # --- row-per-slide schema: session_slides table + deck_spec columns ---
        # ORDERING: this must stay AFTER _migrate_rewrite_deck_image_placeholders.
        # That rewrite targets _DECK_PLACEHOLDER_COLUMNS only — deck_json and
        # html_content on session_slide_decks, plus slide_deck_versions.deck_json —
        # and NOT session_slides.html, which did not exist when it was written. The
        # row data is backfilled later still (run.py::init_database calls
        # backfill_unmigrated_decks after init_db), so rows are always built from
        # deck_json that has ALREADY been rewritten to {{image:<token>}} form.
        # Reordering these would backfill rows from int-id placeholders that nothing
        # subsequently rewrites, silently breaking images on every migrated deck.
        # This helper itself is schema-only (ALTER for columns create_all() cannot
        # add); the table comes from the SessionSlide ORM model.
        # --- row-per-slide schema: session_slides table + deck_spec columns ---
        _migrate_row_per_slide_schema(conn, inspector, schema, _qual, is_sqlite)

        # --- LangGraph checkpointer: graph_checkpoints + graph_checkpoint_writes ---
        # ORDERING: must stay BEFORE _reassign_new_objects_to_shared_owner below,
        # so any table this step creates is re-homed onto the shared owner in the
        # same boot instead of being left owned by the app's service principal.
        _migrate_graph_checkpoints(conn, schema)

        # --- deck review storage: deck_reviews table ---
        # ORDERING: must stay BEFORE _reassign_new_objects_to_shared_owner below,
        # so the table is re-homed onto the shared owner in the same boot.
        _migrate_deck_reviews(conn, schema)

        # --- spec-dirty marker: three columns + partial index on session_slide_decks ---
        # ORDERING: must stay BEFORE _reassign_new_objects_to_shared_owner below,
        # so the partial index created by this step is re-homed onto the shared owner
        # in the same boot instead of being left owned by the app's service principal.
        _migrate_spec_dirty_marker(conn, inspector, schema, _qual, is_sqlite)

        # --- retired prompt overrides: drop config_prompts.system_prompt and
        # --- .slide_editing_instructions ---
        # ORDERING: must stay INSIDE _run_migrations (i.e. before seed_defaults(),
        # which init_database calls after init_db()) — see the helper's docstring.
        # Also stays BEFORE _reassign_new_objects_to_shared_owner below, like its
        # three siblings.
        _migrate_drop_config_prompt_columns(conn, inspector, schema, _qual, is_sqlite)

        # --- Conversation Pins: nullable release identity on every session ---
        # Keep this before graph mutation guards and owner reassignment so its
        # constraint/index are present and re-homed during the same boot.
        _migrate_conversation_pin_schema(conn, inspector, schema, _qual, is_sqlite)

        # --- Shared-deck attribution: opaque identities + append-only events ---
        # Keep immediately after Conversation Pins: event provenance consumes the
        # exact actor pin and every later owner-reassignment pass must see the new
        # table, indexes, functions, and triggers in this same transaction.
        _migrate_shared_deck_mutation_schema(
            conn, inspector, schema, _qual, is_sqlite
        )

        # --- Deck Mode: user_sessions.deck_mode, run-once 'legacy' fill ---
        # Keep after the shared-deck step and before the graph mutation guards and
        # owner reassignment.
        _migrate_deck_mode_schema(conn, inspector, schema, _qual, is_sqlite)

        # --- Graph Configuration: database-enforced published-row immutability ---
        # create_all owns the eight fresh table definitions. These PostgreSQL-only
        # guards add the mutation boundary that constraints alone cannot express.
        # Keep this before owner reassignment so new functions/triggers are re-homed
        # in the same migration transaction.
        _install_graph_configuration_mutation_guards(conn, schema, is_sqlite)

        # --- chat_requests: the graph turn's stage summary for the chat placeholder (#319) ---
        _migrate_chat_request_progress(conn, inspector, schema, _qual, is_sqlite)
        # --- chat-concurrency: chat_requests.started_at + model_fault_kind ---
        _migrate_chat_request_measurement(conn, inspector, schema, _qual, is_sqlite)

        # --- interrupt generation: generation_snapshots + request-owned lock columns ---
        # ORDERING: before _reassign_new_objects_to_shared_owner (below) so the new
        # table is re-homed onto the shared owner in the same boot.
        _migrate_generation_snapshots(conn, schema)
        _migrate_generation_snapshot_htmlit(conn, inspector, schema, _qual, is_sqlite)
        _migrate_session_htmlit_decks(conn, schema)
        _migrate_generation_rollback_columns(conn, inspector, schema, _qual, is_sqlite)

        # --- session_slides: per-slide speaker notes and their source ---
        _migrate_session_slide_speaker_notes(conn, inspector, schema, _qual, is_sqlite)

        # --- keep newly created objects owned by the shared role (prod forks) ---
        # Runs LAST so every object created above — including the partial name index
        # — is re-homed onto the shared owner.
        _reassign_new_objects_to_shared_owner(conn, is_sqlite)


def _migrate_conversation_pin_schema(
    conn, inspector, schema, _qual, is_sqlite: bool
) -> None:
    """Add the nullable Conversation Pin column, FK, and lookup index."""
    from sqlalchemy import text

    table_name = "user_sessions"
    try:
        columns = {
            column["name"]
            for column in inspector.get_columns(table_name, schema=schema)
        }
    except Exception:
        return
    if not columns:
        return

    qualified_sessions = _qual(table_name)
    if "graph_release_id" not in columns:
        logger.info("Migration: adding graph_release_id to user_sessions")
        conn.execute(
            text(
                f"ALTER TABLE {qualified_sessions} "
                "ADD COLUMN graph_release_id INTEGER NULL"
            )
        )

    if not is_sqlite:
        foreign_keys = {
            foreign_key.get("name")
            for foreign_key in inspector.get_foreign_keys(table_name, schema=schema)
        }
        if "fk_user_sessions_graph_release" not in foreign_keys:
            conn.execute(
                text(
                    f"ALTER TABLE {qualified_sessions} "
                    "ADD CONSTRAINT fk_user_sessions_graph_release "
                    "FOREIGN KEY (graph_release_id) "
                    f"REFERENCES {_qual('graph_release')}(id) ON DELETE RESTRICT"
                )
            )

    conn.execute(
        text(
            "CREATE INDEX IF NOT EXISTS ix_user_sessions_graph_release_id "
            f"ON {qualified_sessions} (graph_release_id)"
        )
    )


def _migrate_deck_mode_schema(
    conn, inspector, schema, _qual, is_sqlite: bool
) -> None:
    """Add ``user_sessions.deck_mode``; mark every pre-existing row 'legacy' once.

    NULL means "not chosen yet", so the fill must only ever run in the same
    transaction that adds the column; a later boot must never touch a row.
    The column carries no default afterwards.
    """
    from sqlalchemy import inspect, text

    table_name = "user_sessions"
    try:
        columns = {
            column["name"]
            for column in inspect(conn).get_columns(table_name, schema=schema)
        }
    except Exception:
        return
    if not columns:
        return
    if "deck_mode" in columns:
        return

    logger.info("Migration: adding deck_mode to user_sessions (existing rows -> legacy)")
    qualified_sessions = _qual(table_name)
    if is_sqlite:
        conn.execute(
            text(f"ALTER TABLE {qualified_sessions} ADD COLUMN deck_mode VARCHAR(16)")
        )
        conn.execute(text(f"UPDATE {qualified_sessions} SET deck_mode = 'legacy'"))
    else:
        conn.execute(
            text(
                f"ALTER TABLE {qualified_sessions} "
                "ADD COLUMN deck_mode VARCHAR(16) DEFAULT 'legacy'"
            )
        )
        conn.execute(
            text(f"ALTER TABLE {qualified_sessions} ALTER COLUMN deck_mode DROP DEFAULT")
        )


def _migrate_shared_deck_mutation_schema(
    conn, inspector, schema, _qual, is_sqlite: bool
) -> None:
    """Add stable collaboration UUIDs and the append-only mutation aggregate."""
    from sqlalchemy import inspect, text

    from src.database.models.session import SharedDeckMutationEvent

    for table_name in ("user_sessions", "session_slide_decks"):
        fresh_inspector = inspect(conn)
        try:
            columns = {
                column["name"]
                for column in fresh_inspector.get_columns(table_name, schema=schema)
            }
        except Exception:
            continue
        if not columns:
            continue

        qualified_table = _qual(table_name)
        if "collaboration_identity" not in columns:
            column_type = "VARCHAR(32)" if is_sqlite else "UUID"
            conn.execute(
                text(
                    f"ALTER TABLE {qualified_table} "
                    f"ADD COLUMN collaboration_identity {column_type} NULL"
                )
            )

        if is_sqlite:
            conn.execute(
                text(
                    f"UPDATE {qualified_table} "
                    "SET collaboration_identity = lower(hex(randomblob(16))) "
                    "WHERE collaboration_identity IS NULL"
                )
            )
            # The column definition in src/database/models/session.py carries the
            # server-side default, so any table create_all() built already generates
            # an identity for non-ORM inserts. A legacy table reached here through
            # ALTER TABLE ADD COLUMN cannot: SQLite rejects a non-constant default in
            # ADD COLUMN ("Cannot add a column with non-constant default") and has no
            # ALTER COLUMN SET DEFAULT. Without this trigger such a table would let a
            # raw-SQL insert store NULL, and every later mutation on that row would
            # fail in shared_deck_attribution with "collaboration identities must
            # exist before mutation evidence". The trigger is the SQLite equivalent of
            # the PostgreSQL DEFAULT below, fires only when the writer supplied no
            # identity, and so never touches an identity that already exists.
            conn.execute(
                text(
                    f"CREATE TRIGGER IF NOT EXISTS "
                    f"trg_{table_name}_collaboration_identity_default "
                    f"AFTER INSERT ON {qualified_table} "
                    "WHEN NEW.collaboration_identity IS NULL "
                    "BEGIN "
                    f"UPDATE {qualified_table} "
                    "SET collaboration_identity = lower(hex(randomblob(16))) "
                    "WHERE rowid = NEW.rowid; "
                    "END"
                )
            )
        else:
            conn.execute(
                text(
                    f"UPDATE {qualified_table} "
                    "SET collaboration_identity = gen_random_uuid() "
                    "WHERE collaboration_identity IS NULL"
                )
            )
            conn.execute(
                text(
                    f"ALTER TABLE {qualified_table} "
                    "ALTER COLUMN collaboration_identity SET DEFAULT gen_random_uuid()"
                )
            )
            conn.execute(
                text(
                    f"ALTER TABLE {qualified_table} "
                    "ALTER COLUMN collaboration_identity SET NOT NULL"
                )
            )

    # Production calls create_all first, but this explicit create owns the legacy
    # path where the event table did not exist before this migration shipped.
    SharedDeckMutationEvent.__table__.create(bind=conn, checkfirst=True)

    if is_sqlite:
        return

    preparer = conn.dialect.identifier_preparer
    namespace = preparer.quote(schema or "public")

    def qualified(name: str) -> str:
        return f"{namespace}.{preparer.quote(name)}"

    identity_guard = qualified("guard_collaboration_identity_immutable")
    event_guard = qualified("guard_shared_deck_mutation_event_append_only")
    event_table = qualified("shared_deck_mutation_event")
    sessions_table = qualified("user_sessions")
    decks_table = qualified("session_slide_decks")

    # Task 3 classifies the direct CRUD delete as a whole-deck rewrite while
    # SlideWriter.delete_slide remains a row deletion.  Upgrade an interim
    # Task-1 table as well as fresh installs, so the same operation is valid for
    # both explicitly classified object types.
    operation_object_check = preparer.quote(
        "ck_shared_deck_mutation_event_operation_object"
    )
    conn.execute(
        text(
            f"ALTER TABLE {event_table} DROP CONSTRAINT IF EXISTS "
            f"{operation_object_check}"
        )
    )
    conn.execute(
        text(
            f"ALTER TABLE {event_table} ADD CONSTRAINT {operation_object_check} "
            "CHECK ((object_type = 'slide' AND operation IN "
            "('write_slide', 'delete_slide')) OR "
            "(object_type = 'deck' AND operation IN "
            "('save_deck', 'save_deck_slides', 'write_deck_level', "
            "'insert_slide', 'update_slide', 'duplicate_slide', "
            "'delete_slide', 'reorder_slides', 'restore_version')))"
        )
    )

    conn.execute(
        text(
            f"""
            CREATE OR REPLACE FUNCTION {identity_guard}()
            RETURNS trigger
            LANGUAGE plpgsql
            AS $$
            BEGIN
                IF NEW.collaboration_identity
                    IS DISTINCT FROM OLD.collaboration_identity
                THEN
                    RAISE EXCEPTION '% collaboration identity is immutable', TG_TABLE_NAME
                        USING ERRCODE = '23514';
                END IF;
                RETURN NEW;
            END;
            $$
            """
        )
    )
    for table_name, trigger_name in (
        ("user_sessions", "trg_user_sessions_collaboration_identity_immutable"),
        (
            "session_slide_decks",
            "trg_session_slide_decks_collaboration_identity_immutable",
        ),
    ):
        table = qualified(table_name)
        trigger = preparer.quote(trigger_name)
        conn.execute(text(f"DROP TRIGGER IF EXISTS {trigger} ON {table}"))
        conn.execute(
            text(
                f"CREATE TRIGGER {trigger} BEFORE UPDATE ON {table} "
                f"FOR EACH ROW EXECUTE FUNCTION {identity_guard}()"
            )
        )

    conn.execute(
        text(
            f"""
            CREATE OR REPLACE FUNCTION {event_guard}()
            RETURNS trigger
            LANGUAGE plpgsql
            AS $$
            BEGIN
                IF TG_OP = 'DELETE' THEN
                    RAISE EXCEPTION 'shared deck mutation events are append-only'
                        USING ERRCODE = '23514';
                END IF;

                IF NOT (
                    NEW.id IS NOT DISTINCT FROM OLD.id
                    AND NEW.root_session_identity
                        IS NOT DISTINCT FROM OLD.root_session_identity
                    AND NEW.root_deck_identity
                        IS NOT DISTINCT FROM OLD.root_deck_identity
                    AND NEW.actor_session_identity
                        IS NOT DISTINCT FROM OLD.actor_session_identity
                    AND NEW.graph_release_id IS NOT DISTINCT FROM OLD.graph_release_id
                    AND NEW.graph_version IS NOT DISTINCT FROM OLD.graph_version
                    AND NEW.operation IS NOT DISTINCT FROM OLD.operation
                    AND NEW.object_type IS NOT DISTINCT FROM OLD.object_type
                    AND NEW.object_id IS NOT DISTINCT FROM OLD.object_id
                    AND NEW.occurred_at IS NOT DISTINCT FROM OLD.occurred_at
                    AND (
                        NEW.root_session_id IS DISTINCT FROM OLD.root_session_id
                        OR NEW.root_deck_id IS DISTINCT FROM OLD.root_deck_id
                        OR NEW.actor_session_id IS DISTINCT FROM OLD.actor_session_id
                    )
                    AND (
                        NEW.root_session_id IS NOT DISTINCT FROM OLD.root_session_id
                        OR (
                            OLD.root_session_id IS NOT NULL
                            AND NEW.root_session_id IS NULL
                            AND NOT EXISTS (
                                SELECT 1 FROM {sessions_table}
                                WHERE id = OLD.root_session_id
                            )
                        )
                    )
                    AND (
                        NEW.root_deck_id IS NOT DISTINCT FROM OLD.root_deck_id
                        OR (
                            OLD.root_deck_id IS NOT NULL
                            AND NEW.root_deck_id IS NULL
                            AND NOT EXISTS (
                                SELECT 1 FROM {decks_table}
                                WHERE id = OLD.root_deck_id
                            )
                        )
                    )
                    AND (
                        NEW.actor_session_id IS NOT DISTINCT FROM OLD.actor_session_id
                        OR (
                            OLD.actor_session_id IS NOT NULL
                            AND NEW.actor_session_id IS NULL
                            AND NOT EXISTS (
                                SELECT 1 FROM {sessions_table}
                                WHERE id = OLD.actor_session_id
                            )
                        )
                    )
                ) THEN
                    RAISE EXCEPTION 'shared deck mutation events are append-only'
                        USING ERRCODE = '23514';
                END IF;

                RETURN NEW;
            END;
            $$
            """
        )
    )
    event_trigger = preparer.quote(
        "trg_shared_deck_mutation_event_append_only"
    )
    conn.execute(text(f"DROP TRIGGER IF EXISTS {event_trigger} ON {event_table}"))
    conn.execute(
        text(
            f"CREATE TRIGGER {event_trigger} "
            f"BEFORE UPDATE OR DELETE ON {event_table} "
            f"FOR EACH ROW EXECUTE FUNCTION {event_guard}()"
        )
    )


def _install_graph_configuration_mutation_guards(
    conn, schema: str | None, is_sqlite: bool
) -> None:
    """Install idempotent PostgreSQL guards for published graph rows.

    Definition revisions and release mappings reject every update/delete. A release
    rejects delete and every update except its first ``effective_to`` transition from
    NULL to a non-NULL value with all other fields unchanged. A deferred constraint
    trigger also requires exactly one active release at transaction end, while allowing
    the atomic close-and-insert transition used by publication. Agent Test Run evidence
    rejects every update that changes a column other than its four verdict columns;
    deletes stay allowed (bounded cleanup), subject to the RESTRICT release link. A
    run linked to a release (``graph_release_test_run``) also rejects any change to
    those four verdict columns (#269).
    """
    if is_sqlite:
        return

    from sqlalchemy import text

    preparer = conn.dialect.identifier_preparer
    namespace = preparer.quote(schema or "public")

    def qualified(name: str) -> str:
        return f"{namespace}.{preparer.quote(name)}"

    reject_function = qualified("reject_graph_published_mutation")
    release_function = qualified("guard_graph_release_mutation")
    exactly_one_function = qualified("enforce_graph_release_exactly_one_active")
    release_table = qualified("graph_release")
    evidence_function = qualified("guard_agent_test_run_evidence_mutation")
    evidence_table = qualified("agent_test_run")

    conn.execute(
        text(
            f"""
            CREATE OR REPLACE FUNCTION {reject_function}()
            RETURNS trigger
            LANGUAGE plpgsql
            AS $$
            BEGIN
                RAISE EXCEPTION '% rows are immutable', TG_TABLE_NAME
                    USING ERRCODE = '23514';
            END;
            $$
            """
        )
    )
    conn.execute(
        text(
            f"""
            CREATE OR REPLACE FUNCTION {exactly_one_function}()
            RETURNS trigger
            LANGUAGE plpgsql
            AS $$
            DECLARE
                active_release_count bigint;
            BEGIN
                SELECT count(*)
                INTO active_release_count
                FROM {release_table}
                WHERE effective_to IS NULL;

                IF active_release_count <> 1 THEN
                    RAISE EXCEPTION
                        'graph_release must have exactly one active release; found %',
                        active_release_count
                        USING ERRCODE = '23514',
                              CONSTRAINT = 'trg_graph_release_exactly_one_active';
                END IF;

                RETURN NULL;
            END;
            $$
            """
        )
    )
    conn.execute(
        text(
            f"""
            CREATE OR REPLACE FUNCTION {release_function}()
            RETURNS trigger
            LANGUAGE plpgsql
            AS $$
            BEGIN
                IF TG_OP = 'UPDATE'
                   AND OLD.effective_to IS NULL
                   AND NEW.effective_to IS NOT NULL
                   AND NEW.id IS NOT DISTINCT FROM OLD.id
                   AND NEW.version_number IS NOT DISTINCT FROM OLD.version_number
                   AND NEW.previous_release_id IS NOT DISTINCT FROM OLD.previous_release_id
                   AND NEW.restored_from_release_id
                       IS NOT DISTINCT FROM OLD.restored_from_release_id
                   AND NEW.release_note IS NOT DISTINCT FROM OLD.release_note
                   AND NEW.published_by IS NOT DISTINCT FROM OLD.published_by
                   AND NEW.published_at IS NOT DISTINCT FROM OLD.published_at
                   AND NEW.effective_from IS NOT DISTINCT FROM OLD.effective_from
                THEN
                    RETURN NEW;
                END IF;

                RAISE EXCEPTION 'graph_release rows are immutable except for their first close'
                    USING ERRCODE = '23514';
            END;
            $$
            """
        )
    )

    for table_name, trigger_name in (
        (
            "agent_definition_revision",
            "trg_agent_definition_revision_immutable",
        ),
        ("graph_release_agent", "trg_graph_release_agent_immutable"),
    ):
        table = qualified(table_name)
        trigger = preparer.quote(trigger_name)
        conn.execute(text(f"DROP TRIGGER IF EXISTS {trigger} ON {table}"))
        conn.execute(
            text(
                f"CREATE TRIGGER {trigger} "
                f"BEFORE UPDATE OR DELETE ON {table} "
                f"FOR EACH ROW EXECUTE FUNCTION {reject_function}()"
            )
        )

    release_trigger = preparer.quote("trg_graph_release_immutable")
    conn.execute(
        text(f"DROP TRIGGER IF EXISTS {release_trigger} ON {release_table}")
    )
    conn.execute(
        text(
            f"CREATE TRIGGER {release_trigger} "
            f"BEFORE UPDATE OR DELETE ON {release_table} "
            f"FOR EACH ROW EXECUTE FUNCTION {release_function}()"
        )
    )

    # Compare whole rows minus the verdict columns, so a column added later is
    # immutable by default rather than silently writable.
    conn.execute(
        text(
            f"""
            CREATE OR REPLACE FUNCTION {evidence_function}()
            RETURNS trigger
            LANGUAGE plpgsql
            AS $$
            BEGIN
                IF (to_jsonb(NEW)
                        - ARRAY['verdict', 'verdict_reviewer', 'verdict_at', 'verdict_notes'])
                   IS DISTINCT FROM
                   (to_jsonb(OLD)
                        - ARRAY['verdict', 'verdict_reviewer', 'verdict_at', 'verdict_notes'])
                THEN
                    RAISE EXCEPTION
                        'agent_test_run evidence is immutable except for its verdict'
                        USING ERRCODE = '23514';
                END IF;
                RETURN NEW;
            END;
            $$
            """
        )
    )
    evidence_trigger = preparer.quote("trg_agent_test_run_evidence_immutable")
    conn.execute(
        text(f"DROP TRIGGER IF EXISTS {evidence_trigger} ON {evidence_table}")
    )
    conn.execute(
        text(
            f"CREATE TRIGGER {evidence_trigger} "
            f"BEFORE UPDATE ON {evidence_table} "
            f"FOR EACH ROW EXECUTE FUNCTION {evidence_function}()"
        )
    )

    # #269 (Q3, Corrections 14 and 30): a run linked to a release as evidence
    # keeps its verdict.  PostgreSQL refuses a subquery in a trigger WHEN, so the
    # WHEN compares columns only and the function body checks the link, with the
    # link table schema-qualified so search-path drift cannot change the answer.
    # It coexists with trg_agent_test_run_evidence_immutable above.
    linked_verdict_function = qualified("reject_linked_agent_test_run_verdict_change")
    release_test_run_table = qualified("graph_release_test_run")
    conn.execute(
        text(
            f"""
            CREATE OR REPLACE FUNCTION {linked_verdict_function}()
            RETURNS trigger
            LANGUAGE plpgsql
            AS $$
            BEGIN
                IF EXISTS (
                    SELECT 1 FROM {release_test_run_table}
                    WHERE agent_test_run_id = OLD.id
                ) THEN
                    RAISE EXCEPTION
                        'agent test run % is linked to a release; its verdict is immutable',
                        OLD.id
                        USING ERRCODE = '23514';
                END IF;
                RETURN NEW;
            END;
            $$
            """
        )
    )
    linked_verdict_trigger = preparer.quote("trg_agent_test_run_linked_verdict_immutable")
    conn.execute(
        text(f"DROP TRIGGER IF EXISTS {linked_verdict_trigger} ON {evidence_table}")
    )
    conn.execute(
        text(
            f"CREATE TRIGGER {linked_verdict_trigger} "
            "BEFORE UPDATE OF verdict, verdict_reviewer, verdict_at, verdict_notes "
            f"ON {evidence_table} "
            "FOR EACH ROW WHEN ("
            "OLD.verdict IS DISTINCT FROM NEW.verdict "
            "OR OLD.verdict_reviewer IS DISTINCT FROM NEW.verdict_reviewer "
            "OR OLD.verdict_at IS DISTINCT FROM NEW.verdict_at "
            "OR OLD.verdict_notes IS DISTINCT FROM NEW.verdict_notes) "
            f"EXECUTE FUNCTION {linked_verdict_function}()"
        )
    )

    exactly_one_trigger = preparer.quote("trg_graph_release_exactly_one_active")
    conn.execute(
        text(f"DROP TRIGGER IF EXISTS {exactly_one_trigger} ON {release_table}")
    )
    conn.execute(
        text(
            f"CREATE CONSTRAINT TRIGGER {exactly_one_trigger} "
            f"AFTER INSERT OR UPDATE OR DELETE ON {release_table} "
            "DEFERRABLE INITIALLY DEFERRED "
            f"FOR EACH ROW EXECUTE FUNCTION {exactly_one_function}()"
        )
    )


def _migrate_graph_checkpoints(conn, schema: str | None = None) -> None:
    """Ensure the two LangGraph checkpoint tables exist (idempotent, dialect-safe).

    ``graph_checkpoints`` and ``graph_checkpoint_writes`` persist LangGraph graph
    state between supersteps. :mod:`src.core.checkpointer` is the saver that reads
    and writes them; the two ORM models live in
    ``src/database/models/graph_checkpoint.py``.

    NOT the thing that creates the tables in production. ``init_db`` runs
    ``Base.metadata.create_all()`` BEFORE ``_run_migrations``, and both tables are
    ORM models, so on every real deployment ``create_all`` has already made them
    and this helper short-circuits on ``checkfirst``. That is accepted and has
    precedent — :func:`_migrate_design_system_tables`' own docstring says the same.
    What it still earns: databases provisioned before these tables existed, test
    paths that drive the migration on its own, and explicitness about what the
    checkpointer depends on.

    Creation is driven from the ORM metadata via ``Table.create(checkfirst=True)``
    — one source of truth for the schema, idempotent, and correctly compiled for
    both PostgreSQL/Lakebase and the SQLite used in tests.

    Neither table declares a secondary index, so there is no raw ``CREATE INDEX``
    pass and this helper emits no raw SQL at all — which is why it takes no
    ``_qual``, matching :func:`_migrate_design_system_tables`' ``(conn, schema)``
    shape rather than the five-argument one. Schema qualification comes from
    ``Table.schema`` below. (Every lookup the saver makes is a leading-column
    prefix of a primary key, which the PK btree already serves.) The saver's own
    raw SQL in ``src/core/checkpointer.py`` is deliberately UNQUALIFIED, for the
    reason spelled out in the NOTE in ``src/core/encryption.py``: it must also run
    against SQLite and schema-less local Postgres, and it has no schema handed to
    it. Should a raw statement ever be needed HERE, it must take ``_qual`` and use
    it, like every other sibling in this module.
    """
    from src.database.models.graph_checkpoint import (
        GraphCheckpoint,
        GraphCheckpointWrite,
    )

    for model in (GraphCheckpoint, GraphCheckpointWrite):
        table = model.__table__
        # Match init_db()'s schema handling so a qualified deployment creates the
        # tables in the Lakebase schema; guarded so it stays a no-op on repeat.
        # NOTE: this mutates the module-global Table.schema on the shared ORM
        # metadata — intentional, and identical to what init_db() already does.
        if schema and table.schema is None:
            table.schema = schema
        table.create(bind=conn, checkfirst=True)

    logger.info("Migration: graph checkpoint tables ensured")


def _migrate_deck_reviews(conn, schema: str | None = None) -> None:
    """Ensure the ``deck_reviews`` table exists (idempotent, dialect-safe).

    ``deck_reviews`` stores content-addressed deck-level review verdicts, keyed
    by ``(deck_id, deck_digest)``.  The store functions live in
    :mod:`src.services.deck_review_store`; the ORM model is in
    :mod:`src.database.models.deck_review`.

    NOT the thing that creates the table in production.  ``init_db`` runs
    ``Base.metadata.create_all()`` BEFORE ``_run_migrations``, and the table is
    an ORM model, so on every real deployment ``create_all`` has already made
    it and this helper short-circuits on ``checkfirst``.  That is accepted and
    has precedent — :func:`_migrate_design_system_tables`' own docstring says
    the same.  What it still earns: databases provisioned before this table
    existed, test paths that drive the migration on its own, and explicitness
    about what the store depends on.

    Creation is driven from the ORM metadata via ``Table.create(checkfirst=True)``
    — one source of truth for the schema, idempotent, and correctly compiled
    for both PostgreSQL/Lakebase and the SQLite used in tests.

    This helper emits no raw SQL — which is why it takes ``(conn, schema)``
    rather than the full five-argument sibling signature, matching
    :func:`_migrate_graph_checkpoints`' shape.  Schema qualification comes from
    ``Table.schema`` below.  Should a raw statement ever be needed HERE, it
    must take ``_qual`` and use it, like every other sibling in this module that
    does emit raw SQL.
    """
    from src.database.models.deck_review import DeckReview

    table = DeckReview.__table__
    # Match init_db()'s schema handling so a qualified deployment creates the
    # table in the Lakebase schema; guarded so it stays a no-op on repeat.
    # NOTE: mutates the module-global Table.schema on the shared ORM metadata —
    # intentional, and identical to what init_db() already does.
    if schema and table.schema is None:
        table.schema = schema
    table.create(bind=conn, checkfirst=True)

    logger.info("Migration: deck_reviews table ensured")


#: Partial index over ``spec_dirty_at IS NOT NULL`` on ``session_slide_decks``.
#: Must match the ``Index(...)`` declared in ``src/database/models/session.py`` —
#: ``create_all`` builds it under this name on fresh installs and
#: :func:`_migrate_spec_dirty_marker` builds it under the same name on
#: already-provisioned databases, so both paths converge on one schema.
_SPEC_DIRTY_INDEX = "ix_session_slide_decks_spec_dirty_at"


def _migrate_spec_dirty_marker(
    conn, inspector, schema, _qual, is_sqlite
) -> None:
    """Add the three spec-dirty columns to ``session_slide_decks`` (idempotent).

    Adds ``spec_dirty_at``, ``spec_dirty_by``, and ``spec_dirty_claimed_at`` — all
    nullable — to an already-provisioned ``session_slide_decks`` table.  Also creates
    the partial index ``ix_session_slide_decks_spec_dirty_at`` on PostgreSQL so the
    sweeper's "find dirty decks" query touches only the small dirty subset rather than
    the full table.

    Unlike its two siblings :func:`_migrate_graph_checkpoints` and
    :func:`_migrate_deck_reviews`, this helper genuinely is the only thing that adds
    these columns to an already-provisioned database.  Both siblings create brand-new
    tables, so ``create_all`` runs first and their helpers always short-circuit on
    ``checkfirst``.  ``create_all`` does NOT ALTER existing tables — it only creates
    missing ones — so for a database provisioned before B2.3 landed, the columns are
    absent until this migration runs.  On a fresh install ``create_all`` adds them
    via the ORM model and the ``ALTER`` statements below are no-ops (the idempotence
    guard skips them).

    Why three columns, why here.  The marker lives on ``session_slide_decks`` because
    it never needs to outlive the deck row.  ``spec_dirty_by`` is the identity
    decision: a sweeper tick has no HTTP request, so ``get_current_user()`` returns
    ``None`` and the Databricks client factory fails closed in production (SDR-4437
    HIGH-6 removed the SP fallback outside non-prod).  Recording the marker's author
    gives the arc review's write a real ``modified_by``, gives cost attribution a real
    user (PRD §8.1), and carries a permission provenance that was already checked on
    that human's route — with no new identity concept and no stored credential.
    ``spec_dirty_claimed_at`` is the storage slot for the worker lease: the sweeper
    claims a deck by writing this timestamp, and a later worker skips any deck where it
    is already set.  The column alone does not provide mutual exclusion — that requires
    a conditional ``UPDATE … WHERE id = ? AND spec_dirty_claimed_at IS NULL`` in the
    sweeper, where a rowcount of 0 means another worker already claimed the deck.  That
    write belongs to the sweeper implementation (a later PR), not to this schema.

    NOT deck presentation state: these columns are deliberately absent from
    ``get_slide_deck``'s returned dict.

    The partial index (PostgreSQL only) is also declared on the ORM model in
    ``src/database/models/session.py`` with both ``postgresql_where`` and
    ``sqlite_where`` so ``create_all`` emits it on fresh databases of either dialect.
    This helper creates it on already-provisioned PostgreSQL databases only.
    """
    from sqlalchemy import text

    # Reflect live columns; degrade gracefully if the table does not yet exist.
    try:
        cols = {c["name"] for c in inspector.get_columns("session_slide_decks", schema=schema)}
    except Exception:
        cols = set()

    if cols:
        qualified = _qual("session_slide_decks")
        for col_name, col_def in (
            ("spec_dirty_at", "TIMESTAMP NULL"),
            ("spec_dirty_by", "VARCHAR(255) NULL"),
            ("spec_dirty_claimed_at", "TIMESTAMP NULL"),
        ):
            if col_name not in cols:
                logger.info("Migration: adding %s to session_slide_decks", col_name)
                conn.execute(text(
                    f"ALTER TABLE {qualified} ADD COLUMN {col_name} {col_def}"
                ))

    # --- Partial index (PostgreSQL only) ---
    # SQLite: the ORM model's sqlite_where declaration already builds the index via
    # create_all on fresh databases; altering an existing SQLite DB to add a partial
    # index requires recreating the table, which is not worth doing here.
    if is_sqlite:
        return

    # Use a FRESH inspector: the shared one caches its reflection from before the
    # columns may have been added earlier in this same migration transaction.
    try:
        from sqlalchemy import inspect as sa_inspect
        insp = sa_inspect(conn)
        indexes = insp.get_indexes("session_slide_decks", schema=schema)
    except Exception:
        return  # table absent on this deploy

    if any(ix.get("name") == _SPEC_DIRTY_INDEX for ix in indexes):
        return  # already present

    logger.info("Migration: creating partial index %s on session_slide_decks", _SPEC_DIRTY_INDEX)
    try:
        with conn.begin_nested():
            conn.execute(text(
                f"CREATE INDEX {_SPEC_DIRTY_INDEX} "
                f"ON {_qual('session_slide_decks')} (spec_dirty_at) "
                f"WHERE spec_dirty_at IS NOT NULL"
            ))
    except Exception:
        logger.warning(
            "Migration: could not create %s; dirty-deck sweeper will fall back to a "
            "full-table scan until the index is created",
            _SPEC_DIRTY_INDEX,
            exc_info=True,
        )


def _migrate_chat_request_progress(conn, inspector, schema, _qual, is_sqlite) -> None:
    """Add ``progress_json`` and ``progress_seq`` to ``chat_requests`` (#319, idempotent).

    ``create_all`` adds both on a fresh install from the ORM model but never ALTERs
    an existing table, so for every database provisioned before #319 this helper is
    the only thing that adds them.  Both are nullable with no default: a request
    that predates the columns, a monolith turn and a pending request all read NULL,
    which the poll serves as ``turn_progress: null``.  TEXT/INTEGER on both
    dialects, matching ``result_json``.
    """
    from sqlalchemy import text

    try:
        cols = {c["name"] for c in inspector.get_columns("chat_requests", schema=schema)}
    except Exception:
        return
    if not cols:
        return
    qualified = _qual("chat_requests")
    for col_name, col_def in (
        ("progress_json", "TEXT NULL"),
        ("progress_seq", "INTEGER NULL"),
    ):
        if col_name not in cols:
            logger.info("Migration: adding %s to chat_requests", col_name)
            conn.execute(text(f"ALTER TABLE {qualified} ADD COLUMN {col_name} {col_def}"))


def _migrate_chat_request_measurement(
    conn, inspector, schema, _qual, is_sqlite
) -> None:
    """Add ``started_at`` and ``model_fault_kind`` to ``chat_requests`` (idempotent).

    ``create_all`` adds both on a fresh install but never ALTERs an existing
    table.  Both are nullable with no default: a request that predates them, a
    request never started, and a request that did not fail on a model fault all
    read NULL.
    """
    from sqlalchemy import text

    try:
        cols = {c["name"] for c in inspector.get_columns("chat_requests", schema=schema)}
    except Exception:
        return
    if not cols:
        return
    qualified = _qual("chat_requests")
    for col_name, col_def in (
        ("started_at", "TIMESTAMP NULL"),
        ("model_fault_kind", "VARCHAR(32) NULL"),
    ):
        if col_name not in cols:
            logger.info("Migration: adding %s to chat_requests", col_name)
            conn.execute(text(f"ALTER TABLE {qualified} ADD COLUMN {col_name} {col_def}"))


def _migrate_generation_snapshots(conn, schema: str | None = None) -> None:
    """Ensure the ``generation_snapshots`` table exists (idempotent, dialect-safe).

    Driven from the ORM metadata via ``Table.create(checkfirst=True)``, like
    :func:`_migrate_graph_checkpoints`, so it emits no raw SQL and takes
    ``(conn, schema)``.  On a fresh install ``create_all`` has already made the
    table and this is a no-op; it earns its keep on databases provisioned before
    the interrupt-generation feature.
    """
    from src.database.models.generation_snapshot import GenerationSnapshot

    table = GenerationSnapshot.__table__
    # Match init_db()'s schema handling (mutates the shared Table.schema, as the
    # sibling helpers do); guarded so it stays a no-op on repeat.
    if schema and table.schema is None:
        table.schema = schema
    table.create(bind=conn, checkfirst=True)

    logger.info("Migration: generation_snapshots table ensured")


def _migrate_generation_snapshot_htmlit(conn, inspector, schema, _qual, is_sqlite) -> None:
    """Add ``generation_snapshots.htmlit_deck_json`` (nullable, idempotent).

    The inspector predates :func:`_migrate_generation_snapshots`, so on an install
    that just got the table it sees none; ``create_all``'s model already carries
    the column there, and returning is right.
    """
    from sqlalchemy import text

    try:
        cols = {c["name"] for c in inspector.get_columns("generation_snapshots", schema=schema)}
    except Exception:
        return
    if not cols or "htmlit_deck_json" in cols:
        return
    logger.info("Migration: adding htmlit_deck_json to generation_snapshots")
    conn.execute(
        text(f"ALTER TABLE {_qual('generation_snapshots')} ADD COLUMN htmlit_deck_json TEXT NULL")
    )


def _migrate_session_htmlit_decks(conn, schema: str | None = None) -> None:
    """Ensure the ``session_htmlit_decks`` table exists (idempotent, dialect-safe).

    ``create_all`` makes it on a fresh install; this earns its keep on databases
    provisioned before html-it decks.
    """
    from src.database.models.htmlit_deck import HtmlitDeck

    table = HtmlitDeck.__table__
    if schema and table.schema is None:
        table.schema = schema
    table.create(bind=conn, checkfirst=True)
    logger.info("Migration: session_htmlit_decks table ensured")


def _migrate_generation_rollback_columns(
    conn, inspector, schema, _qual, is_sqlite
) -> None:
    """Add ``user_sessions.processing_request_id`` and ``chat_requests.rollback_outcome``.

    ``create_all`` never ALTERs an existing table, so for databases provisioned
    before interrupt-generation this helper is the only thing that adds them.
    Both are nullable with no default (idempotent).
    """
    from sqlalchemy import text

    for table_name, col_name, col_def in (
        ("user_sessions", "processing_request_id", "VARCHAR(64) NULL"),
        ("chat_requests", "rollback_outcome", "VARCHAR(32) NULL"),
    ):
        try:
            cols = {c["name"] for c in inspector.get_columns(table_name, schema=schema)}
        except Exception:
            continue
        if not cols or col_name in cols:
            continue
        logger.info("Migration: adding %s to %s", col_name, table_name)
        conn.execute(
            text(f"ALTER TABLE {_qual(table_name)} ADD COLUMN {col_name} {col_def}")
        )


def _migrate_session_slide_speaker_notes(
    conn, inspector, schema, _qual, is_sqlite
) -> None:
    """Add ``speaker_notes`` and ``speaker_notes_source`` to ``session_slides`` (idempotent).

    ``create_all`` adds both on a fresh install from the ORM model but never ALTERs
    an existing table.  Both are nullable with no default: a slide that predates
    the columns reads NULL, which both read paths serve as empty notes.
    """
    from sqlalchemy import text

    try:
        cols = {c["name"] for c in inspector.get_columns("session_slides", schema=schema)}
    except Exception:
        return
    if not cols:
        return
    qualified = _qual("session_slides")
    for col_name, col_def in (
        ("speaker_notes", "TEXT NULL"),
        ("speaker_notes_source", "VARCHAR(16) NULL"),
        ("talk_track", "TEXT NULL"),
        ("talk_track_source", "VARCHAR(16) NULL"),
    ):
        if col_name not in cols:
            logger.info("Migration: adding %s to session_slides", col_name)
            conn.execute(text(f"ALTER TABLE {qualified} ADD COLUMN {col_name} {col_def}"))


#: The two retired per-profile prompt-override columns on ``config_prompts``.
#: Prompts are assembled from ``src.core.prompt_modules``; a per-profile override no
#: longer takes effect, and the ORM declarations were removed in the task before this
#: one (see ``src/database/models/prompts.py``).
_RETIRED_CONFIG_PROMPT_COLUMNS = ("system_prompt", "slide_editing_instructions")


def _migrate_drop_config_prompt_columns(
    conn, inspector, schema, _qual, is_sqlite
) -> None:
    """Drop the two retired override columns from ``config_prompts`` (idempotent).

    Removes ``system_prompt`` and ``slide_editing_instructions``. Unlike
    :func:`_migrate_graph_checkpoints` and :func:`_migrate_deck_reviews` — which
    create brand-new tables that ``create_all`` has already made in production, so
    their helpers short-circuit there — this helper is the ONLY thing that removes
    these columns from an already-provisioned database. ``create_all`` creates
    missing TABLES; it neither alters nor drops, so it cannot retire a column. On a
    fresh database the columns were never created (the ORM no longer declares them)
    and the presence guard below makes this a no-op.

    WHY IT MUST RUN HERE, AND MUST NOT BE MOVED LATER IN STARTUP. Both columns are
    ``Text NOT NULL`` with NO DEFAULT, and the ORM declarations are gone, so nothing
    supplies a value any more: on a database that still HAS them, every profile
    insert raises ``IntegrityError: NOT NULL constraint failed:
    config_prompts.system_prompt`` on SQLite, and ``IntegrityError
    (psycopg2.errors.NotNullViolation) null value in column "system_prompt"`` on
    PostgreSQL — both measured, the latter against local PostgreSQL 14.20 on a
    throwaway database. The drop therefore has to happen
    before anything creates a profile. Inside ``_run_migrations`` it does:
    ``_run_migrations`` is reached from :func:`init_db`, which
    ``run.py::init_database`` calls before ``seed_defaults()``. Relocating this step
    to any point after seeding would fail on the first boot against an existing
    database. (The companion blob strip, ``src.core.strip_retired_prompt_keys``, is
    a different step and deliberately runs LAST in ``init_database``; the two
    orderings hold simultaneously.)

    A failed DROP is deliberately NOT swallowed. If the columns survive, every
    profile insert on that database is broken, so a loud ``SystemExit(1)`` at
    startup is better than a boot that looks healthy and then 500s on the first
    profile write.

    ``is_sqlite`` is accepted for the five-argument house signature and is
    deliberately unused: ``ALTER TABLE … DROP COLUMN`` is valid on PostgreSQL and on
    SQLite >= 3.35 (this environment ships 3.51.0), and neither column is indexed,
    which is the one case SQLite refuses. Schema qualification comes from ``_qual``
    like every other raw-SQL helper in this module.
    """
    from sqlalchemy import text

    # Reflect live columns; degrade gracefully if the table does not yet exist. The
    # shared inspector is safe here: no earlier step in _run_migrations reflects or
    # alters config_prompts, so this reflection is read fresh inside the migration
    # transaction rather than from a stale cache.
    try:
        cols = {c["name"] for c in inspector.get_columns("config_prompts", schema=schema)}
    except Exception:
        cols = set()

    for col_name in _RETIRED_CONFIG_PROMPT_COLUMNS:
        if col_name in cols:
            logger.info("Migration: dropping config_prompts.%s", col_name)
            conn.execute(text(
                f"ALTER TABLE {_qual('config_prompts')} DROP COLUMN {col_name}"
            ))


def _migrate_design_system_tables(conn, schema: str | None = None) -> None:
    """Create the additive design-system tables (idempotent, dialect-safe).

    Design System Library. Adds five NEW tables — ``design_system``,
    ``design_system_asset``, ``design_system_token``, ``design_system_file``,
    ``design_system_template`` — without touching ``slide_style_library`` or any
    existing table, so the current slide-style prompt path is unaffected.
    ``design_system_file`` (v1 Phase 1) retains bundle source files + path
    references, and ``design_system_template`` (v1 Phase 4) makes templates
    individually addressable; both are created AFTER their parents so their
    foreign keys to ``design_system`` and ``design_system_asset`` resolve.

    ``Base.metadata.create_all()`` (run first in ``init_db``) already creates these
    on fresh installs; this hand-rolled step guarantees they also exist on
    already-provisioned Lakebase/Postgres databases and lets the migration be
    exercised on its own. Creation is driven from the ORM metadata via
    ``Table.create(checkfirst=True)`` — a single source of truth for the schema,
    idempotent (a no-op when the table exists) and correctly compiled for both
    PostgreSQL/Lakebase and the SQLite used in tests. Parent tables are created
    first so the child foreign keys resolve.
    """
    from src.database.models.design_system import (
        DesignSystem,
        DesignSystemAsset,
        DesignSystemFile,
        DesignSystemTemplate,
        DesignSystemToken,
    )

    for model in (
        DesignSystem,
        DesignSystemAsset,
        DesignSystemToken,
        DesignSystemFile,
        DesignSystemTemplate,
    ):
        table = model.__table__
        # Match init_db()'s schema handling so a qualified deployment creates the
        # tables in the Lakebase schema; guarded so it stays a no-op on repeat.
        # NOTE: this mutates the module-global Table.schema on the shared ORM
        # metadata — intentional, and identical to what init_db() already does.
        if schema and table.schema is None:
            table.schema = schema
        table.create(bind=conn, checkfirst=True)

    logger.info("Migration: design_system tables ensured")


def _migrate_design_system_soft_delete(conn, inspector, schema, _qual, is_sqlite) -> None:
    """Add ``is_active`` to ``design_system`` for Phase-3 soft-delete (idempotent).

    Phase 3 introduces soft-delete on design systems, mirroring
    ``slide_style_library.is_active``. ``Base.metadata.create_all()`` adds the
    column on fresh installs, but it does NOT alter an already-provisioned
    ``design_system`` table (created by an earlier Phase 1/2 deploy). This
    hand-rolled ALTER backfills it. Defaults to TRUE so every existing design
    system remains visible/usable. Column existence is probed with the inspector
    passed from ``_run_migrations`` (or a fresh one when called standalone);
    ``get_columns`` reflects the live table even when it was created earlier in
    this same migration transaction.
    """
    from sqlalchemy import inspect, text

    insp = inspector or inspect(conn)
    try:
        cols = {c["name"] for c in insp.get_columns("design_system", schema=schema)}
    except Exception:
        return
    if not cols or "is_active" in cols:
        return

    logger.info("Migration: adding is_active column to design_system")
    conn.execute(text(
        f"ALTER TABLE {_qual('design_system')} ADD COLUMN is_active BOOLEAN DEFAULT TRUE NOT NULL"
    ))


def _migrate_design_system_template_default(
    conn, inspector, schema, _qual, is_sqlite
) -> None:
    """Add ``is_default`` to ``design_system_template`` (idempotent).

    ``Base.metadata.create_all()`` adds the column on fresh installs but does not
    alter a ``design_system_template`` table provisioned by an earlier deploy.
    Defaults to FALSE and seeds nothing: which template is a system's default is
    an admin choice, so no existing system gains one by migration.
    """
    from sqlalchemy import inspect, text

    insp = inspector or inspect(conn)
    try:
        cols = {
            c["name"]
            for c in insp.get_columns("design_system_template", schema=schema)
        }
    except Exception:
        return
    if not cols or "is_default" in cols:
        return

    logger.info("Migration: adding is_default column to design_system_template")
    conn.execute(text(
        f"ALTER TABLE {_qual('design_system_template')} "
        "ADD COLUMN is_default BOOLEAN DEFAULT FALSE NOT NULL"
    ))


def _migrate_design_system_font_mapping(conn, inspector, schema, _qual, is_sqlite) -> None:
    """Add ``font_mapping_json`` to ``design_system`` (v1 Phase 1, idempotent).

    v1 Phase 1 stores a normalized font mapping (manifest ``fonts[]`` /
    ``brandFonts[]`` -> family/weight/style + token linkage) on the parent record.
    ``Base.metadata.create_all()`` adds the column on fresh installs, but does NOT
    alter a ``design_system`` table provisioned by an earlier deploy; this
    hand-rolled ALTER backfills it. The column is nullable (a bundle may declare
    no fonts) so no default/backfill value is required. Column existence is probed
    with the inspector passed from ``_run_migrations`` (or a fresh one when called
    standalone). Dialect-safe: ``JSONB`` on PostgreSQL/Lakebase, ``JSON`` (TEXT
    affinity) on the SQLite used in tests — matching the model's ``with_variant``
    column and the existing ``agent_config JSON`` migration.
    """
    from sqlalchemy import inspect, text

    insp = inspector or inspect(conn)
    try:
        cols = {c["name"] for c in insp.get_columns("design_system", schema=schema)}
    except Exception:
        return
    if not cols or "font_mapping_json" in cols:
        return

    col_type = "JSON" if is_sqlite else "JSONB"
    logger.info("Migration: adding font_mapping_json column to design_system")
    conn.execute(text(
        f"ALTER TABLE {_qual('design_system')} ADD COLUMN font_mapping_json {col_type} NULL"
    ))


def _migrate_widen_token_name(conn, inspector, schema, _qual, is_sqlite) -> None:
    """RETIRED no-op: ``design_system_token.name`` 100 -> 255, superseded by TEXT.

    This once issued ``ALTER COLUMN name TYPE VARCHAR(255)`` for the
    zero-token-loss requirement (a name over 100 characters failed the ENTIRE
    bundle import, costing every other token in it). 255 was then reopened by a
    longer real string, and :func:`_migrate_uncap_brand_text_columns` removed the
    bound instead of moving it again. ``TEXT`` is strictly wider than VARCHAR(255),
    so there is no longer any state from which this migration's target is an
    improvement — it can only NARROW a column the newer migration widened.

    It did exactly that, because its skip guard read ``length is None`` — the
    signature of an unbounded ``TEXT`` column, i.e. the WIDEST possible state — as
    "no width yet, needs widening". Two concrete failures on PostgreSQL 14:

    1. The schema OSCILLATED instead of converging. A fresh ``create_all``
       database starts at ``text``; run 1 narrowed it to ``varchar(255)``; the
       uncap migration then converted it back on run 2, and so on. (The uncap
       migration could not repair it within the SAME run because it read column
       types from the shared inspector, whose reflection cache still described the
       pre-ALTER state, so it skipped those columns as "already unbounded".)
    2. Worse, it could HARD-FAIL STARTUP. Once a token longer than 255 characters
       existed — which is the entire point of the uncap migration — the narrowing
       ALTER raised ``StringDataRightTruncation``, and because the SAVEPOINT here
       was not wrapped in a try/except, the error escaped and aborted the single
       transaction that carries EVERY migration. A database holding legitimate
       brand data could not boot.

    So the function is retired to a no-op rather than repaired: a widener whose
    target is now ``TEXT`` must never fire. It is kept (as is its call site's
    comment) so this history is discoverable, and because deleting a migration
    function that historical databases' logs refer to loses that thread. The
    SQLite contract it always had is unchanged and still asserted by tests: length
    is unenforced there, so there was never anything to do.

    Convergence on every dialect is now owned solely by
    :func:`_migrate_uncap_brand_text_columns`, which re-reads the LIVE column type
    per column and is a true fixpoint.
    """
    return


def _migrate_widen_token_group(conn, inspector, schema, _qual, is_sqlite) -> None:
    """RETIRED no-op: ``design_system_token.group`` 50 -> 255, superseded by TEXT.

    Retired for exactly the reasons given in :func:`_migrate_widen_token_name` —
    same oscillation, same potential startup abort, same superseding migration.
    ``design_system_token.group`` is in :data:`_BRAND_TEXT_COLUMNS`, so its
    conversion to unbounded ``TEXT`` is guaranteed there instead.
    """
    return


#: Every FREE-FORM BRAND TEXT column, as ``(table, column)``. Converted to
#: unbounded ``TEXT`` by :func:`_migrate_uncap_brand_text_columns`.
#:
#: Deliberately EXCLUDED, because they are not brand text and an unbounded enum
#: column would be a defect rather than a feature: ``design_system_asset.kind``/
#: ``.mime``, ``design_system_file.kind``/``.mime`` (importer-classified enums and
#: derived media types) and ``design_system.created_by``/``.updated_by`` (platform
#: identity strings). The per-asset / per-bundle BYTE limits are untouched — they
#: are OOM guards, not brand-data limits.
_BRAND_TEXT_COLUMNS: tuple[tuple[str, str], ...] = (
    ("design_system", "name"),
    ("design_system_token", "group"),
    ("design_system_token", "name"),
    ("design_system_token", "value"),
    ("design_system_asset", "filename"),
    ("design_system_file", "path"),
    ("design_system_template", "name"),
    ("design_system_template", "entry_path"),
)


def _migrate_uncap_brand_text_columns(
    conn, inspector, schema, _qual, is_sqlite
) -> None:
    """Convert every free-form BRAND TEXT column to unbounded ``TEXT``.

    A length cap on a field the BRAND authors turns the brand away, and because a
    bundle import is ONE request, a single over-length string failed the WHOLE
    import — costing every other token in the bundle. Two earlier migrations raised
    caps (``design_system_token.name`` 100 -> 255,  ``.group`` 50 -> 255) and each
    was reopened by a longer real-world string, because the NUMBER was never the
    problem. This removes the bound instead of moving it, for every such column at
    once (:data:`_BRAND_TEXT_COLUMNS`).

    Superseding, not duplicating, the two widen migrations: they still run first and
    stay correct (a VARCHAR(50) -> VARCHAR(255) -> TEXT sequence is valid and each
    step is individually idempotent), and they are kept so a database that has only
    ever run the older code still reaches a sane intermediate state.

    Idempotent: each column's current type is probed and skipped when it already has
    no length, so repeated runs — and a run on a fresh ``create_all`` database, where
    the ORM already declares ``Text`` — are no-ops.

    Dialect behaviour, deliberately not papered over:

    - PostgreSQL / Lakebase (the real target): ``ALTER COLUMN TYPE TEXT`` from
      ``VARCHAR(n)`` is a no-rewrite change — ``text`` and ``varchar`` share a
      storage representation, so Postgres only updates the catalog. Existing values
      are preserved exactly; ``text`` has no length limit to violate.
      ``design_system.name`` is covered by a unique index — the PARTIAL
      ``uq_design_system_name_active``, see
      :func:`_migrate_design_system_partial_name_index` — which is unaffected: a
      unique btree index over ``text`` is normal, bounded only by the ~2704-byte
      index-tuple maximum that a design-system name does not approach. If one ever
      did, the INSERT would fail loudly rather than truncate — so no prefix or
      expression index is introduced, and the product's name-uniqueness rule is
      kept.
    - SQLite (tests only): declared VARCHAR length is NOT ENFORCED and
      ``ALTER COLUMN TYPE`` does not exist, so this returns early exactly like the
      two widen migrations. A 1000-character value already round-trips there, which
      is why the meaningful SQLite assertion is the end-to-end round trip and the
      ORM declaration rather than the column type.

    Each ALTER is wrapped in its OWN SAVEPOINT so one failure (e.g. insufficient
    privileges on a locked-down deploy, or an inherited foreign-owned table on a
    copy-on-write branch fork) cannot poison the outer migration transaction or
    prevent the remaining columns from being converted.
    """
    from sqlalchemy import inspect, text

    if is_sqlite:
        # Length is unenforced here; see the docstring. Nothing to do.
        return

    for table_name, column_name in _BRAND_TEXT_COLUMNS:
        # Reflect with a FRESH inspector per column, deliberately NOT the shared one
        # ``_run_migrations`` threads through: an inspector caches its reflection,
        # so a shared one answers with the schema as it was when first read. That
        # staleness is not hypothetical — it is why this migration used to SKIP the
        # two ``design_system_token`` columns that ran right before it, leaving them
        # narrowed. Deciding on a live read is what makes this a true fixpoint from
        # any starting state.
        try:
            columns = {
                c["name"]: c
                for c in inspect(conn).get_columns(table_name, schema=schema)
            }
        except Exception:
            continue  # table absent on this deploy
        column = columns.get(column_name)
        if column is None:
            continue
        current_length = getattr(column.get("type"), "length", None)
        if current_length is None:
            continue  # already unbounded TEXT

        logger.info(
            "Migration: converting %s.%s to TEXT (was length %s)",
            table_name,
            column_name,
            current_length,
        )
        try:
            with conn.begin_nested():
                # ``group`` is a SQL reserved word; quote every identifier so the
                # statement is correct for any column in the list.
                conn.execute(text(
                    f"ALTER TABLE {_qual(table_name)} "
                    f'ALTER COLUMN "{column_name}" TYPE TEXT'
                ))
        except Exception:
            logger.warning(
                "Migration: could not convert %s.%s to TEXT; it keeps its current "
                "width and the remaining columns are still converted",
                table_name,
                column_name,
                exc_info=True,
            )


#: Name of the partial unique index that scopes design-system name uniqueness to
#: LIVE rows. Must match the ``Index(...)`` declared in
#: ``src/database/models/design_system.py`` — ``create_all`` builds it under this
#: name on fresh installs and this migration builds it under the same name on
#: already-provisioned ones, so the two paths converge on one schema.
_DS_NAME_ACTIVE_INDEX = "uq_design_system_name_active"



def _migrate_design_system_partial_name_index(
    conn, inspector, schema, _qual, is_sqlite
) -> None:
    """Scope ``design_system.name`` uniqueness to LIVE rows (idempotent).

    ``design_system.name`` originally carried a whole-table UNIQUE constraint. That
    made the soft delete leak the name PERMANENTLY: ``DELETE`` tombstones the row
    (``is_active = False``), the list endpoint hides it, and the tombstone then held
    its name against every subsequent import — a name the user could no longer see,
    delete, or reuse. The reported symptom was an unfixable
    "A design system named 'X' already exists (id=N)" on re-importing a corrected
    bundle under the name the user had just deleted.

    Filtering only the application-side name pre-checks would NOT have fixed it: it
    converts the clean 409 into an ``IntegrityError`` at commit, i.e. an HTTP 500 on
    a legitimate upload. The uniqueness RULE itself is what was wrong, so this
    replaces the whole-table constraint with a PARTIAL unique index over
    ``WHERE is_active``. Tombstones are then unconstrained — many may share one name,
    which is what lets a delete/re-import cycle repeat indefinitely instead of
    working exactly once — while two LIVE rows still cannot.

    Ordering is deliberate: the replacement index is CREATED FIRST and the old
    constraint is dropped ONLY IF that succeeded. The database is therefore never
    left with no uniqueness enforcement at all — including on a database where the
    constraint was already dropped but duplicate live names somehow exist, in which
    case the CREATE fails, the DROP is skipped, and the existing constraint stays.

    Idempotent: returns early once the partial index is present, so repeat startups
    and a fresh ``create_all`` database (where the ORM already declares the index)
    are both no-ops. Each statement runs in its OWN SAVEPOINT so a failure — e.g.
    insufficient privileges on a locked-down deploy, or an inherited foreign-owned
    table on a copy-on-write branch fork — cannot poison the outer migration
    transaction.

    Discovery, not assumption: the old constraint's name is REFLECTED rather than
    hardcoded to Postgres's ``design_system_name_key`` default, and both shapes are
    handled — a UNIQUE *constraint* (what a column-level ``unique=True`` emits, and
    what needs ``DROP CONSTRAINT``) and a bare unique *index* (which needs
    ``DROP INDEX``).

    No-op on SQLite. It is not a deployment target (``_get_database_url`` only ever
    returns PostgreSQL unless ``DATABASE_URL`` is set explicitly), and the tests
    build their schema with ``create_all``, which emits the partial index directly —
    SQLite has supported partial indexes since 3.8, so the unit suite exercises the
    SAME rule as Lakebase. An explicitly-configured pre-existing SQLite file would
    keep its inline table-level UNIQUE, which SQLite cannot drop without rebuilding
    the table; rebuilding a table of brand blobs is not worth doing for a
    configuration nothing deploys, so it is left alone rather than silently rewritten.
    """
    from sqlalchemy import inspect, text

    if is_sqlite:
        return

    # Reflect LIVE, with a fresh inspector: the shared one caches its reflection
    # from before the design_system table may have been created earlier in this same
    # migration transaction.
    try:
        insp = inspect(conn)
        indexes = insp.get_indexes("design_system", schema=schema)
        unique_constraints = insp.get_unique_constraints("design_system", schema=schema)
    except Exception:
        return  # table absent on this deploy

    if any(ix.get("name") == _DS_NAME_ACTIVE_INDEX for ix in indexes):
        return  # already scoped

    logger.info(
        "Migration: scoping design_system.name uniqueness to active rows (%s)",
        _DS_NAME_ACTIVE_INDEX,
    )
    try:
        with conn.begin_nested():
            conn.execute(text(
                f"CREATE UNIQUE INDEX {_DS_NAME_ACTIVE_INDEX} "
                f'ON {_qual("design_system")} (name) WHERE is_active'
            ))
    except Exception:
        logger.warning(
            "Migration: could not create %s; design_system.name keeps its existing "
            "whole-table uniqueness and a soft-deleted name stays reserved",
            _DS_NAME_ACTIVE_INDEX,
            exc_info=True,
        )
        return

    # Only now is it safe to remove the whole-table rule the new index replaces.
    # A column-level ``unique=True`` emits a UNIQUE CONSTRAINT; some databases may
    # instead carry a bare unique index. Drop whichever is actually there, and only
    # when it covers exactly ``(name)`` — a composite unique over more columns is a
    # different rule this migration has no business removing.
    for constraint in unique_constraints:
        if list(constraint.get("column_names") or []) != ["name"]:
            continue
        name = constraint.get("name")
        if not name:
            continue
        try:
            with conn.begin_nested():
                conn.execute(text(
                    f'ALTER TABLE {_qual("design_system")} DROP CONSTRAINT "{name}"'
                ))
            logger.info("Migration: dropped whole-table unique constraint %s", name)
        except Exception:
            logger.warning(
                "Migration: could not drop unique constraint %s; a soft-deleted "
                "design-system name stays reserved until it is removed",
                name,
                exc_info=True,
            )

    constraint_names = {c.get("name") for c in unique_constraints}
    for index in indexes:
        if not index.get("unique") or list(index.get("column_names") or []) != ["name"]:
            continue
        name = index.get("name")
        # A constraint-backing index is dropped with its constraint above; issuing
        # DROP INDEX for it would fail.
        if not name or name in constraint_names:
            continue
        try:
            with conn.begin_nested():
                qualified = f'"{schema}"."{name}"' if schema else f'"{name}"'
                conn.execute(text(f"DROP INDEX {qualified}"))
            logger.info("Migration: dropped whole-table unique index %s", name)
        except Exception:
            logger.warning(
                "Migration: could not drop unique index %s; a soft-deleted "
                "design-system name stays reserved until it is removed",
                name,
                exc_info=True,
            )


_DATABRICKS_INSTALL_BACKFILL = "databricks_install_marker_backfill_v1"
_DATABRICKS_BRAND_STYLE = "Databricks Brand"
# Both seeders (init_default_profile.py and scripts/init_database.py) write created_by
# "system". The settings API stores the caller's identity, so only a seeded row has it.
_SEEDED_STYLE_CREATOR = "system"


def _backfill_databricks_install_marker(conn, inspector, schema, _qual, is_sqlite) -> None:
    """Set the Databricks-install marker on an install made before the marker existed.

    The "Databricks Brand" slide style is seeded only with the Databricks defaults, so
    its row marks an internal install. Each boot checks until the marker is set. Once it
    is set, by the deploy flag or by this step, the migration is recorded and the check
    stops, so an admin who later clears the marker is not overridden. A boot with no
    style row records nothing and checks again next boot. Any failure rolls back only
    this step and is logged; startup carries on.
    """
    from sqlalchemy import inspect, text

    outer = None
    try:
        outer = conn.begin_nested()
        insp = inspect(conn)
        applied = _data_migration_applied(
            conn, insp, schema, _qual, _DATABRICKS_INSTALL_BACKFILL
        )
        if applied:
            outer.commit()
            return
        from src.services import workspace_settings

        if not insp.has_table("workspace_settings", schema=schema):
            outer.commit()
            return
        marked = workspace_settings.databricks_install(conn, schema)
        if (
            not marked
            and insp.has_table("slide_style_library", schema=schema)
            and conn.execute(
                text(
                    f"SELECT 1 FROM {_qual('slide_style_library')} "
                    "WHERE name = :n AND created_by = :c"
                ),
                {"n": _DATABRICKS_BRAND_STYLE, "c": _SEEDED_STYLE_CREATOR},
            ).first()
        ):
            workspace_settings.record_databricks_install(conn, schema)
            marked = True
            logger.info("Migration: set the Databricks-install marker from the Databricks Brand style")
        # Record only once the marker is set. Until then the next boot checks again.
        if marked and applied is False:
            _record_data_migration(conn, _qual, _DATABRICKS_INSTALL_BACKFILL)
        outer.commit()
    except Exception:
        try:
            if outer is not None and outer.is_active:
                outer.rollback()
        except Exception:
            logger.debug("Databricks-install back-fill: savepoint rollback failed", exc_info=True)
        logger.exception("Databricks-install marker back-fill failed; startup continues")


def _seed_htmlit_design_system(conn, inspector, schema, _qual, is_sqlite) -> None:
    """Seed the built-in html-it design system, once, and make it the org default only
    on a Databricks install.

    The row is always seeded, but it becomes the default only when the Databricks-install
    marker is set (``workspace_settings.databricks_install``) AND no other design system is
    an active default. An install without the marker keeps its current default, or has
    none, and never has one replaced. The seed never runs again after it has run
    (data_migrations), and never while any row it made exists, active or soft-deleted.
    With no data_migrations table (a hand-built schema;
    create_all always makes it), a HARD delete of the row means the next boot seeds it
    again. Any failure rolls back only this seed and is logged; startup carries on.

    The row is identified by ``created_by = htmlit_deck.CREATED_BY`` alone. Its name
    is the first of ``htmlit_deck.SEED_NAMES`` that no LIVE design system holds (the
    live-name partial unique index decides, one SAVEPOINT per attempt).
    """
    from sqlalchemy import inspect, text
    from sqlalchemy.exc import IntegrityError
    from src.database.models.design_system import DesignSystem
    from src.services import htmlit_deck as h

    outer = None
    try:
        outer = conn.begin_nested()
        # A FRESH inspector, as the other data migrations here use: the shared one's
        # reflection cache predates anything created earlier in this transaction.
        insp = inspect(conn)
        applied = _data_migration_applied(conn, insp, schema, _qual, h.SEED_MIGRATION)
        if applied:
            outer.commit()
            return
        exists = conn.execute(
            text(f"SELECT 1 FROM {_qual('design_system')} WHERE created_by = :c"),
            {"c": h.CREATED_BY},
        ).first()
        if exists:
            if applied is False:
                _record_data_migration(conn, _qual, h.SEED_MIGRATION)
            outer.commit()
            return
        table = DesignSystem.__table__
        # Match init_db()'s schema handling (it mutates the shared Table the same way).
        if schema and table.schema is None:
            table.schema = schema
        for name in h.SEED_NAMES:
            attempt = conn.begin_nested()
            try:
                new_id = conn.execute(
                    table.insert().values(
                        name=name,
                        description="html-it decks: whole HTML decks with builds, a presenter, and a runbook.",
                        manifest_json={"name": name, h.DECK_KIND_KEY: h.DECK_KIND},
                        published=True,
                        is_default=False,
                        is_active=True,
                        version=1,
                        created_by=h.CREATED_BY,
                        updated_by=h.CREATED_BY,
                    )
                ).inserted_primary_key[0]
                attempt.commit()
            except IntegrityError:
                attempt.rollback()  # the live-name index: try the next name
                logger.debug("html-it design system name %r is taken", name, exc_info=True)
                continue
            from sqlalchemy import select

            from src.services import workspace_settings

            active_default = conn.execute(
                select(table.c.id).where(
                    table.c.is_default == True,  # noqa: E712
                    table.c.is_active == True,  # noqa: E712
                    table.c.id != new_id,
                )
            ).first()
            make_default = (
                workspace_settings.databricks_install(conn, schema) and active_default is None
            )
            if make_default:
                conn.execute(table.update().where(table.c.id != new_id).values(is_default=False))
                conn.execute(table.update().where(table.c.id == new_id).values(is_default=True))
            if applied is False:
                _record_data_migration(conn, _qual, h.SEED_MIGRATION)
            outer.commit()
            logger.info(
                "Migration: seeded the built-in html-it design system (default: %s)", make_default
            )
            return
        outer.rollback()
        logger.warning(
            "html-it design system not seeded: every name is taken; the next boot tries again"
        )
    except Exception:
        try:
            if outer is not None and outer.is_active:
                outer.rollback()
        except Exception:
            logger.debug("html-it design system seed: savepoint rollback failed", exc_info=True)
        logger.exception(
            "html-it design system seed failed; startup continues, the next boot tries again"
        )


_HTMLIT_DEFAULT_ONCE = "htmlit_default_replace_once_v1"


def _replace_default_with_htmlit_once(conn, inspector, schema, _qual, is_sqlite) -> None:
    """On a Databricks install, make the html-it design system the org default ONE time,
    replacing whatever default is there.

    The seed (``_seed_htmlit_design_system``) never replaces an existing default, so a
    Databricks install made before html-it existed kept its old one. This step runs once,
    after the marker back-fill and the seed on the same boot, so a marker set by the deploy
    flag or by the back-fill both count. It is recorded in ``data_migrations``: an admin who
    later picks another default keeps it. An install without the marker is never touched
    and nothing is recorded, so the step waits for the marker.

    The replaced default stays active, so an admin can pick it again. A soft-deleted
    html-it row is an admin's choice: the step records itself and changes nothing. No
    html-it row yet (the seed failed this boot) records nothing, so the next boot tries
    again. With no data_migrations table (a hand-built schema) the step never runs.
    Any failure rolls back only this step and is logged; startup carries on.
    """
    from sqlalchemy import inspect, select

    from src.database.models.design_system import DesignSystem
    from src.services import htmlit_deck as h
    from src.services import workspace_settings

    outer = None
    try:
        outer = conn.begin_nested()
        insp = inspect(conn)
        applied = _data_migration_applied(conn, insp, schema, _qual, _HTMLIT_DEFAULT_ONCE)
        # No data_migrations table (a hand-built schema) means "once" cannot be recorded,
        # so the step never runs there rather than overriding an admin on every boot.
        if applied is not False or not workspace_settings.databricks_install(conn, schema):
            outer.commit()
            return
        table = DesignSystem.__table__
        if schema and table.schema is None:
            table.schema = schema
        row = conn.execute(
            select(table.c.id, table.c.is_active)
            .where(table.c.created_by == h.CREATED_BY)
            .order_by(table.c.id)
        ).first()
        if row is None:
            outer.commit()  # the seed has not made the row yet: the next boot tries again
            return
        htmlit_id, htmlit_active = row
        if htmlit_active:
            others = [
                r[0]
                for r in conn.execute(
                    select(table.c.id).where(
                        table.c.is_default == True,  # noqa: E712
                        table.c.id != htmlit_id,
                    )
                )
            ]
            is_default = conn.execute(
                select(table.c.is_default).where(table.c.id == htmlit_id)
            ).scalar()
            if others or not is_default:
                conn.execute(
                    table.update()
                    .where(table.c.id != htmlit_id, table.c.is_default == True)  # noqa: E712
                    .values(is_default=False)
                )
                conn.execute(
                    table.update().where(table.c.id == htmlit_id).values(is_default=True)
                )
                logger.info(
                    "Migration: html-it (id %s) replaced the org default design system %s",
                    htmlit_id,
                    others,
                )
        _record_data_migration(conn, _qual, _HTMLIT_DEFAULT_ONCE)
        outer.commit()
    except Exception:
        try:
            if outer is not None and outer.is_active:
                outer.rollback()
        except Exception:
            logger.debug("html-it default replacement: savepoint rollback failed", exc_info=True)
        logger.exception(
            "html-it default replacement failed; startup continues, the next boot tries again"
        )


def _reassign_new_objects_to_shared_owner(
    conn, is_sqlite: bool, owning_role: str = "tellr_app_owners"
) -> None:
    """Re-home objects this connection's role just created onto the shared owner.

    No-op on SQLite and when the owning role is absent (static-schema envs).
    Wrapped in a SAVEPOINT so a failure cannot poison the outer migration
    transaction. Idempotent: REASSIGN OWNED is a no-op when nothing is owned.
    """
    from sqlalchemy import text

    if is_sqlite:
        return
    exists = conn.execute(
        text("SELECT 1 FROM pg_roles WHERE rolname = :r"), {"r": owning_role}
    ).scalar()
    if not exists:
        return
    logger.info(f"Migration: reassigning new objects to shared owner {owning_role}")
    with conn.begin_nested():
        conn.execute(text(f'REASSIGN OWNED BY CURRENT_USER TO "{owning_role}"'))


def _ensure_llm_judge_backend_default(
    conn, table_name, qualified_table, schema, is_sqlite
) -> None:
    """Ensure config_profiles.llm_judge_backend has server default 'mlflow'.

    Idempotent and fork-safe. SQLite sets the default at column creation, so
    there is nothing to do there. On PostgreSQL, only issue the ALTER when the
    current default is NOT already 'mlflow' — re-issuing it on every startup is
    needless ownership-gated DDL that fails on a copy-on-write branch where the
    app's service principal does not own the inherited table, and (because the
    whole migration runs in one transaction) a swallowed failure would poison
    every later migration statement. Skipping when already-correct makes a
    same-schema branch a true no-op; the rare real backfill runs inside a
    SAVEPOINT so its failure is contained rather than aborting the outer
    transaction.
    """
    from sqlalchemy import text

    if is_sqlite:
        return

    current_default = None
    try:
        sql = (
            "SELECT column_default FROM information_schema.columns "
            "WHERE table_name = :t AND column_name = 'llm_judge_backend'"
        )
        params = {"t": table_name}
        if schema:
            sql += " AND table_schema = :s"
            params["s"] = schema
        current_default = conn.execute(text(sql), params).scalar()
    except Exception:
        current_default = None

    if current_default is not None and "mlflow" in str(current_default):
        return  # already correct — no DDL needed

    logger.info("Migration: setting llm_judge_backend server default to 'mlflow'")
    try:
        with conn.begin_nested():
            conn.execute(text(
                f"ALTER TABLE {qualified_table} ALTER COLUMN llm_judge_backend "
                "SET DEFAULT 'mlflow'"
            ))
    except Exception as ex:
        logger.debug(
            "Migration: skip llm_judge_backend server default alter: %s", ex
        )


def _migrate_image_assets_add_token(conn, inspector, schema, _qual, is_sqlite) -> None:
    """Add the unguessable ``token`` column to image_assets and backfill (SDR-4437 F-TM-7).

    The int PK is enumerable, so image reads now key on an opaque token. Fresh
    installs get the column via create_all(); existing tables need this ALTER +
    per-row backfill. Idempotent: gated on the column's absence.
    """
    import secrets

    from sqlalchemy import text

    table = "image_assets"
    try:
        cols = {c["name"] for c in inspector.get_columns(table, schema=schema)}
    except Exception:
        return
    if not cols or "token" in cols:
        return

    q = _qual(table)
    logger.info(f"Migration: adding token column to {table} (SDR-4437 F-TM-7)")
    # Add nullable first so the ALTER succeeds on a populated table.
    conn.execute(text(f"ALTER TABLE {q} ADD COLUMN token VARCHAR(64)"))

    # Backfill every existing row with a distinct unguessable token. Tokens are
    # minted here (secrets.token_urlsafe) but reach the database as ONE statement:
    # a per-row UPDATE loop took ~28 s for 3,408 images on a prod fork.
    row_ids = [r[0] for r in conn.execute(text(f"SELECT id FROM {q} WHERE token IS NULL")).fetchall()]
    tokens = [secrets.token_urlsafe(32) for _ in row_ids]
    if row_ids and is_sqlite:
        conn.execute(
            text(f"UPDATE {q} SET token = :tok WHERE id = :id"),
            [{"tok": tok, "id": row_id} for row_id, tok in zip(row_ids, tokens)],
        )
    elif row_ids:
        conn.execute(
            text(
                f"UPDATE {q} AS image SET token = backfill.token "
                "FROM unnest(CAST(:ids AS bigint[]), CAST(:tokens AS text[])) "
                "AS backfill(id, token) WHERE image.id = backfill.id"
            ),
            {"ids": row_ids, "tokens": tokens},
        )

    # Enforce uniqueness (and non-null on PostgreSQL, now that every row has a token).
    conn.execute(text(
        f"CREATE UNIQUE INDEX IF NOT EXISTS ix_image_assets_token ON {q} (token)"
    ))
    if not is_sqlite:
        conn.execute(text(f"ALTER TABLE {q} ALTER COLUMN token SET NOT NULL"))


#: Persistent (table, column) pairs whose stored text can carry an
#: ``{{image:<id>}}`` placeholder — the same field set ``substitute_deck_dict_images``
#: resolves at render time, but at their storage sites:
#:   * ``session_slide_decks.deck_json``  — the serialized deck dict (slides[].html,
#:     top-level css, in-dict html_content),
#:   * ``session_slide_decks.html_content`` — the separate full knitted HTML column,
#:   * ``slide_deck_versions.deck_json``  — savepoint snapshots, so a restored older
#:     version renders too.
#: All three are declared ``Column(Text)`` and no json/jsonb migration touches them,
#: so they are plain ``TEXT`` on BOTH SQLite and PostgreSQL/Lakebase — ``replace()``
#: applies directly with no jsonb cast. (Transient scratch such as
#: ``chat_requests.result_json`` is deliberately excluded — it is not persisted deck
#: state.)
_DECK_PLACEHOLDER_COLUMNS: tuple[tuple[str, str], ...] = (
    ("session_slide_decks", "deck_json"),
    ("session_slide_decks", "html_content"),
    ("slide_deck_versions", "deck_json"),
)


def _deck_columns_have_int_placeholder(conn, live_targets, _qual) -> bool:
    """SQLite only: does any target column hold a ``{{image:<digit>...`` placeholder?

    Gates the SQLite rewrite path, which maps every image row and so should not run
    over a database that has nothing to rewrite. Read-only and short-circuiting
    (``LIMIT 1``).

    ``GLOB`` has no ``+`` quantifier, so the pattern matches ``{{image:`` followed by
    a single digit. Deliberately BROAD — it can also match a token placeholder that
    happens to start with a digit, which at worst makes the idempotent rewrite run
    when it strictly need not. It never misses a real int placeholder, so
    correctness is preserved; SQLite is not a deployment target and its data is tiny.
    """
    from sqlalchemy import text

    for table_name, column_name in live_targets:
        stmt = text(f"SELECT 1 FROM {_qual(table_name)} WHERE {column_name} GLOB :pat LIMIT 1")
        if conn.execute(stmt, {"pat": "*{{image:[0-9]*"}).first() is not None:
            return True
    return False


#: ``data_migrations`` row recording that every stored deck's ``{{image:<int-id>}}``
#: placeholders have been rewritten to tokens. See
#: :func:`_migrate_rewrite_deck_image_placeholders`.
_DECK_IMAGE_PLACEHOLDER_REWRITE = "deck_image_placeholders_to_tokens"

#: PL/pgSQL helper the PostgreSQL rewrite creates, uses and drops in one migration
#: transaction. Lives in the app schema rather than ``pg_temp``: migrations already
#: create functions there, so it needs no privilege beyond what they use.
_IMAGE_REWRITE_FUNCTION = "tellr_rewrite_image_placeholders"

#: Rewrites one text value: a single regex pass finds the distinct ids it
#: references, and only those are replaced. ``__FUNCTION__`` / ``__IMAGE_ASSETS__``
#: are substituted with qualified names; there is no other templating, so the body
#: is written exactly as PostgreSQL sees it.
_IMAGE_REWRITE_FUNCTION_SQL = r"""
CREATE OR REPLACE FUNCTION __FUNCTION__(src text)
RETURNS text
LANGUAGE plpgsql
STABLE
AS $$
DECLARE
    image_id text;
    image_token text;
BEGIN
    FOR image_id IN
        SELECT DISTINCT m[1] FROM regexp_matches(src, '\{\{image:([0-9]+)\}\}', 'g') AS m
    LOOP
        -- Only an id's canonical decimal form names it (a literal replace never
        -- matched {{image:01}}), and the length cap keeps the cast inside bigint
        -- so an absurd id cannot abort the migration transaction.
        CONTINUE WHEN image_id !~ '^(0|[1-9][0-9]{0,17})$';
        SELECT token INTO image_token
        FROM __IMAGE_ASSETS__
        WHERE id = image_id::bigint AND token IS NOT NULL;
        IF FOUND THEN
            src := replace(src, '{{image:' || image_id || '}}', '{{image:' || image_token || '}}');
        END IF;
    END LOOP;
    RETURN src;
END;
$$
"""


def _data_migration_applied(conn, insp, schema, _qual, name: str) -> bool | None:
    """Has the one-time data migration *name* completed on this database?

    Returns None when the ``data_migrations`` table does not exist — a schema built
    by hand, which ``create_all`` (run before ``_run_migrations``) never leaves on a
    real deploy — so the caller runs the migration and skips recording it.
    """
    from sqlalchemy import text

    if not insp.has_table("data_migrations", schema=schema):
        return None
    return conn.execute(
        text(f"SELECT 1 FROM {_qual('data_migrations')} WHERE name = :name"),
        {"name": name},
    ).first() is not None


def _record_data_migration(conn, _qual, name: str) -> None:
    """Record that *name* completed, in the caller's (migration) transaction."""
    from sqlalchemy import text

    conn.execute(
        text(
            f"INSERT INTO {_qual('data_migrations')} (name, applied_at) "
            "VALUES (:name, CURRENT_TIMESTAMP) ON CONFLICT (name) DO NOTHING"
        ),
        {"name": name},
    )


def _rewrite_deck_image_placeholders_postgres(conn, live_targets, _qual) -> None:
    """One UPDATE per column; each matching row is rewritten by the PL/pgSQL helper."""
    from sqlalchemy import text

    function = _qual(_IMAGE_REWRITE_FUNCTION)
    conn.execute(text(
        _IMAGE_REWRITE_FUNCTION_SQL
        .replace("__FUNCTION__", function)
        .replace("__IMAGE_ASSETS__", _qual("image_assets"))
    ))
    for table_name, column_name in live_targets:
        result = conn.execute(
            text(
                f"UPDATE {_qual(table_name)} SET {column_name} = {function}({column_name}) "
                f"WHERE {column_name} ~ :int_placeholder"
            ),
            {"int_placeholder": r"\{\{image:[0-9]+\}\}"},
        )
        logger.info(
            "Migration: rewrote {{image:<id>}} placeholders to tokens in %d %s.%s "
            "row(s) (SDR-4437 F-TM-7)",
            result.rowcount,
            table_name,
            column_name,
        )
    conn.execute(text(f"DROP FUNCTION {function}(text)"))


def _rewrite_deck_image_placeholders_sqlite(conn, live_targets, _qual) -> None:
    """SQLite (tests, tiny data): one chained ``replace()`` per column over every image."""
    from sqlalchemy import text

    # No in-DB regex on SQLite; gate on any int placeholder (skips an
    # already-migrated DB) and map every image row.
    if not _deck_columns_have_int_placeholder(conn, live_targets, _qual):
        return
    rows = conn.execute(
        text(f"SELECT id, token FROM {_qual('image_assets')} WHERE token IS NOT NULL")
    ).fetchall()
    if not rows:
        return

    logger.info(
        "Migration: rewriting {{image:<id>}} deck placeholders to tokens for "
        "%d images across %d columns (SDR-4437 F-TM-7)",
        len(rows),
        len(live_targets),
    )
    # A single chained replace() over all (id -> token) pairs per column, so each
    # column is scanned ONCE, not once per image. The WHERE guard limits the pass to
    # rows that still hold a placeholder. Identifiers come from the hardcoded
    # _DECK_PLACEHOLDER_COLUMNS; every placeholder literal is a bound parameter.
    for table_name, column_name in live_targets:
        expr = column_name
        params: dict = {}
        for i, (image_id, token) in enumerate(rows):
            expr = f"replace({expr}, :o{i}, :n{i})"
            params[f"o{i}"] = f"{{{{image:{image_id}}}}}"
            params[f"n{i}"] = f"{{{{image:{token}}}}}"
        conn.execute(
            text(
                f"UPDATE {_qual(table_name)} SET {column_name} = {expr} "
                f"WHERE {column_name} LIKE :_guard"
            ),
            {**params, "_guard": "%{{image:%"},
        )


def _migrate_rewrite_deck_image_placeholders(conn, inspector, schema, _qual, is_sqlite) -> None:
    """Rewrite stored deck ``{{image:<int-id>}}`` placeholders to ``{{image:<token>}}`` (SDR-4437 F-TM-7).

    PR #237 switched the external image identifier from the enumerable int PK to
    an unguessable token, and ``substitute_image_placeholders`` now resolves
    ``{{image:<token>}}``. Decks saved BEFORE that change have ``{{image:<int-id>}}``
    baked into their stored HTML/JSON, so their embedded images would stop
    rendering. This one-time migration rewrites those placeholders in place, using
    the ``id -> token`` map that ``_migrate_image_assets_add_token`` (which runs just
    before this) has guaranteed exists on every image row.

    The string work stays IN THE DATABASE — Python only builds the SQL. Deck blobs
    are never pulled into the app to be regexed.

    Scale matters: prod holds thousands of image rows and thousands of decks with
    ~35 KB (up to ~430 KB) JSON blobs; on a prod fork ~10k rows (390 MB) carry a
    placeholder. Measured shapes, on that fork:

    - a per-``(id, token)`` loop of ``UPDATE ... LIKE`` — ~80 min;
    - one UPDATE per column with a ``replace()`` chained over the 549 referenced
      ids — 549 full scans of every matching blob, ~86 s, plus a separate regex
      scan to find the referenced ids;
    - **this one (PostgreSQL):** one UPDATE per column calling a PL/pgSQL helper
      (:data:`_IMAGE_REWRITE_FUNCTION_SQL`) that finds a row's distinct ids in one
      regex pass and replaces only those — ~11 s of scanning, measured against the
      chain's ~79 s on the same rows. The helper is created, used and dropped in
      this transaction.

    SQLite (tests, tiny data) has no in-DB regex or PL/pgSQL, so it keeps one
    chained ``replace()`` per column over every image, gated by
    :func:`_deck_columns_have_int_placeholder`.

    Recorded once done: a :data:`_DECK_IMAGE_PLACEHOLDER_REWRITE` row in
    ``data_migrations``, written in the same transaction, so every later boot skips
    this migration after one indexed lookup instead of regex-scanning every deck and
    version blob (~30 s cold on a prod fork). The presence of ``image_assets.token``
    is NOT that signal: tokens shipped (757ca1b3) five days before this rewrite
    (e0052bed), and an early version of the rewrite silently skipped (a94766cb), so a
    database can hold tokens and un-rewritten placeholders at once. Recording once is
    safe because nothing writes ``{{image:<int>}}`` any more: the image tools and API
    hand out ``ImageAsset.token``, and design-system assets use ``{{ds-asset:...}}``.

    Correctness:

    - **Every id in the row is rewritten.** The helper applies one ``replace()`` per
      distinct id the row references, in sequence, so a multi-image deck is fully
      rewritten. A single ``UPDATE ... FROM image_assets`` would apply only ONE
      arbitrary matched row per target row (half-rewriting multi-image decks);
      ``regexp_replace`` can't do the per-match id->token lookup.
    - **Prefix-safe.** The literal ``{{image:5}}`` (closing braces included) never
      matches inside ``{{image:51}}``, and a token (``[A-Za-z0-9_-]``) has no braces,
      so the order of the replaces is irrelevant — no id-prefix collision.
    - **Idempotent.** The per-``UPDATE`` guard restricts the pass to rows that still
      hold an int placeholder, and the completion record stops re-runs outright.
    - **No jsonb cast.** Every target column (:data:`_DECK_PLACEHOLDER_COLUMNS`) is
      ``TEXT`` on both backends, so ``replace()`` applies directly. Tokens are
      ``[A-Za-z0-9_-]`` (JSON-safe), so text-level replacement inside a JSON blob
      cannot corrupt its structure.
    - **Soft-deleted images included** (no ``is_active`` filter) — a deck may still
      reference an image that was later soft-deleted, and it must keep resolving.
    - **Unknown/hard-deleted ids** referenced by a deck have no image row, so their
      placeholder is left unchanged. So are non-canonical ids (``{{image:01}}``) and
      ids too long for ``bigint``, which the chained literal replace never matched.

    A no-op when ``image_assets`` (or its ``token`` column) or every target table is
    absent on a given deploy.
    """
    from sqlalchemy import inspect

    # Reflect the LIVE schema with a FRESH inspector, NOT the shared one that
    # _run_migrations threads through. _migrate_image_assets_add_token adds the
    # token column in this SAME transaction, and the shared inspector's reflection
    # cache predates that ALTER — so a cached read reports "no token column" and
    # this migration would return early, silently skipping the rewrite on every
    # fresh DB and every prod fork (where the column is added during this run).
    # This is the same reflection-cache staleness the design-system migrations in
    # this file avoid the same way (see _migrate_uncap_brand_text_columns).
    insp = inspect(conn)

    recorded = _data_migration_applied(
        conn, insp, schema, _qual, _DECK_IMAGE_PLACEHOLDER_REWRITE
    )
    if recorded:
        return

    # image_assets + its token column must exist (guaranteed by the prior migration
    # on any live deploy; guarded so this can be exercised standalone).
    try:
        image_cols = {c["name"] for c in insp.get_columns("image_assets", schema=schema)}
    except Exception:
        return
    if "token" not in image_cols:
        return

    # Only rewrite target tables/columns that actually exist on this deploy.
    live_targets: list[tuple[str, str]] = []
    for table_name, column_name in _DECK_PLACEHOLDER_COLUMNS:
        try:
            cols = {c["name"] for c in insp.get_columns(table_name, schema=schema)}
        except Exception:
            continue
        if column_name in cols:
            live_targets.append((table_name, column_name))
    if not live_targets:
        return

    if is_sqlite:
        _rewrite_deck_image_placeholders_sqlite(conn, live_targets, _qual)
    else:
        _rewrite_deck_image_placeholders_postgres(conn, live_targets, _qual)

    if recorded is not None:
        _record_data_migration(conn, _qual, _DECK_IMAGE_PLACEHOLDER_REWRITE)


#: The one place the precedence rule is written in SQL. ``$$``-quoted so the body
#: needs no escaping, and named after the rule rather than the tables, since both
#: ``agent_config`` columns share it.
_AGENT_CONFIG_PRECEDENCE_FUNCTION = "tellr_agent_config_precedence"

#: Trigger name, per table. Contains "agent_config" so the tests (and a human
#: reading ``pg_trigger``) can find every installation of the rule.
_AGENT_CONFIG_TRIGGER = "trg_agent_config_precedence"

#: Both columns the rule governs (``src/database/types.py``).
_AGENT_CONFIG_TABLES = ("user_sessions", "config_profiles")


def _migrate_agent_config_precedence_trigger(conn, inspector, schema, _qual, is_sqlite):
    """Enforce agent_config style precedence in the DATABASE (PostgreSQL only).

    ``NormalizedAgentConfig`` (``src/database/types.py``) is the primary enforcement
    and covers every writer that goes through a column object. RAW SQL does not:
    ``conn.execute(text("INSERT ..."))`` hands the statement to the driver as
    written, so no Python-side hook is positioned to intervene, and a both-set
    config reached real PostgreSQL intact. The database is the only place downstream
    of EVERY writer, so the rule is restated here as a ``BEFORE INSERT OR UPDATE``
    trigger.

    Same rule, same direction: DESIGN SYSTEM WINS, ``slide_style_id`` is set to
    NULL, and the row is stored. Deliberately NOT a ``RAISE`` — an exception here
    would be the 422 that already wedged every legacy both-set row on every save,
    one layer lower and harder to see. Only the contradiction is repaired; every
    other key, including ones no model knows about, is left exactly as written.

    IDEMPOTENT, and converging from ANY starting state. ``CREATE OR REPLACE
    FUNCTION`` plus ``DROP TRIGGER IF EXISTS`` then ``CREATE TRIGGER`` reaches the
    same end state whether the trigger is absent, present, or present in an older
    form — so a re-run is a no-op and an upgrade needs no version check. That
    property is the whole point: the two brand-text column migrations on this branch
    inferred "needs migrating" from a state their own predecessor produced, so they
    fought each other and the schema OSCILLATED between runs instead of converging
    (see :func:`_migrate_widen_token_name`).

    PER-ITEM CONTAINMENT. Every statement runs inside a SAVEPOINT and failures are
    logged, never raised. The whole migration run shares one transaction, so an
    escaping error would abort every LATER migration too — a database that merely
    lacks permission to create a trigger (a copy-on-write branch whose service
    principal does not own the inherited table) must still boot with the Python-side
    normalization doing its job.

    No-op on SQLite: the body is PL/pgSQL and SQLite has neither the language nor
    the JSON operators, so the SQLite suite is untouched.
    """
    if is_sqlite:
        return

    from sqlalchemy import text

    present = []
    for table in _AGENT_CONFIG_TABLES:
        try:
            cols = {c["name"] for c in inspector.get_columns(table, schema=schema)}
        except Exception:
            cols = set()
        if "agent_config" in cols:
            present.append(table)
    if not present:
        return

    # ``jsonb`` for the key test and the edit (``json`` has neither ``->``-comparable
    # equality nor ``jsonb_set``), then back out through ``::text`` so the assignment
    # re-parses into whichever of ``json``/``jsonb`` the column actually declares —
    # PL/pgSQL coerces ``NEW.agent_config`` to the column's own type, so the function
    # fits both without knowing which it is. Key ORDER is not preserved through
    # jsonb, which is why the tests assert on the parsed authorities rather than on
    # the stored byte string.
    function_sql = f"""
        CREATE OR REPLACE FUNCTION {_AGENT_CONFIG_PRECEDENCE_FUNCTION}()
        RETURNS trigger AS $$
        BEGIN
            IF NEW.agent_config IS NOT NULL
               AND jsonb_typeof(NEW.agent_config::jsonb) = 'object'
               AND COALESCE(NEW.agent_config::jsonb -> 'slide_style_id', 'null'::jsonb)
                   <> 'null'::jsonb
               AND COALESCE(NEW.agent_config::jsonb -> 'design_system_id', 'null'::jsonb)
                   <> 'null'::jsonb
            THEN
                RAISE LOG 'agent_config carried BOTH style authorities; '
                          'design system wins, slide style dropped';
                NEW.agent_config := jsonb_set(
                    NEW.agent_config::jsonb, '{{slide_style_id}}', 'null'::jsonb
                )::text;
            END IF;
            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql;
    """

    try:
        with conn.begin_nested():
            conn.execute(text(function_sql))
    except Exception as ex:
        logger.debug(
            "Migration: skip agent_config precedence function: %s", ex
        )
        return

    for table in present:
        try:
            with conn.begin_nested():
                conn.execute(
                    text(
                        f'DROP TRIGGER IF EXISTS {_AGENT_CONFIG_TRIGGER} '
                        f"ON {_qual(table)}"
                    )
                )
                conn.execute(
                    text(
                        f"CREATE TRIGGER {_AGENT_CONFIG_TRIGGER} "
                        f"BEFORE INSERT OR UPDATE OF agent_config ON {_qual(table)} "
                        "FOR EACH ROW EXECUTE FUNCTION "
                        f"{_AGENT_CONFIG_PRECEDENCE_FUNCTION}()"
                    )
                )
            logger.info(
                f"Migration: agent_config precedence trigger installed on {table}"
            )
        except Exception as ex:
            logger.debug(
                "Migration: skip agent_config precedence trigger on %s: %s", table, ex
            )


def _migrate_image_assets_tags_json_to_jsonb(conn, schema, _qual, is_sqlite) -> None:
    """Alter image_assets.tags from json to jsonb on PostgreSQL (idempotent).

    Existing DBs created before JSONB model used PostgreSQL ``json`` for tags; SQLAlchemy
    ``.contains()`` on ``json`` emitted invalid ``json ~~ text``. New installs use JSONB
    via ``with_variant``; this migration aligns old rows.
    """
    if is_sqlite:
        return

    from sqlalchemy import text

    sch = schema or "public"
    row = conn.execute(
        text(
            """
            SELECT udt_name FROM information_schema.columns
            WHERE table_schema = :schema AND table_name = 'image_assets' AND column_name = 'tags'
            """
        ),
        {"schema": sch},
    ).fetchone()
    if not row:
        return
    if row[0] != "json":
        return

    table = "image_assets"
    logger.info(f"Migration: altering {table}.tags from json to jsonb (schema={sch})")
    conn.execute(
        text(
            f"ALTER TABLE {_qual(table)} ALTER COLUMN tags TYPE jsonb USING tags::jsonb"
        )
    )


def _migrate_google_credentials_to_global(conn, inspector, schema, _qual, is_sqlite):
    """Copy first non-null google_credentials_encrypted to global table, then null out profiles."""
    from sqlalchemy import text

    profiles_table = "config_profiles"
    global_table = "google_global_credentials"

    try:
        profiles_cols = {c["name"] for c in inspector.get_columns(profiles_table, schema=schema)}
    except Exception:
        return

    if "google_credentials_encrypted" not in profiles_cols:
        return

    try:
        global_cols = {c["name"] for c in inspector.get_columns(global_table, schema=schema)}
    except Exception:
        return

    if "credentials_encrypted" not in global_cols:
        return

    q_profiles = _qual(profiles_table)
    q_global = _qual(global_table)

    # Idempotent: only run if global table is empty and profiles have data
    result = conn.execute(text(f"SELECT COUNT(*) FROM {q_global}")).scalar()
    if result and result > 0:
        return

    row = conn.execute(text(
        f"SELECT google_credentials_encrypted FROM {q_profiles} "
        "WHERE google_credentials_encrypted IS NOT NULL LIMIT 1"
    )).fetchone()

    if not row or row[0] is None:
        return

    logger.info("Migration: copying google_credentials_encrypted to google_global_credentials")
    conn.execute(
        text(
            f"INSERT INTO {q_global} (credentials_encrypted, uploaded_by, created_at, updated_at) "
            "VALUES (:creds, 'migration', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
        ),
        {"creds": row[0]},
    )
    conn.execute(text(f"UPDATE {q_profiles} SET google_credentials_encrypted = NULL"))


def _migrate_drop_profile_id_from_oauth_tokens(conn, inspector, schema, _qual, is_sqlite):
    """Remove profile_id column from google_oauth_tokens. SQLite: recreate table."""
    from sqlalchemy import text

    table_name = "google_oauth_tokens"

    try:
        columns = {c["name"] for c in inspector.get_columns(table_name, schema=schema)}
    except Exception:
        return

    if "profile_id" not in columns:
        return

    q_table = _qual(table_name)

    if is_sqlite:
        tmp = f"{table_name}_new"
        q_tmp = _qual(tmp) if schema else tmp
        conn.execute(text(f"""
            CREATE TABLE {q_tmp} (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_identity VARCHAR(255) NOT NULL,
                token_encrypted TEXT NOT NULL,
                created_at DATETIME NOT NULL,
                updated_at DATETIME NOT NULL
            )
        """))
        conn.execute(text(
            f"INSERT INTO {q_tmp} (id, user_identity, token_encrypted, created_at, updated_at) "
            f"SELECT id, user_identity, token_encrypted, created_at, updated_at FROM {q_table}"
        ))
        conn.execute(text(f"DROP TABLE {q_table}"))
        conn.execute(text(f"ALTER TABLE {q_tmp} RENAME TO {table_name}"))
    else:
        conn.execute(text(f"ALTER TABLE {q_table} DROP COLUMN profile_id"))


def _migrate_to_v0_2(conn, inspector, schema, _qual, is_sqlite):
    """v0.2 schema migration — all column additions are independently idempotent.

    Steps (each gated by its own column-existence check):
    1. Add image_guidelines to slide_style_library + truncate sessions (breaking)
    2. Add created_by + indexes to user_sessions
    3. Add google_slides_presentation_id to user_sessions
    4. Add google_slides_url to user_sessions

    Note: config_profiles columns (is_deleted, deleted_at) are handled
    earlier in _run_migrations() with a fresh inspector read.
    """
    from sqlalchemy import text

    def _get_columns(table):
        try:
            return {c["name"] for c in inspector.get_columns(table, schema=schema)}
        except Exception:
            return set()

    # --- 1. image_guidelines on slide_style_library (breaking: truncates sessions) ---
    ssl_cols = _get_columns("slide_style_library")
    if ssl_cols and "image_guidelines" not in ssl_cols:
        q_ssl = _qual("slide_style_library")
        logger.info("Migration: adding image_guidelines column to slide_style_library")
        conn.execute(text(
            f"ALTER TABLE {q_ssl} ADD COLUMN image_guidelines TEXT NULL"
        ))

        session_tables = [
            "session_messages", "chat_requests", "slide_deck_versions",
            "session_slide_decks", "export_jobs", "user_sessions",
        ]
        if is_sqlite:
            for t in session_tables:
                try:
                    conn.execute(text(f'DELETE FROM {_qual(t)}'))
                except Exception:
                    pass
        else:
            existing_tables = set(inspector.get_table_names(schema=schema))
            tables_to_truncate = [t for t in session_tables if t in existing_tables]
            if tables_to_truncate:
                qualified = ", ".join(_qual(t) for t in tables_to_truncate)
                conn.execute(text(f"TRUNCATE {qualified} CASCADE"))

    # --- 2. created_by on user_sessions ---
    us_cols = _get_columns("user_sessions")
    if us_cols and "created_by" not in us_cols:
        q_us = _qual("user_sessions")
        logger.info("Migration: adding created_by column to user_sessions")
        conn.execute(text(
            f"ALTER TABLE {q_us} ADD COLUMN created_by VARCHAR(255) NULL"
        ))
        if not is_sqlite:
            conn.execute(text(
                f"CREATE INDEX IF NOT EXISTS ix_user_sessions_created_by "
                f"ON {q_us} (created_by)"
            ))
            conn.execute(text(
                f"CREATE INDEX IF NOT EXISTS ix_user_sessions_created_by_last_activity "
                f"ON {q_us} (created_by, last_activity)"
            ))

    # --- 3. google_slides_presentation_id on user_sessions ---
    us_cols = _get_columns("user_sessions")
    if us_cols and "google_slides_presentation_id" not in us_cols:
        q_us = _qual("user_sessions")
        logger.info("Migration: adding google_slides_presentation_id column to user_sessions")
        conn.execute(text(
            f"ALTER TABLE {q_us} ADD COLUMN google_slides_presentation_id VARCHAR(255) NULL"
        ))

    # --- 4. google_slides_url on user_sessions ---
    if us_cols and "google_slides_url" not in us_cols:
        q_us = _qual("user_sessions")
        logger.info("Migration: adding google_slides_url column to user_sessions")
        conn.execute(text(
            f"ALTER TABLE {q_us} ADD COLUMN google_slides_url VARCHAR(512) NULL"
        ))

    # --- 5. agent_config on user_sessions ---
    us_cols = _get_columns("user_sessions")
    if us_cols and "agent_config" not in us_cols:
        q_us = _qual("user_sessions")
        logger.info("Migration: adding agent_config column to user_sessions")
        conn.execute(text(
            f"ALTER TABLE {q_us} ADD COLUMN agent_config JSON NULL"
        ))

    # --- 6. agent_config on config_profiles ---
    cp_cols = _get_columns("config_profiles")
    if cp_cols and "agent_config" not in cp_cols:
        q_cp = _qual("config_profiles")
        logger.info("Migration: adding agent_config column to config_profiles")
        conn.execute(text(
            f"ALTER TABLE {q_cp} ADD COLUMN agent_config JSON NULL"
        ))

    logger.info("Migration: v0.2 schema migration complete")


def _migrate_slide_style_preview_columns(conn, inspector, schema, _qual, is_sqlite):
    """Add generated-preview cache columns to slide_style_library.

    Idempotent additive ALTERs (all nullable). Fresh installs get these via
    ``create_all()``; existing/forked-prod databases need the ALTERs. The
    ``slide_style_preview_payload`` table itself is created by ``create_all()``
    (it creates missing tables), so only the column adds are handled here.
    """
    from sqlalchemy import text

    table_name = "slide_style_library"
    qualified_table = _qual(table_name)
    try:
        columns = {c["name"] for c in inspector.get_columns(table_name, schema=schema)}
    except Exception:
        return
    if not columns:
        return

    # column name -> SQL type/default (nullable, additive-safe).
    preview_columns = {
        "preview_status": "VARCHAR(16) NULL",
        "preview_fingerprint": "VARCHAR(64) NULL",
        "preview_content_hash": "VARCHAR(64) NULL",
        "preview_payload_id": "INTEGER NULL",
        "preview_asset_manifest": "JSON NULL",
        "preview_total_bytes": "INTEGER NULL",
        "preview_error_code": "VARCHAR(64) NULL",
        "preview_error_message": "TEXT NULL",
        "preview_generated_at": "TIMESTAMP NULL",
        "preview_attempted_at": "TIMESTAMP NULL",
        "preview_failed_at": "TIMESTAMP NULL",
        "style_revision": "INTEGER NULL",
    }
    added_columns = []
    for col, ddl in preview_columns.items():
        if col not in columns:
            logger.info(f"Migration: adding {col} column to {table_name}")
            conn.execute(text(f"ALTER TABLE {qualified_table} ADD COLUMN {col} {ddl}"))
            added_columns.append(col)

    # Backfill style_revision on already-populated (e.g. branch-inherited) rows.
    # The column is added nullable with no default, so pre-existing rows are NULL.
    # The generation write-back guard compares `style_revision == snapshot(0)`, and
    # `NULL == 0` is never true in SQL — leaving NULL would make EVERY preview
    # generation get discarded on a fork (never reaching 'ready'). Normalize to 0.
    # Idempotent: only touches NULL rows, so re-runs are no-ops.
    if "style_revision" in columns or "style_revision" in added_columns:
        try:
            result = conn.execute(
                text(
                    f"UPDATE {qualified_table} SET style_revision = 0 "
                    f"WHERE style_revision IS NULL"
                )
            )
            backfilled = getattr(result, "rowcount", 0) or 0
            if backfilled:
                logger.info(
                    f"Migration: backfilled style_revision=0 on {backfilled} "
                    f"{table_name} row(s)"
                )
        except Exception:
            logger.warning(
                "Migration: style_revision backfill failed (non-fatal)", exc_info=True
            )


def _migrate_slide_style_default(conn, inspector, schema, _qual, is_sqlite):
    """Add is_default column to slide_style_library and seed the system style as default."""
    from sqlalchemy import text

    table_name = "slide_style_library"
    qualified_table = _qual(table_name)

    try:
        columns = {c["name"] for c in inspector.get_columns(table_name, schema=schema)}
    except Exception:
        return

    if "is_default" not in columns:
        logger.info(f"Migration: adding is_default column to {table_name}")
        conn.execute(text(
            f"ALTER TABLE {qualified_table} ADD COLUMN is_default BOOLEAN DEFAULT FALSE NOT NULL"
        ))

    # Only seed a default if none exists yet (first deploy only).
    # LIMIT 1 ensures exactly one row even if multiple is_system rows exist.
    if is_sqlite:
        conn.execute(text(f"""
            UPDATE {qualified_table} SET is_default = 1
            WHERE id = (
                SELECT id FROM {qualified_table}
                WHERE is_system = 1 AND is_active = 1
                LIMIT 1
            )
            AND NOT EXISTS (SELECT 1 FROM {qualified_table} WHERE is_default = 1)
        """))
    else:
        conn.execute(text(f"""
            UPDATE {qualified_table} SET is_default = TRUE
            WHERE id = (
                SELECT id FROM {qualified_table}
                WHERE is_system = TRUE AND is_active = TRUE
                LIMIT 1
            )
            AND NOT EXISTS (SELECT 1 FROM {qualified_table} WHERE is_default = TRUE)
        """))

    logger.info("Migration: slide_style_library is_default migration complete")


def _migrate_permissions_columns(conn, inspector, schema, _qual, is_sqlite):
    """Add columns for permissions model: parent sessions, editing locks, optimistic concurrency."""
    from sqlalchemy import text

    # --- user_sessions.parent_session_id ---
    try:
        sessions_cols = {c["name"] for c in inspector.get_columns("user_sessions", schema=schema)}
    except Exception:
        sessions_cols = set()

    if sessions_cols and "parent_session_id" not in sessions_cols:
        qualified = _qual("user_sessions")
        logger.info("Migration: adding parent_session_id to user_sessions")
        conn.execute(text(
            f"ALTER TABLE {qualified} ADD COLUMN parent_session_id INTEGER NULL"
        ))
        # FK constraint (skip on SQLite — limited ALTER TABLE support)
        if not is_sqlite:
            conn.execute(text(
                f"ALTER TABLE {qualified} ADD CONSTRAINT fk_user_sessions_parent "
                f"FOREIGN KEY (parent_session_id) REFERENCES {qualified}(id)"
            ))
        # Composite index for contributor session lookups
        try:
            conn.execute(text(
                f"CREATE INDEX ix_user_sessions_parent_created_by "
                f"ON {qualified} (parent_session_id, created_by)"
            ))
        except Exception:
            pass  # Index may already exist

    # --- session_slide_decks: locked_by, locked_at, version ---
    try:
        decks_cols = {c["name"] for c in inspector.get_columns("session_slide_decks", schema=schema)}
    except Exception:
        decks_cols = set()

    if decks_cols:
        qualified = _qual("session_slide_decks")

        if "locked_by" not in decks_cols:
            logger.info("Migration: adding locked_by to session_slide_decks")
            conn.execute(text(
                f"ALTER TABLE {qualified} ADD COLUMN locked_by VARCHAR(255) NULL"
            ))

        if "locked_at" not in decks_cols:
            logger.info("Migration: adding locked_at to session_slide_decks")
            conn.execute(text(
                f"ALTER TABLE {qualified} ADD COLUMN locked_at TIMESTAMP NULL"
            ))

        if "version" not in decks_cols:
            logger.info("Migration: adding version to session_slide_decks")
            conn.execute(text(
                f"ALTER TABLE {qualified} ADD COLUMN version INTEGER DEFAULT 0 NOT NULL"
            ))

    logger.info("Migration: permissions columns migration complete")


def _migrate_deck_workspace_sharing(conn, inspector, schema, _qual) -> None:
    """Add global_permission to user_sessions for workspace-wide deck sharing.

    NULL = private deck. CAN_VIEW or CAN_EDIT when shared with all workspace users.
    Idempotent.
    """
    from sqlalchemy import text

    try:
        sessions_cols = {c["name"] for c in inspector.get_columns("user_sessions", schema=schema)}
    except Exception:
        sessions_cols = set()

    if sessions_cols and "global_permission" not in sessions_cols:
        qualified = _qual("user_sessions")
        logger.info("Migration: adding global_permission column to user_sessions")
        conn.execute(text(
            f"ALTER TABLE {qualified} ADD COLUMN global_permission VARCHAR(20) NULL"
        ))

    logger.info("Migration: deck workspace sharing columns complete")


def _migrate_deck_permissions_model(conn, inspector, schema, _qual, is_sqlite):
    """Decouple deck sharing from profiles.

    - Drop profile_id and profile_name from user_sessions
    - Migrate CAN_VIEW → CAN_USE in config_profile_contributors
    - Migrate CAN_VIEW → CAN_USE in config_profiles.global_permission
    All steps are idempotent.
    """
    from sqlalchemy import text

    # --- Drop profile_id and profile_name from user_sessions ---
    try:
        sessions_cols = {c["name"] for c in inspector.get_columns("user_sessions", schema=schema)}
    except Exception:
        sessions_cols = set()

    qualified_sessions = _qual("user_sessions")

    if sessions_cols and "profile_id" in sessions_cols:
        logger.info("Migration: dropping profile_id from user_sessions")
        if is_sqlite:
            try:
                conn.execute(text(f"ALTER TABLE {qualified_sessions} DROP COLUMN profile_id"))
            except Exception:
                logger.warning("Migration: could not drop profile_id (SQLite version may not support DROP COLUMN)")
        else:
            conn.execute(text(f"ALTER TABLE {qualified_sessions} DROP COLUMN profile_id"))

    if sessions_cols and "profile_name" in sessions_cols:
        logger.info("Migration: dropping profile_name from user_sessions")
        if is_sqlite:
            try:
                conn.execute(text(f"ALTER TABLE {qualified_sessions} DROP COLUMN profile_name"))
            except Exception:
                logger.warning("Migration: could not drop profile_name (SQLite version may not support DROP COLUMN)")
        else:
            conn.execute(text(f"ALTER TABLE {qualified_sessions} DROP COLUMN profile_name"))

    # --- Migrate CAN_VIEW → CAN_USE in config_profile_contributors ---
    try:
        contrib_cols = {c["name"] for c in inspector.get_columns("config_profile_contributors", schema=schema)}
    except Exception:
        contrib_cols = set()

    if contrib_cols and "permission_level" in contrib_cols:
        qualified_contrib = _qual("config_profile_contributors")
        conn.execute(text(
            f"UPDATE {qualified_contrib} SET permission_level = 'CAN_USE' "
            "WHERE permission_level = 'CAN_VIEW'"
        ))

    # --- Migrate CAN_VIEW → CAN_USE in config_profiles.global_permission ---
    try:
        profile_cols = {c["name"] for c in inspector.get_columns("config_profiles", schema=schema)}
    except Exception:
        profile_cols = set()

    if profile_cols and "global_permission" in profile_cols:
        qualified_profiles = _qual("config_profiles")
        conn.execute(text(
            f"UPDATE {qualified_profiles} SET global_permission = 'CAN_USE' "
            "WHERE global_permission = 'CAN_VIEW'"
        ))

    # --- Grant CAN_MANAGE to deck creators who don't have a DeckContributor row ---
    qualified_deck_contribs = _qual("deck_contributors")
    conn.execute(text(
        f"INSERT INTO {qualified_deck_contribs} "
        "(user_session_id, identity_type, identity_id, identity_name, permission_level, created_by, created_at, updated_at) "
        f"SELECT s.id, 'USER', s.created_by, s.created_by, 'CAN_MANAGE', 'migration', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP "
        f"FROM {qualified_sessions} s "
        f"WHERE s.created_by IS NOT NULL "
        f"AND NOT EXISTS ("
        f"  SELECT 1 FROM {qualified_deck_contribs} dc "
        f"  WHERE dc.user_session_id = s.id AND dc.identity_id = s.created_by"
        f")"
    ))
    logger.info("Migration: granted CAN_MANAGE to existing deck creators")

    logger.info("Migration: deck permissions model migration complete")


def _migrate_row_per_slide_schema(conn, inspector, schema, _qual, is_sqlite):
    """Add columns for row-per-slide schema migration.

    Steps (each idempotent via column-existence check):
    1. session_slide_decks: add deck_spec_json, css, external_scripts_json,
       head_meta_json (all nullable during dual-write period; deck_json stays)
    2. slide_deck_versions: add deck_spec_json (snapshot of spec at save-point time)

    Note: session_slides table itself is created by Base.metadata.create_all() from
    the Task 1 ORM model (SessionSlide). This helper only handles the ALTER path for
    columns that create_all() will never add to already-existing tables in a live DB.
    """
    from sqlalchemy import text

    # --- session_slide_decks: add deck_spec_json, css, external_scripts_json ---
    decks_table = "session_slide_decks"
    try:
        decks_cols = {c["name"] for c in inspector.get_columns(decks_table, schema=schema)}
    except Exception:
        decks_cols = set()

    q_decks = _qual(decks_table)

    if decks_cols and "deck_spec_json" not in decks_cols:
        logger.info(f"Migration: adding deck_spec_json column to {decks_table}")
        conn.execute(text(
            f"ALTER TABLE {q_decks} ADD COLUMN deck_spec_json TEXT NULL"
        ))

    if decks_cols and "css" not in decks_cols:
        logger.info(f"Migration: adding css column to {decks_table}")
        conn.execute(text(
            f"ALTER TABLE {q_decks} ADD COLUMN css TEXT NULL"
        ))

    if decks_cols and "external_scripts_json" not in decks_cols:
        logger.info(f"Migration: adding external_scripts_json column to {decks_table}")
        conn.execute(text(
            f"ALTER TABLE {q_decks} ADD COLUMN external_scripts_json TEXT NULL"
        ))

    if decks_cols and "head_meta_json" not in decks_cols:
        logger.info(f"Migration: adding head_meta_json column to {decks_table}")
        conn.execute(text(
            f"ALTER TABLE {q_decks} ADD COLUMN head_meta_json TEXT NULL"
        ))

    # --- slide_deck_versions: add deck_spec_json ---
    versions_table = "slide_deck_versions"
    try:
        versions_cols = {c["name"] for c in inspector.get_columns(versions_table, schema=schema)}
    except Exception:
        versions_cols = set()

    q_versions = _qual(versions_table)

    if versions_cols and "deck_spec_json" not in versions_cols:
        logger.info(f"Migration: adding deck_spec_json column to {versions_table}")
        conn.execute(text(
            f"ALTER TABLE {q_versions} ADD COLUMN deck_spec_json TEXT NULL"
        ))

    logger.info("Migration: row-per-slide schema migration complete")
