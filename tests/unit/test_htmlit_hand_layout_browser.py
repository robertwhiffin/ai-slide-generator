"""Hand layout on html-it slides at #406's level (Task 16a): select anything, multi-select, move, resize, nudge and
snap, in a real browser: box_layout.py's kit patch, rewritten.

What is pinned (task-16a-constraints.md "Deck side", rules 1 to 14; the brief's Task 16a rules 1 to 8, approved by
Morgan on 2026-12-11). Every gesture here is real, trusted mouse and keyboard input through Playwright, measured from
the rendered page. Editing is on through Tellr's one switch, ``{cmd:'edit', value:true}`` (Task 12b), unless a test
says otherwise.

* Rule 1, selectable: any element of the topic with an as-built id, inside a section, not the section, not inside the
  notes or the deck's controls and panels, whose tag is not one of #406's inline tags (nor script, style, template,
  noscript, br), and that is not inside an svg (the svg itself is selectable). Buttons are. Computed style plays no
  part, so a row nested in a card (the demo deck's intro, "The goal" card, its first row "Cause in minutes",
  ``intro/1.0.0.0.0.1``, which has no background and no border) is selectable on its own.
* Rule 2: only the innermost selectable under the pointer shows the hover outline; selected elements carry
  ``data-tellr-selected`` and a visible outline; none of it with Edit off.
* Rule 3, #406's ``layoutPress``/``release``: a plain click on slide text types (Task 8) and makes the innermost
  selectable the whole selection, unarmed (no handles, arrows page); a plain click elsewhere selects it armed (handles,
  arrows nudge) and never reaches html-it. A drag past 4 px moves the pressed innermost selectable, or the whole
  selection when it is in it or inside a selected element. Cmd, Ctrl and Shift clicks toggle, type nothing, never move
  and arm. Inside the text being typed, Shift-click is the browser's and Cmd-click commits and toggles. A Ctrl-held
  context menu is suppressed with Edit on. A press with no selectable under it draws a marquee that selects (with a
  modifier: adds) the outermost selectables wholly inside it; a plain click there clears the selection and still
  reaches html-it.
* Rule 4: at most 20; over the cap the selection is left as it was and ``{type:'htmlit:select-limit', version:1}`` is
  posted.
* Rule 5: a move gives every moved element its own whole-canvas-px translate (screen px over the element's own screen
  px per canvas px), the union clamped inside the canvas. Only the outer of nested selected elements moves.
* Rule 6: #406's eight handles (``div.tellr-layout-handle[data-handle]``, nw n ne e se s sw w) on <body>, outside every
  section, for a single armed selection; the dragged edge follows the pointer and the opposite edge stays (within 1
  canvas px); a corner keeps an svg's proportions; never below 24 by 16 canvas px; clamped to the canvas.
* Rule 7: arrows nudge an armed selection 1 canvas px (10 with Shift) without paging; a burst is one post 600 ms after
  the last nudge; a pending nudge posts at once on a new press, on Escape and when editing turns off; nudges never
  snap.
* Rule 8: a move or a resize snaps within 6 canvas px to the canvas edges and centre and to other selectables' edges
  and centres (never its own ancestors or descendants), with a pink ``div.tellr-layout-guide`` 1 screen px line outside
  every section, removed on release; Alt turns it off.
* Rules 9 to 12: Escape in each state; nothing pages on a drag, a marquee, a click on a selectable, a gesture-ending
  click or a nudge; Edit off, builds on and a topic change clear the selection, handles and guides; one element changed
  posts Task 9's ``htmlit:layout-edit``, 2 to 20 post one ``htmlit:layout-edits``.
* Rule 13: boot apply and the ``layout`` command use the selectable rule, in every context (Tellr's frame, the deck
  alone, ``?embed=1``, the presenter's two previews, a topic preview, the single file on ``file://`` and an export
  document), and skip an element that is not selectable.

Fixture facts are asserted where used. Measures: ``_k`` is an element's own screen px per canvas px (its rect over its
layout size): about 0.988 on the big picture (``--fit`` 0.9686 times the settled stage's 1.02) and about 1.136 on the
intro's rows (a topic zoom), which is why a move is not measured in ``--fit``.

GAP RULINGS (test author, flagged in the report):
  - A multi-element post's items are compared as a set by id (rule 12 fixes the members, not their order).
  - An edge handle may also write the other dimension, but only at its size at the press (rounded), and any handle may
    write a translate (rule 6: the opposite edge stays, which in html-it's centred flex rows takes a translate on every
    side, not only north and west).
  - A gesture that snaps back to where it started may post nothing or a translate within 1 canvas px of zero; the
    tests pin where the element lands, not that edge case.
  - The Escape that clears a selection, and a marquee cancelled by Escape, never page the deck.

Same rules as test_htmlit_box_layout_browser.py, whose host page, server and helpers this file uses: the module skips
unless ``SHARED_BROWSER_CDP`` (attach to the shared headless browser, one new context per test, closed after it) or
``CI`` is set; the deck is a real built deck served by Tellr's own routes through the real
``SecurityHeadersMiddleware``; every CSP violation and every page error in a test's context fails that test.

SABOTAGE (for the reviewer):
  - keep Task 9's visible-background box rule                -> every nested-row test RED.
  - :hover outline on every selectable                        -> "only the innermost shows the hover outline" RED.
  - a click on text arms (or types nothing)                   -> the click-versus-type tests RED.
  - additive clicks that move, or type                        -> the toggle test RED.
  - marquee keeps inner elements, or partly covered ones      -> the marquee tests RED.
  - no cap, or a cap that trims                               -> the cap test RED.
  - each element moved by --fit, or clamped one by one        -> the move and clamp tests RED.
  - a nested selected element moved twice                      -> "only the outer one moves" RED.
  - one handle, or no translate on a north/west resize        -> the handle tests RED.
  - arrows page while armed, or one post per nudge            -> the nudge tests RED.
  - no snap, snap with Alt held, snap to an ancestor, or a nudge that snaps -> the snap tests RED.
  - Escape that posts, or leaves a selection                  -> the Escape tests RED.
  - a boot apply that still checks computed style             -> the boot tests RED.
"""
from __future__ import annotations

import copy
import os
import time

import pytest

from src.services import htmlit_deck
from tests.unit.test_htmlit_box_layout_browser import (
    BP,
    CARD,
    CARD_ID,
    CARD_VALUE,
    CARD_VALUE_ID,
    EYEBROW,
    EYEBROW_ID,
    FIRST_CARD,
    FIRST_CARD_ID,
    FRAME_SANDBOX,
    HERO,
    HERO_ID,
    SESSION,
    STORY,
    _as_set,
    _at,
    _frame_xy,
    _goto,
    _host,
    _inline,
    _jsround,
    _path_of,
    _posted,
    _rect,
    _round_trip,
    _settle,
    _store,
    _structure,
    _where,
    context,  # noqa: F401  (fixture)
    frame_query,  # noqa: F401  (fixture)
    server,  # noqa: F401  (fixture)
)
from tests.unit.test_htmlit_browser import browser  # noqa: F401  (fixture)

CDP = os.environ.get("SHARED_BROWSER_CDP")
pytestmark = [
    pytest.mark.network,
    pytest.mark.skipif(
        not (CDP or os.environ.get("CI")),
        reason="browser checks run only on the shared browser (SHARED_BROWSER_CDP) or in CI",
    ),
]

# The big picture (Task 9's fixture): three cards in a centred flex row; the signal card holds a small svg chart.
STAKES = BP + ' [data-build-id="bp-stakes"]'
STAKES_ID = "big-picture/1.0.2"
CHART = CARD + " svg"
CHART_ID = "big-picture/1.0.1.0.3"
CHART_DOT = CHART + " circle"
CHART_DOT_ID = "big-picture/1.0.1.0.3.1"
STAGE_ID = "big-picture/1"

# The intro: "The goal" card holds three rows; a row is the nested element Morgan could not move (the brief's "The
# model" row in an upstream deck's "The goal" card). Its first row has no background and no border, so Task 9's box rule never took
# it; the second and third carry a hairline top border.
INTRO = 'section[data-slide-id="intro"]'
GOAL_STEP = INTRO + ' [data-build-id="goal"]'
GOAL_STEP_ID = "intro/1.0.0.0"
GOAL = INTRO + " .icard.goal"
GOAL_ID = "intro/1.0.0.0.0"
GOAL_CAP = GOAL + " > .cap"
ROW = GOAL + " > div.iq:nth-of-type(1)"           # "Cause in minutes": no background and no border
ROW_ID = "intro/1.0.0.0.0.1"
ROW_TEXT = ROW + " > .qt"
ROW_TEXT_ID = "intro/1.0.0.0.0.1.0"
ROW2 = GOAL + " > div.iq:nth-of-type(2)"          # "Act sooner" (a hairline top border)
ROW2_ID = "intro/1.0.0.0.0.2"
ROW3 = GOAL + " > div.iq:nth-of-type(3)"
ROW3_ID = "intro/1.0.0.0.0.3"
PATH_CARD = INTRO + " .icard.path"
PATH_CARD_ID = "intro/1.0.0.2.0"
DECIDE = INTRO + " .icard.decide"
DECIDE_ID = "intro/1.0.0.4.0"

# The end topic: the lockup svg (centred on the canvas) and the legal line, alone on the slide, so snap targets are few.
END = 'section[data-slide-id="end"]'
LOCKUP = END + " svg.lockup"
LOCKUP_ID = "end/0"
LEGAL = END + " .legal"
LEGAL_ID = "end/1"

# Inspect cards and a docs link (Task 12b's and Task 8's fixtures).
INSPECT_TOPIC = "one-decision"
INSPECT = f'section[data-slide-id="{INSPECT_TOPIC}"] [data-inspect="context"]'
INSPECT_ID = "one-decision/1.0.1.0"
DOCS_LINK = 'section[data-slide-id="platform"] a[href*="genie-ontology"]'
DOCS_LINK_ID = "platform/1.0.2.0.1.0"
DOCS_LAYER_ID = "platform/1.0.2.0"

LAYOUT_EDIT = "htmlit:layout-edit"
LAYOUT_EDITS = "htmlit:layout-edits"
SELECT_LIMIT = {"type": "htmlit:select-limit", "version": 1}
TYPING_ON = {"type": "htmlit:typing", "version": 1, "on": True}
HANDLE_NAMES = ["nw", "n", "ne", "e", "se", "s", "sw", "w"]
PINK = "rgb(236, 72, 153)"   # #ec4899

_PATH_JS = ("function pathOf(el){ var sec = el.closest('section.slide[data-slide-id]'), p = [];"
            " if(!sec || el === sec) return null;"
            " for(var e = el; e !== sec; e = e.parentElement) p.unshift(Array.prototype.indexOf.call("
            "e.parentElement.children, e)); return sec.dataset.slideId + '/' + p.join('.'); }")

# Rule 1, in the page, for the fixture checks this file makes (an oracle for the marquee and the snap targets).
_SELECTABLE_JS = (
    "var NOT_TAGS = ('a abbr b bdi bdo br cite code data del dfn em font i ins kbd label mark q s samp small span'"
    " + ' strong sub sup time u var wbr script style template noscript').split(' ');"
    "var NOT_IN = '.notes, .toolbar, .rail, .dots, .hint, .captionbar, .detail-panel, .edit-panel';"
    "function selectable(el){ var sec = el.closest('section.slide[data-slide-id]');"
    " return !!sec && el !== sec && NOT_TAGS.indexOf(el.localName) < 0 && !el.closest(NOT_IN)"
    " && !(el.parentElement && el.parentElement.closest('svg')); }"
    "function boxed(el){ return el.getClientRects().length > 0; }"
)


# --- helpers ---------------------------------------------------------------------------------------------------------


def _send(page, message: str) -> None:
    page.evaluate(f"window.__cmd({message})")


def _edit_on(page, deck) -> None:
    _send(page, "{cmd: 'edit', value: true}")
    deck.wait_for_function("() => document.documentElement.classList.contains('tellr-layout-on')"
                           " && document.documentElement.classList.contains('tellr-text-on')")


def _edit_off(page, deck) -> None:
    _send(page, "{cmd: 'edit', value: false}")
    deck.wait_for_function("() => !document.documentElement.classList.contains('tellr-layout-on')"
                           " && !document.documentElement.classList.contains('tellr-text-on')")


def _open(server, context, topic: str, params: str = "", *, edit: bool = True):
    page, deck = _host(server, context, params)
    _goto(page, deck, topic)
    _settle(deck)
    if edit:
        _edit_on(page, deck)
    # keys go to the deck, as after a person's first click in it (a test may press a key before any click)
    deck.evaluate("() => window.focus()")
    _install_clock(page)
    return page, deck


def _install_clock(page) -> None:
    """The host's receive time of every layout post, on its own clock (performance.now)."""
    page.evaluate("() => { window.__times = []; window.addEventListener('message', function (e) { var d = e.data;"
                  " if (d && (d.type === 'htmlit:layout-edit' || d.type === 'htmlit:layout-edits'))"
                  " window.__times.push(performance.now()); }); }")


def _now(page) -> float:
    return page.evaluate("performance.now()")


def _times(page) -> list:
    return page.evaluate("window.__times.slice()")


def _layout_posts(page) -> list:
    return page.evaluate("window.__log.filter(function (m) { return m.type === 'htmlit:layout-edit'"
                         " || m.type === 'htmlit:layout-edits'; })")


def _limits(page) -> list:
    return _posted(page, "htmlit:select-limit")


def _selected(deck) -> list:
    """The as-built paths of every element carrying ``data-tellr-selected``, sorted."""
    return sorted(deck.evaluate(
        "() => { " + _PATH_JS + " return Array.prototype.map.call("
        "document.querySelectorAll('[data-tellr-selected]'), function (el) {"
        " return pathOf(el) || ('outside a topic: ' + el.tagName); }); }"))


def _handles(deck) -> list:
    """The resize handles on show: name, centre (frame px), size, and where they live."""
    return deck.evaluate(
        "() => Array.prototype.filter.call(document.querySelectorAll('.tellr-layout-handle'), function (h) {"
        " var cs = getComputedStyle(h), r = h.getBoundingClientRect(); return h.isConnected && cs.display !== 'none'"
        " && cs.visibility !== 'hidden' && Number(cs.opacity) > 0 && r.width > 0 && r.height > 0; }).map(function (h) {"
        " var r = h.getBoundingClientRect(); return {name: h.getAttribute('data-handle'), x: r.x + r.width / 2,"
        " y: r.y + r.height / 2, w: r.width, h: r.height, tag: h.tagName, inSection: !!h.closest('section.slide'),"
        " inBody: document.body.contains(h)}; })")


def _guides(deck) -> list:
    return deck.evaluate(
        "() => Array.prototype.filter.call(document.querySelectorAll('.tellr-layout-guide'), function (g) {"
        " var cs = getComputedStyle(g), r = g.getBoundingClientRect(); return g.isConnected && cs.display !== 'none'"
        " && cs.visibility !== 'hidden' && Number(cs.opacity) > 0 && (r.width > 0 || r.height > 0); }).map(function (g) {"
        " var cs = getComputedStyle(g), r = g.getBoundingClientRect(); return {x: r.x, y: r.y, w: r.width, h: r.height,"
        " tag: g.tagName, bg: cs.backgroundColor, border: [cs.borderLeftColor, cs.borderTopColor],"
        " inSection: !!g.closest('section.slide'), inBody: document.body.contains(g)}; })")


def _k(deck, selector: str) -> float:
    """The element's own screen px per canvas px: its drawn size over its layout size."""
    return deck.evaluate(
        "(s) => { var el = document.querySelector(s), r = el.getBoundingClientRect();"
        " var w = (typeof el.offsetWidth === 'number') ? el.offsetWidth : parseFloat(getComputedStyle(el).width);"
        " return r.width / w; }", selector)


def _canvas_rect(deck) -> dict:
    return deck.evaluate("(() => { var r = document.querySelector('.deck').getBoundingClientRect();"
                         " return {x: r.x, y: r.y, w: r.width, h: r.height, right: r.right, bottom: r.bottom}; })()")


def _box(deck, selector: str) -> dict:
    return deck.evaluate("(s) => { var r = document.querySelector(s).getBoundingClientRect();"
                         " return {left: r.left, top: r.top, right: r.right, bottom: r.bottom,"
                         " w: r.width, h: r.height}; }", selector)


def _size(deck, selector: str) -> tuple:
    """The computed width and height (canvas px, the element's own box-sizing)."""
    return tuple(deck.evaluate("(s) => { var cs = getComputedStyle(document.querySelector(s));"
                               " return [parseFloat(cs.width), parseFloat(cs.height)]; }", selector))


def _page_pt(page, x: float, y: float) -> tuple:
    fx, fy = _frame_xy(page)
    return round(fx + x), round(fy + y)


def _own_point(page, deck, selector: str) -> tuple:
    """A page point where the element itself (not a child) is what the pointer hits."""
    found = deck.evaluate(
        "(s) => { var el = document.querySelector(s), r = el.getBoundingClientRect();"
        " for (var y = Math.ceil(r.top) + 2; y < r.bottom - 1; y += 2) for (var x = Math.ceil(r.left) + 3;"
        " x < r.right - 2; x += 3) { if (document.elementFromPoint(x, y) === el) return [x, y]; } return null; }",
        selector)
    assert found, f"fixture drift: no point of {selector} hits it rather than a child"
    return _page_pt(page, *found)


def _text_point(page, deck, selector: str) -> tuple:
    """The centre of a text element, which the pointer hits (it or its text)."""
    found = deck.evaluate(
        "(s) => { var el = document.querySelector(s), r = el.getBoundingClientRect(), x = r.left + r.width / 2,"
        " y = r.top + r.height / 2, e = document.elementFromPoint(x, y); return e && el.contains(e) ? [x, y] : null; }",
        selector)
    assert found, f"fixture drift: the centre of {selector} does not hit it"
    return _page_pt(page, *found)


def _background_point(page, deck, topic: str, y: float, side: str = "left") -> tuple:
    """A page point at height ``y`` (frame px) where the pointer hits the topic's section itself: no selectable."""
    found = deck.evaluate(
        "([t, y, side]) => { var sec = document.querySelector('section.slide[data-slide-id=\"' + t + '\"]'),"
        " r = sec.getBoundingClientRect(); for (var i = 3; i < 60; i += 2) {"
        " var x = side === 'left' ? r.left + i : r.right - i; if (document.elementFromPoint(x, y) === sec)"
        " return [x, y]; } return null; }", [topic, y, side])
    assert found, f"fixture drift: no bare slide background at y={y} on the {side} of {topic}"
    return _page_pt(page, *found)


def _handle_point(page, deck, name: str) -> tuple:
    hs = {h["name"]: h for h in _handles(deck)}
    assert name in hs, f"the {name} handle shows: {sorted(hs)}"
    h = hs[name]
    hit = deck.evaluate("([x, y]) => { var e = document.elementFromPoint(x, y);"
                        " return e && e.classList.contains('tellr-layout-handle') ? e.getAttribute('data-handle') : null; }",
                        [h["x"], h["y"]])
    assert hit == name, f"the {name} handle is what the pointer hits at its centre: {hit}"
    return _page_pt(page, h["x"], h["y"])


def _with_keys(page, keys, action) -> None:
    for key in keys:
        page.keyboard.down(key)
    try:
        action()
    finally:
        for key in reversed(keys):
            page.keyboard.up(key)


def _click(page, pt, keys=()) -> None:
    _with_keys(page, keys, lambda: page.mouse.click(*pt))


def _drag(page, start, delta, *, keys=(), steps: int = 8, release: bool = True) -> None:
    def go():
        page.mouse.move(*start)
        page.mouse.down()
        page.mouse.move(start[0] + delta[0], start[1] + delta[1], steps=steps)
        if release:
            page.mouse.up()
    _with_keys(page, keys, go)


def _drag_to(page, start, end, *, keys=(), steps: int = 10, release: bool = True) -> None:
    _drag(page, start, (end[0] - start[0], end[1] - start[1]), keys=keys, steps=steps, release=release)


def _nudges(page, *keys) -> None:
    for key in keys:
        page.keyboard.press(key)


def _wait_posts(page, n: int, timeout: int = 4000) -> list:
    page.wait_for_function("(n) => window.__log.filter(function (m) { return m.type === 'htmlit:layout-edit'"
                           " || m.type === 'htmlit:layout-edits'; }).length >= n", arg=n, timeout=timeout)
    return _layout_posts(page)


def _edit(eid: str, before, styles) -> dict:
    return {"type": LAYOUT_EDIT, "version": 1, "id": eid, "before": before, "styles": styles}


def _by_id(post: dict) -> dict:
    assert post["type"] == LAYOUT_EDITS and post["version"] == 1 and set(post) == {"type", "version", "items"}, post
    ids = [it["id"] for it in post["items"]]
    assert len(ids) == len(set(ids)), f"item ids are unique: {ids}"
    for it in post["items"]:
        assert set(it) == {"id", "before", "styles"}, it
    return {it["id"]: it for it in post["items"]}


def _tr(x: int, y: int) -> str:
    return f"{x}px {y}px"


def _translate_of(styles) -> tuple:
    t = (styles or {}).get("translate")
    if not t:
        return (0, 0)
    x, y = t.split(" ")
    return int(x[:-2]), int(y[:-2])


def _typing(page) -> list:
    return _posted(page, "htmlit:typing")


def _editable(deck) -> int:
    return deck.evaluate("document.querySelectorAll('[contenteditable]').length")


def _outlined(deck, selector: str) -> bool:
    return deck.evaluate("(s) => getComputedStyle(document.querySelector(s)).outlineStyle !== 'none'", selector)


def _clear_handles_and_guides(deck) -> bool:
    return not _handles(deck) and not _guides(deck)


def _assert_handles_on(deck, selector: str, tol: float = 4.0) -> None:
    """Rule 6: the eight handles, each a div on <body> outside every section, at its corner or edge middle."""
    hs = _handles(deck)
    assert sorted(h["name"] for h in hs) == sorted(HANDLE_NAMES), f"eight named handles: {hs}"
    b = _box(deck, selector)
    for h in hs:
        assert h["tag"] == "DIV" and h["inBody"] and not h["inSection"], h
        n = h["name"]
        want_x = b["left"] if "w" in n else b["right"] if "e" in n else (b["left"] + b["right"]) / 2
        want_y = b["top"] if "n" in n else b["bottom"] if "s" in n else (b["top"] + b["bottom"]) / 2
        assert abs(h["x"] - want_x) <= tol and abs(h["y"] - want_y) <= tol, f"{n} sits on the outline: {h}, {b}"


# --- rule 1 and 2: what is selectable, and how it shows --------------------------------------------------------------


def test_the_fixture_paths_this_file_uses_are_the_as_built_paths(server, context):
    page, deck = _host(server, context)
    for selector, eid in ((ROW, ROW_ID), (ROW2, ROW2_ID), (ROW3, ROW3_ID), (ROW_TEXT, ROW_TEXT_ID), (GOAL, GOAL_ID),
                          (GOAL_STEP, GOAL_STEP_ID), (PATH_CARD, PATH_CARD_ID), (DECIDE, DECIDE_ID),
                          (STAKES, STAKES_ID), (CHART, CHART_ID), (CHART_DOT, CHART_DOT_ID), (LOCKUP, LOCKUP_ID),
                          (LEGAL, LEGAL_ID), (INSPECT, INSPECT_ID), (DOCS_LINK, DOCS_LINK_ID), (CARD, CARD_ID),
                          (HERO, HERO_ID), (EYEBROW, EYEBROW_ID), (CARD_VALUE, CARD_VALUE_ID)):
        assert _path_of(deck, selector) == eid, selector
    facts = deck.evaluate(
        "([row, text, goal, hero, link, dot]) => { var r = document.querySelector(row), cs = getComputedStyle(r);"
        " var h = getComputedStyle(document.querySelector(hero));"
        " return {rowTag: r.tagName, rowBg: cs.backgroundColor, rowBorder: cs.borderTopStyle + ' ' + cs.borderTopWidth,"
        " text: document.querySelector(text).textContent.trim(), textTag: document.querySelector(text).tagName,"
        " heroBg: h.backgroundColor, heroBorder: h.borderTopStyle, linkTag: document.querySelector(link).tagName,"
        " dotInSvg: !!document.querySelector(dot).parentElement.closest('svg')}; }",
        [ROW, ROW_TEXT, GOAL, HERO, DOCS_LINK, CHART_DOT])
    assert facts["rowTag"] == "DIV" and facts["text"] == "Cause in minutes" and facts["textTag"] == "SPAN", facts
    assert facts["rowBg"] in ("rgba(0, 0, 0, 0)", "transparent") and facts["rowBorder"].startswith("none"), \
        f"fixture drift: the row has no background or border, so Task 9's box rule never took it: {facts}"
    assert facts["heroBg"] in ("rgba(0, 0, 0, 0)", "transparent") and facts["heroBorder"] == "none", facts
    assert facts["linkTag"] == "A" and facts["dotInSvg"] is True, facts


def test_a_click_on_a_nested_row_selects_the_row_alone_armed_with_eight_handles(server, context):
    page, deck = _open(server, context, "intro")
    at = _where(deck)
    assert _selected(deck) == [] and _handles(deck) == []
    _click(page, _own_point(page, deck, ROW))
    deck.wait_for_function("() => document.querySelectorAll('[data-tellr-selected]').length > 0")
    assert _selected(deck) == [ROW_ID], "the row alone, never its card"
    _assert_handles_on(deck, ROW)
    page.mouse.move(2, 2)
    page.wait_for_timeout(150)
    assert _outlined(deck, ROW), "a selected element shows a selection outline"
    assert not _outlined(deck, GOAL) and not _outlined(deck, GOAL_STEP)
    _round_trip(page)
    assert _where(deck) == at, "the click selected the row and never reached the deck"
    assert _layout_posts(page) == [] and _typing(page) == [] and _editable(deck) == 0


def test_a_drag_of_a_nested_row_moves_the_row_alone_by_the_pointer_in_its_own_canvas_px(server, context):
    page, deck = _open(server, context, "intro")
    at = _where(deck)
    k = _k(deck, ROW)
    assert k > 1.05, f"fixture drift: the intro's rows are zoomed (k {k:.3f}), so --fit is not their scale"
    goal0, row0, row2_0 = _box(deck, GOAL), _box(deck, ROW), _box(deck, ROW2)
    _drag(page, _own_point(page, deck, ROW), (30, 20), keys=("Alt",))
    _round_trip(page)
    x, y = _jsround(30 / k), _jsround(20 / k)
    [post] = _layout_posts(page)
    assert post["type"] == LAYOUT_EDIT and post["id"] == ROW_ID and post["before"] is None, post
    px, py = _translate_of(post["styles"])
    assert set(post["styles"]) == {"translate"} and abs(px - x) <= 1 and abs(py - y) <= 1, post
    assert _inline(deck, ROW)["translate"] == _as_set(deck, "translate", post["styles"]["translate"])
    _settle(deck)
    row = _box(deck, ROW)
    assert abs(row["left"] - row0["left"] - 30) <= 1.5 and abs(row["top"] - row0["top"] - 20) <= 1.5, \
        f"the row follows the pointer on screen: {row0} -> {row}"
    assert _box(deck, GOAL) == goal0 and _box(deck, ROW2) == row2_0, "its card and its sibling rows stay"
    assert _inline(deck, GOAL)["translate"] == "" and _selected(deck) == [ROW_ID]
    assert _where(deck) == at


def test_a_drag_that_starts_on_a_row_s_text_moves_the_row_not_its_card_and_types_nothing(server, context):
    page, deck = _open(server, context, "intro")
    k = _k(deck, ROW)
    _drag(page, _text_point(page, deck, ROW_TEXT), (40, 0), keys=("Alt",))
    _round_trip(page)
    [post] = _layout_posts(page)
    assert post["type"] == LAYOUT_EDIT and post["id"] == ROW_ID, "the innermost selectable under the press"
    assert abs(_translate_of(post["styles"])[0] - _jsround(40 / k)) <= 1, post
    assert _typing(page) == [] and _editable(deck) == 0, "a drag never starts typing"
    assert _inline(deck, GOAL)["translate"] == "" and _inline(deck, ROW_TEXT)["translate"] == ""


def test_inline_tags_and_the_inside_of_an_svg_are_never_selected(server, context):
    # a press on a dot of the signal card's chart selects the svg, never the dot
    page, deck = _open(server, context, "big-picture")
    _click(page, _text_point(page, deck, CHART_DOT))
    deck.wait_for_function("() => document.querySelectorAll('[data-tellr-selected]').length > 0")
    assert _selected(deck) == [CHART_ID]
    _assert_handles_on(deck, CHART)
    # a docs link (an inline <a>) inside a platform layer: the click selects the layer and opens nothing; since Task 16e
    # (rule 1) the click on its words types in it, so the layer is selected unarmed (Test edit: was "types nothing")
    _goto(page, deck, "platform")
    _settle(deck)
    assert _selected(deck) == [], "a topic change cleared the selection"
    pages = len(context.pages)
    at = _where(deck)
    _click(page, _text_point(page, deck, DOCS_LINK))
    deck.wait_for_function("() => document.querySelectorAll('[data-tellr-selected]').length > 0")
    assert _selected(deck) == [DOCS_LAYER_ID]
    page.wait_for_timeout(400)
    assert len(context.pages) == pages, "the link opened nothing"
    assert _where(deck) == at and _typing(page) == [TYPING_ON] and _handles(deck) == []


def test_only_the_innermost_selectable_under_the_pointer_shows_the_hover_outline(server, context):
    page, deck = _open(server, context, "intro")
    look = ("([s]) => { var el = document.querySelector(s), cs = getComputedStyle(el), r = el.getBoundingClientRect();"
            " return {border: [cs.borderTopWidth, cs.borderTopStyle, cs.borderLeftWidth], box: [r.x, r.y, r.width,"
            " r.height]}; }")
    plain = {s: deck.evaluate(look, [s]) for s in (ROW, GOAL)}
    page.mouse.move(*_own_point(page, deck, ROW))
    page.wait_for_timeout(200)
    assert _outlined(deck, ROW), "the row under the pointer shows the hover outline"
    for outer in (GOAL, GOAL_STEP, INTRO + " .hero", INTRO + " .stage"):
        assert not _outlined(deck, outer), f"{outer} holds the row but is not the innermost: no outline"
    assert {s: deck.evaluate(look, [s]) for s in (ROW, GOAL)} == plain, "an outline, never a border: nothing moves"
    # the card's own padding: the card, not its step or the hero
    page.mouse.move(*_own_point(page, deck, GOAL))
    page.wait_for_timeout(200)
    assert _outlined(deck, GOAL) and not _outlined(deck, ROW) and not _outlined(deck, GOAL_STEP)
    # Edit off: no hover outline at all
    _edit_off(page, deck)
    page.mouse.move(*_own_point(page, deck, ROW))
    page.wait_for_timeout(200)
    assert not _outlined(deck, ROW) and not _outlined(deck, GOAL)


def test_with_edit_on_an_inspect_card_is_selected_and_does_not_open_and_with_edit_off_it_opens(server, context):
    page, deck = _open(server, context, INSPECT_TOPIC)
    state = "(s) => [document.querySelector(s).getAttribute('aria-expanded'), HTMLIT_DECK.getState().interaction]"
    assert deck.evaluate(state, INSPECT) == ["false", None], "fixture drift: the detail starts closed"
    at = _where(deck)
    # Test edit (Task 16e rule 1): the card's words take typing now, so the armed click is on its own area (padding)
    _click(page, _own_point(page, deck, INSPECT))
    deck.wait_for_function("() => document.querySelectorAll('[data-tellr-selected]').length > 0")
    assert _selected(deck) == [INSPECT_ID], "a button is selectable"
    _assert_handles_on(deck, INSPECT)
    _round_trip(page)
    assert deck.evaluate(state, INSPECT) == ["false", None], "with Edit on the click never reaches html-it"
    assert _where(deck) == at and _typing(page) == []
    # ... and a click on its words types there, selects the card unarmed, and still opens nothing
    # (Test edit, Task 16e escalation: the card's centre falls between its words, on an inner wrapper, which rule 5
    # treats as off the text; the press is on the words of its value line ``.v``)
    _click(page, _text_point(page, deck, INSPECT + " .v"))
    deck.wait_for_function("() => !!document.activeElement && document.activeElement.isContentEditable")
    _round_trip(page)
    assert _selected(deck) == [INSPECT_ID] and _handles(deck) == []
    assert deck.evaluate(state, INSPECT) == ["false", None]
    assert _where(deck) == at and _typing(page) == [TYPING_ON]
    page.keyboard.press("Escape")
    _round_trip(page)
    # Edit off: the selection goes, and the same click opens the detail (html-it's own interaction)
    _edit_off(page, deck)
    assert _selected(deck) == [] and _handles(deck) == []
    _click(page, _text_point(page, deck, INSPECT))
    deck.wait_for_function("(s) => document.querySelector(s).getAttribute('aria-expanded') === 'true'", arg=INSPECT)
    assert deck.evaluate("() => HTMLIT_DECK.getState().interaction")["id"] == "context"
    assert _selected(deck) == []


# --- rule 3: click versus type (#406's layoutPress and release) ------------------------------------------------------


def test_a_click_on_slide_text_types_there_and_selects_its_innermost_selectable_unarmed(server, context):
    page, deck = _open(server, context, "intro")
    at = _where(deck)
    _click(page, _text_point(page, deck, ROW_TEXT))
    deck.wait_for_function("(s) => document.querySelector(s).getAttribute('contenteditable') === 'plaintext-only'",
                           arg=ROW_TEXT)
    page.wait_for_function("() => window.__log.some(function (m) { return m.type === 'htmlit:typing'; })")
    assert _typing(page) == [TYPING_ON], "a click on text types (Task 8)"
    assert _selected(deck) == [ROW_ID], "and the selection is the innermost selectable, the row"
    assert _handles(deck) == [], "unarmed: no handles"
    # Escape is the typing's (the text goes back); the selection stays, still unarmed
    page.keyboard.press("Escape")
    page.wait_for_function("() => window.__log.filter(function (m) { return m.type === 'htmlit:typing'; }).length >= 2")
    assert _editable(deck) == 0
    assert _selected(deck) == [ROW_ID] and _handles(deck) == []
    assert _where(deck) == at
    # unarmed: an arrow pages exactly as today, and nothing is nudged
    page.keyboard.press("ArrowDown")
    deck.wait_for_function("(n) => HTMLIT_DECK.getState().topic === n", arg=at[0] + 1)
    _round_trip(page)
    assert _layout_posts(page) == [] and _inline(deck, ROW)["translate"] == ""
    assert _selected(deck) == [], "the topic change cleared the selection"


def test_a_click_on_text_inside_a_card_types_and_selects_the_card_unarmed(server, context):
    """The signal card's value is a span: the card is the innermost selectable under it."""
    page, deck = _open(server, context, "big-picture")
    _click(page, _text_point(page, deck, CARD_VALUE))
    deck.wait_for_function("(s) => document.querySelector(s).getAttribute('contenteditable') === 'plaintext-only'",
                           arg=CARD_VALUE)
    assert _selected(deck) == [CARD_ID] and _handles(deck) == []
    page.keyboard.press("Escape")


def test_a_plain_click_on_a_selected_element_selects_it_alone_armed_and_on_its_text_types_unarmed(server, context):
    page, deck = _open(server, context, "intro")
    # armed by a click on the row itself
    _click(page, _own_point(page, deck, ROW))
    deck.wait_for_function("() => document.querySelectorAll('.tellr-layout-handle').length > 0")
    assert _selected(deck) == [ROW_ID]
    _assert_handles_on(deck, ROW)
    # a second click, on its text, types in it: the row alone, unarmed
    _click(page, _text_point(page, deck, ROW_TEXT))
    deck.wait_for_function("(s) => document.querySelector(s).getAttribute('contenteditable') === 'plaintext-only'",
                           arg=ROW_TEXT)
    assert _selected(deck) == [ROW_ID] and _handles(deck) == []
    page.keyboard.press("Escape")
    page.wait_for_function("() => window.__log.filter(function (m) { return m.type === 'htmlit:typing'; }).length >= 2")
    # a multi-selection, then a plain click on one of its members: that member alone, armed
    _goto(page, deck, "big-picture")
    _settle(deck)
    _click(page, _at(page, deck, FIRST_CARD), ("Shift",))
    _click(page, _at(page, deck, STAKES), ("Shift",))
    assert _selected(deck) == sorted([FIRST_CARD_ID, STAKES_ID])
    assert _handles(deck) == [], "handles show only for a single selection"
    _click(page, _at(page, deck, STAKES))
    deck.wait_for_function("() => document.querySelectorAll('.tellr-layout-handle').length > 0")
    assert _selected(deck) == [STAKES_ID]
    _assert_handles_on(deck, STAKES)
    # a plain click on the text of a member of a multi-selection types, and the selection is that member alone
    _click(page, _at(page, deck, CARD), ("Shift",))
    assert _selected(deck) == sorted([CARD_ID, STAKES_ID])
    _click(page, _text_point(page, deck, CARD_VALUE))
    deck.wait_for_function("(s) => document.querySelector(s).getAttribute('contenteditable') === 'plaintext-only'",
                           arg=CARD_VALUE)
    assert _selected(deck) == [CARD_ID] and _handles(deck) == []
    page.keyboard.press("Escape")
    _round_trip(page)
    assert _layout_posts(page) == []


@pytest.mark.parametrize("key", ["Meta", "Control", "Shift"])
def test_a_modifier_click_toggles_the_innermost_selectable_types_nothing_moves_nothing_and_arms(key, server, context):
    page, deck = _open(server, context, "intro")
    at = _where(deck)
    _click(page, _text_point(page, deck, ROW_TEXT), (key,))
    deck.wait_for_function("() => document.querySelectorAll('[data-tellr-selected]').length > 0")
    assert _selected(deck) == [ROW_ID]
    assert _editable(deck) == 0 and _typing(page) == [], f"a {key}-click on text types nothing"
    _assert_handles_on(deck, ROW)   # a single armed selection
    _click(page, _text_point(page, deck, ROW2 + " > .qt"), (key,))
    assert _selected(deck) == sorted([ROW_ID, ROW2_ID]), "added"
    assert _handles(deck) == []
    _click(page, _text_point(page, deck, ROW_TEXT), (key,))
    assert _selected(deck) == [ROW2_ID], "toggled out"
    _click(page, _own_point(page, deck, GOAL), (key,))
    assert _selected(deck) == sorted([ROW2_ID, GOAL_ID]), "an element and one inside it can both be selected"
    # a modifier press that moves is never a move
    _drag(page, _own_point(page, deck, ROW3), (40, 20), keys=(key,))
    _round_trip(page)
    assert _layout_posts(page) == [] and _inline(deck, ROW3)["translate"] == ""
    assert _editable(deck) == 0 and _typing(page) == []
    assert _where(deck) == at, "no modifier click reaches the deck"
    # armed: an arrow nudges the selection (only the outer of the nested pair moves) instead of paging
    page.keyboard.press("ArrowRight")
    [post] = _wait_posts(page, 1)
    assert post == _edit(GOAL_ID, None, {"translate": "1px 0px"}), post
    assert _where(deck) == at


def test_inside_the_text_being_typed_shift_click_is_the_browser_s_and_cmd_click_commits_and_toggles(server, context):
    page, deck = _open(server, context, "intro")
    text = _text_point(page, deck, ROW_TEXT)
    _click(page, text)
    deck.wait_for_function("(s) => document.querySelector(s).getAttribute('contenteditable') === 'plaintext-only'",
                           arg=ROW_TEXT)
    assert _selected(deck) == [ROW_ID]
    # Shift-click inside the text being typed: the browser's own extend; typing goes on, nothing toggles
    r = _rect(deck, ROW_TEXT)
    _click(page, _page_pt(page, r["x"] + 3, r["y"] + r["h"] / 2), ("Shift",))
    page.wait_for_timeout(200)
    assert deck.evaluate("(s) => document.activeElement === document.querySelector(s)", ROW_TEXT), "still typing"
    assert deck.evaluate("() => !window.getSelection().isCollapsed"), "Shift-click extended the text selection"
    assert _selected(deck) == [ROW_ID]
    page.keyboard.press("End")
    page.keyboard.type("!")
    # Cmd-click inside it: the typing is committed first, then the row toggles out
    _click(page, text, ("Meta",))
    page.wait_for_function("() => window.__log.some(function (m) { return m.type === 'htmlit:text-edit'; })")
    [typed] = _posted(page, "htmlit:text-edit")
    assert typed["id"] == ROW_TEXT_ID and typed["text"].endswith("!"), typed
    assert _editable(deck) == 0
    assert _selected(deck) == [], "the Cmd-click toggled the row out of the selection"
    _click(page, _text_point(page, deck, ROW3 + " > .qt"), ("Meta",))
    assert _selected(deck) == [ROW3_ID] and _editable(deck) == 0


def test_with_edit_on_a_ctrl_held_context_menu_is_suppressed_and_a_plain_one_is_not(server, context):
    page, deck = _open(server, context, "big-picture")
    deck.evaluate("() => { window.__menus = []; window.addEventListener('contextmenu', function (e) {"
                  " window.__menus.push(e.defaultPrevented); }); }")
    pt = _at(page, deck, CARD)
    _with_keys(page, ("Control",), lambda: page.mouse.click(*pt, button="right"))
    page.mouse.click(*pt, button="right")
    page.wait_for_timeout(200)
    assert deck.evaluate("window.__menus") == [True, False]
    _edit_off(page, deck)
    _with_keys(page, ("Control",), lambda: page.mouse.click(*pt, button="right"))
    page.wait_for_timeout(200)
    assert deck.evaluate("window.__menus") == [True, False, False], "with Edit off nothing is touched"


# --- rule 3: the marquee ---------------------------------------------------------------------------------------------


def _outermost_inside(deck, box: dict) -> list:
    """The oracle: the outermost selectables of the topic on screen wholly inside a frame-px box, as paths."""
    return sorted(deck.evaluate(
        "(b) => { " + _PATH_JS + _SELECTABLE_JS + " var sec = document.querySelector('section.slide.active')"
        " || document.querySelectorAll('section.slide[data-slide-id]')[HTMLIT_DECK.getState().topic], kept = [];"
        " sec.querySelectorAll('*').forEach(function (el) { if (!selectable(el) || !boxed(el)) return;"
        " var r = el.getBoundingClientRect(); if (r.left < b.left || r.top < b.top || r.right > b.right"
        " || r.bottom > b.bottom) return; for (var i = 0; i < kept.length; i++) if (kept[i].contains(el)) return;"
        " kept.push(el); }); return kept.map(pathOf); }", box))


def _marquee(page, deck, start, end, keys=()) -> list:
    """Draw a marquee from ``start`` to ``end`` (page px); answer the oracle's set for that box."""
    fx, fy = _frame_xy(page)
    box = {"left": min(start[0], end[0]) - fx, "top": min(start[1], end[1]) - fy,
           "right": max(start[0], end[0]) - fx, "bottom": max(start[1], end[1]) - fy}
    want = _outermost_inside(deck, box)
    _drag_to(page, start, end, keys=keys)
    page.wait_for_timeout(150)
    return want


def test_a_marquee_from_the_slide_background_selects_the_outermost_selectables_wholly_inside_armed(server, context):
    page, deck = _open(server, context, "big-picture")
    at = _where(deck)
    first, card = _box(deck, FIRST_CARD), _box(deck, CARD)
    start = _background_point(page, deck, "big-picture", min(first["top"], card["top"]) - 8)
    end = _page_pt(page, card["right"] + 6, max(first["bottom"], card["bottom"]) + 8)
    assert _box(deck, HERO)["right"] > card["right"] + 6, "fixture drift: the hero is only partly inside"
    page.mouse.move(*start)
    page.mouse.down()
    page.mouse.move(*end, steps=10)
    assert _guides(deck) == [], "a marquee never snaps"
    page.mouse.up()
    page.wait_for_timeout(150)
    assert _selected(deck) == sorted([FIRST_CARD_ID, CARD_ID]), \
        "the outermost wholly inside: both cards, not the chart inside the signal card, not the hero"
    _round_trip(page)
    assert _where(deck) == at, "the marquee and the click its release makes never reach the deck"
    assert _layout_posts(page) == [] and _handles(deck) == []
    # a marquee arms: an arrow nudges both
    page.keyboard.press("ArrowUp")
    [post] = _wait_posts(page, 1)
    items = _by_id(post)
    assert items == {FIRST_CARD_ID: {"id": FIRST_CARD_ID, "before": None, "styles": {"translate": "0px -1px"}},
                     CARD_ID: {"id": CARD_ID, "before": None, "styles": {"translate": "0px -1px"}}}
    assert _where(deck) == at


@pytest.mark.parametrize("key", ["Shift", "Meta", "Control"])
def test_a_marquee_with_a_modifier_adds_to_the_selection(key, server, context):
    page, deck = _open(server, context, "big-picture")
    _click(page, _at(page, deck, STAKES), (key,))
    assert _selected(deck) == [STAKES_ID]
    first, card = _box(deck, FIRST_CARD), _box(deck, CARD)
    start = _background_point(page, deck, "big-picture", min(first["top"], card["top"]) - 8)
    end = _page_pt(page, card["right"] + 6, max(first["bottom"], card["bottom"]) + 8)
    _drag_to(page, start, end, keys=(key,))
    page.wait_for_timeout(150)
    assert _selected(deck) == sorted([FIRST_CARD_ID, CARD_ID, STAKES_ID])
    # control: the same marquee with no modifier replaces the selection
    _drag_to(page, start, end)
    page.wait_for_timeout(150)
    assert _selected(deck) == sorted([FIRST_CARD_ID, CARD_ID])


def test_a_marquee_over_the_rows_of_a_card_selects_the_rows_not_the_card(server, context):
    page, deck = _open(server, context, "intro")
    r1, r3, goal = _box(deck, ROW), _box(deck, ROW3), _box(deck, GOAL)
    assert r1["right"] + 4 < goal["right"], "fixture drift: the card reaches past its rows"
    start = _background_point(page, deck, "intro", r1["top"] - 4)
    end = _page_pt(page, r1["right"] + 4, r3["bottom"] + 5)
    want = _marquee(page, deck, start, end)
    assert want == sorted([ROW_ID, ROW2_ID, ROW3_ID]), f"fixture drift: {want}"
    assert _selected(deck) == want


def test_a_plain_click_on_the_slide_background_clears_the_selection_and_still_reaches_html_it(server, context):
    page, deck = _open(server, context, "big-picture")
    at = _where(deck)
    _click(page, _at(page, deck, CARD))
    deck.wait_for_function("() => document.querySelectorAll('[data-tellr-selected]').length > 0")
    _click(page, _background_point(page, deck, "big-picture", _box(deck, CARD)["top"] + 40))
    deck.wait_for_function("(n) => HTMLIT_DECK.getState().topic === n", arg=at[0] + 1)
    assert _selected(deck) == [] and _handles(deck) == []


def test_escape_during_a_marquee_leaves_the_selection_as_it_was_posts_nothing_and_never_pages(server, context):
    page, deck = _open(server, context, "big-picture")
    at = _where(deck)
    _click(page, _at(page, deck, STAKES))
    deck.wait_for_function("() => document.querySelectorAll('[data-tellr-selected]').length > 0")
    first, card = _box(deck, FIRST_CARD), _box(deck, CARD)
    start = _background_point(page, deck, "big-picture", min(first["top"], card["top"]) - 8)
    end = _page_pt(page, card["right"] + 6, max(first["bottom"], card["bottom"]) + 8)
    _drag_to(page, start, end, release=False)
    page.keyboard.press("Escape")
    page.mouse.up()
    _round_trip(page)
    assert _selected(deck) == [STAKES_ID], "as at the press"
    assert _layout_posts(page) == [] and _where(deck) == at


# --- rule 4: the 20 cap ---------------------------------------------------------------------------------------------


def test_the_selection_holds_at_most_20_and_a_step_past_it_changes_nothing_and_says_so(server, context):
    """On the intro (23 selectables): additive marquees and Shift-clicks up to 20, then an additive click and an
    additive marquee that would each make 21 leave the selection as it was and each post one select-limit."""
    page, deck = _open(server, context, "intro")
    at = _where(deck)
    b = {s: _box(deck, s) for s in (ROW, ROW3, GOAL, GOAL_STEP, PATH_CARD, DECIDE, INTRO + " .hero",
                                       INTRO + " .eyebrow", INTRO + " h1")}
    btns = sorted(deck.evaluate("(s) => Array.prototype.map.call(document.querySelectorAll(s), function (e) {"
                                " var r = e.getBoundingClientRect(); return [r.left, r.top, r.right, r.bottom]; })",
                                INTRO + " .icard.path button"))
    idecs = deck.evaluate("(s) => Array.prototype.map.call(document.querySelectorAll(s), function (e) {"
                          " var r = e.getBoundingClientRect(); return [r.left, r.top, r.right, r.bottom]; })",
                          INTRO + " .icard.decide .idec")
    assert len(btns) == 3 and len(idecs) == 3, "fixture drift"
    hero = b[INTRO + " .hero"]
    top, bottom = hero["top"] - 5, hero["bottom"] + 5
    plan = []
    sel = []

    def marquee(start, end, gain_count):
        want = _marquee(page, deck, start, end, keys=("Shift",) if sel else ())
        new = sorted(set(sel) | set(want))
        assert len(new) - len(sel) == gain_count, f"fixture drift at step {len(plan)}: {want}"
        sel[:] = new
        plan.append(len(sel))
        assert _selected(deck) == sel, f"after step {len(plan)}"

    def shift_click(pt, eid):
        _click(page, pt, ("Shift",))
        sel[:] = sorted(set(sel) | {eid})
        plan.append(len(sel))
        assert _selected(deck) == sel, f"after step {len(plan)}"

    # the goal card's three rows, then the path card's buttons and the decide card's rows, then the eyebrow and h1
    marquee(_background_point(page, deck, "intro", b[ROW]["top"] - 4),
            _page_pt(page, b[ROW]["right"] + 4, b[ROW3]["bottom"] + 5), 3)
    y1 = min(btns[0][1], idecs[0][1]) - 4
    marquee(_background_point(page, deck, "intro", y1, "right"),
            _page_pt(page, btns[0][0] - 5, max(btns[2][3], idecs[2][3]) + 6), 6)
    marquee(_background_point(page, deck, "intro", b[INTRO + " .eyebrow"]["top"] - 8),
            _page_pt(page, b[INTRO + " h1"]["right"] + 5, b[INTRO + " h1"]["bottom"] + 4), 2)
    # the goal and decide steps (each the outermost of its card), then the arrows and the path step
    marquee(_background_point(page, deck, "intro", top), _page_pt(page, b[GOAL_STEP]["right"] + 3, bottom), 1)
    marquee(_background_point(page, deck, "intro", top, "right"), _page_pt(page, b[DECIDE]["left"] - 3, bottom), 1)
    marquee(_background_point(page, deck, "intro", top), _page_pt(page, b[PATH_CARD]["right"] + 3, bottom), 2)
    marquee(_background_point(page, deck, "intro", top, "right"), _page_pt(page, b[PATH_CARD]["left"] - 3, bottom), 1)
    assert len(sel) == 16, sel
    # the header's own area, the stage's own area, and two cards by their captions (Shift: no typing)
    shift_click(_own_point(page, deck, INTRO + " .hd"), "intro/0")
    shift_click(_own_point(page, deck, INTRO + " .stage"), "intro/1")
    shift_click(_text_point(page, deck, GOAL_CAP), GOAL_ID)
    shift_click(_text_point(page, deck, PATH_CARD + " > .cap"), PATH_CARD_ID)
    assert plan == [3, 9, 11, 12, 13, 15, 16, 17, 18, 19, 20], plan
    assert _limits(page) == [] and _editable(deck) == 0
    full = list(sel)

    # an additive click that would add a 21st adds nothing
    _click(page, _text_point(page, deck, DECIDE + " > .cap"), ("Shift",))
    page.wait_for_function("() => window.__log.filter(function (m) { return m.type === 'htmlit:select-limit'; })"
                           ".length >= 1")
    assert _selected(deck) == full and _limits(page) == [SELECT_LIMIT]
    # an additive marquee whose result would be 21 (the hero) leaves the selection as it was
    want = _marquee(page, deck, _background_point(page, deck, "intro", top),
                    _page_pt(page, hero["right"] + 3, bottom), keys=("Shift",))
    assert HERO_ID.replace("big-picture", "intro") in want, f"fixture drift: {want}"
    page.wait_for_function("() => window.__log.filter(function (m) { return m.type === 'htmlit:select-limit'; })"
                           ".length >= 2")
    assert _selected(deck) == full and _limits(page) == [SELECT_LIMIT, SELECT_LIMIT]
    # toggling one out makes room again
    _click(page, _own_point(page, deck, INTRO + " .hd"), ("Shift",))
    assert len(_selected(deck)) == 19
    _click(page, _text_point(page, deck, DECIDE + " > .cap"), ("Shift",))
    assert len(_selected(deck)) == 20 and DECIDE_ID in _selected(deck)
    _round_trip(page)
    assert len(_limits(page)) == 2 and _where(deck) == at and _layout_posts(page) == []


# --- rule 5: moving a selection -----------------------------------------------------------------------------------


def test_a_drag_on_a_member_moves_the_whole_selection_together_and_posts_one_layout_edits(server, context):
    page, deck = _open(server, context, "big-picture")
    at = _where(deck)
    _click(page, _at(page, deck, FIRST_CARD), ("Shift",))
    _click(page, _at(page, deck, STAKES), ("Shift",))
    assert _selected(deck) == sorted([FIRST_CARD_ID, STAKES_ID])
    k = _k(deck, STAKES)
    plain = {s: _box(deck, s) for s in (FIRST_CARD, STAKES, CARD)}
    _drag(page, _at(page, deck, STAKES), (40, 20), keys=("Alt",))
    _round_trip(page)
    posts = _layout_posts(page)
    assert [p["type"] for p in posts] == [LAYOUT_EDITS], f"one post for the gesture: {posts}"
    items = _by_id(posts[0])
    assert set(items) == {FIRST_CARD_ID, STAKES_ID}
    for eid, sel in ((FIRST_CARD_ID, FIRST_CARD), (STAKES_ID, STAKES)):
        it = items[eid]
        assert it["before"] is None and set(it["styles"]) == {"translate"}, it
        x, y = _translate_of(it["styles"])
        assert abs(x - _jsround(40 / k)) <= 1 and abs(y - _jsround(20 / k)) <= 1, it
        assert _inline(deck, sel)["translate"] == _as_set(deck, "translate", it["styles"]["translate"])
    _settle(deck)
    for sel in (FIRST_CARD, STAKES):
        now = _box(deck, sel)
        assert abs(now["left"] - plain[sel]["left"] - 40) <= 1.5 and abs(now["top"] - plain[sel]["top"] - 20) <= 1.5
    assert _box(deck, CARD) == plain[CARD] and _inline(deck, CARD)["translate"] == "", "the unselected card stays"
    assert _selected(deck) == sorted([FIRST_CARD_ID, STAKES_ID]) and _where(deck) == at


def test_a_drag_from_inside_a_selected_element_moves_the_whole_selection(server, context):
    page, deck = _open(server, context, "intro")
    _click(page, _own_point(page, deck, GOAL), ("Shift",))
    _click(page, _own_point(page, deck, DECIDE), ("Shift",))
    assert _selected(deck) == sorted([GOAL_ID, DECIDE_ID])
    _drag(page, _own_point(page, deck, ROW), (20, 10), keys=("Alt",))
    _round_trip(page)
    [post] = _layout_posts(page)
    assert set(_by_id(post)) == {GOAL_ID, DECIDE_ID}, "the row is inside a selected card: the selection moves"
    assert _inline(deck, ROW)["translate"] == ""


def test_a_drag_of_an_unselected_element_makes_it_alone_the_selection_and_moves_it(server, context):
    page, deck = _open(server, context, "big-picture")
    _click(page, _at(page, deck, FIRST_CARD), ("Shift",))
    _click(page, _at(page, deck, STAKES), ("Shift",))
    k = _k(deck, CARD)
    _drag(page, _at(page, deck, CARD), (30, 0), keys=("Alt",))
    _round_trip(page)
    [post] = _layout_posts(page)
    assert post == _edit(CARD_ID, None, {"translate": _tr(_translate_of(post["styles"])[0], 0)}), post
    assert abs(_translate_of(post["styles"])[0] - _jsround(30 / k)) <= 1
    assert _selected(deck) == [CARD_ID]
    assert _inline(deck, FIRST_CARD)["translate"] == "" and _inline(deck, STAKES)["translate"] == ""


def test_a_multi_move_is_clamped_as_one_union_inside_the_canvas(server, context):
    page, deck = _open(server, context, "big-picture")
    canvas = _canvas_rect(deck)
    _click(page, _at(page, deck, FIRST_CARD), ("Shift",))
    _click(page, _at(page, deck, STAKES), ("Shift",))
    plain = {s: _box(deck, s) for s in (FIRST_CARD, STAKES)}
    room = canvas["right"] - plain[STAKES]["right"]
    assert 40 < room < 300, f"fixture drift: {room}"
    _drag(page, _at(page, deck, FIRST_CARD), (int(room) + 150, 0), keys=("Alt",))
    _round_trip(page)
    [post] = _layout_posts(page)
    items = _by_id(post)
    assert items[FIRST_CARD_ID]["styles"] == items[STAKES_ID]["styles"], "one delta for the whole selection"
    _settle(deck)
    k = _k(deck, STAKES)
    stakes, first = _box(deck, STAKES), _box(deck, FIRST_CARD)
    assert stakes["right"] <= canvas["right"] + 1, "the union stays inside the canvas"
    assert stakes["right"] >= canvas["right"] - k - 1, "and stops at its edge, not short of it"
    assert abs((first["left"] - plain[FIRST_CARD]["left"]) - (stakes["left"] - plain[STAKES]["left"])) <= 1, \
        "the first card moved as far as the clamped one: clamped as one union, not one by one"


def test_when_one_selected_element_is_inside_another_only_the_outer_one_moves_and_nudges(server, context):
    page, deck = _open(server, context, "big-picture")
    _click(page, _at(page, deck, CARD), ("Shift",))
    _click(page, _text_point(page, deck, CHART_DOT), ("Shift",))
    assert _selected(deck) == sorted([CARD_ID, CHART_ID])
    k = _k(deck, CARD)
    _drag(page, _text_point(page, deck, CHART_DOT), (30, 0), keys=("Alt",))
    _round_trip(page)
    [post] = _layout_posts(page)
    assert post["type"] == LAYOUT_EDIT and post["id"] == CARD_ID, "one element changed: Task 9's post"
    assert abs(_translate_of(post["styles"])[0] - _jsround(30 / k)) <= 1
    assert _inline(deck, CHART)["translate"] == "", "the inner one is carried, never moved twice"
    x0 = _translate_of(post["styles"])[0]
    page.keyboard.press("ArrowRight")
    posts = _wait_posts(page, 2)
    assert posts[1] == _edit(CARD_ID, post["styles"], {"translate": _tr(x0 + 1, _translate_of(post["styles"])[1])})
    assert _inline(deck, CHART)["translate"] == ""


# --- rule 6: resize handles ---------------------------------------------------------------------------------------


def test_handles_show_for_a_single_armed_selection_follow_it_and_live_outside_every_section(server, context):
    page, deck = _open(server, context, "big-picture")
    before = _structure(deck)
    _click(page, _at(page, deck, CARD))
    deck.wait_for_function("() => document.querySelectorAll('.tellr-layout-handle').length >= 8")
    _assert_handles_on(deck, CARD)
    _drag(page, _at(page, deck, CARD), (-40, 25), keys=("Alt",))
    _settle(deck)
    _assert_handles_on(deck, CARD)
    _click(page, _at(page, deck, STAKES), ("Shift",))
    assert _handles(deck) == [], "two selected: no handles"
    _click(page, _at(page, deck, STAKES), ("Shift",))
    _assert_handles_on(deck, CARD)
    assert _structure(deck) == before, "nothing was added inside any section"


def _resize(page, deck, selector: str, handle: str, delta: tuple, *, keys=("Alt",)) -> dict:
    """Arm ``selector`` (its own point, or Shift for text), drag ``handle`` by ``delta``; answer what was measured."""
    k = _k(deck, selector)
    w0, h0 = _size(deck, selector)
    b0 = _box(deck, selector)
    pt = _handle_point(page, deck, handle)
    _drag(page, pt, delta, keys=keys)
    _round_trip(page)
    _settle(deck)
    return {"k": k, "w0": w0, "h0": h0, "b0": b0, "b1": _box(deck, selector), "posts": _layout_posts(page)}


def _arm(page, deck, selector: str, *, how: str = "own") -> None:
    """Make ``selector`` the one armed selection: a plain click on its own area (``own``), a plain click on its
    centre (``centre``: an svg's insides, which are not text), or a Shift-click on its text (``text``: a click on text
    types and is unarmed, a Shift-click arms)."""
    if how == "text":
        _click(page, _text_point(page, deck, selector), ("Shift",))
    elif how == "centre":
        _click(page, _text_point(page, deck, selector))
    else:
        _click(page, _own_point(page, deck, selector))
    deck.wait_for_function("() => document.querySelectorAll('.tellr-layout-handle').length >= 8")


def _assert_inline_is_posted(deck, selector: str, styles: dict) -> None:
    inline = _inline(deck, selector)
    for prop in ("translate", "width", "height"):
        want = _as_set(deck, prop, styles[prop]) if styles.get(prop) else ""
        if prop == "translate" and not styles.get(prop):
            assert inline[prop] in ("", _as_set(deck, "translate", "0px 0px")), inline
        else:
            assert inline[prop] == want, f"{prop}: inline {inline} vs posted {styles}"


def test_a_west_handle_moves_the_left_edge_with_the_pointer_and_keeps_the_right_edge_still(server, context):
    page, deck = _open(server, context, "intro")
    _arm(page, deck, ROW)
    m = _resize(page, deck, ROW, "w", (-30, 0))
    k, b0, b1 = m["k"], m["b0"], m["b1"]
    [post] = m["posts"]
    assert post["type"] == LAYOUT_EDIT and post["id"] == ROW_ID and post["before"] is None, post
    styles = post["styles"]
    assert abs(int(styles["width"][:-2]) - _jsround(m["w0"] + 30 / k)) <= 1, styles
    assert "height" not in styles or styles["height"] == f"{_jsround(m['h0'])}px", "an edge changes one dimension"
    assert _translate_of(styles)[0] < 0, "a west resize writes a translate to hold the right edge"
    _assert_inline_is_posted(deck, ROW, styles)
    assert abs(b1["left"] - (b0["left"] - 30)) <= max(2, 30 * 0.04), f"the left edge follows the pointer: {b0} {b1}"
    assert abs(b1["right"] - b0["right"]) <= k + 0.01, f"the right edge stays within 1 canvas px: {b0} {b1}"
    assert abs(b1["top"] - b0["top"]) <= k and abs(b1["bottom"] - b0["bottom"]) <= k


def test_a_north_handle_moves_the_top_edge_with_the_pointer_and_keeps_the_bottom_edge_still(server, context):
    page, deck = _open(server, context, "intro")
    _arm(page, deck, ROW)
    m = _resize(page, deck, ROW, "n", (0, -24))
    k, b0, b1 = m["k"], m["b0"], m["b1"]
    [post] = m["posts"]
    styles = post["styles"]
    assert post["id"] == ROW_ID
    assert abs(int(styles["height"][:-2]) - _jsround(m["h0"] + 24 / k)) <= 1, styles
    assert "width" not in styles or styles["width"] == f"{_jsround(m['w0'])}px"
    assert _translate_of(styles)[1] < 0
    _assert_inline_is_posted(deck, ROW, styles)
    assert abs(b1["top"] - (b0["top"] - 24)) <= 2, f"the top edge follows the pointer: {b0} {b1}"
    assert abs(b1["bottom"] - b0["bottom"]) <= k + 0.01, f"the bottom edge stays within 1 canvas px: {b0} {b1}"
    assert abs(b1["left"] - b0["left"]) <= k and abs(b1["right"] - b0["right"]) <= k


@pytest.mark.parametrize("handle, delta", [("nw", (-30, -20)), ("se", (30, 24)), ("ne", (24, -16)), ("sw", (-20, 18))])
def test_a_corner_handle_changes_both_sizes_and_holds_the_opposite_corner(handle, delta, server, context):
    page, deck = _open(server, context, "big-picture")
    _click(page, _at(page, deck, CARD))
    deck.wait_for_function("() => document.querySelectorAll('.tellr-layout-handle').length >= 8")
    m = _resize(page, deck, CARD, handle, delta)
    k, b0, b1 = m["k"], m["b0"], m["b1"]
    [post] = m["posts"]
    styles = post["styles"]
    assert post["id"] == CARD_ID and post["before"] is None
    sx = 1 if "e" in handle else -1
    sy = 1 if "s" in handle else -1
    assert abs(int(styles["width"][:-2]) - _jsround(m["w0"] + sx * delta[0] / k)) <= 1, styles
    assert abs(int(styles["height"][:-2]) - _jsround(m["h0"] + sy * delta[1] / k)) <= 1, styles
    _assert_inline_is_posted(deck, CARD, styles)
    moving_x, held_x = ("right", "left") if sx > 0 else ("left", "right")
    moving_y, held_y = ("bottom", "top") if sy > 0 else ("top", "bottom")
    assert abs(b1[moving_x] - (b0[moving_x] + delta[0])) <= 2, f"{handle}: the dragged corner follows ({b0}, {b1})"
    assert abs(b1[moving_y] - (b0[moving_y] + delta[1])) <= 2, f"{handle}: the dragged corner follows ({b0}, {b1})"
    assert abs(b1[held_x] - b0[held_x]) <= k + 0.01 and abs(b1[held_y] - b0[held_y]) <= k + 0.01, \
        f"{handle}: the opposite corner stays within 1 canvas px ({b0}, {b1})"


def test_a_corner_handle_on_an_svg_keeps_its_proportions(server, context):
    page, deck = _open(server, context, "end")
    _arm(page, deck, LOCKUP, how="centre")
    assert _selected(deck) == [LOCKUP_ID]
    m = _resize(page, deck, LOCKUP, "se", (60, 4))
    [post] = m["posts"]
    styles = post["styles"]
    assert post["id"] == LOCKUP_ID
    w, h = int(styles["width"][:-2]), int(styles["height"][:-2])
    assert abs(w / h - m["w0"] / m["h0"]) <= 0.02 * (m["w0"] / m["h0"]), f"proportions kept: {styles}, {m}"
    assert w > m["w0"] + 30, "the farther axis drives the size"
    b1 = m["b1"]
    assert abs(b1["w"] / b1["h"] - m["b0"]["w"] / m["b0"]["h"]) <= 0.02 * (m["b0"]["w"] / m["b0"]["h"])
    assert abs(b1["left"] - m["b0"]["left"]) <= m["k"] + 0.01 and abs(b1["top"] - m["b0"]["top"]) <= m["k"] + 0.01


def test_a_resize_never_goes_below_24_by_16_canvas_px(server, context):
    page, deck = _open(server, context, "intro")
    _arm(page, deck, ROW)
    w0, h0 = _size(deck, ROW)
    assert w0 > 24 and h0 > 16, "fixture drift"
    m = _resize(page, deck, ROW, "se", (-430, -200))
    [post] = m["posts"]
    assert post["styles"]["width"] == "24px" and post["styles"]["height"] == "16px", post
    assert abs(m["b1"]["left"] - m["b0"]["left"]) <= m["k"] + 0.01 and abs(m["b1"]["top"] - m["b0"]["top"]) <= m["k"]


def test_a_resize_is_clamped_to_the_canvas(server, context):
    page, deck = _open(server, context, "end")
    canvas = _canvas_rect(deck)
    _arm(page, deck, LOCKUP, how="centre")
    assert _selected(deck) == [LOCKUP_ID]
    room = canvas["right"] - _box(deck, LOCKUP)["right"]
    assert canvas["right"] + 12 < 1360 - 6, "fixture drift: the pointer can pass the canvas edge inside the frame"
    m = _resize(page, deck, LOCKUP, "e", (int(room) + 12, 0))
    [post] = m["posts"]
    assert post["id"] == LOCKUP_ID
    assert m["b1"]["right"] <= canvas["right"] + 1, "the resized box stays inside the canvas"
    assert m["b1"]["right"] >= canvas["right"] - m["k"] - 1, "and stops at its edge"


def test_a_press_on_a_handle_resizes_whatever_modifier_is_held(server, context):
    page, deck = _open(server, context, "big-picture")
    _click(page, _at(page, deck, CARD))
    deck.wait_for_function("() => document.querySelectorAll('.tellr-layout-handle').length >= 8")
    m = _resize(page, deck, CARD, "s", (0, 20), keys=("Alt", "Shift"))
    [post] = m["posts"]
    assert post["id"] == CARD_ID and abs(int(post["styles"]["height"][:-2]) - _jsround(m["h0"] + 20 / m["k"])) <= 1
    assert _selected(deck) == [CARD_ID]


# --- rule 7: nudges ---------------------------------------------------------------------------------------------


def test_arrows_nudge_an_armed_selection_1_or_10_canvas_px_never_page_and_post_once_after_the_burst(server, context):
    page, deck = _open(server, context, "big-picture")
    at = _where(deck)
    _click(page, _at(page, deck, CARD))
    deck.wait_for_function("() => document.querySelectorAll('.tellr-layout-handle').length >= 8")
    page.keyboard.press("ArrowRight")
    assert _inline(deck, CARD)["translate"] == _as_set(deck, "translate", "1px 0px"), "a nudge shows at once"
    _nudges(page, "ArrowRight", "Shift+ArrowDown", "ArrowLeft", "ArrowRight")
    last = _now(page)
    assert _inline(deck, CARD)["translate"] == _as_set(deck, "translate", "2px 10px")
    page.wait_for_timeout(300)
    assert _layout_posts(page) == [], "no post during the burst"
    [post] = _wait_posts(page, 1)
    assert post == _edit(CARD_ID, None, {"translate": "2px 10px"})
    assert _times(page)[0] - last >= 450, "one post about 600 ms after the last nudge"
    page.wait_for_timeout(800)
    assert len(_layout_posts(page)) == 1
    assert _where(deck) == at, "no arrow paged the deck"
    # the next burst starts from there
    _nudges(page, "Shift+ArrowUp")
    posts = _wait_posts(page, 2)
    assert posts[1] == _edit(CARD_ID, {"translate": "2px 10px"}, {"translate": "2px 0px"})
    assert _where(deck) == at


def test_a_nudge_of_a_multi_selection_posts_one_layout_edits(server, context):
    page, deck = _open(server, context, "big-picture")
    _click(page, _at(page, deck, FIRST_CARD), ("Shift",))
    _click(page, _at(page, deck, STAKES), ("Shift",))
    _nudges(page, "Shift+ArrowUp", "ArrowLeft")
    [post] = _wait_posts(page, 1)
    assert _by_id(post) == {FIRST_CARD_ID: {"id": FIRST_CARD_ID, "before": None, "styles": {"translate": "-1px -10px"}},
                            STAKES_ID: {"id": STAKES_ID, "before": None, "styles": {"translate": "-1px -10px"}}}


def test_with_nothing_selected_arrows_page_exactly_as_today(server, context):
    page, deck = _open(server, context, "big-picture")
    at = _where(deck)
    page.keyboard.press("ArrowRight")
    deck.wait_for_function("(n) => HTMLIT_DECK.getState().topic === n", arg=at[0] + 1)
    page.keyboard.press("ArrowUp")
    deck.wait_for_function("(n) => HTMLIT_DECK.getState().topic === n", arg=at[0])
    _round_trip(page)
    assert _layout_posts(page) == []


def test_a_nudge_is_clamped_to_the_canvas(server, context):
    page, deck = _open(server, context, "end")
    canvas = _canvas_rect(deck)
    _arm(page, deck, LEGAL, how="text")
    k = _k(deck, LEGAL)
    room = (_box(deck, LEGAL)["left"] - canvas["x"]) / k
    assert 20 < room < 120, f"fixture drift: {room}"
    _nudges(page, *["Shift+ArrowLeft"] * 14)
    [post] = _wait_posts(page, 1)
    assert post["id"] == LEGAL_ID
    _settle(deck)
    left = _box(deck, LEGAL)["left"]
    assert canvas["x"] - 1 <= left <= canvas["x"] + k + 1, f"clamped at the canvas edge: {left} vs {canvas['x']}"


def test_nudges_never_snap(server, context):
    """The lockup is centred on the canvas: a snap would pull a 1 px nudge back to the centre."""
    page, deck = _open(server, context, "end")
    canvas = _canvas_rect(deck)
    lock = _box(deck, LOCKUP)
    k = _k(deck, LOCKUP)
    assert abs((lock["left"] + lock["right"]) / 2 - (canvas["x"] + canvas["w"] / 2)) < k, "fixture drift: centred"
    _arm(page, deck, LOCKUP, how="centre")
    page.keyboard.press("ArrowRight")
    [post] = _wait_posts(page, 1)
    assert post == _edit(LOCKUP_ID, None, {"translate": "1px 0px"})
    assert _guides(deck) == []


@pytest.mark.parametrize("ender", ["press", "escape", "edit-off", "builds-on"])
def test_a_pending_nudge_is_posted_at_once_on_a_new_press_escape_and_editing_off(ender, server, context):
    page, deck = _open(server, context, "big-picture")
    _click(page, _at(page, deck, CARD))
    deck.wait_for_function("() => document.querySelectorAll('.tellr-layout-handle').length >= 8")
    page.keyboard.press("ArrowRight")
    t0 = _now(page)
    if ender == "press":
        page.mouse.move(*_at(page, deck, FIRST_CARD))
        page.mouse.down()
    elif ender == "escape":
        page.keyboard.press("Escape")
    elif ender == "edit-off":
        _send(page, "{cmd: 'edit', value: false}")
    else:
        _send(page, "{cmd: 'builds', value: true}")
    [post] = _wait_posts(page, 1)
    assert _times(page)[0] - t0 < 450, f"{ender}: posted at once, not after the 600 ms pause"
    assert post == _edit(CARD_ID, None, {"translate": "1px 0px"})
    if ender == "press":
        page.mouse.up()
    else:
        deck.wait_for_function("() => !document.querySelector('[data-tellr-selected]')")
        assert _handles(deck) == []
    page.wait_for_timeout(800)
    assert len(_layout_posts(page)) == 1, "and only once"


# --- rule 8: snapping ------------------------------------------------------------------------------------------------


def _snap_targets_x(deck, moving: list) -> list:
    """The oracle's x targets for a gesture moving these selectors: the canvas edges and centre, and the edges and
    centres of the other selectables of the topic on screen with a box (not moving, not around one, not inside one)."""
    return deck.evaluate(
        "(moving) => { " + _SELECTABLE_JS + " var m = moving.map(function (s) { return document.querySelector(s); });"
        " var d = document.querySelector('.deck').getBoundingClientRect(), xs = [d.left, (d.left + d.right) / 2, d.right];"
        " var sec = document.querySelectorAll('section.slide[data-slide-id]')[HTMLIT_DECK.getState().topic];"
        " sec.querySelectorAll('*').forEach(function (el) { if (!selectable(el) || !boxed(el)) return;"
        " if (m.some(function (x) { return x.contains(el) || el.contains(x); })) return;"
        " var r = el.getBoundingClientRect(); xs.push(r.left, (r.left + r.right) / 2, r.right); }); return xs; }",
        moving)


def _snap_targets_y(deck, moving: list) -> list:
    return deck.evaluate(
        "(moving) => { " + _SELECTABLE_JS + " var m = moving.map(function (s) { return document.querySelector(s); });"
        " var d = document.querySelector('.deck').getBoundingClientRect(), ys = [d.top, (d.top + d.bottom) / 2, d.bottom];"
        " var sec = document.querySelectorAll('section.slide[data-slide-id]')[HTMLIT_DECK.getState().topic];"
        " sec.querySelectorAll('*').forEach(function (el) { if (!selectable(el) || !boxed(el)) return;"
        " if (m.some(function (x) { return x.contains(el) || el.contains(x); })) return;"
        " var r = el.getBoundingClientRect(); ys.push(r.top, (r.top + r.bottom) / 2, r.bottom); }); return ys; }",
        moving)


def _near(candidates, targets, within) -> list:
    return [(c, t) for c in candidates for t in targets if abs(t - c) <= within]


def _assert_only_snap(deck, selector: str, dx: float, want_x: float, k: float) -> None:
    """Fixture check: after a raw horizontal move by ``dx`` screen px, the only target within 7.5 canvas px of the
    element's left, centre or right is ``want_x``, and no y target is near its top, centre or bottom."""
    b = _box(deck, selector)
    xs = [b["left"] + dx, (b["left"] + b["right"]) / 2 + dx, b["right"] + dx]
    ys = [b["top"], (b["top"] + b["bottom"]) / 2, b["bottom"]]
    near_x = _near(xs, _snap_targets_x(deck, [selector]), 7.5 * k)
    assert near_x and all(abs(t - want_x) < 0.5 for _, t in near_x), f"fixture drift: x targets near {near_x}"
    assert _near(ys, _snap_targets_y(deck, [selector]), 7.5 * k) == [], "fixture drift: a y target is near"


def _vertical_guide_at(deck, x: float) -> dict:
    gs = [g for g in _guides(deck) if g["w"] <= 1.5 and abs(g["x"] + g["w"] / 2 - x) <= 1.5]
    assert gs, f"a vertical guide at x={x:.1f}: {_guides(deck)}"
    g = gs[0]
    assert g["tag"] == "DIV" and g["inBody"] and not g["inSection"], g
    assert PINK in (g["bg"],) + tuple(g["border"]), f"the guide is #ec4899: {g}"
    assert abs(g["w"] - 1) <= 0.5, f"1 screen px: {g}"
    return g


# An offset past rule 3's 4 screen px click threshold that still ends inside rule 8's 6 canvas px snap range.
ALT_DX = 5


def test_a_move_snaps_its_centre_to_the_canvas_centre_with_a_pink_guide_and_alt_turns_it_off(server, context):
    page, deck = _open(server, context, "end")
    canvas = _canvas_rect(deck)
    k = _k(deck, LOCKUP)
    centre = canvas["x"] + canvas["w"] / 2
    lock0 = _box(deck, LOCKUP)
    dx = 5
    _assert_only_snap(deck, LOCKUP, dx, centre, k)
    start = _text_point(page, deck, LOCKUP)
    _drag(page, start, (dx, 0), release=False)
    _vertical_guide_at(deck, centre)
    page.mouse.up()
    _round_trip(page)
    assert _guides(deck) == [], "the guides go on release"
    _settle(deck)
    lock = _box(deck, LOCKUP)
    assert abs((lock["left"] + lock["right"]) / 2 - centre) <= k + 0.01, "snapped back onto the canvas centre"
    # Alt: the same drag lands where the pointer put it, with no guide
    _drag(page, start, (dx, 0), keys=("Alt",), release=False)
    assert _guides(deck) == [], "no guide while Alt is held"
    _with_keys(page, ("Alt",), page.mouse.up)
    _round_trip(page)
    _settle(deck)
    lock = _box(deck, LOCKUP)
    moved = (lock["left"] + lock["right"]) / 2 - (lock0["left"] + lock0["right"]) / 2
    assert abs(moved - dx) <= 1.5, f"Alt: no snap ({moved:.2f} px)"


def test_a_move_snaps_an_edge_to_another_element_s_edge_with_a_guide_and_alt_turns_it_off(server, context):
    page, deck = _open(server, context, "end")
    k = _k(deck, LOCKUP)
    legal, lock0 = _box(deck, LEGAL), _box(deck, LOCKUP)
    dx = round(legal["right"] + 3 * k - lock0["left"])
    assert dx < -20, f"fixture drift: {dx}"
    _assert_only_snap(deck, LOCKUP, dx, legal["right"], k)
    start = _text_point(page, deck, LOCKUP)
    _drag(page, start, (dx, 0), release=False)
    _vertical_guide_at(deck, legal["right"])
    page.mouse.up()
    _round_trip(page)
    [post] = _layout_posts(page)
    assert post["id"] == LOCKUP_ID
    _settle(deck)
    assert abs(_box(deck, LOCKUP)["left"] - legal["right"]) <= k + 0.01, "the lockup's left edge meets the legal's right"
    assert _guides(deck) == []
    # From there, a move of ALT_DX screen px (past rule 3's 4 px, so a gesture, not a click) ends inside 6 canvas px of
    # the legal's right edge: without Alt it snaps back onto it, with Alt it lands ALT_DX px off, as dragged
    assert 4 < ALT_DX and ALT_DX / k < 5.5, f"fixture drift: {ALT_DX} screen px is {ALT_DX / k:.2f} canvas px"
    _assert_only_snap(deck, LOCKUP, ALT_DX, legal["right"], k)
    _drag(page, _text_point(page, deck, LOCKUP), (ALT_DX, 0))
    _round_trip(page)
    _settle(deck)
    assert abs(_box(deck, LOCKUP)["left"] - legal["right"]) <= k + 0.01, "without Alt the same move snaps back"
    _drag(page, _text_point(page, deck, LOCKUP), (ALT_DX, 0), keys=("Alt",))
    _round_trip(page)
    _settle(deck)
    assert abs(_box(deck, LOCKUP)["left"] - legal["right"] - ALT_DX) <= 1.5, "Alt: no snap"


def test_a_move_snaps_to_the_canvas_edge(server, context):
    page, deck = _open(server, context, "end")
    canvas = _canvas_rect(deck)
    _arm(page, deck, LEGAL, how="text")
    k = _k(deck, LEGAL)
    legal = _box(deck, LEGAL)
    dx = round(canvas["x"] + 3 * k - legal["left"])
    _assert_only_snap(deck, LEGAL, dx, canvas["x"], k)
    _drag(page, _text_point(page, deck, LEGAL), (dx, 0), release=False)
    _vertical_guide_at(deck, canvas["x"])
    page.mouse.up()
    _round_trip(page)
    _settle(deck)
    assert abs(_box(deck, LEGAL)["left"] - canvas["x"]) <= k + 0.01
    assert _editable(deck) == 0, "a drag from text types nothing"


def test_a_resize_snaps_only_its_moving_edge(server, context):
    """The lockup's west handle, dragged to 3 canvas px right of the legal line's right edge, snaps that edge onto it;
    its east edge is held."""
    page, deck = _open(server, context, "end")
    _arm(page, deck, LOCKUP, how="centre")
    k = _k(deck, LOCKUP)
    legal, lock = _box(deck, LEGAL), _box(deck, LOCKUP)
    dx = round(legal["right"] + 3 * k - lock["left"])
    assert dx < -20, f"fixture drift: {dx}"
    near = _near([lock["left"] + dx], _snap_targets_x(deck, [LOCKUP]), 7.5 * k)
    assert near and all(abs(t - legal["right"]) < 0.5 for _, t in near), f"fixture drift: {near}"
    pt = _handle_point(page, deck, "w")
    page.mouse.move(*pt)
    page.mouse.down()
    page.mouse.move(pt[0] + dx, pt[1], steps=8)
    _vertical_guide_at(deck, legal["right"])
    page.mouse.up()
    _round_trip(page)
    assert _guides(deck) == []
    _settle(deck)
    now = _box(deck, LOCKUP)
    assert abs(now["left"] - legal["right"]) <= k + 0.01, "the moving edge snapped to the legal line's right edge"
    assert abs(now["right"] - lock["right"]) <= k + 0.01, "the held edge did not move"
    # From there, the west handle dragged ALT_DX screen px right (past rule 3's 4 px) ends inside 6 canvas px of the
    # legal's right edge: without Alt it snaps back onto it, with Alt it lands where dragged
    assert 4 < ALT_DX and ALT_DX / k < 5.5, f"fixture drift: {ALT_DX} screen px is {ALT_DX / k:.2f} canvas px"
    near = _near([now["left"] + ALT_DX], _snap_targets_x(deck, [LOCKUP]), 7.5 * k)
    assert near and all(abs(t - legal["right"]) < 0.5 for _, t in near), f"fixture drift: {near}"
    _drag(page, _handle_point(page, deck, "w"), (ALT_DX, 0))
    _round_trip(page)
    _settle(deck)
    assert abs(_box(deck, LOCKUP)["left"] - legal["right"]) <= k + 0.01, "without Alt the same resize snaps back"
    _drag(page, _handle_point(page, deck, "w"), (ALT_DX, 0), keys=("Alt",))
    _round_trip(page)
    _settle(deck)
    assert abs(_box(deck, LOCKUP)["left"] - (legal["right"] + ALT_DX)) <= 1.5, "Alt: no snap"


def test_a_move_never_snaps_to_its_own_ancestors(server, context):
    """The row's card, step and hero all start at one left edge; a move that brings the row 3 canvas px from it stays
    where it was dragged (only a non-related element could pull it)."""
    page, deck = _open(server, context, "intro")
    k = _k(deck, ROW)
    goal, row = _box(deck, GOAL), _box(deck, ROW)
    dx = round(goal["left"] + 3 * k - row["left"])
    xs = [row["left"] + dx, (row["left"] + row["right"]) / 2 + dx, row["right"] + dx]
    assert _near(xs, _snap_targets_x(deck, [ROW]), 7.5 * k) == [], "fixture drift: a non-ancestor target is near"
    _drag(page, _own_point(page, deck, ROW), (dx, 0), release=False)
    assert not [g for g in _guides(deck) if g["w"] <= 1.5 and abs(g["x"] - goal["left"]) <= 1.5], \
        "no guide at the card's own edge"
    page.mouse.up()
    _round_trip(page)
    _settle(deck)
    assert abs(_box(deck, ROW)["left"] - (row["left"] + dx)) <= 1.5, "no snap to the row's own card"


# --- rule 9: Escape ---------------------------------------------------------------------------------------------


def test_escape_during_a_multi_move_puts_every_element_back_and_posts_nothing(server, context):
    page, deck = _open(server, context, "big-picture")
    at = _where(deck)
    page.evaluate("(id) => window.__cmd({cmd: 'layout', id: id, styles: {translate: '20px 10px'}})", FIRST_CARD_ID)
    deck.wait_for_function("(s) => document.querySelector(s).style.translate !== ''", arg=FIRST_CARD)
    _settle(deck)
    _click(page, _at(page, deck, FIRST_CARD), ("Shift",))
    _click(page, _at(page, deck, STAKES), ("Shift",))
    before = {s: _inline(deck, s) for s in (FIRST_CARD, STAKES)}
    assert _selected(deck) == sorted([FIRST_CARD_ID, STAKES_ID])
    _drag(page, _at(page, deck, STAKES), (0, 120), release=False)
    moved = {s: _inline(deck, s)["translate"] for s in (FIRST_CARD, STAKES)}
    assert all(moved[s] != before[s]["translate"] for s in moved), f"the drag moved them both: {moved}"
    page.keyboard.press("Escape")
    assert {s: _inline(deck, s) for s in (FIRST_CARD, STAKES)} == before, "back exactly as at the press"
    page.mouse.up()
    _round_trip(page)
    assert _layout_posts(page) == [] and _guides(deck) == [] and _where(deck) == at


def test_escape_during_a_resize_puts_the_element_back_and_posts_nothing(server, context):
    page, deck = _open(server, context, "intro")
    _arm(page, deck, ROW)
    before = _inline(deck, ROW)
    pt = _handle_point(page, deck, "nw")
    _drag(page, pt, (-20, -15), release=False)
    assert _inline(deck, ROW) != before, "the drag resized it"
    page.keyboard.press("Escape")
    assert _inline(deck, ROW) == before
    page.mouse.up()
    _round_trip(page)
    assert _layout_posts(page) == [] and _guides(deck) == []


def test_escape_with_a_selection_clears_it_and_with_none_is_left_to_html_it(server, context):
    page, deck = _open(server, context, "big-picture")
    at = _where(deck)
    _click(page, _at(page, deck, FIRST_CARD), ("Shift",))
    _click(page, _at(page, deck, STAKES), ("Shift",))
    assert _selected(deck) == sorted([FIRST_CARD_ID, STAKES_ID])
    page.keyboard.press("Escape")
    deck.wait_for_function("() => !document.querySelector('[data-tellr-selected]')")
    assert _handles(deck) == [] and _where(deck) == at
    # disarmed: an arrow pages again
    page.keyboard.press("ArrowRight")
    deck.wait_for_function("(n) => HTMLIT_DECK.getState().topic === n", arg=at[0] + 1)
    _goto(page, deck, "big-picture")
    _settle(deck)
    # with nothing selected, Escape reaches html-it, which closes the notes it shows
    _send(page, "{cmd: 'notes'}")
    deck.wait_for_function("() => document.body.classList.contains('show-notes')")
    page.keyboard.press("Escape")
    deck.wait_for_function("() => !document.body.classList.contains('show-notes')")


# --- rules 10 and 11: never paging, and what clears -------------------------------------------------------------


def test_a_drag_a_click_on_a_selectable_a_gesture_s_click_and_a_nudge_never_page(server, context):
    page, deck = _open(server, context, "intro")
    at = _where(deck)
    _click(page, _own_point(page, deck, ROW))
    _click(page, _own_point(page, deck, GOAL))
    _drag(page, _own_point(page, deck, ROW), (12, 0), keys=("Alt",))
    _drag(page, _own_point(page, deck, DECIDE), (-12, 6))
    _click(page, _own_point(page, deck, ROW3))
    _nudges(page, "ArrowRight", "ArrowDown", "ArrowLeft", "ArrowUp", "Shift+ArrowRight")
    _wait_posts(page, 3)
    _round_trip(page)
    assert _where(deck) == at


@pytest.mark.parametrize("clearer", ["edit-off", "builds-on", "topic"])
def test_edit_off_builds_on_and_a_topic_change_clear_the_selection_handles_and_guides(clearer, server, context):
    page, deck = _open(server, context, "end")
    _arm(page, deck, LOCKUP, how="centre")
    assert _selected(deck) == [LOCKUP_ID] and _handles(deck)
    if clearer == "topic":
        _goto(page, deck, "close")
    else:
        # mid-drag, with a guide on show: the drag goes back and nothing is posted
        canvas = _canvas_rect(deck)
        _drag(page, _text_point(page, deck, LOCKUP), (5, 0), release=False)
        _vertical_guide_at(deck, canvas["x"] + canvas["w"] / 2)
        _send(page, "{cmd: 'edit', value: false}" if clearer == "edit-off" else "{cmd: 'builds', value: true}")
        deck.wait_for_function("() => !document.documentElement.classList.contains('tellr-layout-on')")
    deck.wait_for_function("() => !document.querySelector('[data-tellr-selected]')")
    assert _clear_handles_and_guides(deck)
    if clearer != "topic":
        page.mouse.up()
    _round_trip(page)
    assert _layout_posts(page) == []
    assert _inline(deck, LOCKUP)["translate"] == "", "a drag cut short goes back"
    assert _clear_handles_and_guides(deck)


# --- rule 13: boot apply and the layout command use the selectable rule -----------------------------------------------

BOOT_LAYOUT = {
    ROW_ID: {"translate": "12px -6px", "width": "240px"},     # a row nested in a card
    HERO_ID: {"translate": "10px 10px"},                      # no background or border: selectable all the same
    EYEBROW_ID: {"translate": "-8px 4px"},
    CHART_ID: {"width": "200px"},                              # an svg itself
    # not selectable: skipped in every context
    CARD_VALUE_ID: {"translate": "5px 5px"},                  # a span
    CHART_DOT_ID: {"translate": "5px 5px"},                   # inside an svg
    "big-picture/0.1.0": {"translate": "5px 5px"},            # the headline's accent span
    "big-picture/2.0": {"translate": "5px 5px"},              # inside the caption bar
    "big-picture/3.0": {"translate": "5px 5px"},              # inside the notes
    "big-picture/4": {"translate": "5px 5px"},                # the page number, a span
    DOCS_LINK_ID: {"translate": "5px 5px"},                   # a link
}
BOOT_APPLIED = {ROW: {"translate": "12px -6px", "width": "240px", "height": ""},
                HERO: {"translate": "10px 10px", "width": "", "height": ""},
                EYEBROW: {"translate": "-8px 4px", "width": "", "height": ""},
                CHART: {"translate": "", "width": "200px", "height": ""}}
BOOT_SKIPPED = (CARD_VALUE, CHART_DOT, BP + " h1 .g", BP + " .captionbar .caption", BP + " .notes h2", BP + " .pnum",
                DOCS_LINK, ROW2, GOAL, CARD)


def _boot_story() -> dict:
    story = copy.deepcopy(STORY)
    story.setdefault("deck", {})["layout"] = copy.deepcopy(BOOT_LAYOUT)
    return story


def _assert_boot_applied(target) -> None:
    target.wait_for_function("(s) => document.querySelector(s).style.width === '240px'", arg=ROW)
    for selector, want in BOOT_APPLIED.items():
        got = _inline(target, selector)
        want = {p: (_as_set(target, p, v) if v else "") for p, v in want.items()}
        assert got == want, f"{selector}: {got}"
    for selector in BOOT_SKIPPED:
        assert _inline(target, selector) == {"translate": "", "width": "", "height": ""}, selector
    assert target.evaluate("document.querySelectorAll('[data-tellr-selected], .tellr-layout-handle,"
                           " .tellr-layout-guide').length") == 0, "no editing parts at boot"


def _framed(page, server, session: str, query: str, name: str):
    page.evaluate("([src, name, sandbox]) => { var f = document.createElement('iframe'); f.name = name;"
                  " f.setAttribute('sandbox', sandbox); f.style.cssText = 'width:640px;height:360px;border:0';"
                  " f.src = src; document.body.appendChild(f); }",
                  [f"/api/sessions/{session}/htmlit/deck.html{query}", name, FRAME_SANDBOX])
    deadline = time.monotonic() + 15
    frame = None
    while frame is None or "/deck.html" not in frame.url:
        if time.monotonic() > deadline:
            pytest.fail(f"the {name} frame did not load")
        page.wait_for_timeout(50)
        frame = page.frame(name=name)
    frame.wait_for_function("() => !!window.HTMLIT_DECK")
    return frame


@pytest.mark.parametrize("where", ["frame", "alone", "embed", "presenter-now", "presenter-next", "topic-preview",
                                   "single-file", "export"])
def test_a_stored_layout_on_a_nested_row_shows_at_boot_in_every_context_and_skips_what_is_not_selectable(
        where, server, context, tmp_path):
    session = f"hand-boot-{where}"
    story = _boot_story()
    _store(session, story)
    folder = f"/api/sessions/{session}/htmlit/"
    if where == "frame":
        page, target = _host(server, context, f"?session={session}")
    elif where == "embed":
        page, target = _host(server, context, f"?session={session}&embed=1", answered=False)
        assert target.evaluate("document.documentElement.classList.contains('embed')")
    elif where in ("presenter-now", "presenter-next"):
        # the presenter's two previews load the deck with ?embed=1&live=1 and ?embed=1 (template-present-notes.html)
        page, _ = _host(server, context, f"?session={session}")
        query = "?embed=1&live=1" if where == "presenter-now" else "?embed=1"
        target = _framed(page, server, session, query, f"mk-{where}")
        assert target.evaluate("document.documentElement.classList.contains('embed')")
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


@pytest.mark.parametrize("where", ["alone", "embed", "single-file"])
def test_outside_tellr_s_frame_a_click_selects_nothing(where, server, context, tmp_path):
    """Rule 2: no selection attribute, outline or handle in a deck alone, a preview or the single file."""
    if where == "embed":
        page, target = _host(server, context, "?embed=1", answered=False)
        page.evaluate("window.__cmd({cmd: 'state'})")
        page.evaluate("window.__cmd({cmd: 'edit', value: true})")
        fx, fy = _frame_xy(page)
    else:
        target = context.new_page()
        target.set_viewport_size({"width": 1360, "height": 765})
        if where == "alone":
            target.goto(server + f"/api/sessions/{SESSION}/htmlit/deck.html?v=1&builds=off",
                        wait_until="domcontentloaded")
        else:
            htmlit_deck.clear_build_cache()
            try:
                body = htmlit_deck.render(STORY, htmlit_deck.SINGLE_FILE_NAME)
            finally:
                htmlit_deck.clear_build_cache()
            path = tmp_path / "Readmissions.html"
            path.write_text(body, encoding="utf-8")
            target.goto(path.resolve().as_uri() + "?builds=off")
        target.wait_for_function("() => !!window.HTMLIT_DECK")
        target.evaluate("() => { window.postMessage({type: 'htmlit:host-cmd', cmd: 'state'}, '*');"
                        " window.postMessage({type: 'htmlit:host-cmd', cmd: 'edit', value: true}, '*'); }")
        page, fx, fy = target, 0, 0
    target.wait_for_function("() => !!window.HTMLIT_DECK")
    target.evaluate("() => HTMLIT_DECK.setState({slideId: 'intro'})")
    target.wait_for_function("() => HTMLIT_DECK.getState().slideId === 'intro'")
    _settle(target)
    found = target.evaluate(
        "(s) => { var el = document.querySelector(s), r = el.getBoundingClientRect();"
        " for (var y = Math.ceil(r.top) + 2; y < r.bottom - 1; y += 2) for (var x = Math.ceil(r.left) + 3;"
        " x < r.right - 2; x += 3) { if (document.elementFromPoint(x, y) === el) return [x, y]; } return null; }", ROW)
    if where == "embed":
        # html-it's embed mode sets pointer-events: none on the body, so nothing is under any point: press the row's
        # centre anyway (whatever receives it, nothing may be selected)
        assert found is None, "fixture drift: an embed deck takes pointer input"
        found = target.evaluate("(s) => { var r = document.querySelector(s).getBoundingClientRect();"
                                " return [(r.left + r.right) / 2, (r.top + r.bottom) / 2]; }", ROW)
    assert found
    page.mouse.move(round(fx + found[0]), round(fy + found[1]))
    page.wait_for_timeout(150)
    assert not _outlined(target, ROW), "no hover outline"
    page.mouse.click(round(fx + found[0]), round(fy + found[1]))
    page.wait_for_timeout(300)
    assert target.evaluate("document.querySelectorAll('[data-tellr-selected], .tellr-layout-handle,"
                           " .tellr-layout-guide').length") == 0
    assert not _outlined(target, ROW)


def test_the_layout_command_sets_a_nested_row_and_skips_what_is_not_selectable(server, context):
    page, deck = _open(server, context, "intro", edit=False)
    page.evaluate("(id) => window.__cmd({cmd: 'layout', id: id, styles: {translate: '7px 3px', height: '80px'}})",
                  ROW_ID)
    deck.wait_for_function("(s) => document.querySelector(s).style.height === '80px'", arg=ROW)
    assert _inline(deck, ROW) == {"translate": _as_set(deck, "translate", "7px 3px"), "width": "", "height": "80px"}
    page.evaluate("(id) => window.__cmd({cmd: 'layout', id: id, styles: {translate: '-4px 0px'}})", HERO_ID)
    deck.wait_for_function("(s) => document.querySelector(s).style.translate !== ''", arg=HERO)
    for eid in (CARD_VALUE_ID, CHART_DOT_ID, ROW_TEXT_ID, DOCS_LINK_ID, "big-picture/3.0", "big-picture/4"):
        page.evaluate("(id) => window.__cmd({cmd: 'layout', id: id, styles: {translate: '5px 5px'}})", eid)
    _round_trip(page)
    for selector in (CARD_VALUE, CHART_DOT, ROW_TEXT, DOCS_LINK, BP + " .notes h2", BP + " .pnum"):
        assert _inline(deck, selector)["translate"] == "", selector
    assert _layout_posts(page) == [], "a host command posts no edit"
    # the next drag of the row reports the command's styles as its before
    _edit_on(page, deck)
    k = _k(deck, ROW)
    _drag(page, _own_point(page, deck, ROW), (20, 0), keys=("Alt",))
    _round_trip(page)
    [post] = _layout_posts(page)
    assert post["id"] == ROW_ID and post["before"] == {"translate": "7px 3px", "height": "80px"}, post
    assert abs(_translate_of(post["styles"])[0] - (7 + _jsround(20 / k))) <= 1 and post["styles"]["height"] == "80px"
