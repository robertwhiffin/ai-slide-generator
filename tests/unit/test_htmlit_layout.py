# ruff: noqa: F811 — fixtures are imported, then requested by name.
"""Task 9: a person's moved and resized boxes on an html-it deck, stored on the server (``deck.layout``).

What is pinned here (brief ``task-9-brief.md``, rulings ``task-9-constraints.md`` "Server", Corrections 5, 13, 20):

* ``"layout"`` is a person-edit key; ``LAYOUT_BLOCK_ID == "tellr-layout"``.
* ``layouts(story)``: ``deck.layout`` as ``{id: {prop: value}}``, keeping only string ids with object values, and in
  each only ``translate``, ``width``, ``height`` holding a valid value; an entry left empty is dropped; ``{}`` when
  none; fresh dicts.
* Values: ``translate`` is ``"<x>px <y>px"`` matching ``^(0|-?[1-9][0-9]{0,3})px (0|-?[1-9][0-9]{0,3})px$`` with x in
  -1360..1360 and y in -765..765; ``width`` and ``height`` match ``^([1-9][0-9]{0,3})px$``, width 8..1360, height
  8..765. Whole numbers, canonical: no ``+``, no leading zero, never ``-0``.
* ``with_layout(story, layout_id, styles)``: a deep copy; a dict replaces the whole entry; ``None`` deletes it (the
  last delete removes ``deck.layout``; deleting an absent entry on a topic the deck has returns the story unchanged).
  Refusals are ``ValueError`` in the constraints' order: the id's shape, then ``styles`` ``None`` or a dict, then a
  non-empty dict of known keys with valid string values, and only then (building the deck) the topic.
* The built ``deck.html`` carries ``<script type="application/json" id="tellr-layout">`` after the lines and text
  blocks, all just before ``</head>``, escaped by ``_with_json_block``; the topic preview, the export documents and the
  single file carry it; the runbook never does.
* ``keep_person_edits`` keeps a stored ``deck.layout`` through a model-written story (with or without a ``deck``) and a
  real turn; ``story_for_editing`` strips it; the Story view neither shows nor writes it.
* ``save_layout`` and ``PATCH /api/slides/htmlit/layout`` mirror ``save_text`` and its route: one ``update_slide`` event
  on the topic, the version up by one, no save point, ``{id, styles, version}`` with ``styles`` the stored entry or
  ``None``; 403, 409 (slides deck), 423, 409 (busy), 409 (stale), 409 (no story), 400 (a refusal, ``detail`` the
  refusal's own message), 422 (a missing ``styles``, a non-string value, an id over 200).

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
from src.services.graph.state import scoped
from tests.unit.conftest_graph import graph_env  # noqa: F401 (a fixture)
from tests.unit.test_generation_rollback import (  # noqa: F401  (fixtures)
    OWNER,
    _no_request_id_in_context,
    env,
)
from tests.unit.test_htmlit_routes import _AppClient
from tests.unit.test_htmlit_story_writer import writer_env  # noqa: F401 (a fixture)

FIX = pathlib.Path(__file__).parent / "fixtures" / "htmlit_stories"
DEMO = json.loads((FIX / "demo_example.json").read_text())  # 10 topics
POV = json.loads((FIX / "pov_example.json").read_text())  # 9 topics


# Task 17a (contract C1): every story a turn or a Story view save stores carries its effective deck.builds. A story
# with no field builds as Medium, on big-picture and story.
MEDIUM = {"level": "medium", "topics": ["big-picture", "story"]}


def _medium(story: dict) -> dict:
    """*story* as it is stored after a turn or a Story view save: with exactly the Medium default deck.builds."""
    out = copy.deepcopy(story)
    out.setdefault("deck", {})["builds"] = copy.deepcopy(MEDIUM)
    return out


OPENING = '<script type="application/json" id="tellr-layout">'
URL = "/api/slides/htmlit/layout"
STORY_URL = "/api/slides/htmlit/story"
MY_LINES = {"title/settled": "Mine.", "close/notes": "Also mine."}


@pytest.fixture(autouse=True)
def _fresh_cache():
    htmlit_deck.clear_build_cache()
    yield
    htmlit_deck.clear_build_cache()


def _topic_ids(story=DEMO) -> list:
    return [t.id for t in htmlit_deck.topics(story)]


def _first(story=DEMO) -> str:
    return _topic_ids(story)[0]


def _last(story=DEMO) -> str:
    return _topic_ids(story)[-1]


def _with(story: dict, **deck_keys) -> dict:
    """A copy of *story* with these keys set under ``deck``."""
    out = copy.deepcopy(story)
    out.setdefault("deck", {}).update(copy.deepcopy(deck_keys))
    return out


def _without_deck(story: dict) -> dict:
    out = copy.deepcopy(story)
    out.pop("deck", None)
    return out


def _escaped(found) -> str:
    """The block body ``_with_json_block`` writes: sorted, non-ASCII kept, ``<``, ``>``, ``&`` escaped."""
    return (json.dumps(found, ensure_ascii=False, sort_keys=True)
            .replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026"))


def _block_body(html: str) -> str:
    """The raw text of the one ``tellr-layout`` block, which sits before the first ``</head>``."""
    assert html.count('id="tellr-layout"') == 1, "exactly one layout block"
    assert html.count(OPENING) == 1
    start = html.index(OPENING) + len(OPENING)
    end = html.index("</script>", start)
    assert html[end + len("</script>"):].startswith("</head>"), "the layout block is the last before </head>"
    return html[start:end]


def _block_map(html: str) -> dict:
    body = _block_body(html)
    assert "<" not in body and ">" not in body and "&" not in body
    return json.loads(body)


# --- the constants ----------------------------------------------------------------------


def test_layout_is_a_person_edit_key_and_the_block_id_is_the_brief_s():
    assert "layout" in htmlit_deck.PERSON_EDIT_KEYS
    assert htmlit_deck.PERSON_EDIT_KEYS.index("layout") == htmlit_deck.PERSON_EDIT_KEYS.index("text") + 1
    assert htmlit_deck.LAYOUT_BLOCK_ID == "tellr-layout"


# --- layouts -------------------------------------------------------------------------------


@pytest.mark.parametrize("story", [
    None, "a string", [1, 2], {}, {"deck": None}, {"deck": "x"}, {"deck": {}}, {"deck": {"layout": None}},
    {"deck": {"layout": ["title/0"]}}, {"deck": {"layout": "title/0"}}, {"deck": {"layout": {}}},
], ids=["none", "str", "list", "empty", "deck-none", "deck-str", "no-layout", "layout-none", "layout-list",
        "layout-str", "layout-empty"])
def test_layouts_is_empty_when_there_is_no_layout_map(story):
    assert htmlit_deck.layouts(story) == {}


# Values each property refuses (the deck's regexes and ranges, which the server shares).
BAD_TRANSLATES = [
    "12.5px 0px", "0px 12.5px", "+5px 0px", "05px 0px", "0px 05px", "-0px 0px", "0px -0px", "1361px 0px",
    "-1361px 0px", "0px 766px", "0px -766px", "10000px 0px", "40px", "40px 0px 0px", "40px  0px", " 40px 0px",
    "40px 0px ", "40px 0px\n", "40 0", "40px,0px", "1e2px 0px", "40em 0px", "40PX 0PX", "", "</script>",
]
BAD_WIDTHS = ["7px", "0px", "-10px", "1361px", "12.5px", "+10px", "010px", "10", "10em", "", " 10px", "10px\n",
              "</script>"]
BAD_HEIGHTS = ["7px", "0px", "766px", "1361px", "12.5px", "+10px", "010px", "10", "", "</script>"]


def test_layouts_keeps_only_the_three_properties_with_valid_values_as_fresh_dicts():
    story = {"deck": {"layout": {
        "title/0": {"translate": "40px -20px", "width": "300px", "height": "200px"},
        "title/1": {"translate": "0px 0px", "color": "red", "margin-right": "5px"},  # Task 16b: left is now kept
        "title/2": {"translate": "12.5px 0px", "height": "8px"},
        "title/3": {"width": "1361px", "height": 300},
        "title/4": {"color": "red"},
        "title/5": {},
        "title/6": "40px 0px",
        "title/7": ["40px 0px"],
        "title/8": None,
        7: {"translate": "1px 1px"},
        "title/9": {"translate": "-1360px 765px", "width": "1360px", "height": "765px"},
        "title/10": {"translate": "1360px -765px", "width": "8px", "height": "8px"},
    }}}
    before = copy.deepcopy(story)
    found = htmlit_deck.layouts(story)
    assert found == {
        "title/0": {"translate": "40px -20px", "width": "300px", "height": "200px"},
        "title/1": {"translate": "0px 0px"},
        "title/2": {"height": "8px"},
        "title/9": {"translate": "-1360px 765px", "width": "1360px", "height": "765px"},
        "title/10": {"translate": "1360px -765px", "width": "8px", "height": "8px"},
    }
    found["title/0"]["translate"] = "changed"
    assert story == before, "layouts returns fresh entries"


@pytest.mark.parametrize("prop, bad", [("translate", v) for v in BAD_TRANSLATES]
                         + [("width", v) for v in BAD_WIDTHS] + [("height", v) for v in BAD_HEIGHTS])
def test_layouts_drops_a_value_out_of_shape_or_range(prop, bad):
    story = {"deck": {"layout": {"title/0": {prop: bad, "height" if prop != "height" else "width": "100px"},
                                 "title/1": {prop: bad}}}}
    other = "height" if prop != "height" else "width"
    assert htmlit_deck.layouts(story) == {"title/0": {other: "100px"}}


# --- with_layout: what it stores ------------------------------------------------------------

CARD = "big-picture/1.0.1"     # the big picture's signal card, a box in the demo deck


def test_with_layout_sets_one_entry_and_leaves_the_rest_of_the_story():
    styles = {"translate": "40px -20px", "width": "300px", "height": "250px"}
    before = copy.deepcopy(DEMO)
    out = htmlit_deck.with_layout(DEMO, CARD, styles)
    assert out == _with(DEMO, layout={CARD: styles})
    assert DEMO == before, "the input story is not changed"
    assert htmlit_deck.check_story(out).ok
    out["deck"]["layout"][CARD]["translate"] = "changed"
    styles["width"] = "changed"
    assert DEMO == before, "the copy is deep"
    assert htmlit_deck.with_layout(DEMO, CARD, {"translate": "40px -20px"})["deck"]["layout"] == {
        CARD: {"translate": "40px -20px"}}, "the stored entry does not share the caller's dict"


def test_with_layout_keeps_the_other_deck_keys_including_lines_and_text():
    text = {f"{_first()}/0": {"old": "Old.", "text": "New."}}
    stored = _with(DEMO, lines=MY_LINES, text=text)
    out = htmlit_deck.with_layout(stored, CARD, {"height": "300px"})
    assert out == _with(DEMO, lines=MY_LINES, text=text, layout={CARD: {"height": "300px"}})


def test_a_dict_replaces_the_whole_entry():
    one = htmlit_deck.with_layout(DEMO, CARD, {"translate": "10px 10px", "width": "300px"})
    two = htmlit_deck.with_layout(one, CARD, {"height": "200px"})
    assert two == _with(DEMO, layout={CARD: {"height": "200px"}})


def test_two_entries_live_side_by_side_and_each_none_deletes_its_own():
    a, b = CARD, f"{_last()}/1.2"
    both = htmlit_deck.with_layout(htmlit_deck.with_layout(DEMO, a, {"translate": "1px 2px"}), b, {"width": "9px"})
    assert both == _with(DEMO, layout={a: {"translate": "1px 2px"}, b: {"width": "9px"}})
    one_left = htmlit_deck.with_layout(both, a, None)
    assert one_left == _with(DEMO, layout={b: {"width": "9px"}})
    none_left = htmlit_deck.with_layout(one_left, b, None)
    assert "layout" not in none_left["deck"], "the last delete drops the map"
    assert none_left == DEMO


def test_none_for_an_absent_entry_on_a_topic_the_deck_has_returns_the_story_unchanged():
    assert htmlit_deck.with_layout(DEMO, CARD, None) == DEMO
    assert "layout" not in htmlit_deck.with_layout(DEMO, CARD, None).get("deck", {})
    stored = _with(DEMO, lines=MY_LINES, layout={f"{_last()}/0": {"width": "100px"}})
    assert htmlit_deck.with_layout(stored, CARD, None) == stored
    story = _without_deck(DEMO)
    assert htmlit_deck.with_layout(story, f"{_first(story)}/0", None) == story


def test_values_at_the_limits_are_accepted():
    tid = f"{_first()}/" + ".".join(["999"] * 16)
    for styles in ({"translate": "1360px 765px", "width": "1360px", "height": "765px"},
                   {"translate": "-1360px -765px", "width": "8px", "height": "8px"},
                   {"translate": "0px 0px"}, {"translate": "0px -1px"}, {"translate": "-9px 0px"}):
        out = htmlit_deck.with_layout(DEMO, tid, styles)
        assert out["deck"]["layout"] == {tid: styles}


def test_with_layout_on_a_story_with_no_deck_adds_one():
    story = _without_deck(DEMO)
    tid = f"{_first(story)}/0"
    out = htmlit_deck.with_layout(story, tid, {"translate": "3px 4px"})
    expected = copy.deepcopy(story)
    expected["deck"] = {"layout": {tid: {"translate": "3px 4px"}}}
    assert out == expected
    assert "deck" not in story


def test_the_path_is_not_checked_against_the_markup():
    """As Task 7: the server keys an entry by its structural path; the deck skips one that is no longer a box."""
    tid = f"{_first()}/999.999.999"
    assert htmlit_deck.with_layout(DEMO, tid, {"width": "100px"})["deck"]["layout"] == {tid: {"width": "100px"}}


# --- with_layout: every refusal ------------------------------------------------------------------

_OK = {"translate": "40px 0px"}

# (label, layout_id, styles), in the constraints' order. ``{T}`` is the first topic id.
REFUSED_BEFORE_THE_BUILD = [
    ("1-id-none", None, _OK),
    ("1-id-int", 7, _OK),
    ("1-id-empty", "", _OK),
    ("1-id-topic-only", "{T}", _OK),
    ("1-id-no-path", "{T}/", _OK),
    ("1-id-word-path", "{T}/settled", _OK),
    ("1-id-trailing-dot", "{T}/0.", _OK),
    ("1-id-four-digits", "{T}/1000", _OK),
    ("1-id-seventeen-steps", "{T}/" + ".".join(["0"] * 17), _OK),
    ("1-id-trailing-newline", "{T}/0\n", _OK),
    ("1-id-two-slashes", "{T}/0/1", _OK),
    ("1-id-topic-81-chars", "a" * 81 + "/0", _OK),
    ("2-styles-str", "{T}/0", "40px 0px"),
    ("2-styles-list", "{T}/0", [["translate", "40px 0px"]]),
    ("2-styles-int", "{T}/0", 5),
    ("2-styles-true", "{T}/0", True),
    ("3-empty-dict", "{T}/0", {}),
    ("3-unknown-property", "{T}/0", {"color": "red"}),
    ("3-unknown-with-known", "{T}/0", {"translate": "40px 0px", "transform": "none"}),
    ("3-margin-right", "{T}/0", {"margin-right": "10px"}),  # Task 16b: left is accepted now; margins stay derived
    ("3-non-string-int", "{T}/0", {"width": 300}),
    ("3-non-string-none", "{T}/0", {"translate": None}),
    ("3-non-string-list", "{T}/0", {"translate": ["40px", "0px"]}),
    ("3-non-string-key", "{T}/0", {1: "40px 0px"}),
] + [
    (f"3-translate-{i}", "{T}/0", {"translate": v}) for i, v in enumerate(BAD_TRANSLATES)
] + [
    (f"3-width-{i}", "{T}/0", {"width": v}) for i, v in enumerate(BAD_WIDTHS)
] + [
    (f"3-height-{i}", "{T}/0", {"height": v}) for i, v in enumerate(BAD_HEIGHTS)
] + [
    ("3-a-bad-value-beside-good-ones", "{T}/0", {"translate": "40px 0px", "width": "300px", "height": "12.5px"}),
]
# Refusal 4: a well-formed id whose topic the deck lacks (for a set and for a delete).
REFUSED_BY_THE_DECK = [
    ("4-unknown-topic", "nope/0", _OK),
    ("4-unknown-topic-deep", "not-a-topic/1.2.3", _OK),
    ("4-topic-case-differs", "{T_UPPER}/0", _OK),
    ("4-unknown-topic-delete", "nope/0", None),
]


def _fill(value, story=DEMO):
    if isinstance(value, str):
        first = _first(story)
        return value.replace("{T_UPPER}", first.upper()).replace("{T}", first)
    return value


@pytest.mark.parametrize("label, layout_id, styles", REFUSED_BEFORE_THE_BUILD + REFUSED_BY_THE_DECK,
                         ids=[c[0] for c in REFUSED_BEFORE_THE_BUILD + REFUSED_BY_THE_DECK])
@pytest.mark.parametrize("base", ["plain", "with-edits"])
def test_with_layout_refuses_and_leaves_the_input_story_unchanged(label, layout_id, styles, base):
    first = _first()
    assert first.upper() != first, "the case test needs a lower-case topic id"
    story = DEMO if base == "plain" else _with(
        DEMO, lines=MY_LINES, layout={f"{first}/0": {"translate": "5px 5px"}})
    before = copy.deepcopy(story)
    with pytest.raises(ValueError) as info:
        htmlit_deck.with_layout(story, _fill(layout_id), copy.deepcopy(styles))
    assert isinstance(str(info.value), str) and str(info.value).strip(), "a plain message"
    assert story == before


@pytest.mark.parametrize("label, layout_id, styles", REFUSED_BEFORE_THE_BUILD,
                         ids=[c[0] for c in REFUSED_BEFORE_THE_BUILD])
def test_a_refused_id_or_value_is_refused_before_the_deck_is_built(monkeypatch, label, layout_id, styles):
    """The constraints' order: the id's shape and the styles are checked before the topic, which builds the deck.
    The topic here is one the deck lacks, so a check made in the wrong order would still refuse, but only after the
    build."""
    tid = _fill(layout_id)
    if isinstance(tid, str) and "/" in tid and tid.split("/", 1)[0] == _first():
        tid = "nope/" + tid.split("/", 1)[1]

    def _no_build(*args, **kwargs):
        raise AssertionError("the deck was built before the value was checked")

    monkeypatch.setattr(htmlit_deck, "render", _no_build)
    monkeypatch.setattr(htmlit_deck, "topics", _no_build)
    with pytest.raises(ValueError):
        htmlit_deck.with_layout(DEMO, tid, styles)


def test_the_id_pattern_refuses_a_trailing_newline_through_fullmatch():
    with pytest.raises(ValueError):
        htmlit_deck.with_layout(DEMO, f"{_first()}/0\n", _OK)


# --- the built deck carries the block ----------------------------------------------------------


def test_a_story_with_no_layout_builds_no_block():
    for story in (DEMO, _with(DEMO, lines=MY_LINES), _with(DEMO, layout={}),
                  _with(DEMO, layout={"title/0": {"color": "red"}, "title/1": {"width": "1px"}})):
        assert 'id="tellr-layout"' not in htmlit_deck.render(story, "deck.html"), story.get("deck", {}).keys()


def test_the_built_deck_is_the_plain_deck_with_the_block_just_before_head_end():
    plain = htmlit_deck.render(DEMO, "deck.html")
    found = {CARD: {"translate": "40px -20px", "height": "300px"}, f"{_last()}/1.2": {"width": "100px"}}
    built = htmlit_deck.render(_with(DEMO, layout=found), "deck.html")
    at = plain.index("</head>")
    assert built == plain[:at] + OPENING + _escaped(found) + "</script>" + plain[at:]
    assert _block_map(built) == found


def test_the_block_carries_what_layouts_keeps_not_the_raw_map():
    # Task 16b: "left" is a layout property now, so the dropped one is a derived property, never stored
    raw = {CARD: {"translate": "40px 0px", "color": "red", "width": "12.5px"}, "x/1": {"margin-right": "1px"},
           "x/2": "no"}
    built = htmlit_deck.render(_with(DEMO, layout=raw), "deck.html")
    assert _block_map(built) == {CARD: {"translate": "40px 0px"}}


def test_the_lines_text_and_layout_blocks_sit_in_head_in_that_order():
    lines_found = {"title/settled": "Mine."}
    text_found = {f"{_first()}/0": {"old": "Old.", "text": "New."}}
    layout_found = {CARD: {"width": "300px"}}
    plain = htmlit_deck.render(DEMO, "deck.html")
    built = htmlit_deck.render(_with(DEMO, lines=lines_found, text=text_found, layout=layout_found), "deck.html")
    # Task 17b S10: the title topic is whole at every level, so its one line is both its settled and whole line.
    lines_block = {"title/settled": "Mine.", "title/whole": "Mine."}
    blocks = (f'<script type="application/json" id="tellr-lines">{_escaped(lines_block)}</script>'
              f'<script type="application/json" id="tellr-text">{_escaped(text_found)}</script>'
              + OPENING + _escaped(layout_found) + "</script>")
    at = plain.index("</head>")
    assert built == plain[:at] + blocks + plain[at:]


def test_with_layout_block_inserts_before_the_first_head_end_and_escapes_markup():
    """The escape through the block function itself: with_layout and layouts never let ``</script>`` through, so the
    block function is given a map that bypasses both."""
    found = {"a/0": {"translate": "</script><script>alert(1)</script>"},
             "</script><!--": {"width": "a < b && c > d"}}
    html = "<html><head><title>x</title></head><body></head></body></html>"
    assert htmlit_deck._with_layout_block(html, {}) == html
    out = htmlit_deck._with_layout_block(html, found)
    assert out == "<html><head><title>x</title>" + OPENING + _escaped(found) + "</script></head><body></head></body></html>"
    body = out[out.index(OPENING) + len(OPENING):out.index("</script></head>")]
    assert "<" not in body and ">" not in body and "&" not in body
    assert json.loads(body) == found
    with pytest.raises(ValueError):
        htmlit_deck._with_layout_block("<html><body>no head end</body></html>", found)
    assert htmlit_deck._with_layout_block("<html><body>no head end</body></html>", {}) == (
        "<html><body>no head end</body></html>")


def test_a_stored_map_with_markup_in_an_id_cannot_close_the_block():
    """A stored map that never went through with_layout: whatever layouts keeps is written escaped, and no script is
    added to the deck."""
    evil = "</script><script>alert(1)</script><!--"
    stored = _with(DEMO, layout={evil: {"translate": "1px 1px"}, CARD: {"translate": "</script>", "width": "100px"}})
    built = htmlit_deck.render(stored, "deck.html")
    body = _block_body(built)
    assert "<" not in body and ">" not in body and "&" not in body
    assert json.loads(body) == htmlit_deck.layouts(stored)
    assert htmlit_deck.layouts(stored)[CARD] == {"width": "100px"}
    assert built.count("<script>alert(1)</script>") == 0
    assert htmlit_deck.render(DEMO, "deck.html").count("<script") == built.count("<script") - 1


def test_the_runbook_never_carries_the_block():
    stored = _with(DEMO, layout={CARD: {"translate": "1px 1px"}})
    runbook = htmlit_deck.render(stored, "runbook.html")
    assert "tellr-layout" not in runbook
    assert runbook == htmlit_deck.render(DEMO, "runbook.html")


# --- the files built from the deck carry the block ------------------------------------------------


def _stored_with_layout():
    found = {CARD: {"translate": "40px -20px", "height": "300px"}, f"{_last()}/1.0": {"width": "200px"}}
    return _with(DEMO, layout=found), found


def test_the_topic_preview_carries_the_block():
    story, found = _stored_with_layout()
    for tid in (_first(), "big-picture", _last()):
        assert _block_map(htmlit_deck.topic_preview(story, tid)) == found
    assert 'id="tellr-layout"' not in htmlit_deck.topic_preview(DEMO, _first())


def test_every_export_document_carries_the_block():
    story, found = _stored_with_layout()
    documents = htmlit_deck.export_documents(story)
    assert len(documents) == len(_topic_ids())
    for doc in documents:
        assert _block_map(doc["html"]) == found
    for doc in htmlit_deck.export_documents(DEMO):
        assert 'id="tellr-layout"' not in doc["html"]


def test_the_single_file_carries_the_block():
    story, found = _stored_with_layout()
    assert _block_map(htmlit_deck.single_file_html(story)) == found
    assert _block_map(htmlit_deck.render(story, htmlit_deck.SINGLE_FILE_NAME)) == found
    assert 'id="tellr-layout"' not in htmlit_deck.single_file_html(DEMO)


# --- a model never changes a person's layout ----------------------------------------------------

MY_LAYOUT = {CARD: {"translate": "40px -20px", "width": "300px"}}
MY_TEXT = {"title/0": {"old": "The slide's words.", "text": "My own words."}}


def test_keep_person_edits_puts_the_stored_layout_back_over_a_model_story_that_drops_it():
    stored = _with(DEMO, lines=MY_LINES, text=MY_TEXT, layout=MY_LAYOUT)
    answer = dict(copy.deepcopy(DEMO), title="A revised title")
    answer0 = copy.deepcopy(answer)
    kept = htmlit_deck.keep_person_edits(answer, stored, pasted=False)
    assert kept == _with(answer, lines=MY_LINES, text=MY_TEXT, layout=MY_LAYOUT)
    assert answer == answer0


def test_a_model_story_s_own_layout_is_replaced_by_the_stored_one_or_dropped():
    stored = _with(DEMO, layout=MY_LAYOUT)
    answer = _with(DEMO, layout={CARD: {"translate": "1px 1px"}, f"{_last()}/1": {"width": "9px"}})
    assert htmlit_deck.keep_person_edits(answer, stored, pasted=False) == _with(DEMO, layout=MY_LAYOUT)
    assert htmlit_deck.keep_person_edits(answer, copy.deepcopy(DEMO), pasted=False) == DEMO
    assert htmlit_deck.keep_person_edits(answer, None, pasted=False) == DEMO


def test_a_model_story_with_no_deck_keeps_the_stored_layout():
    """Correction 13: a story with no ``deck`` keeps the stored ``deck.layout``."""
    answer = _without_deck(DEMO)
    kept = htmlit_deck.keep_person_edits(answer, _with(DEMO, layout=MY_LAYOUT), pasted=False)
    expected = copy.deepcopy(answer)
    expected["deck"] = {"layout": MY_LAYOUT}
    assert kept == expected
    kept = htmlit_deck.keep_person_edits(answer, _with(DEMO, lines=MY_LINES, layout=MY_LAYOUT), pasted=False)
    expected["deck"] = {"lines": MY_LINES, "layout": MY_LAYOUT}
    assert kept == expected


def test_story_for_editing_drops_the_layout():
    stored = _with(DEMO, lines=MY_LINES, text=MY_TEXT, layout=MY_LAYOUT)
    before = copy.deepcopy(stored)
    assert htmlit_deck.story_for_editing(stored) == DEMO
    assert stored == before


def test_a_turn_keeps_the_stored_layout_over_the_model_s_and_when_the_model_leaves_it_out(writer_env):
    """A chat turn rewrites the story; the person's moved and resized boxes survive it (no monkeypatch)."""
    layout = {f"{_first(POV)}/0": {"translate": "12px 34px"}}
    writer_env.store(_with(POV, lines=MY_LINES, layout=layout))
    # Task 15: lower-case marker titles, because "MK-REVISED" reads as unexpanded acronyms and now retries.
    revised = _with(dict(copy.deepcopy(POV), title="Revised title"),
                    layout={f"{_first(POV)}/0": {"translate": "99px 99px"}})
    run = writer_env.run(answers=[{"story": copy.deepcopy(revised)}], intent="edit")
    assert run.model_calls == 1
    assert run.updates == {"htmlit_saved": scoped(run.turn_id, True)}
    stored = htmlit_deck.load(run.session_id)
    expected = _medium(htmlit_deck.with_product_docs(copy.deepcopy(revised)))
    expected["deck"]["layout"] = layout
    expected["deck"]["lines"] = MY_LINES
    assert stored["version"] == 2 and stored["story"] == expected

    left_out = dict(copy.deepcopy(POV), title="Revised title again")
    run = writer_env.run(answers=[{"story": copy.deepcopy(left_out)}], intent="edit")
    assert run.model_calls == 1
    stored = htmlit_deck.load(run.session_id)
    expected = _medium(htmlit_deck.with_product_docs(copy.deepcopy(left_out)))
    expected["deck"]["layout"] = layout
    expected["deck"]["lines"] = MY_LINES
    assert stored["version"] == 3 and stored["story"] == expected


# --- save_layout ---------------------------------------------------------------------------------------


@pytest.fixture
def app_client(env, monkeypatch):  # noqa: F811
    app = _AppClient(env, monkeypatch)
    # The layout route lives in slides.py, beside the text route, so the permission check is slides.py's own name.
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


def _set_deck_row(app, **values):
    from src.database.models import SessionSlideDeck

    db = app.env.factory()
    try:
        row = db.query(SessionSlideDeck).filter(SessionSlideDeck.session_id == app.env.pk(app.sid)).one()
        for k, v in values.items():
            setattr(row, k, v)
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


def _one_event(app, actor_sid, topic):
    return [{
        "operation": "update_slide", "object_type": "deck", "object_id": topic,
        "actor_session_id": app.env.pk(actor_sid), "root_session_id": app.env.pk(app.sid),
        "graph_release_id": app.env.session_row(actor_sid)["graph_release_id"],
    }]


def _lock_is_free(sid):
    manager = get_session_manager()
    free = manager.acquire_session_lock(sid)
    if free:
        manager.release_session_lock(sid)
    return free


def test_save_layout_stores_the_entry_bumps_the_version_and_records_one_event(app_client):
    app = app_client
    stored = _with(DEMO, lines=MY_LINES)
    v1 = app.store_via_save_story(stored)
    _set_deck_row(app, title="MK-DECK-ROW-TITLE", slide_count=99, deck_json=json.dumps({"keep": True}))
    deck0, events0, points0 = app.env.deck_row(app.sid), _events(app), _save_points(app)

    styles = {"translate": "40px -20px", "height": "300px"}
    out = htmlit_deck.save_layout(app.sid, CARD, styles, expected_version=v1)

    assert out == {"id": CARD, "styles": styles, "version": v1 + 1}
    loaded = htmlit_deck.load(app.sid)
    assert loaded["version"] == v1 + 1
    assert loaded["story"] == _with(stored, layout={CARD: styles})
    assert _events(app)[len(events0):] == _one_event(app, app.sid, "big-picture")
    assert _save_points(app) == points0, "a layout makes no save point"
    assert app.env.deck_row(app.sid) == deck0, "the deck row's title, count and blob are not touched"


def test_a_second_save_replaces_the_entry_and_none_deletes_it(app_client):
    app = app_client
    v1 = app.store_via_save_story(DEMO)
    htmlit_deck.save_layout(app.sid, CARD, {"translate": "1px 2px", "width": "300px"}, expected_version=v1)
    out = htmlit_deck.save_layout(app.sid, CARD, {"height": "250px"}, expected_version=v1 + 1)
    assert out == {"id": CARD, "styles": {"height": "250px"}, "version": v1 + 2}
    assert htmlit_deck.load(app.sid)["story"] == _with(DEMO, layout={CARD: {"height": "250px"}})

    events0 = _events(app)
    out = htmlit_deck.save_layout(app.sid, CARD, None, expected_version=v1 + 2)
    assert out == {"id": CARD, "styles": None, "version": v1 + 3}
    assert htmlit_deck.load(app.sid)["story"] == DEMO
    assert _events(app)[len(events0):] == _one_event(app, app.sid, "big-picture")


def test_save_layout_with_no_expected_version_saves(app_client):
    app = app_client
    v1 = app.store_via_save_story(DEMO)
    assert htmlit_deck.save_layout(app.sid, CARD, {"width": "100px"}, expected_version=None) == {
        "id": CARD, "styles": {"width": "100px"}, "version": v1 + 1}


def test_save_layout_with_a_stale_version_raises_and_writes_nothing(app_client):
    app = app_client
    v1 = app.store_via_save_story(_with(DEMO, layout=MY_LAYOUT))
    before = _everything(app)
    for stale in (v1 - 1, v1 + 1):
        with pytest.raises(VersionConflictError):
            htmlit_deck.save_layout(app.sid, CARD, {"width": "100px"}, expected_version=stale)
    assert _everything(app) == before


@pytest.mark.parametrize("label, layout_id, styles", REFUSED_BEFORE_THE_BUILD + REFUSED_BY_THE_DECK,
                         ids=[c[0] for c in REFUSED_BEFORE_THE_BUILD + REFUSED_BY_THE_DECK])
def test_save_layout_passes_on_with_layout_s_refusal_and_writes_nothing(app_client, label, layout_id, styles):
    app = app_client
    stored = _with(DEMO, lines=MY_LINES, layout=MY_LAYOUT)
    v1 = app.store_via_save_story(stored)
    before = _everything(app)
    tid = _fill(layout_id)
    with pytest.raises(ValueError) as own:
        htmlit_deck.with_layout(copy.deepcopy(stored), tid, copy.deepcopy(styles))
    with pytest.raises(ValueError) as info:
        htmlit_deck.save_layout(app.sid, tid, copy.deepcopy(styles), expected_version=v1)
    assert str(info.value) == str(own.value), "with_layout's own message"
    assert _everything(app) == before


def test_a_layout_the_story_check_refuses_raises_and_writes_nothing(app_client, monkeypatch):
    app = app_client
    v1 = app.store_via_save_story(DEMO)
    before = _everything(app)
    monkeypatch.setattr(htmlit_deck, "check_story",
                        lambda story: htmlit_deck.StoryCheck(errors=["refused"], gaps=[]))
    with pytest.raises(ValueError) as info:
        htmlit_deck.save_layout(app.sid, CARD, {"width": "100px"}, expected_version=v1)
    assert isinstance(str(info.value), str) and str(info.value).strip()
    assert _everything(app) == before


def test_save_layout_on_a_session_with_no_story_or_no_deck_row_raises_not_built(app_client):
    app = app_client
    with pytest.raises(htmlit_deck.HtmlitStoryNotBuiltError):
        htmlit_deck.save_layout(app.sid, CARD, {"width": "100px"}, expected_version=None)
    assert htmlit_deck.load(app.sid) is None and app.env.deck_row(app.sid) is None

    v1 = app.store(DEMO)  # the story row alone, no deck row
    before = _everything(app)
    with pytest.raises(htmlit_deck.HtmlitStoryNotBuiltError):
        htmlit_deck.save_layout(app.sid, CARD, {"width": "100px"}, expected_version=v1)
    assert _everything(app) == before


def test_a_contributor_s_layout_writes_the_owner_s_row_and_is_attributed_to_the_contributor(app_client):
    app = app_client
    v1 = app.store_via_save_story(DEMO)
    contrib = app.env.contributor(app.sid)
    events0 = _events(app)
    out = htmlit_deck.save_layout(contrib, CARD, {"translate": "5px 6px"}, expected_version=v1)
    assert out == {"id": CARD, "styles": {"translate": "5px 6px"}, "version": v1 + 1}
    rows = _story_rows(app)
    assert [(sid, version) for sid, version, _ in rows] == [(app.env.pk(app.sid), v1 + 1)], "one row, the owner's"
    assert rows[0][2] == _with(DEMO, layout={CARD: {"translate": "5px 6px"}})
    assert app.env.deck_row(contrib) is None
    assert _events(app)[len(events0):] == _one_event(app, contrib, "big-picture")


# --- PATCH /api/slides/htmlit/layout --------------------------------------------------------------------


def _patch(app, body, sid=None):
    return app.client.patch(URL, json={"session_id": sid or app.sid, **body})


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


def test_the_route_is_save_htmlit_layout_on_patch_htmlit_layout():
    from src.api.routes import slides

    routes = [r for r in slides.router.routes if getattr(r, "path", "").endswith("/htmlit/layout")]
    assert [(sorted(r.methods), r.endpoint.__name__) for r in routes] == [(["PATCH"], "save_htmlit_layout")]


def test_the_route_saves_the_layout_and_the_served_deck_carries_it(app_client):
    app = app_client
    v1 = app.store_via_save_story(_with(DEMO, lines=MY_LINES))
    events0, points0 = _events(app), _save_points(app)
    styles = {"translate": "40px -20px", "width": "300px", "height": "250px"}

    r = _patch(app, {"id": CARD, "styles": styles, "expected_version": v1})
    assert r.status_code == 200, r.text
    assert r.json() == {"id": CARD, "styles": styles, "version": v1 + 1}
    assert app.permission_calls[-1] == (app.sid, PermissionLevel.CAN_EDIT)
    loaded = htmlit_deck.load(app.sid)
    assert loaded["version"] == v1 + 1
    assert loaded["story"] == _with(DEMO, lines=MY_LINES, layout={CARD: styles})
    assert _events(app)[len(events0):] == _one_event(app, app.sid, "big-picture")
    assert _save_points(app) == points0
    assert _lock_is_free(app.sid), "the session lock was released"

    served = app.get_file("deck.html")
    assert served.status_code == 200
    assert _block_map(served.text) == {CARD: styles}


def test_the_route_deletes_on_null_styles_and_answers_null(app_client):
    app = app_client
    v1 = app.store_via_save_story(_with(DEMO, layout=MY_LAYOUT))
    r = _patch(app, {"id": CARD, "styles": None, "expected_version": v1})
    assert r.status_code == 200, r.text
    assert r.json() == {"id": CARD, "styles": None, "version": v1 + 1}
    assert htmlit_deck.load(app.sid)["story"] == DEMO
    assert 'id="tellr-layout"' not in app.get_file("deck.html").text


def test_the_route_without_edit_permission_is_a_403_before_anything_else(app_client, monkeypatch):
    app = app_client
    v1 = app.store_via_save_story(DEMO)
    before = _everything(app)
    _refuse_permission(monkeypatch)
    _refuse_editing_lock(monkeypatch)
    r = _patch(app, {"id": CARD, "styles": {"width": "100px"}, "expected_version": v1})
    assert r.status_code == 403, r.text
    other = app.env.new_session(created_by=OWNER, title="MK-SLIDES")
    assert _patch(app, {"id": CARD, "styles": {"width": "100px"}}, sid=other).status_code == 403
    assert _everything(app) == before


def test_the_route_on_a_slides_deck_is_a_409_before_the_editing_lock(app_client, monkeypatch):
    app = app_client
    assert htmlit_deck.session_kind(app.sid) == "slides"
    events0 = _events(app)
    _refuse_editing_lock(monkeypatch)
    r = _patch(app, {"id": CARD, "styles": {"width": "100px"}})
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
        r = _patch(app, {"id": CARD, "styles": {"width": "100px"}, "expected_version": v1})
    finally:
        manager.release_session_lock(app.sid)
    assert r.status_code == 423, r.text
    assert _everything(app) == before


def test_the_route_while_the_session_is_busy_is_a_409_and_writes_nothing(app_client):
    app = app_client
    v1 = app.store_via_save_story(DEMO)
    before = _everything(app)
    manager = get_session_manager()
    assert manager.acquire_session_lock(app.sid) is True  # someone else's turn is running
    try:
        r = _patch(app, {"id": CARD, "styles": {"width": "100px"}, "expected_version": v1})
        assert r.status_code == 409, r.text
        assert manager.acquire_session_lock(app.sid) is False, "the route never released a lock it did not take"
    finally:
        manager.release_session_lock(app.sid)
    assert _everything(app) == before


def test_the_route_with_a_stale_version_is_a_409_and_writes_nothing(app_client):
    app = app_client
    v1 = app.store_via_save_story(DEMO)
    before = _everything(app)
    r = _patch(app, {"id": CARD, "styles": {"width": "100px"}, "expected_version": v1 - 1})
    assert r.status_code == 409, r.text
    assert _everything(app) == before
    assert _lock_is_free(app.sid), "the lock is released after a conflict"


def test_the_route_on_an_html_it_deck_with_no_story_is_a_409(app_client):
    app = app_client
    _make_htmlit_kind_without_story(app)
    r = _patch(app, {"id": CARD, "styles": {"width": "100px"}})
    assert r.status_code == 409, r.text
    assert r.json()["detail"] == "This deck has no html-it story yet."
    assert htmlit_deck.load(app.sid) is None and app.env.deck_row(app.sid) is None
    assert _lock_is_free(app.sid)


# Refusals the route's body model lets through to ``with_layout`` (a string id within 200, styles null or a dict of
# string values).
_ROUTE_REFUSALS = [c for c in REFUSED_BEFORE_THE_BUILD + REFUSED_BY_THE_DECK
                   if isinstance(c[1], str) and len(c[1]) <= 200
                   and (c[2] is None or (isinstance(c[2], dict) and all(isinstance(k, str) and isinstance(v, str)
                                                                         for k, v in c[2].items())))]


@pytest.mark.parametrize("label, layout_id, styles", _ROUTE_REFUSALS, ids=[c[0] for c in _ROUTE_REFUSALS])
def test_the_route_answers_a_refusal_with_a_400_and_its_message_and_writes_nothing(
    app_client, label, layout_id, styles
):
    app = app_client
    stored = _with(DEMO, lines=MY_LINES, layout=MY_LAYOUT)
    v1 = app.store_via_save_story(stored)
    before = _everything(app)
    tid = _fill(layout_id)
    with pytest.raises(ValueError) as own:
        htmlit_deck.with_layout(copy.deepcopy(stored), tid, copy.deepcopy(styles))
    r = _patch(app, {"id": tid, "styles": styles, "expected_version": v1})
    assert r.status_code == 400, r.text
    assert isinstance(r.json()["detail"], str)
    assert r.json()["detail"] == str(own.value)
    assert _everything(app) == before
    assert _lock_is_free(app.sid), "the lock is released after a refusal"


def test_an_id_of_exactly_200_characters_reaches_the_refusal_not_the_body_check(app_client):
    app = app_client
    v1 = app.store_via_save_story(DEMO)
    before = _everything(app)
    r = _patch(app, {"id": "a" * 200, "styles": {"width": "100px"}, "expected_version": v1})
    assert r.status_code == 400, r.text
    assert isinstance(r.json()["detail"], str)
    assert _everything(app) == before


@pytest.mark.parametrize("body", [
    {"id": CARD},
    {"styles": {"width": "100px"}},
    {"id": "a" * 201, "styles": {"width": "100px"}},
    {"id": CARD, "styles": {"width": 100}},
    {"id": CARD, "styles": {"width": None}},
    {"id": CARD, "styles": {"width": True}},
    {"id": CARD, "styles": {"width": ["100px"]}},
    {"id": CARD, "styles": {"width": {"v": "100px"}}},
    {"id": CARD, "styles": "100px"},
    {"id": CARD, "styles": ["100px"]},
    {"id": 5, "styles": {"width": "100px"}},
], ids=["no-styles", "no-id", "id-201", "value-int", "value-null", "value-bool", "value-list", "value-dict",
        "styles-str", "styles-list", "id-int"])
def test_a_missing_or_mistyped_field_is_a_422_and_writes_nothing(app_client, body):
    app = app_client
    v1 = app.store_via_save_story(DEMO)
    before = _everything(app)
    r = _patch(app, {**body, "expected_version": v1})
    assert r.status_code == 422, r.text
    assert _everything(app) == before


# --- the Story view hides and keeps the layout ----------------------------------------------------------


def test_the_story_view_get_omits_the_layout(app_client):
    app = app_client
    v1 = app.store_via_save_story(_with(DEMO, lines=MY_LINES, layout=MY_LAYOUT))
    r = app.client.get(STORY_URL, params={"session_id": app.sid})
    assert r.status_code == 200, r.text
    assert r.json() == {"story": DEMO, "version": v1}


def test_a_story_view_put_keeps_the_stored_layout_and_never_writes_its_own(app_client):
    app = app_client
    app.store_via_save_story(_with(DEMO, lines=MY_LINES, layout=MY_LAYOUT))
    got = app.client.get(STORY_URL, params={"session_id": app.sid}).json()
    edit = dict(got["story"], title="MK-STORY-EDIT")
    r = app.client.put(STORY_URL, json={"session_id": app.sid, "story": edit, "expected_version": got["version"]})
    assert r.status_code == 200, r.text
    assert htmlit_deck.load(app.sid)["story"] == _with(_medium(htmlit_deck.with_product_docs(edit, keep_from=edit)), lines=MY_LINES, layout=MY_LAYOUT)

    version = htmlit_deck.load(app.sid)["version"]
    own = _with(edit, layout={CARD: {"translate": "9px 9px"}})
    r = app.client.put(STORY_URL, json={"session_id": app.sid, "story": own, "expected_version": version})
    assert r.status_code == 200, r.text
    assert htmlit_deck.load(app.sid)["story"] == _with(_medium(htmlit_deck.with_product_docs(edit, keep_from=edit)), lines=MY_LINES, layout=MY_LAYOUT)


def test_a_story_view_put_cannot_add_a_layout_when_none_is_stored(app_client):
    app = app_client
    v1 = app.store_via_save_story(DEMO)
    own = _with(DEMO, layout={CARD: {"translate": "9px 9px"}})
    r = app.client.put(STORY_URL, json={"session_id": app.sid, "story": own, "expected_version": v1})
    assert r.status_code == 200, r.text
    assert htmlit_deck.load(app.sid)["story"] == _medium(htmlit_deck.with_product_docs(DEMO, keep_from=own))
