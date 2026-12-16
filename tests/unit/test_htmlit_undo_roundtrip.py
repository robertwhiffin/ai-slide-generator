# ruff: noqa: F811 — fixtures are imported, then requested by name.
"""Task 16d: an undo or a redo of a hand edit is saved through the routes every hand edit already uses, and leaves the
story exactly as it was before (or after) the gesture, in every served context.

What is pinned here (task-16d-constraints.md rule 7's inverse messages and rule 11; brief Task 16d item 2, "each undo or
redo is saved like any hand edit"):

* Rule 7's inverse of a posted gesture, as the deck posts it (``undo_of`` below, the one oracle this file and
  test_htmlit_undo_browser.py share): ``htmlit:layout-edit`` and every item of ``htmlit:layout-edits`` and of
  ``htmlit:hand-edit`` with ``before`` and its after (``styles`` / ``entry``) swapped, in the step's item order; a
  ``htmlit:text-edit`` ``{id, old, before: <the text shown after the step>, text: <the step's before, or "" when that
  equals old>}``, where the text shown after the step is its ``text``, or ``old`` when its ``text`` was ``""``. A redo
  re-posts the original message exactly.
* Rule 11: for every gesture kind of rule 4 (move, resize, a nudge burst, fill, border, front, back, a 2-element
  gesture, Add text box, Add box, Duplicate, Delete of a built element, of a copy and of both at once, a typed commit
  in a text box and in a copy part, and a typed commit on built text: a first edit, a later edit, and one that puts back
  html-it's own text with ``""``), saving the post as Tellr's frame does (``PATCH /api/slides/htmlit/layout``,
  ``/layouts``, ``/hand``, ``/text``, the body the frame builds from the message) and then its inverse leaves
  ``deck.layout``, ``deck.added``, ``deck.deleted`` and ``deck.text`` exactly as before the gesture; saving the original
  again (the redo) leaves them exactly as after it. The served contexts (``deck.html`` through the route, every topic's
  preview, the single file, and every export document) then carry the same ``tellr-layout``, ``tellr-added``,
  ``tellr-deleted`` and ``tellr-text`` blocks as before (and after) the gesture. Blocks are compared, not whole
  documents.

Rule 11 expects no server change, so these are expected GREEN today (the existing ``None``-deletes and blank-text
delete already carry an undo); a red here would be the smallest server change rule 11 allows.

GAP RULINGS (test author, flagged in the report):
  - The bodies are the frame's (HtmlitDeckFrame.tsx ``saveText``/``saveLayout``/``saveLayouts``/``saveHand``): a text
    edit sends ``{id, old, text}``, a layout edit ``{id, styles}``, a batch ``{items: [{id, styles}]}``, a hand edit
    ``{layout: [{id, styles}], added: [{id, entry}], deleted: [{id, entry}]}``, each with the version the save before it
    answered.
  - A built text whose stored entry already holds html-it's own text (``{old, text: old}``, typed back by hand) is not
    pinned: rule 7 sends ``""`` for an undo back to ``old``, which deletes that entry rather than keeping it. The deck
    shows the same text either way (flagged in the report as a concern, not a test).
"""
from __future__ import annotations

import copy
import json
import re

import pytest

from src.services import htmlit_deck
from tests.unit.test_generation_rollback import OWNER, env  # noqa: F401  (a fixture)
from tests.unit.test_htmlit_layout import DEMO, _with, app_client  # noqa: F401  (a fixture)

LAYOUT_EDIT, LAYOUT_EDITS, HAND_EDIT, TEXT_EDIT = ("htmlit:layout-edit", "htmlit:layout-edits", "htmlit:hand-edit",
                                                   "htmlit:text-edit")
ROW = "intro/1.0.0.0.0.1"            # the goal card's "Cause in minutes" row (16a's nested-row stand-in)
ROW2 = "intro/1.0.0.0.0.2"
ROW_TEXT = "intro/1.0.0.0.0.1.0"     # its text, "Cause in minutes"
OWN = "Cause in minutes"
CARD = "big-picture/1.0.1"
H1 = "intro/h1"
COPY = {"kind": "copy", "of": ROW, "tag": "div", "texts": {"0": OWN, "1": "Data and documents together"}, "hidden": []}
COPY_LAYOUT = {"position": "absolute", "left": "37px", "top": "59px", "width": "420px", "height": "48px"}
TEXT_BOX = {"kind": "text", "text": "Text"}
TEXT_BOX_LAYOUT = {"position": "absolute", "left": "479px", "top": "350px", "width": "400px", "height": "64px"}
BOX = {"kind": "box", "text": ""}
BOX_LAYOUT = {"position": "absolute", "left": "519px", "top": "282px", "width": "320px", "height": "200px",
              "background-color": "#ffffff", "border-color": "#e5e7eb", "border-width": "1px", "border-style": "solid"}
BLOCKS = ("tellr-layout", "tellr-added", "tellr-deleted", "tellr-text")
PERSON = ("layout", "added", "deleted", "text")


# --- rule 7's inverse: the oracle ---------------------------------------------------------------------------------


def undo_of(post: dict) -> dict:
    """Rule 7: the ONE message an undo of ``post`` posts (a redo re-posts ``post`` itself)."""
    kind = post["type"]
    if kind == LAYOUT_EDIT:
        return {"type": kind, "version": 1, "id": post["id"], "before": copy.deepcopy(post["styles"]),
                "styles": copy.deepcopy(post["before"])}
    if kind == LAYOUT_EDITS:
        return {"type": kind, "version": 1, "items": [
            {"id": it["id"], "before": copy.deepcopy(it["styles"]), "styles": copy.deepcopy(it["before"])}
            for it in post["items"]]}
    if kind == HAND_EDIT:
        return {"type": kind, "version": 1,
                "layout": [{"id": it["id"], "before": copy.deepcopy(it["styles"]), "styles": copy.deepcopy(it["before"])}
                           for it in post["layout"]],
                "added": [{"id": it["id"], "before": copy.deepcopy(it["entry"]), "entry": copy.deepcopy(it["before"])}
                          for it in post["added"]],
                "deleted": [{"id": it["id"], "before": copy.deepcopy(it["entry"]), "entry": copy.deepcopy(it["before"])}
                            for it in post["deleted"]]}
    if kind == TEXT_EDIT:
        shown = post["text"] if post["text"] != "" else post["old"]
        return {"type": kind, "version": 1, "id": post["id"], "old": post["old"], "before": shown,
                "text": "" if post["before"] == post["old"] else post["before"]}
    raise AssertionError(f"not a hand edit: {post}")


def test_the_oracle_is_rule_7_on_literal_messages():
    """The oracle, checked against rule 7's own words on one message of each type, so the shared helper is not
    trusted blind."""
    assert undo_of({"type": LAYOUT_EDIT, "version": 1, "id": ROW, "before": None, "styles": {"translate": "4px 0px"}}) \
        == {"type": LAYOUT_EDIT, "version": 1, "id": ROW, "before": {"translate": "4px 0px"}, "styles": None}
    assert undo_of({"type": LAYOUT_EDITS, "version": 1, "items": [
        {"id": ROW2, "before": {"z-index": "1"}, "styles": None},
        {"id": ROW, "before": None, "styles": {"background-color": "#ff3621"}}]}) == {
        "type": LAYOUT_EDITS, "version": 1, "items": [
            {"id": ROW2, "before": None, "styles": {"z-index": "1"}},
            {"id": ROW, "before": {"background-color": "#ff3621"}, "styles": None}]}, "item order kept"
    assert undo_of({"type": HAND_EDIT, "version": 1, "layout": [{"id": H1, "before": None, "styles": COPY_LAYOUT}],
                    "added": [{"id": H1, "before": None, "entry": COPY}],
                    "deleted": [{"id": ROW2, "before": None, "entry": {"tag": "div"}}]}) == {
        "type": HAND_EDIT, "version": 1, "layout": [{"id": H1, "before": COPY_LAYOUT, "styles": None}],
        "added": [{"id": H1, "before": COPY, "entry": None}],
        "deleted": [{"id": ROW2, "before": {"tag": "div"}, "entry": None}]}
    first = {"type": TEXT_EDIT, "version": 1, "id": ROW_TEXT, "old": OWN, "before": OWN, "text": "Cause in hours"}
    assert undo_of(first) == {"type": TEXT_EDIT, "version": 1, "id": ROW_TEXT, "old": OWN, "before": "Cause in hours",
                              "text": ""}, "a first edit's undo posts '' (html-it's own text)"
    later = {**first, "before": "Cause in hours", "text": "Cause in days"}
    assert undo_of(later)["before"] == "Cause in days" and undo_of(later)["text"] == "Cause in hours"
    cleared = {**first, "before": "Cause in hours", "text": ""}
    assert undo_of(cleared) == {"type": TEXT_EDIT, "version": 1, "id": ROW_TEXT, "old": OWN, "before": OWN,
                                "text": "Cause in hours"}, "the text shown after a '' commit is old"


# --- saving a message the way Tellr's frame does ------------------------------------------------------------------


def _save(app, post: dict, version: int) -> int:
    """Save one deck message through the route the frame uses for it, with the body the frame builds."""
    kind = post["type"]
    if kind == TEXT_EDIT:
        url, body = "/api/slides/htmlit/text", {"id": post["id"], "old": post["old"], "text": post["text"]}
    elif kind == LAYOUT_EDIT:
        url, body = "/api/slides/htmlit/layout", {"id": post["id"], "styles": post["styles"]}
    elif kind == LAYOUT_EDITS:
        url, body = "/api/slides/htmlit/layouts", {"items": [{"id": i["id"], "styles": i["styles"]} for i in post["items"]]}
    elif kind == HAND_EDIT:
        url, body = "/api/slides/htmlit/hand", {
            "layout": [{"id": i["id"], "styles": i["styles"]} for i in post["layout"]],
            "added": [{"id": i["id"], "entry": i["entry"]} for i in post["added"]],
            "deleted": [{"id": i["id"], "entry": i["entry"]} for i in post["deleted"]]}
    else:
        raise AssertionError(post)
    r = app.client.patch(url, json={"session_id": app.sid, **copy.deepcopy(body), "expected_version": version})
    assert r.status_code == 200, (kind, r.status_code, r.text)
    assert r.json()["version"] == version + 1, r.json()
    return r.json()["version"]


def _person(story: dict) -> dict:
    """The story's four hand-edit keys exactly as stored (absent is None)."""
    deck = story.get("deck") if isinstance(story.get("deck"), dict) else {}
    return {k: copy.deepcopy(deck.get(k)) for k in PERSON}


_BLOCK = re.compile(r'<script type="application/json" id="(tellr-(?:layout|added|deleted|text))">(.*?)</script>', re.S)


def _blocks(html: str) -> dict:
    """Each of the four hand-edit blocks the document carries, parsed (absent is None); one of each at most."""
    found = {name: None for name in BLOCKS}
    for name, body in _BLOCK.findall(html):
        assert found[name] is None, f"two {name} blocks"
        found[name] = json.loads(body)
    return found


def _contexts(app) -> dict:
    """Every served context's hand-edit blocks: deck.html through the route, each topic's preview, the single file,
    and each export document."""
    story = htmlit_deck.load(app.sid)["story"]
    served = app.get_file("deck.html")
    assert served.status_code == 200, served.text
    out = {"deck.html": _blocks(served.text), "single-file": _blocks(htmlit_deck.single_file_html(story))}
    for t in htmlit_deck.topics(story):
        out[f"preview:{t.id}"] = _blocks(htmlit_deck.topic_preview(story, t.id))
    for i, doc in enumerate(htmlit_deck.export_documents(story)):
        out[f"export:{i}"] = _blocks(doc["html"])
    return out


def _state(app) -> tuple:
    htmlit_deck.clear_build_cache()
    story = htmlit_deck.load(app.sid)["story"]
    return _person(story), _contexts(app)


# --- the gestures (the messages the deck posts for them) ------------------------------------------------------------


def _le(eid, before, styles):
    return {"type": LAYOUT_EDIT, "version": 1, "id": eid, "before": before, "styles": styles}


def _he(layout=(), added=(), deleted=()):
    return {"type": HAND_EDIT, "version": 1,
            "layout": [{"id": i, "before": b, "styles": s} for i, b, s in layout],
            "added": [{"id": i, "before": b, "entry": e} for i, b, e in added],
            "deleted": [{"id": i, "before": b, "entry": e} for i, b, e in deleted]}


def _te(before, text):
    return {"type": TEXT_EDIT, "version": 1, "id": ROW_TEXT, "old": OWN, "before": before, "text": text}


# (label, the stored deck keys before the gesture, the gesture's post)
GESTURES = [
    ("move", {}, _le(ROW, None, {"translate": "12px -3px"})),
    ("resize", {"layout": {ROW: {"translate": "5px 0px"}}},
     _le(ROW, {"translate": "5px 0px"}, {"translate": "5px 0px", "width": "300px", "height": "40px"})),
    ("nudge-burst", {"layout": {ROW: {"translate": "5px 0px", "background-color": "#ff3621"}}},
     _le(ROW, {"translate": "5px 0px", "background-color": "#ff3621"},
         {"translate": "8px 1px", "background-color": "#ff3621"})),
    ("fill", {}, _le(ROW, None, {"background-color": "#ff3621"})),
    ("no-fill", {"layout": {ROW: {"background-color": "#ff3621"}}},
     _le(ROW, {"background-color": "#ff3621"}, {"background-color": "transparent"})),
    ("border", {}, _le(ROW, None, {"border-color": "#1b3139", "border-width": "1px", "border-style": "solid"})),
    ("front", {}, _le(ROW, None, {"z-index": "1", "position": "relative"})),
    ("back", {"layout": {CARD: {"z-index": "1"}}}, _le(ROW, None, {"z-index": "-1", "position": "relative"})),
    ("two-elements", {"layout": {ROW2: {"translate": "6px 0px"}}},
     {"type": LAYOUT_EDITS, "version": 1, "items": [
         {"id": ROW2, "before": {"translate": "6px 0px"}, "styles": {"translate": "6px 0px",
                                                                      "background-color": "#00a97280"}},
         {"id": ROW, "before": None, "styles": {"background-color": "#00a97280"}}]}),
    ("add-text-box", {}, _he(layout=[(H1, None, TEXT_BOX_LAYOUT)], added=[(H1, None, TEXT_BOX)])),
    ("add-box", {}, _he(layout=[(H1, None, BOX_LAYOUT)], added=[(H1, None, BOX)])),
    ("duplicate", {}, _he(layout=[(H1, None, COPY_LAYOUT)], added=[(H1, None, COPY)])),
    ("duplicate-two", {"added": {H1: COPY}, "layout": {H1: COPY_LAYOUT}},
     _he(layout=[("intro/h2", None, {**COPY_LAYOUT, "left": "53px"}), ("intro/h3", None, COPY_LAYOUT)],
         added=[("intro/h2", None, COPY), ("intro/h3", None, {**COPY, "of": ROW2})])),
    ("delete-built", {}, _he(deleted=[(ROW, None, {"tag": "div"})])),
    ("delete-copy", {"added": {H1: COPY}, "layout": {H1: COPY_LAYOUT}},
     _he(layout=[(H1, COPY_LAYOUT, None)], added=[(H1, COPY, None)])),
    ("delete-copy-and-built", {"added": {H1: COPY}, "layout": {H1: COPY_LAYOUT, ROW2: {"translate": "2px 0px"}}},
     _he(layout=[(H1, COPY_LAYOUT, None)], added=[(H1, COPY, None)], deleted=[(ROW2, None, {"tag": "div"})])),
    ("type-in-a-text-box", {"added": {H1: TEXT_BOX}, "layout": {H1: TEXT_BOX_LAYOUT}},
     _he(added=[(H1, TEXT_BOX, {"kind": "text", "text": "Hello"})])),
    ("empty-a-box", {"added": {H1: {"kind": "box", "text": "Hi"}}, "layout": {H1: BOX_LAYOUT}},
     _he(added=[(H1, {"kind": "box", "text": "Hi"}, BOX)])),
    ("type-in-a-copy-part", {"added": {H1: COPY}, "layout": {H1: COPY_LAYOUT}},
     _he(added=[(H1, COPY, {**COPY, "texts": {**COPY["texts"], "0": "Cause in hours"}})])),
    ("type-built-first", {}, _te(OWN, "Cause in hours")),
    ("type-built-later", {"text": {ROW_TEXT: {"old": OWN, "text": "Cause in hours"}}}, _te("Cause in hours",
                                                                                           "Cause in days")),
    ("type-built-cleared", {"text": {ROW_TEXT: {"old": OWN, "text": "Cause in hours"}}}, _te("Cause in hours", "")),
    ("type-built-beside-a-layout", {"layout": {ROW: {"translate": "5px 0px"}},
                                    "text": {"intro/1.0.0.0.0.2.0": {"old": "Act sooner", "text": "Act now"}}},
     _te(OWN, "Cause in hours")),
]


@pytest.mark.parametrize("label, base, post", GESTURES, ids=[g[0] for g in GESTURES])
def test_saving_a_gesture_then_its_undo_puts_the_story_and_every_context_back_and_the_redo_forward(
        app_client, label, base, post):
    app = app_client
    v = app.store_via_save_story(_with(DEMO, **copy.deepcopy(base)))
    before_person, before_blocks = _state(app)
    v = _save(app, post, v)
    after_person, after_blocks = _state(app)
    assert after_person != before_person, f"fixture drift: {label} changes nothing"
    v = _save(app, undo_of(post), v)
    person, blocks = _state(app)
    assert person == before_person, f"{label}: the undo leaves deck.layout/added/deleted/text as before the gesture"
    assert blocks == before_blocks, f"{label}: every served context carries the blocks it had before the gesture"
    v = _save(app, post, v)
    person, blocks = _state(app)
    assert person == after_person, f"{label}: the redo leaves the story as after the gesture"
    assert blocks == after_blocks, f"{label}: every served context carries the blocks it had after the gesture"


def test_several_undos_in_a_row_and_the_redos_back_walk_the_story_through_every_state(app_client):
    """Rule 7 and 8 several steps deep: each undo, saved in turn, gives the state before its step, and each redo the
    state after it (the frame saves them one at a time, each with the last version)."""
    app = app_client
    v = app.store_via_save_story(copy.deepcopy(DEMO))
    steps = [_le(ROW, None, {"translate": "12px -3px"}),
             _le(ROW, {"translate": "12px -3px"}, {"translate": "12px -3px", "background-color": "#ff3621"}),
             _he(layout=[(H1, None, TEXT_BOX_LAYOUT)], added=[(H1, None, TEXT_BOX)]),
             _he(added=[(H1, TEXT_BOX, {"kind": "text", "text": "Hello"})]),
             _te(OWN, "Cause in hours"),
             _he(deleted=[(ROW2, None, {"tag": "div"})])]
    states = [_state(app)]
    for post in steps:
        v = _save(app, post, v)
        states.append(_state(app))
    for i in range(len(steps) - 1, -1, -1):
        v = _save(app, undo_of(steps[i]), v)
        assert _state(app) == states[i], f"undo {len(steps) - i}: the state before step {i + 1}"
    for i, post in enumerate(steps):
        v = _save(app, post, v)
        assert _state(app) == states[i + 1], f"redo {i + 1}: the state after step {i + 1}"
