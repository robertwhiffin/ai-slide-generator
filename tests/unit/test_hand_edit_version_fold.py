"""Hand edits fold into the latest save point (movable boxes, Task 1; spec §6.10).

``ChatService.update_slide`` is the PATCH behind the stage's in-place editor. A hand
edit on a slide no longer adds an entry to the versions list: it overwrites the
deck owner's highest-numbered save point in place with the whole current deck and
its current verification results, keeping that save point's description,
created_at, chat history and spec snapshot. Only when the session has no save point
yet does a hand edit create one, described ``Hand edits on slide N`` (1-based).
Slide-level operations (insert, delete, reorder, duplicate) still add a version.

Everything here runs the REAL ``ChatService`` and the REAL ``SessionManager`` over a
real in-memory SQLite database (the ``deck_with_verdicts`` fixture, the harness of
``tests/unit/test_update_slide_save_point.py``). Nothing on the save-point path is
patched (``create_save_point``, ``create_version``, ``update_latest_version``,
``fold_into_latest_save_point``): every assertion reads the ``slide_deck_versions``
rows, ``list_versions`` or the rows a ``restore_version`` writes, so a test can only
pass by putting the right state in the database.
"""
from __future__ import annotations

import contextlib
import copy
import json
import threading
import uuid
from types import SimpleNamespace
from typing import Any, Dict, List, Optional
from unittest.mock import MagicMock, patch

import pytest

from src.api.services.chat_service import ChatService
from src.api.services.session_manager import SessionManager
from src.database.models.session import SessionSlide, SlideDeckVersion, UserSession
from src.domain.slide import Slide
from src.utils.slide_hash import compute_slide_hash
from tests.unit.conftest import _SLIDE_HTMLS, _insert_three_rows, _make_fake_db, _new_session_id

EDITOR = "hand-edit-fold@example.com"
GENERATED = "Generated 3 slide(s)"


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
        yield SimpleNamespace(
            fixture=fixture, sid=fixture.session_id, sm=sm, service=_worker()
        )


# ---------------------------------------------------------------------------
# Helpers: every read goes to the database.
# ---------------------------------------------------------------------------


def _version_rows(env, sid: Optional[str] = None) -> List[Dict[str, Any]]:
    """The deck owner's ``slide_deck_versions`` rows, oldest first, read raw."""
    sid = sid or env.sid
    db = env.fixture._factory()
    try:
        owner_pk = env.fixture._owner_pk(sid)
        rows = (
            db.query(SlideDeckVersion)
            .filter(SlideDeckVersion.session_id == owner_pk)
            .order_by(SlideDeckVersion.version_number.asc())
            .all()
        )
        return [
            {
                "version_number": r.version_number,
                "description": r.description,
                "created_at": r.created_at,
                "deck": json.loads(r.deck_json),
                "deck_json": r.deck_json,
                "verification_map_json": r.verification_map_json,
                "chat_history_json": r.chat_history_json,
                "deck_spec_json": r.deck_spec_json,
            }
            for r in rows
        ]
    finally:
        db.close()


def _version(env, number: int, sid: Optional[str] = None) -> Dict[str, Any]:
    (row,) = [v for v in _version_rows(env, sid) if v["version_number"] == number]
    return row


def _latest(env, sid: Optional[str] = None) -> Dict[str, Any]:
    return _version_rows(env, sid)[-1]


def _slide_htmls(version: Dict[str, Any]) -> List[str]:
    return [s["html"] for s in version["deck"]["slides"]]


def _generate(env, description: str = GENERATED) -> Dict[str, Any]:
    """The save point a generation turn leaves behind, through the real path."""
    return env.service.create_save_point(session_id=env.sid, description=description)


def _hand_html(tag: str) -> str:
    return f"<div class='slide'><h1>Hand edit {tag}</h1><p>Moved box {tag}</p></div>"


def _add_contributor(env) -> str:
    """A contributor session on the fixture's deck (parent_session_id = owner pk)."""
    contrib_sid = _new_session_id()
    db = env.fixture._factory()
    try:
        db.add(
            UserSession(
                session_id=contrib_sid,
                created_by="contributor@example.com",
                parent_session_id=env.fixture._owner_pk(env.sid),
            )
        )
        db.commit()
    finally:
        db.close()
    return contrib_sid


def _set_deck_mode(env, deck_mode: Optional[str]) -> None:
    db = env.fixture._factory()
    try:
        us = db.query(UserSession).filter(UserSession.session_id == env.sid).one()
        us.deck_mode = deck_mode
        db.commit()
    finally:
        db.close()


def _clear_verification(env) -> None:
    """No slide carries a verdict any more (the map reads back empty)."""
    db = env.fixture._factory()
    try:
        owner_pk = env.fixture._owner_pk(env.sid)
        for row in db.query(SessionSlide).filter(SessionSlide.session_id == owner_pk):
            row.verification_record = None
        db.commit()
    finally:
        db.close()


# ---------------------------------------------------------------------------
# update_slide end to end
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("deck_mode", ["agent", "legacy", None])
def test_hand_save_adds_no_version(env, deck_mode):
    """One save point; a hand edit leaves one, holding the new HTML.

    Every deck folds, Legacy included (spec §6.10: it is the shared save path).
    """
    _set_deck_mode(env, deck_mode)
    _generate(env)
    before = _version_rows(env)
    assert [v["description"] for v in before] == [GENERATED]

    result = env.service.update_slide(env.sid, 1, _hand_html("one"))

    after = _version_rows(env)
    assert len(after) == 1, (
        f"a hand edit must add no version; got {[v['description'] for v in after]}"
    )
    assert len(env.sm.list_versions(env.sid)) == 1
    folded = after[0]
    assert folded["version_number"] == before[0]["version_number"]
    # The save point now holds the deck as it stands: the edit at its index, the
    # other slides as they were.
    assert _slide_htmls(folded)[1] == result["html"]
    assert "Hand edit one" in _slide_htmls(folded)[1]
    assert _slide_htmls(folded)[0] == _slide_htmls(before[0])[0]
    assert _slide_htmls(folded)[2] == _slide_htmls(before[0])[2]
    # The edited slide keeps its identity in the snapshot.
    assert folded["deck"]["slides"][1]["slide_id"] == before[0]["deck"]["slides"][1]["slide_id"]
    # The fold keeps the save point's name and time.
    assert folded["description"] == GENERATED
    assert folded["created_at"] == before[0]["created_at"]


def test_successive_hand_saves_all_land_in_the_one_version(env):
    """Three hand edits on two slides: still one version, carrying the last of each."""
    _generate(env)

    env.service.update_slide(env.sid, 0, _hand_html("a"))
    env.service.update_slide(env.sid, 2, _hand_html("b"))
    last = env.service.update_slide(env.sid, 0, _hand_html("c"))

    rows = _version_rows(env)
    assert [v["description"] for v in rows] == [GENERATED]
    htmls = _slide_htmls(rows[0])
    assert htmls[0] == last["html"] and "Hand edit c" in htmls[0]
    assert "Hand edit b" in htmls[2]
    assert htmls[1] == _SLIDE_HTMLS[1]


def test_rollback_to_previous_generation_keeps_hand_edits(env):
    """Generation v1, a hand edit, generation v2: restoring v1 gives the hand edit."""
    _generate(env)
    hand = env.service.update_slide(env.sid, 1, _hand_html("kept"))

    # Generation v2 rewrites slides 0 and 1 (the hand-edited one too) and saves.
    deck = env.service._get_or_load_deck(env.sid)
    for i in (0, 1):
        deck.slides[i] = Slide(
            html=f"<div class='slide'><h1>Generation two, slide {i + 1}</h1></div>",
            slide_id=deck.slides[i].slide_id,
        )
    env.sm.save_slide_deck(
        session_id=env.sid,
        title=deck.title,
        html_content=deck.knit(),
        scripts_content=deck.scripts,
        slide_count=len(deck.slides),
        deck_dict=deck.to_dict(),
    )
    env.service._invalidate_deck_cache(env.sid)
    _generate(env)
    versions = _version_rows(env)
    assert versions[0]["description"] == GENERATED
    assert "Generation two" in _slide_htmls(versions[-1])[1]

    env.sm.restore_version(env.sid, versions[0]["version_number"])

    restored = [r["html"] for r in env.fixture.row_snapshot()]
    assert restored[1] == hand["html"], (
        "rolling back to the previous generation must land on it with its hand "
        f"edits intact; slide 2 is {restored[1]!r}"
    )
    assert restored[0] == _SLIDE_HTMLS[0]
    assert restored[2] == _SLIDE_HTMLS[2]
    assert all("Generation two" not in h for h in restored)
    # The restore kept the previous generation only: the hand edit made no entry.
    assert [v["description"] for v in env.sm.list_versions(env.sid)] == [GENERATED]


@pytest.mark.parametrize(
    ("index", "expected"),
    [
        (0, "Hand edits on slide 1"),
        (1, "Hand edits on slide 2"),
        (2, "Hand edits on slide 3"),
    ],
)
def test_first_hand_edit_creates_a_version(env, index, expected):
    """No save point yet: a hand edit creates exactly one, named for its slide."""
    assert _version_rows(env) == []

    result = env.service.update_slide(env.sid, index, _hand_html(f"at {index}"))

    rows = _version_rows(env)
    assert [v["description"] for v in rows] == [expected]
    assert [v["description"] for v in env.sm.list_versions(env.sid)] == [expected]
    assert _slide_htmls(rows[0])[index] == result["html"]


def test_a_second_hand_edit_folds_into_the_version_the_first_created(env):
    """The first hand edit creates the save point; the next folds into it."""
    env.service.update_slide(env.sid, 1, _hand_html("first"))
    second = env.service.update_slide(env.sid, 2, _hand_html("second"))

    rows = _version_rows(env)
    assert [v["description"] for v in rows] == ["Hand edits on slide 2"]
    assert "Hand edit first" in _slide_htmls(rows[0])[1]
    assert _slide_htmls(rows[0])[2] == second["html"]


def test_fold_takes_the_whole_deck(env):
    """A notes edit (no save point of its own), then a hand save on another slide:
    the folded save point carries the new notes too."""
    _generate(env)
    (v1,) = _version_rows(env)
    assert v1["deck"]["slides"][0]["speaker_notes"] == ""

    env.service.update_slide_notes(env.sid, 0, speaker_notes="Notes typed by hand")
    assert len(_version_rows(env)) == 1, "a notes edit creates no save point"

    env.service.update_slide(env.sid, 1, _hand_html("after notes"))

    slides = _version(env, v1["version_number"])["deck"]["slides"]
    assert slides[0]["speaker_notes"] == "Notes typed by hand", (
        "the fold writes the whole current deck, notes included"
    )
    assert slides[0]["speaker_notes_source"] == "user"
    assert "Hand edit after notes" in slides[1]["html"]
    assert [v["version_number"] for v in _version_rows(env)] == [v1["version_number"]]


def test_fold_updates_verification_map(env):
    """The folded save point stores the verification map as it is at fold time."""
    _generate(env)
    (v1,) = _version_rows(env)
    map_before = json.loads(v1["verification_map_json"])
    assert map_before, "the fixture's verdicts are in the first save point"

    # Verification finished on slide 3 after the save point was taken.
    hash_3 = compute_slide_hash(_SLIDE_HTMLS[2])
    env.sm.write_slide_verification(
        session_id=env.sid,
        position=2,
        verification_record={hash_3: {"score": 99, "rating": "green", "issues": []}},
    )

    env.service.update_slide(env.sid, 1, _hand_html("verified"))

    folded = _version(env, v1["version_number"])
    current = env.sm.get_verification_map(env.sid)
    assert folded["verification_map_json"] is not None
    stored = json.loads(folded["verification_map_json"])
    assert stored == current
    assert stored != map_before
    assert stored[hash_3]["score"] == 99
    assert len(_version_rows(env)) == 1


def test_fold_stores_no_map_when_the_deck_has_no_verdicts(env):
    """An empty current map is stored as NULL, as create_version stores it."""
    _generate(env)
    (v1,) = _version_rows(env)
    assert v1["verification_map_json"] is not None
    _clear_verification(env)
    assert env.sm.get_verification_map(env.sid) == {}

    env.service.update_slide(env.sid, 1, _hand_html("unverified"))

    folded = _version(env, v1["version_number"])
    assert "Hand edit unverified" in _slide_htmls(folded)[1]
    assert folded["verification_map_json"] is None
    assert len(_version_rows(env)) == 1


def test_contributor_hand_save_folds_into_the_owner_version(env):
    """A contributor's hand edit folds into the deck owner's latest save point."""
    _generate(env)
    contrib_sid = _add_contributor(env)

    result = env.service.update_slide(contrib_sid, 1, _hand_html("contributor"))

    assert _slide_htmls(_version(env, 1))[1] == result["html"]
    rows = _version_rows(env)  # the owner's rows
    assert [v["description"] for v in rows] == [GENERATED]
    assert len(env.sm.list_versions(contrib_sid)) == 1
    # Nothing was written against the contributor's own session row.
    db = env.fixture._factory()
    try:
        contrib_pk = env.fixture._owner_pk(contrib_sid)
        assert (
            db.query(SlideDeckVersion)
            .filter(SlideDeckVersion.session_id == contrib_pk)
            .count()
            == 0
        )
    finally:
        db.close()


_SLIDE_LEVEL_OPERATIONS = {
    "insert": (lambda s, sid: s.insert_slide(sid, 1), "Inserted slide 2"),
    "delete": (lambda s, sid: s.delete_slide(sid, 1), "Deleted slide 2"),
    "reorder": (lambda s, sid: s.reorder_slides(sid, [2, 0, 1]), "Reordered slides"),
    "duplicate": (lambda s, sid: s.duplicate_slide(sid, 1), "Duplicated slide 2"),
}


@pytest.mark.parametrize("operation", sorted(_SLIDE_LEVEL_OPERATIONS))
def test_slide_level_operations_still_version(env, operation):
    """Insert, delete, reorder and duplicate each add a version (pin)."""
    run, description = _SLIDE_LEVEL_OPERATIONS[operation]
    _generate(env)
    (v1,) = _version_rows(env)

    run(env.service, env.sid)

    rows = _version_rows(env)
    assert [v["description"] for v in rows] == [GENERATED, description]
    # The operation did not fold into the save point before it.
    assert rows[0]["deck_json"] == v1["deck_json"]


# ---------------------------------------------------------------------------
# SessionManager.update_latest_version
# ---------------------------------------------------------------------------


def _deck_dict_with(env, index: int, html: str) -> Dict[str, Any]:
    deck = copy.deepcopy(env.sm.get_slide_deck(env.sid))
    deck["slides"][index]["html"] = html
    return deck


def test_update_latest_version_returns_none_and_creates_nothing_without_versions(env):
    deck = _deck_dict_with(env, 0, _hand_html("nowhere"))

    assert env.sm.update_latest_version(env.sid, deck, verification_map={"h": {}}) is None
    assert _version_rows(env) == []


def test_update_latest_version_overwrites_only_the_highest_version(env):
    for n in range(3):
        env.sm.create_version(
            session_id=env.sid,
            description=f"Generated {n}",
            deck_dict=env.sm.get_slide_deck(env.sid),
            verification_map={"seed": {"n": n}},
        )
    before = _version_rows(env)
    assert [v["version_number"] for v in before] == [1, 2, 3]

    deck = _deck_dict_with(env, 2, _hand_html("latest"))
    returned = env.sm.update_latest_version(env.sid, deck, verification_map={"new": {"ok": 1}})

    assert returned == 3
    after = _version_rows(env)
    assert after[:2] == before[:2], "older save points are untouched"
    assert after[2]["deck"] == deck
    assert json.loads(after[2]["verification_map_json"]) == {"new": {"ok": 1}}


def test_update_latest_version_keeps_the_save_point_metadata(env):
    """description, created_at, chat_history_json and deck_spec_json are unchanged."""
    env.fixture.set_raw_deck_spec_json(json.dumps({"spec": "at save point"}))
    env.sm.create_version(
        session_id=env.sid,
        description=GENERATED,
        deck_dict=env.sm.get_slide_deck(env.sid),
        verification_map={"old": {}},
        chat_history=[{"id": 1, "role": "user", "content": "make slides"}],
    )
    (before,) = _version_rows(env)
    assert before["chat_history_json"] is not None
    # The live deck moves on after the save point; the snapshot's spec must not.
    env.fixture.set_raw_deck_spec_json(json.dumps({"spec": "moved on"}))

    env.sm.update_latest_version(
        env.sid, _deck_dict_with(env, 1, _hand_html("meta")), verification_map={"new": {}}
    )

    (after,) = _version_rows(env)
    for key in ("version_number", "description", "created_at", "chat_history_json", "deck_spec_json"):
        assert after[key] == before[key], key
    assert after["deck_json"] != before["deck_json"]


def test_update_latest_version_stores_an_empty_map_as_null(env):
    env.sm.create_version(
        session_id=env.sid,
        description=GENERATED,
        deck_dict=env.sm.get_slide_deck(env.sid),
        verification_map={"old": {"score": 1}},
    )

    env.sm.update_latest_version(env.sid, _deck_dict_with(env, 0, _hand_html("e")), verification_map={})

    assert _latest(env)["verification_map_json"] is None


def test_update_latest_version_writes_the_deck_owner_version(env):
    _generate(env)
    contrib_sid = _add_contributor(env)

    deck = _deck_dict_with(env, 1, _hand_html("via contributor"))
    returned = env.sm.update_latest_version(contrib_sid, deck, verification_map={"c": {}})

    assert returned == 1
    assert _version(env, 1)["deck"] == deck


def test_update_latest_version_leaves_other_decks_alone(env):
    """Another deck's higher-numbered save points are never the target."""
    other_sid = _new_session_id()
    _insert_three_rows(other_sid, env.fixture._factory)
    for n in range(4):
        env.sm.create_version(
            session_id=other_sid,
            description=f"Other {n}",
            deck_dict=env.sm.get_slide_deck(other_sid),
        )
    other_before = _version_rows(env, other_sid)
    _generate(env)

    deck = _deck_dict_with(env, 0, _hand_html("mine"))
    assert env.sm.update_latest_version(env.sid, deck, verification_map=None) == 1

    assert _version(env, 1)["deck"] == deck
    assert _version_rows(env, other_sid) == other_before


# ---------------------------------------------------------------------------
# ChatService.fold_into_latest_save_point
# ---------------------------------------------------------------------------


def _deck_object_with(env, index: int, html: str):
    deck = copy.deepcopy(env.service._get_or_load_deck(env.sid))
    deck.slides[index] = Slide(html=html, slide_id=deck.slides[index].slide_id)
    return deck


def test_fold_into_latest_save_point_writes_the_deck_it_is_given(env):
    _generate(env)
    deck = _deck_object_with(env, 2, _hand_html("given"))

    env.service.fold_into_latest_save_point(env.sid, deck, slide_number=3)

    rows = _version_rows(env)
    assert [v["description"] for v in rows] == [GENERATED]
    assert _slide_htmls(rows[0]) == [s["html"] for s in deck.to_dict()["slides"]]
    assert json.loads(rows[0]["verification_map_json"]) == env.sm.get_verification_map(env.sid)


def test_fold_into_latest_save_point_creates_the_first_version(env):
    deck = _deck_object_with(env, 1, _hand_html("first"))

    env.service.fold_into_latest_save_point(env.sid, deck, slide_number=2)

    rows = _version_rows(env)
    assert [v["description"] for v in rows] == ["Hand edits on slide 2"]
    assert _slide_htmls(rows[0]) == [s["html"] for s in deck.to_dict()["slides"]]


def test_fold_into_latest_save_point_never_raises(env):
    deck = _deck_object_with(env, 0, _hand_html("lost"))

    # An unknown session: the save point cannot be written, the call still returns.
    env.service.fold_into_latest_save_point(
        f"no-such-session-{uuid.uuid4().hex[:8]}", deck, slide_number=1
    )

    assert _version_rows(env) == []
