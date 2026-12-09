"""The save point a hand edit writes (in-place text editing; hand layout, spec §6.10).

``ChatService.update_slide`` is the PATCH behind the stage's in-place editor. A hand
edit never adds an entry to the versions list: it folds into the session's latest
save point. Only when the session has no save point yet does it create one, read
"Hand edits on slide N" (N is 1-based), so it is told apart in the save-point list
from the agent's own "Edited slide N" entries.

The REAL ``update_slide`` runs against the real SQLite fixture (the harness of
``tests/unit/test_speaker_notes_save.py``). Nothing on the save-point path is
patched: the ``slide_deck_versions`` rows are read back. Several indices are driven
so a hard-coded string cannot pass. The fold itself is covered in depth by
``tests/unit/test_hand_edit_version_fold.py``.
"""
from __future__ import annotations

import contextlib
import json
import threading
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from src.api.services.chat_service import ChatService
from src.api.services.session_manager import SessionManager
from src.database.models.session import SlideDeckVersion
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


def _versions(env):
    """(version_number, description, slide htmls) of every save point, oldest first."""
    db = env.fixture._factory()
    try:
        rows = (
            db.query(SlideDeckVersion)
            .filter(SlideDeckVersion.session_id == env.fixture._owner_pk(env.sid))
            .order_by(SlideDeckVersion.version_number.asc())
            .all()
        )
        return [
            (
                r.version_number,
                r.description,
                [s["html"] for s in json.loads(r.deck_json)["slides"]],
            )
            for r in rows
        ]
    finally:
        db.close()


@pytest.mark.parametrize(
    ("index", "expected"),
    [
        (0, "Hand edits on slide 1"),
        (1, "Hand edits on slide 2"),
        (2, "Hand edits on slide 3"),
    ],
)
def test_update_slide_save_point_says_hand_edits_on_slide_n(env, index, expected):
    """No save point yet: the hand edit creates one, named for its slide."""
    new_html = f"<div class='slide'><h1>Hand edit at {index}</h1></div>"
    before = env.fixture.row_snapshot()[index]["html"]
    assert "Hand edit" not in before
    assert _versions(env) == []

    env.service.update_slide(env.sid, index, new_html)

    versions = _versions(env)
    assert [description for _, description, _ in versions] == [expected]
    assert f"Hand edit at {index}" in versions[0][2][index]
    # The HTML save really landed, so the test cannot pass on a path that skipped
    # the persist.
    assert f"Hand edit at {index}" in env.fixture.row_snapshot()[index]["html"]


@pytest.mark.parametrize("index", [0, 1, 2])
def test_update_slide_after_a_save_point_adds_none(env, index):
    """With a save point already there, the hand edit folds into it."""
    env.service.create_save_point(session_id=env.sid, description="Generated 3 slide(s)")
    ((number, _, _),) = _versions(env)
    new_html = f"<div class='slide'><h1>Hand edit at {index}</h1></div>"

    env.service.update_slide(env.sid, index, new_html)

    versions = _versions(env)
    assert [(n, d) for n, d, _ in versions] == [(number, "Generated 3 slide(s)")]
    assert f"Hand edit at {index}" in versions[0][2][index]
    assert f"Hand edit at {index}" in env.fixture.row_snapshot()[index]["html"]
