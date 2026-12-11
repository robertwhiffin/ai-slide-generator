"""
Pytest configuration and shared fixtures.

This module provides fixtures that are available to all test modules.
"""

import asyncio
import os
import sys
from pathlib import Path
from typing import Any, Generator
from unittest.mock import MagicMock, Mock, patch

import pytest
from databricks.sdk import WorkspaceClient

# Set ENVIRONMENT=test before importing app modules to ensure test mode is enabled.
# This must happen before any app imports that read ENVIRONMENT at module level.
os.environ.setdefault("ENVIRONMENT", "test")

# Unit runs must never reach the operator's dev database (#271). With no
# DATABASE_URL and no Lakebase environment, src/core/database.py resolves
# postgresql://localhost/ai_slide_generator -- and its load_dotenv() would pick the
# same database up from a developer's .env. Best-effort request/usage logging
# writes to whatever that resolves to. So: refuse a URL that names the dev
# database, and when none is set supply a throwaway SQLite file. CI leaves
# DATABASE_URL unset on purpose (.github/workflows/test.yml, unit-tests job).
# The SQLite default also keeps TestClient requests off a missing Postgres
# driver: bare postgresql:// (SQLAlchemy 2.1 -> psycopg v3) made them fail while
# request-logging created an engine (main's F-CR fix, merged into this block).
#
# One file per xdist worker AND per run: workers inherit the controller's
# environment, so a worker that sees the controller's defaulted URL (flag set)
# derives its own, keyed on PYTEST_XDIST_WORKER. mkdtemp keeps concurrent runs
# (other worktrees) and stale files from earlier runs out of each other's way.
if "ai_slide_generator" in os.environ.get("DATABASE_URL", ""):
    raise pytest.UsageError(
        "refusing to run tests against the ai_slide_generator dev database "
        f"(DATABASE_URL={os.environ['DATABASE_URL']!r}); unset DATABASE_URL to use "
        "a throwaway SQLite database, or point it at a disposable one"
    )
if (
    "DATABASE_URL" not in os.environ
    or os.environ.get("TELLR_TESTS_DATABASE_URL_DEFAULTED") == "1"
):
    import atexit
    import shutil
    import tempfile

    _UNIT_DB_WORKER = os.environ.get("PYTEST_XDIST_WORKER", "main")
    _UNIT_DB_DIR = tempfile.mkdtemp(prefix=f"tellr-tests-{_UNIT_DB_WORKER}-")
    atexit.register(shutil.rmtree, _UNIT_DB_DIR, ignore_errors=True)
    os.environ["DATABASE_URL"] = f"sqlite:///{_UNIT_DB_DIR}/tellr-tests.sqlite"
    os.environ["TELLR_TESTS_DATABASE_URL_DEFAULTED"] = "1"

from src.core.databricks_client import reset_client, reset_user_client
from tests.fixtures import browser_leak_check

# The session's child processes get a TMPDIR of its own, and no Playwright browser they start
# outlives the session (tests/fixtures/browser_leak_check.py): a fixture bound here is on.
no_playwright_browser_outlives_the_suite = (
    browser_leak_check.no_playwright_browser_outlives_the_suite
)


@pytest.fixture(scope="session", autouse=True)
def _warm_sqlite_engine():
    """Create the process-wide engine before tests so request-logging cannot
    first-touch a missing Postgres driver mid-test (and pollute caplog).
    """
    from src.core.database import get_engine

    get_engine()


@pytest.fixture(autouse=True)
def reset_singleton_client():
    """
    Reset singleton client before each test.

    This ensures tests don't interfere with each other.
    """
    reset_client()
    reset_user_client()
    yield
    reset_client()
    reset_user_client()


@pytest.fixture(autouse=True)
def no_real_tellr_config(tmp_path, monkeypatch):
    """Point the Tellr config at an empty per-test path, never the developer's own.

    ``get_system_client`` reads ``~/.tellr/config.yaml``, and a local Tellr setup writes
    ``auth_type: external-browser`` there.  A test that reached the system client
    without patching the path built a real browser sign-in client: under ``-n auto``
    the workers opened Databricks sign-in tabs again and again, and the suite still
    passed, because the callers log and swallow the failure.  Tests about the config
    file patch ``TELLR_CONFIG_PATH`` themselves, which overrides this.
    """
    monkeypatch.setattr(
        "src.core.databricks_client.TELLR_CONFIG_PATH",
        tmp_path / "tellr-home" / "config.yaml",
    )
    yield


@pytest.fixture(autouse=True)
def _image_generation_off_unless_marked(request, monkeypatch):
    """The architect's ``generate_image`` tool is unbound unless a test opts in.

    Image generation is ON by default (no env flag and no admin row both mean
    "enabled"), and the graph reads ``nodes._image_generation_available()`` on
    every architect turn.  Left alone, every existing architect test would bind
    the tool, and the many that pin ``toolset is None`` would go red.  So it
    answers ``False`` for every test, except one marked
    ``@pytest.mark.image_tool``, which gets the real gate.

    ``raising=False``: the function may not exist yet (the fixture predates it).
    A ``nodes`` that cannot be imported is left to the graph tests to report;
    it must not fail an unrelated test here.
    """
    if request.node.get_closest_marker("image_tool") is None:
        try:
            from src.services.graph import nodes
        except Exception:  # noqa: BLE001 - reported by the graph tests themselves
            nodes = None
        if nodes is not None:
            monkeypatch.setattr(
                nodes, "_image_generation_available", lambda: False, raising=False
            )
    yield


@pytest.fixture(autouse=True)
def _session_kind_slides_unless_htmlit(request, monkeypatch):
    """Every deck is a Tellr slides deck, unless the test is about html-it decks.

    ``htmlit_deck.session_kind`` reads the deck owner's rows through
    ``src.core.database.get_db_session``. A unit test that has not patched that
    reaches the per-worker throwaway SQLite file, which has no tables, so a kind
    lookup on an existing path would fail closed and break every test written
    before html-it decks existed (Ruling R1, PLAN-CORRECTIONS C12). So the lookup
    answers ``"slides"``, except in a module whose name contains ``htmlit`` and in
    a test marked ``@pytest.mark.htmlit_kind``, which get the real function.

    ``raising=False``: the function may not exist yet. A ``htmlit_deck`` that
    cannot be imported is left to the html-it tests to report.
    """
    path = getattr(request.node, "path", None)
    module_name = path.stem if path is not None else ""
    if "htmlit" in module_name or request.node.get_closest_marker("htmlit_kind") is not None:
        yield
        return
    try:
        from src.services import htmlit_deck
    except Exception:  # noqa: BLE001 - reported by the html-it tests themselves
        htmlit_deck = None
    if htmlit_deck is not None:
        monkeypatch.setattr(
            htmlit_deck, "session_kind", lambda session_id, db=None: "slides", raising=False
        )
    yield


@pytest.fixture(autouse=True)
def clear_settings_cache():
    """
    Clear settings cache before each test.

    This ensures each test gets fresh settings.
    """
    from src.core.settings_db import get_settings

    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


#: The app's module-level asyncio queues, as (module, attribute).
_APP_QUEUES = (
    ("src.api.services.job_queue", "job_queue"),
    ("src.api.services.export_job_queue", "export_queue"),
    ("src.api.services.slide_style_preview_queue", "preview_queue"),
)


@pytest.fixture(autouse=True)
def _fresh_app_queues(monkeypatch):
    """Each test waits on fresh app queues, never on one an earlier test's event loop bound.

    The chat jobs', the exports' and the slide-style previews' queues are module-level
    ``asyncio.Queue``s, each bound to the first event loop that waits on it.  A test that
    drives a worker under its own ``asyncio.run`` leaves its queue bound to that loop once
    the loop ends, and waiting on it in any later test's loop raises at once: the
    sweeper's worker test then spun, logging, until the serial suite's one process held
    18 GB (``tests/unit/test_queue_worker_loop_errors.py``).  Only a queue module already
    imported gets a fresh queue: importing one here would load the app into every test,
    and a module a test imports itself starts with a queue no loop has bound.
    """
    for module_name, attribute in _APP_QUEUES:
        module = sys.modules.get(module_name)
        if module is not None:
            monkeypatch.setattr(module, attribute, asyncio.Queue())
    yield


@pytest.fixture(autouse=True)
def reset_model_call_stop_checks():
    """Empty the model-call stop-check cache before and after each test.

    ``model_calls.check_turn_stopped`` reuses a turn's stop-check answer per request id
    for ``STOP_CHECK_INTERVAL_SECONDS``, process-wide.  Tests reuse fixed request ids
    with different statuses within that interval, so an answer cached by one test would
    decide the next.  Imported here, not at module level: no import-time side effects.
    """
    from src.services.model_calls import reset_stop_checks

    reset_stop_checks()
    yield
    reset_stop_checks()


@pytest.fixture(autouse=True)
def clear_package_version_cache():
    """Forget the cached app version before and after each test.

    ``attribution.package_version`` looks the version up once per process, and
    tests fake an installed wheel by patching ``importlib.metadata.version``
    process-wide.  A version cached under one test's patch would otherwise label
    every SDK client and Gateway request in the tests after it, in that worker.
    """
    from src.core.attribution import package_version

    package_version.cache_clear()
    yield
    package_version.cache_clear()


@pytest.fixture(autouse=True)
def forget_remembered_user_products():
    """Forget every token's remembered product name before and after each test.

    ``attribution`` keeps one process-wide map from a token's SHA-256 to its
    user's product name, filled whenever a user client is built.  Tests reuse
    fixed tokens for different users, and some fill the map to its cap, so a
    label remembered under one test would name the user in the tests after it,
    in that worker.
    """
    from src.core import attribution

    attribution._token_products.clear()
    yield
    attribution._token_products.clear()


@pytest.fixture(autouse=True)
def no_entrypoint_outside_a_turn():
    """Fail a test that starts, or leaves, the test's own context marked with an entrypoint.

    ``attribution.set_entrypoint`` marks a chat turn (``app`` or ``mcp``) in a ContextVar,
    and every Gateway tag built in that context carries it.  A turn marks its own request's
    context, which the job queue copies; one marked in the test's context instead (by the
    test, or by code run at import) would tag the Gateway requests of every test after it,
    in that worker.  The leaking test fails, and the mark is cleared so the next one starts
    clean.
    """
    from src.core import attribution

    assert attribution.get_entrypoint() is None, (
        "this test started in a context marked with an entrypoint"
    )
    yield
    left = attribution.get_entrypoint()
    if left is not None:
        attribution._entrypoint_var.set(None)
        pytest.fail(
            f"this test left the entrypoint {left!r} in its own context: mark it inside a "
            "copied context (contextvars.copy_context().run), as a turn does"
        )


@pytest.fixture
def engine_mode_resolves_to_monolith():
    """Answer engine-mode resolution with ``"monolith"``, for tests NOT about it (#271 C47).

    Engine-mode resolution fails CLOSED now (C24): a resolver that cannot read
    the database answers 503 at the chat routes (the SSE re-resolve that also
    used it was deleted with Deck Mode), instead of silently keeping
    ``"monolith"``.  Tests about SSE
    framing, session creation, naming or agent building used to reach their
    subject only because their mocked database made the resolver raise and the
    fail-open kept the monolith.  They opt in to this fixture, which states the
    answer they were implicitly relying on.  It patches the name the chat
    service's wrapper looks up at call time, so the route and service call sites
    and the wrapper itself stay real.  Tests about resolution must not use it.
    """
    with patch(
        "src.api.services.chat_service.resolve_engine_mode",
        return_value="monolith",
    ) as resolver:
        yield resolver


@pytest.fixture
def mock_env_vars() -> Generator[dict[str, str], None, None]:
    """
    Provide mock environment variables for testing.

    Returns:
        Dictionary of environment variables
    """
    env_vars = {
        "DATABRICKS_HOST": "https://test.cloud.databricks.com",
        "DATABRICKS_TOKEN": "test-token-12345",
        "ENVIRONMENT": "test",
    }

    with patch.dict(os.environ, env_vars, clear=False):
        yield env_vars


@pytest.fixture
def temp_config_dir(tmp_path: Path) -> Path:
    """
    Create a temporary settings directory for testing.

    Args:
        tmp_path: Pytest-provided temporary directory

    Returns:
        Path to temporary settings directory
    """
    config_dir = tmp_path / "settings"
    config_dir.mkdir()
    return config_dir


@pytest.fixture
def sample_config() -> dict[str, Any]:
    """
    Provide a sample configuration dictionary for testing.

    Returns:
        Sample configuration
    """
    return {
        "llm": {
            "endpoint": "test-endpoint",
            "temperature": 0.7,
            "max_tokens": 4096,
            "top_p": 0.95,
            "timeout": 120,
        },
        "genie": {
            "default_space_id": "test-space-id",
            "timeout": 60,
            "max_retries": 3,
            "retry_delay": 2,
            "poll_interval": 2,
        },
        "api": {
            "host": "0.0.0.0",
            "port": 8000,
            "cors_enabled": True,
            "cors_origins": ["http://localhost:3000"],
            "request_timeout": 180,
            "max_concurrent_requests": 10,
        },
        "output": {
            "html_template": "professional",
            "include_metadata": True,
            "include_source_citations": True,
        },
        "logging": {
            "level": "INFO",
            "format": "json",
            "include_request_id": True,
            "log_file": "logs/app.log",
            "max_file_size_mb": 10,
            "backup_count": 5,
        },
        "features": {
            "enable_caching": False,
            "enable_streaming": False,
            "enable_batch_processing": False,
        },
        "environment": "test",
    }


@pytest.fixture
def sample_prompts() -> dict[str, Any]:
    """
    Provide sample prompts for testing.

    Returns:
        Sample prompts dictionary
    """
    return {
        "system_prompt": "You are a test assistant.",
        "intent_analysis": "Analyze this: {question}",
        "data_interpretation": "Interpret this: {data}",
        "narrative_construction": "Create narrative: {insights}",
        "html_generation": "Generate HTML: {narrative}",
        "genie_function_schema": {
            "name": "query_genie",
            "description": "Query Genie",
            "parameters": {"type": "object", "properties": {"query": {"type": "string"}}},
        },
    }


@pytest.fixture
def mock_workspace_client() -> Generator[Mock, None, None]:
    """
    Provide a mocked Databricks WorkspaceClient.

    Returns:
        Mocked WorkspaceClient instance
    """
    mock_client = MagicMock(spec=WorkspaceClient)

    # Mock current_user.me() response
    mock_user = Mock()
    mock_user.user_name = "test@example.com"
    mock_user.id = "test-user-id"
    mock_client.current_user.me.return_value = mock_user

    with patch("src.core.databricks_client.WorkspaceClient", return_value=mock_client):
        yield mock_client


@pytest.fixture
def mock_databricks_client(mock_workspace_client: Mock) -> Mock:
    """
    Alias for mock_workspace_client for convenience.

    Args:
        mock_workspace_client: Mocked workspace client

    Returns:
        Same mocked client
    """
    return mock_workspace_client


@pytest.fixture
def write_config_file(temp_config_dir: Path, sample_config: dict) -> Path:
    """
    Write a sample settings.yaml file.

    Args:
        temp_config_dir: Temporary settings directory
        sample_config: Configuration to write

    Returns:
        Path to written settings file
    """
    import yaml

    config_file = temp_config_dir / "settings.yaml"
    with open(config_file, "w") as f:
        yaml.dump(sample_config, f)

    return config_file


@pytest.fixture
def write_prompts_file(temp_config_dir: Path, sample_prompts: dict) -> Path:
    """
    Write a sample prompts.yaml file.

    Args:
        temp_config_dir: Temporary settings directory
        sample_prompts: Prompts to write

    Returns:
        Path to written prompts file
    """
    import yaml

    prompts_file = temp_config_dir / "prompts.yaml"
    with open(prompts_file, "w") as f:
        yaml.dump(sample_prompts, f)

    return prompts_file


@pytest.fixture
def mock_config_loader(
    sample_config: dict, sample_prompts: dict
) -> Generator[None, None, None]:
    """
    Mock the settings loader to return test data.

    Args:
        sample_config: Configuration to return
        sample_prompts: Prompts to return
    """
    with patch("src.core.config_loader.load_config", return_value=sample_config):
        with patch("src.core.config_loader.load_prompts", return_value=sample_prompts):
            yield

