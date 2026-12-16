"""Task 5: read and save an html-it deck's story on the server, and keep a person's edits through every write.

What is pinned here (brief ``task-5-brief.md``, rulings ``task-5-constraints.md``, Corrections 12 and 13):

* ``PERSON_EDIT_KEYS`` is the tuple ``("lines",)`` and ``STORY_EDIT_MAX_BYTES`` is 262144.
* ``keep_person_edits(story, current, *, pasted)``: the stored ``deck.lines`` survive a story that drops or rewrites
  them; a written story's own ``deck.lines`` go; for any other key in ``PERSON_EDIT_KEYS`` (read at call time, so a
  test monkeypatches a second key) the stored value wins, a written story loses a value the stored story lacks, and
  a pasted story keeps its own where none is stored. A new story with no ``deck`` keeps the stored edits
  (Correction 13); with nothing stored no ``deck`` is added. Neither input is changed.
* ``story_for_editing``: a deep copy with no person-edit keys under ``deck``; the input is unchanged.
* ``save_story_edit``: version up by one; the stored story is the edit plus the stored lines; the deck row's
  ``title``, ``slide_count`` and ``deck_json`` follow; one ``save_deck`` event for the acting session; no save point;
  no turn fence; a stale version, a refused story or a missing story raises and writes nothing; a contributor
  writes its owner's row.
* ``GET`` and ``PUT /api/slides/htmlit/story`` in the constraints' order of checks: 403, 409 (not html-it), 413,
  423, 409 (busy), 409 (stale), 400 with at most 8 reasons, 404 for a GET with no story.

New symbols are read off ``htmlit_deck`` inside each test, so a missing one fails that test, not the module.
"""
from __future__ import annotations

import copy
import json
import pathlib

import pytest

from src.api.services.session_manager import VersionConflictError, get_session_manager
from src.database.models.profile_contributor import PermissionLevel
from src.services import htmlit_deck
from tests.unit.test_generation_rollback import (  # noqa: F401  (fixtures)
    OWNER,
    _no_request_id_in_context,
    env,
)
from tests.unit.test_htmlit_routes import _AppClient

FIX = pathlib.Path(__file__).parent / "fixtures" / "htmlit_stories"
DEMO = json.loads((FIX / "demo_example.json").read_text())  # 10 topics
POV = json.loads((FIX / "pov_example.json").read_text())  # 9 topics, the same title and close topics


# Task 17a (contract C1): every story a turn or a Story view save stores carries its effective deck.builds. A story
# with no field builds as Medium, on big-picture and story.
MEDIUM = {"level": "medium", "topics": ["big-picture", "story"]}


def _medium(story: dict) -> dict:
    """*story* as it is stored after a turn or a Story view save: with exactly the Medium default deck.builds."""
    out = copy.deepcopy(story)
    out.setdefault("deck", {})["builds"] = copy.deepcopy(MEDIUM)
    return out


MINE = {"title/settled": "Mine.", "close/notes": "Also mine."}
URL = "/api/slides/htmlit/story"


@pytest.fixture(autouse=True)
def _fresh_cache():
    htmlit_deck.clear_build_cache()
    yield
    htmlit_deck.clear_build_cache()


def _with(story: dict, **deck_keys) -> dict:
    """A copy of *story* with these keys set under ``deck``."""
    out = copy.deepcopy(story)
    out.setdefault("deck", {}).update(copy.deepcopy(deck_keys))
    return out


def _without_deck(story: dict) -> dict:
    out = copy.deepcopy(story)
    out.pop("deck", None)
    return out


# --- the constants ----------------------------------------------------------------------


def test_the_person_edit_keys_are_exact_and_the_edit_size_is_256_kib():
    assert htmlit_deck.PERSON_EDIT_KEYS == ("lines", "text", "layout", "look", "added", "deleted", "builds_level")  # Task 17b
    assert type(htmlit_deck.PERSON_EDIT_KEYS) is tuple
    assert htmlit_deck.STORY_EDIT_MAX_BYTES == 262144


# --- keep_person_edits ------------------------------------------------------------------


def test_stored_lines_survive_a_story_that_drops_them():
    stored = _with(DEMO, lines=MINE)
    answer = copy.deepcopy(DEMO)
    answer["title"] = "A revised title"
    kept = htmlit_deck.keep_person_edits(answer, stored, pasted=False)
    expected = _with(answer, lines=MINE)
    assert kept == expected


def test_stored_lines_survive_a_story_that_rewrites_them_and_the_model_s_own_lines_go():
    stored = _with(DEMO, lines=MINE)
    answer = _with(DEMO, lines={"title/settled": "The model's own.", "big-picture/notes": "Model notes."})
    kept = htmlit_deck.keep_person_edits(answer, stored, pasted=False)
    assert kept == _with(DEMO, lines=MINE)


def test_a_written_story_s_own_lines_are_dropped_when_none_are_stored():
    answer = _with(DEMO, lines={"title/settled": "Model."})
    assert htmlit_deck.keep_person_edits(answer, None, pasted=False) == DEMO
    assert htmlit_deck.keep_person_edits(answer, copy.deepcopy(DEMO), pasted=False) == DEMO


def test_a_pasted_story_keeps_its_own_lines_under_the_stored_ones():
    stored = _with(DEMO, lines={"title/settled": "Mine."})
    pasted = _with(DEMO, lines={"title/settled": "Pasted.", "close/notes": "Pasted notes."})
    kept = htmlit_deck.keep_person_edits(pasted, stored, pasted=True)
    assert kept == _with(DEMO, lines={"title/settled": "Mine.", "close/notes": "Pasted notes."})


def test_a_second_person_edit_key_keeps_its_stored_value_over_the_model_s(monkeypatch):
    monkeypatch.setattr(htmlit_deck, "PERSON_EDIT_KEYS", ("lines", "text"))
    mine_text = {"title/t0": "My words."}
    stored = _with(DEMO, lines=MINE, text=mine_text)

    rewritten = _with(DEMO, text={"title/t0": "Model words.", "close/t1": "More model words."})
    assert htmlit_deck.keep_person_edits(rewritten, stored, pasted=False) == _with(DEMO, lines=MINE, text=mine_text)

    dropped = copy.deepcopy(DEMO)
    assert htmlit_deck.keep_person_edits(dropped, stored, pasted=False) == _with(DEMO, lines=MINE, text=mine_text)

    # A pasted story never beats a stored value either.
    pasted = _with(DEMO, text={"title/t0": "Pasted words."})
    assert htmlit_deck.keep_person_edits(pasted, stored, pasted=True) == _with(DEMO, lines=MINE, text=mine_text)


def test_a_second_key_the_stored_story_lacks_goes_from_a_written_story_and_stays_in_a_pasted_one(monkeypatch):
    monkeypatch.setattr(htmlit_deck, "PERSON_EDIT_KEYS", ("lines", "text"))
    own_text = {"title/t0": "Words in the new story."}
    new = _with(DEMO, text=own_text)
    for stored in (None, copy.deepcopy(DEMO), _with(DEMO, lines=MINE)):
        written = htmlit_deck.keep_person_edits(new, stored, pasted=False)
        assert "text" not in written["deck"], stored
        pasted = htmlit_deck.keep_person_edits(new, stored, pasted=True)
        assert pasted["deck"]["text"] == own_text, stored
    assert htmlit_deck.keep_person_edits(new, None, pasted=False) == DEMO
    assert htmlit_deck.keep_person_edits(new, None, pasted=True) == new


def test_a_story_with_no_deck_keeps_the_stored_lines():
    """Correction 13: ``deck`` is optional, and a model story without one must not lose a person's lines."""
    answer = _without_deck(DEMO)
    kept = htmlit_deck.keep_person_edits(answer, _with(DEMO, lines=MINE), pasted=False)
    expected = copy.deepcopy(answer)
    expected["deck"] = {"lines": MINE}
    assert kept == expected


def test_a_story_with_no_deck_keeps_every_stored_person_edit(monkeypatch):
    monkeypatch.setattr(htmlit_deck, "PERSON_EDIT_KEYS", ("lines", "text"))
    mine_text = {"title/t0": "My words."}
    answer = _without_deck(DEMO)
    kept = htmlit_deck.keep_person_edits(answer, _with(DEMO, lines=MINE, text=mine_text), pasted=False)
    expected = copy.deepcopy(answer)
    expected["deck"] = {"lines": MINE, "text": mine_text}
    assert kept == expected
    # Only the second key stored: the deck is still added for it.
    only_text = htmlit_deck.keep_person_edits(answer, _with(DEMO, text=mine_text), pasted=False)
    expected = copy.deepcopy(answer)
    expected["deck"] = {"text": mine_text}
    assert only_text == expected


def test_a_story_with_no_deck_gets_no_deck_when_nothing_is_stored():
    answer = _without_deck(DEMO)
    for stored in (None, _without_deck(DEMO), copy.deepcopy(DEMO)):
        kept = htmlit_deck.keep_person_edits(answer, stored, pasted=False)
        assert kept == answer and "deck" not in kept, stored


def test_keep_person_edits_changes_neither_input(monkeypatch):
    monkeypatch.setattr(htmlit_deck, "PERSON_EDIT_KEYS", ("lines", "text"))
    stored = _with(DEMO, lines=MINE, text={"title/t0": "My words."})
    answer = _with(DEMO, lines={"title/settled": "Model."}, text={"title/t0": "Model words."})
    no_deck = _without_deck(DEMO)
    stored0, answer0, no_deck0 = copy.deepcopy(stored), copy.deepcopy(answer), copy.deepcopy(no_deck)

    kept = htmlit_deck.keep_person_edits(answer, stored, pasted=False)
    kept_no_deck = htmlit_deck.keep_person_edits(no_deck, stored, pasted=False)
    assert (stored, answer, no_deck) == (stored0, answer0, no_deck0)
    # The result shares nothing the caller can reach through it.
    kept["deck"]["lines"]["title/settled"] = "changed"
    kept["deck"]["text"]["title/t0"] = "changed"
    kept_no_deck["deck"]["lines"]["close/notes"] = "changed"
    assert stored == stored0 and answer == answer0 and no_deck == no_deck0


# --- story_for_editing ------------------------------------------------------------------


def test_story_for_editing_has_no_lines_and_leaves_the_input_unchanged():
    stored = _with(DEMO, lines=MINE)
    before = copy.deepcopy(stored)
    out = htmlit_deck.story_for_editing(stored)
    assert out == DEMO
    assert stored == before
    out["deck"]["eyebrow"] = "changed"
    out["story"]["company"] = "changed"
    assert stored == before, "the copy is deep"


def test_story_for_editing_removes_every_person_edit_key(monkeypatch):
    monkeypatch.setattr(htmlit_deck, "PERSON_EDIT_KEYS", ("lines", "text"))
    stored = _with(DEMO, lines=MINE, text={"title/t0": "My words."})
    before = copy.deepcopy(stored)
    assert htmlit_deck.story_for_editing(stored) == DEMO
    assert stored == before


def test_story_for_editing_keeps_an_emptied_deck_and_a_story_with_no_deck():
    only_lines = _with(_without_deck(DEMO), lines=MINE)
    out = htmlit_deck.story_for_editing(only_lines)
    expected = _without_deck(DEMO)
    expected["deck"] = {}
    assert out == expected
    assert htmlit_deck.story_for_editing(_without_deck(DEMO)) == _without_deck(DEMO)


# --- save_story_edit ----------------------------------------------------------------------


@pytest.fixture
def app_client(env, monkeypatch):  # noqa: F811
    app = _AppClient(env, monkeypatch)
    # The story routes live in slides.py, beside the lines route, so the permission check is slides.py's own name.
    import src.api.routes.sessions as sessions_routes

    monkeypatch.setattr(
        "src.api.routes.slides._check_deck_permission_for_session", sessions_routes._check_deck_permission_for_session
    )
    yield app


def _events(app):
    from src.database.models.session import SharedDeckMutationEvent

    db = app.env.factory()
    try:
        return [
            {
                "operation": e.operation,
                "object_type": e.object_type,
                "object_id": e.object_id,
                "actor_session_id": e.actor_session_id,
                "root_session_id": e.root_session_id,
                "graph_release_id": e.graph_release_id,
            }
            for e in db.query(SharedDeckMutationEvent).order_by(SharedDeckMutationEvent.id).all()
        ]
    finally:
        db.close()


def _save_points(app):
    from src.database.models.session import SlideDeckVersion

    db = app.env.factory()
    try:
        return db.query(SlideDeckVersion).count()
    finally:
        db.close()


def _story_rows(app):
    from src.database.models import HtmlitDeck

    db = app.env.factory()
    try:
        return [(r.session_id, r.version, json.loads(r.story_json)) for r in db.query(HtmlitDeck).all()]
    finally:
        db.close()


def _set_deck_json(app, value, sid=None):
    from src.database.models import SessionSlideDeck

    db = app.env.factory()
    try:
        row = db.query(SessionSlideDeck).filter(SessionSlideDeck.session_id == app.env.pk(sid or app.sid)).one()
        row.deck_json = value
        db.commit()
    finally:
        db.close()


def _everything(app, sid=None):
    """What a refused or stale write must leave alone: the story, its version, the deck row, events, save points."""
    return {
        "loaded": htmlit_deck.load(sid or app.sid),
        "rows": _story_rows(app),
        "deck": app.env.deck_row(sid or app.sid),
        "events": _events(app),
        "save_points": _save_points(app),
    }


def test_an_edit_bumps_the_version_keeps_the_stored_lines_and_updates_the_deck_row(app_client):
    app = app_client
    v1 = app.store_via_save_story(_with(DEMO, lines=MINE))
    _set_deck_json(app, json.dumps({"stale": True}))
    events0, points0 = _events(app), _save_points(app)

    edit = _with(POV, lines={"title/settled": "The edit's own line."})
    edit["title"] = "MK-EDITED-TITLE"
    out = htmlit_deck.save_story_edit(app.sid, copy.deepcopy(edit), expected_version=v1)

    assert out == {"version": v1 + 1}
    loaded = htmlit_deck.load(app.sid)
    assert loaded["version"] == v1 + 1
    expected = _medium(htmlit_deck.with_product_docs(copy.deepcopy(edit), keep_from=edit))  # Task 13: docs set by name
    expected["deck"]["lines"] = MINE
    assert loaded["story"] == expected
    deck = app.env.deck_row(app.sid)
    assert (deck["title"], deck["slide_count"], deck["deck_json"]) == ("MK-EDITED-TITLE", 9, None)
    pk = app.env.pk(app.sid)
    assert _events(app)[len(events0):] == [{
        "operation": "save_deck", "object_type": "deck", "object_id": None,
        "actor_session_id": pk, "root_session_id": pk,
        "graph_release_id": app.env.session_row(app.sid)["graph_release_id"],
    }]
    assert _save_points(app) == points0


def test_an_edit_with_no_expected_version_saves(app_client):
    app = app_client
    v1 = app.store_via_save_story(DEMO)
    edit = dict(copy.deepcopy(DEMO), title="MK-NO-VERSION")
    assert htmlit_deck.save_story_edit(app.sid, edit, expected_version=None) == {"version": v1 + 1}
    assert htmlit_deck.load(app.sid)["story"] == _medium(htmlit_deck.with_product_docs(edit, keep_from=edit))


def test_an_edit_runs_outside_any_turn_even_with_a_dead_request_id_bound(app_client):
    """Correction 12: no turn fence. A bound request id with no live turn must not refuse a person's edit."""
    from src.services.graph.event_emitter import chat_request_id_var

    app = app_client
    v1 = app.store_via_save_story(DEMO)
    edit = dict(copy.deepcopy(DEMO), title="MK-NO-FENCE")
    token = chat_request_id_var.set("req-not-a-live-turn")
    try:
        out = htmlit_deck.save_story_edit(app.sid, edit, expected_version=v1)
    finally:
        chat_request_id_var.reset(token)
    assert out == {"version": v1 + 1}
    assert htmlit_deck.load(app.sid)["story"] == _medium(htmlit_deck.with_product_docs(edit, keep_from=edit))


def test_a_stale_version_raises_and_writes_nothing(app_client):
    app = app_client
    v1 = app.store_via_save_story(_with(DEMO, lines=MINE))
    before = _everything(app)
    edit = dict(copy.deepcopy(DEMO), title="MK-STALE")
    with pytest.raises(VersionConflictError):
        htmlit_deck.save_story_edit(app.sid, edit, expected_version=v1 - 1)
    with pytest.raises(VersionConflictError):
        htmlit_deck.save_story_edit(app.sid, edit, expected_version=v1 + 1)
    assert _everything(app) == before


@pytest.mark.parametrize("make", [
    lambda s: {**s, "title": 123},
    lambda s: {k: v for k, v in s.items() if k != "decision"},
    lambda s: {"title": 1, "audience": 2, "decision": 3, "story": 4, "products": 5, "next_step": 6,
               "key_numbers": 7, "acts": 8, "deck": 9, "sources": 10, "resources": 11},
    # Addendum 4: the check runs on the edit as sent, before the merge would replace these lines with the stored.
    lambda s: _with(s, lines={"title/settled": "javascript:alert(1)"}),
], ids=["wrong-type", "missing-required", "many-errors", "bad-link-in-the-edit-s-own-lines"])
def test_a_story_the_checks_refuse_raises_its_errors_and_writes_nothing(app_client, make):
    app = app_client
    v1 = app.store_via_save_story(_with(DEMO, lines=MINE))
    before = _everything(app)
    edit = make(copy.deepcopy(DEMO))
    # Task 13: the edit is checked with the docs checks once its docs links are set by name (contract C4).
    errors = htmlit_deck.check_story(htmlit_deck.with_product_docs(edit, keep_from=edit), links=True).errors
    assert errors, "the fixture is a refused story"
    with pytest.raises(ValueError) as info:
        htmlit_deck.save_story_edit(app.sid, copy.deepcopy(edit), expected_version=v1)
    assert info.value.args[0] == errors
    assert _everything(app) == before


def test_a_session_with_no_story_or_no_deck_row_raises_not_built(app_client):
    app = app_client
    with pytest.raises(htmlit_deck.HtmlitStoryNotBuiltError):
        htmlit_deck.save_story_edit(app.sid, copy.deepcopy(DEMO), expected_version=None)
    assert htmlit_deck.load(app.sid) is None and app.env.deck_row(app.sid) is None

    v1 = app.store(DEMO)  # the story row alone, no deck row
    before = _everything(app)
    with pytest.raises(htmlit_deck.HtmlitStoryNotBuiltError):
        htmlit_deck.save_story_edit(app.sid, dict(copy.deepcopy(DEMO), title="MK-X"), expected_version=v1)
    assert _everything(app) == before


def test_a_contributor_s_edit_writes_the_owner_s_row_and_is_attributed_to_the_contributor(app_client):
    app = app_client
    v1 = app.store_via_save_story(_with(DEMO, lines=MINE))
    contrib = app.env.contributor(app.sid)
    events0 = _events(app)

    edit = dict(copy.deepcopy(DEMO), title="MK-CONTRIBUTOR-EDIT")
    assert htmlit_deck.save_story_edit(contrib, copy.deepcopy(edit), expected_version=v1) == {"version": v1 + 1}

    owner_pk, contrib_pk = app.env.pk(app.sid), app.env.pk(contrib)
    rows = _story_rows(app)
    assert [(sid, version) for sid, version, _ in rows] == [(owner_pk, v1 + 1)], "one row, the owner's"
    assert rows[0][2] == _with(_medium(htmlit_deck.with_product_docs(edit, keep_from=edit)), lines=MINE)
    assert htmlit_deck.load(app.sid) == htmlit_deck.load(contrib)
    assert app.env.deck_row(app.sid)["title"] == "MK-CONTRIBUTOR-EDIT"
    assert app.env.deck_row(contrib) is None
    assert _events(app)[len(events0):] == [{
        "operation": "save_deck", "object_type": "deck", "object_id": None,
        "actor_session_id": contrib_pk, "root_session_id": owner_pk,
        "graph_release_id": app.env.session_row(contrib)["graph_release_id"],
    }]


# --- the routes ---------------------------------------------------------------------------


def _get(app, sid=None):
    return app.client.get(URL, params={"session_id": sid or app.sid})


def _put(app, story, sid=None, **extra):
    return app.client.put(URL, json={"session_id": sid or app.sid, "story": story, **extra})


def _sized(nbytes: int) -> dict:
    """DEMO with its ``decision`` padded so the story's ``json.dumps`` text is exactly *nbytes* bytes."""
    story = copy.deepcopy(DEMO)
    story["decision"] = ""
    base = len(json.dumps(story).encode("utf-8"))
    story["decision"] = "x" * (nbytes - base)
    assert len(json.dumps(story).encode("utf-8")) == nbytes
    return story


def _make_htmlit_kind_without_story(app):
    """The owner selects the active built-in html-it design system, so the deck is html-it before any story."""
    from src.database.models import UserSession

    ds_id = htmlit_deck.htmlit_design_system_id()
    assert ds_id is not None, "the migrations seed the built-in html-it design system"
    db = app.env.factory()
    try:
        row = db.query(UserSession).filter(UserSession.session_id == app.sid).one()
        row.agent_config = {"design_system_id": ds_id}
        db.commit()
    finally:
        db.close()
    assert htmlit_deck.session_kind(app.sid) == htmlit_deck.DECK_KIND


def _refuse_permission(monkeypatch):
    from fastapi import HTTPException

    def _refuse(*args, **kwargs):
        raise HTTPException(status_code=403, detail="no")

    monkeypatch.setattr("src.api.routes.slides._check_deck_permission_for_session", _refuse)


def _refuse_editing_lock(monkeypatch):
    def _locked(self, session_id):
        raise PermissionError("Session is locked by someone else")

    monkeypatch.setattr("src.api.services.session_manager.SessionManager.require_editing_lock", _locked)


def test_get_answers_the_story_without_lines_and_its_version_with_view_permission(app_client):
    app = app_client
    v1 = app.store_via_save_story(_with(DEMO, lines=MINE))
    r = _get(app)
    assert r.status_code == 200, r.text
    assert r.json() == {"story": DEMO, "version": v1}
    assert app.permission_calls[-1] == (app.sid, PermissionLevel.CAN_VIEW)


def test_get_from_a_contributor_answers_the_owner_s_story(app_client):
    app = app_client
    v1 = app.store_via_save_story(_with(DEMO, lines=MINE))
    contrib = app.env.contributor(app.sid)
    r = _get(app, contrib)
    assert r.status_code == 200, r.text
    assert r.json() == {"story": DEMO, "version": v1}


def test_get_without_view_permission_is_a_403(app_client, monkeypatch):
    app = app_client
    app.store_via_save_story(DEMO)
    _refuse_permission(monkeypatch)
    assert _get(app).status_code == 403


def test_get_on_a_slides_deck_is_a_409(app_client):
    app = app_client
    assert htmlit_deck.session_kind(app.sid) == "slides"
    r = _get(app)
    assert r.status_code == 409, r.text


def test_get_on_an_html_it_deck_with_no_story_is_a_404(app_client):
    app = app_client
    _make_htmlit_kind_without_story(app)
    r = _get(app)
    assert r.status_code == 404, r.text
    # The same route answers once a story is saved, so the 404 above is "no story", not "no route".
    v1 = app.store_via_save_story(DEMO)
    r = _get(app)
    assert r.status_code == 200, r.text
    assert r.json() == {"story": DEMO, "version": v1}


def test_put_round_trips_a_changed_title_and_keeps_the_lines(app_client):
    app = app_client
    app.store_via_save_story(_with(DEMO, lines=MINE))
    events0, points0 = _events(app), _save_points(app)

    got = _get(app).json()
    story = got["story"]
    story["title"] = "MK-ROUND-TRIP"
    r = _put(app, story, expected_version=got["version"])
    assert r.status_code == 200, r.text
    assert r.json() == {"version": got["version"] + 1}
    assert app.permission_calls[-1] == (app.sid, PermissionLevel.CAN_EDIT)

    again = _get(app)
    assert again.status_code == 200
    saved = _medium(htmlit_deck.with_product_docs(story, keep_from=story))  # Task 13: docs set by name
    assert again.json() == {"story": saved, "version": got["version"] + 1}
    assert htmlit_deck.load(app.sid)["story"] == _with(saved, lines=MINE)
    assert app.env.deck_row(app.sid)["title"] == "MK-ROUND-TRIP"
    assert [(e["operation"], e["object_type"], e["object_id"]) for e in _events(app)[len(events0):]] == [
        ("save_deck", "deck", None)
    ]
    assert _save_points(app) == points0, "a story edit makes no save point"
    # The session lock was released.
    manager = get_session_manager()
    assert manager.acquire_session_lock(app.sid) is True
    manager.release_session_lock(app.sid)


def test_put_without_edit_permission_is_a_403_before_anything_else(app_client, monkeypatch):
    app = app_client
    v1 = app.store_via_save_story(DEMO)
    before = _everything(app)
    _refuse_permission(monkeypatch)
    assert _put(app, dict(copy.deepcopy(DEMO), title="MK-X"), expected_version=v1).status_code == 403
    # On a slides deck, with an oversized story, it is still the 403 first.
    other = app.env.new_session(created_by=OWNER, title="MK-SLIDES")
    big = _sized(htmlit_deck.STORY_EDIT_MAX_BYTES + 1)
    assert _put(app, big, sid=other).status_code == 403
    assert _everything(app) == before


def test_put_on_a_slides_deck_is_a_409_before_the_size_check(app_client):
    app = app_client
    assert htmlit_deck.session_kind(app.sid) == "slides"
    big = _sized(htmlit_deck.STORY_EDIT_MAX_BYTES + 1)
    r = _put(app, big)
    assert r.status_code == 409, r.text
    r = _put(app, copy.deepcopy(DEMO))
    assert r.status_code == 409, r.text
    assert htmlit_deck.load(app.sid) is None and app.env.deck_row(app.sid) is None


def test_put_over_the_size_is_a_413_before_the_editing_lock_and_writes_nothing(app_client, monkeypatch):
    app = app_client
    v1 = app.store_via_save_story(_with(DEMO, lines=MINE))
    before = _everything(app)
    _refuse_editing_lock(monkeypatch)
    r = _put(app, _sized(htmlit_deck.STORY_EDIT_MAX_BYTES + 1), expected_version=v1)
    assert r.status_code == 413, r.text
    assert _everything(app) == before


def test_put_at_exactly_the_size_saves(app_client):
    app = app_client
    v1 = app.store_via_save_story(DEMO)
    story = _sized(htmlit_deck.STORY_EDIT_MAX_BYTES)
    r = _put(app, story, expected_version=v1)
    assert r.status_code == 200, r.text
    assert r.json() == {"version": v1 + 1}
    assert htmlit_deck.load(app.sid)["story"] == _medium(htmlit_deck.with_product_docs(story, keep_from=story))


def test_the_default_demo_story_is_under_the_size():
    assert len(json.dumps(DEMO).encode("utf-8")) < htmlit_deck.STORY_EDIT_MAX_BYTES


def test_put_without_the_editing_lock_is_a_423_before_the_session_lock(app_client, monkeypatch):
    app = app_client
    v1 = app.store_via_save_story(_with(DEMO, lines=MINE))
    before = _everything(app)
    _refuse_editing_lock(monkeypatch)
    manager = get_session_manager()
    assert manager.acquire_session_lock(app.sid) is True  # someone else's turn is running
    try:
        r = _put(app, dict(copy.deepcopy(DEMO), title="MK-X"), expected_version=v1)
    finally:
        manager.release_session_lock(app.sid)
    assert r.status_code == 423, r.text
    assert _everything(app) == before


def test_put_while_the_session_is_busy_is_a_409_and_writes_nothing(app_client):
    app = app_client
    v1 = app.store_via_save_story(_with(DEMO, lines=MINE))
    before = _everything(app)
    manager = get_session_manager()
    assert manager.acquire_session_lock(app.sid) is True  # someone else's turn is running
    try:
        r = _put(app, dict(copy.deepcopy(DEMO), title="MK-BUSY"), expected_version=v1)
        assert r.status_code == 409, r.text
        # The route never released a lock it did not take.
        assert manager.acquire_session_lock(app.sid) is False
    finally:
        manager.release_session_lock(app.sid)
    assert _everything(app) == before


def test_put_with_a_stale_version_is_a_409_and_writes_nothing(app_client):
    app = app_client
    v1 = app.store_via_save_story(_with(DEMO, lines=MINE))
    before = _everything(app)
    r = _put(app, dict(copy.deepcopy(DEMO), title="MK-STALE"), expected_version=v1 - 1)
    assert r.status_code == 409, r.text
    assert _everything(app) == before
    manager = get_session_manager()
    assert manager.acquire_session_lock(app.sid) is True, "the lock is released after a conflict"
    manager.release_session_lock(app.sid)


def test_put_on_an_html_it_deck_with_no_story_is_a_409(app_client):
    app = app_client
    _make_htmlit_kind_without_story(app)
    r = _put(app, copy.deepcopy(DEMO))
    assert r.status_code == 409, r.text
    assert htmlit_deck.load(app.sid) is None and app.env.deck_row(app.sid) is None


@pytest.mark.parametrize("make", [
    lambda s: {**s, "title": 123},
    lambda s: {"title": 1, "audience": 2, "decision": 3, "story": 4, "products": 5, "next_step": 6,
               "key_numbers": 7, "acts": 8, "deck": 9, "sources": 10, "resources": 11},
], ids=["one-error", "many-errors"])
def test_put_a_refused_story_is_a_400_with_at_most_eight_reasons_and_writes_nothing(app_client, make):
    app = app_client
    v1 = app.store_via_save_story(_with(DEMO, lines=MINE))
    before = _everything(app)
    story = make(copy.deepcopy(DEMO))
    # Task 13: the edit is checked with the docs checks once its docs links are set by name (contract C4).
    errors = htmlit_deck.check_story(htmlit_deck.with_product_docs(story, keep_from=story), links=True).errors
    assert errors
    assert htmlit_deck.MAX_FAIL_ERRORS == 8
    if "title" in story and story["title"] == 1:
        assert len(errors) > 8, "the many-errors fixture exercises the cap"

    r = _put(app, story, expected_version=v1)
    assert r.status_code == 400, r.text
    detail = r.json()["detail"]
    assert isinstance(detail, list)
    assert len(detail) == min(len(errors), htmlit_deck.MAX_FAIL_ERRORS)
    for reason, error in zip(detail, errors):
        assert isinstance(reason, str)
        assert len(reason) <= htmlit_deck.MAX_ERROR_CHARS
        assert reason and error.startswith(reason), (reason, error)
    assert _everything(app) == before
    manager = get_session_manager()
    assert manager.acquire_session_lock(app.sid) is True, "the lock is released after a refusal"
    manager.release_session_lock(app.sid)


def test_put_a_story_that_is_not_an_object_is_a_422(app_client):
    app = app_client
    v1 = app.store_via_save_story(DEMO)
    before = _everything(app)
    for story in ("a string", [1, 2], None):
        r = _put(app, story, expected_version=v1)
        assert r.status_code == 422, (story, r.text)
    assert _everything(app) == before


@pytest.mark.parametrize("raised, expected", [
    # A list of reasons: at most eight, each cut to MAX_ERROR_CHARS.
    (ValueError([f"reason {i}: " + "y" * 400 for i in range(10)]),
     [(f"reason {i}: " + "y" * 400)[:300] for i in range(8)]),
    # A refusal whose argument is not a list answers one reason, the error's text.
    (ValueError("The deck could not be built with that story."), ["The deck could not be built with that story."]),
], ids=["long-reasons", "plain-message"])
def test_put_shapes_any_refusal_as_at_most_eight_capped_reasons(app_client, monkeypatch, raised, expected):
    """Review addition: the route's own per-reason cap and its ``[str(e)]`` fallback, which ``check_story``'s
    already-short errors never reach."""
    app = app_client
    v1 = app.store_via_save_story(DEMO)
    assert htmlit_deck.MAX_ERROR_CHARS == 300

    def _refuse(*args, **kwargs):
        raise raised

    monkeypatch.setattr(htmlit_deck, "save_story_edit", _refuse)
    r = _put(app, copy.deepcopy(DEMO), expected_version=v1)
    assert r.status_code == 400, r.text
    assert r.json()["detail"] == expected
    manager = get_session_manager()
    assert manager.acquire_session_lock(app.sid) is True, "the lock is released after a refusal"
    manager.release_session_lock(app.sid)


# --- Task 13: a Story view save sets every product's docs link by name (contract C4) ----------------------------


def test_a_story_view_save_sets_each_listed_product_s_docs_by_name_and_keeps_a_person_s_own_link(app_client):
    app = app_client
    v1 = app.store_via_save_story(DEMO)
    own = "https://example.com/our-idp-runbook"
    edit = copy.deepcopy(DEMO)
    edit["products"][0]["docs"] = "https://docs.databricks.com/aws/en/made-up-page"
    edit["products"][2]["docs"] = "javascript:alert(1)"  # a listed name: replaced by its page, never checked as sent
    edit["products"].append({"name": "Partner identity provider", "layer": "Unified governance", "c": "Control",
                             "shows": "People sign in once.", "docs": own})
    assert htmlit_deck.save_story_edit(app.sid, copy.deepcopy(edit), expected_version=v1) == {"version": v1 + 1}
    saved = htmlit_deck.load(app.sid)["story"]
    assert [p.get("docs") for p in saved["products"]] == [
        htmlit_deck.docs_page(p["name"]) for p in DEMO["products"]] + [own]
    assert saved["products"][0]["docs"] == "https://docs.databricks.com/aws/en/delta/"
    assert saved["products"][2]["docs"] == "https://docs.databricks.com/aws/en/data-governance/unity-catalog/"
    assert saved == _medium(htmlit_deck.with_product_docs(edit, keep_from=edit))


def test_a_story_view_save_refuses_a_bad_link_a_person_put_on_an_unlisted_name(app_client):
    app = app_client
    v1 = app.store_via_save_story(DEMO)
    before = _everything(app)
    edit = copy.deepcopy(DEMO)
    edit["products"].append({"name": "Partner identity provider", "layer": "Unified governance", "c": "Control",
                             "shows": "People sign in once.", "docs": "javascript:alert(1)"})
    with pytest.raises(ValueError) as info:
        htmlit_deck.save_story_edit(app.sid, copy.deepcopy(edit), expected_version=v1)
    assert info.value.args[0] == htmlit_deck.check_story(htmlit_deck.with_product_docs(edit, keep_from=edit), links=True).errors
    assert any(e.startswith("products/7/docs: only https: and http: links") for e in info.value.args[0])
    assert _everything(app) == before


def test_a_story_view_save_refuses_a_docs_cloud_other_than_aws_or_azure(app_client):
    """The Story view save runs the docs checks (links=True): a docs cloud the deck cannot link to is refused."""
    app = app_client
    v1 = app.store_via_save_story(DEMO)
    before = _everything(app)
    edit = copy.deepcopy(DEMO)
    edit.setdefault("deck", {})["docs_cloud"] = "gcp"
    assert htmlit_deck.check_story(htmlit_deck.with_product_docs(edit, keep_from=edit)).ok, "only links=True refuses it"
    with pytest.raises(ValueError) as info:
        htmlit_deck.save_story_edit(app.sid, copy.deepcopy(edit), expected_version=v1)
    assert info.value.args[0] == ['deck/docs_cloud: must be "aws" or "azure"']
    assert _everything(app) == before


# --- Task 13, contract C8: a person's edits keep saving on a story stored before the docs rule ----------------------

GOV = json.loads((FIX / "governance_pov.json").read_text())


def _stored_before_task_13() -> dict:
    """The governance deck as the old normaliser saved it (2026-12-11 save point 2): another product's page on a
    listed name, and a layer page on Account groups."""
    story = copy.deepcopy(GOV)
    story["products"][0]["docs"] = "https://docs.databricks.com/aws/en/data-governance/unity-catalog/"
    story["products"][1]["docs"] = "https://docs.databricks.com/aws/en/data-governance/unity-catalog/"
    story["products"][2]["docs"] = "https://docs.databricks.com/aws/en/data-governance/unity-catalog/filters-and-masks/"
    story["products"][3]["docs"] = "https://docs.databricks.com/aws/en/admin/account-settings/audit-logs"
    story["products"].append({"name": "Account groups", "layer": "Unified governance", "c": "Control",
                              "shows": "Groups of people get access together.",
                              "docs": "https://docs.databricks.com/aws/en/data-governance/"})
    return story


def test_a_line_saves_on_a_story_stored_before_the_docs_rule(app_client):
    app = app_client
    v1 = app.store_via_save_story(_stored_before_task_13())
    out = htmlit_deck.save_line(app.sid, "title/settled", "Good morning.", expected_version=v1)
    assert out == {"id": "title/settled", "text": "Good morning.", "version": v1 + 1}
    # Task 17a (Behaviour 8): the title has no builds, so its settled and whole-slide lines are one line.
    assert htmlit_deck.lines(htmlit_deck.load(app.sid)["story"]) == {"title/settled": "Good morning.",
                                                                      "title/whole": "Good morning."}


def test_clearing_the_look_saves_on_a_story_stored_before_the_docs_rule(app_client):
    app = app_client
    v1 = app.store_via_save_story(_stored_before_task_13())
    htmlit_deck.save_look(app.sid, None, expected_version=v1)
    assert htmlit_deck.load(app.sid)["version"] == v1 + 1
