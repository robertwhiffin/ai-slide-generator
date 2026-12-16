# ruff: noqa: F811 — fixtures are imported, then requested by name.
"""Task 16a: a hand layout gesture that changes 2 to 20 elements is saved in one request (``save_layouts`` and
``PATCH /api/slides/htmlit/layouts``), and what it stores is Task 9's ``deck.layout`` shape, kept and shown everywhere.

What is pinned here (task-16a-constraints.md rules 15, 16 and 17):

* ``htmlit_deck.save_layouts(session_id, items, *, expected_version)`` answers ``{"items": [{"id", "styles"}, ...],
  "version"}`` (the items in the order given, each ``styles`` the stored entry or ``None``). It applies ``with_layout``
  for every item and saves the story ONCE: the version goes up by one, the deck row and save points are untouched.
  ``items`` is a list of 1 to 20 ``{id, styles}`` with unique ids; any invalid item (a bad id, a bad value, a topic the
  deck lacks, a duplicate id, too many, none, an item that is not ``{id, styles}``) refuses the whole request with
  ``ValueError`` and nothing changed. A stale ``expected_version`` is ``VersionConflictError``, a session with no story
  ``HtmlitStoryNotBuiltError``, a story the checks refuse ``ValueError``, all with nothing written. A contributor writes
  the owner's row.
* The route ``PATCH /api/slides/htmlit/layouts`` (handler ``save_htmlit_layouts``), body ``{session_id, items: [{id
  (max 200), styles: object of strings | null, required}], expected_version?}``, maps as ``save_htmlit_layout``: 403
  (CAN_EDIT), 409 (not an html-it deck), 423 (the editing lock), 409 (busy), 409 (stale), 409 (no story), 400 (a
  refusal), 422 (a body the model refuses). The single-item route stays as it is.
* A batch-saved layout is the same stored shape, so ``keep_person_edits`` keeps it over a model's story, and the deck,
  a topic preview, the single file and every export document carry it.

GAP RULINGS (test author; the constraints are silent):
  - Events: a batch on one topic records exactly one ``update_slide`` event on that topic (Task 9's one event per
    save); a batch over two topics records events whose objects are exactly those topics.
  - A refused item's 400 ``detail`` is ``with_layout``'s own message for that item (as ``save_htmlit_layout`` passes
    it on); the count, duplicate and shape refusals only need a non-empty message.
  - An empty list or 21 items through the route: a 400 or a 422, nothing written (the body model may bound the list).

New symbols are read off ``htmlit_deck`` inside each test, so a missing one fails that test, not the module.
"""
from __future__ import annotations

import copy
import json

import pytest

from src.api.services.session_manager import VersionConflictError, get_session_manager
from src.database.models.profile_contributor import PermissionLevel
from src.services import htmlit_deck
from tests.unit.test_generation_rollback import OWNER, env  # noqa: F401  (a fixture)
from tests.unit.test_htmlit_layout import (
    DEMO,
    MY_LINES,
    MY_TEXT,
    _block_map,
    _events,
    _everything,
    _lock_is_free,
    _make_htmlit_kind_without_story,
    _patch as _patch_one,
    _refuse_editing_lock,
    _refuse_permission,
    _save_points,
    _set_deck_row,
    _story_rows,
    _with,
    _without_deck,
    app_client,  # noqa: F401  (a fixture)
)

URL = "/api/slides/htmlit/layouts"
CARD = "big-picture/1.0.1"           # the big picture's signal card
FIRST = "big-picture/1.0.0"          # the big picture's first card
STAKES = "big-picture/1.0.2"         # the big picture's third card
ROW = "intro/1.0.0.0.0.2"            # "Act sooner", a row inside the intro's "The goal" card
ROW3 = "intro/1.0.0.0.0.3"           # "Data protected", the next row


@pytest.fixture(autouse=True)
def _fresh_cache():
    htmlit_deck.clear_build_cache()
    yield
    htmlit_deck.clear_build_cache()


def _save_layouts():
    fn = getattr(htmlit_deck, "save_layouts", None)
    if fn is None:
        pytest.fail("htmlit_deck.save_layouts is not written yet")
    return fn


def _items(*pairs) -> list:
    return [{"id": i, "styles": copy.deepcopy(s)} for i, s in pairs]


def _one_event_on(app, actor_sid, topic):
    return [{
        "operation": "update_slide", "object_type": "deck", "object_id": topic,
        "actor_session_id": app.env.pk(actor_sid), "root_session_id": app.env.pk(app.sid),
        "graph_release_id": app.env.session_row(actor_sid)["graph_release_id"],
    }]


def _patch(app, body, sid=None):
    return app.client.patch(URL, json={"session_id": sid or app.sid, **body})


# --- save_layouts ---------------------------------------------------------------------------------------------------


def test_save_layouts_stores_every_item_in_one_save_one_version_and_one_event(app_client):
    app = app_client
    stored = _with(DEMO, lines=MY_LINES, text=MY_TEXT)
    v1 = app.store_via_save_story(stored)
    _set_deck_row(app, title="MK-DECK-ROW-TITLE", slide_count=99, deck_json=json.dumps({"keep": True}))
    deck0, events0, points0 = app.env.deck_row(app.sid), _events(app), _save_points(app)
    a = {"translate": "40px -20px"}
    b = {"translate": "40px -20px", "height": "300px"}
    c = {"translate": "-3px 12px", "width": "240px"}

    out = _save_layouts()(app.sid, _items((FIRST, a), (STAKES, b), (CARD, c)), expected_version=v1)

    assert out == {"items": [{"id": FIRST, "styles": a}, {"id": STAKES, "styles": b}, {"id": CARD, "styles": c}],
                   "version": v1 + 1}, "one version bump for the whole batch"
    loaded = htmlit_deck.load(app.sid)
    assert loaded["version"] == v1 + 1
    assert loaded["story"] == _with(stored, layout={FIRST: a, STAKES: b, CARD: c})
    assert _events(app)[len(events0):] == _one_event_on(app, app.sid, "big-picture"), "one event for one topic"
    assert _save_points(app) == points0, "a layout makes no save point"
    assert app.env.deck_row(app.sid) == deck0, "the deck row's title, count and blob are not touched"
    assert [(v, json.dumps(s, sort_keys=True)) for _, v, s in _story_rows(app)] == [
        (v1 + 1, json.dumps(loaded["story"], sort_keys=True))], "one story row, written once"


def test_a_batch_replaces_and_deletes_entries_and_keeps_the_rest(app_client):
    app = app_client
    keep = {"translate": "1px 1px"}
    v1 = app.store_via_save_story(_with(DEMO, layout={CARD: {"width": "300px"}, ROW: {"translate": "5px 5px"},
                                                      f"{htmlit_deck.topics(DEMO)[0].id}/0": keep}))
    out = _save_layouts()(app.sid, _items((CARD, {"height": "250px"}), (ROW, None), (ROW3, {"width": "200px"})),
                          expected_version=v1)
    assert out == {"items": [{"id": CARD, "styles": {"height": "250px"}}, {"id": ROW, "styles": None},
                             {"id": ROW3, "styles": {"width": "200px"}}], "version": v1 + 1}
    assert htmlit_deck.load(app.sid)["story"] == _with(DEMO, layout={
        CARD: {"height": "250px"}, ROW3: {"width": "200px"}, f"{htmlit_deck.topics(DEMO)[0].id}/0": keep})


def test_a_batch_that_deletes_the_last_entries_removes_the_map(app_client):
    app = app_client
    v1 = app.store_via_save_story(_with(DEMO, layout={ROW: {"translate": "5px 5px"}, ROW3: {"width": "200px"}}))
    out = _save_layouts()(app.sid, _items((ROW, None), (ROW3, None)), expected_version=v1)
    assert out == {"items": [{"id": ROW, "styles": None}, {"id": ROW3, "styles": None}], "version": v1 + 1}
    assert htmlit_deck.load(app.sid)["story"] == DEMO


def test_one_item_and_twenty_items_are_accepted(app_client):
    app = app_client
    v1 = app.store_via_save_story(DEMO)
    out = _save_layouts()(app.sid, _items((ROW, {"translate": "2px 0px"})), expected_version=v1)
    assert out == {"items": [{"id": ROW, "styles": {"translate": "2px 0px"}}], "version": v1 + 1}
    twenty = _items(*[(f"intro/1.0.0.0.0.{i}", {"translate": f"{i + 1}px 0px"}) for i in range(20)])
    out = _save_layouts()(app.sid, twenty, expected_version=v1 + 1)
    assert out["version"] == v1 + 2 and [it["id"] for it in out["items"]] == [it["id"] for it in twenty]
    assert htmlit_deck.layouts(htmlit_deck.load(app.sid)["story"]) == {it["id"]: it["styles"] for it in twenty}


def test_save_layouts_with_no_expected_version_saves(app_client):
    app = app_client
    v1 = app.store_via_save_story(DEMO)
    out = _save_layouts()(app.sid, _items((ROW, {"width": "100px"}), (ROW3, {"width": "100px"})),
                          expected_version=None)
    assert out["version"] == v1 + 1


def test_a_batch_over_two_topics_records_events_on_exactly_those_topics(app_client):
    app = app_client
    v1 = app.store_via_save_story(DEMO)
    events0 = _events(app)
    _save_layouts()(app.sid, _items((CARD, {"width": "300px"}), (ROW, {"width": "200px"})), expected_version=v1)
    new = _events(app)[len(events0):]
    assert new and {e["operation"] for e in new} == {"update_slide"}
    assert {e["object_id"] for e in new} == {"big-picture", "intro"}


def test_save_layouts_with_a_stale_version_raises_and_writes_nothing(app_client):
    app = app_client
    v1 = app.store_via_save_story(_with(DEMO, layout={CARD: {"width": "300px"}}))
    before = _everything(app)
    for stale in (v1 - 1, v1 + 1):
        with pytest.raises(VersionConflictError):
            _save_layouts()(app.sid, _items((CARD, {"width": "100px"}), (ROW, None)), expected_version=stale)
    assert _everything(app) == before


_GOOD = (CARD, {"translate": "40px 0px"})
# (label, items): each refused as a whole. A good item comes first so a save that applies items one by one and stops
# at the bad one would leave the good one written.
REFUSED = [
    ("empty", []),
    ("twenty-one", _items(*[(f"intro/1.0.0.0.0.{i}", {"translate": "1px 0px"}) for i in range(21)])),
    ("duplicate-id", _items(_GOOD, (ROW, {"width": "200px"}), (CARD, {"width": "200px"}))),
    ("duplicate-id-delete", _items(_GOOD, (CARD, None))),
    ("bad-id-shape", _items(_GOOD, ("big-picture/1.0.", {"width": "200px"}))),
    ("bad-id-type", _items(_GOOD) + [{"id": 7, "styles": {"width": "200px"}}]),
    ("unknown-topic", _items(_GOOD, ("nope/0", {"width": "200px"}))),
    ("bad-value", _items(_GOOD, (ROW, {"translate": "12.5px 0px"}))),
    ("width-out-of-range", _items(_GOOD, (ROW, {"width": "1361px"}))),
    ("unknown-property", _items(_GOOD, (ROW, {"color": "red"}))),
    ("empty-styles", _items(_GOOD, (ROW, {}))),
    ("styles-a-string", _items(_GOOD) + [{"id": ROW, "styles": "translate: 1px 0px"}]),
    ("item-not-a-dict", _items(_GOOD) + [ROW]),
    ("item-no-styles", _items(_GOOD) + [{"id": ROW}]),
    ("item-no-id", _items(_GOOD) + [{"styles": {"width": "200px"}}]),
]


@pytest.mark.parametrize("label, items", REFUSED, ids=[c[0] for c in REFUSED])
def test_save_layouts_refuses_the_whole_batch_for_any_bad_item_and_writes_nothing(app_client, label, items):
    app = app_client
    v1 = app.store_via_save_story(_with(DEMO, lines=MY_LINES, layout={STAKES: {"height": "300px"}}))
    before = _everything(app)
    with pytest.raises(ValueError) as info:
        _save_layouts()(app.sid, copy.deepcopy(items), expected_version=v1)
    assert isinstance(str(info.value), str) and str(info.value).strip(), "a plain message"
    assert _everything(app) == before


def test_items_that_are_not_a_list_are_refused(app_client):
    app = app_client
    v1 = app.store_via_save_story(DEMO)
    before = _everything(app)
    for items in (None, {"id": CARD, "styles": None}, "big-picture/1.0.1"):
        with pytest.raises(ValueError):
            _save_layouts()(app.sid, items, expected_version=v1)
    assert _everything(app) == before


def test_a_bad_item_s_refusal_is_with_layout_s_own_message(app_client):
    app = app_client
    stored = _with(DEMO, layout={STAKES: {"height": "300px"}})
    v1 = app.store_via_save_story(stored)
    for bad_id, bad in (("nope/0", {"width": "200px"}), (ROW, {"translate": "12.5px 0px"}), (ROW, {"color": "red"})):
        with pytest.raises(ValueError) as own:
            htmlit_deck.with_layout(copy.deepcopy(stored), bad_id, copy.deepcopy(bad))
        with pytest.raises(ValueError) as info:
            _save_layouts()(app.sid, _items(_GOOD, (bad_id, bad)), expected_version=v1)
        assert str(info.value) == str(own.value)


def test_a_batch_the_story_check_refuses_raises_and_writes_nothing(app_client, monkeypatch):
    app = app_client
    v1 = app.store_via_save_story(DEMO)
    before = _everything(app)
    monkeypatch.setattr(htmlit_deck, "check_story",
                        lambda story: htmlit_deck.StoryCheck(errors=["refused"], gaps=[]))
    with pytest.raises(ValueError):
        _save_layouts()(app.sid, _items(_GOOD, (ROW, {"width": "200px"})), expected_version=v1)
    assert _everything(app) == before


def test_save_layouts_on_a_session_with_no_story_or_no_deck_row_raises_not_built(app_client):
    app = app_client
    with pytest.raises(htmlit_deck.HtmlitStoryNotBuiltError):
        _save_layouts()(app.sid, _items(_GOOD, (ROW, {"width": "200px"})), expected_version=None)
    assert htmlit_deck.load(app.sid) is None and app.env.deck_row(app.sid) is None
    v1 = app.store(DEMO)  # the story row alone, no deck row
    before = _everything(app)
    with pytest.raises(htmlit_deck.HtmlitStoryNotBuiltError):
        _save_layouts()(app.sid, _items(_GOOD, (ROW, {"width": "200px"})), expected_version=v1)
    assert _everything(app) == before


def test_a_contributor_s_batch_writes_the_owner_s_row_and_is_attributed_to_the_contributor(app_client):
    app = app_client
    v1 = app.store_via_save_story(DEMO)
    contrib = app.env.contributor(app.sid)
    events0 = _events(app)
    out = _save_layouts()(contrib, _items((ROW, {"translate": "5px 6px"}), (ROW3, {"translate": "5px 6px"})),
                          expected_version=v1)
    assert out["version"] == v1 + 1
    rows = _story_rows(app)
    assert [(sid, version) for sid, version, _ in rows] == [(app.env.pk(app.sid), v1 + 1)], "one row, the owner's"
    assert rows[0][2] == _with(DEMO, layout={ROW: {"translate": "5px 6px"}, ROW3: {"translate": "5px 6px"}})
    assert app.env.deck_row(contrib) is None
    assert _events(app)[len(events0):] == _one_event_on(app, contrib, "intro")


# --- a batch-saved layout is the same stored shape ----------------------------------------------------------------


def _batch_saved(app) -> tuple:
    v1 = app.store_via_save_story(_with(DEMO, lines=MY_LINES))
    found = {ROW: {"translate": "12px -6px", "width": "240px"}, CARD: {"height": "300px"}}
    _save_layouts()(app.sid, _items(*found.items()), expected_version=v1)
    return htmlit_deck.load(app.sid)["story"], found


def test_a_batch_saved_layout_survives_a_model_story_through_keep_person_edits(app_client):
    stored, found = _batch_saved(app_client)
    answer = dict(copy.deepcopy(DEMO), title="A revised title")
    assert htmlit_deck.keep_person_edits(answer, stored, pasted=False) == _with(answer, lines=MY_LINES, layout=found)
    model_own = _with(answer, layout={ROW: {"translate": "99px 99px"}})
    assert htmlit_deck.keep_person_edits(model_own, stored, pasted=False) == _with(answer, lines=MY_LINES, layout=found)
    no_deck = _without_deck(answer)
    kept = htmlit_deck.keep_person_edits(no_deck, stored, pasted=False)
    assert htmlit_deck.layouts(kept) == found


def test_a_batch_saved_layout_shows_in_the_deck_a_topic_preview_the_single_file_and_every_export(app_client):
    stored, found = _batch_saved(app_client)
    assert _block_map(htmlit_deck.render(stored, "deck.html")) == found
    for tid in ("intro", "big-picture"):
        assert _block_map(htmlit_deck.topic_preview(stored, tid)) == found
    assert _block_map(htmlit_deck.single_file_html(stored)) == found
    documents = htmlit_deck.export_documents(stored)
    assert documents and all(_block_map(doc["html"]) == found for doc in documents)
    served = app_client.get_file("deck.html")
    assert served.status_code == 200 and _block_map(served.text) == found


# --- PATCH /api/slides/htmlit/layouts --------------------------------------------------------------------------------


def test_the_route_is_save_htmlit_layouts_on_patch_htmlit_layouts_and_the_single_route_stays():
    from src.api.routes import slides

    routes = [r for r in slides.router.routes if getattr(r, "path", "").endswith("/htmlit/layouts")]
    assert [(sorted(r.methods), r.endpoint.__name__) for r in routes] == [(["PATCH"], "save_htmlit_layouts")]
    single = [r for r in slides.router.routes if getattr(r, "path", "").endswith("/htmlit/layout")]
    assert [(sorted(r.methods), r.endpoint.__name__) for r in single] == [(["PATCH"], "save_htmlit_layout")]


def test_the_route_saves_the_batch_and_the_served_deck_carries_it(app_client):
    app = app_client
    v1 = app.store_via_save_story(_with(DEMO, lines=MY_LINES))
    events0, points0 = _events(app), _save_points(app)
    a = {"translate": "40px -20px"}
    b = {"translate": "40px -20px", "width": "300px", "height": "250px"}
    r = _patch(app, {"items": _items((FIRST, a), (CARD, b)), "expected_version": v1})
    assert r.status_code == 200, r.text
    assert r.json() == {"items": [{"id": FIRST, "styles": a}, {"id": CARD, "styles": b}], "version": v1 + 1}
    assert app.permission_calls[-1] == (app.sid, PermissionLevel.CAN_EDIT)
    loaded = htmlit_deck.load(app.sid)
    assert loaded["version"] == v1 + 1
    assert loaded["story"] == _with(DEMO, lines=MY_LINES, layout={FIRST: a, CARD: b})
    assert _events(app)[len(events0):] == _one_event_on(app, app.sid, "big-picture")
    assert _save_points(app) == points0
    assert _lock_is_free(app.sid), "the session lock was released"
    assert _block_map(app.get_file("deck.html").text) == {FIRST: a, CARD: b}


def test_the_route_deletes_on_null_styles_and_answers_null(app_client):
    app = app_client
    v1 = app.store_via_save_story(_with(DEMO, layout={ROW: {"width": "240px"}, ROW3: {"width": "240px"}}))
    r = _patch(app, {"items": _items((ROW, None), (ROW3, {"height": "60px"})), "expected_version": v1})
    assert r.status_code == 200, r.text
    assert r.json() == {"items": [{"id": ROW, "styles": None}, {"id": ROW3, "styles": {"height": "60px"}}],
                        "version": v1 + 1}
    assert htmlit_deck.load(app.sid)["story"] == _with(DEMO, layout={ROW3: {"height": "60px"}})


def _two():
    return _items((ROW, {"width": "100px"}), (ROW3, {"width": "100px"}))


def test_the_route_without_edit_permission_is_a_403_before_anything_else(app_client, monkeypatch):
    app = app_client
    v1 = app.store_via_save_story(DEMO)
    before = _everything(app)
    _refuse_permission(monkeypatch)
    _refuse_editing_lock(monkeypatch)
    assert _patch(app, {"items": _two(), "expected_version": v1}).status_code == 403
    other = app.env.new_session(created_by=OWNER, title="MK-SLIDES")
    assert _patch(app, {"items": _two()}, sid=other).status_code == 403
    assert _everything(app) == before


def test_the_route_on_a_slides_deck_is_a_409_before_the_editing_lock(app_client, monkeypatch):
    app = app_client
    assert htmlit_deck.session_kind(app.sid) == "slides"
    events0 = _events(app)
    _refuse_editing_lock(monkeypatch)
    r = _patch(app, {"items": _two()})
    assert r.status_code == 409, r.text
    assert htmlit_deck.load(app.sid) is None and app.env.deck_row(app.sid) is None
    assert _events(app) == events0


def test_the_route_without_the_editing_lock_is_a_423_before_the_session_lock(app_client, monkeypatch):
    app = app_client
    v1 = app.store_via_save_story(DEMO)
    before = _everything(app)
    _refuse_editing_lock(monkeypatch)
    manager = get_session_manager()
    assert manager.acquire_session_lock(app.sid) is True  # someone else's turn is running
    try:
        r = _patch(app, {"items": _two(), "expected_version": v1})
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
        r = _patch(app, {"items": _two(), "expected_version": v1})
        assert r.status_code == 409, r.text
        assert manager.acquire_session_lock(app.sid) is False, "the route never released a lock it did not take"
    finally:
        manager.release_session_lock(app.sid)
    assert _everything(app) == before


def test_the_route_with_a_stale_version_is_a_409_and_writes_nothing(app_client):
    app = app_client
    v1 = app.store_via_save_story(DEMO)
    before = _everything(app)
    r = _patch(app, {"items": _two(), "expected_version": v1 - 1})
    assert r.status_code == 409, r.text
    assert _everything(app) == before
    assert _lock_is_free(app.sid)


def test_the_route_on_an_html_it_deck_with_no_story_is_a_409(app_client):
    app = app_client
    _make_htmlit_kind_without_story(app)
    r = _patch(app, {"items": _two()})
    assert r.status_code == 409, r.text
    assert r.json()["detail"] == "This deck has no html-it story yet."
    assert htmlit_deck.load(app.sid) is None and app.env.deck_row(app.sid) is None
    assert _lock_is_free(app.sid)


_ROUTE_REFUSED = [c for c in REFUSED if c[0] in (
    "duplicate-id", "duplicate-id-delete", "bad-id-shape", "unknown-topic", "bad-value", "width-out-of-range",
    "unknown-property", "empty-styles")]


@pytest.mark.parametrize("label, items", _ROUTE_REFUSED, ids=[c[0] for c in _ROUTE_REFUSED])
def test_the_route_answers_a_refusal_with_a_400_and_writes_nothing(app_client, label, items):
    app = app_client
    v1 = app.store_via_save_story(_with(DEMO, lines=MY_LINES, layout={STAKES: {"height": "300px"}}))
    before = _everything(app)
    r = _patch(app, {"items": copy.deepcopy(items), "expected_version": v1})
    assert r.status_code == 400, r.text
    assert isinstance(r.json()["detail"], str) and r.json()["detail"].strip()
    assert _everything(app) == before
    assert _lock_is_free(app.sid), "the lock is released after a refusal"


def test_the_route_s_400_for_a_bad_item_carries_with_layout_s_message(app_client):
    app = app_client
    stored = _with(DEMO, layout={STAKES: {"height": "300px"}})
    v1 = app.store_via_save_story(stored)
    with pytest.raises(ValueError) as own:
        htmlit_deck.with_layout(copy.deepcopy(stored), ROW, {"translate": "12.5px 0px"})
    r = _patch(app, {"items": _items(_GOOD, (ROW, {"translate": "12.5px 0px"})), "expected_version": v1})
    assert r.status_code == 400, r.text
    assert r.json()["detail"] == str(own.value)


@pytest.mark.parametrize("items", [
    [],
    _items(*[(f"intro/1.0.0.0.0.{i}", {"translate": "1px 0px"}) for i in range(21)]),
], ids=["empty", "twenty-one"])
def test_the_route_refuses_no_items_or_more_than_twenty_and_writes_nothing(app_client, items):
    app = app_client
    v1 = app.store_via_save_story(DEMO)
    before = _everything(app)
    r = _patch(app, {"items": items, "expected_version": v1})
    assert r.status_code in (400, 422), r.text
    assert _everything(app) == before
    assert _lock_is_free(app.sid)


def test_an_id_of_exactly_200_characters_reaches_the_refusal_not_the_body_check(app_client):
    app = app_client
    v1 = app.store_via_save_story(DEMO)
    before = _everything(app)
    r = _patch(app, {"items": _items(_GOOD, ("a" * 200, {"width": "100px"})), "expected_version": v1})
    assert r.status_code == 400, r.text
    assert _everything(app) == before


@pytest.mark.parametrize("body", [
    {},
    {"items": None},
    {"items": {"id": CARD, "styles": None}},
    {"items": [{"id": CARD}, {"id": ROW, "styles": None}]},
    {"items": [{"styles": {"width": "100px"}}, {"id": ROW, "styles": None}]},
    {"items": [{"id": "a" * 201, "styles": {"width": "100px"}}, {"id": ROW, "styles": None}]},
    {"items": [{"id": 5, "styles": {"width": "100px"}}, {"id": ROW, "styles": None}]},
    {"items": [{"id": CARD, "styles": {"width": 100}}, {"id": ROW, "styles": None}]},
    {"items": [{"id": CARD, "styles": {"width": None}}, {"id": ROW, "styles": None}]},
    {"items": [{"id": CARD, "styles": "100px"}, {"id": ROW, "styles": None}]},
    {"items": [{"id": CARD, "styles": ["100px"]}, {"id": ROW, "styles": None}]},
    {"items": [CARD, ROW]},
], ids=["no-items", "items-null", "items-object", "item-no-styles", "item-no-id", "id-201", "id-int", "value-int",
        "value-null", "styles-str", "styles-list", "items-strings"])
def test_a_missing_or_mistyped_field_is_a_422_and_writes_nothing(app_client, body):
    app = app_client
    v1 = app.store_via_save_story(DEMO)
    before = _everything(app)
    r = _patch(app, {**body, "expected_version": v1})
    assert r.status_code == 422, r.text
    assert _everything(app) == before


def test_the_single_item_route_still_saves_one_layout(app_client):
    app = app_client
    v1 = app.store_via_save_story(DEMO)
    r = _patch_one(app, {"id": ROW, "styles": {"translate": "12px -6px"}, "expected_version": v1})
    assert r.status_code == 200, r.text
    assert r.json() == {"id": ROW, "styles": {"translate": "12px -6px"}, "version": v1 + 1}
