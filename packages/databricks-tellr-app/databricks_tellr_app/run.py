"""Entrypoints for Databricks Apps."""

from __future__ import annotations

import logging
import os
import shutil
import tempfile
import traceback

import uvicorn

logger = logging.getLogger(__name__)

# The variable that names the export sidecars' slot directory for the workers
# (src/services/sidecar_slots.py SLOTS_DIR_ENV), and the prefix of the one
# main() makes. Written here, not imported: importing src.services loads the
# agent's libraries, which this process, that only supervises the workers,
# would then hold for the app's lifetime.
SIDECAR_SLOTS_DIR_ENV = "TELLR_SIDECAR_SLOTS_DIR"
SIDECAR_SLOTS_DIR_PREFIX = "tellr-sidecar-slots-"


def init_database(seed_databricks_defaults: bool = False) -> None:
    """Initialize database tables and seed default content.

    This should be run once before starting the app to ensure all required
    tables exist and default content is seeded. Safe to run multiple times -
    only creates tables that don't already exist, and seeding is skipped if
    content already exists.

    Args:
        seed_databricks_defaults: If True, also seed Databricks-specific content
                                  (DATABRICKS_DECK_PROMPTS, DATABRICKS_SLIDE_STYLES).
                                  If False, only seed generic content.
    """
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    )

    # Log environment for debugging
    lakebase_type = os.getenv("LAKEBASE_TYPE", "not set")
    lakebase_instance = os.getenv("LAKEBASE_INSTANCE", "not set")
    lakebase_pg_host = os.getenv("LAKEBASE_PG_HOST", "not set")
    pg_host = os.getenv("PGHOST", "not set")
    pg_user = os.getenv("PGUSER", "not set")
    logger.info(
        f"Startup env: LAKEBASE_TYPE={lakebase_type}, LAKEBASE_INSTANCE={lakebase_instance}, "
        f"LAKEBASE_PG_HOST={lakebase_pg_host}, PGHOST={pg_host}, PGUSER={pg_user}"
    )

    logger.info("Initializing database tables...")

    try:
        from src.core.database import init_db
        # The flag writes the Databricks-install marker before the seed reads it.
        init_db(databricks_install=seed_databricks_defaults)
        logger.info("Database tables initialized successfully")
    except Exception as e:
        tb = traceback.format_exc()
        logger.error(f"Failed to initialize database tables: {e}\n{tb}")
        raise SystemExit(1) from e

    logger.info("Bootstrapping Graph Configuration...")
    try:
        from src.core.database import get_session_local
        from src.services.graph_configuration import bootstrap_graph_configuration

        result = bootstrap_graph_configuration(get_session_local())
        logger.info(
            "Graph Configuration ready: release_id=%s version=%s created=%s",
            result.release_id,
            result.version_number,
            result.created,
        )
    except Exception as e:
        tb = traceback.format_exc()
        logger.error(f"Failed to bootstrap Graph Configuration: {e}\n{tb}")
        raise SystemExit(1) from e

    # Ship packaged prompts after bootstrap. Best-effort by design: a failure is
    # logged and startup continues, unlike the bootstrap block above.
    logger.info("Shipping packaged Graph Configuration...")
    try:
        from src.core.database import get_session_local
        from src.services.graph_configuration import ship_packaged_graph_configuration

        outcome = ship_packaged_graph_configuration(get_session_local())
        if hasattr(outcome, "published"):
            logger.info(
                "Packaged Graph Configuration published: version=%s",
                outcome.published.release.version_number,
            )
        elif hasattr(outcome, "reason"):
            logger.info("Packaged Graph Configuration not published: %s", outcome.reason)
        elif hasattr(outcome, "issues"):
            # Packaged prompts that fail validation are a build defect, not an
            # admin's choice: louder than a block.
            logger.warning(
                "Packaged Graph Configuration invalid: %s",
                [getattr(i, "code", i) for i in outcome.issues],
            )
        else:
            logger.info("Packaged Graph Configuration: %s", type(outcome).__name__)
    except Exception as e:
        tb = traceback.format_exc()
        logger.error(f"Failed to ship packaged Graph Configuration: {e}\n{tb}")

    # Data migrations/backfills that used to run in the FastAPI lifespan now run
    # HERE, once, before the server forks its workers — the uvicorn workers must
    # never execute migration code (4 of them racing the migration chain on boot
    # wedged startup). init_db() above runs the schema/data migrations; these two
    # convert legacy profile/session rows to the agent_config shape.
    logger.info("Migrating profiles/sessions to agent_config...")
    try:
        from src.core.database import get_session_local
        from src.core.migrate_profiles_to_agent_config import (
            backfill_sessions,
            migrate_profiles,
        )
        migrated = migrate_profiles(get_session_local())
        if migrated:
            logger.info(f"Migrated {migrated} profiles to agent_config")
        backfilled = backfill_sessions(get_session_local())
        if backfilled:
            logger.info(f"Backfilled {backfilled} sessions with agent_config")
    except Exception as e:
        tb = traceback.format_exc()
        logger.error(f"Failed to migrate profiles/sessions to agent_config: {e}\n{tb}")
        raise SystemExit(1) from e

    # Row-per-slide (PR1): migrate historical deck_json blobs into session_slides
    # rows. Runs HERE, pre-fork, for the same reason as the two migrations above —
    # the uvicorn workers must never execute migration code. It originally lived in
    # the FastAPI lifespan; main moved migrations out of the lifespan while this
    # branch was in flight, so it was relocated on merge rather than dropped.
    #
    # Guarded by a per-deck NOT EXISTS anti-join over session_slides (index-only
    # against its composite PK), so it is a no-op scan once every deck has rows.
    # A deck whose blob will not parse is logged and skipped, never raised — one
    # bad row must not abort startup.
    logger.info("Backfilling session_slides rows...")
    try:
        from src.core.backfill_session_slides_startup import backfill_unmigrated_decks
        from src.core.database import get_session_local

        slide_decks = backfill_unmigrated_decks(get_session_local())
        if slide_decks:
            logger.info(f"Backfilled {slide_decks} deck(s) into session_slides rows")
    except Exception as e:
        tb = traceback.format_exc()
        logger.error(f"Failed to backfill session_slides rows: {e}\n{tb}")
        raise SystemExit(1) from e

    # Seed default content
    logger.info(f"Seeding defaults (include_databricks={seed_databricks_defaults})...")
    try:
        from src.core.init_default_profile import seed_defaults
        seed_defaults(include_databricks=seed_databricks_defaults)
        logger.info("Default content seeded successfully")
    except Exception as e:
        tb = traceback.format_exc()
        logger.error(f"Failed to seed defaults: {e}\n{tb}")
        raise SystemExit(1) from e

    # Seed/load the Fernet master key pre-fork (SDR-4437 CRITICAL-3) so all
    # uvicorn workers find the encryption_keys row already present.
    logger.info("Ensuring encryption key...")
    try:
        from src.core.encryption import ensure_encryption_key
        ensure_encryption_key()
        logger.info("Encryption key ready")
    except Exception as e:
        tb = traceback.format_exc()
        logger.error(f"Failed to ensure encryption key: {e}\n{tb}")
        raise SystemExit(1) from e

    # Retired prompt overrides: strip 'system_prompt' and
    # 'slide_editing_instructions' out of every stored agent_config blob. The
    # physical columns are dropped inside init_db()'s migration chain, early,
    # because a database that still has them cannot insert a profile; the BLOB
    # strip runs LAST, deliberately — it is the one position no later step can
    # undo by writing a fresh blob (seed_defaults above creates profiles).
    # A blob that will not parse is logged and skipped, never raised, so one bad
    # row cannot abort startup; anything else here is SystemExit(1) like the five
    # steps above.
    logger.info("Stripping retired prompt keys from agent_config blobs...")
    try:
        from src.core.database import get_session_local
        from src.core.strip_retired_prompt_keys import strip_retired_prompt_keys

        stripped = strip_retired_prompt_keys(get_session_local())
        if stripped:
            logger.info(f"Stripped retired prompt keys from {stripped} row(s)")
    except Exception as e:
        tb = traceback.format_exc()
        logger.error(f"Failed to strip retired prompt keys from agent_config: {e}\n{tb}")
        raise SystemExit(1) from e


def main() -> None:
    """Start the uvicorn server."""
    host = os.getenv("HOST", "0.0.0.0")
    port = int(os.getenv("PORT", "8000"))
    workers = int(os.getenv("UVICORN_WORKERS", "4"))
    # The export sidecars' slots are the container's, shared by every worker
    # (src/services/sidecar_slots.py): each worker counts them from how many
    # workers there are, and takes them in one directory, made here unless the
    # environment names one, and removed with the workers. uvicorn starts each
    # worker as a fresh interpreter, which inherits this environment.
    os.environ["UVICORN_WORKERS"] = str(workers)
    made = None
    if not os.environ.get(SIDECAR_SLOTS_DIR_ENV):
        made = tempfile.mkdtemp(prefix=SIDECAR_SLOTS_DIR_PREFIX)
        os.environ[SIDECAR_SLOTS_DIR_ENV] = made
    try:
        uvicorn.run("src.api.main:app", host=host, port=port, workers=workers)
    finally:
        if made is not None:
            os.environ.pop(SIDECAR_SLOTS_DIR_ENV, None)
            shutil.rmtree(made, ignore_errors=True)


if __name__ == "__main__":
    main()
