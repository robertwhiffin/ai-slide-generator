"""Task 16e, section C, in a real browser: a typeable element can still be moved (brief item 7, Morgan's test 16 on
dev17, 2026-12-14). box_layout.py's and text_edit.py's kit patches, grown.

What is pinned (task-16e-constraints.md rules 12 to 14 and rule 17's item 7 cases; #406's ``layoutBridge.ts``
``BAND_PX = 6``, ``placeBand``, ``layoutPress`` and spec §6.3). Gestures are real, trusted mouse input through
Playwright on Tellr's frame with Edit on, on the demo fixture's intro topic. Covered elements: a new text box (Add text
box, holding "Text", and emptied), a new box (Add box, empty, and holding typed text), a copy (16b's Duplicate of the
goal card's row, holding text; and a Duplicate of an empty box), a built path row (its title ``span.it`` in
``button.iact``) and a built leaf (the row text ``span.qt`` in ``div.iq``).

* Rule 12, closed (not being typed in): a press that moves past 4 screen px moves the innermost selectable under it,
  from its words or from its padding, and posts one ``htmlit:layout-edit`` for it; a release without movement on its
  words types (16a/16c).
* Rule 13, open (being typed in): a press inside it stays the browser's (no move, still typing). A grab band 6 screen
  px wide rings the outside of the open element's border box (for a run, the box of its words), on ``<body>``, outside
  every section, only while something is open and Edit is on. A press on it commits the typing first (the typed
  commit's own post comes first when the text changed), then a drag past 4 px moves the innermost selectable holding
  the open element, posted as one ``htmlit:layout-edit``; released without movement it commits and selects that
  selectable armed (handles), posting no layout.
* Rule 14: resize handles keep working on that armed selection.

THE CAUSE (probe (c), recorded in the report): on today's deck a closed text box moves (a drag past 4 px from its
words or padding), but once a click opens it for typing every press on it is the browser's (the whole text box root
is the contenteditable element, so its padding is "inside the text being typed"), and there is no band: a press just
outside it lands on the section and draws a marquee. So an open text box or box can never be moved without first
clicking away, and the next click on it opens typing again. The band tests below fail on exactly that.

GAP RULINGS (test author, flagged in the report):
  - "A copy, empty": a 16b copy part committed empty puts its text back (16c), so a copy cannot be emptied; the empty
    copy case is a Duplicate of an empty box (an added box, 16c rule 8), and the copy holding text is a Duplicate of the
    goal card's row (16b).
  - Moves are made with Alt held, so snapping (16a rule 8) does not move the result off the pointer; the pressed
    element lands within 2 screen px of the drag.
  - The band is found by where it is, not by a name: ``elementFromPoint`` at 1, 3 and 5 screen px outside the open
    element's left edge (mid-height) is one element on ``<body>`` outside every section and is not a resize handle; at
    9 px it is not that element. Its look (colour, cursor) is not pinned.
  - The band press point is on the left edge for every element except the built path row, where it is above the
    title (the row number sits to the title's left, inside the band either way).

Same rules as test_htmlit_box_layout_browser.py, whose host page, server and helpers this file uses: the module skips
unless ``SHARED_BROWSER_CDP`` (attach to the shared headless browser, one new context per test, closed after it) or
``CI`` is set; every CSP violation and page error in a test's context fails that test.

SABOTAGE (for the reviewer):
  - no band                                           -> every band test RED (the press draws a marquee).
  - a band inside the section                         -> "the band lives on <body>" RED.
  - a band press that does not commit first           -> the order checks RED.
  - a band press that moves the open part, not its innermost selectable -> the copy and built cases RED.
  - a band that stays after the commit, or with Edit off -> the band lifetime test RED.
"""
from __future__ import annotations

import os

import pytest

from tests.unit.test_htmlit_box_layout_browser import (
    _round_trip,
    context,  # noqa: F401  (fixture)
    frame_query,  # noqa: F401  (fixture)
    server,  # noqa: F401  (fixture)
)
from tests.unit.test_htmlit_browser import browser  # noqa: F401  (fixture)
from tests.unit.test_htmlit_hand_layout_browser import (
    INTRO,
    ROW,
    ROW_ID,
    ROW_TEXT,
    _assert_handles_on,
    _box,
    _click,
    _drag,
    _edit_off,
    _editable,
    _handle_point,
    _handles,
    _k,
    _open,
    _own_point,
    _page_pt,
    _typing,
)
from tests.unit.test_htmlit_selection_bar_browser import _copy_sel, _hand, _sel_ids, _wait_type

CDP = os.environ.get("SHARED_BROWSER_CDP")
pytestmark = [
    pytest.mark.network,
    pytest.mark.skipif(
        not (CDP or os.environ.get("CI")),
        reason="browser checks run only on the shared browser (SHARED_BROWSER_CDP) or in CI",
    ),
]

HAND_EDIT, LAYOUT_EDIT, TEXT_EDIT = "htmlit:hand-edit", "htmlit:layout-edit", "htmlit:text-edit"
ROW_BUTTON = INTRO + " .icard.path > button.iact:nth-of-type(1)"
ROW_BUTTON_ID = "intro/1.0.0.2.0.1"
PATH_TITLE = ROW_BUTTON + " .it"
BAND_PX = 6
DX = 40

# name -> how the element is made; each yields (open element selector, holder selector, holder id, words or None)
ELEMENTS = ["text-box-full", "text-box-empty", "box-empty", "box-full", "copy-full", "copy-of-empty-box",
            "path-row", "built-leaf"]


def _log_len(page) -> int:
    return page.evaluate("window.__log.length")


def _since(page, n: int, kinds=(HAND_EDIT, LAYOUT_EDIT, TEXT_EDIT)) -> list:
    return page.evaluate("([n, ks]) => window.__log.slice(n).filter(function (m) { return ks.indexOf(m.type) >= 0; })",
                         [n, list(kinds)])


def _center(page, deck, selector: str) -> tuple:
    b = _box(deck, selector)
    return _page_pt(page, (b["left"] + b["right"]) / 2, (b["top"] + b["bottom"]) / 2)


def _words_point(page, deck, selector: str, needle: str) -> tuple:
    r = deck.evaluate(
        "([s, needle]) => { var el = document.querySelector(s), w = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);"
        " for (var n = w.nextNode(); n; n = w.nextNode()) { var i = n.data.indexOf(needle); if (i < 0) continue;"
        " var r = document.createRange(); r.setStart(n, i); r.setEnd(n, i + needle.length);"
        " var b = r.getClientRects()[0]; return [b.left + Math.min(8, b.width / 2), b.top + b.height / 2]; }"
        " return null; }", [selector, needle])
    assert r, f"fixture drift: no words {needle!r} in {selector}"
    return _page_pt(page, *r)


def _padding_point(page, deck, selector: str, needle) -> tuple:
    """A point inside the element's border box, on the element itself and off its words."""
    found = deck.evaluate(
        "([s, needle]) => { var el = document.querySelector(s), b = el.getBoundingClientRect(), words = [];"
        " if (needle) { var w = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);"
        " for (var n = w.nextNode(); n; n = w.nextNode()) { var r = document.createRange(); r.selectNodeContents(n);"
        " Array.prototype.forEach.call(r.getClientRects(), function (q) { words.push(q); }); } }"
        " function off(x, y) { return words.every(function (q) { return x < q.left - 4 || x > q.right + 4"
        " || y < q.top - 4 || y > q.bottom + 4; }); }"
        " for (var y = b.bottom - 4; y > b.top + 2; y -= 3) for (var x = b.right - 4; x > b.left + 2; x -= 3) {"
        " var e = document.elementFromPoint(x, y); if (e === el && off(x, y)) return [x, y]; } return null; }",
        [selector, needle])
    assert found, f"fixture drift: no padding of {selector} off its words is under the pointer"
    return _page_pt(page, *found)


def _make(page, deck, name: str):
    """Build the element on the intro topic and leave nothing selected or open. Returns (open element, holder
    selector, holder id, words)."""
    if name.startswith("text-box") or name.startswith("box") or name == "copy-of-empty-box":
        _hand(page, "add-text" if name.startswith("text-box") else "add-box")
        _wait_type(page, HAND_EDIT, 1)
        sel = _copy_sel("intro/h1")
        if name == "text-box-empty":
            _click(page, _words_point(page, deck, sel, "Text"))
            deck.wait_for_function("(s) => document.querySelector(s).isContentEditable", arg=sel)
            deck.evaluate("(s) => { var el = document.querySelector(s), r = document.createRange();"
                          " r.selectNodeContents(el); var g = getSelection(); g.removeAllRanges(); g.addRange(r); }", sel)
            page.keyboard.press("Backspace")
            page.keyboard.press("Enter")
            _wait_type(page, HAND_EDIT, 2)
            assert deck.evaluate("(s) => document.querySelector(s).textContent", sel) == ""
        if name == "box-full":
            _click(page, _center(page, deck, sel))
            deck.wait_for_function("(s) => document.querySelector(s).isContentEditable", arg=sel)
            page.keyboard.type("MK box")
            page.keyboard.press("Enter")
            _wait_type(page, HAND_EDIT, 2)
        if name == "copy-of-empty-box":
            _hand(page, "duplicate")
            _wait_type(page, HAND_EDIT, 2)
            sel = _copy_sel("intro/h2")
        page.keyboard.press("Escape")
        deck.wait_for_function("() => !document.querySelector('[data-tellr-selected]')")
        words = {"text-box-full": "Text", "box-full": "MK"}.get(name)
        holder_id = "intro/h2" if name == "copy-of-empty-box" else "intro/h1"
        return sel, sel, holder_id, words
    if name == "copy-full":
        _click(page, _own_point(page, deck, ROW))
        deck.wait_for_function("() => document.querySelectorAll('[data-tellr-selected]').length === 1")
        _hand(page, "duplicate")
        _wait_type(page, HAND_EDIT, 1)
        page.keyboard.press("Escape")
        deck.wait_for_function("() => !document.querySelector('[data-tellr-selected]')")
        root = _copy_sel("intro/h1")
        return root + " .qt", root, "intro/h1", "Cause"
    if name == "path-row":
        return PATH_TITLE, ROW_BUTTON, ROW_BUTTON_ID, "The"
    return ROW_TEXT, ROW, ROW_ID, "Cause"


def _open_element(page, deck, open_sel: str, words) -> None:
    pt = _words_point(page, deck, open_sel, words) if words else _center(page, deck, open_sel)
    before = len(_typing(page))
    _click(page, pt)
    page.wait_for_function("(n) => window.__log.filter(function (m) { return m.type === 'htmlit:typing'; }).length > n",
                           arg=before)
    deck.wait_for_function("(s) => document.querySelector(s).isContentEditable", arg=open_sel)


def _band_point(page, deck, open_sel: str, name: str, out: float = 3) -> tuple:
    """A frame point ``out`` screen px outside the open element's border box."""
    b = _box(deck, open_sel)
    if name == "path-row":
        return (b["left"] + b["right"]) / 2, b["top"] - out
    return b["left"] - out, (b["top"] + b["bottom"]) / 2


def _band_hit(deck, x: float, y: float) -> dict:
    return deck.evaluate(
        "([x, y]) => { var e = document.elementFromPoint(x, y); if (!e) return null; return {inBody: e.parentElement"
        " === document.body || document.body.contains(e), inSection: !!e.closest('section.slide'),"
        " handle: e.classList.contains('tellr-layout-handle'), tag: e.tagName,"
        " key: e.tagName + '|' + (e.getAttribute('class') || '') + '|' + Array.prototype.indexOf.call("
        "document.body.children, e)}; }", [x, y])


def _assert_band_at(deck, open_sel: str, name: str) -> dict:
    hits = [_band_hit(deck, *_band_point(None, deck, open_sel, name, out)) for out in (1, 3, BAND_PX - 1)]
    for h in hits:
        assert h and h["inBody"] and not h["inSection"] and not h["handle"], \
            f"rule 13: a grab band on <body>, outside every section, rings the open element: {hits}"
    far = _band_hit(deck, *_band_point(None, deck, open_sel, name, BAND_PX + 3))
    assert far is None or far["key"] != hits[1]["key"] or far["inSection"], \
        f"rule 13: the band is {BAND_PX} screen px wide: {far}"
    return hits[1]


# --- rule 12: closed ------------------------------------------------------------------------------------------------


WITH_WORDS = ("text-box-full", "box-full", "copy-full", "path-row", "built-leaf")
CLOSED = [(n, w) for n in ELEMENTS for w in ("words", "padding") if w == "padding" or n in WITH_WORDS]


@pytest.mark.parametrize("name, where", CLOSED, ids=[f"{n}-{w}" for n, w in CLOSED])
def test_a_closed_typeable_element_moves_from_its_words_or_its_padding(name, where, server, context):
    page, deck = _open(server, context, "intro")
    open_sel, holder, holder_id, words = _make(page, deck, name)
    typing0 = len(_typing(page))
    pt = _words_point(page, deck, open_sel, words) if where == "words" else _padding_point(page, deck, holder, words)
    n, b0, k = _log_len(page), _box(deck, holder), _k(deck, holder)
    _drag(page, pt, (DX, 0), keys=("Alt",))
    _round_trip(page)
    b1 = _box(deck, holder)
    assert abs((b1["left"] - b0["left"]) - DX) <= 2 and abs(b1["top"] - b0["top"]) <= 1, (b0, b1)
    [moved] = _since(page, n)
    assert moved["type"] == LAYOUT_EDIT and moved["id"] == holder_id, moved
    x = int(moved["styles"]["translate"].split("px")[0])
    assert abs(x - round(DX / k)) <= 1, moved
    assert _editable(deck) == 0 and len(_typing(page)) == typing0, "a drag past 4 px moves, never types"


@pytest.mark.parametrize("name", ELEMENTS)
def test_a_click_without_movement_on_a_closed_element_s_words_types(name, server, context):
    page, deck = _open(server, context, "intro")
    open_sel, holder, holder_id, words = _make(page, deck, name)
    n = _log_len(page)
    _click(page, _words_point(page, deck, open_sel, words) if words else _center(page, deck, open_sel))
    deck.wait_for_function("(s) => document.querySelector(s).isContentEditable", arg=open_sel)
    assert _since(page, n) == [], "a click moves nothing"
    assert _sel_ids(deck) == [holder_id] and _handles(deck) == [], "it types, and its holder is selected unarmed"


# --- rule 13: open --------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("name", ELEMENTS)
def test_a_press_inside_an_open_element_stays_the_browser_s(name, server, context):
    page, deck = _open(server, context, "intro")
    open_sel, holder, holder_id, words = _make(page, deck, name)
    _open_element(page, deck, open_sel, words)
    n, b0 = _log_len(page), _box(deck, holder)
    _drag(page, _words_point(page, deck, open_sel, words) if words else _center(page, deck, open_sel), (DX, 0),
          keys=("Alt",))
    _round_trip(page)
    assert _since(page, n) == [] and _box(deck, holder) == b0, "a drag inside the open element selects words"
    assert deck.evaluate("(s) => document.querySelector(s).isContentEditable", open_sel)


@pytest.mark.parametrize("name", ELEMENTS)
def test_a_drag_on_the_grab_band_commits_the_typing_then_moves_the_innermost_selectable_holding_it(
        name, server, context):
    page, deck = _open(server, context, "intro")
    open_sel, holder, holder_id, words = _make(page, deck, name)
    _open_element(page, deck, open_sel, words)
    page.keyboard.type("Z")
    _assert_band_at(deck, open_sel, name)
    n, b0, k = _log_len(page), _box(deck, holder), _k(deck, holder)
    bx, by = _band_point(page, deck, open_sel, name)
    _drag(page, _page_pt(page, bx, by), (DX, 0), keys=("Alt",))
    _round_trip(page)
    assert _editable(deck) == 0, "the band press committed the typing"
    posts = _since(page, n)
    assert len(posts) == 2, posts
    commit, moved = posts
    if name in ("path-row", "built-leaf"):
        assert commit["type"] == TEXT_EDIT, posts
    else:
        assert commit["type"] == HAND_EDIT and commit["layout"] == [], posts
    assert moved["type"] == LAYOUT_EDIT and moved["id"] == holder_id, posts
    x = int(moved["styles"]["translate"].split("px")[0])
    assert abs(x - round(DX / k)) <= 1, moved
    b1 = _box(deck, holder)
    assert abs((b1["left"] - b0["left"]) - DX) <= 2 and abs(b1["top"] - b0["top"]) <= 1, (b0, b1)


@pytest.mark.parametrize("name", ELEMENTS)
def test_a_click_on_the_grab_band_commits_and_selects_the_holder_armed_and_its_handles_resize_it(
        name, server, context):
    page, deck = _open(server, context, "intro")
    open_sel, holder, holder_id, words = _make(page, deck, name)
    _open_element(page, deck, open_sel, words)
    _assert_band_at(deck, open_sel, name)
    n = _log_len(page)
    _click(page, _page_pt(page, *_band_point(page, deck, open_sel, name)))
    _round_trip(page)
    assert _editable(deck) == 0
    assert _since(page, n) == [], "an unchanged commit and a selection post nothing"
    assert _sel_ids(deck) == [holder_id]
    _assert_handles_on(deck, holder)
    # rule 14: the east handle resizes it
    w0 = _box(deck, holder)["w"]
    _drag(page, _handle_point(page, deck, "e"), (30, 0), keys=("Alt",))
    _round_trip(page)
    [resized] = _since(page, n)
    assert resized["type"] == LAYOUT_EDIT and resized["id"] == holder_id and "width" in resized["styles"], resized
    assert abs(_box(deck, holder)["w"] - w0 - 30) <= 2


def test_the_band_lives_only_while_something_is_open_with_edit_on(server, context):
    page, deck = _open(server, context, "intro")
    open_sel, holder, holder_id, words = _make(page, deck, "text-box-full")
    bx, by = _band_point(page, deck, open_sel, "text-box-full")
    closed = _band_hit(deck, bx, by)
    assert closed["inSection"], "fixture drift: outside the closed text box is the slide"
    _open_element(page, deck, open_sel, words)
    band = _assert_band_at(deck, open_sel, "text-box-full")
    page.keyboard.press("Enter")
    _round_trip(page)
    assert _band_hit(deck, bx, by)["key"] != band["key"] and _band_hit(deck, bx, by)["inSection"], \
        "the band goes when the typing ends"
    _open_element(page, deck, open_sel, words)
    _assert_band_at(deck, open_sel, "text-box-full")
    _edit_off(page, deck)
    assert _band_hit(deck, bx, by)["inSection"], "and with Edit off"


def test_a_press_just_outside_the_band_never_moves_the_open_text_box(server, context):
    page, deck = _open(server, context, "intro")
    open_sel, holder, holder_id, words = _make(page, deck, "text-box-full")
    _open_element(page, deck, open_sel, words)
    b0 = _box(deck, holder)
    bx, by = _band_point(page, deck, open_sel, "text-box-full", BAND_PX + 4)
    n = _log_len(page)
    _drag(page, _page_pt(page, bx, by), (DX, 0), keys=("Alt",))
    _round_trip(page)
    assert _box(deck, holder) == b0, "outside the band a press is a press on whatever is there; the box stays"
    assert [m for m in _since(page, n) if m["type"] == LAYOUT_EDIT and m["id"] == holder_id] == []
    assert _editable(deck) == 0, "the press away committed the typing"
