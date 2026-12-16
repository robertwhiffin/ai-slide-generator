# ruff: noqa: F811 — fixtures are imported, then requested by name.
"""Task 16c: a person's added text boxes and boxes on an html-it deck, on the server: the two new kinds in
``deck.added``, their layout entries, one gesture's save (``save_hand_edits`` and ``PATCH /api/slides/htmlit/hand``),
the person-edit keepers, and the ``tellr-added`` block in every served context.

What is pinned here (task-16c-constraints.md rules 1 to 4 and 12; no new route, function or limit):

* ``deck.added`` takes, beside 16b's copy (unchanged), a text box ``{"kind": "text", "text": <string>}`` and a box
  ``{"kind": "box", "text": <string>}``: exactly those two keys. ``text`` is at most ``TEXT_MAX`` = 2000 characters,
  equal to its own collapse (``s.replace(/\\s+/g, ' ').trim()``), with no line break or control character, and MAY be
  ``""``. The id is 16b's ``<topic>/h<n>`` (n 1 to 999) on a topic of the deck, one numbering shared by all three kinds.
  A new text box is stored as ``{"kind": "text", "text": "Text"}``, a new box as ``{"kind": "box", "text": ""}``.
* ``_added_entry_error`` (and so ``added()``, ``with_added``, ``save_hand_edits``, the ``tellr-added`` block and the
  route) accepts both and refuses every malformed one with a message: wrong keys, a non-string ``text``, over 2000, not
  collapsed, a line break or a control character. Any other kind is still refused.
* An added element's position, size and look live in ``deck.layout[<added id>]`` (16b rule 6): ``layouts()`` keeps a
  text or box id's layout entry while its ``deck.added`` entry exists and drops it otherwise. No new layout property.
* ``PERSON_EDIT_KEYS`` is unchanged; ``keep_person_edits``, ``story_for_editing`` and every served context
  (``deck.html``, ``topic_preview``, ``single_file_html``, ``export_documents``) carry the new kinds with no change of
  their own beyond validation.

GAP RULINGS (test author; the constraints are silent):
  - "Not collapsed" is checked with the deck's own rule, JavaScript's ``\\s`` (so a no-break space, U+00A0, inside the
    text is refused as not collapsed, as both JavaScript's and Python's ``\\s`` match it). U+FEFF and U+001C to U+001F,
    where the two regex engines differ (16b's deferred minor), are not used here.
  - A refusal's message is any plain non-empty sentence; its wording is not pinned.
  - ``added()`` keeps a text or box entry on a topic the deck lacks (it builds no deck, as 16b's ruling for copies);
    ``with_added`` refuses it.

SABOTAGE (for the reviewer):
  - accept any dict with a "kind" of text or box                     -> the wrong-keys rows RED.
  - accept a text that is not collapsed, or refuse ""                -> the collapse and empty rows RED.
  - layouts() still drops a text or box id                           -> the layout tests RED.
  - forget the new kinds in the block                                -> the served-context tests RED.
"""
from __future__ import annotations

import copy
import json

import pytest

from src.services import htmlit_deck
from tests.unit.test_generation_rollback import env  # noqa: F401  (a fixture)
from tests.unit.test_htmlit_layout import (
    DEMO,
    MY_LINES,
    _events,
    _everything,
    _lock_is_free,
    _save_points,
    _with,
    app_client,  # noqa: F401  (a fixture)
)

URL = "/api/slides/htmlit/hand"
ROW = "intro/1.0.0.0.0.1"          # the goal card's first row (16a's nested-row stand-in)
ROW2 = "intro/1.0.0.0.0.2"
STAKES = "big-picture/1.0.2"
TEXT_ID, BOX_ID, COPY_ID = "intro/h1", "intro/h2", "intro/h3"
NEW_TEXT = {"kind": "text", "text": "Text"}          # rule 1: a new text box
NEW_BOX = {"kind": "box", "text": ""}                # rule 1: a new box
TYPED_TEXT = {"kind": "text", "text": "Our next step"}
TYPED_BOX = {"kind": "box", "text": "Readmissions fall 12%"}
COPY = {"kind": "copy", "of": ROW, "tag": "div", "texts": {"0": "Cause in minutes", "1": "Data and documents together"},
        "hidden": []}
# rule 6's places on the demo deck's 1358 x 763 section (rule 2: a box with no card class adds the fallback look)
TEXT_LAYOUT = {"position": "absolute", "left": "479px", "top": "350px", "width": "400px", "height": "64px"}
BOX_LAYOUT = {"position": "absolute", "left": "519px", "top": "282px", "width": "320px", "height": "200px"}
FALLBACK_BOX_LAYOUT = {**BOX_LAYOUT, "background-color": "#ffffff", "border-color": "#e5e7eb", "border-width": "1px",
                       "border-style": "solid"}

ADDED_OPENING = '<script type="application/json" id="tellr-added">'


@pytest.fixture(autouse=True)
def _fresh_cache():
    htmlit_deck.clear_build_cache()
    yield
    htmlit_deck.clear_build_cache()


def _fn(name: str):
    fn = getattr(htmlit_deck, name, None)
    if fn is None:
        pytest.fail(f"htmlit_deck.{name} is not written yet")
    return fn


def _error(added_id, entry):
    return _fn("_added_entry_error")(added_id, copy.deepcopy(entry))


def _hand(layout=(), added=(), deleted=()) -> dict:
    return {"layout": [{"id": i, "styles": copy.deepcopy(s)} for i, s in layout],
            "added": [{"id": i, "entry": copy.deepcopy(e)} for i, e in added],
            "deleted": [{"id": i, "entry": copy.deepcopy(e)} for i, e in deleted]}


def _patch(app, body, sid=None):
    return app.client.patch(URL, json={"session_id": sid or app.sid, **body})


def _block(html: str, opening: str = ADDED_OPENING):
    if opening not in html:
        return None
    assert html.count(opening) == 1, f"exactly one {opening}"
    start = html.index(opening) + len(opening)
    end = html.index("</script>", start)
    assert end < html.index("</head>"), "the block is in <head>"
    body = html[start:end]
    assert "<" not in body and ">" not in body and "&" not in body, "escaped as _with_json_block escapes"
    return json.loads(body)


def _collapse(s: str) -> str:
    """Task 8's collapse, JavaScript's ``s.replace(/\\s+/g, ' ').trim()`` (no U+FEFF or U+001C-U+001F here)."""
    import re

    return re.sub(r"\s+", " ", s).strip()


# --- rule 1 and 12: the two kinds, accepted ---------------------------------------------------------------------------


@pytest.mark.parametrize("entry", [
    NEW_TEXT, NEW_BOX, {"kind": "text", "text": ""}, {"kind": "box", "text": "Text"}, TYPED_TEXT, TYPED_BOX,
    {"kind": "text", "text": "x" * 2000}, {"kind": "box", "text": "y" * 2000},
    {"kind": "text", "text": "Readmissions down 12% (Q3) & <b>not</b> markup"},
    {"kind": "box", "text": "Ünïcödé 日本語 ✓"},
    {"kind": "text", "text": "a"},
], ids=["new-text", "new-box", "text-empty", "box-Text", "typed-text", "typed-box", "text-2000", "box-2000",
        "text-punctuation-and-markup", "box-unicode", "text-one-char"])
def test_a_text_box_or_box_entry_is_valid_and_with_added_stores_it_as_given(entry):
    assert _collapse(entry["text"]) == entry["text"], "fixture: every accepted text is its own collapse"
    assert _error(TEXT_ID, entry) is None
    before = copy.deepcopy(DEMO)
    out = _fn("with_added")(DEMO, TEXT_ID, copy.deepcopy(entry))
    assert DEMO == before
    assert out == _with(DEMO, added={TEXT_ID: entry})
    assert _fn("added")(out) == {TEXT_ID: entry}
    assert htmlit_deck.check_story(out).ok


def test_the_three_kinds_share_one_map_and_one_numbering_and_added_answers_fresh_copies():
    out = _fn("with_added")(DEMO, TEXT_ID, NEW_TEXT)
    out = _fn("with_added")(out, BOX_ID, NEW_BOX)
    out = _fn("with_added")(out, COPY_ID, COPY)
    out = _fn("with_added")(out, "intro/h999", TYPED_BOX)
    out = _fn("with_added")(out, "big-picture/h1", TYPED_TEXT)
    found = _fn("added")(out)
    assert found == {TEXT_ID: NEW_TEXT, BOX_ID: NEW_BOX, COPY_ID: COPY, "intro/h999": TYPED_BOX,
                     "big-picture/h1": TYPED_TEXT}
    found[TEXT_ID]["text"] = "changed"
    assert out["deck"]["added"][TEXT_ID]["text"] == "Text", "added() answers fresh copies"
    # a typed text replaces the whole entry; None removes it, and the last removal drops the key
    typed = _fn("with_added")(out, TEXT_ID, {"kind": "text", "text": "Typed"})
    assert _fn("added")(typed)[TEXT_ID] == {"kind": "text", "text": "Typed"}
    gone = out
    for added_id in (TEXT_ID, BOX_ID, COPY_ID, "intro/h999", "big-picture/h1"):
        gone = _fn("with_added")(gone, added_id, None)
    assert gone == DEMO


def test_a_text_box_or_box_on_a_topic_the_deck_lacks_is_refused_by_with_added_and_kept_by_added():
    with pytest.raises(ValueError):
        _fn("with_added")(DEMO, "nope/h1", NEW_TEXT)
    stored = _with(DEMO, added={"nope/h1": NEW_TEXT, TEXT_ID: NEW_BOX})
    assert _fn("added")(stored) == {"nope/h1": NEW_TEXT, TEXT_ID: NEW_BOX}, \
        "added() builds no deck (16b's ruling for copies); the deck skips the missing topic at boot"


# --- rule 12: every malformed entry is refused with a message --------------------------------------------------------

BAD = [
    ("text-no-text", {"kind": "text"}),
    ("box-no-text", {"kind": "box"}),
    ("no-kind", {"text": "Text"}),
    ("text-extra-field", {"kind": "text", "text": "Text", "styles": {"left": "1px"}}),
    ("box-extra-class", {"kind": "box", "text": "", "class": "icard"}),
    ("text-with-copy-fields", {"kind": "text", "text": "Text", "of": ROW, "tag": "div", "texts": {}, "hidden": []}),
    ("box-with-copy-fields", {"kind": "box", "of": ROW, "tag": "div", "texts": {}, "hidden": []}),
    ("text-texts-not-text", {"kind": "text", "texts": {"": "Text"}}),
    ("kind-upper", {"kind": "Text", "text": "Text"}),
    ("kind-spacer", {"kind": "spacer", "text": ""}),
    ("kind-image", {"kind": "image", "text": ""}),
    ("kind-not-a-string", {"kind": 1, "text": ""}),
    ("copy-with-only-text", {"kind": "copy", "text": "Text"}),
    ("text-null", {"kind": "text", "text": None}),
    ("text-number", {"kind": "text", "text": 7}),
    ("box-list", {"kind": "box", "text": ["Text"]}),
    ("box-dict", {"kind": "box", "text": {"": "Text"}}),
    ("box-bool", {"kind": "box", "text": False}),
    ("text-2001", {"kind": "text", "text": "x" * 2001}),
    ("box-2001", {"kind": "box", "text": "y" * 2001}),
    ("text-leading-space", {"kind": "text", "text": " Text"}),
    ("text-trailing-space", {"kind": "text", "text": "Text "}),
    ("box-double-space", {"kind": "box", "text": "two  spaces"}),
    ("box-only-spaces", {"kind": "box", "text": "   "}),
    ("text-one-space", {"kind": "text", "text": " "}),
    ("text-no-break-space", {"kind": "text", "text": "a b"}),
    ("text-line-break", {"kind": "text", "text": "two\nlines"}),
    ("box-carriage-return", {"kind": "box", "text": "two\rlines"}),
    ("text-tab", {"kind": "text", "text": "a\tb"}),
    ("box-bell", {"kind": "box", "text": "bell\x07"}),
    ("text-nul", {"kind": "text", "text": "a\x00b"}),
    ("box-del", {"kind": "box", "text": "a\x7fb"}),
    ("text-c1-control", {"kind": "text", "text": "a\x85b"}),
    ("text-line-separator", {"kind": "text", "text": "a b"}),
    ("box-paragraph-separator", {"kind": "box", "text": "a b"}),
    ("not-a-dict", "Text"),
    ("a-list", [NEW_TEXT]),
]


@pytest.mark.parametrize("label, entry", BAD, ids=[b[0] for b in BAD])
def test_a_malformed_entry_is_refused_with_a_message_and_added_drops_it(label, entry):
    message = _error(TEXT_ID, entry)
    assert isinstance(message, str) and message.strip(), f"{label}: a plain message"
    before = copy.deepcopy(DEMO)
    with pytest.raises(ValueError) as info:
        _fn("with_added")(DEMO, TEXT_ID, copy.deepcopy(entry))
    assert str(info.value).strip()
    assert DEMO == before
    stored = _with(DEMO, added={TEXT_ID: entry, BOX_ID: NEW_BOX})
    assert _fn("added")(stored) == {BOX_ID: NEW_BOX}, "added() keeps only valid entries"


# "INTRO/h1" and "nope/h1" are well-formed ids on topics the deck lacks: ``_added_entry_error`` takes no deck and a
# text or box entry has no ``of``, so only ``with_added`` (which checks the deck's topics) refuses them (supervisor
# ruling after the implementer's stop).
_MISSING_TOPIC_IDS = ("INTRO/h1", "nope/h1")


@pytest.mark.parametrize("bad_id", ["intro/h0", "intro/h1000", "intro/h01", "intro/H1", "intro/h", "intro/1",
                                    "intro/h1\n", "INTRO/h1", "nope/h1", "intro", "", 7, None])
def test_a_text_box_or_box_under_a_bad_id_is_refused(bad_id):
    for entry in (NEW_TEXT, NEW_BOX):
        if bad_id not in _MISSING_TOPIC_IDS:
            assert _error(bad_id, entry), (bad_id, entry)
        with pytest.raises(ValueError):
            _fn("with_added")(DEMO, bad_id, copy.deepcopy(entry))


def test_a_copy_entry_is_unchanged_by_16c():
    assert _error(COPY_ID, COPY) is None
    for bad in ({**COPY, "text": "Text"}, {k: v for k, v in COPY.items() if k != "hidden"}, {**COPY, "kind": "text"}):
        assert _error(COPY_ID, bad), bad


# --- rule 2: the layout entry of a text box or box ---------------------------------------------------------------------


def test_layouts_keeps_a_text_or_box_layout_entry_while_its_entry_exists():
    story = _with(DEMO, added={TEXT_ID: NEW_TEXT, BOX_ID: NEW_BOX},
                  layout={TEXT_ID: TEXT_LAYOUT, BOX_ID: FALLBACK_BOX_LAYOUT, ROW: {"left": "1px"}})
    assert htmlit_deck.layouts(story) == {TEXT_ID: TEXT_LAYOUT, BOX_ID: FALLBACK_BOX_LAYOUT, ROW: {"left": "1px"}}
    orphan = _with(DEMO, added={TEXT_ID: NEW_TEXT}, layout={TEXT_ID: TEXT_LAYOUT, BOX_ID: BOX_LAYOUT})
    assert htmlit_deck.layouts(orphan) == {TEXT_ID: TEXT_LAYOUT}, "a layout whose entry is missing is dropped"
    malformed = _with(DEMO, added={TEXT_ID: {"kind": "text", "text": " Text"}}, layout={TEXT_ID: TEXT_LAYOUT})
    assert htmlit_deck.layouts(malformed) == {}, "a layout whose entry is not valid is dropped"


def test_with_layout_takes_a_text_or_box_id_with_its_entry_and_stores_canonical_values():
    with pytest.raises(ValueError):
        htmlit_deck.with_layout(DEMO, BOX_ID, BOX_LAYOUT)
    story = _fn("with_added")(DEMO, BOX_ID, NEW_BOX)
    out = htmlit_deck.with_layout(story, BOX_ID, {**FALLBACK_BOX_LAYOUT, "left": "518.6px", "background-color": "#FFF"})
    assert out["deck"]["layout"] == {BOX_ID: FALLBACK_BOX_LAYOUT}
    assert htmlit_deck.check_story(out).ok
    with pytest.raises(ValueError):
        htmlit_deck.with_layout(story, BOX_ID, {**BOX_LAYOUT, "margin-right": "1px"})   # no new layout property


# --- rule 4: the person-edit keepers -------------------------------------------------------------------------------


def _hand_story() -> dict:
    return _with(DEMO, lines=MY_LINES, added={TEXT_ID: TYPED_TEXT, BOX_ID: NEW_BOX, COPY_ID: COPY},
                 layout={TEXT_ID: TEXT_LAYOUT, BOX_ID: FALLBACK_BOX_LAYOUT})


def test_person_edit_keys_are_unchanged():
    assert htmlit_deck.PERSON_EDIT_KEYS == ("lines", "text", "layout", "look", "added", "deleted", "builds_level")  # Task 17b


def test_keep_person_edits_puts_the_stored_text_boxes_and_boxes_back_over_a_model_story():
    stored = _hand_story()
    answer = dict(copy.deepcopy(DEMO), title="A revised title")
    want = _with(answer, lines=MY_LINES, added={TEXT_ID: TYPED_TEXT, BOX_ID: NEW_BOX, COPY_ID: COPY},
                 layout={TEXT_ID: TEXT_LAYOUT, BOX_ID: FALLBACK_BOX_LAYOUT})
    assert htmlit_deck.keep_person_edits(answer, stored, pasted=False) == want
    model_own = _with(answer, added={"intro/h7": {"kind": "text", "text": "The model's own"}})
    assert htmlit_deck.keep_person_edits(model_own, stored, pasted=False) == want
    assert htmlit_deck.keep_person_edits(model_own, copy.deepcopy(DEMO), pasted=False) == answer
    kept = htmlit_deck.keep_person_edits(answer, stored, pasted=False)
    assert _fn("added")(kept) == {TEXT_ID: TYPED_TEXT, BOX_ID: NEW_BOX, COPY_ID: COPY}
    assert htmlit_deck.layouts(kept) == {TEXT_ID: TEXT_LAYOUT, BOX_ID: FALLBACK_BOX_LAYOUT}


def test_story_for_editing_drops_the_text_boxes_and_boxes():
    assert htmlit_deck.story_for_editing(_hand_story()) == DEMO


# --- rule 4: the tellr-added block, in every served context ------------------------------------------------------------


def test_the_built_deck_carries_the_text_boxes_and_boxes_in_the_block_validated_and_escaped():
    evil = {"kind": "text", "text": "</script><script>alert(1)</script> & more"}
    story = _with(DEMO, added={TEXT_ID: evil, BOX_ID: NEW_BOX, COPY_ID: COPY,
                               "intro/h4": {"kind": "text", "text": "two\nlines"},
                               "intro/h5": {"kind": "box", "text": " padded"}},
                  layout={TEXT_ID: TEXT_LAYOUT, BOX_ID: BOX_LAYOUT, "intro/h4": TEXT_LAYOUT})
    html = htmlit_deck.render(story, "deck.html")
    assert _block(html) == {TEXT_ID: evil, BOX_ID: NEW_BOX, COPY_ID: COPY}, "validated entries only"
    assert html.count("<script>alert(1)</script>") == 0
    layout = _block(html, '<script type="application/json" id="tellr-layout">')
    assert layout == {TEXT_ID: TEXT_LAYOUT, BOX_ID: BOX_LAYOUT}, "the malformed entry's layout is dropped too"


def test_a_topic_preview_the_single_file_and_every_export_document_carry_the_new_kinds():
    story = _hand_story()
    want = {TEXT_ID: TYPED_TEXT, BOX_ID: NEW_BOX, COPY_ID: COPY}
    assert _block(htmlit_deck.render(story, "deck.html")) == want
    for tid in ("intro", "big-picture"):
        assert _block(htmlit_deck.topic_preview(story, tid)) == want, tid
    assert _block(htmlit_deck.single_file_html(story)) == want
    documents = htmlit_deck.export_documents(story)
    assert documents
    for doc in documents:
        assert _block(doc["html"]) == want


# --- save_hand_edits with the new kinds ----------------------------------------------------------------------------


def _save():
    return _fn("save_hand_edits")


def test_an_add_text_box_is_one_save_of_its_entry_and_its_place(app_client):
    app = app_client
    v1 = app.store_via_save_story(_with(DEMO, lines=MY_LINES))
    events0, points0 = _events(app), _save_points(app)
    out = _save()(app.sid, **_hand(layout=[(TEXT_ID, TEXT_LAYOUT)], added=[(TEXT_ID, NEW_TEXT)]), expected_version=v1)
    assert out == {"layout": [{"id": TEXT_ID, "styles": TEXT_LAYOUT}], "added": [{"id": TEXT_ID, "entry": NEW_TEXT}],
                   "deleted": [], "version": v1 + 1}
    loaded = htmlit_deck.load(app.sid)
    assert loaded["version"] == v1 + 1
    assert loaded["story"] == _with(DEMO, lines=MY_LINES, added={TEXT_ID: NEW_TEXT}, layout={TEXT_ID: TEXT_LAYOUT})
    assert [e["object_id"] for e in _events(app)[len(events0):]] == ["intro"]
    assert _save_points(app) == points0


def test_an_add_box_with_the_fallback_look_stores_its_four_look_properties(app_client):
    app = app_client
    v1 = app.store_via_save_story(DEMO)
    out = _save()(app.sid, **_hand(layout=[(BOX_ID, FALLBACK_BOX_LAYOUT)], added=[(BOX_ID, NEW_BOX)]),
                  expected_version=v1)
    assert out["layout"] == [{"id": BOX_ID, "styles": FALLBACK_BOX_LAYOUT}]
    assert out["added"] == [{"id": BOX_ID, "entry": NEW_BOX}]
    assert htmlit_deck.layouts(htmlit_deck.load(app.sid)["story"]) == {BOX_ID: FALLBACK_BOX_LAYOUT}


def test_a_typed_commit_replaces_the_entry_alone_and_an_empty_text_is_kept(app_client):
    """Rule 9: a typed commit inside a text box or box posts one hand edit with ``layout: []``, ``added: [{id, before,
    entry}]`` and ``deleted: []``; the frame saves ``added: [{id, entry}]``. An emptied text box or box stays, as ``""``."""
    app = app_client
    v1 = app.store_via_save_story(_with(DEMO, added={TEXT_ID: NEW_TEXT, BOX_ID: NEW_BOX},
                                        layout={TEXT_ID: TEXT_LAYOUT, BOX_ID: BOX_LAYOUT}))
    out = _save()(app.sid, **_hand(added=[(TEXT_ID, TYPED_TEXT)]), expected_version=v1)
    assert out == {"layout": [], "added": [{"id": TEXT_ID, "entry": TYPED_TEXT}], "deleted": [], "version": v1 + 1}
    out = _save()(app.sid, **_hand(added=[(BOX_ID, TYPED_BOX)]), expected_version=v1 + 1)
    assert out["added"] == [{"id": BOX_ID, "entry": TYPED_BOX}]
    out = _save()(app.sid, **_hand(added=[(TEXT_ID, {"kind": "text", "text": ""})]), expected_version=v1 + 2)
    assert out["added"] == [{"id": TEXT_ID, "entry": {"kind": "text", "text": ""}}]
    story = htmlit_deck.load(app.sid)["story"]
    assert _fn("added")(story) == {TEXT_ID: {"kind": "text", "text": ""}, BOX_ID: TYPED_BOX}
    assert htmlit_deck.layouts(story) == {TEXT_ID: TEXT_LAYOUT, BOX_ID: BOX_LAYOUT}, "typing never moves a layout"


def test_a_typed_commit_inside_a_copy_replaces_the_copy_entry_with_its_new_texts(app_client):
    app = app_client
    v1 = app.store_via_save_story(_with(DEMO, added={COPY_ID: COPY}))
    typed = {**COPY, "texts": {**COPY["texts"], "0": "Cause in seconds"}}
    out = _save()(app.sid, **_hand(added=[(COPY_ID, typed)]), expected_version=v1)
    assert out["added"] == [{"id": COPY_ID, "entry": typed}]
    assert _fn("added")(htmlit_deck.load(app.sid)["story"]) == {COPY_ID: typed}


def test_a_delete_and_a_duplicate_of_text_boxes_and_boxes(app_client):
    app = app_client
    v1 = app.store_via_save_story(_with(DEMO, added={TEXT_ID: TYPED_TEXT, BOX_ID: NEW_BOX},
                                        layout={TEXT_ID: TEXT_LAYOUT, BOX_ID: BOX_LAYOUT}))
    copied = {**BOX_LAYOUT, "left": "535px", "top": "298px", "background-color": "#ff3621"}
    out = _save()(app.sid, **_hand(layout=[(COPY_ID, copied)], added=[(COPY_ID, NEW_BOX)]), expected_version=v1)
    assert out["added"] == [{"id": COPY_ID, "entry": NEW_BOX}] and out["layout"] == [{"id": COPY_ID, "styles": copied}]
    out = _save()(app.sid, **_hand(layout=[(TEXT_ID, None), (BOX_ID, None)], added=[(TEXT_ID, None), (BOX_ID, None)]),
                  expected_version=v1 + 1)
    assert out == {"layout": [{"id": TEXT_ID, "styles": None}, {"id": BOX_ID, "styles": None}],
                   "added": [{"id": TEXT_ID, "entry": None}, {"id": BOX_ID, "entry": None}], "deleted": [],
                   "version": v1 + 2}
    story = htmlit_deck.load(app.sid)["story"]
    assert _fn("added")(story) == {COPY_ID: NEW_BOX}
    assert htmlit_deck.layouts(story) == {COPY_ID: copied}


_REFUSED_IN_A_GESTURE = [
    ("text-not-collapsed", {"kind": "text", "text": "Text  box"}),
    ("text-2001", {"kind": "text", "text": "x" * 2001}),
    ("box-line-break", {"kind": "box", "text": "a\nb"}),
    ("box-control", {"kind": "box", "text": "a\x07"}),
    ("text-not-a-string", {"kind": "text", "text": 7}),
    ("text-extra-key", {"kind": "text", "text": "Text", "class": "icard"}),
    ("box-no-text", {"kind": "box"}),
    ("kind-other", {"kind": "image", "text": ""}),
]


@pytest.mark.parametrize("label, entry", _REFUSED_IN_A_GESTURE, ids=[c[0] for c in _REFUSED_IN_A_GESTURE])
def test_a_malformed_text_box_or_box_refuses_the_whole_gesture_and_writes_nothing(app_client, label, entry):
    app = app_client
    v1 = app.store_via_save_story(_with(DEMO, lines=MY_LINES, layout={STAKES: {"height": "300px"}}))
    before = _everything(app)
    hand = _hand(layout=[(TEXT_ID, TEXT_LAYOUT), ("intro/h2", TEXT_LAYOUT)],
                 added=[(TEXT_ID, NEW_TEXT), ("intro/h2", entry)])
    with pytest.raises(ValueError) as info:
        _save()(app.sid, **hand, expected_version=v1)
    assert str(info.value).strip()
    assert _everything(app) == before


# --- PATCH /api/slides/htmlit/hand with the new kinds ------------------------------------------------------------------


def test_the_route_saves_an_add_text_box_an_add_box_and_a_typed_commit(app_client):
    app = app_client
    v1 = app.store_via_save_story(_with(DEMO, lines=MY_LINES))
    r = _patch(app, {**_hand(layout=[(TEXT_ID, {**TEXT_LAYOUT, "top": "349.6px"})], added=[(TEXT_ID, NEW_TEXT)]),
                     "expected_version": v1})
    assert r.status_code == 200, r.text
    assert r.json() == {"layout": [{"id": TEXT_ID, "styles": TEXT_LAYOUT}], "added": [{"id": TEXT_ID, "entry": NEW_TEXT}],
                        "deleted": [], "version": v1 + 1}
    r = _patch(app, {**_hand(layout=[(BOX_ID, FALLBACK_BOX_LAYOUT)], added=[(BOX_ID, NEW_BOX)]),
                     "expected_version": v1 + 1})
    assert r.status_code == 200, r.text
    r = _patch(app, {**_hand(added=[(BOX_ID, TYPED_BOX)]), "expected_version": v1 + 2})
    assert r.status_code == 200, r.text
    assert r.json() == {"layout": [], "added": [{"id": BOX_ID, "entry": TYPED_BOX}], "deleted": [], "version": v1 + 3}
    story = htmlit_deck.load(app.sid)["story"]
    assert story == _with(DEMO, lines=MY_LINES, added={TEXT_ID: NEW_TEXT, BOX_ID: TYPED_BOX},
                          layout={TEXT_ID: TEXT_LAYOUT, BOX_ID: FALLBACK_BOX_LAYOUT})
    assert _lock_is_free(app.sid)
    served = app.get_file("deck.html")
    assert served.status_code == 200
    assert _block(served.text) == {TEXT_ID: NEW_TEXT, BOX_ID: TYPED_BOX}


_ROUTE_BAD = [b for b in BAD if b[0] in (
    "text-no-text", "text-extra-field", "text-with-copy-fields", "kind-spacer", "text-null", "box-list", "text-2001",
    "text-leading-space", "box-double-space", "text-line-break", "box-bell", "text-line-separator")]


@pytest.mark.parametrize("label, entry", _ROUTE_BAD, ids=[b[0] for b in _ROUTE_BAD])
def test_the_route_answers_a_malformed_text_box_or_box_with_a_400_and_writes_nothing(app_client, label, entry):
    app = app_client
    v1 = app.store_via_save_story(_with(DEMO, lines=MY_LINES))
    before = _everything(app)
    r = _patch(app, {**_hand(added=[(TEXT_ID, entry)]), "expected_version": v1})
    assert r.status_code == 400, r.text
    assert isinstance(r.json()["detail"], str) and r.json()["detail"].strip()
    assert _everything(app) == before
    assert _lock_is_free(app.sid)


def test_a_saved_add_survives_a_model_story_and_shows_in_the_served_deck(app_client):
    app = app_client
    v1 = app.store_via_save_story(_with(DEMO, lines=MY_LINES))
    _save()(app.sid, **_hand(layout=[(TEXT_ID, TEXT_LAYOUT), (BOX_ID, BOX_LAYOUT)],
                             added=[(TEXT_ID, TYPED_TEXT), (BOX_ID, NEW_BOX)]), expected_version=v1)
    stored = htmlit_deck.load(app.sid)["story"]
    answer = dict(copy.deepcopy(DEMO), title="A revised title")
    kept = htmlit_deck.keep_person_edits(answer, stored, pasted=False)
    assert _fn("added")(kept) == {TEXT_ID: TYPED_TEXT, BOX_ID: NEW_BOX}
    assert htmlit_deck.layouts(kept) == {TEXT_ID: TEXT_LAYOUT, BOX_ID: BOX_LAYOUT}
    served = app.get_file("deck.html")
    assert _block(served.text) == {TEXT_ID: TYPED_TEXT, BOX_ID: NEW_BOX}
