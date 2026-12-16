"""Task 16b: the stored shape of a person's hand edits on an html-it deck, on the server: the grown ``deck.layout``
property set and its canonical values (a Python mirror of #406's ``handLayout.ts`` ``CANONICAL`` and ``textStyle.ts``
``parseColor``/``toHex``), and the two new person-edit keys ``deck.added`` (copies) and ``deck.deleted``.

What is pinned here (task-16b-constraints.md rules 1 to 6 and 15; no database):

* ``LAYOUT_PROPERTIES == ("translate", "width", "height", "background-color", "border-color", "border-width",
  "border-style", "position", "left", "top", "z-index")``.
* ``canonical_layout_value(prop, value) -> str | None``: Task 9's rules for ``translate``/``width``/``height``
  (unchanged: a value is accepted only when it is already the canonical whole px, so it comes back as given); for the
  rest #406's ``CANONICAL``: colours ``transparent`` or a literal hex (3, 4, 6, 8 digits) / ``rgb()`` / ``rgba()`` (commas,
  or spaces and ``/`` alpha, percent alpha), stored as lower-case ``#rrggbb`` or ``#rrggbbaa``; ``border-width`` px 0 to
  20; ``border-style`` ``solid`` | ``none``; ``position`` ``relative`` | ``absolute``; ``left``/``top`` px -1360 to 1360;
  ``z-index`` an integer -1000 to 1000. Px inputs are rounded with JavaScript's ``Math.round`` (half up, never Python's
  half-even), ``-0`` is written ``0``, ASCII keywords are lower-cased. ``margin-right``, ``margin-bottom``,
  ``max-width``, ``flex`` and ``isolation`` are refused (derived only). Every expected value below that #406's rule also
  covers was produced by #406's own ``validateHandStyles`` in this worktree (the test author's probe), with the 1360
  range for ``left``/``top`` in place of #406's 1280.
* ``with_layout`` accepts the grown set and stores the canonical value; ``layouts()`` keeps a stored value only when it
  is already canonical; an added id (``<topic>/h<n>``) is a layout id only while ``deck.added`` has its entry.
* ``added(story)`` / ``deleted(story)`` (validated maps, fresh copies, ``{}`` when none); ``with_added`` / ``with_deleted``
  (ValueError on any refusal; ``None`` deletes; the last delete removes the key).
* ``PERSON_EDIT_KEYS == ("lines", "text", "layout", "look", "added", "deleted")``; ``keep_person_edits`` and
  ``story_for_editing`` carry the two new keys like the others.
* ``render()`` writes ``tellr-added`` and ``tellr-deleted`` JSON blocks before ``</head>``, so ``deck.html``, a topic
  preview, the single file and every export document carry them.

GAP RULINGS (test author; the constraints are silent):
  - A ``tellr-added`` or ``tellr-deleted`` block is written only when its map is not empty (as every other block, and as
    the Task 9 test that compares a layout-only deck byte for byte with the plain deck requires).
  - ``added()`` validates each entry's shape and that ``of`` is on the id's own topic, without building the deck (a build
    reads it); ``with_added`` also checks the topic is one of the deck's.
  - A ``texts`` value is refused when it is blank, longer than ``TEXT_MAX``, or holds a line break or control character;
    whether a non-collapsed value is refused or collapsed is not pinned.
  - ``with_layout(story, added_id, None)`` deletes (or leaves alone) whether or not the copy still has its ``deck.added``
    entry: a Delete of a copy removes its added entry before its layout (rule 15's order), so the layout delete must
    still pass. A dict for an added id with no entry is refused.

New symbols are read off ``htmlit_deck`` inside each test, so a missing one fails that test, not the module.
"""
from __future__ import annotations

import copy
import json
import pathlib

import pytest

from src.services import htmlit_deck

FIX = pathlib.Path(__file__).parent / "fixtures" / "htmlit_stories"
DEMO = json.loads((FIX / "demo_example.json").read_text())  # 10 topics: title, big-picture, intro, ... end

ROW = "intro/1.0.0.0.0.1"        # "Cause in minutes", the goal card's first row (16a's nested-row stand-in)
ROW2 = "intro/1.0.0.0.0.2"
CARD = "big-picture/1.0.1"
COPY_ID = "intro/h1"
COPY = {"kind": "copy", "of": ROW, "tag": "div", "texts": {"0": "Cause in minutes", "1": "Data and documents together"},
        "hidden": []}   # hidden: required since the I-1 amendment (rule 3), [] when nothing was deleted
COPY_LAYOUT = {"position": "absolute", "left": "37px", "top": "59px", "width": "420px", "height": "48px"}
MY_LINES = {"title/settled": "Mine."}

ADDED_OPENING = '<script type="application/json" id="tellr-added">'
DELETED_OPENING = '<script type="application/json" id="tellr-deleted">'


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


def _with(story: dict, **deck_keys) -> dict:
    out = copy.deepcopy(story)
    out.setdefault("deck", {}).update(copy.deepcopy(deck_keys))
    return out


def _escaped(found) -> str:
    return (json.dumps(found, ensure_ascii=False, sort_keys=True)
            .replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026"))


def _block(html: str, opening: str):
    """The one block's parsed body, which sits in ``<head>`` (before the first ``</head>``); None when absent."""
    if opening not in html:
        return None
    assert html.count(opening) == 1, f"exactly one {opening}"
    start = html.index(opening) + len(opening)
    end = html.index("</script>", start)
    assert end < html.index("</head>"), "the block is in <head>"
    body = html[start:end]
    assert "<" not in body and ">" not in body and "&" not in body, "escaped as _with_json_block escapes"
    return json.loads(body)


# --- the property set and the canonical values ------------------------------------------------------------------------


def test_layout_properties_grow_to_406_s_set_in_order_without_the_derived_ones():
    assert htmlit_deck.LAYOUT_PROPERTIES == (
        "translate", "width", "height", "background-color", "border-color", "border-width", "border-style",
        "position", "left", "top", "z-index")
    assert type(htmlit_deck.LAYOUT_PROPERTIES) is tuple


# (prop, input, the canonical value). Every colour, px, keyword and z-index value here is #406's own answer.
CANONICAL = [
    # translate, width, height: Task 9's rules, unchanged (only an already canonical whole px is accepted)
    ("translate", "40px -20px", "40px -20px"), ("translate", "0px 0px", "0px 0px"),
    ("translate", "-1360px 765px", "-1360px 765px"), ("width", "8px", "8px"), ("width", "1360px", "1360px"),
    ("height", "8px", "8px"), ("height", "765px", "765px"),
    # colours: transparent, any ASCII case
    ("background-color", "transparent", "transparent"), ("background-color", "TRANSPARENT", "transparent"),
    ("border-color", "Transparent", "transparent"),
    # hex: 3, 4, 6 and 8 digits, any case, an opaque alpha dropped
    ("background-color", "#abc", "#aabbcc"), ("background-color", "#ABC", "#aabbcc"),
    ("background-color", "#abcd", "#aabbccdd"), ("background-color", "#abcf", "#aabbcc"),
    ("background-color", "#a1b2c3", "#a1b2c3"), ("background-color", "#A1B2C3", "#a1b2c3"),
    ("background-color", "#a1b2c380", "#a1b2c380"), ("background-color", "#A1B2C3FF", "#a1b2c3"),
    ("background-color", "#a1b2c300", "#a1b2c300"), ("border-color", "#1B3139", "#1b3139"),
    # rgb() and rgba(), with commas
    ("background-color", "rgb(255, 54, 33)", "#ff3621"), ("background-color", "rgb(255,54,33)", "#ff3621"),
    ("background-color", "RGB(255, 54, 33)", "#ff3621"), ("background-color", "rgba(255, 54, 33, 1)", "#ff3621"),
    ("background-color", "rgba(0,0,0,1)", "#000000"), ("background-color", "rgba(255, 54, 33, 0.5)", "#ff362180"),
    ("background-color", "rgba(255,54,33,.5)", "#ff362180"), ("background-color", "rgba(255, 54, 33, 50%)", "#ff362180"),
    ("background-color", "rgba(0, 0, 0, 0)", "#00000000"), ("border-color", "rgb(27, 49, 57)", "#1b3139"),
    # with spaces, and a / alpha
    ("background-color", "rgb(255 54 33)", "#ff3621"), ("background-color", "rgb(255 54 33 / 0.5)", "#ff362180"),
    ("background-color", "rgb(255 54 33 / 50%)", "#ff362180"),
    # Math.round, half up: a channel of 12.5 is 13 (half-even: 12); 0.5, 1.5, 2.5 are 1, 2, 3 (half-even: 0, 2, 2)
    ("background-color", "rgb(12.5, 0, 0)", "#0d0000"), ("background-color", "rgb(0.5,1.5,2.5)", "#010203"),
    ("background-color", "rgb(254.5, 0, 0)", "#ff0000"),
    # an alpha byte on a half rounds up: 0.3 * 255 = 76.5 -> 77 (4d; half-even: 76, 4c), 0.7 -> 178.5 -> 179 (b3)
    ("background-color", "rgba(0,0,0,0.3)", "#0000004d"), ("background-color", "rgb(0 0 0 / 30%)", "#0000004d"),
    ("background-color", "rgba(0,0,0,0.7)", "#000000b3"),
    ("background-color", "rgba(255, 54, 33, 0.999)", "#ff3621"), ("background-color", "rgba(1,2,3,0.002)", "#01020301"),
    # border-width: px 0 to 20, rounded, -0 written 0
    ("border-width", "0px", "0px"), ("border-width", "1px", "1px"), ("border-width", "20px", "20px"),
    ("border-width", "1.5px", "2px"), ("border-width", "0.5px", "1px"), ("border-width", "20.4px", "20px"),
    ("border-width", "-0.4px", "0px"), ("border-width", "-0.5px", "0px"), ("border-width", "1PX", "1px"),
    # keywords, ASCII case folded
    ("border-style", "solid", "solid"), ("border-style", "none", "none"), ("border-style", "SOLID", "solid"),
    ("border-style", "None", "none"), ("position", "relative", "relative"), ("position", "absolute", "absolute"),
    ("position", "RELATIVE", "relative"), ("position", "Absolute", "absolute"),
    # left and top: px -1360 to 1360 (the 1360 canvas), rounded half up, -0 written 0, a leading zero dropped
    ("left", "0px", "0px"), ("left", "-1360px", "-1360px"), ("top", "1360px", "1360px"), ("left", "1281px", "1281px"),
    ("left", "12.5px", "13px"), ("top", "2.5px", "3px"), ("left", "-1.5px", "-1px"), ("top", "-0.4px", "0px"),
    ("left", "-0.5px", "0px"), ("left", "-0px", "0px"), ("left", "012px", "12px"), ("top", "12PX", "12px"),
    ("left", "1360.4px", "1360px"), ("left", "-1360.5px", "-1360px"),
    # JavaScript's own number parse and Math.round: these two are where a naive mirror slips
    ("left", "12.4999999999999999px", "13px"),      # the literal is the double 12.5
    ("left", "0.49999999999999994px", "0px"),       # Math.round of the largest double below 0.5 is 0, not floor(x+0.5)
    # z-index: an integer -1000 to 1000, -0 written 0, leading zeros dropped
    ("z-index", "0", "0"), ("z-index", "1", "1"), ("z-index", "-1", "-1"), ("z-index", "1000", "1000"),
    ("z-index", "-1000", "-1000"), ("z-index", "-0", "0"), ("z-index", "007", "7"), ("z-index", "-007", "-7"),
]

REFUSED = [
    # Task 9's rules for the three canvas properties stay strict
    ("translate", "12.5px 0px"), ("translate", "-0px 0px"), ("translate", "05px 0px"), ("translate", "40PX 0PX"),
    ("translate", "1361px 0px"), ("width", "12.5px"), ("width", "7px"), ("width", "010px"), ("height", "766px"),
    # colours
    ("background-color", "red"), ("background-color", "#ab"), ("background-color", "#abcde"),
    ("background-color", "#abcdefa"), ("background-color", "#abcdefabc"), ("background-color", "#ggg"),
    ("background-color", "rgb(256, 0, 0)"), ("background-color", "rgb(255.4, 0, 0)"), ("background-color", "rgb(1000,0,0)"),
    ("background-color", "rgb(-1, 0, 0)"), ("background-color", "rgba(0,0,0,1.5)"), ("background-color", "rgba(0,0,0,150%)"),
    ("background-color", "rgb(0, 0)"), ("background-color", "rgb(0 0 0, 0.5)"), ("background-color", "rgb(0,0,0,)"),
    ("background-color", "rgb(0%,0%,0%)"), ("background-color", "hsl(0, 0%, 0%)"), ("background-color", "var(--accent)"),
    ("background-color", "currentcolor"), ("background-color", ""), ("background-color", "#fff;"),
    ("background-color", "</script>"), ("border-color", "none"), ("border-color", "rgb(0,0,0) red"),
    # border-width
    ("border-width", "20.5px"), ("border-width", "21px"), ("border-width", "-0.6px"), ("border-width", "-1px"),
    ("border-width", "1"), ("border-width", "1 px"), ("border-width", "+1px"), ("border-width", ".5px"),
    ("border-width", "1.px"), ("border-width", "1e1px"), ("border-width", "1em"),
    # keywords
    ("border-style", "dashed"), ("border-style", "hidden"), ("border-style", ""), ("position", "static"),
    ("position", "fixed"), ("position", "sticky"), ("position", "relative;"),
    # left and top
    ("left", "1360.5px"), ("left", "1361px"), ("top", "-1361px"), ("left", "+5px"), ("left", "5"), ("left", "5em"),
    ("left", ".5px"), ("left", "1.px"), ("left", "1e2px"), ("left", "99999999999999999999px"),
    # z-index
    ("z-index", "1001"), ("z-index", "-1001"), ("z-index", "1.5"), ("z-index", "1e2"), ("z-index", "+1"),
    ("z-index", "auto"), ("z-index", ""),
    # derived only, or not a hand property here
    ("margin-right", "1px"), ("margin-bottom", "1px"), ("max-width", "none"), ("flex", "none"), ("isolation", "isolate"),
    ("color", "#ffffff"), ("transform", "none"), ("Background-Color", "#ffffff"), ("", "1px"),
]


@pytest.mark.parametrize("prop, value, want", CANONICAL, ids=[f"{p}={v}" for p, v, _ in CANONICAL])
def test_canonical_layout_value_answers_406_s_canonical_value(prop, value, want):
    assert _fn("canonical_layout_value")(prop, value) == want


@pytest.mark.parametrize("prop, value", REFUSED, ids=[f"{p}={v}" for p, v in REFUSED])
def test_canonical_layout_value_refuses_with_none(prop, value):
    assert _fn("canonical_layout_value")(prop, value) is None


@pytest.mark.parametrize("value", [None, 7, 1.5, True, ["#fff"], {"v": "#fff"}])
def test_canonical_layout_value_refuses_a_value_that_is_not_a_string(value):
    for prop in htmlit_deck.LAYOUT_PROPERTIES:
        assert _fn("canonical_layout_value")(prop, value) is None, prop


def test_every_canonical_value_is_its_own_canonical_value():
    """What the server stores passes the same rule again unchanged, which is what ``layouts()`` and the deck's boot
    filter test."""
    fn = _fn("canonical_layout_value")
    for prop, _, want in CANONICAL:
        assert fn(prop, want) == want, (prop, want)


# --- with_layout and layouts with the grown set ------------------------------------------------------------------------


def test_with_layout_accepts_the_grown_set_and_stores_each_value_canonical():
    styles = {"background-color": "RGB(255, 54, 33)", "border-color": "#1B3139", "border-width": "0.5px",
              "border-style": "SOLID", "position": "Relative", "left": "12.5px", "top": "-0.4px", "z-index": "-0",
              "translate": "4px 2px"}
    out = htmlit_deck.with_layout(DEMO, ROW, styles)
    assert out["deck"]["layout"] == {ROW: {
        "translate": "4px 2px", "background-color": "#ff3621", "border-color": "#1b3139", "border-width": "1px",
        "border-style": "solid", "position": "relative", "left": "13px", "top": "0px", "z-index": "0"}}
    assert htmlit_deck.check_story(out).ok
    assert htmlit_deck.layouts(out) == out["deck"]["layout"]


@pytest.mark.parametrize("styles", [
    {"margin-right": "1px"}, {"margin-bottom": "1px"}, {"max-width": "none"}, {"flex": "none"},
    {"isolation": "isolate"}, {"background-color": "red"}, {"border-color": "var(--line)"}, {"border-width": "21px"},
    {"border-style": "dashed"}, {"position": "fixed"}, {"left": "1361px"}, {"top": "+1px"}, {"z-index": "1001"},
    {"z-index": "auto"}, {"background-color": "#ff3621", "isolation": "isolate"}, {"width": "12.5px"},
    {"background-color": None},
], ids=lambda s: ",".join(f"{k}={v}" for k, v in s.items()))
def test_with_layout_refuses_what_the_mirror_refuses_and_changes_nothing(styles):
    before = copy.deepcopy(DEMO)
    with pytest.raises(ValueError) as info:
        htmlit_deck.with_layout(DEMO, ROW, copy.deepcopy(styles))
    assert str(info.value).strip()
    assert DEMO == before


def test_layouts_keeps_a_stored_value_only_when_it_is_already_canonical():
    story = _with(DEMO, layout={
        ROW: {"background-color": "#ff3621", "border-color": "#FF3621", "left": "12px", "top": "12.5px",
              "z-index": "7", "position": "relative", "border-style": "SOLID", "border-width": "1px"},
        ROW2: {"z-index": "007", "isolation": "isolate", "margin-right": "4px", "flex": "none", "max-width": "none"},
        CARD: {"background-color": "transparent", "left": "-0px", "top": "1361px", "translate": "1px 1px"},
    })
    assert htmlit_deck.layouts(story) == {
        ROW: {"background-color": "#ff3621", "left": "12px", "z-index": "7", "position": "relative",
              "border-width": "1px"},
        CARD: {"background-color": "transparent", "translate": "1px 1px"},
    }


def test_an_added_id_is_a_layout_id_only_while_its_copy_exists():
    with pytest.raises(ValueError):
        htmlit_deck.with_layout(DEMO, COPY_ID, COPY_LAYOUT)
    with_copy = _fn("with_added")(DEMO, COPY_ID, copy.deepcopy(COPY))
    out = htmlit_deck.with_layout(with_copy, COPY_ID, {**COPY_LAYOUT, "left": "37.4px"})
    assert out["deck"]["layout"] == {COPY_ID: COPY_LAYOUT}
    assert htmlit_deck.layouts(out) == {COPY_ID: COPY_LAYOUT}
    assert htmlit_deck.check_story(out).ok
    # an entry whose copy is gone (or whose copy entry is not valid) is dropped by layouts()
    orphan = _with(DEMO, layout={COPY_ID: COPY_LAYOUT, ROW: {"left": "1px"}})
    assert htmlit_deck.layouts(orphan) == {ROW: {"left": "1px"}}
    bad_copy = _with(DEMO, added={COPY_ID: {**COPY, "kind": "spacer"}}, layout={COPY_ID: COPY_LAYOUT})
    assert htmlit_deck.layouts(bad_copy) == {}
    other = _with(DEMO, added={"intro/h2": COPY}, layout={COPY_ID: COPY_LAYOUT})
    assert htmlit_deck.layouts(other) == {}


def test_a_none_layout_for_an_added_id_deletes_with_or_without_its_copy():
    with_copy = _fn("with_added")(DEMO, COPY_ID, copy.deepcopy(COPY))
    laid = htmlit_deck.with_layout(with_copy, COPY_ID, COPY_LAYOUT)
    assert "layout" not in htmlit_deck.with_layout(laid, COPY_ID, None)["deck"]
    gone = _fn("with_added")(laid, COPY_ID, None)
    assert "added" not in gone["deck"]
    out = htmlit_deck.with_layout(gone, COPY_ID, None)
    assert "layout" not in out["deck"] and "added" not in out["deck"]


@pytest.mark.parametrize("bad_id", ["intro/h0", "intro/h1000", "intro/h01", "intro/H1", "intro/h", "intro/hx",
                                    "nope/h1", "intro/h1\n", "intro/h1/0"])
def test_with_layout_refuses_a_bad_added_id(bad_id):
    story = _with(DEMO, added={COPY_ID: COPY})
    with pytest.raises(ValueError):
        htmlit_deck.with_layout(story, bad_id, {"left": "1px"})


# --- deck.added: copies -------------------------------------------------------------------------------------------


def test_added_and_deleted_are_empty_without_their_maps():
    for story in (None, "x", [], {}, {"deck": None}, {"deck": {}}, {"deck": {"added": None, "deleted": []}},
                  {"deck": {"added": "x", "deleted": "y"}}, DEMO):
        assert _fn("added")(story) == {}, story
        assert _fn("deleted")(story) == {}, story


def test_with_added_sets_one_copy_and_added_reads_it_as_a_fresh_copy():
    before = copy.deepcopy(DEMO)
    out = _fn("with_added")(DEMO, COPY_ID, copy.deepcopy(COPY))
    assert out == _with(DEMO, added={COPY_ID: COPY})
    assert DEMO == before
    assert htmlit_deck.check_story(out).ok
    found = _fn("added")(out)
    assert found == {COPY_ID: COPY}
    found[COPY_ID]["texts"]["0"] = "changed"
    assert out["deck"]["added"][COPY_ID]["texts"]["0"] == "Cause in minutes", "added() answers fresh copies"


def test_with_added_none_deletes_and_the_last_delete_removes_the_key():
    two = _fn("with_added")(_fn("with_added")(_with(DEMO, lines=MY_LINES), COPY_ID, COPY), "intro/h999",
                            {**COPY, "of": ROW2})
    assert set(two["deck"]["added"]) == {COPY_ID, "intro/h999"}
    one = _fn("with_added")(two, COPY_ID, None)
    assert set(one["deck"]["added"]) == {"intro/h999"}
    none = _fn("with_added")(one, "intro/h999", None)
    assert none == _with(DEMO, lines=MY_LINES)


def test_a_copy_entry_s_limits_are_accepted():
    texts = {"": "Root text", "0": "a", "0.1": "b", ".".join(["999"] * 16): "deep"}
    texts.update({str(i + 1): "x" * htmlit_deck.TEXT_MAX for i in range(196)})
    assert len(texts) == 200
    hidden = [".".join(["998"] * 16)] + [f"300.{i}" for i in range(199)]   # 200, the most; none holds a texts key
    assert len(hidden) == 200
    entry = {"kind": "copy", "of": "intro/" + ".".join(["999"] * 16), "tag": "a" + "-" * 31, "texts": texts,
             "hidden": hidden}
    out = _fn("with_added")(DEMO, "intro/h999", copy.deepcopy(entry))
    assert _fn("added")(out) == {"intro/h999": entry}
    assert _fn("with_added")(DEMO, COPY_ID, {**COPY, "texts": {}})["deck"]["added"][COPY_ID]["texts"] == {}


@pytest.mark.parametrize("hidden", [[], ["1"], ["1", "0.2"], ["2", "0", "1.0.3"], [".".join(["999"] * 16)]],
                         ids=repr)
def test_a_copy_entry_s_hidden_list_is_stored_as_given(hidden):
    """I-1 amendment (rule 3): ``hidden`` holds relative paths of the source's deleted elements, kept in its order."""
    entry = {**COPY, "texts": {"5": "Kept"}, "hidden": list(hidden)}   # "5" lies in no hidden path
    out = _fn("with_added")(DEMO, COPY_ID, copy.deepcopy(entry))
    assert out["deck"]["added"][COPY_ID] == entry
    assert _fn("added")(out) == {COPY_ID: entry}
    assert _fn("added")(_with(DEMO, added={COPY_ID: copy.deepcopy(entry)})) == {COPY_ID: entry}, "a stored one is kept"


_TEXTS_201 = {str(i): "x" for i in range(201)}
BAD_COPIES = [
    ("not-a-dict", "copy"),
    ("a-list", [COPY]),
    ("kind-text", {**COPY, "kind": "text"}),
    ("kind-box", {**COPY, "kind": "box"}),
    ("kind-spacer", {**COPY, "kind": "spacer"}),
    ("kind-missing", {k: v for k, v in COPY.items() if k != "kind"}),
    ("extra-field", {**COPY, "styles": {"left": "1px"}}),
    ("of-missing", {k: v for k, v in COPY.items() if k != "of"}),
    ("of-another-topic", {**COPY, "of": CARD}),
    ("of-an-added-id", {**COPY, "of": "intro/h2"}),
    ("of-no-path", {**COPY, "of": "intro/"}),
    ("of-not-a-string", {**COPY, "of": 7}),
    ("tag-missing", {k: v for k, v in COPY.items() if k != "tag"}),
    ("tag-upper", {**COPY, "tag": "DIV"}),
    ("tag-digit-first", {**COPY, "tag": "1div"}),
    ("tag-empty", {**COPY, "tag": ""}),
    ("tag-33", {**COPY, "tag": "a" * 33}),
    ("tag-markup", {**COPY, "tag": "div><script"}),
    ("tag-not-a-string", {**COPY, "tag": None}),
    ("texts-missing", {k: v for k, v in COPY.items() if k != "texts"}),
    ("texts-a-list", {**COPY, "texts": ["Cause in minutes"]}),
    ("texts-201", {**COPY, "texts": _TEXTS_201}),
    ("texts-key-word", {**COPY, "texts": {"a": "x"}}),
    ("texts-key-trailing-dot", {**COPY, "texts": {"0.": "x"}}),
    ("texts-key-leading-dot", {**COPY, "texts": {".0": "x"}}),
    ("texts-key-four-digits", {**COPY, "texts": {"1000": "x"}}),
    ("texts-key-17-steps", {**COPY, "texts": {".".join(["0"] * 17): "x"}}),
    ("texts-key-slash", {**COPY, "texts": {"0/1": "x"}}),
    ("texts-value-not-a-string", {**COPY, "texts": {"0": 7}}),
    ("texts-value-blank", {**COPY, "texts": {"0": "   "}}),
    ("texts-value-empty", {**COPY, "texts": {"0": ""}}),
    ("texts-value-too-long", {**COPY, "texts": {"0": "x" * (htmlit_deck.TEXT_MAX + 1)}}),
    ("texts-value-line-break", {**COPY, "texts": {"0": "two\nlines"}}),
    ("texts-value-control", {**COPY, "texts": {"0": "bell\x07"}}),
    ("texts-value-line-separator", {**COPY, "texts": {"0": "a b"}}),
    # I-1 amendment (rule 3): hidden is required, a list of unique relative paths (texts-key syntax, never ""), <= 200
    ("hidden-missing", {k: v for k, v in COPY.items() if k != "hidden"}),
    ("hidden-null", {**COPY, "hidden": None}),
    ("hidden-a-string", {**COPY, "hidden": "1"}),
    ("hidden-a-dict", {**COPY, "hidden": {"1": True}}),
    ("hidden-the-root", {**COPY, "hidden": [""]}),
    ("hidden-word", {**COPY, "hidden": ["a"]}),
    ("hidden-trailing-dot", {**COPY, "hidden": ["0."]}),
    ("hidden-leading-dot", {**COPY, "hidden": [".0"]}),
    ("hidden-four-digits", {**COPY, "hidden": ["1000"]}),
    ("hidden-17-steps", {**COPY, "hidden": [".".join(["0"] * 17)]}),
    ("hidden-slash", {**COPY, "hidden": ["0/1"]}),
    ("hidden-a-path-id", {**COPY, "hidden": [ROW2]}),
    ("hidden-duplicate", {**COPY, "hidden": ["2", "2"]}),
    ("hidden-201", {**COPY, "hidden": [f"300.{i}" for i in range(201)]}),
    ("hidden-a-number", {**COPY, "hidden": [1]}),
    ("hidden-a-null-item", {**COPY, "hidden": [None]}),
    ("hidden-a-list-item", {**COPY, "hidden": [["1"]]}),
]
BAD_ADDED_IDS = ["intro/h0", "intro/h1000", "intro/h01", "intro/H1", "intro/h", "intro/1", "intro/h1\n", "nope/h1",
                 "INTRO/h1", "intro", "", 7, None]


@pytest.mark.parametrize("label, entry", BAD_COPIES, ids=[c[0] for c in BAD_COPIES])
def test_with_added_refuses_a_bad_entry_and_added_drops_it(label, entry):
    before = copy.deepcopy(DEMO)
    with pytest.raises(ValueError) as info:
        _fn("with_added")(DEMO, COPY_ID, copy.deepcopy(entry))
    assert str(info.value).strip()
    assert DEMO == before
    stored = _with(DEMO, added={COPY_ID: entry, "intro/h2": COPY})
    assert _fn("added")(stored) == {"intro/h2": COPY}, "added() keeps only valid entries"


@pytest.mark.parametrize("bad_id", BAD_ADDED_IDS, ids=[repr(i) for i in BAD_ADDED_IDS])
def test_with_added_refuses_a_bad_id(bad_id):
    with pytest.raises(ValueError):
        _fn("with_added")(DEMO, bad_id, copy.deepcopy(COPY))


def test_added_drops_an_entry_under_a_bad_id():
    stored = _with(DEMO, added={"intro/h0": COPY, "intro/1": COPY, "intro/H1": COPY, COPY_ID: COPY})
    assert _fn("added")(stored) == {COPY_ID: COPY}


# --- deck.deleted -------------------------------------------------------------------------------------------------


def test_with_deleted_sets_and_deletes_and_the_last_delete_removes_the_key():
    one = _fn("with_deleted")(DEMO, ROW, {"tag": "div"})
    assert one == _with(DEMO, deleted={ROW: {"tag": "div"}})
    assert htmlit_deck.check_story(one).ok
    two = _fn("with_deleted")(one, CARD, {"tag": "div"})
    assert _fn("deleted")(two) == {ROW: {"tag": "div"}, CARD: {"tag": "div"}}
    found = _fn("deleted")(two)
    found[ROW]["tag"] = "changed"
    assert two["deck"]["deleted"][ROW] == {"tag": "div"}, "deleted() answers fresh copies"
    back = _fn("with_deleted")(_fn("with_deleted")(two, ROW, None), CARD, None)
    assert back == DEMO


@pytest.mark.parametrize("bad_id, entry", [
    ("intro/h1", {"tag": "div"}),                 # a copy is deleted through deck.added, never here
    ("nope/0", {"tag": "div"}),
    ("intro/", {"tag": "div"}),
    ("intro/0.", {"tag": "div"}),
    (7, {"tag": "div"}),
    (ROW, {"tag": "DIV"}),
    (ROW, {"tag": ""}),
    (ROW, {"tag": "a" * 33}),
    (ROW, {}),
    (ROW, {"tag": "div", "kind": "spacer"}),
    (ROW, {"tag": 7}),
    (ROW, "div"),
    (ROW, ["div"]),
], ids=lambda v: repr(v)[:40])
def test_with_deleted_refuses_and_deleted_drops_a_bad_entry(bad_id, entry):
    before = copy.deepcopy(DEMO)
    with pytest.raises(ValueError):
        _fn("with_deleted")(DEMO, bad_id, copy.deepcopy(entry))
    assert DEMO == before
    if isinstance(bad_id, str) and bad_id != "nope/0":
        stored = _with(DEMO, deleted={bad_id: entry, ROW2: {"tag": "div"}})
        assert _fn("deleted")(stored) == {ROW2: {"tag": "div"}}


# --- person edits ------------------------------------------------------------------------------------------------


def test_person_edit_keys_gain_added_and_deleted():
    assert htmlit_deck.PERSON_EDIT_KEYS == ("lines", "text", "layout", "look", "added", "deleted", "builds_level")  # Task 17b
    assert type(htmlit_deck.PERSON_EDIT_KEYS) is tuple


def _hand_story() -> dict:
    return _with(DEMO, lines=MY_LINES, added={COPY_ID: COPY}, deleted={ROW2: {"tag": "div"}},
                 layout={COPY_ID: COPY_LAYOUT, ROW: {"background-color": "#ff3621"}})


def test_keep_person_edits_puts_the_stored_copies_and_deletes_back_over_a_model_story():
    stored = _hand_story()
    answer = dict(copy.deepcopy(DEMO), title="A revised title")
    want = _with(answer, lines=MY_LINES, added={COPY_ID: COPY}, deleted={ROW2: {"tag": "div"}},
                 layout={COPY_ID: COPY_LAYOUT, ROW: {"background-color": "#ff3621"}})
    assert htmlit_deck.keep_person_edits(answer, stored, pasted=False) == want
    model_own = _with(answer, added={"intro/h5": COPY}, deleted={CARD: {"tag": "div"}})
    assert htmlit_deck.keep_person_edits(model_own, stored, pasted=False) == want
    # a written story never keeps the model's own; a pasted one keeps its own when nothing is stored
    assert htmlit_deck.keep_person_edits(model_own, copy.deepcopy(DEMO), pasted=False) == answer
    assert htmlit_deck.keep_person_edits(model_own, copy.deepcopy(DEMO), pasted=True) == model_own
    no_deck = copy.deepcopy(answer)
    no_deck.pop("deck", None)
    kept = htmlit_deck.keep_person_edits(no_deck, stored, pasted=False)
    assert _fn("added")(kept) == {COPY_ID: COPY} and _fn("deleted")(kept) == {ROW2: {"tag": "div"}}


def test_story_for_editing_drops_the_copies_and_deletes():
    out = htmlit_deck.story_for_editing(_hand_story())
    assert out == DEMO


# --- the blocks, in every served context -----------------------------------------------------------------------------


def test_a_story_with_no_copies_or_deletes_builds_neither_block():
    for story in (DEMO, _with(DEMO, layout={ROW: {"left": "1px"}}), _with(DEMO, added={}, deleted={}),
                  _with(DEMO, added={"intro/h0": COPY}, deleted={"nope": {"tag": "div"}})):
        html = htmlit_deck.render(story, "deck.html")
        assert 'id="tellr-added"' not in html and 'id="tellr-deleted"' not in html


def test_the_built_deck_carries_both_blocks_in_head_escaped():
    evil = {**COPY, "texts": {"0": "</script><script>alert(1)</script> & more"}}
    story = _with(DEMO, added={COPY_ID: evil, "intro/h0": COPY}, deleted={ROW2: {"tag": "div"}},
                  layout={COPY_ID: COPY_LAYOUT})
    html = htmlit_deck.render(story, "deck.html")
    assert _block(html, ADDED_OPENING) == {COPY_ID: evil}, "validated entries only"
    assert _block(html, DELETED_OPENING) == {ROW2: {"tag": "div"}}
    assert ADDED_OPENING + _escaped({COPY_ID: evil}) + "</script>" in html
    assert html.count("<script>alert(1)</script>") == 0
    plain = htmlit_deck.render(DEMO, "deck.html")
    assert html.count("<script") == plain.count("<script") + 3, "three data blocks: layout, added, deleted"
    assert 'id="tellr-added"' not in htmlit_deck.render(story, "runbook.html")


def test_a_topic_preview_the_single_file_and_every_export_document_carry_both_blocks():
    story = _hand_story()
    want_added, want_deleted = {COPY_ID: COPY}, {ROW2: {"tag": "div"}}
    for tid in ("intro", "big-picture"):
        page = htmlit_deck.topic_preview(story, tid)
        assert _block(page, ADDED_OPENING) == want_added and _block(page, DELETED_OPENING) == want_deleted, tid
    single = htmlit_deck.single_file_html(story)
    assert _block(single, ADDED_OPENING) == want_added and _block(single, DELETED_OPENING) == want_deleted
    documents = htmlit_deck.export_documents(story)
    assert documents
    for doc in documents:
        assert _block(doc["html"], ADDED_OPENING) == want_added
        assert _block(doc["html"], DELETED_OPENING) == want_deleted
