"""Add text box and Add box on html-it slides, and typing inside added elements (Task 16c), in a real browser:
box_layout.py's and text_edit.py's kit patches, grown.

What is pinned (task-16c-constraints.md "Deck side", rules 5 to 11, and rule 15; the brief's Task 16c rules 1 to 3,
approved by Morgan on 2026-12-11). Gestures are real, trusted mouse and keyboard input through Playwright; the deck
bar's two buttons are the host's ``{cmd:'hand', op:'add-text'|'add-box'}`` command, which is what Tellr's frame posts
(the frame half is in HtmlitDeckFrame.addElements.test.tsx). Everything is measured from the rendered page.

* Rule 6: an Add appends a ``<div data-tellr-added="<topic>/h<n>">`` as the LAST child of the section on screen, the
  next free ``h<n>`` of that topic over every added element (copies included), placed absolutely and centred on the
  section by its own layout size (``left = Math.round((W - w) / 2)``, ``top = Math.round((H - h) / 2)``, 400 x 64 for a
  text box, 320 x 200 for a box), pushing nothing aside; a text box holds the text node ``Text``, a box nothing; the
  selection becomes it, armed (handles, an arrow nudges it); ``htmlit:selection`` is posted; an Add never types.
* Rule 5: a box takes ``icard`` when a deck ``<style>`` names ``.icard``, else #406's ``deckLook`` card class, else no
  class and the fallback look (white fill, a 1 px solid line of ``deckLook``'s line colour), stored at Add; a text box
  takes #406's text class (none in html-it 0.5.3) and so inherits the slide's text font and ink. Both get derived
  ``box-sizing: border-box; margin: 0px``.
* Rules 10 and 11: ``add-text`` / ``add-box`` act only with Edit on, builds off and no typing, with or without a
  selection, and are ignored on a topic whose 999 ids are used; an Add posts ONE ``htmlit:hand-edit`` with its layout
  (``before: null``) and its entry (``{kind:'text', text:'Text'}`` / ``{kind:'box', text:''}``).
* Rule 8: a text box or box root is selectable by its added id (nothing inside it is); Duplicate makes an entry of the
  same kind and text placed as 16b places a copy; Delete removes its element, ``added`` and ``layout`` entries.
* Rule 9: typing inside a text box, a box (even empty) and a copy part whose path is a key of its ``texts``: Task 8's
  plain-text editing, ``data-tellr-text`` marks that are never a built path id, one ``htmlit:hand-edit`` per changed
  commit with ``before`` and ``entry`` and NO ``htmlit:text-edit``; Escape and an unchanged commit post nothing; an
  emptied text box or box stays as ``""``; an emptied copy part puts its text back and posts nothing; the deck keeps
  its entries in step with commits and put-backs.
* Rule 7: a stored text box, box and typed copy are built at boot in every context (Tellr's frame, the deck alone,
  ``?embed=1``, the presenter's two previews, a topic preview, the single file on ``file://``, the export capture), and
  an entry for a missing topic is skipped; built path ids never move.

GAP RULINGS (test author, flagged in the report):
  - Rule 6's literal values ("on the 1360 x 765 canvas that is text box left 480px; top 351px ...") assume the section
    is 1360 x 765. In this deck the section's own layout size is 1358 x 763 (probe, recorded in the report), so the
    rule's formula, which binds, gives 479 / 350 (text box) and 519 / 282 (box). The tests compute the formula from the
    section's measured ``offsetWidth`` / ``offsetHeight`` and assert the measured size as a fixture fact.
  - A text box with no class has no ``class`` attribute or an empty one (either is "no class").
  - The ``data-tellr-text`` value on an added part is pinned only as "not a built path id": not of Task 8's path-id
    shape (``<topic>/<digits.digits>``).
  - Whether the hand-edit of a typed commit is posted before or after ``htmlit:typing {on:false}`` is not pinned; that
    ``htmlit:typing {on:true}`` comes first is.
  - Rule 5's fallback branches are reached by serving the built deck with its CSS selectors renamed inside the test
    (``context.route`` on ``deck.html``): ``.icard`` alone for the card-class branch, ``.icard``, ``.change-card`` and
    ``.compare-card`` for the no-class branch. No fixture lacks them. The line colour is computed in the test with
    #406's ``deckLook`` rule; on this deck no top-10 swatch has a luminance in (0.8, 1), so it is ``#e5e7eb``.
  - Where an added element sits at boot with no layout entry is not pinned (every stored entry here has one).
  - Duplicate of a text box or box is placed within 1 canvas px of 16 right and 16 down (16b's measured placement).

Same rules as test_htmlit_hand_layout_browser.py, whose host page, server and helpers this file uses: the module skips
unless ``SHARED_BROWSER_CDP`` (attach to the shared headless browser, one new context per test, closed after it) or
``CI`` is set; every CSP violation and page error in a test's context fails that test.

SABOTAGE (for the reviewer):
  - left/top from a 1360 x 765 constant                     -> the placement tests RED (479/350, 519/282).
  - an Add inserted first, or inside a card                 -> the last-child and ids-stay-put tests RED.
  - the box's class from computed style, or never icard     -> the look tests RED.
  - numbering per kind                                      -> the shared-numbering test RED.
  - the Add left unarmed, or typing at Add                  -> the armed and never-types checks RED.
  - an empty box not typeable                               -> the empty-box typing test RED.
  - a typed commit posted as htmlit:text-edit               -> every typing test RED.
  - an emptied text box removed or put back to Text         -> the empty-rules test RED.
  - boot built only in Tellr's frame                         -> the boot context table RED.
"""
from __future__ import annotations

import copy
import os
import re

import pytest

from src.services import htmlit_deck
from tests.unit.test_htmlit_box_layout_browser import (
    STORY,
    _as_set,
    _goto,
    _host,
    _jsround,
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
    GOAL,
    ROW,
    ROW2,
    ROW2_ID,
    ROW3,
    ROW3_ID,
    ROW_ID,
    ROW_TEXT,
    ROW_TEXT_ID,
    _assert_handles_on,
    _box,
    _click,
    _drag,
    _edit,
    _edit_off,
    _editable,
    _framed,
    _handles,
    _k,
    _layout_posts,
    _open,
    _own_point,
    _page_pt,
    _text_point,
    _typing,
)
from tests.unit.test_htmlit_selection_bar_browser import (
    GOAL_ROW2_PATH,
    HAND_EDIT,
    HIDDEN_BOOT_COPY,
    HIDDEN_BOOT_LAYOUT,
    RED,
    ROW3_TEXT,
    ROW3_TEXT_ID,
    _computed,
    _copy_sel,
    _duplicate,
    _hand,
    _hand_edits,
    _one_hand_edit,
    _sel_ids,
    _selections,
    _wait_type,
)

CDP = os.environ.get("SHARED_BROWSER_CDP")
pytestmark = [
    pytest.mark.network,
    pytest.mark.skipif(
        not (CDP or os.environ.get("CI")),
        reason="browser checks run only on the shared browser (SHARED_BROWSER_CDP) or in CI",
    ),
]

TEXT_EDIT = "htmlit:text-edit"
TEXT_SIZE, BOX_SIZE = (400, 64), (320, 200)
NEW_TEXT = {"kind": "text", "text": "Text"}
NEW_BOX = {"kind": "box", "text": ""}
FALLBACK_LINE = "#e5e7eb"
_PATH_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,79}/\d{1,3}(?:\.\d{1,3}){0,15}$")


def _sec(topic: str) -> str:
    return f'section[data-slide-id="{topic}"]'


# --- helpers ---------------------------------------------------------------------------------------------------------


def _section_size(deck, topic: str) -> tuple:
    return tuple(deck.evaluate("(s) => { var e = document.querySelector(s); return [e.offsetWidth, e.offsetHeight]; }",
                               _sec(topic)))


def _place(deck, topic: str, size: tuple) -> dict:
    """Rule 6's layout entry: centred on the section by its own layout size, whole px."""
    big_w, big_h = _section_size(deck, topic)
    w, h = size
    return {"position": "absolute", "left": f"{_jsround((big_w - w) / 2)}px", "top": f"{_jsround((big_h - h) / 2)}px",
            "width": f"{w}px", "height": f"{h}px"}


def _add(page, kind: str) -> None:
    _hand(page, "add-text" if kind == "text" else "add-box")


def _nth_hand_edit(page, n: int) -> dict:
    posts = _wait_type(page, HAND_EDIT, n)
    post = posts[n - 1]
    assert post["type"] == HAND_EDIT and post["version"] == 1, post
    assert set(post) == {"type", "version", "layout", "added", "deleted"}, post
    return post


def _add_post(added_id: str, styles: dict, entry: dict) -> dict:
    return {"type": HAND_EDIT, "version": 1, "layout": [{"id": added_id, "before": None, "styles": styles}],
            "added": [{"id": added_id, "before": None, "entry": entry}], "deleted": []}


def _typed_post(added_id: str, before: dict, entry: dict) -> dict:
    return {"type": HAND_EDIT, "version": 1, "layout": [], "added": [{"id": added_id, "before": before, "entry": entry}],
            "deleted": []}


def _facts(target, added_id: str) -> dict:
    """The added element as built: tag, class, where it sits, its text and child nodes, its inline layout."""
    return target.evaluate(
        "(s) => { var el = document.querySelector(s); if (!el) return null; var sec = el.closest('section.slide');"
        " var st = el.style, o = {}; ['position', 'left', 'top', 'width', 'height', 'box-sizing', 'margin']"
        ".forEach(function (p) { o[p] = st.getPropertyValue(p); });"
        " return {n: document.querySelectorAll(s).length, tag: el.localName, cls: el.getAttribute('class') || '',"
        " parentIsSection: !!sec && el.parentElement === sec, last: !!el.parentElement && el.parentElement.lastElementChild === el,"
        " text: el.textContent, kids: el.children.length, nodes: Array.prototype.map.call(el.childNodes, function (c) {"
        " return c.nodeType; }), editable: el.isContentEditable, inline: o}; }", _copy_sel(added_id))


def _centre_offset(deck, added_id: str, topic: str) -> dict:
    """The element's rendered size and its centre's offset from the section's centre, in canvas px."""
    return deck.evaluate(
        "([s, t]) => { var el = document.querySelector(s), sec = document.querySelector(t);"
        " var b = el.getBoundingClientRect(), r = sec.getBoundingClientRect(), k = b.width / el.offsetWidth;"
        " return {w: b.width / k, h: b.height / k, dx: ((b.left + b.right) / 2 - (r.left + r.right) / 2) / k,"
        " dy: ((b.top + b.bottom) / 2 - (r.top + r.bottom) / 2) / k}; }", [_copy_sel(added_id), _sec(topic)])


def _mark(deck, selector: str) -> dict:
    return deck.evaluate("(s) => { var el = document.querySelector(s); return {box: el.hasAttribute('data-tellr-box'),"
                         " text: el.getAttribute('data-tellr-text')}; }", selector)


def _assert_typeable_mark(deck, selector: str) -> None:
    m = _mark(deck, selector)
    assert m["text"] is not None, f"rule 9: {selector} carries text_edit.py's data-tellr-text mark"
    assert not _PATH_ID.fullmatch(m["text"]), f"rule 9: the mark is never a built path id: {m['text']!r}"


def _hit_point(page, deck, selector: str) -> tuple:
    """A page point the pointer hits on the element (it or its text): its centre when that is on top, else the first
    point of a scan of its box that is."""
    found = deck.evaluate(
        "(s) => { var el = document.querySelector(s), r = el.getBoundingClientRect();"
        " function on(x, y) { var e = document.elementFromPoint(x, y); return !!e && el.contains(e); }"
        " var cx = r.left + r.width / 2, cy = r.top + r.height / 2; if (on(cx, cy)) return [cx, cy];"
        " for (var y = Math.ceil(r.top) + 3; y < r.bottom - 2; y += 3) for (var x = Math.ceil(r.left) + 3;"
        " x < r.right - 2; x += 3) { if (on(x, y)) return [x, y]; } return null; }", selector)
    assert found, f"fixture drift: nothing of {selector} is under the pointer anywhere"
    return _page_pt(page, *found)


def _start_typing(page, deck, selector: str) -> None:
    _click(page, _hit_point(page, deck, selector))
    deck.wait_for_function("(s) => document.querySelector(s).isContentEditable", arg=selector)


def _clear_typing(page, deck, selector: str) -> None:
    """Select everything in the element being typed and delete it with a trusted Backspace."""
    deck.evaluate("(s) => { var el = document.querySelector(s), r = document.createRange(); r.selectNodeContents(el);"
                  " var sel = getSelection(); sel.removeAllRanges(); sel.addRange(r); }", selector)
    page.keyboard.press("Backspace")


def _typing_off(page, n: int) -> None:
    page.wait_for_function("(n) => window.__log.filter(function (m) { return m.type === 'htmlit:typing'"
                           " && m.on === false; }).length >= n", arg=n)


def _text_edits(page) -> list:
    return _posted(page, TEXT_EDIT)


def _added_ids(deck) -> list:
    return deck.evaluate("() => Array.prototype.map.call(document.querySelectorAll('[data-tellr-added]'),"
                         " function (e) { return e.getAttribute('data-tellr-added'); })")


def _rects(deck, selectors) -> dict:
    return {s: _box(deck, s) for s in selectors}


def _same_rects(a: dict, b: dict, tol: float = 0.01) -> bool:
    return all(abs(a[s][k] - b[s][k]) <= tol for s in a for k in ("left", "top", "w", "h"))


# --- fixture facts ----------------------------------------------------------------------------------------------


def test_the_section_is_the_positioned_frame_of_an_added_element_and_measures_1358_by_763(server, context):
    """The probe behind the rule-6 gap ruling: a topic's section is absolutely positioned (an absolute child is placed
    from it), and its own layout size is 1358 x 763 canvas px in this deck, so rule 6's formula gives 479 / 350 and
    519 / 282."""
    page, deck = _open(server, context, "intro")
    facts = deck.evaluate("(s) => { var sec = document.querySelector(s), d = document.createElement('div');"
                          " d.style.cssText = 'position:absolute'; sec.appendChild(d); var p = d.offsetParent === sec;"
                          " d.remove(); return {pos: getComputedStyle(sec).position, parent: p, w: sec.offsetWidth,"
                          " h: sec.offsetHeight}; }", _sec("intro"))
    assert facts == {"pos": "absolute", "parent": True, "w": 1358, "h": 763}, facts
    assert _place(deck, "intro", TEXT_SIZE) == {"position": "absolute", "left": "479px", "top": "350px",
                                                "width": "400px", "height": "64px"}
    assert _place(deck, "intro", BOX_SIZE) == {"position": "absolute", "left": "519px", "top": "282px",
                                               "width": "320px", "height": "200px"}


# --- rules 5, 6 and 11: Add text box and Add box -----------------------------------------------------------------


@pytest.mark.parametrize("topic", ["intro", "big-picture"])
def test_add_text_box_appends_a_text_box_centred_on_the_section_selected_and_armed_and_posts_one_hand_edit(
        topic, server, context):
    page, deck = _open(server, context, topic)
    at = _where(deck)
    sec = _sec(topic)
    kids = deck.evaluate("(s) => document.querySelector(s).children.length", sec)
    around = _rects(deck, [f"{sec} > :nth-child({i + 1})" for i in range(kids)])
    styles = _place(deck, topic, TEXT_SIZE)
    added_id = f"{topic}/h1"
    _add(page, "text")
    post = _one_hand_edit(page)
    assert post == _add_post(added_id, styles, NEW_TEXT)
    facts = _facts(deck, added_id)
    assert facts == {"n": 1, "tag": "div", "cls": "", "parentIsSection": True, "last": True, "text": "Text", "kids": 0,
                     "nodes": [3], "editable": False,
                     "inline": {"position": "absolute", "left": styles["left"], "top": styles["top"],
                                "width": "400px", "height": "64px", "box-sizing": "border-box", "margin": "0px"}}, facts
    _settle(deck)
    placed = _centre_offset(deck, added_id, topic)
    assert abs(placed["w"] - 400) <= 0.5 and abs(placed["h"] - 64) <= 0.5, placed
    assert abs(placed["dx"]) <= 1 and abs(placed["dy"]) <= 1, f"centred on the section: {placed}"
    # the deck's body text style: no class in html-it 0.5.3, so the slide's own text font and ink
    look = deck.evaluate("([s, t]) => { var a = getComputedStyle(document.querySelector(s)),"
                         " b = getComputedStyle(document.querySelector(t)); return [a.fontFamily === b.fontFamily,"
                         " a.color === b.color]; }", [_copy_sel(added_id), sec])
    assert look == [True, True], "a text box inherits the slide's text font and ink colour"
    assert _same_rects(_rects(deck, list(around)), around), "an Add pushes nothing aside"
    # selected and armed; an Add never types
    assert _sel_ids(deck) == [added_id]
    _assert_handles_on(deck, _copy_sel(added_id))
    assert _editable(deck) == 0 and _typing(page) == []
    _round_trip(page)
    last = _selections(page)[-1]
    assert (last["count"], last["fill"], last["border"], last["canDuplicate"]) == (1, None, None, True), last
    # an arrow nudges the new element and posts its layout under its added id
    page.keyboard.press("ArrowRight")
    page.wait_for_function("() => window.__log.some(function (m) { return m.type === 'htmlit:layout-edit'; })",
                           timeout=4000)
    assert _layout_posts(page) == [_edit(added_id, styles, {**styles, "translate": "1px 0px"})]
    assert _where(deck) == at, "an Add and a nudge never page the deck"
    assert _posted(page, TEXT_EDIT) == []


def test_add_box_appends_an_empty_icard_box_centred_on_the_section_selected_and_armed(server, context):
    page, deck = _open(server, context, "intro")
    styles = _place(deck, "intro", BOX_SIZE)
    has_icard = deck.evaluate("() => Array.prototype.some.call(document.querySelectorAll('style'), function (s) {"
                              " return /\\.icard(?![\\w-])/.test(s.textContent); })")
    assert has_icard, "fixture drift: html-it 0.5.3's deck names .icard"
    _add(page, "box")
    post = _one_hand_edit(page)
    assert post == _add_post("intro/h1", styles, NEW_BOX), "rule 2: an icard box stores no fallback look"
    facts = _facts(deck, "intro/h1")
    assert facts == {"n": 1, "tag": "div", "cls": "icard", "parentIsSection": True, "last": True, "text": "", "kids": 0,
                     "nodes": [], "editable": False,
                     "inline": {"position": "absolute", "left": "519px", "top": "282px", "width": "320px",
                                "height": "200px", "box-sizing": "border-box", "margin": "0px"}}, facts
    _settle(deck)
    placed = _centre_offset(deck, "intro/h1", "intro")
    assert abs(placed["w"] - 320) <= 0.5 and abs(placed["h"] - 200) <= 0.5, f"a 320 x 200 icard box: {placed}"
    assert abs(placed["dx"]) <= 1 and abs(placed["dy"]) <= 1, placed
    look = _computed(deck, _copy_sel("intro/h1"), "border-top-style", "border-top-width", "background-color")
    assert look["border-top-style"] == "solid" and look["border-top-width"] == "1px", f"the deck's card look: {look}"
    assert _sel_ids(deck) == ["intro/h1"]
    _assert_handles_on(deck, _copy_sel("intro/h1"))
    assert _editable(deck) == 0 and _typing(page) == []
    page.keyboard.press("ArrowDown")
    page.keyboard.press("Shift+ArrowLeft")
    page.wait_for_function("() => window.__log.some(function (m) { return m.type === 'htmlit:layout-edit'; })",
                           timeout=4000)
    assert _layout_posts(page) == [_edit("intro/h1", styles, {**styles, "translate": "-10px 1px"})]


_SELECTOR_JS = r"""
(css) => { var text = css.replace(/\/\*[\s\S]*?\*\//g, '').replace(/@[^;{}]*;/g, ''), pre = [], start = 0;
  for (var i = 0; i < text.length; i++) { var ch = text[i];
    if (ch === '{') { pre.push(text.slice(start, i)); start = i + 1; } else if (ch === '}' || ch === ';') start = i + 1; }
  var classes = []; pre.forEach(function (p) { var re = /\.(-?[_a-zA-Z][_a-zA-Z0-9-]*)/g, m;
    while ((m = re.exec(p))) classes.push(m[1]); });
  return {card: classes.filter(function (c) { return /^(?:[a-z0-9]+-)?card$/.test(c); })[0] || null,
          text: classes.filter(function (c) { return /^(?:[a-z0-9]+-)?(?:body|text)$/.test(c); })[0] || null}; }
"""
_LINE_JS = r"""
(css) => { function parse(v){ v = v.trim(); var hex = /^#([0-9a-f]{3}|[0-9a-f]{4}|[0-9a-f]{6}|[0-9a-f]{8})$/i.exec(v);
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
  function hx(n){ return Math.round(n).toString(16).padStart(2,'0'); }
  function toHex(c){ var ab = Math.round(c.a*255); return '#'+hx(c.r)+hx(c.g)+hx(c.b)+(ab < 255 ? hx(ab) : ''); }
  function lum(h){ var c = parse(h); if(!c) return 0; function lin(v){ var s = v/255;
    return s <= 0.03928 ? s/12.92 : Math.pow((s+0.055)/1.055, 2.4); } return 0.2126*lin(c.r)+0.7152*lin(c.g)+0.0722*lin(c.b); }
  var html = document.querySelector('section.slide.active').outerHTML, counts = new Map(), max = 10;
  ((css + '\n' + html).match(/(?<!&)#[0-9a-f]{3,8}\b|rgba?\([^)]*\)/gi) || []).forEach(function(l){ var c = parse(l);
    if(!c || c.a === 0) return; var h = toHex(c); counts.set(h, (counts.get(h)||0)+1); });
  var ranked = Array.from(counts.entries()).sort(function(x,y){ return y[1]-x[1]; }).map(function(e){ return e[0]; });
  var basics = ['#000000','#ffffff'].filter(function(b){ return ranked.slice(0, max).indexOf(b) < 0; });
  var sw = ranked.filter(function(h){ return basics.indexOf(h) < 0; }).slice(0, max - basics.length).concat(basics);
  return sw.filter(function(h){ var l = lum(h); return l > 0.8 && l < 1; })[0] || '#e5e7eb'; }
"""


def _renamed(classes):
    pattern = re.compile(r"\.(" + "|".join(re.escape(c) for c in classes) + r")(?![\w-])")
    return lambda text: pattern.sub(lambda m: ".mk" + m.group(1).replace("-", "") + "z", text)


def _serve_renamed(context, classes) -> str:
    """Serve deck.html with the deck's CSS selectors for ``classes`` renamed (rule 5's fallback branches); answer the
    served style text, as box_layout.py reads it at boot."""
    rename = _renamed(classes)

    def handler(route):
        response = route.fetch()
        route.fulfill(response=response, body=rename(response.text()))

    context.route(re.compile(r".*/deck\.html(\?.*)?$"), handler)
    html = rename(htmlit_deck.render(STORY, "deck.html"))
    return "\n".join(re.findall(r"<style\b[^>]*>(.*?)</style>", html, re.S))


def test_with_no_icard_rule_a_box_takes_the_deck_s_first_card_class(server, context):
    css = _serve_renamed(context, ["icard"])
    page, deck = _open(server, context, "intro")
    oracle = deck.evaluate(_SELECTOR_JS, css)
    assert oracle == {"card": "change-card", "text": None}, f"fixture drift: {oracle}"
    assert deck.evaluate("() => !Array.prototype.some.call(document.querySelectorAll('style'), function (s) {"
                         " return /\\.icard(?![\\w-])/.test(s.textContent); })"), "the served deck names no .icard"
    styles = _place(deck, "intro", BOX_SIZE)
    _add(page, "box")
    assert _one_hand_edit(page) == _add_post("intro/h1", styles, NEW_BOX), "a card class stores no fallback look"
    assert _facts(deck, "intro/h1")["cls"] == "change-card"


def test_with_no_card_class_a_box_takes_a_white_fill_and_a_1px_line_in_the_deck_s_line_colour_stored_at_add(
        server, context):
    css = _serve_renamed(context, ["icard", "change-card", "compare-card"])
    page, deck = _open(server, context, "intro")
    assert deck.evaluate(_SELECTOR_JS, css) == {"card": None, "text": None}, "fixture drift: a card class is left"
    line = deck.evaluate(_LINE_JS, css)
    assert line == FALLBACK_LINE, f"fixture drift: no top-10 swatch is light, so #406's fallback line: {line}"
    styles = {**_place(deck, "intro", BOX_SIZE), "background-color": "#ffffff", "border-color": line,
              "border-width": "1px", "border-style": "solid"}
    _add(page, "box")
    assert _one_hand_edit(page) == _add_post("intro/h1", styles, NEW_BOX)
    facts = _facts(deck, "intro/h1")
    assert facts["cls"] == "" and facts["text"] == "", facts
    look = _computed(deck, _copy_sel("intro/h1"), "background-color", "border-top-style", "border-top-width",
                     "border-top-color")
    assert look == {"background-color": "rgb(255, 255, 255)", "border-top-style": "solid", "border-top-width": "1px",
                    "border-top-color": "rgb(229, 231, 235)"}, look
    _round_trip(page)
    last = _selections(page)[-1]
    assert (last["count"], last["fill"], last["border"]) == (1, "#ffffff", line), "the bar sees the stored look"
    # a text box on the same deck still takes no class
    page.keyboard.press("Escape")
    _add(page, "text")
    post = _wait_type(page, HAND_EDIT, 2)[1]
    assert post == _add_post("intro/h2", _place(deck, "intro", TEXT_SIZE), NEW_TEXT)
    assert _facts(deck, "intro/h2")["cls"] == ""


# --- rule 10: when an Add acts --------------------------------------------------------------------------------------


@pytest.mark.parametrize("state", ["edit-off", "builds-on", "typing"])
def test_an_add_is_ignored_with_edit_off_builds_on_or_while_typing(state, server, context):
    page, deck = _open(server, context, "intro")
    if state == "edit-off":
        _edit_off(page, deck)
    elif state == "builds-on":
        page.evaluate("window.__cmd({cmd: 'builds', value: true})")
        deck.wait_for_function("() => !document.body.classList.contains('builds-off')")
    else:
        _start_typing(page, deck, ROW_TEXT)
    _add(page, "text")
    _add(page, "box")
    _round_trip(page)
    assert _hand_edits(page) == [] and _layout_posts(page) == []
    assert deck.evaluate("document.querySelectorAll('[data-tellr-added]').length") == 0
    if state == "typing":
        assert deck.evaluate("(s) => document.querySelector(s).isContentEditable", ROW_TEXT), "the typing goes on"


def test_an_add_acts_with_a_selection_and_makes_the_new_element_the_selection(server, context):
    page, deck = _open(server, context, "intro")
    _click(page, _own_point(page, deck, ROW))
    _click(page, _own_point(page, deck, ROW2), ("Shift",))
    assert _sel_ids(deck) == sorted([ROW_ID, ROW2_ID])
    _add(page, "box")
    post = _one_hand_edit(page)
    assert post["added"] == [{"id": "intro/h1", "before": None, "entry": NEW_BOX}]
    assert _sel_ids(deck) == ["intro/h1"], "the selection becomes the new element alone"
    _assert_handles_on(deck, _copy_sel("intro/h1"))


def test_adds_share_one_numbering_with_copies_per_topic_and_take_the_next_free_id(server, context):
    page, deck = _open(server, context, "intro")
    _add(page, "text")                                         # intro/h1
    assert [it["id"] for it in _one_hand_edit(page)["added"]] == ["intro/h1"]
    page.keyboard.press("Escape")
    _click(page, _own_point(page, deck, ROW))
    _hand(page, "duplicate")                                   # a copy: intro/h2
    assert [it["id"] for it in _nth_hand_edit(page, 2)["added"]] == ["intro/h2"]
    _add(page, "box")                                          # intro/h3
    assert [it["id"] for it in _nth_hand_edit(page, 3)["added"]] == ["intro/h3"]
    # delete the text box (intro/h1): a Shift-click arms it without typing; its left edge is clear of the box
    page.keyboard.press("Escape")
    t = _box(deck, _copy_sel("intro/h1"))
    _click(page, _page_pt(page, t["left"] + 6, (t["top"] + t["bottom"]) / 2), ("Shift",))
    assert _sel_ids(deck) == ["intro/h1"]
    _hand(page, "delete")
    gone = _nth_hand_edit(page, 4)
    assert [(it["id"], it["entry"]) for it in gone["added"]] == [("intro/h1", None)]
    _add(page, "text")                                         # the lowest free id again: intro/h1
    assert [it["id"] for it in _nth_hand_edit(page, 5)["added"]] == ["intro/h1"]
    _hand(page, "duplicate")                                   # a copy of the new text box: intro/h4
    sixth = _nth_hand_edit(page, 6)
    assert [(it["id"], it["entry"]) for it in sixth["added"]] == [("intro/h4", NEW_TEXT)]
    assert sorted(_added_ids(deck)) == ["intro/h1", "intro/h2", "intro/h3", "intro/h4"]
    # another topic numbers its own
    _goto(page, deck, "big-picture")
    _settle(deck)
    _add(page, "box")
    assert [it["id"] for it in _nth_hand_edit(page, 7)["added"]] == ["big-picture/h1"]


def test_a_topic_whose_999_ids_are_used_ignores_an_add(server, context):
    session = "add-full-topic"
    story = copy.deepcopy(STORY)
    story.setdefault("deck", {})["added"] = {f"intro/h{n}": {"kind": "text", "text": f"MK-{n}"} for n in range(1, 999)}
    _store(session, story)
    page, deck = _open(server, context, "intro", f"?session={session}")
    assert len(_added_ids(deck)) == 998
    _add(page, "text")
    assert [it["id"] for it in _one_hand_edit(page)["added"]] == ["intro/h999"], "the last free id"
    page.keyboard.press("Escape")
    _add(page, "box")
    _add(page, "text")
    _round_trip(page)
    assert len(_hand_edits(page)) == 1, "with all 999 ids used, an Add is ignored"
    assert len(_added_ids(deck)) == 999


# --- rule 8: duplicate and delete of a text box and a box ----------------------------------------------------------


def _assert_copy_of_added(post: dict, added_id: str, entry: dict, src_styles: dict, size: tuple, more=None) -> None:
    assert post["deleted"] == [] and post["added"] == [{"id": added_id, "before": None, "entry": entry}], post
    [lay] = post["layout"]
    assert lay["id"] == added_id and lay["before"] is None, lay
    styles = lay["styles"]
    assert set(styles) == {"position", "left", "top", "width", "height"} | set(more or {}), styles
    assert styles["position"] == "absolute" and styles["width"] == f"{size[0]}px" and styles["height"] == f"{size[1]}px"
    for edge in ("left", "top"):
        moved = int(styles[edge][:-2]) - int(src_styles[edge][:-2])
        assert abs(moved - 16) <= 1, f"{edge}: {moved} canvas px, not 16: {styles}"
    for p, v in (more or {}).items():
        assert styles[p] == v, (p, styles)


def test_duplicate_of_a_text_box_makes_a_text_box_with_the_same_text_16_px_right_and_down(server, context):
    page, deck = _open(server, context, "intro")
    styles = _place(deck, "intro", TEXT_SIZE)
    _add(page, "text")
    _one_hand_edit(page)
    _start_typing(page, deck, _copy_sel("intro/h1"))
    page.keyboard.press("End")
    page.keyboard.type(" more")
    page.keyboard.press("Enter")
    typed = _nth_hand_edit(page, 2)
    assert typed["added"][0]["entry"] == {"kind": "text", "text": "Text more"}
    _hand(page, "duplicate")   # the selection is the text box (unarmed after typing): the command still acts
    post = _nth_hand_edit(page, 3)
    _assert_copy_of_added(post, "intro/h2", {"kind": "text", "text": "Text more"}, styles, TEXT_SIZE)
    facts = _facts(deck, "intro/h2")
    assert (facts["tag"], facts["cls"], facts["text"], facts["parentIsSection"], facts["last"]) == (
        "div", "", "Text more", True, True), facts
    assert _sel_ids(deck) == ["intro/h2"]
    _assert_handles_on(deck, _copy_sel("intro/h2"))


def test_duplicate_of_a_filled_box_makes_a_box_with_its_fill_and_delete_removes_it(server, context):
    page, deck = _open(server, context, "intro")
    styles = _place(deck, "intro", BOX_SIZE)
    _add(page, "box")
    _one_hand_edit(page)
    _hand(page, "fill", RED)
    _round_trip(page)
    assert _layout_posts(page) == [_edit("intro/h1", styles, {**styles, "background-color": RED})]
    _hand(page, "duplicate")
    post = _nth_hand_edit(page, 2)
    _assert_copy_of_added(post, "intro/h2", NEW_BOX, styles, BOX_SIZE, {"background-color": RED})
    assert _facts(deck, "intro/h2")["cls"] == "icard"
    copy_layout = post["layout"][0]["styles"]
    # Delete (the key, on the armed copy): its element, its added entry and its layout go, in one hand edit
    page.keyboard.press("Delete")
    gone = _nth_hand_edit(page, 3)
    assert gone == {"type": HAND_EDIT, "version": 1, "layout": [{"id": "intro/h2", "before": copy_layout, "styles": None}],
                    "added": [{"id": "intro/h2", "before": NEW_BOX, "entry": None}], "deleted": []}
    assert _added_ids(deck) == ["intro/h1"] and _sel_ids(deck) == []


def test_delete_of_a_text_box_carries_its_current_text_and_removes_it(server, context):
    page, deck = _open(server, context, "intro")
    styles = _place(deck, "intro", TEXT_SIZE)
    around = _rects(deck, [ROW, ROW2, ROW3, GOAL])
    _add(page, "text")
    _one_hand_edit(page)
    _start_typing(page, deck, _copy_sel("intro/h1"))
    page.keyboard.press("End")
    page.keyboard.type(" kept")
    page.keyboard.press("Enter")
    _nth_hand_edit(page, 2)
    _hand(page, "delete")
    gone = _nth_hand_edit(page, 3)
    assert gone == {"type": HAND_EDIT, "version": 1, "layout": [{"id": "intro/h1", "before": styles, "styles": None}],
                    "added": [{"id": "intro/h1", "before": {"kind": "text", "text": "Text kept"}, "entry": None}],
                    "deleted": []}
    assert _added_ids(deck) == [] and _sel_ids(deck) == [] and _handles(deck) == []
    assert _same_rects(_rects(deck, [ROW, ROW2, ROW3, GOAL]), around)


def test_a_text_box_root_is_selectable_by_its_id_movable_and_nothing_inside_an_added_element_is_selectable(
        server, context):
    page, deck = _open(server, context, "intro")
    styles = _place(deck, "intro", TEXT_SIZE)
    _add(page, "text")
    _one_hand_edit(page)
    page.keyboard.press("Escape")
    deck.wait_for_function("() => !document.querySelector('[data-tellr-selected]')")
    assert _mark(deck, _copy_sel("intro/h1"))["box"] is True
    k = _k(deck, _copy_sel("intro/h1"))
    _drag(page, _text_point(page, deck, _copy_sel("intro/h1")), (round(30 * k), 0), keys=("Alt",))
    _round_trip(page)
    [moved] = _layout_posts(page)
    assert moved["id"] == "intro/h1" and moved["before"] == styles, moved
    assert moved["styles"]["translate"] in ("29px 0px", "30px 0px", "31px 0px"), moved
    assert _typing(page) == [], "a drag past 4 px moves, never types"


# --- rule 9: typing inside added elements ----------------------------------------------------------------------------


def test_with_edit_on_text_boxes_and_boxes_even_empty_carry_the_typing_mark_and_with_edit_off_nothing_does(
        server, context):
    page, deck = _open(server, context, "intro")
    _add(page, "text")
    _one_hand_edit(page)
    _add(page, "box")
    _nth_hand_edit(page, 2)
    for added_id in ("intro/h1", "intro/h2"):
        _assert_typeable_mark(deck, _copy_sel(added_id))
        assert _mark(deck, _copy_sel(added_id))["box"] is True
    assert _facts(deck, "intro/h2")["text"] == "", "the box is empty and still typeable (#406's isHandMadeUnit)"
    _edit_off(page, deck)
    assert deck.evaluate("document.querySelectorAll('[data-tellr-text], [data-tellr-box]').length") == 0


def test_a_plain_click_types_in_a_text_box_unarmed_and_enter_posts_one_hand_edit_and_no_text_edit(server, context):
    page, deck = _open(server, context, "intro")
    _add(page, "text")
    _one_hand_edit(page)
    sel = _copy_sel("intro/h1")
    _start_typing(page, deck, sel)
    assert deck.evaluate("(s) => document.querySelector(s).getAttribute('contenteditable')", sel) == "plaintext-only"
    assert _typing(page)[0] == {"type": "htmlit:typing", "version": 1, "on": True}
    assert _sel_ids(deck) == ["intro/h1"] and _handles(deck) == [], "a click on text types and leaves it unarmed"
    page.keyboard.press("End")
    page.keyboard.type(" for Q3")
    page.keyboard.press("Enter")
    post = _nth_hand_edit(page, 2)
    assert post == _typed_post("intro/h1", NEW_TEXT, {"kind": "text", "text": "Text for Q3"})
    _typing_off(page, 1)
    _round_trip(page)
    assert _text_edits(page) == [], "a typed commit inside an added element is never a text edit"
    assert len(_hand_edits(page)) == 2
    facts = _facts(deck, "intro/h1")
    assert facts["text"] == "Text for Q3" and facts["editable"] is False and facts["kids"] == 0, facts
    assert _layout_posts(page) == [], "typing never moves the element"
    # the deck holds the new text: the next commit's before is it
    _start_typing(page, deck, sel)
    page.keyboard.press("End")
    page.keyboard.type("!")
    page.keyboard.press("Enter")
    assert _nth_hand_edit(page, 3) == _typed_post("intro/h1", {"kind": "text", "text": "Text for Q3"},
                                                  {"kind": "text", "text": "Text for Q3!"})


def test_a_click_types_in_an_empty_box_and_the_text_is_collapsed_and_cut_at_2000(server, context):
    page, deck = _open(server, context, "intro")
    _add(page, "box")
    _one_hand_edit(page)
    sel = _copy_sel("intro/h1")
    _start_typing(page, deck, sel)
    assert deck.evaluate("(s) => document.activeElement === document.querySelector(s)", sel), "the caret is in the box"
    page.keyboard.type("Readmissions")
    page.keyboard.press("Enter")
    assert _nth_hand_edit(page, 2) == _typed_post("intro/h1", NEW_BOX, {"kind": "box", "text": "Readmissions"})
    assert _facts(deck, "intro/h1")["text"] == "Readmissions"
    _start_typing(page, deck, sel)
    page.keyboard.press("End")
    long = "   down   " + "MK-LONG " * 300
    page.keyboard.insert_text(long)
    page.keyboard.press("Enter")
    want = re.sub(r"\s+", " ", "Readmissions" + long).strip()[:2000]
    assert len(want) == 2000
    post = _nth_hand_edit(page, 3)
    assert post == _typed_post("intro/h1", {"kind": "box", "text": "Readmissions"}, {"kind": "box", "text": want})
    assert re.sub(r"\s+", " ", _facts(deck, "intro/h1")["text"]).strip() == want, "the box shows what was posted"
    _round_trip(page)
    assert _text_edits(page) == []


def test_escape_and_an_unchanged_commit_post_nothing_in_a_text_box_and_a_box(server, context):
    page, deck = _open(server, context, "intro")
    _add(page, "text")
    _one_hand_edit(page)
    _add(page, "box")
    _nth_hand_edit(page, 2)
    for added_id, text in (("intro/h1", "Text"), ("intro/h2", "")):
        sel = _copy_sel(added_id)
        _start_typing(page, deck, sel)
        page.keyboard.press("End")
        page.keyboard.type(" MK-GONE")
        page.keyboard.press("Escape")
        deck.wait_for_function("(s) => !document.querySelector(s).isContentEditable", arg=sel)
        assert _facts(deck, added_id)["text"] == text, "Escape puts the text back"
        _start_typing(page, deck, sel)
        page.keyboard.press("Enter")                              # unchanged
        deck.wait_for_function("(s) => !document.querySelector(s).isContentEditable", arg=sel)
        _start_typing(page, deck, sel)
        page.keyboard.type("x")
        page.keyboard.press("Backspace")
        page.keyboard.press("Enter")                              # changed, then back: unchanged
        deck.wait_for_function("(s) => !document.querySelector(s).isContentEditable", arg=sel)
    _round_trip(page)
    assert len(_hand_edits(page)) == 2, "only the two Adds"
    assert _text_edits(page) == []
    assert len([m for m in _typing(page) if m["on"] is False]) == 6, "each typing session still ends"


def test_an_emptied_text_box_or_box_stays_stored_as_empty_selectable_and_typeable(server, context):
    page, deck = _open(server, context, "intro")
    _add(page, "text")
    _one_hand_edit(page)
    sel = _copy_sel("intro/h1")
    _start_typing(page, deck, sel)
    _clear_typing(page, deck, sel)
    page.keyboard.press("Enter")
    assert _nth_hand_edit(page, 2) == _typed_post("intro/h1", NEW_TEXT, {"kind": "text", "text": ""})
    facts = _facts(deck, "intro/h1")
    assert facts["n"] == 1 and facts["text"] == "", f"it stays, empty: {facts}"
    placed = _centre_offset(deck, "intro/h1", "intro")
    assert abs(placed["w"] - 400) <= 0.5 and abs(placed["h"] - 64) <= 0.5, "it keeps its place and size"
    assert _mark(deck, sel)["box"] is True
    _assert_typeable_mark(deck, sel)
    _start_typing(page, deck, sel)
    page.keyboard.type("Again")
    page.keyboard.press("Enter")
    assert _nth_hand_edit(page, 3) == _typed_post("intro/h1", {"kind": "text", "text": ""},
                                                  {"kind": "text", "text": "Again"})
    # a box typed in, then emptied: stored as "" too
    page.keyboard.press("Escape")
    _add(page, "box")
    _nth_hand_edit(page, 4)
    box = _copy_sel("intro/h2")
    _start_typing(page, deck, box)
    page.keyboard.type("Hi")
    page.keyboard.press("Enter")
    _nth_hand_edit(page, 5)
    _start_typing(page, deck, box)
    _clear_typing(page, deck, box)
    page.keyboard.press("Enter")
    assert _nth_hand_edit(page, 6) == _typed_post("intro/h2", {"kind": "box", "text": "Hi"}, NEW_BOX)
    assert _facts(deck, "intro/h2")["n"] == 1
    _round_trip(page)
    assert _text_edits(page) == []


def test_typing_in_a_copy_part_posts_the_copy_s_entry_with_its_new_texts(server, context):
    page, deck = _open(server, context, "intro")
    dup = _duplicate(page, deck, ROW)
    entry = dup["added"][0]["entry"]
    assert entry["texts"]["0"] == "Cause in minutes", f"fixture drift: {entry}"
    copy_sel = _copy_sel("intro/h1")
    part = copy_sel + " > .qt"
    page.keyboard.press("Escape")
    # the copy's typeable parts are exactly its texts keys; nothing inside it is selectable
    marked = deck.evaluate(
        "(c) => { var root = document.querySelector(c), out = [];"
        " Array.prototype.forEach.call(root.querySelectorAll('[data-tellr-text]'), function (el) { var p = [];"
        " for (var e = el; e !== root; e = e.parentElement) p.unshift(Array.prototype.indexOf.call(e.parentElement.children, e));"
        " out.push(p.join('.')); }); return {texts: out.sort(), root: root.hasAttribute('data-tellr-text'),"
        " boxes: root.querySelectorAll('[data-tellr-box]').length}; }", copy_sel)
    assert marked == {"texts": sorted(entry["texts"]), "root": False, "boxes": 0}, marked
    _assert_typeable_mark(deck, part)
    _start_typing(page, deck, part)
    assert _sel_ids(deck) == ["intro/h1"] and _handles(deck) == [], "typing in a copy part selects the copy, unarmed"
    page.keyboard.press("End")
    page.keyboard.type(" X")
    page.keyboard.press("Enter")
    typed = {**entry, "texts": {**entry["texts"], "0": "Cause in minutes X"}}
    assert _nth_hand_edit(page, 2) == _typed_post("intro/h1", entry, typed)
    assert deck.evaluate("(s) => document.querySelector(s).textContent", part) == "Cause in minutes X"
    assert deck.evaluate("(s) => document.querySelector(s).textContent", ROW_TEXT) == "Cause in minutes", \
        "the source keeps its own text"
    # Escape and an unchanged commit post nothing; an emptied part puts back the text it had and posts nothing
    _start_typing(page, deck, part)
    page.keyboard.type("MK-GONE")
    page.keyboard.press("Escape")
    deck.wait_for_function("(s) => !document.querySelector(s).isContentEditable", arg=part)
    _start_typing(page, deck, part)
    page.keyboard.press("Enter")
    deck.wait_for_function("(s) => !document.querySelector(s).isContentEditable", arg=part)
    _start_typing(page, deck, part)
    _clear_typing(page, deck, part)
    page.keyboard.press("Enter")
    deck.wait_for_function("(s) => !document.querySelector(s).isContentEditable", arg=part)
    assert deck.evaluate("(s) => document.querySelector(s).textContent", part) == "Cause in minutes X"
    _round_trip(page)
    assert len(_hand_edits(page)) == 2 and _text_edits(page) == []
    # the deck holds the copy's new texts: a Duplicate of the copy and its Delete carry them
    _hand(page, "duplicate")
    third = _nth_hand_edit(page, 3)
    assert third["added"][0]["entry"]["texts"]["0"] == "Cause in minutes X", third
    page.keyboard.press("Escape")
    _click(page, _hit_point(page, deck, part), ("Shift",))   # a Shift-click on its text toggles the copy in, typing nothing
    assert _sel_ids(deck) == ["intro/h1"] and _editable(deck) == 0
    _hand(page, "delete")
    gone = _nth_hand_edit(page, 4)
    assert {"id": "intro/h1", "before": typed, "entry": None} in gone["added"], gone


def test_a_copy_part_inside_a_deleted_card_is_never_typed_in(server, context):
    """Rule 9: never inside a ``[data-tellr-deleted]`` element. The copy of a row sits in the row's card; once the
    card is deleted, a click where the copy's text was types nothing (the hidden card takes no hit)."""
    page, deck = _open(server, context, "intro")
    _duplicate(page, deck, ROW)
    part = _copy_sel("intro/h1") + " > .qt"
    _assert_typeable_mark(deck, part)   # typeable while its card shows
    mid = deck.evaluate("(s) => { var r = document.querySelector(s).getBoundingClientRect();"
                        " return [r.left + r.width / 2, r.top + r.height / 2]; }", part)
    page.keyboard.press("Escape")
    _click(page, _own_point(page, deck, GOAL))
    page.keyboard.press("Delete")
    _nth_hand_edit(page, 2)
    n_typing = len(_typing(page))
    _click(page, _page_pt(page, *mid))
    _round_trip(page)
    assert _editable(deck) == 0 and len(_typing(page)) == n_typing, "nothing in the deleted card is typed in"
    assert len(_hand_edits(page)) == 2 and _text_edits(page) == []


def test_with_adds_present_a_built_element_s_typing_and_layout_still_save_to_its_own_path_id(server, context):
    page, deck = _open(server, context, "intro")
    _add(page, "text")
    _one_hand_edit(page)
    _add(page, "box")
    _nth_hand_edit(page, 2)
    page.keyboard.press("Escape")
    _start_typing(page, deck, ROW3_TEXT)
    page.keyboard.press("End")
    page.keyboard.type(" MK")
    page.keyboard.press("Enter")
    page.wait_for_function("() => window.__log.some(function (m) { return m.type === 'htmlit:text-edit'; })")
    assert [e["id"] for e in _text_edits(page)] == [ROW3_TEXT_ID], "a built text keeps its own path id"
    assert len(_hand_edits(page)) == 2
    page.evaluate("(id) => window.__cmd({cmd: 'layout', id: id, styles: {translate: '9px 0px'}})", ROW3_ID)
    deck.wait_for_function("(s) => document.querySelector(s).style.translate !== ''", arg=ROW3)
    for added_id in ("intro/h1", "intro/h2"):
        assert deck.evaluate("(s) => document.querySelector(s).style.translate", _copy_sel(added_id)) == ""
    page.keyboard.press("Escape")
    k = _k(deck, ROW2)
    _drag(page, _own_point(page, deck, ROW2), (0, -3 - round(4 * k)), keys=("Alt",))
    _round_trip(page)
    assert _layout_posts(page)[-1]["id"] == ROW2_ID


# --- rule 10: the put-back command builds or removes the new kinds -------------------------------------------------


def test_the_added_command_puts_a_text_box_and_a_box_back_and_the_deck_keeps_their_entries(server, context):
    page, deck = _open(server, context, "intro")
    _add(page, "text")
    _one_hand_edit(page)
    page.evaluate("() => window.__cmd({cmd: 'added', id: 'intro/h1', entry: null})")
    deck.wait_for_function("() => !document.querySelector('[data-tellr-added=\"intro/h1\"]')")
    assert _sel_ids(deck) == [], "a put-back removing the selected element leaves nothing selected"
    page.evaluate("() => window.__cmd({cmd: 'added', id: 'intro/h2', entry: {kind: 'box', text: 'MK-BOX back'}})")
    deck.wait_for_function("() => !!document.querySelector('[data-tellr-added=\"intro/h2\"]')")
    page.evaluate("() => window.__cmd({cmd: 'added', id: 'intro/h1', entry: {kind: 'text', text: 'MK-TEXT back'}})")
    deck.wait_for_function("() => !!document.querySelector('[data-tellr-added=\"intro/h1\"]')")
    box_place = {"position": "absolute", "left": "100px", "top": "100px", "width": "320px", "height": "200px"}
    text_place = {"position": "absolute", "left": "700px", "top": "120px", "width": "400px", "height": "64px"}
    page.evaluate("([b, t]) => { window.__cmd({cmd: 'layout', id: 'intro/h2', styles: b});"
                  " window.__cmd({cmd: 'layout', id: 'intro/h1', styles: t}); }", [box_place, text_place])
    _round_trip(page)
    box, text = _facts(deck, "intro/h2"), _facts(deck, "intro/h1")
    assert (box["cls"], box["text"], box["parentIsSection"]) == ("icard", "MK-BOX back", True), box
    assert (text["cls"], text["text"], text["parentIsSection"], text["nodes"]) == ("", "MK-TEXT back", True, [3]), text
    assert text["inline"]["left"] == "700px" and box["inline"]["left"] == "100px"
    assert len(_hand_edits(page)) == 1 and _layout_posts(page) == [], "a put-back posts no edit"
    # the deck keeps the put-back entries: a typed commit's before and a Duplicate carry them
    _start_typing(page, deck, _copy_sel("intro/h1"))
    page.keyboard.press("End")
    page.keyboard.type("!")
    page.keyboard.press("Enter")
    assert _nth_hand_edit(page, 2) == _typed_post("intro/h1", {"kind": "text", "text": "MK-TEXT back"},
                                                  {"kind": "text", "text": "MK-TEXT back!"})
    page.keyboard.press("Escape")
    _click(page, _own_point(page, deck, _copy_sel("intro/h2")), ("Shift",))
    assert _sel_ids(deck) == ["intro/h2"]
    _hand(page, "duplicate")
    post = _nth_hand_edit(page, 3)
    assert post["added"] == [{"id": "intro/h3", "before": None, "entry": {"kind": "box", "text": "MK-BOX back"}}]


@pytest.mark.parametrize("added_id, entry", [
    ("intro/h1", {"kind": "text", "text": "two\nlines"}),
    ("intro/h1", {"kind": "text", "text": " padded"}),
    ("intro/h1", {"kind": "box", "text": "a  b"}),
    ("intro/h1", {"kind": "text", "text": "x" * 2001}),
    ("intro/h1", {"kind": "text"}),
    ("intro/h1", {"kind": "box", "text": 7}),
    ("intro/h1", {"kind": "text", "text": "Text", "class": "icard"}),
    ("intro/h1", {"kind": "image", "text": ""}),
    ("intro/h0", {"kind": "text", "text": "Text"}),
    ("nope/h1", {"kind": "text", "text": "Text"}),
], ids=["line-break", "not-collapsed", "double-space", "2001", "no-text", "text-number", "extra-field", "other-kind",
        "bad-id", "missing-topic"])
def test_an_added_command_with_a_malformed_entry_builds_nothing(added_id, entry, server, context):
    page, deck = _open(server, context, "intro")
    page.evaluate("([id, e]) => window.__cmd({cmd: 'added', id: id, entry: e})", [added_id, entry])
    _round_trip(page)
    assert _added_ids(deck) == [] and _hand_edits(page) == []


# --- rule 7: boot apply, in every context --------------------------------------------------------------------------

BOOT_COPY = {"kind": "copy", "of": ROW_ID, "tag": "div", "texts": {"0": "MK-COPY typed", "1": "MK-COPY sub"},
             "hidden": []}
BOOT_ADDED = {
    "intro/h1": {"kind": "text", "text": "MK-TEXT stored"},
    "intro/h2": {"kind": "box", "text": "MK-BOX stored"},
    "intro/h3": BOOT_COPY,
    "intro/h4": {"kind": "box", "text": ""},
    "nope/h1": {"kind": "text", "text": "MK-NOWHERE"},            # a topic the deck lacks: skipped
}
BOOT_PLACES = {
    "intro/h1": {"position": "absolute", "left": "900px", "top": "40px", "width": "400px", "height": "64px"},
    "intro/h2": {"position": "absolute", "left": "600px", "top": "420px", "width": "320px", "height": "200px"},
    "intro/h3": {"position": "absolute", "left": "40px", "top": "60px", "width": "300px", "height": "40px"},
    "intro/h4": {"position": "absolute", "left": "960px", "top": "420px", "width": "320px", "height": "200px",
                 "background-color": "#ffffff", "border-color": "#e5e7eb", "border-width": "1px",
                 "border-style": "solid"},
}
BOOT_LAYOUT = {**BOOT_PLACES, ROW3_ID: {"translate": "3px 0px"}}
BOOT_TEXT = {ROW_TEXT_ID: {"old": "Cause in minutes", "text": "MK-SOURCE retyped"}}


def _boot_story() -> dict:
    story = copy.deepcopy(STORY)
    story.setdefault("deck", {}).update(copy.deepcopy({"added": BOOT_ADDED, "layout": BOOT_LAYOUT, "text": BOOT_TEXT}))
    return story


def _assert_boot_applied(target) -> None:
    target.wait_for_function("() => !!document.querySelector('[data-tellr-added=\"intro/h4\"]')")
    sec = _sec("intro")
    order = target.evaluate(
        "(s) => { var sec = document.querySelector(s), kids = Array.prototype.slice.call(sec.children);"
        " return kids.slice(-3).map(function (e) { return e.getAttribute('data-tellr-added'); }); }", sec)
    assert order == ["intro/h1", "intro/h2", "intro/h4"], f"appended last to the section, in stored order: {order}"
    for added_id, cls, text in (("intro/h1", "", "MK-TEXT stored"), ("intro/h2", "icard", "MK-BOX stored"),
                                ("intro/h4", "icard", "")):
        facts = _facts(target, added_id)
        want_inline = {p: BOOT_PLACES[added_id][p] for p in ("position", "left", "top", "width", "height")}
        assert facts["n"] == 1 and facts["tag"] == "div" and facts["cls"] == cls and facts["text"] == text, facts
        assert facts["kids"] == 0 and facts["parentIsSection"], facts
        assert {p: facts["inline"][p] for p in want_inline} == want_inline, facts
        assert facts["inline"]["box-sizing"] == "border-box" and facts["inline"]["margin"] == "0px", facts
    assert _computed(target, _copy_sel("intro/h4"), "background-color", "border-top-color") == {
        "background-color": "rgb(255, 255, 255)", "border-top-color": "rgb(229, 231, 235)"}
    # the typed copy: its stored texts, in its source's parent
    copy_facts = target.evaluate(
        "([c, goal]) => { var el = document.querySelector(c); return {parent: el.parentElement === document.querySelector(goal),"
        " qt: el.querySelector('.qt').textContent, qs: el.querySelector('.qs').textContent}; }",
        [_copy_sel("intro/h3"), GOAL])
    assert copy_facts == {"parent": True, "qt": "MK-COPY typed", "qs": "MK-COPY sub"}, copy_facts
    # built path ids do not move: a built text and a built layout still land on their own elements
    assert target.evaluate("(s) => document.querySelector(s).textContent", ROW_TEXT) == "MK-SOURCE retyped"
    assert target.evaluate("(s) => document.querySelector(s).style.translate", ROW3) == _as_set(target, "translate",
                                                                                               "3px 0px")
    # the entry for a topic the deck lacks is skipped
    assert "MK-NOWHERE" not in target.evaluate("document.body.textContent")
    assert sorted(_added_ids(target)) == ["intro/h1", "intro/h2", "intro/h3", "intro/h4"]
    assert target.evaluate("document.querySelectorAll('[data-tellr-selected], .tellr-layout-handle, .tellr-layout-guide,"
                           " [contenteditable], [data-tellr-text], [data-tellr-box]').length") == 0, \
        "no editing parts at boot"


@pytest.mark.parametrize("where", ["frame", "alone", "embed", "presenter-now", "presenter-next", "topic-preview",
                                   "single-file", "export"])
def test_a_stored_text_box_box_and_typed_copy_show_at_boot_in_every_context(where, server, context, tmp_path):
    session = f"add-boot-{where}"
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
        target = _framed(page, server, session, query, f"mk-add-{where}")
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


def test_in_tellr_s_frame_stored_text_boxes_boxes_and_copy_parts_are_typeable_and_save_under_their_ids(server, context):
    session = "add-boot-editing"
    _store(session, _boot_story())
    page, deck = _open(server, context, "intro", f"?session={session}")
    for added_id in ("intro/h1", "intro/h2", "intro/h4"):
        _assert_typeable_mark(deck, _copy_sel(added_id))
        assert _mark(deck, _copy_sel(added_id))["box"] is True
    copy_sel = _copy_sel("intro/h3")
    assert deck.evaluate("(c) => document.querySelectorAll(c + ' [data-tellr-box]').length", copy_sel) == 0
    _start_typing(page, deck, _copy_sel("intro/h1"))
    page.keyboard.press("End")
    page.keyboard.type(" now")
    page.keyboard.press("Enter")
    assert _one_hand_edit(page) == _typed_post("intro/h1", BOOT_ADDED["intro/h1"],
                                               {"kind": "text", "text": "MK-TEXT stored now"})
    _start_typing(page, deck, copy_sel + " > .qt")
    page.keyboard.press("End")
    page.keyboard.type("!")
    page.keyboard.press("Enter")
    assert _nth_hand_edit(page, 2) == _typed_post(
        "intro/h3", BOOT_COPY, {**BOOT_COPY, "texts": {**BOOT_COPY["texts"], "0": "MK-COPY typed!"}})
    _start_typing(page, deck, _copy_sel("intro/h4"))
    page.keyboard.type("Filled")
    page.keyboard.press("Enter")
    assert _nth_hand_edit(page, 3) == _typed_post("intro/h4", BOOT_ADDED["intro/h4"], {"kind": "box", "text": "Filled"})
    # the built source's typed text is still the source's, under its own path id
    _start_typing(page, deck, ROW_TEXT)
    page.keyboard.press("End")
    page.keyboard.type(" ok")
    page.keyboard.press("Enter")
    page.wait_for_function("() => window.__log.some(function (m) { return m.type === 'htmlit:text-edit'; })")
    [edit] = _text_edits(page)
    assert edit["id"] == ROW_TEXT_ID and edit["before"] == "MK-SOURCE retyped", edit
    assert len(_hand_edits(page)) == 3


def _hidden_copy_story() -> dict:
    story = copy.deepcopy(STORY)
    story.setdefault("deck", {}).update(copy.deepcopy({"added": {"intro/h1": HIDDEN_BOOT_COPY},
                                                       "layout": {"intro/h1": HIDDEN_BOOT_LAYOUT}}))
    return story


def test_a_copy_part_is_typeable_only_when_its_path_is_a_texts_key_and_never_inside_a_hidden_part(server, context):
    """Rule 9: a copy of the goal card whose texts hold only ``1.0`` and ``3.0`` (its row 2 hidden): only those two
    parts carry the typing mark; the caption, the rows' second lines and the hidden row do not."""
    session = "add-hidden-copy"
    _store(session, _hidden_copy_story())
    page, deck = _open(server, context, "intro", f"?session={session}")
    copy_sel = _copy_sel("intro/h1")
    marked = deck.evaluate(
        "(c) => { var root = document.querySelector(c), out = [];"
        " Array.prototype.forEach.call(root.querySelectorAll('[data-tellr-text]'), function (el) { var p = [];"
        " for (var e = el; e !== root; e = e.parentElement) p.unshift(Array.prototype.indexOf.call(e.parentElement.children, e));"
        " out.push(p.join('.')); }); return out.sort(); }", copy_sel)
    assert marked == sorted(HIDDEN_BOOT_COPY["texts"]), marked
    assert GOAL_ROW2_PATH + ".0" not in marked
    cap_text = deck.evaluate("(c) => document.querySelector(c).children[0].textContent.trim()", copy_sel)
    assert cap_text, "fixture drift: the copy's caption has text (and no texts key)"


# --- Task 16c review: the gaps its sabotage found --------------------------------------------------------------------

def test_a_typed_commit_is_one_valid_line_when_the_cut_ends_on_a_space_or_a_control_character_is_pasted(server, context):
    """Rule 9 and rule 1: a commit posts an entry the deck and the server accept, so the deck never shows a text that
    was not saved. A cut at 2000 that ends on a space is collapsed again; a pasted control character is removed."""
    page, deck = _open(server, context, "intro")
    _add(page, "box")
    _one_hand_edit(page)
    sel = _copy_sel("intro/h1")
    _start_typing(page, deck, sel)
    page.keyboard.insert_text("a" * 1999 + " " + "b" * 50)
    page.keyboard.press("Enter")
    post = _nth_hand_edit(page, 2)
    assert post == _typed_post("intro/h1", NEW_BOX, {"kind": "box", "text": "a" * 1999}), "the cut never ends on a space"
    assert _facts(deck, "intro/h1")["text"] == "a" * 1999, "the box shows what was posted"
    _start_typing(page, deck, sel)
    _clear_typing(page, deck, sel)
    page.keyboard.insert_text("Q3\u0001 plan\u007f")
    page.keyboard.press("Enter")
    post = _nth_hand_edit(page, 3)
    assert post == _typed_post("intro/h1", {"kind": "box", "text": "a" * 1999}, {"kind": "box", "text": "Q3 plan"})
    assert _facts(deck, "intro/h1")["text"] == "Q3 plan", "the box shows what was posted"
    _round_trip(page)
    assert len(_hand_edits(page)) == 3 and _text_edits(page) == []


MARKUP = '<b>MK-MARKUP</b> <img src="x" onerror="window.__mk_markup = 1">'


def test_stored_markup_in_a_text_box_or_box_shows_as_plain_text_at_boot_and_on_a_put_back(server, context):
    """Named risk: a text box's or a box's stored text reaches the deck only as plain text (``textContent``), at boot
    and on a ``{cmd:'added'}`` put-back, never as markup."""
    session = "add-markup"
    story = copy.deepcopy(STORY)
    story.setdefault("deck", {}).update({
        "added": {"intro/h1": {"kind": "text", "text": MARKUP}},
        "layout": {"intro/h1": {"position": "absolute", "left": "900px", "top": "40px", "width": "400px",
                                "height": "64px"}}})
    _store(session, story)
    page, deck = _open(server, context, "intro", f"?session={session}")
    page.evaluate("(t) => window.__cmd({cmd: 'added', id: 'intro/h2', entry: {kind: 'box', text: t}})", MARKUP)
    deck.wait_for_function("() => !!document.querySelector('[data-tellr-added=\"intro/h2\"]')")
    _round_trip(page)
    for added_id in ("intro/h1", "intro/h2"):
        facts = _facts(deck, added_id)
        assert facts["text"] == MARKUP and facts["kids"] == 0 and facts["nodes"] == [3], facts
    assert deck.evaluate("() => window.__mk_markup === undefined"), "no stored markup ran"


@pytest.mark.parametrize("detail", [
    None,
    {"id": "intro/h9", "before": {"kind": "text", "text": "Text"}, "entry": {"kind": "text", "text": "MK-FORGED"}},
    {"id": "intro/h1", "before": {"kind": "text", "text": "Text"}, "entry": {"kind": "text", "text": "MK\u0001FORGED"}},
    {"id": "intro/h1", "before": {"kind": "text", "text": "Text"}, "entry": {"kind": "text", "text": "MK-FORGED "}},
    {"id": "intro/h1", "before": {"kind": "text", "text": "Text"}, "entry": {"kind": "text", "text": "x" * 2001}},
    {"id": "intro/h1", "before": {"kind": "text", "text": "Text"},
     "entry": {"kind": "text", "text": "MK-FORGED", "class": "icard"}},
    {"id": "intro/h1", "before": {"kind": "image", "text": ""}, "entry": {"kind": "text", "text": "MK-FORGED"}},
], ids=["no-detail", "unknown-id", "control-character", "not-collapsed", "2001", "extra-field", "bad-before"])
def test_a_forged_added_typed_event_never_makes_the_deck_post_an_entry_that_fails_validation(detail, server, context):
    """Named risk: ``tellr:added-typed`` is a page event between text_edit.py and box_layout.py. One that names no
    added element, or whose entry or before fails the stored-entry rule, posts nothing."""
    page, deck = _open(server, context, "intro")
    _add(page, "text")
    _one_hand_edit(page)
    deck.evaluate("(d) => document.dispatchEvent(new CustomEvent('tellr:added-typed', {detail: d}))", detail)
    _round_trip(page)
    assert len(_hand_edits(page)) == 1, "a forged event posts nothing"
