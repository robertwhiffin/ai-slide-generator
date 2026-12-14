"""scripts/init_database.py (local development) seeds the Databricks Brand style, so it is
a Databricks-content database. It must write the install marker in init_db, which runs
before the style seed and before the html-it seed reads the marker.

Spec: tellr_conversation/egm_htmlit_general/SLIDE-STYLE-DESIGN.md, section 2 (S2).
"""
import importlib.util
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import MagicMock

import pytest

_SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "init_database.py"


def _load_script():
    spec = importlib.util.spec_from_file_location("init_database_script", _SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def script_calls(monkeypatch):
    script = _load_script()
    calls = []

    @contextmanager
    def fake_session():
        yield MagicMock()

    monkeypatch.setattr(script, "init_db", lambda **kw: calls.append(("init_db", kw)))
    monkeypatch.setattr(script, "get_engine", lambda: MagicMock())
    monkeypatch.setattr(script, "seed_deck_prompts", lambda db: calls.append(("prompts", None)))
    monkeypatch.setattr(script, "seed_slide_styles",
                        lambda db: calls.append(("styles", None)))
    monkeypatch.setattr(script, "get_db_session", fake_session)
    # The graph bootstrap and the session factory are imported inside the function.
    monkeypatch.setattr("src.core.database.get_session_local", lambda: None)
    monkeypatch.setattr("src.services.graph_configuration.bootstrap_graph_configuration",
                        lambda sf: MagicMock())
    return script, calls


def test_the_script_writes_the_marker_in_init_db_before_the_styles_are_seeded(script_calls):
    script, calls = script_calls
    # reset=False takes the init_db branch. The MagicMock session reports an existing
    # profile, so the function returns right after the style seed.
    script.initialize_database(reset=False)
    names = [name for name, _ in calls]
    assert calls[0] == ("init_db", {"databricks_install": True})
    assert names.index("init_db") < names.index("styles")
