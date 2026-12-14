# ruff: noqa: F811 — fixtures are imported, then requested by name.
"""Task 17b (phase 1): a Builds level select in the deck bar, the server side.

Contract: ``.superpowers/sdd/2026-12-09-htmlit-robert-feedback/task-17b-constraints.md`` S1-S5 (the brief is
``TASK-17-builds-medium.md``, section "Task 17b"). Phase 1 builds nothing of Task 17a: ``deck.builds`` is only read
here, never built.

What is pinned here:

* S1. ``deck.builds_level`` is a person edit: ``PERSON_EDIT_KEYS`` ends with it; a written turn keeps the stored value
  and drops one the model wrote when none is stored; a paste keeps its own when none is stored; ``story_for_editing``
  strips it, and the Story view's GET hides it while its PUT keeps it.
* S2. ``BUILDS_SELECT_LEVELS``, ``person_builds_level``, ``effective_builds_level``, ``with_builds_level`` and
  ``save_builds_level`` (mirrors ``save_look``: owner hop, not built, stale version, ValueError texts, one new
  version, one deck-level event, no save point, no model call).
* S3. ``PATCH /api/slides/htmlit/builds`` (``save_htmlit_builds_level``), after the look route: codes, body, order,
  and the session lock always released.
* S4. The slides read's ``htmlit`` block carries ``builds_level`` (the effective level).
* S5. The reply line "the select beats chat": exact text, each condition's negative case, appended last (after the
  warnings block), and the model call count unchanged.

Harness: ``app_client`` (test_htmlit_brand.py: the real app, the rollback ``env``, the slides permission check made a
no-op) for S2-S4, and ``writer_env`` (test_htmlit_story_writer.py: the real story writer node, only the model faked)
for the turns. Every observation is read back from the database, the HTTP answer or the saved reply.

SABOTAGE (for the reviewer):
  - ``builds_level`` left out of ``PERSON_EDIT_KEYS``                -> the S1 turn tests and "the select beats chat" RED.
  - ``effective_builds_level`` ignores the person, or deck.builds    -> the effective-level cases and the block RED.
  - ``with_builds_level`` changes ``deck.builds`` or its input       -> "never changes deck.builds", "deep copy" RED.
  - ``save_builds_level`` makes a save point, skips the event        -> the save test RED.
  - the route takes the session lock before the editing lock         -> "423 before the session lock" RED.
  - the line from ``current`` instead of the saved story read back   -> "a select change made while the model was
                                                                        thinking counts" RED.
  - the line when asked == before, or asked == person, or no person  -> the negative cases RED.
  - the line before the warnings block, or with one "\\n"            -> "appended last" RED.
"""
from __future__ import annotations

import copy
import html as _html
import json
import pathlib
import re

import pytest

from src.api.services.session_manager import VersionConflictError, get_session_manager
from src.database.models.profile_contributor import PermissionLevel
from src.services import htmlit_deck
from src.services.graph import story_writer as sw
from src.services.graph.state import scoped
from tests.unit.conftest_graph import graph_env  # noqa: F401 (a fixture)
from tests.unit.test_generation_rollback import (  # noqa: F401  (fixtures)
    OWNER,
    _no_request_id_in_context,
    env,
)
from tests.unit.test_htmlit_brand import (  # noqa: F401  (app_client is a fixture)
    _deck_event,
    _events,
    _everything,
    _lock_is_free,
    _make_htmlit_kind_without_story,
    _refuse_editing_lock,
    _refuse_permission,
    _save_points,
    _story_rows,
    app_client,
)
from tests.unit.test_htmlit_storage import write_story_row
from tests.unit.test_htmlit_story_writer import writer_env  # noqa: F401 (a fixture)

FIX = pathlib.Path(__file__).parent / "fixtures" / "htmlit_stories"
POV = json.loads((FIX / "pov_example.json").read_text())  # 9 topics, no gaps
DEMO = json.loads((FIX / "demo_example.json").read_text())  # 10 topics, a default-headline warning

BUILDS_URL = "/api/slides/htmlit/builds"
STORY_URL = "/api/slides/htmlit/story"
MY_LINES = {"title/settled": "Mine.", "close/notes": "Also mine."}

LEVEL_ERROR = "The builds level must be medium, on or off."
CANNOT_BUILD = "The deck could not be built with that builds level."
NOT_BUILT = "This deck has no html-it story yet."
NOT_HTMLIT = "This is not an html-it deck."
BUSY = "Session is currently processing another request. Please wait."

LINE_TEMPLATE = (
    "Builds: the Builds select in the deck bar is set to {label}, so the deck still {does}. "
    "To change it, pick another level in that select."
)
LINES = {
    "medium": "Builds: the Builds select in the deck bar is set to Medium, so the deck still builds the one or two "
              "slides that matter. To change it, pick another level in that select.",
    "on": "Builds: the Builds select in the deck bar is set to On, so the deck still builds every slide. "
          "To change it, pick another level in that select.",
    "off": "Builds: the Builds select in the deck bar is set to Off, so the deck still shows every slide whole. "
           "To change it, pick another level in that select.",
}
# Task 17a's reply line (C6) for a deck.builds whose level is not one of the three.
LEVEL_NOTE = "Builds: the level was not medium, on or off, so the deck builds as Medium."
# html-it's default-headline warning on the demo fixture, as the reply lists it (test_htmlit_story_writer.py).
DEMO_HEADLINE_BLOCK = (
    "\n\nhtml-it's writing check still flags these on the slides or the talk track:\n"
    "- These slides keep html-it's default headline: intro, live demo, one decision, platform, phases, close. "
    "Give each its own headline."
)


def _with(story: dict, **deck_keys) -> dict:
    out = copy.deepcopy(story)
    out.setdefault("deck", {}).update(copy.deepcopy(deck_keys))
    return out


def _without_deck(story: dict) -> dict:
    out = copy.deepcopy(story)
    out.pop("deck", None)
    return out


def _builds(level, topics=("big-picture", "story")) -> dict:
    """A Task 17a ``deck.builds`` value."""
    return {"level": level, "topics": list(topics)}


# What Task 17a stores for a story that names no level (C1): every stored turn and Story view save carries it.
MEDIUM_DEFAULT = {"level": "medium", "topics": ["big-picture", "story"]}


# ---------------------------------------------------------------------------
# S1: the person edit
# ---------------------------------------------------------------------------
def test_builds_level_is_the_last_person_edit_key():
    assert htmlit_deck.PERSON_EDIT_KEYS == ("lines", "text", "layout", "look", "added", "deleted", "builds_level")
    assert type(htmlit_deck.PERSON_EDIT_KEYS) is tuple


def test_keep_person_edits_keeps_the_stored_builds_level_over_the_model_s():
    stored = _with(DEMO, lines=MY_LINES, builds_level="off")
    answer = _with(dict(copy.deepcopy(DEMO), title="A revised title"), builds_level="on")
    answer0 = copy.deepcopy(answer)
    kept = htmlit_deck.keep_person_edits(answer, stored, pasted=False)
    assert kept["deck"]["builds_level"] == "off"
    assert kept == _with(answer, lines=MY_LINES, builds_level="off")
    assert answer == answer0
    # A pasted story's own value gives way to a stored one too.
    assert htmlit_deck.keep_person_edits(answer, stored, pasted=True)["deck"]["builds_level"] == "off"


def test_keep_person_edits_drops_a_model_written_builds_level_when_none_is_stored():
    answer = _with(DEMO, builds_level="on")
    assert htmlit_deck.keep_person_edits(answer, copy.deepcopy(DEMO), pasted=False) == DEMO
    assert htmlit_deck.keep_person_edits(answer, None, pasted=False) == DEMO


def test_keep_person_edits_keeps_a_pasted_builds_level_when_none_is_stored():
    pasted = _with(DEMO, builds_level="on")
    assert htmlit_deck.keep_person_edits(pasted, copy.deepcopy(DEMO), pasted=True) == pasted


def test_a_model_story_with_no_deck_keeps_the_stored_builds_level():
    answer = _without_deck(DEMO)
    kept = htmlit_deck.keep_person_edits(answer, _with(DEMO, builds_level="medium"), pasted=False)
    expected = copy.deepcopy(answer)
    expected["deck"] = {"builds_level": "medium"}
    assert kept == expected


def test_keep_person_edits_never_touches_the_model_s_deck_builds():
    """``deck.builds`` is the model's (Task 17a), not a person edit: a turn's value replaces the stored one."""
    stored = _with(DEMO, builds_level="off", builds=_builds("on"))
    answer = _with(DEMO, builds=_builds("medium", ["story"]))
    kept = htmlit_deck.keep_person_edits(answer, stored, pasted=False)
    assert kept["deck"]["builds"] == _builds("medium", ["story"])
    assert kept["deck"]["builds_level"] == "off"


def test_story_for_editing_strips_the_builds_level_and_keeps_deck_builds():
    stored = _with(DEMO, lines=MY_LINES, builds_level="on", builds=_builds("off"))
    before = copy.deepcopy(stored)
    assert htmlit_deck.story_for_editing(stored) == _with(DEMO, builds=_builds("off"))
    assert stored == before


def test_a_written_turn_keeps_the_stored_builds_level_over_the_model_s(writer_env):
    stored = _with(htmlit_deck.with_product_docs(POV), lines=MY_LINES, builds_level="off")
    writer_env.store(stored)
    revised = _with(dict(copy.deepcopy(POV), title="Revised title"), builds_level="on")
    run = writer_env.run(answers=[{"story": copy.deepcopy(revised)}], intent="edit")
    assert run.model_calls == 1
    assert run.updates == {"htmlit_saved": scoped(run.turn_id, True)}
    saved = htmlit_deck.load(run.session_id)
    expected = htmlit_deck.with_product_docs(copy.deepcopy(revised))
    expected["deck"]["builds_level"] = "off"
    expected["deck"]["lines"] = MY_LINES
    expected["deck"]["builds"] = MEDIUM_DEFAULT
    assert saved["version"] == 2 and saved["story"] == expected


def test_a_written_turn_puts_back_a_stored_builds_level_the_model_left_out(writer_env):
    writer_env.store(_with(htmlit_deck.with_product_docs(POV), builds_level="medium"))
    revised = dict(copy.deepcopy(POV), title="Revised title")
    run = writer_env.run(answers=[{"story": copy.deepcopy(revised)}], intent="edit")
    assert run.model_calls == 1
    expected = htmlit_deck.with_product_docs(copy.deepcopy(revised))
    expected["deck"]["builds_level"] = "medium"
    expected["deck"]["builds"] = MEDIUM_DEFAULT
    assert htmlit_deck.load(run.session_id)["story"] == expected


def test_a_written_turn_drops_a_builds_level_the_model_wrote_when_none_is_stored(writer_env):
    writer_env.store(htmlit_deck.with_product_docs(POV))
    revised = _with(dict(copy.deepcopy(POV), title="Revised title"), builds_level="on")
    run = writer_env.run(answers=[{"story": copy.deepcopy(revised)}], intent="edit")
    assert run.model_calls == 1
    saved = htmlit_deck.load(run.session_id)["story"]
    assert "builds_level" not in saved["deck"]
    expected = htmlit_deck.with_product_docs(copy.deepcopy(revised))
    del expected["deck"]["builds_level"]
    expected["deck"]["builds"] = MEDIUM_DEFAULT
    assert saved == expected


def test_a_pasted_story_keeps_its_own_builds_level_when_none_is_stored(writer_env):
    pasted = _with(POV, builds_level="off")
    run = writer_env.run(
        answers=[], intent="build", user_request="```json\n" + json.dumps(pasted) + "\n```", deck_spec=None,
    )
    assert run.model_calls == 0
    saved = htmlit_deck.load(run.session_id)["story"]
    assert saved["deck"]["builds_level"] == "off"
    assert saved == _with(htmlit_deck.with_product_docs(pasted, keep_from=pasted), builds=MEDIUM_DEFAULT)


# ---------------------------------------------------------------------------
# S2: the server functions
# ---------------------------------------------------------------------------
def test_the_select_levels_are_medium_on_off_in_that_order():
    assert htmlit_deck.BUILDS_SELECT_LEVELS == ("medium", "on", "off")
    assert type(htmlit_deck.BUILDS_SELECT_LEVELS) is tuple


@pytest.mark.parametrize("story, expected", [
    ({"deck": {"builds_level": "medium"}}, "medium"),
    ({"deck": {"builds_level": "on"}}, "on"),
    ({"deck": {"builds_level": "off"}, "title": "x"}, "off"),
    ({"deck": {"builds_level": "on", "builds": {"level": "off"}}}, "on"),
    (None, None), ("x", None), (["on"], None), ({}, None), ({"deck": None}, None), ({"deck": "on"}, None),
    ({"deck": {}}, None), ({"deck": {"builds_level": None}}, None), ({"deck": {"builds_level": "ON"}}, None),
    ({"deck": {"builds_level": "Medium"}}, None), ({"deck": {"builds_level": "every"}}, None),
    ({"deck": {"builds_level": ""}}, None), ({"deck": {"builds_level": 1}}, None),
    ({"deck": {"builds_level": True}}, None), ({"deck": {"builds_level": ["on"]}}, None),
    ({"deck": {"builds_level": {"level": "on"}}}, None), ({"deck": {"builds": {"level": "on"}}}, None),
], ids=lambda v: None)
def test_person_builds_level_reads_one_of_the_three_and_nothing_else(story, expected):
    assert htmlit_deck.person_builds_level(story) == expected


@pytest.mark.parametrize("story, expected", [
    # The person's choice wins over the story's own level.
    ({"deck": {"builds_level": "off", "builds": {"level": "on"}}}, "off"),
    ({"deck": {"builds_level": "on", "builds": {"level": "medium"}}}, "on"),
    ({"deck": {"builds_level": "medium", "builds": {"level": "off"}}}, "medium"),
    ({"deck": {"builds_level": "on"}}, "on"),
    # No person choice: the story's own deck.builds.level, when valid.
    ({"deck": {"builds": {"level": "on", "topics": []}}}, "on"),
    ({"deck": {"builds": {"level": "off"}}}, "off"),
    ({"deck": {"builds": {"level": "medium", "topics": ["story"]}}}, "medium"),
    ({"deck": {"builds_level": "every", "builds": {"level": "off"}}}, "off"),
    ({"deck": {"builds_level": None, "builds": {"level": "on"}}}, "on"),
    # Otherwise Medium.
    ({"deck": {"builds": {"level": "ON"}}}, "medium"),
    ({"deck": {"builds": {"level": None}}}, "medium"),
    ({"deck": {"builds": {"topics": ["story"]}}}, "medium"),
    ({"deck": {"builds": "on"}}, "medium"),
    ({"deck": {"builds": ["on"]}}, "medium"),
    ({"deck": {"builds_level": "every"}}, "medium"),
    ({"deck": {}}, "medium"), ({}, "medium"), ({"deck": None}, "medium"), (None, "medium"), ("x", "medium"),
], ids=lambda v: None)
def test_effective_builds_level_is_the_person_s_then_the_story_s_then_medium(story, expected):
    assert htmlit_deck.effective_builds_level(story) == expected


def test_effective_builds_level_of_the_worked_examples_is_medium():
    assert htmlit_deck.effective_builds_level(POV) == "medium"
    assert htmlit_deck.effective_builds_level(DEMO) == "medium"


@pytest.mark.parametrize("level", ["medium", "on", "off"])
def test_with_builds_level_sets_it_on_a_deep_copy(level):
    stored = _with(DEMO, lines=MY_LINES)
    before = copy.deepcopy(stored)
    out = htmlit_deck.with_builds_level(stored, level)
    assert out == _with(stored, builds_level=level)
    assert stored == before
    out["deck"]["lines"]["title/settled"] = "changed"
    assert stored == before, "the copy is deep"


def test_with_builds_level_replaces_the_old_level():
    out = htmlit_deck.with_builds_level(_with(DEMO, builds_level="on"), "off")
    assert out["deck"]["builds_level"] == "off"
    assert out == _with(DEMO, builds_level="off")


def test_with_builds_level_on_a_story_with_no_deck_adds_one():
    story = _without_deck(DEMO)
    out = htmlit_deck.with_builds_level(story, "on")
    expected = copy.deepcopy(story)
    expected["deck"] = {"builds_level": "on"}
    assert out == expected and "deck" not in story


def test_with_builds_level_never_changes_deck_builds():
    story = _with(DEMO, builds=_builds("on", ["story"]))
    out = htmlit_deck.with_builds_level(story, "off")
    assert out["deck"]["builds"] == _builds("on", ["story"])
    assert out == _with(story, builds_level="off")


@pytest.mark.parametrize("bad", ["ON", "Medium", "", "every", None, 1, True, ["on"], {"level": "on"}])
def test_with_builds_level_refuses_anything_but_the_three(bad):
    before = copy.deepcopy(DEMO)
    with pytest.raises(ValueError) as info:
        htmlit_deck.with_builds_level(DEMO, bad)
    assert str(info.value) == LEVEL_ERROR
    assert DEMO == before


def test_the_builds_level_functions_read_no_database(monkeypatch):
    def _no_db(*args, **kwargs):
        raise AssertionError("the database was opened")

    monkeypatch.setattr("src.core.database.get_db_session", _no_db)
    monkeypatch.setattr("src.core.database.get_session_local", _no_db)
    story = htmlit_deck.with_builds_level(DEMO, "off")
    assert htmlit_deck.person_builds_level(story) == "off"
    assert htmlit_deck.effective_builds_level(story) == "off"


def _store_broken(app) -> int:
    """A deck row and a stored story html-it cannot build (no ``story``): saved, then the row overwritten."""
    app.store_via_save_story(DEMO)
    broken = copy.deepcopy(DEMO)
    broken.pop("story")
    version = app.store(broken)
    assert htmlit_deck.check_story(broken).errors
    return version


def _no_model_call(monkeypatch):
    def _refuse(*args, **kwargs):
        raise AssertionError("a model call was made")

    monkeypatch.setattr("src.services.agent_runtime.get_agent_runtime", _refuse)


@pytest.mark.parametrize("level", ["medium", "on", "off"])
def test_save_builds_level_stores_it_bumps_the_version_and_records_one_deck_level_event(app_client, monkeypatch,
                                                                                       level):
    app = app_client
    _no_model_call(monkeypatch)
    stored = _with(DEMO, lines=MY_LINES, builds=_builds("on"))
    v1 = app.store_via_save_story(stored)
    deck0, events0, points0 = app.env.deck_row(app.sid), _events(app), _save_points(app)

    out = htmlit_deck.save_builds_level(app.sid, level, expected_version=v1)

    assert out == {"builds_level": level, "version": v1 + 1}
    loaded = htmlit_deck.load(app.sid)
    assert loaded["version"] == v1 + 1
    assert loaded["story"] == _with(stored, builds_level=level), "deck.builds is never changed"
    assert _events(app)[len(events0):] == _deck_event(app, app.sid)
    assert _save_points(app) == points0, "a builds level makes no save point"
    assert app.env.deck_row(app.sid) == deck0


def test_save_builds_level_with_no_expected_version_saves(app_client):
    app = app_client
    v1 = app.store_via_save_story(_with(DEMO, builds_level="on"))
    assert htmlit_deck.save_builds_level(app.sid, "off", expected_version=None) == {"builds_level": "off",
                                                                                   "version": v1 + 1}
    assert htmlit_deck.load(app.sid)["story"] == _with(DEMO, builds_level="off")


def test_save_builds_level_with_a_stale_version_raises_and_writes_nothing(app_client):
    app = app_client
    v1 = app.store_via_save_story(DEMO)
    before = _everything(app)
    for stale in (v1 - 1, v1 + 1):
        with pytest.raises(VersionConflictError):
            htmlit_deck.save_builds_level(app.sid, "on", expected_version=stale)
    assert _everything(app) == before


def test_save_builds_level_with_no_story_or_no_deck_row_raises_not_built(app_client):
    app = app_client
    with pytest.raises(htmlit_deck.HtmlitStoryNotBuiltError) as info:
        htmlit_deck.save_builds_level(app.sid, "on", expected_version=None)
    assert info.value.errors == [NOT_BUILT]
    v1 = app.store(DEMO)  # the story row alone
    before = _everything(app)
    with pytest.raises(htmlit_deck.HtmlitStoryNotBuiltError) as info:
        htmlit_deck.save_builds_level(app.sid, "on", expected_version=v1)
    assert info.value.errors == [NOT_BUILT]
    assert _everything(app) == before


@pytest.mark.parametrize("bad", ["ON", "every", "", None, 1])
def test_save_builds_level_refuses_a_bad_level_and_writes_nothing(app_client, bad):
    app = app_client
    v1 = app.store_via_save_story(_with(DEMO, lines=MY_LINES))
    before = _everything(app)
    with pytest.raises(ValueError) as info:
        htmlit_deck.save_builds_level(app.sid, bad, expected_version=v1)
    assert str(info.value) == LEVEL_ERROR
    assert _everything(app) == before


def test_save_builds_level_on_a_deck_that_cannot_build_raises_and_writes_nothing(app_client):
    app = app_client
    v1 = _store_broken(app)
    before = _everything(app)
    with pytest.raises(ValueError) as info:
        htmlit_deck.save_builds_level(app.sid, "on", expected_version=v1)
    assert str(info.value) == CANNOT_BUILD
    assert _everything(app) == before


def test_a_contributor_s_builds_level_writes_the_owner_s_row(app_client):
    app = app_client
    v1 = app.store_via_save_story(DEMO)
    contrib = app.env.contributor(app.sid)
    events0 = _events(app)
    assert htmlit_deck.save_builds_level(contrib, "off", expected_version=v1) == {"builds_level": "off",
                                                                                 "version": v1 + 1}
    rows = _story_rows(app)
    assert [(sid, version) for sid, version, _ in rows] == [(app.env.pk(app.sid), v1 + 1)]
    assert rows[0][2] == _with(DEMO, builds_level="off")
    assert _events(app)[len(events0):] == _deck_event(app, contrib)


# ---------------------------------------------------------------------------
# S3: PATCH /api/slides/htmlit/builds
# ---------------------------------------------------------------------------
def _patch(app, body, sid=None):
    return app.client.patch(BUILDS_URL, json={"session_id": sid or app.sid, **body})


def test_the_route_is_save_htmlit_builds_level_on_patch_htmlit_builds_after_the_look_route():
    from src.api.routes import slides

    routes = [r for r in slides.router.routes if getattr(r, "path", "").endswith("/htmlit/builds")]
    assert [(sorted(r.methods), r.endpoint.__name__) for r in routes] == [(["PATCH"], "save_htmlit_builds_level")]
    paths = [getattr(r, "path", "") for r in slides.router.routes]
    look = next(i for i, p in enumerate(paths) if p.endswith("/htmlit/look"))
    assert paths.index(routes[0].path) > look


def test_the_request_model_has_the_three_fields():
    from src.api.routes import slides

    model = slides.HtmlitBuildsLevelRequest
    assert set(model.model_fields) == {"session_id", "level", "expected_version"}
    assert model(session_id="s", level="on").expected_version is None


def test_the_route_saves_the_level_and_the_block_shows_it(app_client, monkeypatch):
    app = app_client
    _no_model_call(monkeypatch)
    v1 = app.store_via_save_story(_with(DEMO, lines=MY_LINES))
    events0, points0 = _events(app), _save_points(app)
    assert app.slides().json()["htmlit"]["builds_level"] == "medium"

    r = _patch(app, {"level": "off", "expected_version": v1})
    assert r.status_code == 200, r.text
    assert r.json() == {"builds_level": "off", "version": v1 + 1}
    assert app.permission_calls[-1] == (app.sid, PermissionLevel.CAN_EDIT)
    assert htmlit_deck.load(app.sid)["story"] == _with(DEMO, lines=MY_LINES, builds_level="off")
    assert _events(app)[len(events0):] == _deck_event(app, app.sid)
    assert _save_points(app) == points0
    assert _lock_is_free(app.sid)
    block = app.slides().json()["htmlit"]
    assert block["builds_level"] == "off" and block["version"] == v1 + 1


def test_the_route_without_a_version_saves(app_client):
    app = app_client
    v1 = app.store_via_save_story(DEMO)
    r = _patch(app, {"level": "on"})
    assert r.status_code == 200, r.text
    assert r.json() == {"builds_level": "on", "version": v1 + 1}
    assert _lock_is_free(app.sid)


def test_the_route_without_edit_permission_is_a_403_before_anything_else(app_client, monkeypatch):
    app = app_client
    v1 = app.store_via_save_story(DEMO)
    before = _everything(app)
    _refuse_permission(monkeypatch)
    _refuse_editing_lock(monkeypatch)
    assert _patch(app, {"level": "on", "expected_version": v1}).status_code == 403
    other = app.env.new_session(created_by=OWNER, title="MK-SLIDES")
    assert _patch(app, {"level": "on"}, sid=other).status_code == 403
    assert _everything(app) == before


def test_the_route_on_a_slides_deck_is_a_409_before_the_editing_lock(app_client, monkeypatch):
    app = app_client
    assert htmlit_deck.session_kind(app.sid) == "slides"
    events0 = _events(app)
    _refuse_editing_lock(monkeypatch)
    r = _patch(app, {"level": "on"})
    assert r.status_code == 409, r.text
    assert r.json()["detail"] == NOT_HTMLIT
    assert htmlit_deck.load(app.sid) is None and _events(app) == events0


def test_the_route_without_the_editing_lock_is_a_423_before_the_session_lock(app_client, monkeypatch):
    app = app_client
    v1 = app.store_via_save_story(DEMO)
    before = _everything(app)
    _refuse_editing_lock(monkeypatch)
    manager = get_session_manager()
    assert manager.acquire_session_lock(app.sid) is True
    try:
        r = _patch(app, {"level": "on", "expected_version": v1})
    finally:
        manager.release_session_lock(app.sid)
    assert r.status_code == 423, r.text
    assert _everything(app) == before


def test_the_route_while_the_session_is_busy_is_a_409_and_writes_nothing(app_client):
    app = app_client
    v1 = app.store_via_save_story(DEMO)
    before = _everything(app)
    manager = get_session_manager()
    assert manager.acquire_session_lock(app.sid) is True
    try:
        r = _patch(app, {"level": "on", "expected_version": v1})
        assert r.status_code == 409, r.text
        assert r.json()["detail"] == BUSY
        assert manager.acquire_session_lock(app.sid) is False, "the route never released a lock it did not take"
    finally:
        manager.release_session_lock(app.sid)
    assert _everything(app) == before


def test_the_route_with_a_stale_version_is_a_409_and_writes_nothing(app_client):
    app = app_client
    v1 = app.store_via_save_story(DEMO)
    before = _everything(app)
    r = _patch(app, {"level": "on", "expected_version": v1 - 1})
    assert r.status_code == 409, r.text
    assert _everything(app) == before
    assert _lock_is_free(app.sid)


def test_the_route_on_an_html_it_deck_with_no_story_is_a_409(app_client):
    app = app_client
    _make_htmlit_kind_without_story(app)
    r = _patch(app, {"level": "on"})
    assert r.status_code == 409, r.text
    assert r.json()["detail"] == NOT_BUILT
    assert htmlit_deck.load(app.sid) is None
    assert _lock_is_free(app.sid)


@pytest.mark.parametrize("bad", ["ON", "every", ""])
def test_the_route_answers_a_bad_level_with_a_400_and_writes_nothing(app_client, bad):
    app = app_client
    v1 = app.store_via_save_story(_with(DEMO, lines=MY_LINES))
    before = _everything(app)
    r = _patch(app, {"level": bad, "expected_version": v1})
    assert r.status_code == 400, r.text
    assert r.json()["detail"] == LEVEL_ERROR
    assert _everything(app) == before
    assert _lock_is_free(app.sid)


def test_the_route_answers_a_deck_that_cannot_build_with_a_400_and_writes_nothing(app_client):
    app = app_client
    v1 = _store_broken(app)
    before = _everything(app)
    r = _patch(app, {"level": "on", "expected_version": v1})
    assert r.status_code == 400, r.text
    assert r.json()["detail"] == CANNOT_BUILD
    assert _everything(app) == before
    assert _lock_is_free(app.sid)


@pytest.mark.parametrize("body", [{}, {"expected_version": 1}, {"level": ["on"]}, {"level": {"level": "on"}}],
                         ids=["no-key", "no-key-with-version", "list", "dict"])
def test_a_missing_or_mistyped_level_is_a_422_and_writes_nothing(app_client, body):
    app = app_client
    app.store_via_save_story(DEMO)
    before = _everything(app)
    r = _patch(app, body)
    assert r.status_code == 422, r.text
    assert _everything(app) == before
    assert _lock_is_free(app.sid)


def test_the_story_view_hides_and_keeps_the_builds_level(app_client):
    app = app_client
    v1 = app.store_via_save_story(_with(DEMO, lines=MY_LINES, builds_level="off"))
    got = app.client.get(STORY_URL, params={"session_id": app.sid})
    assert got.status_code == 200, got.text
    assert got.json() == {"story": DEMO, "version": v1}
    edit = dict(got.json()["story"], title="MK-STORY-EDIT")
    r = app.client.put(STORY_URL, json={"session_id": app.sid, "story": edit, "expected_version": v1})
    assert r.status_code == 200, r.text
    assert htmlit_deck.load(app.sid)["story"] == _with(
        htmlit_deck.with_product_docs(edit, keep_from=edit), lines=MY_LINES, builds_level="off",
        builds=MEDIUM_DEFAULT)


def test_a_story_view_put_cannot_add_a_builds_level_when_none_is_stored(app_client):
    app = app_client
    v1 = app.store_via_save_story(DEMO)
    edit = _with(dict(copy.deepcopy(DEMO), title="MK-STORY-EDIT"), builds_level="on")
    r = app.client.put(STORY_URL, json={"session_id": app.sid, "story": edit, "expected_version": v1})
    assert r.status_code == 200, r.text
    assert "builds_level" not in htmlit_deck.load(app.sid)["story"]["deck"]


# ---------------------------------------------------------------------------
# S4: the slides read's htmlit block
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("deck_keys, expected", [
    ({}, "medium"),
    ({"builds_level": "off"}, "off"),
    ({"builds_level": "on"}, "on"),
    ({"builds": {"level": "on"}}, "on"),
    ({"builds": {"level": "off"}, "builds_level": "medium"}, "medium"),
    ({"builds_level": "every"}, "medium"),
    ({"builds": "on"}, "medium"),
], ids=["none", "person-off", "person-on", "story-on", "person-beats-story", "bad-person", "bad-builds"])
def test_the_block_carries_the_effective_builds_level(app_client, deck_keys, expected):
    app = app_client
    story = _with(POV, **deck_keys)
    app.store(story)
    block = app.slides().json()["htmlit"]
    assert block is not None
    assert block["builds_level"] == expected
    assert block["title"] == POV["title"] and block["version"] == 1
    assert block["topics"] == [{"id": t.id, "label": t.label} for t in htmlit_deck.topics(POV)]


# ---------------------------------------------------------------------------
# S5: the reply line, "the select beats chat"
# ---------------------------------------------------------------------------
STORED_POV = htmlit_deck.with_product_docs(POV)  # its docs links set, so a revise changes no link


def _revise_reply(story: dict, current: dict, saved: dict) -> str:
    """Today's revise reply (before this task's line): the verb and topic count, then the change lines."""
    return (
        f"Revised the story and rebuilt the html-it deck: {htmlit_deck.topic_count(story)} topics.\n"
        + "\n".join(sw.change_lines(current, saved, None))
    )


def _revise_with(writer_env, stored: dict, asked: dict, **run_kw):
    """Store *stored*, run one edit turn whose model answers *asked*, and return the run, the reply and the saved
    story."""
    writer_env.store(stored)
    run = writer_env.run(answers=[{"story": copy.deepcopy(asked)}], intent="edit", **run_kw)
    assert run.updates == {"htmlit_saved": scoped(run.turn_id, True)}, "the line never fails the turn"
    [reply] = run.replies
    saved = htmlit_deck.load(run.session_id)["story"]
    return run, reply.text, saved


def test_the_line_template_is_exact():
    assert sw.BUILDS_SELECT_LINE == LINE_TEMPLATE


@pytest.mark.parametrize("person, asked", [("medium", "on"), ("on", "off"), ("off", "on")])
def test_the_select_beats_chat_and_the_reply_says_so_last(writer_env, person, asked):
    stored = _with(STORED_POV, builds_level=person)
    revised = _with(dict(copy.deepcopy(STORED_POV), title="Revised title"), builds=_builds(asked))
    run, text, saved = _revise_with(writer_env, stored, revised)
    assert run.model_calls == 1
    assert saved["deck"]["builds_level"] == person, "the select wins"
    assert saved["deck"]["builds"] == _builds(asked), "the model's own level is saved as it wrote it"
    assert text == _revise_reply(revised, stored, saved) + "\n\n" + LINES[person]
    assert text.count("Builds select") == 1


def test_a_select_change_made_while_the_model_was_thinking_counts(writer_env, monkeypatch):
    stored = STORED_POV  # no person choice when the turn starts
    adapter = writer_env.base.rt.adapter
    real_invoke = adapter.invoke

    def invoke_after_a_save(**kw):
        now = htmlit_deck.load(writer_env.session_id)["story"]
        write_story_row(writer_env.session_id, _with(now, builds_level="medium"))
        return real_invoke(**kw)

    monkeypatch.setattr(adapter, "invoke", invoke_after_a_save)
    revised = _with(dict(copy.deepcopy(STORED_POV), title="Revised title"), builds=_builds("on"))
    run, text, saved = _revise_with(writer_env, stored, revised)
    assert run.model_calls == 1
    assert saved["deck"]["builds_level"] == "medium"
    assert text.endswith("\n\n" + LINES["medium"])
    assert text.count("Builds select") == 1


def test_the_line_follows_the_warnings_block_and_the_model_call_count_is_unchanged(writer_env):
    stored_demo = htmlit_deck.with_product_docs(DEMO)
    revised = _with(dict(copy.deepcopy(stored_demo), title="Revised title"), builds=_builds("on"))
    # The control: the same turn with no person choice makes the same calls and ends with the warnings block.
    control = writer_env.fresh()
    control.store(stored_demo)
    plain = control.run(answers=[{"story": copy.deepcopy(revised)}, {"story": copy.deepcopy(revised)}],
                        intent="edit")
    [plain_reply] = plain.replies
    plain_saved = htmlit_deck.load(plain.session_id)["story"]
    assert plain_reply.text == _revise_reply(revised, stored_demo, plain_saved) + DEMO_HEADLINE_BLOCK
    assert "Builds select" not in plain_reply.text

    stored = _with(stored_demo, builds_level="off")
    writer_env.store(stored)
    run = writer_env.run(answers=[{"story": copy.deepcopy(revised)}, {"story": copy.deepcopy(revised)}],
                         intent="edit")
    assert run.model_calls == plain.model_calls == 2, "the line adds no model call and no retry"
    [reply] = run.replies
    saved = htmlit_deck.load(run.session_id)["story"]
    # The change lines compare the decks as built, at the person's Off (S9); the rest is the control's reply.
    assert reply.text == (_revise_reply(revised, stored, saved) + DEMO_HEADLINE_BLOCK + "\n\n" + LINES["off"])


def test_a_pasted_story_that_asks_for_another_level_gets_the_line(writer_env):
    writer_env.store(_with(STORED_POV, builds_level="off"))
    pasted = _with(POV, builds=_builds("on"))
    run = writer_env.run(
        answers=[], intent="build", user_request="```json\n" + json.dumps(pasted) + "\n```", deck_spec=None,
    )
    assert run.model_calls == 0
    [reply] = run.replies
    saved = htmlit_deck.load(run.session_id)["story"]
    assert saved["deck"]["builds_level"] == "off"
    assert reply.text.endswith("\n\n" + LINES["off"])
    assert reply.text.count("Builds select") == 1


# --- each condition's negative case ----------------------------------------------------------------------------


def test_no_line_without_a_person_choice(writer_env):
    revised = _with(dict(copy.deepcopy(STORED_POV), title="Revised title"), builds=_builds("on"))
    run, text, saved = _revise_with(writer_env, STORED_POV, revised)
    assert "builds_level" not in saved["deck"]
    assert text == _revise_reply(revised, STORED_POV, saved)


def test_no_line_on_a_first_build_with_no_stored_story(writer_env):
    asked = _with(POV, builds=_builds("on"))
    run = writer_env.run(answers=[{"story": copy.deepcopy(asked)}], intent="build")
    [reply] = run.replies
    assert reply.text == f"Wrote the story and built the html-it deck: {htmlit_deck.topic_count(asked)} topics."


@pytest.mark.parametrize("builds", [None, "on", ["on"], {"level": "every"}, {"level": "ON"}, {"topics": ["story"]},
                                    {"level": None}],
                         ids=["absent", "string", "list", "other-text", "upper-case", "no-level", "null-level"])
def test_no_line_when_the_turn_s_story_names_no_valid_level(writer_env, builds):
    stored = _with(STORED_POV, builds_level="off")
    revised = dict(copy.deepcopy(STORED_POV), title="Revised title")
    if builds is not None:
        revised = _with(revised, builds=builds)
    run, text, saved = _revise_with(writer_env, stored, revised)
    assert saved["deck"]["builds_level"] == "off"
    # Task 17a's own correction (C6) is said for every value but a missing one; this task's line never is (S11).
    own = "" if builds is None else "\n\n" + LEVEL_NOTE
    assert text == _revise_reply(revised, stored, saved) + own


def test_no_line_when_the_turn_keeps_the_stored_level(writer_env):
    stored = _with(STORED_POV, builds_level="off", builds=_builds("on"))
    revised = _with(dict(copy.deepcopy(STORED_POV), title="Revised title"), builds=_builds("on"))
    run, text, saved = _revise_with(writer_env, stored, revised)
    assert text == _revise_reply(revised, stored, saved)


def test_no_line_when_the_turn_asks_for_medium_and_the_stored_story_names_none(writer_env):
    """``before`` is Medium when the stored story names no valid level, so asking for Medium changes nothing."""
    stored = _with(STORED_POV, builds_level="off")
    revised = _with(dict(copy.deepcopy(STORED_POV), title="Revised title"), builds=_builds("medium", ["story"]))
    run, text, saved = _revise_with(writer_env, stored, revised)
    assert text == _revise_reply(revised, stored, saved)


def test_a_stored_bad_level_counts_as_medium(writer_env):
    """A stored ``deck.builds`` with no valid level is ``before == "medium"``: asking for On is a change."""
    stored = _with(STORED_POV, builds_level="off", builds={"level": "every"})
    revised = _with(dict(copy.deepcopy(STORED_POV), title="Revised title"), builds=_builds("on"))
    run, text, saved = _revise_with(writer_env, stored, revised)
    assert text == _revise_reply(revised, stored, saved) + "\n\n" + LINES["off"]


def test_no_line_when_the_turn_asks_for_the_person_s_own_level(writer_env):
    stored = _with(STORED_POV, builds_level="on")
    revised = _with(dict(copy.deepcopy(STORED_POV), title="Revised title"), builds=_builds("on"))
    run, text, saved = _revise_with(writer_env, stored, revised)
    assert saved["deck"]["builds_level"] == "on"
    assert text == _revise_reply(revised, stored, saved)


# ===========================================================================
# Phase 2 (after the rebase onto Task 17a): S9, S10, S11
# ===========================================================================
POV_ON_BUILT = ["big-picture", "intro", "story", "one-decision", "platform", "phases", "close"]
DEMO_ON_BUILT = ["big-picture", "intro", "story", "live-demo", "one-decision", "platform", "phases", "close"]
_DATA_B = re.compile(r'\sdata-b="\d+"')
_BODY = re.compile(r"<body[^>]*>")
_LINES_BLOCK = re.compile(r'<script type="application/json" id="tellr-lines">(.*?)</script>', re.S)
BAD_PICK = {"level": "medium", "topics": ["x", "intro", "story", "one-decision", "platform"]}


def _deck_of(story: dict) -> str:
    return htmlit_deck.render(story, "deck.html")


def _built_topics(deck_html: str) -> list:
    """The topic ids whose section has any ``data-b``, in deck order."""
    return [sid for sid, sec in htmlit_deck.topic_sections(deck_html).items() if _DATA_B.search(sec)]


def _body(deck_html: str) -> str:
    return _BODY.search(deck_html).group(0)


def _stored(story: dict, builds=MEDIUM_DEFAULT, **deck_keys) -> dict:
    """*story* as Task 17a stores it (its effective ``deck.builds``), plus *deck_keys*."""
    return _with(story, builds=builds, **deck_keys)


def _lines_block(deck_html: str) -> dict:
    m = _LINES_BLOCK.search(deck_html)
    assert m, "the deck carries the lines block"
    return json.loads(m.group(1))


def _section_say(deck_html: str, topic: str) -> tuple:
    """A topic section's ``data-settled-say`` and ``data-whole-say``, unescaped."""
    section = htmlit_deck.topic_sections(deck_html)[topic]
    opening = section[:section.index(">") + 1]

    def attr(name):
        m = re.search(rf'\s{name}="([^"]*)"', opening)
        return _html.unescape(m.group(1)) if m else None

    return attr("data-settled-say"), attr("data-whole-say")


# ---------------------------------------------------------------------------
# S9: the select overrides the level in every build
# ---------------------------------------------------------------------------
def test_the_select_levels_are_17a_s_levels():
    assert htmlit_deck.BUILDS_SELECT_LEVELS == htmlit_deck.BUILDS_LEVELS == ("medium", "on", "off")


@pytest.mark.parametrize("story, built", [(POV, POV_ON_BUILT), (DEMO, DEMO_ON_BUILT)], ids=["pov", "demo"])
def test_on_over_a_medium_story_builds_every_topic_as_html_it_s_on_deck(story, built):
    stored = _stored(story, builds_level="on")
    deck = _deck_of(stored)
    assert _body(deck) == '<body data-builds-level="on">'
    assert _built_topics(deck) == built
    assert deck == htmlit_deck.on_deck(_stored(story)), "the person's On is html-it's own On deck"
    assert stored["deck"]["builds"] == MEDIUM_DEFAULT, "the build reads a copy"


@pytest.mark.parametrize("story", [POV, DEMO], ids=["pov", "demo"])
@pytest.mark.parametrize("own", [MEDIUM_DEFAULT, {"level": "on", "topics": ["story"]}], ids=["medium", "on"])
def test_off_builds_every_topic_whole(story, own):
    deck = _deck_of(_stored(story, builds=own, builds_level="off"))
    assert _body(deck) == '<body data-builds-level="off">'
    assert _built_topics(deck) == [] and not _DATA_B.search(deck)
    assert deck == _deck_of(_stored(story, builds=dict(own, level="off"))), "the story's own Off deck"


@pytest.mark.parametrize("story", [POV, DEMO], ids=["pov", "demo"])
def test_medium_over_a_story_at_on_builds_only_the_story_s_own_topics(story):
    own = {"level": "on", "topics": ["story"]}
    deck = _deck_of(_stored(story, builds=own, builds_level="medium"))
    assert _body(deck) == '<body data-builds-level="medium">'
    assert _built_topics(deck) == ["story"], "the model's topics pick still applies under Medium"
    assert deck == _deck_of(_stored(story, builds={"level": "medium", "topics": ["story"]}))


@pytest.mark.parametrize("builds", ["on", ["story"], None, ...], ids=["string", "list", "null", "absent"])
def test_a_misshapen_or_missing_deck_builds_still_takes_the_person_s_level(builds):
    story = _with(POV, builds_level="on")
    if builds is not ...:
        story["deck"]["builds"] = builds
    deck = _deck_of(story)
    assert _body(deck) == '<body data-builds-level="on">'
    assert _built_topics(deck) == POV_ON_BUILT


@pytest.mark.parametrize("level", ["medium", "on", "off"])
def test_the_select_s_level_shows_in_the_deck_the_single_file_and_the_thumbnails(level):
    stored = _stored(POV, builds={"level": "on" if level != "on" else "off", "topics": ["story"]},
                     builds_level=level)
    expected_built = {"medium": ["story"], "on": POV_ON_BUILT, "off": []}[level]
    deck = _deck_of(stored)
    assert _body(deck) == f'<body data-builds-level="{level}">'
    assert _built_topics(deck) == expected_built
    single = htmlit_deck.render(stored, htmlit_deck.SINGLE_FILE_NAME)
    assert _body(single) == f'<body data-builds-level="{level}">'
    assert _built_topics(single) == expected_built
    assert htmlit_deck.effective_builds_level(stored) == level
    for tid in ("story", "one-decision"):
        preview = htmlit_deck.topic_preview(stored, tid)
        assert f'data-builds-level="{level}"' in _body(preview)
        assert bool(_DATA_B.search(htmlit_deck.topic_sections(preview)[tid])) == (tid in expected_built), tid
    exported = htmlit_deck.export_documents(stored)
    assert all(f'data-builds-level="{level}"' in _body(d["html"]) for d in exported)


@pytest.mark.parametrize("level", ["medium", "on", "off"])
@pytest.mark.parametrize("story", [POV, DEMO], ids=["pov", "demo"])
def test_on_deck_line_ids_and_gaps_never_change_with_the_select(story, level):
    plain = _stored(story)
    chosen = _stored(story, builds_level=level)
    assert htmlit_deck.on_deck(chosen) == htmlit_deck.on_deck(plain)
    assert htmlit_deck.line_ids(htmlit_deck.on_deck(chosen)) == htmlit_deck.line_ids(htmlit_deck.on_deck(plain))
    assert htmlit_deck.check_story(chosen).gaps == htmlit_deck.check_story(plain).gaps
    # A line for a build the person's Off shows whole is still a line of the deck.
    assert htmlit_deck.lines(htmlit_deck.with_line(chosen, "story/3", "MK.")) == {"story/3": "MK."}


@pytest.mark.parametrize("level", ["medium", "on", "off"])
@pytest.mark.parametrize("value", [BAD_PICK, {"level": "every"}, None, ...], ids=["bad-pick", "bad-level", "null",
                                                                                   "absent"])
def test_with_builds_reads_only_deck_builds(level, value):
    story = copy.deepcopy(POV) if value is ... else _with(POV, builds=value)
    plain, plain_lines = htmlit_deck.with_builds(story)
    chosen, chosen_lines = htmlit_deck.with_builds(_with(story, builds_level=level))
    assert chosen_lines == plain_lines
    assert chosen == _with(plain, builds_level=level), "the select never writes into deck.builds"


@pytest.mark.parametrize("story, expected", [
    ({"deck": {"builds": {"level": "on"}}}, "on"),
    ({"deck": {"builds": {"level": "every"}}}, "medium"),
    ({"deck": {"builds": "off"}}, "medium"),
    ({"deck": {"builds_level": "off", "builds": {"level": "on"}}}, "off"),
], ids=["own-on", "own-bad", "own-misshapen", "person"])
def test_effective_builds_level_falls_back_to_17a_s_level(story, expected):
    assert htmlit_deck.effective_builds_level(story) == expected
    if htmlit_deck.person_builds_level(story) is None:
        assert htmlit_deck.effective_builds_level(story) == htmlit_deck.builds_level(story)


@pytest.mark.parametrize("level, topic, one_line", [
    ("on", "one-decision", False),   # built under the person's On, so two lines
    ("off", "story", True),          # whole under the person's Off, so one line
    ("medium", "story", False),      # the story's own Medium pick still builds
])
def test_with_line_follows_the_effective_level(level, topic, one_line):
    stored = _stored(POV, builds={"level": "on" if level == "off" else "medium", "topics": ["story"]},
                     builds_level=level)
    out = htmlit_deck.with_line(stored, f"{topic}/settled", "MK settled.")
    expected = {f"{topic}/settled": "MK settled."}
    if one_line:
        expected[f"{topic}/whole"] = "MK settled."
    assert htmlit_deck.lines(out) == expected


@pytest.mark.parametrize("level", ["medium", "on", "off"])
def test_save_builds_level_leaves_deck_builds_and_the_served_deck_shows_the_level(app_client, level):
    app = app_client
    own = {"level": "on" if level != "on" else "off", "topics": ["story"]}
    v1 = app.store_via_save_story(_stored(POV, builds=own))
    assert htmlit_deck.save_builds_level(app.sid, level, expected_version=v1)["version"] == v1 + 1
    stored = htmlit_deck.load(app.sid)["story"]
    assert stored["deck"]["builds"] == own, "deck.builds stays the story's own"
    assert stored == _stored(POV, builds=own, builds_level=level)
    expected_built = {"medium": ["story"], "on": POV_ON_BUILT, "off": []}[level]
    for name in ("deck.html", htmlit_deck.SINGLE_FILE_NAME):
        r = app.get_file(name)
        assert r.status_code == 200, r.text
        assert _body(r.text) == f'<body data-builds-level="{level}">', name
        assert _built_topics(r.text) == expected_built, name
    assert app.slides().json()["htmlit"]["builds_level"] == level


def test_a_select_change_leaves_with_builds_lines_and_the_stored_deck_builds_on_a_turn(writer_env):
    """A turn whose answer needs correcting: the stored deck.builds and the reply's builds lines are what they are
    with no select at all; the select's level only shows in what is built."""
    revised = _with(dict(copy.deepcopy(STORED_POV), title="Revised title"), builds=BAD_PICK)
    control = writer_env.fresh()
    control.store(STORED_POV)
    plain = control.run(answers=[{"story": copy.deepcopy(revised)}], intent="edit")
    plain_saved = htmlit_deck.load(plain.session_id)["story"]

    run, text, saved = _revise_with(writer_env, _with(STORED_POV, builds_level="on"), revised)
    assert saved == _with(plain_saved, builds_level="on")
    assert saved["deck"]["builds"] == {"level": "medium", "topics": ["story", "one-decision"]}
    _, own_lines = htmlit_deck.with_builds(revised)
    assert own_lines and text.count("Builds: left out") == plain.replies[0].text.count("Builds: left out")
    assert "\n".join(own_lines) in text
    assert _body(_deck_of(saved)) == '<body data-builds-level="on">'


# ---------------------------------------------------------------------------
# S10: one line on a whole topic, where lines reach the deck
# ---------------------------------------------------------------------------
TWO = {"settled": "MK-SETTLED line.", "whole": "MK-WHOLE line."}


def _two_lines(topic: str, settled=TWO["settled"], whole=TWO["whole"]) -> dict:
    out = {}
    if settled is not None:
        out[f"{topic}/settled"] = settled
    if whole is not None:
        out[f"{topic}/whole"] = whole
    return out


@pytest.mark.parametrize("deck_keys, topic", [
    ({}, "one-decision"),                                   # Medium, not picked
    ({}, "title"),                                          # title, at every level
    ({"builds_level": "off"}, "story"),                     # the person's Off
    ({"builds": {"level": "off"}}, "story"),                # the story's own Off
    ({"builds_level": "on"}, "end"),                        # end, even under On
], ids=["medium-not-picked", "title", "person-off", "story-off", "end-under-on"])
def test_on_a_whole_topic_the_whole_line_is_the_one_line_in_the_deck_and_the_single_file(deck_keys, topic):
    mine = {**_two_lines(topic), "story/0": "MK build one.", "close/notes": "MK notes."}
    story = _stored(POV, **deck_keys, lines=mine)
    before = copy.deepcopy(story)
    deck = _deck_of(story)
    assert not _DATA_B.search(htmlit_deck.topic_sections(deck)[topic]), "the topic is whole as built"
    block = _lines_block(deck)
    assert block[f"{topic}/settled"] == block[f"{topic}/whole"] == TWO["whole"]
    assert {k: v for k, v in block.items() if not k.startswith(topic + "/")} == {
        k: v for k, v in mine.items() if not k.startswith(topic + "/")}, "every other line as stored"
    single = htmlit_deck.render(story, htmlit_deck.SINGLE_FILE_NAME)
    assert _section_say(single, topic) == (TWO["whole"], TWO["whole"])
    assert story == before, "the stored lines are never changed"


@pytest.mark.parametrize("whole", [None, "", "   \n "], ids=["absent", "empty", "blank"])
def test_on_a_whole_topic_the_settled_line_is_the_one_line_when_there_is_no_whole_line(whole):
    story = _stored(POV, lines=_two_lines("one-decision", whole=whole))
    deck = _deck_of(story)
    block = _lines_block(deck)
    assert block["one-decision/settled"] == block["one-decision/whole"] == TWO["settled"]
    single = htmlit_deck.render(story, htmlit_deck.SINGLE_FILE_NAME)
    assert _section_say(single, "one-decision") == (TWO["settled"], TWO["settled"])


def test_a_blank_settled_line_gives_way_to_the_whole_line():
    story = _stored(POV, lines=_two_lines("one-decision", settled="  "))
    block = _lines_block(_deck_of(story))
    assert block["one-decision/settled"] == block["one-decision/whole"] == TWO["whole"]


@pytest.mark.parametrize("deck_keys, topic", [
    ({}, "story"),                                          # Medium, picked
    ({"builds_level": "on"}, "one-decision"),               # the person's On
    ({"builds": {"level": "on"}}, "platform"),              # the story's own On
], ids=["medium-picked", "person-on", "story-on"])
def test_a_topic_with_builds_as_built_keeps_each_line_as_stored(deck_keys, topic):
    story = _stored(POV, **deck_keys, lines=_two_lines(topic))
    deck = _deck_of(story)
    assert _DATA_B.search(htmlit_deck.topic_sections(deck)[topic]), "the topic builds as built"
    block = _lines_block(deck)
    assert (block[f"{topic}/settled"], block[f"{topic}/whole"]) == (TWO["settled"], TWO["whole"])
    single = htmlit_deck.render(story, htmlit_deck.SINGLE_FILE_NAME)
    assert _section_say(single, topic) == (TWO["settled"], TWO["whole"])


def test_the_stored_lines_keep_both_keys_so_on_reads_each_again(app_client):
    app = app_client
    mine = _two_lines("one-decision")
    v1 = app.store_via_save_story(_stored(POV, lines=mine))
    medium = app.get_file("deck.html").text
    assert _lines_block(medium)["one-decision/settled"] == TWO["whole"]
    htmlit_deck.save_builds_level(app.sid, "on", expected_version=v1)
    stored = htmlit_deck.load(app.sid)["story"]
    assert stored["deck"]["lines"] == mine, "both keys stay as stored"
    on = app.get_file("deck.html").text
    assert {k: v for k, v in _lines_block(on).items()} == mine, "under On each reads its own again"


# ---------------------------------------------------------------------------
# S11: the reply line reads the turn's own level before 17a normalises it
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("builds", ["on", ["on"], {"level": "every"}, {"level": "ON"}, {"topics": ["story"]},
                                    {"level": None}],
                         ids=["string", "list", "other-text", "upper-case", "no-level", "null-level"])
def test_no_line_when_a_revise_names_no_valid_level_and_the_stored_level_is_not_medium(writer_env, builds):
    """17a turns the answer's bad level into Medium; that Medium differs from the stored On and from the person's Off,
    but the turn never asked for a level, so only 17a's own correction is said."""
    stored = _with(STORED_POV, builds_level="off", builds=_builds("on"))
    revised = _with(dict(copy.deepcopy(STORED_POV), title="Revised title"), builds=builds)
    run, text, saved = _revise_with(writer_env, stored, revised)
    assert run.model_calls == 1
    assert saved["deck"]["builds"]["level"] == "medium" and saved["deck"]["builds_level"] == "off"
    assert "Builds select" not in text
    assert text == _revise_reply(revised, stored, saved) + "\n\n" + LEVEL_NOTE


def test_no_line_when_a_paste_names_no_valid_level_and_the_stored_level_is_not_medium(writer_env):
    writer_env.store(_with(STORED_POV, builds_level="off", builds=_builds("on")))
    pasted = _with(POV, builds={"level": "every"})
    run = writer_env.run(
        answers=[], intent="build", user_request="```json\n" + json.dumps(pasted) + "\n```", deck_spec=None,
    )
    assert run.model_calls == 0
    [reply] = run.replies
    assert "Builds select" not in reply.text
    assert reply.text.endswith("\n\n" + LEVEL_NOTE)


def test_the_select_line_comes_after_17a_s_builds_lines(writer_env):
    stored = _with(STORED_POV, builds_level="off", builds=_builds("on"))
    revised = _with(dict(copy.deepcopy(STORED_POV), title="Revised title"), builds=BAD_PICK)
    run, text, saved = _revise_with(writer_env, stored, revised)
    _, own_lines = htmlit_deck.with_builds(revised)
    assert own_lines, "the pick needs correcting"
    assert text == (_revise_reply(revised, stored, saved) + "\n\n" + "\n".join(own_lines)
                    + "\n\n" + LINES["off"])
