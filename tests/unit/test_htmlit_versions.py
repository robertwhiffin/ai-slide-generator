"""Task 10: save points, restore, duplicate, and the COMPLETE flags carry an html-it deck's story.

What is pinned here:

* **The post-seal save point.** A completed html-it turn that saved its story
  (``htmlit_saved``) mints exactly one save point, described
  ``html-it deck: wrote the story`` (story version 1) or
  ``html-it deck: revised the story`` (later versions). Its ``deck_json`` is the
  story's ``save_point_snapshot`` plus the topic count as ``slide_count``. A turn
  that saved nothing (``discuss``) mints none. The path makes no kind lookup, so a
  failed ``session_kind`` never costs the version. No html-it turn writes
  ``session_slides``.
* **The COMPLETE metadata.** An html-it turn's metadata gains ``"htmlit_deck": True``
  and ``"htmlit_saved": <bool>``. A slides turn's metadata stays exactly
  ``{"engine_mode", "architect_intent"}`` (binding ruling).
* **``create_version``** takes the story only from ``deck_dict["htmlit_story"]``
  and then sets ``slide_count`` to its topic count. It never reads the story row:
  a slide save point on an owner that has a story stores exactly the deck it was
  given.
* **``POST /api/slides/versions/create``** saves an html-it deck (it has no
  slides) and reports the topic count. **Restore** puts the save point's story back
  and the deck row's ``slide_count`` to its topic count; a save point with no story
  leaves the current story. **Duplicate** (live and from a version) copies the
  story at version 1, with the topic count on the new deck row.
* A kind lookup that fails is the 503 with the Global Constraints text, on both
  ``versions/create`` and ``duplicate``.

How the tests are built
-----------------------
* The rollback suite's real, file-backed SQLite (``env`` from
  ``tests/unit/test_generation_rollback.py``): every ``get_db_session`` is routed
  onto it, and every ``TestClient`` worker thread sees the same rows.
* A turn is the REAL graph limb, ``ChatService._send_message_streaming_graph``, with
  a live ``chat_requests`` row (``create_chat_request`` + ``start_chat_request``)
  and the real ``seal_generation`` (a live turn with no snapshot seals vacuously).
  Only ``invoke_graph`` is replaced, as ``tests/unit/test_job_queue_rollback.py``
  does. Its stand-in saves the story the way the story writer does
  (``htmlit_deck.save_story`` under the turn's request id) and returns the final
  state a real html-it turn ends with.
* Stories outside a turn are saved with ``save_story`` too (no request id: the
  fence lets it through), so the deck row exists as it does for every real
  html-it deck.

This module's name contains ``htmlit``, so Ruling R1's autouse fixture leaves the
real ``session_kind`` in place here.
"""

from __future__ import annotations

import json
import pathlib
import uuid
from typing import Any, Dict, List, Optional

import pytest
from fastapi.testclient import TestClient

from src.api.schemas.streaming import StreamEventType
from src.api.services.chat_service import ChatService
from src.api.services.session_manager import SessionManager, get_session_manager
from src.core.database import get_db_session
from src.services import htmlit_deck
from src.services.generation_fence import start_chat_request
from src.services.graph.state import scoped
from tests.unit.test_generation_rollback import (  # noqa: F401  (fixtures)
    OWNER,
    _no_request_id_in_context,
    env,
    in_turn,
)

FIX = pathlib.Path(__file__).parent / "fixtures" / "htmlit_stories"
POV = json.loads((FIX / "pov_example.json").read_text())  # 9 topics
DEMO = json.loads((FIX / "demo_example.json").read_text())  # 10 topics, another title

#: Global Constraints copy, exact.
WROTE = "html-it deck: wrote the story"
REVISED = "html-it deck: revised the story"
UNAVAILABLE = "Tellr couldn't check this deck right now. Try again in a minute."


def _stored(story: dict) -> dict:
    """The whole ``deck_json`` an html-it save point stores for *story*."""
    return {**htmlit_deck.save_point_snapshot(story), "slide_count": htmlit_deck.topic_count(story)}


def _boom(*args, **kwargs):
    raise htmlit_deck.HtmlitKindUnavailableError("db down")


# ---------------------------------------------------------------------------
# The environment
# ---------------------------------------------------------------------------
class _GraphStub:
    """Stands in for ``src.services.graph.builder.invoke_graph``.

    Runs :attr:`body` under the turn's request id (as the real one binds it), then
    returns :attr:`state`, the final state the graph limb reads."""

    def __init__(self) -> None:
        self.body = None
        self.state: Dict[str, Any] = {}

    def __call__(self, session_id, initial=None, *, emitter=None, request_id=None, **kwargs):
        if self.body is not None:
            with in_turn(request_id):
                self.body(session_id)
        return self.state


class TurnEnv:
    def __init__(self, env, monkeypatch) -> None:
        from src.api.main import app
        from src.core.permission_context import PermissionContext

        self.env = env
        self.graph = _GraphStub()
        monkeypatch.setattr("src.services.graph.builder.invoke_graph", self.graph)
        # The routes' own permission checks pass for the owner.
        monkeypatch.setattr(
            "src.api.routes.slides._check_deck_permission_for_session", lambda *a, **k: None
        )
        monkeypatch.setattr("src.api.routes.sessions._check_deck_permission_for_session",
                            lambda *a, **k: None)
        # The duplicate route's current user, and duplicate_session's deck check.
        monkeypatch.setattr("src.api.routes.sessions.get_current_user", lambda: OWNER)
        ctx = PermissionContext(user_id="owner-uid", user_name=OWNER)
        monkeypatch.setattr("src.core.permission_context.get_permission_context", lambda: ctx)
        self.client = TestClient(app, raise_server_exceptions=False)
        self.sid = env.new_session(created_by=OWNER, title="MK-VERSIONS", pinned=True)

    # -- writes -------------------------------------------------------------
    def store(self, story: dict, sid: Optional[str] = None) -> int:
        """Save *story* on the owner outside any turn, as Task 7's writer does."""
        return htmlit_deck.save_story(sid or self.sid, story, graph_release_id=self.env.release_id)

    def complete_turn(self, *, intent: str, htmlit_saved: Any, story: Optional[dict] = None,
                      htmlit: bool = True) -> Dict[str, Any]:
        """One completed graph turn; returns its COMPLETE event's metadata."""
        sm = get_session_manager()
        rid = sm.create_chat_request(self.sid, created_by=OWNER)
        with get_db_session() as db:
            assert start_chat_request(db, rid), "the turn could not start"
        t = f"turn-{uuid.uuid4().hex[:8]}"
        release_id = self.env.release_id

        def body(session_id):
            if story is not None:
                htmlit_deck.save_story(session_id, story, graph_release_id=release_id)

        self.graph.body = body
        self.graph.state = {
            "architect_intent": intent,
            "htmlit_deck": scoped(t, htmlit),
            "htmlit_saved": scoped(t, htmlit_saved),
            "turn_id": t,
        }
        events = list(
            ChatService()._send_message_streaming_graph(self.sid, "MK-USER", request_id=rid)
        )
        complete = [e for e in events if e.type == StreamEventType.COMPLETE]
        assert len(complete) == 1, [e.type for e in events]
        return complete[0].metadata

    def mint_raw_version(self, deck_json: dict) -> int:
        """A save point written straight through ``create_version``."""
        return SessionManager().create_version(self.sid, "raw", deck_json)["version_number"]

    def create_version(self, description: str):
        return self.client.post(
            "/api/slides/versions/create",
            json={"session_id": self.sid, "description": description},
        )

    def restore(self, n: int):
        return self.client.post(f"/api/slides/versions/{n}/restore", json={"session_id": self.sid})

    def duplicate_response(self, version_number: Optional[int] = None):
        body = {} if version_number is None else {"version_number": version_number}
        return self.client.post(f"/api/sessions/{self.sid}/duplicate", json=body)

    def duplicate(self, version_number: Optional[int] = None) -> str:
        r = self.duplicate_response(version_number)
        assert r.status_code == 201, (r.status_code, r.text)
        return r.json()["session_id"]

    # -- reads --------------------------------------------------------------
    def save_points(self, sid: Optional[str] = None) -> List[Dict[str, Any]]:
        pk = self.env.pk(sid or self.sid)
        rows = [r for r in self.env.tables()["slide_deck_versions"] if r["session_id"] == pk]
        return sorted(rows, key=lambda r: r["version_number"])

    def deck_row(self, sid: Optional[str] = None) -> Optional[Dict[str, Any]]:
        return self.env.deck_row(sid or self.sid)

    def slide_rows(self, sid: Optional[str] = None) -> List[Dict[str, Any]]:
        pk = self.env.pk(sid or self.sid)
        return [r for r in self.env.tables()["session_slides"] if r["session_id"] == pk]

    def session_ids(self) -> List[str]:
        return sorted(r["session_id"] for r in self.env.tables()["user_sessions"])


@pytest.fixture
def turn_env(env, monkeypatch):
    htmlit_deck.clear_build_cache()
    yield TurnEnv(env, monkeypatch)
    htmlit_deck.clear_build_cache()


# ---------------------------------------------------------------------------
# The post-seal save point and the COMPLETE metadata
# ---------------------------------------------------------------------------
def test_one_save_point_per_saving_turn_and_none_on_discuss(turn_env):
    assert htmlit_deck.topic_count(POV) != htmlit_deck.topic_count(DEMO)

    turn_env.complete_turn(intent="build", htmlit_saved=True, story=POV)
    turn_env.complete_turn(intent="discuss", htmlit_saved=None)

    [sp] = turn_env.save_points()
    assert sp["description"] == WROTE
    assert json.loads(sp["deck_json"]) == _stored(POV)
    assert json.loads(sp["deck_json"])["slide_count"] == htmlit_deck.topic_count(POV)

    turn_env.complete_turn(intent="edit", htmlit_saved=True, story=DEMO)

    points = turn_env.save_points()
    assert [p["description"] for p in points] == [WROTE, REVISED]
    assert json.loads(points[-1]["deck_json"]) == _stored(DEMO)
    # No html-it turn writes session_slides.
    assert turn_env.slide_rows() == []


def test_a_turn_that_did_not_save_mints_no_save_point_even_on_a_build(turn_env):
    """``htmlit_saved`` decides, not the intent: a build whose story was not saved
    mints nothing, though an earlier turn left a story on the owner."""
    turn_env.complete_turn(intent="build", htmlit_saved=True, story=POV)
    assert [p["description"] for p in turn_env.save_points()] == [WROTE]

    turn_env.complete_turn(intent="build", htmlit_saved=None)

    assert [p["description"] for p in turn_env.save_points()] == [WROTE]


def test_complete_metadata_carries_the_html_it_flags(turn_env):
    meta = turn_env.complete_turn(intent="build", htmlit_saved=True, story=POV)
    assert meta == {
        "engine_mode": "graph",
        "architect_intent": "build",
        "htmlit_deck": True,
        "htmlit_saved": True,
    }

    meta = turn_env.complete_turn(intent="discuss", htmlit_saved=None)
    assert meta == {
        "engine_mode": "graph",
        "architect_intent": "discuss",
        "htmlit_deck": True,
        "htmlit_saved": False,
    }


def test_a_slides_turn_complete_metadata_has_no_html_it_keys(turn_env):
    """Regression guard (binding ruling): the flags appear only on an html-it turn."""
    meta = turn_env.complete_turn(intent="build", htmlit_saved=None, htmlit=False)
    assert meta == {"engine_mode": "graph", "architect_intent": "build"}


def test_the_post_seal_save_point_survives_a_failed_kind_lookup(turn_env, monkeypatch):
    monkeypatch.setattr(htmlit_deck, "session_kind", _boom)

    turn_env.complete_turn(intent="build", htmlit_saved=True, story=POV)

    [sp] = turn_env.save_points()
    assert sp["description"] == WROTE
    assert json.loads(sp["deck_json"]) == _stored(POV)


# ---------------------------------------------------------------------------
# create_version
# ---------------------------------------------------------------------------
def test_a_slide_save_point_via_create_version_has_no_htmlit_story(turn_env):
    """Regression guard (Morgan's 2026-12-07 ruling): ``create_version`` takes the
    story only from its ``deck_dict``. The owner here HAS a story, and the slide
    save point still stores exactly the deck it was given."""
    turn_env.store(POV)
    deck = {
        "title": "MK slide deck",
        "slides": [{"html": "<div class='slide'>A</div>"}, {"html": "<div class='slide'>B</div>"}],
    }

    info = SessionManager().create_version(turn_env.sid, "Generated 2 slide(s)", deck)

    assert info["slide_count"] == 2
    [sp] = turn_env.save_points()
    assert json.loads(sp["deck_json"]) == deck


def test_create_version_given_a_story_stores_the_topic_count(turn_env):
    info = SessionManager().create_version(
        turn_env.sid, "MK", htmlit_deck.save_point_snapshot(POV)
    )

    assert info["slide_count"] == htmlit_deck.topic_count(POV)
    [sp] = turn_env.save_points()
    assert json.loads(sp["deck_json"]) == _stored(POV)


# ---------------------------------------------------------------------------
# The routes: create, restore, duplicate
# ---------------------------------------------------------------------------
def test_versions_create_reports_the_topic_count_and_restore_round_trips(turn_env):
    turn_env.store(POV)

    r = turn_env.create_version("mine")

    assert r.status_code == 200, r.text
    assert r.json()["slide_count"] == htmlit_deck.topic_count(POV)
    assert r.json()["description"] == "mine"
    n = r.json()["version_number"]
    [sp] = turn_env.save_points()
    assert (sp["version_number"], sp["description"]) == (n, "mine")
    assert json.loads(sp["deck_json"]) == _stored(POV)

    turn_env.store(DEMO)
    assert turn_env.deck_row()["slide_count"] == htmlit_deck.topic_count(DEMO)

    r = turn_env.restore(n)

    assert r.status_code == 200, r.text
    assert htmlit_deck.load(turn_env.sid)["story"] == POV
    assert turn_env.deck_row()["slide_count"] == htmlit_deck.topic_count(POV)
    assert turn_env.slide_rows() == []


def test_a_restore_that_has_no_story_leaves_the_current_one(turn_env):
    turn_env.store(POV)
    r = turn_env.create_version("a")
    assert r.status_code == 200, r.text
    with_story = r.json()["version_number"]
    turn_env.store(DEMO)
    no_story = turn_env.mint_raw_version({"title": "no story", "slides": []})
    assert htmlit_deck.STORY_KEY not in json.loads(turn_env.save_points()[-1]["deck_json"])

    assert turn_env.restore(no_story).status_code == 200
    assert htmlit_deck.load(turn_env.sid)["story"] == DEMO

    # The same restore with a story does change it.
    assert turn_env.restore(with_story).status_code == 200
    assert htmlit_deck.load(turn_env.sid)["story"] == POV


def test_duplicate_live_and_from_a_version(turn_env):
    turn_env.store(DEMO)
    assert turn_env.store(POV) == 2  # the copy starts again at version 1

    live = turn_env.duplicate()

    assert live != turn_env.sid
    loaded = htmlit_deck.load(live)
    assert (loaded["story"], loaded["version"]) == (POV, 1)
    assert turn_env.deck_row(live)["slide_count"] == htmlit_deck.topic_count(POV)
    assert htmlit_deck.session_kind(live) == "htmlit"

    r = turn_env.create_version("v")
    assert r.status_code == 200, r.text
    n = r.json()["version_number"]
    turn_env.store(DEMO)

    old = turn_env.duplicate(version_number=n)

    loaded = htmlit_deck.load(old)
    assert (loaded["story"], loaded["version"]) == (POV, 1)
    assert turn_env.deck_row(old)["slide_count"] == htmlit_deck.topic_count(POV)
    assert htmlit_deck.session_kind(old) == "htmlit"
    assert turn_env.slide_rows(old) == []
    # The source keeps its own story.
    assert htmlit_deck.load(turn_env.sid)["story"] == DEMO


def test_create_version_and_duplicate_answer_503_when_the_kind_cannot_be_read(turn_env, monkeypatch):
    assert htmlit_deck.KIND_UNAVAILABLE_DETAIL == UNAVAILABLE
    turn_env.store(POV)
    # Both routes succeed on this deck while the kind can be read.
    assert turn_env.create_version("ok").status_code == 200
    turn_env.duplicate()
    points, sessions = turn_env.save_points(), turn_env.session_ids()

    monkeypatch.setattr(htmlit_deck, "session_kind", _boom)

    r = turn_env.create_version("v")
    assert r.status_code == 503, (r.status_code, r.text)
    assert r.json()["detail"] == UNAVAILABLE
    r = turn_env.duplicate_response()
    assert r.status_code == 503, (r.status_code, r.text)
    assert r.json()["detail"] == UNAVAILABLE
    # Neither wrote anything.
    assert turn_env.save_points() == points
    assert turn_env.session_ids() == sessions


def test_a_live_duplicate_counts_the_story_topics_not_the_source_deck_row(turn_env):
    """Task 10 review pin: the copy's ``slide_count`` is the story's topic count even
    when the source deck row's count is stale (it is not simply copied)."""
    from src.database.models import SessionSlideDeck

    turn_env.store(POV)
    pk = turn_env.env.pk(turn_env.sid)
    with get_db_session() as db:
        db.query(SessionSlideDeck).filter(SessionSlideDeck.session_id == pk).one().slide_count = 0
    assert turn_env.deck_row()["slide_count"] == 0

    live = turn_env.duplicate()

    assert turn_env.deck_row(live)["slide_count"] == htmlit_deck.topic_count(POV)


# ---------------------------------------------------------------------------
# Final review I1: an html-it deck row never carries the story-bearing blob
# ---------------------------------------------------------------------------
def _slides_read(turn_env, sid: Optional[str] = None) -> Dict[str, Any]:
    r = turn_env.client.get(f"/api/sessions/{sid or turn_env.sid}/slides")
    assert r.status_code == 200, (r.status_code, r.text)
    return r.json()


def test_the_slides_read_after_restore_then_edit_reports_the_live_story(turn_env):
    """Restore, then a later story write: the slides read's count and title are the
    live story's, not the restored save point's (the restore left no blob behind)."""
    assert htmlit_deck.topic_count(POV) != htmlit_deck.topic_count(DEMO)
    assert POV["title"] != DEMO["title"]
    turn_env.store(POV)
    r = turn_env.create_version("pov")
    assert r.status_code == 200, r.text
    n = r.json()["version_number"]
    turn_env.store(DEMO)

    assert turn_env.restore(n).status_code == 200
    assert turn_env.deck_row()["deck_json"] is None
    turn_env.store(DEMO)

    body = _slides_read(turn_env)
    deck = body["slide_deck"]
    assert turn_env.deck_row()["slide_count"] == htmlit_deck.topic_count(DEMO)
    assert deck["slide_count"] == htmlit_deck.topic_count(DEMO)
    assert deck["title"] == DEMO["title"]
    assert htmlit_deck.STORY_KEY not in deck
    assert body["htmlit"]["title"] == DEMO["title"]


def test_a_duplicate_from_a_version_then_edit_reports_the_live_story(turn_env):
    """The same for a copy made from a save point: its deck row has no blob, so a
    later story write on the copy shows in its slides read."""
    turn_env.store(POV)
    r = turn_env.create_version("pov")
    assert r.status_code == 200, r.text
    copy = turn_env.duplicate(version_number=r.json()["version_number"])
    assert turn_env.deck_row(copy)["deck_json"] is None

    turn_env.store(DEMO, sid=copy)

    deck = _slides_read(turn_env, copy)["slide_deck"]
    assert deck["slide_count"] == htmlit_deck.topic_count(DEMO)
    assert deck["title"] == DEMO["title"]
    assert htmlit_deck.STORY_KEY not in deck
