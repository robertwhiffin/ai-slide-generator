"""The selection bar on html-it slides (Task 16b): fill, border, bring to front, send to back, duplicate and delete, in
a real browser: box_layout.py's kit patch, grown.

What is pinned (task-16b-constraints.md "Deck side", rules 7 to 14; the brief's Task 16b rules 1 to 6, approved by
Morgan on 2026-12-11). Gestures are real, trusted mouse and keyboard input through Playwright; the bar's buttons are
the host's ``{cmd:'hand', op, value?}`` command, which is what Tellr's frame posts (the frame half is in
HtmlitDeckFrame.selectionBar.test.tsx). Everything is measured from the rendered page.

* Rule 11: ``{cmd:'hand', op, value?}`` acts only with Edit on, builds off, no typing and a non-empty selection; a fill
  value is a canonical lower-case hex or ``transparent``, a border value a canonical hex or ``none``; anything else is
  ignored. ``{cmd:'added'}`` and ``{cmd:'deleted'}`` put one copy or one delete back.
* Rule 12: what each op writes (fill ``background-color``; border three properties on an element with no visible top
  border, only ``border-color`` on one with; ``none`` is ``border-style: none``; front and back one z-index above or below
  every hand z-index on the topic, ``position: relative`` on a static element, the section isolated while it holds a
  negative z-index; duplicate a copy 16 canvas px right and down at the same size, absolutely placed, pushing nothing;
  delete a ``deleted`` entry, or a copy's removal).
* Rules 7 to 10: the copy (a deep clone of the source as built, its ids and ``data-tellr-*`` removed,
  ``data-tellr-added`` on its root, its ``texts`` set), what is selectable, and that ids of built elements do not move.
* Rule 13: Delete, Backspace and Cmd/Ctrl+D only on an armed selection with no typing, stopped before html-it's handlers.
* Rule 14: ``htmlit:layout-edit`` / ``htmlit:layout-edits`` for fill, border, front and back (the grown set);
  ``htmlit:hand-edit`` for duplicate and delete; ``htmlit:selection`` for the bar.
* Rule 7: boot apply of a stored copy, a delete and a fill on the nested row in every context (Tellr's frame, the deck
  alone, ``?embed=1``, the presenter's two previews, a topic preview, the single file on ``file://``, the export
  capture), and its skip where the element is not selectable or has another tag.

Fixtures: the demo deck's intro "The goal" card (``intro/1.0.0.0.0``) and its rows, the first (``intro/1.0.0.0.0.1``,
"Cause in minutes") being 16a's nested-row stand-in; the big picture's cards; the end topic's lockup and legal line.

Probe results (test author, on the built deck, recorded in the report): a copy placed by measuring the inserted clone
lands within 0.5 canvas px of 16 right and 16 down of its source, on the nested row (own k 1.137) and on a big-picture
card inside the settled stage's ``scale(1.02)`` (k 0.989), at the same size within 0.5 canvas px, pushing no sibling; a
``visibility: hidden`` delete moves no neighbour and takes no hit; on this deck the settled ``.stage`` and the section are
both transformed (each a stacking context), so a card sent to back still paints above the section's background with or
without the derived isolation, which is therefore checked by computed style.

GAP RULINGS (test author, flagged in the report):
  - ``fill`` (and ``border``) in ``htmlit:selection`` after No fill may be ``transparent`` or ``null`` (#406's
    ``sharedHandColor`` answers null for transparent; rule 14 says "the hand background-color").
  - ``swatches`` are compared as a set with deckSwatches over the deck's own (served) ``<style>`` text and the live
    section; ties may order differently when Tellr's own added styles are counted, so the order is pinned only for
    black, which ends the list on this deck (white ranks first here, so it is not moved last).
  - The section's derived isolation is pinned both ways: set while the topic holds a negative hand z-index, gone once it
    holds none.
  - The hand ``h<n>`` ids are checked on sequences with no gap (h1, h2, h3), where "the next free" and "one above the
    highest" agree, plus one gap (h1 deleted, h2 kept: the next is h1), added by the Task 16b review.
  - A duplicate of a copy is not pinned (rule 3 names ``of`` as a path id, so its shape is the implementer's to rule).

Same rules as test_htmlit_hand_layout_browser.py, whose host page, server and helpers this file uses: the module skips
unless ``SHARED_BROWSER_CDP`` (attach to the shared headless browser, one new context per test, closed after it) or ``CI``
is set; every CSP violation and page error in a test's context fails that test.

SABOTAGE (for the reviewer):
  - a fill or border value not checked                      -> the ignored-command table RED.
  - border always writes three properties                    -> the bordered-row test RED.
  - front writes the same z on every press, or no position   -> the z-index sequence test RED.
  - a copy placed by offsetLeft (not measured)               -> the placement test RED (on the zoomed intro).
  - a copy appended first, or a clone that keeps its ids     -> the ids-stay-put tests RED.
  - a delete that removes the node (display none)            -> the neighbours-stay test RED.
  - a deleted element still marked or hit                     -> the unselectable test RED.
  - Delete that acts on an unarmed text selection            -> the keys test RED.
  - boot apply only in the frame                              -> the boot context table RED.
"""
from __future__ import annotations

import copy
import io
import json
import os
import re

import pytest

from src.services import htmlit_deck
from tests.unit.test_htmlit_box_layout_browser import (
    BP,
    CARD,
    CARD_ID,
    FIRST_CARD,
    FIRST_CARD_ID,
    STORY,
    _as_set,
    _at,
    _frame_xy,
    _goto,
    _host,
    _inline,
    _posted,
    _round_trip,
    _settle,
    _store,
    _where,
    context,  # noqa: F401  (fixture)
    frame_query,  # noqa: F401  (fixture)
    server,  # noqa: F401  (fixture)
)
from tests.unit.test_htmlit_browser import browser  # noqa: F401  (fixture)
from tests.unit.test_htmlit_hand_layout_browser import (
    CHART,
    CHART_DOT_ID,
    CHART_ID,
    GOAL,
    GOAL_ID,
    LEGAL,
    LEGAL_ID,
    LOCKUP,
    LOCKUP_ID,
    ROW,
    ROW2,
    ROW2_ID,
    ROW3,
    ROW3_ID,
    ROW_ID,
    ROW_TEXT,
    ROW_TEXT_ID,
    _arm,
    _assert_handles_on,
    _assert_only_snap,
    _background_point,
    _box,
    _by_id,
    _click,
    _drag,
    _drag_to,
    _edit,
    _edit_off,
    _editable,
    _framed,
    _guides,
    _handles,
    _k,
    _layout_posts,
    _open,
    _own_point,
    _page_pt,
    _text_point,
    _typing,
)

CDP = os.environ.get("SHARED_BROWSER_CDP")
pytestmark = [
    pytest.mark.network,
    pytest.mark.skipif(
        not (CDP or os.environ.get("CI")),
        reason="browser checks run only on the shared browser (SHARED_BROWSER_CDP) or in CI",
    ),
]

HAND_EDIT = "htmlit:hand-edit"
SELECTION = "htmlit:selection"
INTRO_SEC = 'section[data-slide-id="intro"]'
BP_SEC = 'section[data-slide-id="big-picture"]'
ROW2_TEXT = ROW2 + " > .qt"
ROW2_TEXT_ID = "intro/1.0.0.0.0.2.0"
ROW3_TEXT = ROW3 + " > .qt"
ROW3_TEXT_ID = "intro/1.0.0.0.0.3.0"
GREEN, RED, NAVY = "#00a972", "#ff3621", "#1b3139"
GREEN_RGB, RED_RGB, NAVY_RGB = "rgb(0, 169, 114)", "rgb(255, 54, 33)", "rgb(27, 49, 57)"
DUPLICATE_OFFSET = 16
GROWN = ("translate", "width", "height", "background-color", "border-color", "border-width", "border-style",
         "position", "left", "top", "z-index")


def _copy_sel(added_id: str) -> str:
    return f'[data-tellr-added="{added_id}"]'


# --- helpers ---------------------------------------------------------------------------------------------------------


def _hand(page, op: str, value=None) -> None:
    page.evaluate("([op, v]) => window.__cmd(v === null ? {cmd: 'hand', op: op} : {cmd: 'hand', op: op, value: v})",
                  [op, value])


def _hand_edits(page) -> list:
    return _posted(page, HAND_EDIT)


def _selections(page) -> list:
    return _posted(page, SELECTION)


def _wait_type(page, kind: str, n: int, timeout: int = 4000) -> list:
    page.wait_for_function("([t, n]) => window.__log.filter(function (m) { return m.type === t; }).length >= n",
                           arg=[kind, n], timeout=timeout)
    return _posted(page, kind)


def _styles(deck, selector: str) -> dict:
    """The element's inline value of every grown layout property ('' when it has none)."""
    return deck.evaluate("([s, props]) => { var st = document.querySelector(s).style, o = {};"
                         " props.forEach(function (p) { o[p] = st.getPropertyValue(p); }); return o; }",
                         [selector, list(GROWN)])


def _computed(deck, selector: str, *props) -> dict:
    return deck.evaluate("([s, props]) => { var cs = getComputedStyle(document.querySelector(s)), o = {};"
                         " props.forEach(function (p) { o[p] = cs.getPropertyValue(p); }); return o; }",
                         [selector, list(props)])


def _assert_border_width(target, selector: str, inline: str) -> None:
    """The element's inline ``border-width`` is exactly ``inline`` (each side), and the computed top width is above 0
    and equal, within 0.01, to the inline value over the element's effective zoom (the product of the computed
    ``zoom`` of it and every ancestor): the intro's ``.hero`` has ``zoom: 1.15``, so 1px computes 0.869565px."""
    got = target.evaluate(
        "(s) => { var el = document.querySelector(s), z = 1; for (var e = el; e; e = e.parentElement)"
        " z *= parseFloat(getComputedStyle(e).zoom) || 1; return {inline: el.style.getPropertyValue('border-width'),"
        " top: el.style.borderTopWidth, computed: parseFloat(getComputedStyle(el).borderTopWidth), zoom: z}; }",
        selector)
    assert got["inline"] == inline and got["top"] == inline, got
    want = float(inline[:-2]) / got["zoom"]
    assert got["computed"] > 0 and abs(got["computed"] - want) <= 0.01, (got, want)


def _sel_ids(deck) -> list:
    """Every selected element, as its copy id when it is a copy, else its as-built path, sorted."""
    return sorted(deck.evaluate(
        "() => Array.prototype.map.call(document.querySelectorAll('[data-tellr-selected]'), function (el) {"
        " if (el.hasAttribute('data-tellr-added')) return el.getAttribute('data-tellr-added');"
        " var sec = el.closest('section.slide[data-slide-id]'), p = []; if (!sec) return 'outside: ' + el.tagName;"
        " for (var e = el; e !== sec; e = e.parentElement) p.unshift(Array.prototype.indexOf.call(e.parentElement.children, e));"
        " return sec.dataset.slideId + '/' + p.join('.'); })"))


def _rects(deck, selectors) -> dict:
    return {s: _box(deck, s) for s in selectors}


def _same_rects(a: dict, b: dict, tol: float = 0.01) -> bool:
    return all(abs(a[s][k] - b[s][k]) <= tol for s in a for k in ("left", "top", "w", "h"))


def _texts_of(deck, selector: str) -> dict:
    """Rule 3's texts oracle: one entry per element of the subtree (its root included) with no element children, not
    inside an svg, with non-empty collapsed text, keyed by its dot-joined child path ('' for the root)."""
    return deck.evaluate(
        "(s) => { var root = document.querySelector(s), out = {};"
        " (function walk(e, p) { if (e !== root && e.parentElement.closest('svg')) return;"
        " if (e.children.length === 0) { var t = e.textContent.replace(/\\s+/g, ' ').trim(); if (t) out[p] = t; return; }"
        " for (var i = 0; i < e.children.length; i++) walk(e.children[i], p === '' ? String(i) : p + '.' + i); })(root, '');"
        " return out; }", selector)


def _hit(deck, x: float, y: float) -> str:
    """What is on top at a frame point: a copy's id, a known selector's name, or the element's tag and class."""
    return deck.evaluate(
        "([x, y]) => { var e = document.elementFromPoint(x, y); if (!e) return null;"
        " var c = e.closest('[data-tellr-added]'); if (c) return c.getAttribute('data-tellr-added');"
        " var f = e.closest('[data-build-id]'); return f ? f.getAttribute('data-build-id') : (e.tagName + '.' + e.className); }",
        [x, y])


def _pixel(page, x: float, y: float) -> tuple:
    from PIL import Image

    png = page.screenshot(clip={"x": x, "y": y, "width": 1, "height": 1})
    return Image.open(io.BytesIO(png)).convert("RGB").getpixel((0, 0))


def _one_hand_edit(page) -> dict:
    [post] = _wait_type(page, HAND_EDIT, 1)
    assert post["type"] == HAND_EDIT and post["version"] == 1, post
    assert set(post) == {"type", "version", "layout", "added", "deleted"}, post
    for key, fields in (("layout", {"id", "before", "styles"}), ("added", {"id", "before", "entry"}),
                        ("deleted", {"id", "before", "entry"})):
        assert isinstance(post[key], list) and len(post[key]) <= 20, post
        ids = [it["id"] for it in post[key]]
        assert len(ids) == len(set(ids)), f"{key} ids are unique: {ids}"
        for it in post[key]:
            assert set(it) == fields, it
    assert post["layout"] or post["added"] or post["deleted"], "at least one item"
    return post


def _assert_copy_root_clean(deck, added_id: str, typeable=()) -> None:
    """Rule 7a: no id, contenteditable or data-tellr-* attribute in the copy, its root's data-tellr-added (and the live
    selection marks on the root) aside. Task 16c (task-16c-constraints.md rule 9) makes a copy's parts typeable with
    Edit on: the live ``data-tellr-text`` mark is allowed only on the parts whose relative path is in ``typeable`` (the
    copy's ``texts`` keys, ``""`` for the root); nothing else changes."""
    found = deck.evaluate(
        "([s, typeable]) => { var root = document.querySelector(s), bad = [];"
        " function rel(el) { var p = []; for (var e = el; e !== root; e = e.parentElement)"
        " p.unshift(Array.prototype.indexOf.call(e.parentElement.children, e)); return p.join('.'); }"
        " [root].concat(Array.prototype.slice.call(root.querySelectorAll('*'))).forEach(function (el) {"
        " Array.prototype.forEach.call(el.attributes, function (a) { var n = a.name;"
        " if (el === root && /^data-tellr-(added|box|selected|hover)$/.test(n)) return;"
        " if (n === 'data-tellr-text' && typeable.indexOf(rel(el)) >= 0) return;"
        " if (n === 'id' || n === 'contenteditable' || n.indexOf('data-tellr-') === 0) bad.push(el.tagName + ' ' + n); }); });"
        " return bad; }", [_copy_sel(added_id), list(typeable)])
    assert found == [], f"the copy carries {found}"


def _duplicate(page, deck, selector: str) -> dict:
    """Arm ``selector`` alone (its own area) and press the bar's Duplicate; answer the one post."""
    _click(page, _own_point(page, deck, selector))
    deck.wait_for_function("() => document.querySelectorAll('[data-tellr-selected]').length === 1")
    _hand(page, "duplicate")
    return _one_hand_edit(page)


# --- rule 12: fill and border --------------------------------------------------------------------------------------


def test_fill_writes_background_color_on_the_nested_row_and_no_fill_writes_transparent(server, context):
    page, deck = _open(server, context, "intro")
    at = _where(deck)
    _click(page, _own_point(page, deck, ROW))
    _hand(page, "fill", RED)
    _round_trip(page)
    assert _layout_posts(page) == [_edit(ROW_ID, None, {"background-color": RED})]
    assert _computed(deck, ROW, "background-color")["background-color"] == RED_RGB
    assert _styles(deck, ROW)["background-color"] == RED_RGB
    _hand(page, "fill", "transparent")
    _round_trip(page)
    assert _layout_posts(page)[1:] == [_edit(ROW_ID, {"background-color": RED}, {"background-color": "transparent"})]
    assert _computed(deck, ROW, "background-color")["background-color"] in ("rgba(0, 0, 0, 0)", "transparent")
    assert _hand_edits(page) == [] and _where(deck) == at


def test_fill_on_a_multi_selection_posts_one_layout_edits_merged_with_what_each_holds(server, context):
    page, deck = _open(server, context, "intro")
    page.evaluate("(id) => window.__cmd({cmd: 'layout', id: id, styles: {translate: '6px 0px'}})", ROW2_ID)
    deck.wait_for_function("(s) => document.querySelector(s).style.translate !== ''", arg=ROW2)
    _click(page, _own_point(page, deck, ROW))
    _click(page, _own_point(page, deck, ROW2), ("Shift",))
    assert _sel_ids(deck) == sorted([ROW_ID, ROW2_ID])
    _hand(page, "fill", "#00a97280")
    _round_trip(page)
    [post] = _layout_posts(page)
    assert _by_id(post) == {
        ROW_ID: {"id": ROW_ID, "before": None, "styles": {"background-color": "#00a97280"}},
        ROW2_ID: {"id": ROW2_ID, "before": {"translate": "6px 0px"},
                  "styles": {"translate": "6px 0px", "background-color": "#00a97280"}},
    }
    for s in (ROW, ROW2):
        assert _computed(deck, s, "background-color")["background-color"] == "rgba(0, 169, 114, 0.5)", s


def test_border_on_a_borderless_row_writes_three_properties_on_a_bordered_row_only_the_colour_and_none_hides_it(
        server, context):
    page, deck = _open(server, context, "intro")
    facts = {s: _computed(deck, s, "border-top-style", "border-top-width") for s in (ROW, ROW2)}
    assert facts[ROW]["border-top-style"] == "none", f"fixture drift: {facts}"
    assert facts[ROW2]["border-top-style"] != "none" and float(facts[ROW2]["border-top-width"][:-2]) > 0, facts
    _click(page, _own_point(page, deck, ROW))
    _click(page, _own_point(page, deck, ROW2), ("Shift",))
    _hand(page, "border", NAVY)
    _round_trip(page)
    [post] = _layout_posts(page)
    assert _by_id(post) == {
        ROW_ID: {"id": ROW_ID, "before": None,
                 "styles": {"border-color": NAVY, "border-width": "1px", "border-style": "solid"}},
        ROW2_ID: {"id": ROW2_ID, "before": None, "styles": {"border-color": NAVY}},
    }
    row = _computed(deck, ROW, "border-top-style", "border-top-color", "border-left-style")
    assert row == {"border-top-style": "solid", "border-top-color": NAVY_RGB, "border-left-style": "solid"}, row
    _assert_border_width(deck, ROW, "1px")
    row2 = _computed(deck, ROW2, "border-top-color", "border-top-width")
    assert row2 == {"border-top-color": NAVY_RGB, "border-top-width": facts[ROW2]["border-top-width"]}, row2
    # No border: border-style none, merged into what each already holds
    _hand(page, "border", "none")
    _round_trip(page)
    items = _by_id(_layout_posts(page)[1])
    assert items[ROW_ID]["styles"] == {"border-color": NAVY, "border-width": "1px", "border-style": "none"}
    assert items[ROW2_ID] == {"id": ROW2_ID, "before": {"border-color": NAVY},
                              "styles": {"border-color": NAVY, "border-style": "none"}}
    for s in (ROW, ROW2):
        assert _computed(deck, s, "border-top-style")["border-top-style"] == "none", s


@pytest.mark.parametrize("op, value", [
    ("fill", "red"), ("fill", "#FF3621"), ("fill", "#f00"), ("fill", "rgb(255, 0, 0)"), ("fill", "none"),
    ("fill", None), ("fill", 7), ("border", "transparent"), ("border", "#FF3621"), ("border", "solid"),
    ("border", None), ("raise", None),
], ids=lambda v: repr(v))
def test_a_hand_command_with_a_bad_op_or_value_is_ignored(op, value, server, context):
    page, deck = _open(server, context, "intro")
    _click(page, _own_point(page, deck, ROW))
    before = _styles(deck, ROW)
    page.evaluate("([op, v]) => window.__cmd(v === null ? {cmd: 'hand', op: op} : {cmd: 'hand', op: op, value: v})",
                  [op, value])
    _round_trip(page)
    assert _layout_posts(page) == [] and _hand_edits(page) == []
    assert _styles(deck, ROW) == before


@pytest.mark.parametrize("state", ["edit-off", "builds-on", "typing", "nothing-selected"])
def test_a_hand_command_is_ignored_with_edit_off_builds_on_while_typing_or_with_nothing_selected(state, server,
                                                                                                context):
    page, deck = _open(server, context, "intro")
    _click(page, _own_point(page, deck, ROW))
    if state == "edit-off":
        _edit_off(page, deck)
    elif state == "builds-on":
        page.evaluate("window.__cmd({cmd: 'builds', value: true})")
        deck.wait_for_function("() => !document.body.classList.contains('builds-off')")
    elif state == "typing":
        _click(page, _text_point(page, deck, ROW_TEXT))
        deck.wait_for_function("(s) => document.querySelector(s).isContentEditable", arg=ROW_TEXT)
    else:
        page.keyboard.press("Escape")
        deck.wait_for_function("() => !document.querySelector('[data-tellr-selected]')")
    for op, value in (("fill", RED), ("border", NAVY), ("front", None), ("back", None), ("duplicate", None),
                      ("delete", None)):
        _hand(page, op, value)
    _round_trip(page)
    assert _layout_posts(page) == [] and _hand_edits(page) == []
    assert _styles(deck, ROW)["background-color"] == "" and _styles(deck, ROW)["z-index"] == ""
    assert deck.evaluate("document.querySelectorAll('[data-tellr-added], [data-tellr-deleted]').length") == 0


# --- rule 12: bring to front and send to back ----------------------------------------------------------------------


def test_front_and_back_set_one_z_index_above_or_below_every_hand_z_index_on_the_topic(server, context):
    page, deck = _open(server, context, "intro")
    assert _computed(deck, ROW, "position")["position"] == "static", "fixture drift: the row is static"
    _click(page, _own_point(page, deck, ROW))
    seq = []
    for op in ("front", "front", "back", "back", "front"):
        _hand(page, op)
        _round_trip(page)
        seq.append(_layout_posts(page)[-1]["styles"])
    assert seq == [{"z-index": "1", "position": "relative"}, {"z-index": "2", "position": "relative"},
                   {"z-index": "-1", "position": "relative"}, {"z-index": "-2", "position": "relative"},
                   {"z-index": "1", "position": "relative"}], "a static row also takes position: relative"
    assert _computed(deck, ROW, "z-index", "position") == {"z-index": "1", "position": "relative"}
    # a second element on the topic: one above the row's 1, and both of a multi-selection get the same value
    _click(page, _own_point(page, deck, ROW2))
    _hand(page, "front")
    _round_trip(page)
    assert _layout_posts(page)[-1] == _edit(ROW2_ID, None, {"z-index": "2", "position": "relative"})
    _click(page, _own_point(page, deck, ROW3), ("Shift",))
    _hand(page, "back")
    _round_trip(page)
    items = _by_id(_layout_posts(page)[-1])
    assert items[ROW2_ID]["styles"] == {"z-index": "-1", "position": "relative"}
    assert items[ROW3_ID] == {"id": ROW3_ID, "before": None, "styles": {"z-index": "-1", "position": "relative"}}


def test_front_on_an_element_already_positioned_writes_only_the_z_index(server, context):
    page, deck = _open(server, context, "big-picture")
    assert _computed(deck, CARD, "position")["position"] == "relative", "fixture drift: the cards are positioned"
    _click(page, _at(page, deck, CARD))
    _hand(page, "front")
    _round_trip(page)
    assert _layout_posts(page) == [_edit(CARD_ID, None, {"z-index": "1"})]


def test_front_and_back_change_what_paints_on_top_where_two_cards_overlap(server, context):
    page, deck = _open(server, context, "big-picture")
    first, card = _box(deck, FIRST_CARD), _box(deck, CARD)
    k = _k(deck, FIRST_CARD)
    shift = round((card["left"] - first["left"]) / k * 0.6)
    page.evaluate("([id, t]) => window.__cmd({cmd: 'layout', id: id, styles: {translate: t + 'px 0px'}})",
                  [FIRST_CARD_ID, shift])
    deck.wait_for_function("(s) => document.querySelector(s).style.translate !== ''", arg=FIRST_CARD)
    _settle(deck)
    first, card = _box(deck, FIRST_CARD), _box(deck, CARD)
    assert first["right"] > card["left"] + 20, f"fixture drift: no overlap {first} {card}"
    ox, oy = (card["left"] + first["right"]) / 2, (max(first["top"], card["top"]) + min(first["bottom"], card["bottom"])) / 2
    assert _hit(deck, ox, oy) == "bp-signal", "the later sibling paints on top before any hand z-index"
    fx, fy = _frame_xy(page)
    _click(page, (round(fx + first["left"] + 10), round(fy + oy)))
    assert _sel_ids(deck) == [FIRST_CARD_ID]
    _hand(page, "front")
    _round_trip(page)
    assert _layout_posts(page)[-1] == _edit(FIRST_CARD_ID, {"translate": f"{shift}px 0px"},
                                            {"translate": f"{shift}px 0px", "z-index": "1"})
    assert _hit(deck, ox, oy) == "bp-system", "Bring to front: the first card is on top"
    _hand(page, "back")
    _round_trip(page)
    assert _layout_posts(page)[-1]["styles"]["z-index"] == "-1"
    assert _hit(deck, ox, oy) == "bp-signal", "Send to back: the other card is on top"
    _click(page, (round(fx + card["right"] - 10), round(fy + oy)))
    assert _sel_ids(deck) == [CARD_ID]
    _hand(page, "back")
    _round_trip(page)
    assert _layout_posts(page)[-1] == _edit(CARD_ID, None, {"z-index": "-2"}), "one below the first card's -1"
    assert _hit(deck, ox, oy) == "bp-system"


def test_send_to_back_keeps_the_card_painted_above_the_slide_and_isolates_the_section_while_a_z_is_negative(
        server, context):
    page, deck = _open(server, context, "big-picture")
    x, y = _at(page, deck, CARD)
    page.mouse.move(2, 2)
    page.wait_for_timeout(150)
    before = _pixel(page, x, y)
    assert _computed(deck, BP_SEC, "isolation")["isolation"] == "auto", "fixture drift"
    _click(page, (x, y))
    _hand(page, "back")
    _round_trip(page)
    assert _layout_posts(page) == [_edit(CARD_ID, None, {"z-index": "-1"})], "isolation is derived, never posted"
    assert _computed(deck, BP_SEC, "isolation")["isolation"] == "isolate"
    assert deck.evaluate("(s) => document.querySelector(s).style.getPropertyValue('isolation')", CARD) == ""
    page.mouse.move(2, 2)
    page.wait_for_timeout(150)
    after = _pixel(page, x, y)
    assert max(abs(a - b) for a, b in zip(before, after)) <= 6, f"the card still paints over the slide: {before} {after}"
    # once the topic holds no negative hand z-index, the section is no longer isolated
    _hand(page, "front")
    _round_trip(page)
    assert _layout_posts(page)[-1]["styles"] == {"z-index": "1"}
    assert _computed(deck, BP_SEC, "isolation")["isolation"] == "auto"


def _inner_point(deck, selector: str, margin: int = 6):
    """A frame point at least ``margin`` px inside the element where the element itself is what the pointer hits."""
    found = deck.evaluate(
        "([s, m]) => { var el = document.querySelector(s), r = el.getBoundingClientRect();"
        " for (var y = Math.ceil(r.top) + m; y < r.bottom - m; y += 2) for (var x = Math.ceil(r.left) + m;"
        " x < r.right - m; x += 3) { if (document.elementFromPoint(x, y) === el) return [x, y]; } return null; }",
        [selector, margin])
    assert found, f"fixture drift: no inner point of {selector} hits it rather than a child"
    return found


def test_send_to_back_on_the_nested_row_keeps_it_above_its_own_card_and_isolates_the_card_while_its_z_is_negative(
        server, context):
    """Rule 12 as amended (task-16b-constraints.md): a derived ``isolation: isolate`` also goes on the parent of every
    element with a negative hand z-index, so Send to back goes behind overlapping siblings, never behind its own
    container's background."""
    page, deck = _open(server, context, "intro")
    assert _computed(deck, GOAL, "isolation")["isolation"] == "auto", "fixture drift"
    _click(page, _own_point(page, deck, ROW))
    _hand(page, "fill", GREEN)
    _round_trip(page)
    assert _layout_posts(page) == [_edit(ROW_ID, None, {"background-color": GREEN})]
    fx, fy = _inner_point(deck, ROW)
    x, y = _page_pt(page, fx, fy)
    page.keyboard.press("Escape")
    deck.wait_for_function("() => !document.querySelector('[data-tellr-selected]')")
    page.mouse.move(2, 2)
    page.wait_for_timeout(150)
    before = _pixel(page, x, y)
    assert max(abs(a - b) for a, b in zip(before, (0, 169, 114))) <= 6, f"fixture drift: the fill shows {before}"
    _click(page, _own_point(page, deck, ROW))
    _hand(page, "back")
    _round_trip(page)
    assert _layout_posts(page)[-1] == _edit(ROW_ID, {"background-color": GREEN},
                                            {"background-color": GREEN, "z-index": "-1", "position": "relative"})
    assert _computed(deck, GOAL, "isolation")["isolation"] == "isolate", "the row's own card is isolated"
    assert deck.evaluate("(s) => document.querySelector(s).style.getPropertyValue('isolation')", ROW) == ""
    page.keyboard.press("Escape")
    deck.wait_for_function("() => !document.querySelector('[data-tellr-selected]')")
    page.mouse.move(2, 2)
    page.wait_for_timeout(150)
    after = _pixel(page, x, y)
    assert max(abs(a - b) for a, b in zip(before, after)) <= 6, \
        f"the row still paints above its own card's background: {before} -> {after}"
    # once the card holds no negative hand z-index, it is no longer isolated
    _click(page, _own_point(page, deck, ROW))
    _hand(page, "front")
    _round_trip(page)
    assert _layout_posts(page)[-1]["styles"]["z-index"] == "1"
    assert _computed(deck, GOAL, "isolation")["isolation"] == "auto"
    assert len(_layout_posts(page)) == 3, "isolation is derived, never posted"


# --- rule 12: duplicate ---------------------------------------------------------------------------------------------


def _assert_placed(deck, source_box: dict, copy_selector: str, k: float) -> None:
    c = _box(deck, copy_selector)
    for edge in ("left", "top"):
        moved = (c[edge] - source_box[edge]) / k
        assert abs(moved - DUPLICATE_OFFSET) <= 1, f"{edge}: {moved:.2f} canvas px, not 16: {source_box} -> {c}"
    for dim in ("w", "h"):
        assert abs(c[dim] - source_box[dim]) / k <= 1, f"the copy keeps the source's size: {source_box} -> {c}"


@pytest.mark.parametrize("topic, source, source_id, parent_kids", [
    ("intro", ROW, ROW_ID, GOAL),
    ("intro", GOAL, GOAL_ID, INTRO_SEC + ' [data-build-id="goal"]'),
    ("big-picture", CARD, CARD_ID, BP_SEC + " .hero"),
], ids=["nested-row", "card-on-the-zoomed-intro", "card-in-the-settled-stage"])
def test_duplicate_places_a_copy_16_canvas_px_right_and_down_at_the_same_size_pushing_nothing(
        topic, source, source_id, parent_kids, server, context):
    page, deck = _open(server, context, topic)
    at = _where(deck)
    k = _k(deck, source)
    src = _box(deck, source)
    siblings = deck.evaluate("(p) => Array.prototype.map.call(document.querySelector(p).children, function (c, i) {"
                             " return i; })", parent_kids)
    kid_sels = [f"{parent_kids} > :nth-child({i + 1})" for i in siblings]
    around = _rects(deck, kid_sels + [parent_kids])
    texts = _texts_of(deck, source)
    tag = deck.evaluate("(s) => document.querySelector(s).localName", source)
    post = _duplicate(page, deck, source)
    added_id = f"{topic}/h1"
    assert post["added"] == [{"id": added_id, "before": None,
                              "entry": {"kind": "copy", "of": source_id, "tag": tag, "texts": texts,
                                        "hidden": []}}]
    assert post["deleted"] == []
    [lay] = post["layout"]
    assert lay["id"] == added_id and lay["before"] is None
    styles = lay["styles"]
    assert set(styles) == {"position", "left", "top", "width", "height"}, styles
    assert styles["position"] == "absolute"
    for p in ("left", "top", "width", "height"):
        assert re.fullmatch(r"(0|-?[1-9][0-9]{0,3})px", styles[p]), (p, styles[p])
    assert abs(int(styles["width"][:-2]) - src["w"] / k) <= 1 and abs(int(styles["height"][:-2]) - src["h"] / k) <= 1
    copy_sel = _copy_sel(added_id)
    _settle(deck)
    placed = deck.evaluate(
        "([c, p]) => { var el = document.querySelector(c); return {n: document.querySelectorAll(c).length,"
        " last: el.parentElement === document.querySelector(p) && el.parentElement.lastElementChild === el,"
        " tag: el.localName, sizing: el.style.getPropertyValue('box-sizing'), margin: el.style.getPropertyValue('margin')}; }",
        [copy_sel, parent_kids])
    assert placed == {"n": 1, "last": True, "tag": tag, "sizing": "border-box", "margin": "0px"}, placed
    _assert_copy_root_clean(deck, added_id, typeable=texts)   # Task 16c rule 9: its texts parts are typeable
    _assert_placed(deck, src, copy_sel, k)
    assert _same_rects(_rects(deck, kid_sels + [parent_kids]), around), "a copy pushes nothing aside"
    # the selection is the copy, armed: its handles show, and an arrow nudges it (not the deck)
    assert _sel_ids(deck) == [added_id]
    _assert_handles_on(deck, copy_sel)
    page.keyboard.press("ArrowRight")
    page.wait_for_function("() => window.__log.some(function (m) { return m.type === 'htmlit:layout-edit'; })",
                           timeout=4000)
    assert _layout_posts(page)[-1]["id"] == added_id
    assert _where(deck) == at


def test_duplicate_carries_the_source_s_own_fill_border_and_z_index_and_numbers_copies_h1_h2_h3(server, context):
    page, deck = _open(server, context, "intro")
    _click(page, _own_point(page, deck, ROW))
    _hand(page, "fill", GREEN)
    _hand(page, "border", NAVY)
    _hand(page, "front")
    _round_trip(page)
    _hand(page, "duplicate")
    post = _one_hand_edit(page)
    [lay] = post["layout"]
    assert lay["id"] == "intro/h1"
    want = {"background-color": GREEN, "border-color": NAVY, "border-width": "1px", "border-style": "solid",
            "z-index": "1", "position": "absolute"}
    assert {p: lay["styles"][p] for p in want} == want, lay
    assert set(lay["styles"]) == set(want) | {"left", "top", "width", "height"}, lay
    copy_sel = _copy_sel("intro/h1")
    assert _computed(deck, copy_sel, "background-color", "border-top-color", "z-index") == {
        "background-color": GREEN_RGB, "border-top-color": NAVY_RGB, "z-index": "1"}
    # two more, from a multi-selection of the row and its sibling: the next ids, one post
    page.keyboard.press("Escape")
    _click(page, _own_point(page, deck, ROW2))
    _click(page, _own_point(page, deck, ROW3), ("Shift",))
    _hand(page, "duplicate")
    posts = _wait_type(page, HAND_EDIT, 2)
    two = posts[1]
    assert sorted(it["id"] for it in two["added"]) == ["intro/h2", "intro/h3"]
    assert sorted(it["entry"]["of"] for it in two["added"]) == sorted([ROW2_ID, ROW3_ID])
    assert sorted(it["id"] for it in two["layout"]) == ["intro/h2", "intro/h3"]
    assert two["deleted"] == []
    assert _sel_ids(deck) == ["intro/h2", "intro/h3"]
    assert _handles(deck) == [], "two selected: no handles, but armed (an arrow nudges both)"
    page.keyboard.press("ArrowDown")
    page.wait_for_function("() => window.__log.some(function (m) { return m.type === 'htmlit:layout-edits'; })",
                           timeout=4000)
    assert set(_by_id(_layout_posts(page)[-1])) == {"intro/h2", "intro/h3"}


def test_duplicate_takes_the_next_free_copy_id_after_a_copy_is_deleted_and_never_replaces_another_copy(server, context):
    """Rule 12: "the next free h<n> of its topic". With h1 deleted and h2 kept, the next copy is h1; a rule that counts
    the copies (h2) would replace the copy already there (Task 16b review, sabotage R4)."""
    page, deck = _open(server, context, "intro")
    _duplicate(page, deck, ROW)
    _hand(page, "duplicate")   # a copy of the copy, selected: intro/h2
    posts = _wait_type(page, HAND_EDIT, 2)
    assert [it["id"] for it in posts[1]["added"]] == ["intro/h2"]
    b1 = _box(deck, _copy_sel("intro/h1"))
    page.keyboard.press("Escape")
    _click(page, _page_pt(page, b1["left"] + 3, b1["top"] + 3))   # h1's corner, clear of h2 (16 px right and down)
    assert _sel_ids(deck) == ["intro/h1"]
    _hand(page, "delete")
    posts = _wait_type(page, HAND_EDIT, 3)
    assert [(it["id"], it["entry"]) for it in posts[2]["added"]] == [("intro/h1", None)]
    _click(page, _own_point(page, deck, _copy_sel("intro/h2")))
    assert _sel_ids(deck) == ["intro/h2"]
    _hand(page, "duplicate")
    posts = _wait_type(page, HAND_EDIT, 4)
    assert [it["id"] for it in posts[3]["added"]] == ["intro/h1"], posts[3]["added"]
    assert posts[3]["added"][0]["entry"]["of"] == ROW_ID
    assert sorted(deck.evaluate("() => Array.prototype.map.call(document.querySelectorAll('[data-tellr-added]'),"
                                " function (e) { return e.getAttribute('data-tellr-added'); })")) == ["intro/h1",
                                                                                                    "intro/h2"]


def test_duplicate_of_an_element_inside_a_selected_one_copies_only_the_outer_one(server, context):
    page, deck = _open(server, context, "intro")
    _click(page, _own_point(page, deck, GOAL))
    _click(page, _own_point(page, deck, ROW), ("Shift",))
    assert _sel_ids(deck) == sorted([GOAL_ID, ROW_ID])
    _hand(page, "duplicate")
    post = _one_hand_edit(page)
    assert [it["entry"]["of"] for it in post["added"]] == [GOAL_ID]


def test_duplicate_is_refused_for_a_selection_that_holds_a_canvas_and_an_svg_chart_duplicates(server, context):
    page, deck = _open(server, context, "intro")
    deck.evaluate("(s) => { var c = document.createElement('canvas'); c.width = 20; c.height = 10;"
                  " document.querySelector(s).appendChild(c); }", ROW)
    _click(page, _own_point(page, deck, ROW))
    _round_trip(page)
    assert _selections(page)[-1]["canDuplicate"] is False
    _hand(page, "duplicate")
    page.keyboard.press("Meta+d")
    _round_trip(page)
    assert _hand_edits(page) == [] and deck.evaluate("document.querySelectorAll('[data-tellr-added]').length") == 0
    # html-it 0.5.3 draws its charts as inline svg, which duplicates
    page2, deck2 = _open(server, context, "big-picture")
    _arm(page2, deck2, CHART, how="centre")
    _round_trip(page2)
    assert _selections(page2)[-1]["canDuplicate"] is True
    _hand(page2, "duplicate")
    post = _one_hand_edit(page2)
    assert post["added"][0]["entry"]["of"] == CHART_ID and post["added"][0]["entry"]["tag"] == "svg"
    assert post["added"][0]["entry"]["texts"] == {}, "nothing inside an svg is a text"


def test_a_copy_keeps_the_text_it_had_when_it_was_made_after_its_source_is_retyped(server, context):
    page, deck = _open(server, context, "intro")
    # retype the source first: the copy's snapshot is the text at duplication, not the text as built
    _click(page, _text_point(page, deck, ROW_TEXT))
    deck.wait_for_function("(s) => document.querySelector(s).isContentEditable", arg=ROW_TEXT)
    page.keyboard.press("End")
    page.keyboard.type(" now")
    page.keyboard.press("Enter")
    page.wait_for_function("() => window.__log.some(function (m) { return m.type === 'htmlit:text-edit'; })")
    _hand(page, "duplicate")   # the selection is the row (unarmed after typing): the command still acts
    post = _one_hand_edit(page)
    assert post["added"][0]["entry"]["texts"]["0"] == "Cause in minutes now"
    copy_text = _copy_sel("intro/h1") + " > .qt"
    assert deck.evaluate("(s) => document.querySelector(s).textContent", copy_text) == "Cause in minutes now"
    # retype the source again: the copy keeps its own text
    page.keyboard.press("Escape")
    _click(page, _text_point(page, deck, ROW_TEXT))
    deck.wait_for_function("(s) => document.querySelector(s).isContentEditable", arg=ROW_TEXT)
    page.keyboard.press("End")
    page.keyboard.type(" again")
    page.keyboard.press("Enter")
    page.wait_for_function("() => window.__log.filter(function (m) { return m.type === 'htmlit:text-edit'; })"
                           ".length >= 2")
    edits = _posted(page, "htmlit:text-edit")
    assert [e["id"] for e in edits] == [ROW_TEXT_ID, ROW_TEXT_ID], "the source keeps its id with a copy beside it"
    assert deck.evaluate("(s) => document.querySelector(s).textContent", copy_text) == "Cause in minutes now"


def test_with_a_copy_present_built_ids_stay_put_for_typing_layout_and_a_drag(server, context):
    page, deck = _open(server, context, "intro")
    texts = _duplicate(page, deck, ROW)["added"][0]["entry"]["texts"]
    page.keyboard.press("Escape")
    # typing on a later sibling's text posts that text's as-built id
    _click(page, _text_point(page, deck, ROW3_TEXT))
    deck.wait_for_function("(s) => document.querySelector(s).isContentEditable", arg=ROW3_TEXT)
    page.keyboard.press("End")
    page.keyboard.type(" MK")
    page.keyboard.press("Enter")
    page.wait_for_function("() => window.__log.some(function (m) { return m.type === 'htmlit:text-edit'; })")
    assert [e["id"] for e in _posted(page, "htmlit:text-edit")] == [ROW3_TEXT_ID]
    # the layout command on a later sibling's id moves that sibling, never the copy
    page.evaluate("(id) => window.__cmd({cmd: 'layout', id: id, styles: {translate: '9px 0px'}})", ROW3_ID)
    deck.wait_for_function("(s) => document.querySelector(s).style.translate !== ''", arg=ROW3)
    assert _inline(deck, _copy_sel("intro/h1"))["translate"] == ""
    # a drag of a later sibling posts its as-built id
    page.keyboard.press("Escape")
    k = _k(deck, ROW2)
    _drag(page, _own_point(page, deck, ROW2), (0, -3 - round(4 * k)), keys=("Alt",))
    _round_trip(page)
    assert _layout_posts(page)[-1]["id"] == ROW2_ID
    # Task 16c rule 9 replaces "nothing inside the copy carries a text id, and a click on its text types nothing": the
    # copy's typeable parts are exactly its texts keys, none marked with a built path id, and a click on one types in
    # the copy's own part, never in its source's, posting no text edit
    marks = deck.evaluate("() => Array.prototype.map.call(document.querySelectorAll('[data-tellr-added] [data-tellr-text]'),"
                          " function (e) { return e.getAttribute('data-tellr-text'); })")
    assert len(marks) == len(texts), (marks, texts)
    assert not any(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,79}/\d{1,3}(?:\.\d{1,3}){0,15}", m) for m in marks), marks
    copy_qs = _copy_sel("intro/h1") + " > .qs"
    _click(page, _text_point(page, deck, copy_qs))
    deck.wait_for_function("(s) => document.querySelector(s).isContentEditable", arg=copy_qs)
    assert _editable(deck) == 1 and not deck.evaluate("(s) => document.querySelector(s).isContentEditable", ROW + " > .qs")
    page.keyboard.press("Escape")
    deck.wait_for_function("(s) => !document.querySelector(s).isContentEditable", arg=copy_qs)
    _round_trip(page)
    assert [e["id"] for e in _posted(page, "htmlit:text-edit")] == [ROW3_TEXT_ID], "the copy's typing posts no text edit"


def test_a_copy_is_selectable_movable_and_recolourable_by_its_id_and_its_insides_are_not_selectable(server, context):
    page, deck = _open(server, context, "intro")
    post = _duplicate(page, deck, GOAL)
    copy_sel = _copy_sel("intro/h1")
    layout = post["layout"][0]["styles"]
    page.keyboard.press("Escape")
    deck.wait_for_function("() => !document.querySelector('[data-tellr-selected]')")
    marked = deck.evaluate("(c) => ({root: document.querySelector(c).hasAttribute('data-tellr-box'),"
                           " inside: document.querySelectorAll(c + ' [data-tellr-box]').length})", copy_sel)
    assert marked == {"root": True, "inside": 0}, "the copy root is selectable, nothing inside it is"
    # a click on a row inside the copy selects the copy itself
    inner_row = copy_sel + " > div.iq:nth-of-type(1)"
    _click(page, _own_point(page, deck, inner_row))
    assert _sel_ids(deck) == ["intro/h1"]
    _assert_handles_on(deck, copy_sel)
    _hand(page, "fill", GREEN)
    _round_trip(page)
    assert _layout_posts(page)[-1] == _edit("intro/h1", layout, {**layout, "background-color": GREEN})
    k = _k(deck, copy_sel)
    _drag(page, _own_point(page, deck, copy_sel), (round(20 * k), 0), keys=("Alt",))
    _round_trip(page)
    moved = _layout_posts(page)[-1]
    assert moved["id"] == "intro/h1" and moved["before"] == {**layout, "background-color": GREEN}
    assert {p: v for p, v in moved["styles"].items() if p != "translate"} == {**layout, "background-color": GREEN}
    assert moved["styles"]["translate"] in ("20px 0px", "19px 0px", "21px 0px"), moved


# --- rule 12: delete --------------------------------------------------------------------------------------------


def test_delete_hides_the_row_and_its_insides_keeps_its_neighbours_and_posts_one_hand_edit(server, context):
    page, deck = _open(server, context, "intro")
    at = _where(deck)
    around = _rects(deck, [ROW, ROW2, ROW3, GOAL])
    row_pt = _own_point(page, deck, ROW)
    _click(page, row_pt)
    page.keyboard.press("Delete")
    post = _one_hand_edit(page)
    assert post == {"type": HAND_EDIT, "version": 1, "layout": [], "added": [],
                    "deleted": [{"id": ROW_ID, "before": None, "entry": {"tag": "div"}}]}
    state = deck.evaluate(
        "(s) => { var el = document.querySelector(s); return {deleted: el.hasAttribute('data-tellr-deleted'),"
        " hidden: el.getAttribute('aria-hidden'), box: el.hasAttribute('data-tellr-box'),"
        " vis: [el].concat(Array.prototype.slice.call(el.querySelectorAll('*'))).map(function (e) {"
        " return getComputedStyle(e).visibility; })}; }", ROW)
    assert state["deleted"] and state["hidden"] == "true" and state["box"] is False, state
    assert set(state["vis"]) == {"hidden"}, f"the row and everything inside it render nothing: {state}"
    now = _rects(deck, [ROW, ROW2, ROW3, GOAL])
    assert _same_rects(now, around), "it keeps its footprint, so nothing moves"
    assert _sel_ids(deck) == [] and _handles(deck) == []
    _round_trip(page)
    assert _where(deck) == at, "Delete never pages"


def test_a_deleted_row_is_never_selected_by_a_click_a_modifier_click_or_a_marquee(server, context):
    page, deck = _open(server, context, "intro")
    row_pt = _own_point(page, deck, ROW)
    r1, r3 = _box(deck, ROW), _box(deck, ROW3)
    _click(page, row_pt)
    page.keyboard.press("Backspace")
    _one_hand_edit(page)
    _click(page, row_pt)
    assert _sel_ids(deck) == [GOAL_ID], "the click lands on the card around it"
    _click(page, row_pt, ("Shift",))
    assert _sel_ids(deck) == [], "a modifier click toggles the card, never the deleted row"
    _click(page, row_pt, ("Shift",))
    assert _sel_ids(deck) == [GOAL_ID]
    start = _background_point(page, deck, "intro", r1["top"] - 4)
    end = _page_pt(page, r1["right"] + 4, r3["bottom"] + 5)
    _drag_to(page, start, end)
    page.wait_for_timeout(150)
    assert _sel_ids(deck) == sorted([ROW2_ID, ROW3_ID]), "the marquee takes the rows still there"
    assert len(_hand_edits(page)) == 1


def test_a_deleted_element_is_not_a_snap_target(server, context):
    page, deck = _open(server, context, "end")
    k = _k(deck, LOCKUP)
    legal, lock0 = _box(deck, LEGAL), _box(deck, LOCKUP)
    dx = round(legal["right"] + 3 * k - lock0["left"])
    _assert_only_snap(deck, LOCKUP, dx, legal["right"], k)   # the legal's right edge is the only target near
    _arm(page, deck, LEGAL, how="text")
    page.keyboard.press("Delete")
    post = _one_hand_edit(page)
    assert post["deleted"] == [{"id": LEGAL_ID, "before": None, "entry": {"tag": deck.evaluate(
        "(s) => document.querySelector(s).localName", LEGAL)}}]
    _drag(page, _text_point(page, deck, LOCKUP), (dx, 0), release=False)
    assert _guides(deck) == [], "no guide to a deleted element"
    page.mouse.up()
    _round_trip(page)
    _settle(deck)
    assert abs(_box(deck, LOCKUP)["left"] - (lock0["left"] + dx)) <= 1.5, "the lockup lands where it was dragged"
    assert _layout_posts(page)[-1]["id"] == LOCKUP_ID


def test_delete_of_several_deletes_only_the_outermost(server, context):
    page, deck = _open(server, context, "intro")
    _click(page, _own_point(page, deck, GOAL))
    _click(page, _own_point(page, deck, ROW), ("Shift",))
    _hand(page, "delete")
    post = _one_hand_edit(page)
    assert post["deleted"] == [{"id": GOAL_ID, "before": None, "entry": {"tag": "div"}}]


def test_delete_of_a_copy_removes_it_and_posts_its_added_and_layout_nulls(server, context):
    page, deck = _open(server, context, "intro")
    around = _rects(deck, [ROW, ROW2, ROW3, GOAL])
    dup = _duplicate(page, deck, ROW)
    entry, layout = dup["added"][0]["entry"], dup["layout"][0]["styles"]
    assert _sel_ids(deck) == ["intro/h1"]
    page.keyboard.press("Delete")
    posts = _wait_type(page, HAND_EDIT, 2)
    assert posts[1] == {"type": HAND_EDIT, "version": 1,
                        "layout": [{"id": "intro/h1", "before": layout, "styles": None}],
                        "added": [{"id": "intro/h1", "before": entry, "entry": None}], "deleted": []}
    assert deck.evaluate("document.querySelectorAll('[data-tellr-added]').length") == 0
    assert _same_rects(_rects(deck, [ROW, ROW2, ROW3, GOAL]), around)
    assert _sel_ids(deck) == []


def test_a_copy_outlives_its_deleted_source_and_hides_with_a_deleted_parent(server, context):
    page, deck = _open(server, context, "intro")
    _duplicate(page, deck, ROW)
    page.keyboard.press("Escape")
    _click(page, _own_point(page, deck, ROW))
    assert _sel_ids(deck) == [ROW_ID]
    page.keyboard.press("Delete")
    _wait_type(page, HAND_EDIT, 2)
    copy_sel = _copy_sel("intro/h1")
    assert _computed(deck, copy_sel, "visibility")["visibility"] == "visible"
    assert not deck.evaluate("(c) => document.querySelector(c).hasAttribute('data-tellr-deleted')", copy_sel)
    _click(page, _own_point(page, deck, GOAL))
    page.keyboard.press("Delete")
    _wait_type(page, HAND_EDIT, 3)
    assert _computed(deck, copy_sel, "visibility")["visibility"] == "hidden", "a copy inside a deleted card hides"


# --- rules 3 and 7a, amended after the review (I-1): a copy keeps its source's deletes ---------------------------


GOAL_ROW2_PATH = "2"     # ROW2 (intro/1.0.0.0.0.2) is the goal card's third element child


def _hidden_state(target, selector: str) -> dict:
    return target.evaluate(
        "(s) => { var el = document.querySelector(s); return {d: el.hasAttribute('data-tellr-deleted'),"
        " a: el.getAttribute('aria-hidden'), v: [el].concat(Array.prototype.slice.call(el.querySelectorAll('*')))"
        ".map(function (e) { return getComputedStyle(e).visibility; }), h: el.getBoundingClientRect().height,"
        " shown: getComputedStyle(el.closest('section.slide')).display !== 'none'}; }", selector)


def _assert_hidden(target, selector: str) -> dict:
    st = _hidden_state(target, selector)
    assert st["d"] and st["a"] == "true" and set(st["v"]) == {"hidden"}, f"{selector} renders nothing: {st}"
    return st


def test_a_copy_of_a_card_whose_row_was_deleted_keeps_that_row_hidden_even_after_the_source_row_is_shown_again(
        server, context):
    page, deck = _open(server, context, "intro")
    _click(page, _own_point(page, deck, ROW2))
    page.keyboard.press("Delete")
    first = _one_hand_edit(page)
    assert first["deleted"] == [{"id": ROW2_ID, "before": None, "entry": {"tag": "div"}}]
    row2_h = _box(deck, ROW2)["h"]
    all_texts = _texts_of(deck, GOAL)
    want_texts = {k: v for k, v in all_texts.items()
                  if k != GOAL_ROW2_PATH and not k.startswith(GOAL_ROW2_PATH + ".")}
    assert len(want_texts) < len(all_texts), f"fixture drift: the deleted row holds text: {all_texts}"
    src = _box(deck, GOAL)
    k = _k(deck, GOAL)
    _click(page, _own_point(page, deck, GOAL))
    assert _sel_ids(deck) == [GOAL_ID]
    _hand(page, "duplicate")
    posts = _wait_type(page, HAND_EDIT, 2)
    [added] = posts[1]["added"]
    assert added == {"id": "intro/h1", "before": None,
                     "entry": {"kind": "copy", "of": GOAL_ID, "tag": "div", "texts": want_texts,
                               "hidden": [GOAL_ROW2_PATH]}}, "the deleted row is hidden in the copy, and holds no text"
    assert posts[1]["deleted"] == []
    copy_sel = _copy_sel("intro/h1")
    copy_row = f"{copy_sel} > :nth-child({int(GOAL_ROW2_PATH) + 1})"
    _settle(deck)
    st = _assert_hidden(deck, copy_row)
    assert abs(st["h"] - row2_h) <= 1, "the hidden row keeps its footprint in the copy"
    assert deck.evaluate("(c) => document.querySelectorAll(c + ' [data-tellr-deleted]').length", copy_sel) == 1
    _assert_placed(deck, src, copy_sel, k)   # the copy keeps the card's size, the hidden row's space included
    # show the source's row again (the put-back of its delete): the copy's row stays hidden
    page.evaluate("(id) => window.__cmd({cmd: 'deleted', id: id, entry: null})", ROW2_ID)
    deck.wait_for_function("(s) => !document.querySelector(s).hasAttribute('data-tellr-deleted')", arg=ROW2)
    assert _computed(deck, ROW2, "visibility")["visibility"] == "visible"
    _assert_hidden(deck, copy_row)
    # and the copy's row is not selectable: a click there selects the copy itself
    mid = deck.evaluate("(s) => { var r = document.querySelector(s).getBoundingClientRect();"
                        " return [r.left + r.width / 2, r.top + r.height / 2]; }", copy_row)
    page.keyboard.press("Escape")
    _click(page, _page_pt(page, *mid))
    assert _sel_ids(deck) == ["intro/h1"]


def test_a_copy_s_hidden_list_names_only_the_outermost_deleted_part(server, context):
    """Rule 3 (amended): ``hidden`` holds the outermost deleted elements only. Delete a row of the goal card, then the
    card, then duplicate the build step around the card: the list is the card's path alone, never the row inside it
    (Task 16b re-review, sabotage F4)."""
    step_id = GOAL_ID.rsplit(".", 1)[0]   # the goal card's parent, its build step
    page, deck = _open(server, context, "intro")
    _click(page, _own_point(page, deck, ROW2))
    page.keyboard.press("Delete")
    assert [it["id"] for it in _one_hand_edit(page)["deleted"]] == [ROW2_ID]
    goal_pt = _own_point(page, deck, GOAL)
    _click(page, goal_pt)
    assert _sel_ids(deck) == [GOAL_ID]
    page.keyboard.press("Delete")
    posts = _wait_type(page, HAND_EDIT, 2)
    assert [it["id"] for it in posts[1]["deleted"]] == [GOAL_ID]
    _click(page, goal_pt)   # the hidden card takes no hit: its build step is under the pointer
    assert _sel_ids(deck) == [step_id]
    _hand(page, "duplicate")
    posts = _wait_type(page, HAND_EDIT, 3)
    [added] = posts[2]["added"]
    card_path = GOAL_ID.rsplit(".", 1)[1]
    assert added["entry"]["of"] == step_id and added["entry"]["hidden"] == [card_path], added
    assert not any(k == card_path or k.startswith(card_path + ".") for k in added["entry"]["texts"]), added


# --- rule 13: the keys -----------------------------------------------------------------------------------------------


def _record_keys(deck) -> None:
    """A listener where html-it keeps its own key handlers (document), recording what reaches it."""
    deck.evaluate("() => { window.__keys = []; document.addEventListener('keydown', function (e) {"
                  " window.__keys.push(e.key); }, true); }")


def test_delete_backspace_and_cmd_or_ctrl_d_act_only_on_an_armed_selection_with_no_typing(server, context):
    page, deck = _open(server, context, "intro")
    at = _where(deck)
    _record_keys(deck)
    # nothing selected: today's meaning, the keys reach the deck
    for key in ("Delete", "Backspace", "Meta+d", "Control+d"):
        page.keyboard.press(key)
    _round_trip(page)
    assert _hand_edits(page) == []
    assert deck.evaluate("window.__keys.filter(function (k) { return k === 'Delete' || k === 'Backspace'; }).length") == 2
    # an unarmed selection (a click on text types): Backspace is the text's, nothing is deleted
    _click(page, _text_point(page, deck, ROW_TEXT))
    deck.wait_for_function("(s) => document.querySelector(s).isContentEditable", arg=ROW_TEXT)
    page.keyboard.press("End")
    page.keyboard.press("Backspace")
    assert deck.evaluate("(s) => document.querySelector(s).textContent", ROW_TEXT) == "Cause in minute"
    page.keyboard.press("Meta+d")
    page.keyboard.press("Escape")   # the typing's: the text goes back, the selection stays, unarmed
    deck.wait_for_function("(s) => !document.querySelector(s).isContentEditable", arg=ROW_TEXT)
    assert _sel_ids(deck) == [ROW_ID] and _handles(deck) == []
    deck.evaluate("() => { window.__keys = []; }")
    for key in ("Delete", "Backspace", "Meta+d", "Control+d"):
        page.keyboard.press(key)
    _round_trip(page)
    assert _hand_edits(page) == [], "an unarmed selection keeps the keys' own meaning"
    assert not deck.evaluate("(s) => document.querySelector(s).hasAttribute('data-tellr-deleted')", ROW)
    assert "Delete" in deck.evaluate("window.__keys") and "Backspace" in deck.evaluate("window.__keys")
    # armed: Ctrl+D duplicates, Cmd+D duplicates the copy's... (the selection is the copy now), Delete deletes
    _click(page, _own_point(page, deck, ROW2))
    deck.evaluate("() => { window.__keys = []; }")
    page.keyboard.press("Control+d")
    first = _one_hand_edit(page)
    assert first["added"][0]["entry"]["of"] == ROW2_ID
    page.keyboard.press("Escape")
    _click(page, _own_point(page, deck, ROW3))
    page.keyboard.press("Meta+d")
    posts = _wait_type(page, HAND_EDIT, 2)
    assert posts[1]["added"][0]["entry"]["of"] == ROW3_ID
    page.keyboard.press("Escape")
    _click(page, _own_point(page, deck, ROW2))
    page.keyboard.press("Backspace")
    posts = _wait_type(page, HAND_EDIT, 3)
    assert posts[2]["deleted"] == [{"id": ROW2_ID, "before": None, "entry": {"tag": "div"}}]
    assert deck.evaluate("window.__keys.filter(function (k) { return k === 'd' || k === 'Backspace'; })") == [], \
        "an armed key is stopped before html-it's handlers"
    _round_trip(page)
    assert _where(deck) == at


def test_with_edit_off_the_keys_do_nothing(server, context):
    page, deck = _open(server, context, "intro")
    _click(page, _own_point(page, deck, ROW))
    _edit_off(page, deck)
    for key in ("Delete", "Backspace", "Meta+d", "Control+d"):
        page.keyboard.press(key)
    _round_trip(page)
    assert _hand_edits(page) == []
    assert deck.evaluate("document.querySelectorAll('[data-tellr-added], [data-tellr-deleted]').length") == 0


# --- rule 14: htmlit:selection ---------------------------------------------------------------------------------


_SWATCH_JS = r"""
function parseColor(v){ v = v.trim(); var hex = /^#([0-9a-f]{3}|[0-9a-f]{4}|[0-9a-f]{6}|[0-9a-f]{8})$/i.exec(v);
 if(hex){ var h = hex[1].toLowerCase(); if(h.length <= 4) h = h.split('').map(function(c){return c+c;}).join('');
   var n = function(i){ return parseInt(h.slice(i, i+2), 16); }; return {r:n(0), g:n(2), b:n(4), a: h.length === 8 ? n(6)/255 : 1}; }
 var NUM = '(\\d{1,3}(?:\\.\\d+)?)', AL = '(\\d*\\.?\\d+%?)';
 var C = new RegExp('^rgba?\\(\\s*'+NUM+'\\s*,\\s*'+NUM+'\\s*,\\s*'+NUM+'\\s*(?:,\\s*'+AL+'\\s*)?\\)$', 'i');
 var S = new RegExp('^rgba?\\(\\s*'+NUM+'\\s+'+NUM+'\\s+'+NUM+'\\s*(?:\\/\\s*'+AL+'\\s*)?\\)$', 'i');
 var m = C.exec(v) || S.exec(v); if(!m) return null;
 function ch(s){ var n = Number(s); return isFinite(n) && n >= 0 && n <= 255 ? Math.round(n) : null; }
 function al(s){ if(s === undefined) return 1; var p = s.slice(-1) === '%'; var n = Number(p ? s.slice(0,-1) : s);
   if(!isFinite(n)) return null; var a = p ? n/100 : n; return a >= 0 && a <= 1 ? a : null; }
 var r = ch(m[1]), g = ch(m[2]), b = ch(m[3]), a = al(m[4]); if(r===null||g===null||b===null||a===null) return null;
 return {r:r,g:g,b:b,a:a}; }
function hx2(n){ return Math.round(n).toString(16).padStart(2,'0'); }
function toHex(c){ var ab = Math.round(c.a*255); return '#'+hx2(c.r)+hx2(c.g)+hx2(c.b)+(ab < 255 ? hx2(ab) : ''); }
function deckSwatches(css, html){ var max = 10, counts = new Map();
 ((css + '\n' + html).match(/(?<!&)#[0-9a-f]{3,8}\b|rgba?\([^)]*\)/gi) || []).forEach(function(l){ var c = parseColor(l);
   if(!c || c.a === 0) return; var h = toHex(c); counts.set(h, (counts.get(h)||0)+1); });
 var ranked = Array.from(counts.entries()).sort(function(x,y){ return y[1]-x[1]; }).map(function(e){ return e[0]; });
 var basics = ['#000000','#ffffff'].filter(function(b){ return ranked.slice(0, max).indexOf(b) < 0; });
 return ranked.filter(function(h){ return basics.indexOf(h) < 0; }).slice(0, max - basics.length).concat(basics); }
"""


def _served_css() -> str:
    html = htmlit_deck.render(STORY, "deck.html")
    return "\n".join(re.findall(r"<style\b[^>]*>(.*?)</style>", html, re.S))


def test_the_selection_message_carries_count_fill_border_can_duplicate_and_the_deck_s_swatches(server, context):
    page, deck = _open(server, context, "intro")
    want_swatches = deck.evaluate("(css) => { " + _SWATCH_JS + " return deckSwatches(css,"
                                  " document.querySelector('section.slide.active').outerHTML); }", _served_css())
    assert len(want_swatches) == 10 and want_swatches[-1] == "#000000", f"fixture drift: {want_swatches}"
    _click(page, _own_point(page, deck, ROW))
    sel = _wait_type(page, SELECTION, 1)[-1]
    assert set(sel) == {"type", "version", "count", "fill", "border", "canDuplicate", "swatches"}, sel
    assert {k: sel[k] for k in ("version", "count", "fill", "border", "canDuplicate")} == {
        "version": 1, "count": 1, "fill": None, "border": None, "canDuplicate": True}
    sw = sel["swatches"]
    assert len(sw) <= 10 and all(re.fullmatch(r"#[0-9a-f]{6}([0-9a-f]{2})?", s) for s in sw), sw
    assert len(set(sw)) == len(sw) and set(sw) == set(want_swatches) and sw[-1] == "#000000", (sw, want_swatches)
    n = len(_selections(page))
    _hand(page, "fill", RED)
    _round_trip(page)
    assert len(_selections(page)) > n and _selections(page)[-1]["fill"] == RED, "a fill change posts the selection"
    _hand(page, "border", NAVY)
    _round_trip(page)
    assert _selections(page)[-1]["border"] == NAVY and _selections(page)[-1]["fill"] == RED
    # two selected, only one filled: no shared fill
    _click(page, _own_point(page, deck, ROW2), ("Shift",))
    _round_trip(page)
    last = _selections(page)[-1]
    assert (last["count"], last["fill"], last["border"]) == (2, None, None), last
    _hand(page, "fill", GREEN)
    _round_trip(page)
    assert _selections(page)[-1]["fill"] == GREEN, "both now carry the same fill"
    _hand(page, "fill", "transparent")
    _round_trip(page)
    assert _selections(page)[-1]["fill"] in ("transparent", None)
    page.keyboard.press("Escape")
    _round_trip(page)
    assert _selections(page)[-1]["count"] == 0
    _click(page, _own_point(page, deck, ROW3))
    _round_trip(page)
    assert _selections(page)[-1]["count"] == 1
    _edit_off(page, deck)
    _round_trip(page)
    assert _selections(page)[-1]["count"] == 0, "editing off posts an empty selection"


# --- rule 11: the put-back commands ------------------------------------------------------------------------------


def test_the_added_and_deleted_commands_put_a_copy_and_a_delete_back_and_post_nothing(server, context):
    page, deck = _open(server, context, "intro")
    dup = _duplicate(page, deck, ROW)
    entry, layout = dup["added"][0]["entry"], dup["layout"][0]["styles"]
    copy_sel = _copy_sel("intro/h1")
    placed = _box(deck, copy_sel)
    n_posts = len(_layout_posts(page)) + len(_hand_edits(page))
    page.evaluate("() => window.__cmd({cmd: 'added', id: 'intro/h1', entry: null})")
    deck.wait_for_function("(c) => !document.querySelector(c)", arg=copy_sel)
    page.evaluate("([e]) => window.__cmd({cmd: 'added', id: 'intro/h1', entry: e})", [entry])
    deck.wait_for_function("(c) => !!document.querySelector(c)", arg=copy_sel)
    page.evaluate("([s]) => window.__cmd({cmd: 'layout', id: 'intro/h1', styles: s})", [layout])
    _round_trip(page)
    _settle(deck)
    _assert_copy_root_clean(deck, "intro/h1", typeable=entry["texts"])   # Task 16c rule 9
    back = _box(deck, copy_sel)
    assert all(abs(back[k] - placed[k]) <= 0.5 for k in ("left", "top", "w", "h")), (placed, back)
    assert _texts_of(deck, copy_sel) == entry["texts"]
    page.evaluate("(id) => window.__cmd({cmd: 'deleted', id: id, entry: {tag: 'div'}})", ROW2_ID)
    deck.wait_for_function("(s) => document.querySelector(s).hasAttribute('data-tellr-deleted')", arg=ROW2)
    assert _computed(deck, ROW2, "visibility")["visibility"] == "hidden"
    page.evaluate("(id) => window.__cmd({cmd: 'deleted', id: id, entry: null})", ROW2_ID)
    deck.wait_for_function("(s) => !document.querySelector(s).hasAttribute('data-tellr-deleted')", arg=ROW2)
    assert _computed(deck, ROW2, "visibility")["visibility"] == "visible"
    assert deck.evaluate("(s) => document.querySelector(s).getAttribute('aria-hidden')", ROW2) is None
    _round_trip(page)
    assert len(_layout_posts(page)) + len(_hand_edits(page)) == n_posts, "a put-back posts no edit"


# --- rule 7: boot apply, in every context ------------------------------------------------------------------------

COPY_TEXTS = {"0": "MK-COPY cause", "1": "MK-COPY sub"}
BOOT_COPY = {"kind": "copy", "of": ROW_ID, "tag": "div", "texts": COPY_TEXTS, "hidden": []}
BOOT_COPY_LAYOUT = {"position": "absolute", "left": "40px", "top": "60px", "width": "300px", "height": "40px",
                    "background-color": "#00a97280"}
BOOT_ADDED = {
    "intro/h1": BOOT_COPY,
    "intro/h2": {"kind": "copy", "of": ROW_TEXT_ID, "tag": "span", "texts": {}, "hidden": []},   # a span: skipped
    "intro/h3": {"kind": "copy", "of": ROW3_ID, "tag": "p", "texts": {}, "hidden": []},            # another tag: skipped
    "big-picture/h1": {"kind": "copy", "of": CHART_DOT_ID, "tag": "circle", "texts": {}, "hidden": []},  # in an svg
}
BOOT_DELETED = {ROW2_ID: {"tag": "div"}, ROW3_ID: {"tag": "span"}, CHART_DOT_ID: {"tag": "circle"}}
BOOT_LAYOUT = {
    "intro/h1": BOOT_COPY_LAYOUT,
    "intro/h2": {"left": "5px"},
    ROW_ID: {"background-color": GREEN, "border-color": NAVY, "border-width": "2px", "border-style": "solid"},
    ROW3_ID: {"translate": "3px 0px"},
}
BOOT_TEXT = {ROW_TEXT_ID: {"old": "Cause in minutes", "text": "MK-SOURCE retyped"}}


def _boot_story() -> dict:
    story = copy.deepcopy(STORY)
    story.setdefault("deck", {}).update(copy.deepcopy({"added": BOOT_ADDED, "deleted": BOOT_DELETED,
                                                       "layout": BOOT_LAYOUT, "text": BOOT_TEXT}))
    return story


def _assert_boot_applied(target) -> None:
    target.wait_for_function("() => !!document.querySelector('[data-tellr-added=\"intro/h1\"]')")
    c = _copy_sel("intro/h1")
    facts = target.evaluate(
        "([c, goal]) => { var el = document.querySelector(c); return {n: document.querySelectorAll('[data-tellr-added]').length,"
        " parent: el.parentElement === document.querySelector(goal), last: el.parentElement.lastElementChild === el,"
        " cls: el.className, tag: el.localName, qt: el.querySelector('.qt').textContent, qs: el.querySelector('.qs').textContent}; }",
        [c, GOAL])
    assert facts == {"n": 1, "parent": True, "last": True, "cls": "iq", "tag": "div", "qt": "MK-COPY cause",
                     "qs": "MK-COPY sub"}, facts
    _assert_copy_root_clean(target, "intro/h1")
    st = _styles(target, c)
    assert {p: st[p] for p in ("position", "left", "top", "width", "height")} == {
        "position": "absolute", "left": "40px", "top": "60px", "width": "300px", "height": "40px"}, st
    assert _computed(target, c, "background-color", "box-sizing", "margin-top") == {
        "background-color": "rgba(0, 169, 114, 0.5)", "box-sizing": "border-box", "margin-top": "0px"}
    # the source: its own fill and border, and its retyped text (the copy keeps its own snapshot)
    assert _computed(target, ROW, "background-color", "border-top-style", "border-top-color") == {
        "background-color": GREEN_RGB, "border-top-style": "solid", "border-top-color": NAVY_RGB}
    _assert_border_width(target, ROW, "2px")
    assert target.evaluate("(s) => document.querySelector(s).textContent", ROW_TEXT) == "MK-SOURCE retyped"
    # the delete: hidden with everything inside it, its footprint kept
    gone = target.evaluate("(s) => { var el = document.querySelector(s); return {d: el.hasAttribute('data-tellr-deleted'),"
                           " a: el.getAttribute('aria-hidden'), v: [el].concat(Array.prototype.slice.call("
                           "el.querySelectorAll('*'))).map(function (e) { return getComputedStyle(e).visibility; }),"
                           " h: el.getBoundingClientRect().height, shown: getComputedStyle("
                           "el.closest('section.slide')).display !== 'none'}; }", ROW2)
    assert gone["d"] and gone["a"] == "true" and set(gone["v"]) == {"hidden"}, gone
    if gone["shown"]:
        # a context that opens on another topic has the intro section at display: none, so no element of it has a size
        assert gone["h"] > 0, f"the delete keeps its footprint: {gone}"
    # what does not apply is skipped: a span copy, a copy of another tag, a delete of another tag, an svg inside
    assert target.evaluate("(s) => document.querySelector(s).hasAttribute('data-tellr-deleted')", ROW3) is False
    assert _computed(target, ROW3, "visibility")["visibility"] == "visible"
    assert target.evaluate("(s) => document.querySelector(s).style.translate", ROW3) == _as_set(target, "translate",
                                                                                               "3px 0px"), \
        "a layout on a later sibling is that sibling's, with a copy present"
    assert target.evaluate("document.querySelectorAll('[data-tellr-deleted]').length") == 1
    assert target.evaluate("document.querySelectorAll('[data-tellr-selected], .tellr-layout-handle,"
                           " .tellr-layout-guide').length") == 0, "no editing parts at boot"


@pytest.mark.parametrize("where", ["frame", "alone", "embed", "presenter-now", "presenter-next", "topic-preview",
                                   "single-file", "export"])
def test_a_stored_copy_delete_and_fill_on_the_nested_row_show_at_boot_in_every_context(where, server, context,
                                                                                        tmp_path):
    session = f"bar-boot-{where}"
    story = _boot_story()
    _store(session, story)
    folder = f"/api/sessions/{session}/htmlit/"
    if where == "frame":
        page, target = _host(server, context, f"?session={session}")
    elif where == "embed":
        page, target = _host(server, context, f"?session={session}&embed=1", answered=False)
        assert target.evaluate("document.documentElement.classList.contains('embed')")
    elif where in ("presenter-now", "presenter-next"):
        page, _ = _host(server, context, f"?session={session}")
        query = "?embed=1&live=1" if where == "presenter-now" else "?embed=1"
        target = _framed(page, server, session, query, f"mk-{where}")
    elif where == "alone":
        target = context.new_page()
        target.goto(server + folder + "deck.html?v=1", wait_until="domcontentloaded")
    elif where == "topic-preview":
        target = context.new_page()
        target.goto(server + folder + "topics/intro.html?v=1", wait_until="domcontentloaded")
        assert target.evaluate("document.documentElement.classList.contains('htmlit-capture')")
    else:
        htmlit_deck.clear_build_cache()
        try:
            if where == "single-file":
                body, name = htmlit_deck.render(story, htmlit_deck.SINGLE_FILE_NAME), "Readmissions.html"
            else:
                docs = htmlit_deck.export_documents(story)
                [doc] = [d for d in docs if '"#intro/settled"' in d["html"]]
                body, name = doc["html"], "intro.html"
        finally:
            htmlit_deck.clear_build_cache()
        path = tmp_path / "out" / name
        path.parent.mkdir()
        path.write_text(body, encoding="utf-8")
        target = context.new_page()
        target.goto(path.resolve().as_uri())
        assert target.url.startswith("file://")
    target.wait_for_function("() => !!window.HTMLIT_DECK")
    _assert_boot_applied(target)


def test_in_tellr_s_frame_a_stored_copy_is_selectable_and_a_stored_delete_is_not(server, context):
    session = "bar-boot-editing"
    _store(session, _boot_story())
    page, deck = _host(server, context, f"?session={session}")
    _goto(page, deck, "intro")
    _settle(deck)
    page.evaluate("window.__cmd({cmd: 'edit', value: true})")
    deck.wait_for_function("() => document.documentElement.classList.contains('tellr-layout-on')")
    deck.evaluate("() => window.focus()")
    c = _copy_sel("intro/h1")
    assert deck.evaluate("(c) => !!document.querySelector(c)", c), "the stored copy is inserted at boot"
    assert deck.evaluate("(c) => document.querySelector(c).hasAttribute('data-tellr-box')", c)
    assert not deck.evaluate("(s) => document.querySelector(s).hasAttribute('data-tellr-box')", ROW2)
    assert deck.evaluate("(c) => document.querySelectorAll(c + ' [data-tellr-box]').length", c) == 0
    # Task 16c rule 9 replaces "nor a [data-tellr-text] inside it": the stored copy's typeable parts are exactly its
    # texts keys ("0" and "1", the row's two lines)
    marked = deck.evaluate(
        "(c) => { var root = document.querySelector(c), out = [];"
        " Array.prototype.forEach.call(root.querySelectorAll('[data-tellr-text]'), function (el) { var p = [];"
        " for (var e = el; e !== root; e = e.parentElement) p.unshift(Array.prototype.indexOf.call(e.parentElement.children, e));"
        " out.push(p.join('.')); }); return out.sort(); }", c)
    assert marked == sorted(COPY_TEXTS), marked
    _click(page, _own_point(page, deck, c))
    assert _sel_ids(deck) == ["intro/h1"]
    _hand(page, "fill", RED)
    _round_trip(page)
    assert _layout_posts(page)[-1] == _edit("intro/h1", BOOT_COPY_LAYOUT, {**BOOT_COPY_LAYOUT, "background-color": RED})
    # a click on the deleted row's text types nothing (it takes no hit)
    n = len(_typing(page))
    page.keyboard.press("Escape")
    _click(page, _text_point(page, deck, ROW3_TEXT))   # control: a visible row's text still types
    deck.wait_for_function("(s) => document.querySelector(s).isContentEditable", arg=ROW3_TEXT)
    page.keyboard.press("Escape")
    found = deck.evaluate("(s) => { var r = document.querySelector(s).getBoundingClientRect();"
                          " return [r.left + r.width / 2, r.top + r.height / 2]; }", ROW2_TEXT)
    fx, fy = _frame_xy(page)
    _click(page, (round(fx + found[0]), round(fy + found[1])))
    _round_trip(page)
    assert not deck.evaluate("(s) => document.querySelector(s).isContentEditable", ROW2_TEXT)
    assert len(_typing(page)) == n + 2, "only the control typed"
    assert json.dumps(_sel_ids(deck)) != json.dumps([ROW2_ID])


# --- rule 7a, amended after the review (I-1): a stored copy's hidden rows, in every context ----------------------

# a copy of the goal card made while its row 2 was deleted; the source's row has since been shown again (no delete is
# stored), and one hidden path names nothing (skipped)
HIDDEN_BOOT_COPY = {"kind": "copy", "of": GOAL_ID, "tag": "div",
                    "texts": {"1.0": "MK-HIDDEN first", "3.0": "MK-HIDDEN third"}, "hidden": [GOAL_ROW2_PATH, "9.9"]}
HIDDEN_BOOT_LAYOUT = {"position": "absolute", "left": "40px", "top": "60px", "width": "420px", "height": "260px"}


def _hidden_boot_story() -> dict:
    story = copy.deepcopy(STORY)
    story.setdefault("deck", {}).update(copy.deepcopy({"added": {"intro/h1": HIDDEN_BOOT_COPY},
                                                       "layout": {"intro/h1": HIDDEN_BOOT_LAYOUT}}))
    return story


def _assert_hidden_boot_applied(target) -> None:
    target.wait_for_function("() => !!document.querySelector('[data-tellr-added=\"intro/h1\"]')")
    c = _copy_sel("intro/h1")
    row = f"{c} > :nth-child({int(GOAL_ROW2_PATH) + 1})"
    st = _assert_hidden(target, row)
    if st["shown"]:
        assert st["h"] > 0, f"the hidden row keeps its footprint: {st}"
    assert target.evaluate("(c) => document.querySelectorAll(c + ' [data-tellr-deleted]').length", c) == 1, \
        "the hidden path that names nothing is skipped"
    texts = target.evaluate("(c) => { var el = document.querySelector(c);"
                            " return [el.children[1].children[0].textContent, el.children[3].children[0].textContent]; }",
                            c)
    assert texts == ["MK-HIDDEN first", "MK-HIDDEN third"], texts
    for other in (2, 4):
        assert _computed(target, f"{c} > :nth-child({other})", "visibility")["visibility"] == "visible", other
    # the source's row 2 shows (its delete is not stored), and nothing in the source is deleted
    assert _computed(target, ROW2, "visibility")["visibility"] == "visible"
    assert not target.evaluate("(s) => document.querySelector(s).hasAttribute('data-tellr-deleted')", ROW2)
    assert target.evaluate("document.querySelectorAll('[data-tellr-deleted]').length") == 1


@pytest.mark.parametrize("where", ["frame", "alone", "embed", "presenter-now", "presenter-next", "topic-preview",
                                   "single-file", "export"])
def test_a_stored_copy_s_hidden_row_renders_nothing_at_boot_in_every_context(where, server, context, tmp_path):
    session = f"bar-hidden-{where}"
    story = _hidden_boot_story()
    _store(session, story)
    folder = f"/api/sessions/{session}/htmlit/"
    if where == "frame":
        page, target = _host(server, context, f"?session={session}")
    elif where == "embed":
        page, target = _host(server, context, f"?session={session}&embed=1", answered=False)
        assert target.evaluate("document.documentElement.classList.contains('embed')")
    elif where in ("presenter-now", "presenter-next"):
        page, _ = _host(server, context, f"?session={session}")
        query = "?embed=1&live=1" if where == "presenter-now" else "?embed=1"
        target = _framed(page, server, session, query, f"mk-hidden-{where}")
    elif where == "alone":
        target = context.new_page()
        target.goto(server + folder + "deck.html?v=1", wait_until="domcontentloaded")
    elif where == "topic-preview":
        target = context.new_page()
        target.goto(server + folder + "topics/intro.html?v=1", wait_until="domcontentloaded")
        assert target.evaluate("document.documentElement.classList.contains('htmlit-capture')")
    else:
        htmlit_deck.clear_build_cache()
        try:
            if where == "single-file":
                body, name = htmlit_deck.render(story, htmlit_deck.SINGLE_FILE_NAME), "Readmissions.html"
            else:
                docs = htmlit_deck.export_documents(story)
                [doc] = [d for d in docs if '"#intro/settled"' in d["html"]]
                body, name = doc["html"], "intro.html"
        finally:
            htmlit_deck.clear_build_cache()
        path = tmp_path / "out" / name
        path.parent.mkdir()
        path.write_text(body, encoding="utf-8")
        target = context.new_page()
        target.goto(path.resolve().as_uri())
        assert target.url.startswith("file://")
    target.wait_for_function("() => !!window.HTMLIT_DECK")
    _assert_hidden_boot_applied(target)


def test_in_tellr_s_frame_a_stored_copy_s_hidden_row_is_not_selectable(server, context):
    session = "bar-hidden-editing"
    _store(session, _hidden_boot_story())
    page, deck = _host(server, context, f"?session={session}")
    _goto(page, deck, "intro")
    _settle(deck)
    page.evaluate("window.__cmd({cmd: 'edit', value: true})")
    deck.wait_for_function("() => document.documentElement.classList.contains('tellr-layout-on')")
    deck.evaluate("() => window.focus()")
    c = _copy_sel("intro/h1")
    assert deck.evaluate("(c) => !!document.querySelector(c)", c), "the stored copy is inserted at boot"
    row = f"{c} > :nth-child({int(GOAL_ROW2_PATH) + 1})"
    mid = deck.evaluate("(s) => { var r = document.querySelector(s).getBoundingClientRect();"
                        " return [r.left + r.width / 2, r.top + r.height / 2]; }", row)
    _click(page, _page_pt(page, *mid))
    assert _sel_ids(deck) == ["intro/h1"], "a click on the hidden row selects the copy, never the row"
