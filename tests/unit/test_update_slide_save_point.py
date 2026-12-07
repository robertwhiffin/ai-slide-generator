"""The save point a hand edit writes (in-place text editing, Task 5).

``ChatService.update_slide`` is the PATCH behind the stage's in-place text editor.
Its save point must read "Edited text on slide N" (N is 1-based), so a hand edit is
told apart in the save-point list from the agent's own "Edited slide N" entries.

The REAL ``update_slide`` runs against the real SQLite fixture (the harness of
``tests/unit/test_speaker_notes_save.py``); only ``create_save_point`` is patched, and
the description it received is read. Several indices are driven so a hard-coded
string cannot pass.
"""
from __future__ import annotations

import contextlib
import threading
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from src.api.services.chat_service import ChatService
from src.api.services.session_manager import SessionManager
from tests.unit.conftest import _make_fake_db

EDITOR = "save-point-editor@example.com"


def _worker() -> ChatService:
    """A ChatService with its own deck cache (as ``make_worker()`` builds one)."""
    worker = ChatService.__new__(ChatService)
    worker.agent = MagicMock()
    worker._deck_cache = {}
    worker._cache_lock = threading.Lock()
    return worker


@pytest.fixture
def env(deck_with_verdicts):
    fixture = deck_with_verdicts
    sm = SessionManager()
    with contextlib.ExitStack() as stack:
        stack.enter_context(fixture._patched())
        stack.enter_context(
            patch("src.api.services.chat_service.get_session_manager", return_value=sm)
        )
        stack.enter_context(
            patch("src.api.services.chat_service.get_current_username", return_value=EDITOR)
        )
        stack.enter_context(
            patch(
                "src.api.services.slide_repository.get_db_session",
                _make_fake_db(fixture._factory),
            )
        )
        yield SimpleNamespace(fixture=fixture, sid=fixture.session_id, service=_worker())


@pytest.mark.parametrize(
    ("index", "expected"),
    [
        (0, "Edited text on slide 1"),
        (1, "Edited text on slide 2"),
        (2, "Edited text on slide 3"),
    ],
)
def test_update_slide_save_point_says_edited_text_on_slide_n(env, index, expected):
    new_html = f"<div class='slide'><h1>Hand edit at {index}</h1></div>"
    before = env.fixture.row_snapshot()[index]["html"]
    assert "Hand edit" not in before

    with patch.object(env.service, "create_save_point") as create:
        env.service.update_slide(env.sid, index, new_html)

    create.assert_called_once()
    assert create.call_args.kwargs["session_id"] == env.sid
    assert create.call_args.kwargs["description"] == expected
    # The HTML save really landed, so the test cannot pass on a path that skipped
    # both the persist and the save point.
    assert f"Hand edit at {index}" in env.fixture.row_snapshot()[index]["html"]
