"""A person's own Read aloud lines and notes on an html-it deck (Morgan, 2026-12-07).

Morgan accepted the notes-editing review's Option B: a person's edit of one spoken line writes the story, with no
model call. The lines live at ``story["deck"]["lines"]``, keyed ``<slide id>/<n>`` (build n's line, 0-based),
``<slide id>/settled``, ``<slide id>/whole`` (Builds off) and ``<slide id>/notes``.

What is pinned here:

* ``line_ids`` lists exactly the ids a built deck has, and ``with_line`` accepts only those, as plain text up to
  20,000 characters; an empty text deletes the key, and the story stays a story ``check_story`` passes.
* The built deck carries the map as ``<script type="application/json" id="tellr-lines">``, with ``<``, ``>`` and
  ``&`` escaped, so no line can close the script or open markup. A story with no lines builds exactly as before.
* ``keep_lines``: a story the model writes keeps every stored line the new deck still has, and never keeps a line
  the model wrote itself; a pasted story keeps its own lines under the stored ones; no lines, no change.
* ``PATCH /api/slides/htmlit/lines`` (with ``session_id`` in the body, beside the notes route): CAN_EDIT, a stale ``expected_version`` is a 409, an unknown id or an
  over-long text a 400 or 422, a refused editing lock a 423; a save bumps the story version, records one
  ``update_slide`` mutation event, and makes no save point; a slides deck is refused.
"""
from __future__ import annotations

import copy
import json
import pathlib

import pytest

from src.database.models.profile_contributor import PermissionLevel
from src.services import htmlit_deck
from tests.unit.test_generation_rollback import (  # noqa: F401  (fixtures)
    OWNER,
    _no_request_id_in_context,
    env,
)
from tests.unit.test_htmlit_routes import _AppClient

FIX = pathlib.Path(__file__).parent / "fixtures" / "htmlit_stories"
DEMO = json.loads((FIX / "demo_example.json").read_text())


@pytest.fixture(autouse=True)
def _fresh_cache():
    htmlit_deck.clear_build_cache()
    yield
    htmlit_deck.clear_build_cache()


def _deck(story=DEMO) -> str:
    return htmlit_deck.render(story, "deck.html")


def _ids(story=DEMO) -> set:
    return htmlit_deck.line_ids(_deck(story))


# --- ids ------------------------------------------------------------------------------


def test_line_ids_name_every_topic_s_settled_whole_and_notes_and_each_build():
    ids = _ids()
    topics = [t.id for t in htmlit_deck.topics(DEMO)]
    for sid in topics:
        assert {f"{sid}/settled", f"{sid}/whole", f"{sid}/notes"} <= ids
    builds = {i for i in ids if i.rsplit("/", 1)[1].isdigit()}
    assert builds, "the demo deck has builds"
    assert "title/0" not in ids, "the title topic has no builds"
    # every build id names a real step of that topic, and nothing else is listed
    assert ids == {f"{s}/{p}" for s in topics for p in ("settled", "whole", "notes")} | builds


@pytest.mark.parametrize("bad", ["", "title", "title/", "/settled", "title/bogus", "nope/settled",
                                 "title/settled/x", "title/-1", "../settled", "title/0"])
def test_with_line_refuses_an_id_the_deck_does_not_have(bad):
    with pytest.raises(ValueError):
        htmlit_deck.with_line(DEMO, bad, "Hello.")


def test_with_line_sets_a_plain_text_line_and_leaves_the_rest_of_the_story():
    out = htmlit_deck.with_line(DEMO, "title/settled", "Good morning, everyone.\r\nThanks for coming.")
    # Task 17a (Behaviour 8): the title has no builds, so its settled and whole-slide lines are one line.
    assert out["deck"]["lines"] == {"title/settled": "Good morning, everyone.\nThanks for coming.",
                                    "title/whole": "Good morning, everyone.\nThanks for coming."}
    rest = copy.deepcopy(out)
    del rest["deck"]["lines"]
    assert rest == DEMO
    assert "lines" not in DEMO["deck"], "the input story is not changed"
    assert htmlit_deck.check_story(out).ok


def test_an_empty_line_deletes_the_key_and_the_last_one_drops_the_map():
    one = htmlit_deck.with_line(DEMO, "title/notes", "Say thank you.")
    two = htmlit_deck.with_line(one, "title/settled", "Hello.")
    assert set(two["deck"]["lines"]) == {"title/notes", "title/settled", "title/whole"}  # Task 17a, Behaviour 8
    back = htmlit_deck.with_line(htmlit_deck.with_line(two, "title/notes", "   "), "title/settled", "")
    assert "lines" not in back["deck"]
    assert back == DEMO


def test_a_line_over_20000_characters_or_not_text_is_refused():
    with pytest.raises(ValueError):
        htmlit_deck.with_line(DEMO, "title/settled", "x" * 20001)
    with pytest.raises(ValueError):
        htmlit_deck.with_line(DEMO, "title/settled", None)
    assert htmlit_deck.with_line(DEMO, "title/settled", "x" * 20000)["deck"]["lines"]["title/settled"]


# --- the build ------------------------------------------------------------------------


def test_the_built_deck_carries_the_lines_escaped_and_a_story_without_lines_builds_as_before():
    plain = _deck()
    assert 'id="tellr-lines"' not in plain
    evil = "</script><img src=x onerror=alert(1)> & done"
    story = htmlit_deck.with_line(DEMO, "title/settled", evil)
    built = _deck(story)
    start = built.index('<script type="application/json" id="tellr-lines">')
    assert start < built.index("</head>")
    body = built[start:].split(">", 1)[1].split("</script>", 1)[0]
    assert "<" not in body and ">" not in body and "&" not in body
    assert json.loads(body) == {"title/settled": evil, "title/whole": evil}  # Task 17a, Behaviour 8: one line
    assert built.count('id="tellr-lines"') == 1
    assert built.replace(built[start:built.index("</script>", start) + len("</script>")], "", 1) == plain


# --- the agent keeps a person's lines --------------------------------------------------


def test_keep_lines_puts_the_stored_lines_over_what_the_model_wrote():
    stored = htmlit_deck.with_line(htmlit_deck.with_line(DEMO, "title/settled", "Mine."), "close/notes", "Also mine.")
    answer = copy.deepcopy(DEMO)
    answer["title"] = "A revised title"
    answer["deck"]["lines"] = {"title/settled": "The model's own.", "big-picture/notes": "Model notes."}
    kept = htmlit_deck.keep_lines(answer, stored, pasted=False)
    # Task 17a (Behaviour 8): the stored title line was saved as one line, settled and whole.
    assert kept["deck"]["lines"] == {"title/settled": "Mine.", "title/whole": "Mine.", "close/notes": "Also mine."}
    assert kept["title"] == "A revised title"
    assert answer["deck"]["lines"]["title/settled"] == "The model's own.", "the answer is not changed in place"


def test_keep_lines_drops_a_stored_line_the_new_deck_no_longer_has():
    stored = copy.deepcopy(DEMO)
    stored["deck"]["lines"] = {"title/settled": "Mine.", "gone-topic/notes": "Old."}
    kept = htmlit_deck.keep_lines(copy.deepcopy(DEMO), stored, pasted=False)
    assert kept["deck"]["lines"] == {"title/settled": "Mine."}


def test_keep_lines_lets_a_pasted_story_keep_its_own_lines_under_the_stored_ones():
    stored = htmlit_deck.with_line(DEMO, "title/settled", "Mine.")
    pasted = copy.deepcopy(DEMO)
    pasted["deck"]["lines"] = {"title/settled": "Pasted.", "close/notes": "Pasted notes."}
    kept = htmlit_deck.keep_lines(pasted, stored, pasted=True)
    # Task 17a (Behaviour 8): the stored title line was saved as one line, settled and whole.
    assert kept["deck"]["lines"] == {"title/settled": "Mine.", "title/whole": "Mine.", "close/notes": "Pasted notes."}


def test_keep_lines_changes_nothing_when_no_one_saved_a_line():
    answer = copy.deepcopy(DEMO)
    assert htmlit_deck.keep_lines(answer, None, pasted=False) == DEMO
    assert htmlit_deck.keep_lines(answer, copy.deepcopy(DEMO), pasted=False) == DEMO
    with_model_lines = copy.deepcopy(DEMO)
    with_model_lines["deck"]["lines"] = {"title/settled": "Model."}
    assert htmlit_deck.keep_lines(with_model_lines, None, pasted=False) == DEMO


def test_revise_rules_name_deck_lines_as_the_person_s_own_text():
    assert "deck.lines" in htmlit_deck.REVISE_RULES


# --- the route -------------------------------------------------------------------------


@pytest.fixture
def app_client(env, monkeypatch):  # noqa: F811
    app = _AppClient(env, monkeypatch)
    # The lines route lives in slides.py, beside the notes route, so its permission check is slides.py's own name.
    import src.api.routes.sessions as sessions_routes

    monkeypatch.setattr(
        "src.api.routes.slides._check_deck_permission_for_session", sessions_routes._check_deck_permission_for_session
    )
    yield app


def _patch(app, body, sid=None):
    return app.client.patch("/api/slides/htmlit/lines", json={"session_id": sid or app.sid, **body})


def _events(app):
    from src.database.models.session import SharedDeckMutationEvent

    db = app.env.factory()
    try:
        return [(e.operation, e.object_type, e.object_id) for e in db.query(SharedDeckMutationEvent).all()]
    finally:
        db.close()


def _save_points(app):
    from src.database.models.session import SlideDeckVersion

    db = app.env.factory()
    try:
        return db.query(SlideDeckVersion).count()
    finally:
        db.close()


def test_a_saved_line_reaches_the_story_bumps_its_version_and_makes_no_save_point(app_client):
    app = app_client
    v1 = app.store_via_save_story(DEMO)
    events_before, points_before = _events(app), _save_points(app)

    r = _patch(app, {"id": "title/settled", "text": "Good morning.", "expected_version": v1})
    assert r.status_code == 200, r.text
    assert r.json() == {"id": "title/settled", "text": "Good morning.", "version": v1 + 1}
    loaded = htmlit_deck.load(app.sid)
    assert loaded["version"] == v1 + 1
    # Task 17a (Behaviour 8): the title has no builds, so its settled and whole-slide lines are one line.
    assert loaded["story"]["deck"]["lines"] == {"title/settled": "Good morning.", "title/whole": "Good morning."}
    assert _events(app)[len(events_before):] == [("update_slide", "deck", "title")]
    assert _save_points(app) == points_before
    assert ("session_id" not in r.json()) and app.permission_calls[-1] == (app.sid, PermissionLevel.CAN_EDIT)

    served = app.get_file("deck.html")
    assert served.status_code == 200 and 'id="tellr-lines"' in served.text and "Good morning." in served.text


def test_an_empty_text_deletes_the_line(app_client):
    app = app_client
    v1 = app.store_via_save_story(htmlit_deck.with_line(DEMO, "title/notes", "Old notes."))
    r = _patch(app, {"id": "title/notes", "text": "", "expected_version": v1})
    assert r.status_code == 200, r.text
    assert "lines" not in htmlit_deck.load(app.sid)["story"]["deck"]


def test_a_stale_version_is_a_409_and_changes_nothing(app_client):
    app = app_client
    v1 = app.store_via_save_story(DEMO)
    r = _patch(app, {"id": "title/settled", "text": "Hi.", "expected_version": v1 - 1})
    assert r.status_code == 409, r.text
    assert htmlit_deck.load(app.sid)["version"] == v1


@pytest.mark.parametrize("body, status", [
    ({"id": "nope/settled", "text": "Hi."}, 400),
    ({"id": "title/settled", "text": "x" * 20001}, 422),
    ({"id": "title/settled"}, 422),
])
def test_a_bad_line_is_refused_and_changes_nothing(app_client, body, status):
    app = app_client
    v1 = app.store_via_save_story(DEMO)
    r = _patch(app, {**body, "expected_version": v1})
    assert r.status_code == status, r.text
    assert htmlit_deck.load(app.sid)["version"] == v1


def test_a_deck_with_no_story_is_refused(app_client):
    r = _patch(app_client, {"id": "title/settled", "text": "Hi."})
    assert r.status_code == 409, r.text


def test_the_editing_lock_of_another_person_is_a_423(app_client, monkeypatch):
    app = app_client
    app.store_via_save_story(DEMO)

    def _locked(self, session_id):
        raise PermissionError("Session is locked by someone else")

    monkeypatch.setattr("src.api.services.session_manager.SessionManager.require_editing_lock", _locked)
    r = _patch(app, {"id": "title/settled", "text": "Hi."})
    assert r.status_code == 423, r.text
    assert "lines" not in htmlit_deck.load(app.sid)["story"]["deck"]


def test_a_refused_editor_never_reaches_the_story(app_client, monkeypatch):
    from fastapi import HTTPException

    app = app_client
    app.store_via_save_story(DEMO)

    def _refuse(*args, **kwargs):
        raise HTTPException(status_code=403, detail="no")

    monkeypatch.setattr("src.api.routes.slides._check_deck_permission_for_session", _refuse)
    r = _patch(app, {"id": "title/settled", "text": "Hi."})
    assert r.status_code == 403
    assert "lines" not in htmlit_deck.load(app.sid)["story"]["deck"]
