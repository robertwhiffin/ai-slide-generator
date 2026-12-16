# ruff: noqa: F811 — fixtures are imported, then requested by name.
"""Task 16b: one Duplicate or Delete gesture is saved in one request (``save_hand_edits`` and
``PATCH /api/slides/htmlit/hand``), and the layout routes take the grown property set and copies' ids.

What is pinned here (task-16b-constraints.md rules 6, 15 and 16):

* ``htmlit_deck.save_hand_edits(session_id, *, layout, added, deleted, expected_version)`` applies ``added`` (through
  ``with_added``), then ``layout`` (``with_layout``), then ``deleted`` (``with_deleted``) in ONE story save: one version
  bump, one ``update_slide`` event per topic touched, no save point, all or nothing. Each list holds at most
  ``LAYOUTS_MAX`` = 20 items with unique ids (the same id may appear in two lists), and there is at least one item
  overall. Items are ``{id, styles}`` (layout) and ``{id, entry}`` (added, deleted). It answers ``{"layout": [{id,
  styles}], "added": [{id, entry}], "deleted": [{id, entry}], "version"}``, each value the stored one or ``None``. Same
  lock, version and refusal mapping as ``save_layouts``.
* Route ``PATCH /api/slides/htmlit/hand``, handler ``save_htmlit_hand``, body ``HtmlitHandRequest {session_id, layout:
  [HtmlitLayoutItem] = [], added: [{id (max 200), entry: object | null (required)}] = [], deleted: [{id (max 200),
  entry: object | null (required)}] = [], expected_version?}``, each list ``max_length=20``; mapping as
  ``save_htmlit_layouts`` (403, 409 not html-it, 423, 409 busy, 409 stale, 409 no story, 400 with the refusal's
  message, 422 for a body the model refuses).
* ``PATCH /htmlit/layout`` and ``/htmlit/layouts`` take the grown property set (stored canonical) and a copy's id while
  its ``deck.added`` entry exists.
* What one gesture saves is kept by ``keep_person_edits`` and shows in every served context (``deck.html``).

GAP RULINGS (test author; the constraints are silent):
  - A Delete of a copy sends ``layout: [{id, styles: null}]`` and ``added: [{id, entry: null}]`` (rule 12); applied
    added-first, the layout delete meets a copy already gone, and it must still pass (test_htmlit_hand_values.py pins
    the same for ``with_layout``).
  - A gesture whose every list is empty is a 400 (the refusal), not a 422; 21 items in a list is a 422 (the body's
    ``max_length``).
  - A refused item's 400 ``detail`` is the refusing function's own message (as the layout routes pass it on).

New symbols are read off ``htmlit_deck`` inside each test, so a missing one fails that test, not the module.
"""
from __future__ import annotations

import copy

import pytest

from src.api.services.session_manager import VersionConflictError, get_session_manager
from src.database.models.profile_contributor import PermissionLevel
from src.services import htmlit_deck
from tests.unit.test_generation_rollback import OWNER, env  # noqa: F401  (a fixture)
from tests.unit.test_htmlit_layout import (
    DEMO,
    MY_LINES,
    _events,
    _everything,
    _lock_is_free,
    _make_htmlit_kind_without_story,
    _patch as _patch_one,
    _refuse_editing_lock,
    _refuse_permission,
    _save_points,
    _story_rows,
    _with,
    app_client,  # noqa: F401  (a fixture)
)

URL = "/api/slides/htmlit/hand"
LAYOUTS_URL = "/api/slides/htmlit/layouts"
ROW = "intro/1.0.0.0.0.1"          # the goal card's first row (16a's nested-row stand-in)
ROW2 = "intro/1.0.0.0.0.2"
CARD = "big-picture/1.0.1"
STAKES = "big-picture/1.0.2"
COPY_ID = "intro/h1"
COPY = {"kind": "copy", "of": ROW, "tag": "div", "texts": {"0": "Cause in minutes", "1": "Data and documents together"},
        "hidden": []}   # hidden: required since the I-1 amendment (rule 3)
# a copy of the goal card made while its row 2 (intro/1.0.0.0.0.2) was deleted: that row's path is hidden
HIDDEN_COPY = {"kind": "copy", "of": "intro/1.0.0.0.0", "tag": "div", "texts": {"0": "Cause in minutes"},
               "hidden": ["2"]}
COPY_LAYOUT = {"position": "absolute", "left": "37px", "top": "59px", "width": "420px", "height": "48px"}


@pytest.fixture(autouse=True)
def _fresh_cache():
    htmlit_deck.clear_build_cache()
    yield
    htmlit_deck.clear_build_cache()


def _save():
    fn = getattr(htmlit_deck, "save_hand_edits", None)
    if fn is None:
        pytest.fail("htmlit_deck.save_hand_edits is not written yet")
    return fn


def _fn(name: str):
    fn = getattr(htmlit_deck, name, None)
    if fn is None:
        pytest.fail(f"htmlit_deck.{name} is not written yet")
    return fn


def _hand(layout=(), added=(), deleted=()) -> dict:
    return {"layout": [{"id": i, "styles": copy.deepcopy(s)} for i, s in layout],
            "added": [{"id": i, "entry": copy.deepcopy(e)} for i, e in added],
            "deleted": [{"id": i, "entry": copy.deepcopy(e)} for i, e in deleted]}


def _one_event_on(app, actor_sid, topic):
    return [{
        "operation": "update_slide", "object_type": "deck", "object_id": topic,
        "actor_session_id": app.env.pk(actor_sid), "root_session_id": app.env.pk(app.sid),
        "graph_release_id": app.env.session_row(actor_sid)["graph_release_id"],
    }]


def _patch(app, body, sid=None, url=URL):
    return app.client.patch(url, json={"session_id": sid or app.sid, **body})


def _with_copy(story=DEMO, **more):
    return _with(story, added={COPY_ID: COPY}, layout={COPY_ID: COPY_LAYOUT}, **more)


# --- save_hand_edits ------------------------------------------------------------------------------------------------


def test_a_copy_with_a_hidden_list_is_saved_and_answered_as_given(app_client):
    """I-1 amendment (rule 3): Duplicate of a card whose row was deleted posts the row's path in ``hidden``; the server
    keeps it as given, beside the delete it came from."""
    app = app_client
    v1 = app.store_via_save_story(_with(DEMO, lines=MY_LINES, deleted={ROW2: {"tag": "div"}}))
    out = _save()(app.sid, **_hand(layout=[(COPY_ID, COPY_LAYOUT)], added=[(COPY_ID, HIDDEN_COPY)]), expected_version=v1)
    assert out["added"] == [{"id": COPY_ID, "entry": HIDDEN_COPY}] and out["version"] == v1 + 1
    story = htmlit_deck.load(app.sid)["story"]
    assert _fn("added")(story) == {COPY_ID: HIDDEN_COPY}
    assert _fn("deleted")(story) == {ROW2: {"tag": "div"}}
    # showing the source's row again (its delete removed) leaves the copy's hidden list as it was
    out2 = _save()(app.sid, **_hand(deleted=[(ROW2, None)]), expected_version=v1 + 1)
    story = htmlit_deck.load(app.sid)["story"]
    assert out2["version"] == v1 + 2 and _fn("deleted")(story) == {}
    assert _fn("added")(story) == {COPY_ID: HIDDEN_COPY}


def test_the_route_saves_a_copy_with_a_hidden_list(app_client):
    app = app_client
    v1 = app.store_via_save_story(_with(DEMO, lines=MY_LINES, deleted={ROW2: {"tag": "div"}}))
    r = _patch(app, {**_hand(layout=[(COPY_ID, COPY_LAYOUT)], added=[(COPY_ID, HIDDEN_COPY)]), "expected_version": v1})
    assert r.status_code == 200, r.text
    assert r.json()["added"] == [{"id": COPY_ID, "entry": HIDDEN_COPY}]
    assert _fn("added")(htmlit_deck.load(app.sid)["story"]) == {COPY_ID: HIDDEN_COPY}


def test_a_duplicate_is_one_save_one_version_one_event_and_answers_the_stored_values(app_client):
    app = app_client
    stored = _with(DEMO, lines=MY_LINES)
    v1 = app.store_via_save_story(stored)
    deck0, events0, points0 = app.env.deck_row(app.sid), _events(app), _save_points(app)
    sent_layout = {**COPY_LAYOUT, "left": "37.4px", "background-color": "RGB(255, 54, 33)"}
    out = _save()(app.sid, **_hand(layout=[(COPY_ID, sent_layout)], added=[(COPY_ID, COPY)]), expected_version=v1)
    stored_layout = {**COPY_LAYOUT, "background-color": "#ff3621"}
    assert out == {"layout": [{"id": COPY_ID, "styles": stored_layout}], "added": [{"id": COPY_ID, "entry": COPY}],
                   "deleted": [], "version": v1 + 1}, "the stored, canonical values, and one version bump"
    loaded = htmlit_deck.load(app.sid)
    assert loaded["version"] == v1 + 1
    assert loaded["story"] == _with(stored, added={COPY_ID: COPY}, layout={COPY_ID: stored_layout})
    assert _events(app)[len(events0):] == _one_event_on(app, app.sid, "intro")
    assert _save_points(app) == points0
    assert app.env.deck_row(app.sid) == deck0
    assert [v for _, v, _ in _story_rows(app)] == [v1 + 1], "one story row, written once"


def test_a_delete_of_built_elements_stores_each_entry(app_client):
    app = app_client
    v1 = app.store_via_save_story(DEMO)
    out = _save()(app.sid, **_hand(deleted=[(ROW, {"tag": "div"}), (ROW2, {"tag": "div"})]), expected_version=v1)
    assert out == {"layout": [], "added": [], "deleted": [{"id": ROW, "entry": {"tag": "div"}},
                                                          {"id": ROW2, "entry": {"tag": "div"}}], "version": v1 + 1}
    assert htmlit_deck.load(app.sid)["story"] == _with(DEMO, deleted={ROW: {"tag": "div"}, ROW2: {"tag": "div"}})


def test_a_delete_of_a_copy_removes_its_added_and_layout_entries(app_client):
    app = app_client
    v1 = app.store_via_save_story(_with_copy(lines=MY_LINES))
    out = _save()(app.sid, **_hand(layout=[(COPY_ID, None)], added=[(COPY_ID, None)]), expected_version=v1)
    assert out == {"layout": [{"id": COPY_ID, "styles": None}], "added": [{"id": COPY_ID, "entry": None}],
                   "deleted": [], "version": v1 + 1}
    story = htmlit_deck.load(app.sid)["story"]
    assert story == _with(DEMO, lines=MY_LINES)
    assert "added" not in story["deck"] and "layout" not in story["deck"]


def test_putting_a_deleted_element_back_is_a_none_entry(app_client):
    app = app_client
    v1 = app.store_via_save_story(_with(DEMO, deleted={ROW: {"tag": "div"}}))
    out = _save()(app.sid, **_hand(deleted=[(ROW, None)]), expected_version=v1)
    assert out["deleted"] == [{"id": ROW, "entry": None}]
    assert htmlit_deck.load(app.sid)["story"] == DEMO


def test_added_is_applied_before_layout_so_a_copy_and_its_place_save_together(app_client):
    """The layout item names a copy that only exists once its added item is applied (rule 15's order)."""
    app = app_client
    v1 = app.store_via_save_story(DEMO)
    second = {**COPY, "of": ROW2}
    out = _save()(app.sid, **_hand(layout=[("intro/h2", COPY_LAYOUT), (COPY_ID, COPY_LAYOUT)],
                                   added=[(COPY_ID, COPY), ("intro/h2", second)]), expected_version=v1)
    assert out["version"] == v1 + 1
    story = htmlit_deck.load(app.sid)["story"]
    assert _fn("added")(story) == {COPY_ID: COPY, "intro/h2": second}
    assert htmlit_deck.layouts(story) == {COPY_ID: COPY_LAYOUT, "intro/h2": COPY_LAYOUT}


def test_a_gesture_over_two_topics_records_events_on_exactly_those_topics(app_client):
    app = app_client
    v1 = app.store_via_save_story(_with_copy())
    events0 = _events(app)
    _save()(app.sid, **_hand(layout=[(COPY_ID, None)], added=[(COPY_ID, None)],
                             deleted=[(CARD, {"tag": "div"}), (STAKES, {"tag": "div"})]), expected_version=v1)
    new = _events(app)[len(events0):]
    assert new and {e["operation"] for e in new} == {"update_slide"}
    assert sorted(e["object_id"] for e in new) == ["big-picture", "intro"], "one event per topic touched"


def test_twenty_items_in_each_list_are_accepted(app_client):
    app = app_client
    v1 = app.store_via_save_story(DEMO)
    ids = [f"intro/h{i + 1}" for i in range(20)]
    hand = _hand(layout=[(i, COPY_LAYOUT) for i in ids], added=[(i, COPY) for i in ids],
                 deleted=[(f"big-picture/1.0.{i}", {"tag": "div"}) for i in range(20)])
    out = _save()(app.sid, **hand, expected_version=v1)
    assert out["version"] == v1 + 1
    assert [it["id"] for it in out["added"]] == ids and len(out["layout"]) == 20 and len(out["deleted"]) == 20


def test_no_expected_version_saves(app_client):
    app = app_client
    v1 = app.store_via_save_story(DEMO)
    assert _save()(app.sid, **_hand(deleted=[(ROW, {"tag": "div"})]), expected_version=None)["version"] == v1 + 1


def test_a_stale_version_raises_and_writes_nothing(app_client):
    app = app_client
    v1 = app.store_via_save_story(DEMO)
    before = _everything(app)
    for stale in (v1 - 1, v1 + 1):
        with pytest.raises(VersionConflictError):
            _save()(app.sid, **_hand(deleted=[(ROW, {"tag": "div"})]), expected_version=stale)
    assert _everything(app) == before


_GOOD_ADD = (COPY_ID, COPY)
_GOOD_LAYOUT = (COPY_ID, COPY_LAYOUT)
_GOOD_DELETE = (ROW2, {"tag": "div"})
# (label, hand): each refused as a whole. Good items come first in every list so an apply that stops at the bad item
# would leave the good ones written.
REFUSED = [
    ("nothing", _hand()),
    ("21-added", _hand(added=[(f"intro/h{i + 1}", COPY) for i in range(21)])),
    ("21-layout", _hand(added=[_GOOD_ADD], layout=[(ROW, {"left": f"{i}px"}) for i in range(1)]
                        + [(f"intro/1.{i}", {"left": "1px"}) for i in range(20)])),
    ("21-deleted", _hand(deleted=[(f"big-picture/1.0.{i}", {"tag": "div"}) for i in range(21)])),
    ("duplicate-added-id", _hand(added=[_GOOD_ADD, (COPY_ID, {**COPY, "of": ROW2})])),
    ("duplicate-layout-id", _hand(added=[_GOOD_ADD], layout=[_GOOD_LAYOUT, (COPY_ID, None)])),
    ("duplicate-deleted-id", _hand(deleted=[_GOOD_DELETE, (ROW2, None)])),
    ("bad-added-entry", _hand(layout=[(ROW, {"left": "1px"})], added=[_GOOD_ADD, ("intro/h2", {**COPY, "kind": "box"})])),
    ("added-of-another-topic", _hand(added=[_GOOD_ADD, ("intro/h2", {**COPY, "of": CARD})])),
    ("added-bad-id", _hand(added=[_GOOD_ADD, ("intro/h0", COPY)])),
    ("added-unknown-topic", _hand(added=[_GOOD_ADD, ("nope/h1", {**COPY, "of": "nope/0"})])),
    ("layout-bad-value", _hand(added=[_GOOD_ADD], layout=[_GOOD_LAYOUT, (ROW, {"background-color": "red"})])),
    ("layout-derived-property", _hand(added=[_GOOD_ADD], layout=[_GOOD_LAYOUT, (ROW, {"isolation": "isolate"})])),
    ("layout-on-a-copy-that-does-not-exist", _hand(added=[_GOOD_ADD], layout=[_GOOD_LAYOUT, ("intro/h2", COPY_LAYOUT)])),
    ("deleted-bad-entry", _hand(added=[_GOOD_ADD], deleted=[_GOOD_DELETE, (ROW, {"tag": "DIV"})])),
    ("deleted-a-copy-id", _hand(added=[_GOOD_ADD], deleted=[_GOOD_DELETE, (COPY_ID, {"tag": "div"})])),
    ("deleted-unknown-topic", _hand(deleted=[_GOOD_DELETE, ("nope/0", {"tag": "div"})])),
    # I-1 amendment (rule 3): a copy entry's hidden list
    ("added-hidden-missing", _hand(added=[_GOOD_ADD, ("intro/h2", {k: v for k, v in COPY.items() if k != "hidden"})])),
    ("added-hidden-not-a-list", _hand(added=[_GOOD_ADD, ("intro/h2", {**COPY, "hidden": "2"})])),
    ("added-hidden-the-root", _hand(added=[_GOOD_ADD, ("intro/h2", {**COPY, "hidden": [""]})])),
    ("added-hidden-bad-path", _hand(added=[_GOOD_ADD, ("intro/h2", {**COPY, "hidden": ["0."]})])),
    ("added-hidden-duplicate", _hand(added=[_GOOD_ADD, ("intro/h2", {**COPY, "hidden": ["2", "2"]})])),
    ("added-hidden-201", _hand(added=[_GOOD_ADD, ("intro/h2", {**COPY, "hidden": [f"300.{i}" for i in range(201)]})])),
    ("added-hidden-not-a-string", _hand(added=[_GOOD_ADD, ("intro/h2", {**COPY, "hidden": [2]})])),
]


@pytest.mark.parametrize("label, hand", REFUSED, ids=[c[0] for c in REFUSED])
def test_any_bad_item_refuses_the_whole_gesture_and_writes_nothing(app_client, label, hand):
    app = app_client
    v1 = app.store_via_save_story(_with(DEMO, lines=MY_LINES, layout={STAKES: {"height": "300px"}}))
    before = _everything(app)
    with pytest.raises(ValueError) as info:
        _save()(app.sid, **copy.deepcopy(hand), expected_version=v1)
    assert str(info.value).strip(), "a plain message"
    assert _everything(app) == before


@pytest.mark.parametrize("field, value", [
    ("layout", None), ("layout", {"id": ROW, "styles": None}), ("added", "intro/h1"), ("deleted", {ROW: {"tag": "div"}}),
    ("layout", [{"id": ROW}]), ("layout", [{"styles": {"left": "1px"}}]), ("layout", [ROW]),
    ("added", [{"id": COPY_ID}]), ("added", [{"id": COPY_ID, "entry": COPY, "styles": None}]),
    ("deleted", [{"entry": {"tag": "div"}}]), ("deleted", [{"id": 7, "entry": {"tag": "div"}}]),
])
def test_a_list_or_an_item_of_the_wrong_shape_is_refused(app_client, field, value):
    app = app_client
    v1 = app.store_via_save_story(DEMO)
    before = _everything(app)
    hand = _hand(deleted=[_GOOD_DELETE]) if field != "deleted" else _hand(added=[_GOOD_ADD])
    hand[field] = value
    with pytest.raises(ValueError):
        _save()(app.sid, **hand, expected_version=v1)
    assert _everything(app) == before


def test_a_bad_item_s_refusal_carries_the_refusing_function_s_message(app_client):
    app = app_client
    v1 = app.store_via_save_story(DEMO)
    with pytest.raises(ValueError) as own:
        htmlit_deck.with_layout(copy.deepcopy(DEMO), ROW, {"background-color": "red"})
    with pytest.raises(ValueError) as info:
        _save()(app.sid, **_hand(layout=[(ROW, {"background-color": "red"})]), expected_version=v1)
    assert str(info.value) == str(own.value)


def test_a_gesture_the_story_check_refuses_raises_and_writes_nothing(app_client, monkeypatch):
    app = app_client
    v1 = app.store_via_save_story(DEMO)
    before = _everything(app)
    monkeypatch.setattr(htmlit_deck, "check_story", lambda story: htmlit_deck.StoryCheck(errors=["refused"], gaps=[]))
    with pytest.raises(ValueError):
        _save()(app.sid, **_hand(deleted=[_GOOD_DELETE]), expected_version=v1)
    assert _everything(app) == before


def test_a_session_with_no_story_raises_not_built(app_client):
    app = app_client
    with pytest.raises(htmlit_deck.HtmlitStoryNotBuiltError):
        _save()(app.sid, **_hand(deleted=[_GOOD_DELETE]), expected_version=None)
    v1 = app.store(DEMO)  # the story row alone, no deck row
    before = _everything(app)
    with pytest.raises(htmlit_deck.HtmlitStoryNotBuiltError):
        _save()(app.sid, **_hand(deleted=[_GOOD_DELETE]), expected_version=v1)
    assert _everything(app) == before


def test_a_contributor_s_gesture_writes_the_owner_s_row_and_is_attributed_to_the_contributor(app_client):
    app = app_client
    v1 = app.store_via_save_story(DEMO)
    contrib = app.env.contributor(app.sid)
    events0 = _events(app)
    out = _save()(contrib, **_hand(layout=[_GOOD_LAYOUT], added=[_GOOD_ADD]), expected_version=v1)
    assert out["version"] == v1 + 1
    rows = _story_rows(app)
    assert [(sid, version) for sid, version, _ in rows] == [(app.env.pk(app.sid), v1 + 1)]
    assert app.env.deck_row(contrib) is None
    assert _events(app)[len(events0):] == _one_event_on(app, contrib, "intro")


def test_a_saved_gesture_survives_a_model_story_and_shows_in_the_served_deck(app_client):
    app = app_client
    v1 = app.store_via_save_story(_with(DEMO, lines=MY_LINES))
    _save()(app.sid, **_hand(layout=[_GOOD_LAYOUT], added=[_GOOD_ADD], deleted=[_GOOD_DELETE]), expected_version=v1)
    stored = htmlit_deck.load(app.sid)["story"]
    answer = dict(copy.deepcopy(DEMO), title="A revised title")
    kept = htmlit_deck.keep_person_edits(answer, stored, pasted=False)
    assert _fn("added")(kept) == {COPY_ID: COPY} and _fn("deleted")(kept) == {ROW2: {"tag": "div"}}
    assert htmlit_deck.layouts(kept) == {COPY_ID: COPY_LAYOUT}
    served = app.get_file("deck.html")
    assert served.status_code == 200
    assert 'id="tellr-added"' in served.text and 'id="tellr-deleted"' in served.text and COPY_ID in served.text


# --- PATCH /api/slides/htmlit/hand ------------------------------------------------------------------------------------


def test_the_route_is_save_htmlit_hand_on_patch_htmlit_hand_and_the_layout_routes_stay():
    from src.api.routes import slides

    def routes(suffix):
        return [(sorted(r.methods), r.endpoint.__name__) for r in slides.router.routes
                if getattr(r, "path", "").endswith(suffix)]

    assert routes("/htmlit/hand") == [(["PATCH"], "save_htmlit_hand")]
    assert routes("/htmlit/layout") == [(["PATCH"], "save_htmlit_layout")]
    assert routes("/htmlit/layouts") == [(["PATCH"], "save_htmlit_layouts")]


def test_the_route_saves_a_duplicate_and_answers_the_stored_values(app_client):
    app = app_client
    v1 = app.store_via_save_story(_with(DEMO, lines=MY_LINES))
    events0, points0 = _events(app), _save_points(app)
    r = _patch(app, {**_hand(layout=[(COPY_ID, {**COPY_LAYOUT, "top": "58.6px"})], added=[_GOOD_ADD]),
                     "expected_version": v1})
    assert r.status_code == 200, r.text
    assert r.json() == {"layout": [{"id": COPY_ID, "styles": COPY_LAYOUT}], "added": [{"id": COPY_ID, "entry": COPY}],
                        "deleted": [], "version": v1 + 1}
    assert app.permission_calls[-1] == (app.sid, PermissionLevel.CAN_EDIT)
    assert htmlit_deck.load(app.sid)["story"] == _with(DEMO, lines=MY_LINES, added={COPY_ID: COPY},
                                                       layout={COPY_ID: COPY_LAYOUT})
    assert _events(app)[len(events0):] == _one_event_on(app, app.sid, "intro")
    assert _save_points(app) == points0
    assert _lock_is_free(app.sid)


def test_the_route_takes_a_body_with_only_one_list_the_others_default_to_empty(app_client):
    app = app_client
    v1 = app.store_via_save_story(DEMO)
    r = _patch(app, {"deleted": [{"id": ROW, "entry": {"tag": "div"}}], "expected_version": v1})
    assert r.status_code == 200, r.text
    assert r.json() == {"layout": [], "added": [], "deleted": [{"id": ROW, "entry": {"tag": "div"}}], "version": v1 + 1}


def test_the_route_saves_a_delete_of_a_copy(app_client):
    app = app_client
    v1 = app.store_via_save_story(_with_copy())
    r = _patch(app, {**_hand(layout=[(COPY_ID, None)], added=[(COPY_ID, None)]), "expected_version": v1})
    assert r.status_code == 200, r.text
    assert htmlit_deck.load(app.sid)["story"] == DEMO


def _one():
    return _hand(deleted=[_GOOD_DELETE])


def test_the_route_without_edit_permission_is_a_403_before_anything_else(app_client, monkeypatch):
    app = app_client
    v1 = app.store_via_save_story(DEMO)
    before = _everything(app)
    _refuse_permission(monkeypatch)
    _refuse_editing_lock(monkeypatch)
    assert _patch(app, {**_one(), "expected_version": v1}).status_code == 403
    other = app.env.new_session(created_by=OWNER, title="MK-SLIDES")
    assert _patch(app, _one(), sid=other).status_code == 403
    assert _everything(app) == before


def test_the_route_on_a_slides_deck_is_a_409_before_the_editing_lock(app_client, monkeypatch):
    app = app_client
    assert htmlit_deck.session_kind(app.sid) == "slides"
    events0 = _events(app)
    _refuse_editing_lock(monkeypatch)
    r = _patch(app, _one())
    assert r.status_code == 409, r.text
    assert htmlit_deck.load(app.sid) is None and app.env.deck_row(app.sid) is None
    assert _events(app) == events0


def test_the_route_without_the_editing_lock_is_a_423_before_the_session_lock(app_client, monkeypatch):
    app = app_client
    v1 = app.store_via_save_story(DEMO)
    before = _everything(app)
    _refuse_editing_lock(monkeypatch)
    manager = get_session_manager()
    assert manager.acquire_session_lock(app.sid) is True
    try:
        r = _patch(app, {**_one(), "expected_version": v1})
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
        r = _patch(app, {**_one(), "expected_version": v1})
        assert r.status_code == 409, r.text
        assert manager.acquire_session_lock(app.sid) is False, "the route never released a lock it did not take"
    finally:
        manager.release_session_lock(app.sid)
    assert _everything(app) == before


def test_the_route_with_a_stale_version_is_a_409_and_writes_nothing(app_client):
    app = app_client
    v1 = app.store_via_save_story(DEMO)
    before = _everything(app)
    r = _patch(app, {**_one(), "expected_version": v1 - 1})
    assert r.status_code == 409, r.text
    assert _everything(app) == before
    assert _lock_is_free(app.sid)


def test_the_route_on_an_html_it_deck_with_no_story_is_a_409(app_client):
    app = app_client
    _make_htmlit_kind_without_story(app)
    r = _patch(app, _one())
    assert r.status_code == 409, r.text
    assert r.json()["detail"] == "This deck has no html-it story yet."
    assert _lock_is_free(app.sid)


_ROUTE_REFUSED = [c for c in REFUSED if c[0] in (
    "nothing", "duplicate-added-id", "duplicate-deleted-id", "bad-added-entry", "added-of-another-topic",
    "added-bad-id", "layout-bad-value", "layout-derived-property", "layout-on-a-copy-that-does-not-exist",
    "deleted-bad-entry", "deleted-a-copy-id", "deleted-unknown-topic", "added-hidden-missing", "added-hidden-not-a-list",
    "added-hidden-the-root", "added-hidden-bad-path", "added-hidden-duplicate", "added-hidden-201",
    "added-hidden-not-a-string")]


@pytest.mark.parametrize("label, hand", _ROUTE_REFUSED, ids=[c[0] for c in _ROUTE_REFUSED])
def test_the_route_answers_a_refusal_with_a_400_and_writes_nothing(app_client, label, hand):
    app = app_client
    v1 = app.store_via_save_story(_with(DEMO, lines=MY_LINES, layout={STAKES: {"height": "300px"}}))
    before = _everything(app)
    r = _patch(app, {**copy.deepcopy(hand), "expected_version": v1})
    assert r.status_code == 400, r.text
    assert isinstance(r.json()["detail"], str) and r.json()["detail"].strip()
    assert _everything(app) == before
    assert _lock_is_free(app.sid), "the lock is released after a refusal"


def test_the_route_s_400_carries_the_refusal_s_message(app_client):
    app = app_client
    v1 = app.store_via_save_story(DEMO)
    with pytest.raises(ValueError) as own:
        htmlit_deck.with_layout(copy.deepcopy(DEMO), ROW, {"background-color": "red"})
    r = _patch(app, {**_hand(layout=[(ROW, {"background-color": "red"})]), "expected_version": v1})
    assert r.status_code == 400, r.text
    assert r.json()["detail"] == str(own.value)


@pytest.mark.parametrize("body", [
    {"layout": None},
    {"added": None},
    {"deleted": {"id": ROW, "entry": None}},
    {"added": [{"id": COPY_ID}]},
    {"deleted": [{"id": ROW}]},
    {"added": [{"entry": COPY}]},
    {"added": [{"id": "a" * 201, "entry": COPY}]},
    {"deleted": [{"id": "a" * 201, "entry": {"tag": "div"}}]},
    {"added": [{"id": 5, "entry": COPY}]},
    {"added": [{"id": COPY_ID, "entry": "copy"}]},
    {"deleted": [{"id": ROW, "entry": ["div"]}]},
    {"layout": [{"id": ROW, "styles": {"left": 1}}]},
    {"layout": [{"id": ROW}]},
    {"added": [{"id": f"intro/h{i + 1}", "entry": COPY} for i in range(21)]},
    {"deleted": [{"id": f"big-picture/1.0.{i}", "entry": {"tag": "div"}} for i in range(21)]},
    {"layout": [{"id": f"intro/1.{i}", "styles": {"left": "1px"}} for i in range(21)]},
], ids=["layout-null", "added-null", "deleted-object", "added-no-entry", "deleted-no-entry", "added-no-id", "added-id-201",
        "deleted-id-201", "added-id-int", "added-entry-str", "deleted-entry-list", "layout-value-int", "layout-no-styles",
        "added-21", "deleted-21", "layout-21"])
def test_a_missing_or_mistyped_field_is_a_422_and_writes_nothing(app_client, body):
    app = app_client
    v1 = app.store_via_save_story(DEMO)
    before = _everything(app)
    r = _patch(app, {**body, "expected_version": v1})
    assert r.status_code == 422, r.text
    assert _everything(app) == before


def test_an_id_of_exactly_200_characters_reaches_the_refusal_not_the_body_check(app_client):
    app = app_client
    v1 = app.store_via_save_story(DEMO)
    before = _everything(app)
    r = _patch(app, {"deleted": [{"id": "a" * 200, "entry": {"tag": "div"}}], "expected_version": v1})
    assert r.status_code == 400, r.text
    assert _everything(app) == before


# --- the layout routes: the grown set and copies' ids -----------------------------------------------------------------


def test_the_single_layout_route_takes_the_grown_set_and_stores_it_canonical(app_client):
    app = app_client
    v1 = app.store_via_save_story(DEMO)
    r = _patch_one(app, {"id": ROW, "styles": {"background-color": "RGB(255, 54, 33)", "border-color": "#1B3139",
                                               "border-width": "1px", "border-style": "solid", "position": "relative",
                                               "z-index": "1"}, "expected_version": v1})
    assert r.status_code == 200, r.text
    want = {"background-color": "#ff3621", "border-color": "#1b3139", "border-width": "1px", "border-style": "solid",
            "position": "relative", "z-index": "1"}
    assert r.json() == {"id": ROW, "styles": want, "version": v1 + 1}
    assert htmlit_deck.layouts(htmlit_deck.load(app.sid)["story"]) == {ROW: want}


def test_the_batch_layout_route_takes_the_grown_set(app_client):
    app = app_client
    v1 = app.store_via_save_story(DEMO)
    r = _patch(app, {"items": [{"id": ROW, "styles": {"z-index": "-1", "position": "relative"}},
                               {"id": ROW2, "styles": {"background-color": "transparent"}}], "expected_version": v1},
               url=LAYOUTS_URL)
    assert r.status_code == 200, r.text
    assert htmlit_deck.layouts(htmlit_deck.load(app.sid)["story"]) == {
        ROW: {"z-index": "-1", "position": "relative"}, ROW2: {"background-color": "transparent"}}


def test_the_layout_routes_take_a_copy_s_id_while_its_copy_exists_and_refuse_it_otherwise(app_client):
    app = app_client
    v1 = app.store_via_save_story(_with_copy())
    moved = {**COPY_LAYOUT, "left": "60px"}
    r = _patch_one(app, {"id": COPY_ID, "styles": moved, "expected_version": v1})
    assert r.status_code == 200, r.text
    assert r.json() == {"id": COPY_ID, "styles": moved, "version": v1 + 1}
    r = _patch(app, {"items": [{"id": COPY_ID, "styles": {**moved, "background-color": "#ff3621"}},
                               {"id": ROW, "styles": {"left": "1px"}}], "expected_version": v1 + 1}, url=LAYOUTS_URL)
    assert r.status_code == 200, r.text
    before = _everything(app)
    r = _patch_one(app, {"id": "intro/h2", "styles": COPY_LAYOUT, "expected_version": v1 + 2})
    assert r.status_code == 400, r.text
    r = _patch(app, {"items": [{"id": ROW, "styles": {"left": "2px"}}, {"id": "intro/h2", "styles": COPY_LAYOUT}],
                     "expected_version": v1 + 2}, url=LAYOUTS_URL)
    assert r.status_code == 400, r.text
    assert _everything(app) == before


def test_the_layout_routes_still_refuse_the_derived_properties(app_client):
    app = app_client
    v1 = app.store_via_save_story(DEMO)
    before = _everything(app)
    for styles in ({"isolation": "isolate"}, {"margin-right": "1px"}, {"flex": "none"}, {"max-width": "none"}):
        r = _patch_one(app, {"id": ROW, "styles": styles, "expected_version": v1})
        assert r.status_code == 400, (styles, r.text)
    assert _everything(app) == before
