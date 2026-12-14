"""Typing on html-it slides (Task 8, the way #402 types on Tellr slides), in a real browser: text_edit.py's kit patch.

What is pinned (task-8-constraints.md, read with PLAN-CORRECTIONS Addendum (Task 2b): typing works only with builds off):

* An element's id is ``<topic id>/<child-index path>``, the path taken on the section as built. With editing on
  (``{cmd:'text-edit', value:true}``) ``<html>`` has ``tellr-text-on`` and every eligible element of the active topic,
  and only those, carries ``data-tellr-text="<id>"``. Eligible: inside a ``section.slide[data-slide-id]``, no element
  children, non-blank text, not inside ``.notes, svg, .toolbar, .rail, .dots, .hint, .captionbar,
  .detail-panel, .edit-panel``, not a ``.pnum``, and an id of ``_TEXT_ID``'s shape. This file computes that set from the
  built HTML with its own parser and compares it with what the deck marks.
* A click on an eligible element never reaches the deck (no topic advance), makes it ``contenteditable="plaintext-only"``,
  focuses it and posts ``{type:'htmlit:typing', version:1, on:true}``. While typing no key moves the deck and no wheel is
  reported. Enter or a click elsewhere commits; Escape puts the text back and posts no edit. A commit with a change posts
  exactly ``{type:'htmlit:text-edit', version:1, id, old, before, text}`` (``old`` html-it's own text, ``before`` the
  text when typing began, all collapsed with ``s.replace(/\\s+/g, ' ').trim()``, ``text`` cut at 2000), then
  ``{type:'htmlit:typing', version:1, on:false}``. An empty commit posts ``text: ''`` and shows html-it's own text.
* ``{cmd:'text', id, text}`` sets one element in place; ``text: ''`` puts html-it's own text back.
* Commands are heard only from ``window.parent``, on the deck's own origin, typed ``htmlit:host-cmd``, only framed on
  http(s), never in an ``?embed=1`` preview; nothing is posted before the host's ``{cmd:'state'}``.
* Builds on: ``text-edit true`` is refused, and builds turning on while someone types commits and turns editing off.
* Boot apply, in every context (Tellr's frame, the deck on its own, an ``?embed=1`` preview, the topic preview document,
  the single file on ``file://``): a ``tellr-text`` entry shows its text only where the element still holds ``old``.
* The round trip: an edit posted by the deck, saved through ``htmlit_deck.with_text`` and rendered, lands on the same
  element after a reload, and on no other.

Fixture facts this file relies on (each is asserted where used, so drift fails by name): in the demo deck the title's
headline is ``<h1>From a readmission spike <span class="g">to a plan</span></h1>``, so the lead is a bare text node and
only the accent run ``title/0.1.0`` is its own element; the story topic's second card value is
``After valve&nbsp;surgery`` (``story/1.0.0.1.0.1``), whose no-break space collapses to a plain space. The demo deck has
no leaf element whose source text holds a line break or a double space, so one round-trip test serves the deck with a
line break and double spaces put into the title's accent run, through the same route.

Same rules as test_htmlit_host_nav_browser.py: the module skips unless ``SHARED_BROWSER_CDP`` (attach to the shared
headless browser, one new context per test, closed after it) or ``CI`` is set. The deck is a real built deck served by
Tellr's own routes through the real ``SecurityHeadersMiddleware``, so it runs with an opaque origin, as in Tellr. Every
CSP violation and every page error in a test's context fails that test. The host page frames ``deck.html`` with the
query read from ``HtmlitDeckFrame.tsx`` (``?v=1&builds=off``) and records every message the deck posts.

SABOTAGE (for the reviewer):
  - let the click reach the deck                     -> "without moving the deck" RED (builds off: a click advances).
  - compute ids from the DOM at click time           -> "as-built paths when nodes are added after boot" RED (the
                                                        demo deck's own render adds no nodes, so only that test sees it).
  - commit on blur but let the click through         -> "a click elsewhere commits and does not move the deck" RED.
  - drop the old check in the boot apply             -> "wrong old shows html-it's own text" RED.
  - post old = before                                -> "second edit posts html-it's own text as old" RED.
  - no collapse on the posted text                   -> "card value ... collapsed" RED (the no-break space).
  - allow text-edit while builds are on              -> "builds on is refused" RED.
  - drop the parent or type check on commands        -> "non-parent window or another type" RED.
"""
from __future__ import annotations

import copy
import json
import os
import pathlib
import re
import threading
import time
from html.parser import HTMLParser
from unittest import mock

import pytest
import uvicorn
from fastapi import FastAPI
from fastapi.responses import HTMLResponse

from src.api.middleware.security_headers import SecurityHeadersMiddleware
from src.api.routes import sessions as sessions_routes
from src.services import htmlit_deck
from tests.unit.test_htmlit_browser import _REPORT_VIOLATIONS, _free_port, _is_violation
from tests.unit.test_htmlit_browser import browser  # noqa: F401  (fixture)
from tests.unit.test_htmlit_builds_present_browser import _tellr_query_template
from tests.unit.test_htmlit_host_nav_browser import _count_wheels_seen, _wheel_over
from tests.unit.test_htmlit_topic_previews_browser import _topic_endpoint

CDP = os.environ.get("SHARED_BROWSER_CDP")
pytestmark = [
    pytest.mark.network,
    pytest.mark.skipif(
        not (CDP or os.environ.get("CI")),
        reason="browser checks run only on the shared browser (SHARED_BROWSER_CDP) or in CI",
    ),
]

STORY = json.loads((pathlib.Path(__file__).parent / "fixtures/htmlit_stories/demo_example.json").read_text())
FRAME_NAME = "htmlit-deck"
FRAME_SANDBOX = "allow-scripts allow-popups allow-popups-to-escape-sandbox allow-modals allow-downloads"
SESSION = "text-edit-check"

# The elements the tests type in, found the way a person finds them: by what they are on the slide.
TITLE_RUN = 'section[data-slide-id="title"] h1 .g'                      # the headline's accent run, "to a plan"
TITLE_RUN_ID = "title/0.1.0"
TITLE_RUN_TEXT = "to a plan"
TITLE_EYEBROW = 'section[data-slide-id="title"] .eyebrow'
TITLE_EYEBROW_ID = "title/0.0"
TITLE_H1 = 'section[data-slide-id="title"] h1'                          # has an element child: never editable
TITLE_H1_ID = "title/0.1"
STORY_CARD = 'section[data-slide-id="story"] [data-build-id="detail-2"] .v'   # "After valve&nbsp;surgery"
STORY_CARD_ID = "story/1.0.0.1.0.1"
STORY_CARD_TEXT = "After valve surgery"                                 # collapsed: the no-break space is a space
NOTES_P = 'section[data-slide-id="title"] .notes p'
DOCS_LINK = 'section[data-slide-id="platform"] a[href*="genie-ontology"]'
PLATFORM_PNUM = 'section[data-slide-id="platform"] .pnum'

EDIT_KEYS = {"type", "version", "id", "old", "before", "text"}
TYPING_ON = {"type": "htmlit:typing", "version": 1, "on": True}
TYPING_OFF = {"type": "htmlit:typing", "version": 1, "on": False}
COLLAPSE_JS = "function collapse(s){ return s.replace(/\\s+/g, ' ').trim(); }"

# Sessions the server answers with a story set by a test; a story in _WS is served with whitespace put into the
# title's accent run (the demo deck has no such source text of its own).
STORIES: dict = {}
_WS: dict = {}
_WS_FROM = '<span class="g">to a plan</span></h1>'
_WS_TO = '<span class="g">to  a\n          plan</span></h1>'


# --- the eligible elements of a built deck, computed here from its HTML ------------------------------------------

_VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}
# Task 16e (task-16e-constraints.md rule 1): text inside an <a> or a <button> is typed now (Test edit: was svg, a, button).
_EXCLUDED_TAGS = {"svg"}
_EXCLUDED_CLASSES = {"notes", "toolbar", "rail", "dots", "hint", "captionbar", "detail-panel", "edit-panel"}
# JavaScript's \s, so the collapse here is the deck's own rule.
_JS_SPACE = re.compile("[\t\n\v\f\r    -     　﻿]+")


def collapse(s: str) -> str:
    return _JS_SPACE.sub(" ", s).strip(" ")


class _Leaves(HTMLParser):
    """Every element inside a topic's section, as built: its id (topic id and child-index path), its text, whether it
    has element children, and whether it sits in a part the patch never edits."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack: list = []
        self.elements: list = []

    def _open(self, tag, attrs):
        a = dict(attrs)
        classes = set((a.get("class") or "").split())
        parent = self.stack[-1] if self.stack else None
        if parent is None:
            if tag == "section" and "slide" in classes and a.get("data-slide-id"):
                node = {"topic": a["data-slide-id"], "path": [], "kids": 0, "text": [], "excluded": False,
                        "section": True}
                self.stack.append(node)
            return None
        node = {"topic": parent["topic"], "path": parent["path"] + [parent["kids"]], "kids": 0, "text": [],
                "excluded": parent["excluded"] or tag in _EXCLUDED_TAGS or bool(classes & _EXCLUDED_CLASSES),
                "pnum": "pnum" in classes, "tag": tag, "section": False}
        parent["kids"] += 1
        self.stack.append(node)
        self.elements.append(node)
        return node

    def handle_starttag(self, tag, attrs):
        self._open(tag, attrs)
        if self.stack and tag in _VOID and not self.stack[-1].get("section"):
            self.stack.pop()

    def handle_startendtag(self, tag, attrs):
        if self._open(tag, attrs) is not None:
            self.stack.pop()

    def handle_endtag(self, tag):
        if not self.stack or tag in _VOID:
            return
        while self.stack:
            node = self.stack.pop()
            if node.get("section") or node.get("tag") == tag:
                break

    def handle_data(self, data):
        for node in self.stack:
            node["text"].append(data)


def _elements(deck_html: str) -> dict:
    """``{id: {"text", "leaf", "eligible"}}`` for every element inside a topic's section of a built deck."""
    parser = _Leaves()
    parser.feed(deck_html)
    out = {}
    for node in parser.elements:
        eid = node["topic"] + "/" + ".".join(str(i) for i in node["path"])
        text = "".join(node["text"])
        leaf = node["kids"] == 0
        eligible = (leaf and collapse(text) != "" and not node["excluded"] and not node["pnum"]
                    and htmlit_deck._TEXT_ID.fullmatch(eid) is not None)
        out[eid] = {"text": text, "leaf": leaf, "eligible": eligible}
    return out


def _eligible(deck_html: str, topic: str) -> dict:
    """``{id: collapsed text}`` for the eligible elements of one topic."""
    return {k: collapse(v["text"]) for k, v in _elements(deck_html).items()
            if v["eligible"] and k.startswith(topic + "/")}


def _deck(story: dict) -> str:
    htmlit_deck.clear_build_cache()
    try:
        return htmlit_deck.render(story, "deck.html")
    finally:
        htmlit_deck.clear_build_cache()


@pytest.fixture(scope="module")
def built():
    """The demo deck as built, and the fixture facts the tests rely on."""
    deck_html = _deck(STORY)
    elements = _elements(deck_html)
    assert elements[TITLE_RUN_ID] == {"text": TITLE_RUN_TEXT, "leaf": True, "eligible": True}, "fixture drift"
    assert elements[TITLE_H1_ID]["leaf"] is False, "fixture drift: the title's h1 holds its accent run"
    assert elements[TITLE_EYEBROW_ID]["eligible"], "fixture drift"
    assert elements[STORY_CARD_ID]["text"] == "After valve surgery", "fixture drift: the card's no-break space"
    assert collapse(elements[STORY_CARD_ID]["text"]) == STORY_CARD_TEXT
    assert any(v["eligible"] and collapse(v["text"]) == "Genie Ontology"
               for k, v in elements.items() if k.startswith("platform/")), "fixture drift: the docs link (typed since 16e)"
    assert _WS_FROM in deck_html and deck_html.count(_WS_FROM) == 1, "fixture drift: the title's accent run"
    return deck_html


# --- the host page and the server --------------------------------------------------------------------------------


def _host_page(query: str) -> str:
    """Tellr's frame, plus a recorder of everything the deck posts. ``?session=`` picks the stored story, ``?ask=0``
    skips the load-time state ask, ``?embed=1`` frames the deck as the presenter's preview does, ``?builds=on`` frames
    it without ``&builds=off``."""
    return f"""<!doctype html><html><head><meta charset="utf-8"><title>Tellr host</title></head><body>
<iframe name="{FRAME_NAME}" sandbox="{FRAME_SANDBOX}"
        allow="fullscreen; clipboard-write" style="width:1360px;height:765px;border:0"></iframe>
<script>
(function () {{
  var q = new URLSearchParams(location.search);
  var folder = '/api/sessions/' + (q.get('session') || '{SESSION}') + '/htmlit/';
  var frame = document.querySelector('iframe[name="{FRAME_NAME}"]');
  window.__log = []; window.__sent = []; window.__stray = [];
  function cmd(message) {{
    var full = Object.assign({{type: 'htmlit:host-cmd'}}, message);
    window.__sent.push(full);
    frame.contentWindow.postMessage(full, '*');
  }}
  window.__cmd = cmd;
  if (q.get('ask') !== '0') frame.addEventListener('load', function () {{ cmd({{cmd: 'state'}}); }});
  window.addEventListener('message', function (event) {{
    var data = event.data;
    if (!data || typeof data !== 'object') return;
    if (event.source === frame.contentWindow) window.__log.push(data);
    else window.__stray.push(data);
  }});
  var query = '{query}';
  if (q.get('builds') === 'on') query = query.replace('&builds=off', '');
  var embed = q.get('embed') === '1' ? '&embed=1' : '';
  frame.src = folder + 'deck.html' + query + embed;
}})();
</script></body></html>"""


@pytest.fixture(scope="module")
def frame_query():
    """The query Tellr's frame puts on deck.html, for version 1."""
    template = _tellr_query_template()
    if template is None:
        pytest.fail("cannot read the frame's src template from HtmlitDeckFrame.tsx")
    query = template.replace("${frameVersion}", "1")
    assert query == "?v=1&builds=off", f"the frame's src changed: {template!r}"
    return query


@pytest.fixture(scope="module")
def server(browser, frame_query, built):  # noqa: F811
    topic_path, topic_endpoint = _topic_endpoint()
    app = FastAPI()
    app.add_middleware(SecurityHeadersMiddleware)
    app.add_api_route(topic_path, topic_endpoint, methods=["GET"], response_class=HTMLResponse)
    app.add_api_route("/api/sessions/{session_id}/htmlit/{file_name}", sessions_routes.get_htmlit_file,
                      methods=["GET"], response_class=HTMLResponse)
    page_html = _host_page(frame_query)

    @app.get("/host", response_class=HTMLResponse)
    def host():
        return HTMLResponse(page_html)

    real_render = htmlit_deck.render

    def render(story, which):
        out = real_render(story, which)
        if which == "deck.html" and id(story) in _WS:
            assert out.count(_WS_FROM) == 1
            out = out.replace(_WS_FROM, _WS_TO)
        return out

    def load(session_id):
        return {"story": STORIES.get(session_id, STORY)}

    port = _free_port()
    srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    no_check = mock.patch.object(sessions_routes, "_check_deck_permission_for_session", lambda *a, **k: None)
    stored = mock.patch.object(htmlit_deck, "load", load)
    rendered = mock.patch.object(htmlit_deck, "render", render)
    with no_check, stored, rendered:
        thread = threading.Thread(target=srv.run, daemon=True)
        thread.start()
        deadline = time.monotonic() + 15
        while not srv.started:
            if time.monotonic() > deadline or not thread.is_alive():
                pytest.fail("the local Tellr server did not start")
            time.sleep(0.05)
        try:
            yield f"http://127.0.0.1:{port}"
        finally:
            srv.should_exit = True
            thread.join(timeout=10)
            STORIES.clear()
            _WS.clear()


@pytest.fixture
def context(browser):  # noqa: F811
    ctx = browser.new_context(viewport={"width": 1400, "height": 860})
    ctx.set_default_timeout(15_000)
    ctx.add_init_script(_REPORT_VIOLATIONS)
    violations: list[str] = []
    errors: list[str] = []
    ctx.on("console", lambda message: violations.append(message.text) if _is_violation(message.text) else None)
    ctx.on("page", lambda page: page.on("pageerror", lambda exc: errors.append(f"{page.url}: {exc}")))
    try:
        yield ctx
        assert not violations, violations
        assert not errors, errors
    finally:
        ctx.close()


def _store(session: str, story: dict, *, whitespace: bool = False) -> None:
    STORIES[session] = story
    if whitespace:
        _WS[id(story)] = story


# --- helpers ---------------------------------------------------------------------------------------------------------


def _host(server, context, params: str = "", *, answered: bool = True):
    page = context.new_page()
    # not "load": that also waits for the deck's web fonts, which a cold cache can take long to fetch
    page.goto(server + "/host" + params, wait_until="domcontentloaded")
    deadline = time.monotonic() + 15
    deck = None
    while deck is None or "/deck.html" not in deck.url:
        if time.monotonic() > deadline:
            pytest.fail("the deck's frame did not load")
        page.wait_for_timeout(50)
        deck = page.frame(name=FRAME_NAME)
    deck.wait_for_function("() => !!window.HTMLIT_DECK")
    _count_wheels_seen(deck)
    if answered:
        page.wait_for_function("() => window.__log.some(function (m) { return m.type === 'htmlit:host-state'; })")
    return page, deck


def _states(page) -> int:
    return page.evaluate("window.__log.filter(function (m) { return m.type === 'htmlit:host-state'; }).length")


def _round_trip(page) -> None:
    """Ask the deck for its state and wait for the answer, so every message sent or posted before has landed."""
    count = _states(page)
    page.evaluate("window.__cmd({cmd: 'state'})")
    page.wait_for_function(
        "(n) => window.__log.filter(function (m) { return m.type === 'htmlit:host-state'; }).length > n", arg=count)
    page.wait_for_timeout(200)


def _posted(page, kind: str) -> list:
    return page.evaluate("(t) => window.__log.filter(function (m) { return m.type === t; })", kind)


def _edits(page) -> list:
    return _posted(page, "htmlit:text-edit")


def _typing(page) -> list:
    return _posted(page, "htmlit:typing")


def _ours(page) -> list:
    """The deck's typing and edit messages, in the order the host received them."""
    return page.evaluate("window.__log.filter(function (m) {"
                         " return m.type === 'htmlit:typing' || m.type === 'htmlit:text-edit'; })")


def _topic(deck) -> tuple:
    state = deck.evaluate("HTMLIT_DECK.getState()")
    return state["topic"], state["slideId"], state["build"]


def _editing(deck) -> bool:
    return deck.evaluate("document.documentElement.classList.contains('tellr-text-on')")


def _edit_on(page, deck) -> None:
    page.evaluate("window.__cmd({cmd: 'text-edit', value: true})")
    deck.wait_for_function("() => document.documentElement.classList.contains('tellr-text-on')")


def _goto(page, deck, topic_id: str) -> None:
    page.evaluate("(id) => window.__cmd({cmd: 'goto', id: id})", topic_id)
    deck.wait_for_function("(id) => HTMLIT_DECK.getState().slideId === id", arg=topic_id)


def _marked(deck) -> dict:
    """``{data-tellr-text: collapsed text}`` for every marked element in the deck."""
    return deck.evaluate("() => { " + COLLAPSE_JS + " var out = {};"
                         " document.querySelectorAll('[data-tellr-text]').forEach(function (el) {"
                         " out[el.getAttribute('data-tellr-text')] = collapse(el.textContent); }); return out; }")


def _text(deck, selector: str) -> str:
    return deck.evaluate("(s) => document.querySelector(s).textContent", selector)


def _editable_state(deck, selector: str) -> dict:
    return deck.evaluate(
        "(s) => { var el = document.querySelector(s), sel = getSelection();"
        " return {ce: el.getAttribute('contenteditable'), is: el.isContentEditable,"
        " focused: document.activeElement === el,"
        " caretInside: !!(sel && sel.rangeCount && el.contains(sel.anchorNode)),"
        " count: document.querySelectorAll('[contenteditable]').length}; }",
        selector)


def _start_typing(page, deck, selector: str) -> None:
    """A real click on the element; typing has begun once the deck says so and the element has focus."""
    before = len(_typing(page))
    deck.locator(selector).click()
    page.wait_for_function(
        "(n) => window.__log.filter(function (m) { return m.type === 'htmlit:typing'; }).length > n", arg=before)
    deck.wait_for_function("(s) => document.activeElement === document.querySelector(s)", arg=selector)


def _caret_to_end(deck) -> None:
    """Put the caret at the end of the element being typed in. (End moves to the end of the visual line, and a
    balanced card value wraps, so the test places the caret itself; where the click put it is the patch's business.)"""
    deck.evaluate("() => { var el = document.activeElement; var r = document.createRange();"
                  " r.selectNodeContents(el); r.collapse(false); var s = getSelection(); s.removeAllRanges();"
                  " s.addRange(r); }")


def _lead_point(page, deck) -> tuple:
    """A page point on the title headline's lead, its bare text node: a click there targets the h1 itself."""
    rect = deck.evaluate(
        "(s) => { var h = document.querySelector(s), t = h.firstChild; if (!t || t.nodeType !== 3) return null;"
        " var r = document.createRange(); r.setStart(t, 0); r.setEnd(t, 1); var b = r.getBoundingClientRect();"
        " return {x: b.x + b.width / 2, y: b.y + b.height / 2}; }", TITLE_H1)
    assert rect is not None, "fixture drift: the headline's lead is its own text node"
    frame = page.locator(f'iframe[name="{FRAME_NAME}"]').bounding_box()
    x, y = frame["x"] + rect["x"], frame["y"] + rect["y"]
    hit = deck.evaluate("([x, y]) => { var e = document.elementFromPoint(x, y); return e && e.tagName; }",
                        [rect["x"], rect["y"]])
    assert hit == "H1", f"the lead's point hits {hit}, not the h1"
    return x, y


def _h1_off_words_point(page, deck) -> tuple:
    """A page point inside the title headline's box where the pointer hits the h1 itself, 6 px clear of every word."""
    found = deck.evaluate(
        "(s) => { var h = document.querySelector(s), b = h.getBoundingClientRect(), words = [];"
        " var w = document.createTreeWalker(h, NodeFilter.SHOW_TEXT);"
        " for (var n = w.nextNode(); n; n = w.nextNode()) { var r = document.createRange(); r.selectNodeContents(n);"
        " Array.prototype.forEach.call(r.getClientRects(), function (q) { words.push(q); }); }"
        " for (var y = b.top + 2; y < b.bottom - 1; y += 2) for (var x = b.left + 2; x < b.right - 1; x += 3) {"
        " if (document.elementFromPoint(x, y) !== h) continue; if (words.every(function (q) { return x < q.left - 6"
        " || x > q.right + 6 || y < q.top - 6 || y > q.bottom + 6; })) return [x, y]; } return null; }", TITLE_H1)
    assert found is not None, "fixture drift: the headline has no own area beside its words"
    frame = page.locator(f'iframe[name="{FRAME_NAME}"]').bounding_box()
    return frame["x"] + found[0], frame["y"] + found[1]


def _wait_typing_off(page, count: int) -> None:
    page.wait_for_function(
        "(n) => window.__log.filter(function (m) { return m.type === 'htmlit:typing' && m.on === false; }).length >= n",
        arg=count)


def _snapshot(target) -> dict:
    """Every element of every topic that has no element children, keyed by its topic and child-index path now."""
    return target.evaluate(
        "() => { var out = {}; document.querySelectorAll('section.slide[data-slide-id]').forEach(function (sec) {"
        " sec.querySelectorAll('*').forEach(function (el) { if (el.children.length) return;"
        " var path = [], e = el; while (e !== sec) {"
        " path.unshift(Array.prototype.indexOf.call(e.parentElement.children, e)); e = e.parentElement; }"
        " out[sec.dataset.slideId + '/' + path.join('.')] = el.textContent; }); }); return out; }")


def _path_of(target, selector: str) -> str:
    return target.evaluate(
        "(s) => { var el = document.querySelector(s), sec = el.closest('section.slide[data-slide-id]'), path = [];"
        " for (var e = el; e !== sec; e = e.parentElement) path.unshift(Array.prototype.indexOf.call("
        "e.parentElement.children, e)); return sec.dataset.slideId + '/' + path.join('.'); }", selector)


# --- editing on and off ------------------------------------------------------------------------------------------


def test_text_edit_on_marks_every_eligible_element_of_the_active_topic_and_off_clears_them(server, context, built):
    page, deck = _host(server, context)
    assert not _editing(deck) and _marked(deck) == {}, "editing starts off"
    _edit_on(page, deck)
    title = _eligible(built, "title")
    assert TITLE_RUN_ID in title and TITLE_EYEBROW_ID in title and TITLE_H1_ID not in title
    deck.wait_for_function("(n) => document.querySelectorAll('[data-tellr-text]').length === n", arg=len(title))
    assert _marked(deck) == title, "exactly the active topic's eligible elements, by their as-built ids"
    marked_outside = deck.evaluate("document.querySelectorAll('section.slide:not(.active) [data-tellr-text]').length")
    assert marked_outside == 0
    for selector in (TITLE_H1, NOTES_P):
        assert deck.evaluate("(s) => document.querySelector(s).hasAttribute('data-tellr-text')", selector) is False

    # the active topic changes: the marks follow it
    _goto(page, deck, "platform")
    platform = _eligible(built, "platform")
    deck.wait_for_function("(id) => !!document.querySelector('[data-tellr-text^=\"' + id + '/\"]')", arg="platform")
    assert _marked(deck) == platform
    assert deck.evaluate("(s) => document.querySelector(s).textContent.trim()", PLATFORM_PNUM) != "", \
        "the platform topic's page number has text, so leaving it out is a choice"
    assert deck.evaluate("(s) => document.querySelector(s).hasAttribute('data-tellr-text')", PLATFORM_PNUM) is False
    # Task 16e rule 1: a docs link's label is typed like any slide text, under its as-built id
    assert deck.evaluate("(s) => document.querySelector(s).getAttribute('data-tellr-text')", DOCS_LINK) == \
        _path_of(deck, DOCS_LINK)
    assert all(not k.startswith("title/") for k in _marked(deck))

    # off: the class and every mark go
    page.evaluate("window.__cmd({cmd: 'text-edit', value: false})")
    deck.wait_for_function("() => !document.documentElement.classList.contains('tellr-text-on')")
    assert _marked(deck) == {}
    assert deck.evaluate("document.querySelectorAll('[contenteditable]').length") == 0


def test_ids_stay_the_as_built_paths_when_nodes_are_added_after_boot(server, context):
    """Paths are taken once, at boot, on the section as built: a node added later (as the kit or another patch may
    add one) shifts no id, and has no id of its own."""
    page, deck = _host(server, context)
    deck.evaluate("() => { var sec = document.querySelector('section[data-slide-id=\"title\"]');"
                  " var add = document.createElement('div'); add.className = 'mk-added'; add.textContent = 'MK-ADDED';"
                  " sec.insertBefore(add, sec.firstElementChild); }")
    assert _path_of(deck, TITLE_RUN) == "title/1.1.0", "the run's place in the DOM has moved"
    _edit_on(page, deck)
    deck.wait_for_function("(s) => document.querySelector(s).hasAttribute('data-tellr-text')", arg=TITLE_RUN)
    assert deck.evaluate("(s) => document.querySelector(s).getAttribute('data-tellr-text')", TITLE_RUN) == TITLE_RUN_ID
    assert deck.evaluate("document.querySelector('.mk-added').hasAttribute('data-tellr-text')") is False
    _start_typing(page, deck, TITLE_RUN)
    _caret_to_end(deck)
    page.keyboard.type(" MK-SHIFTED")
    page.keyboard.press("Enter")
    _wait_typing_off(page, 1)
    _round_trip(page)
    assert [(e["id"], e["old"], e["text"]) for e in _edits(page)] == [
        (TITLE_RUN_ID, TITLE_RUN_TEXT, TITLE_RUN_TEXT + " MK-SHIFTED")]
    assert deck.evaluate("document.querySelector('.mk-added').textContent") == "MK-ADDED"


def test_hovering_an_editable_element_outlines_it_with_a_text_cursor_and_moves_nothing(server, context):
    page, deck = _host(server, context)
    look = ("(s) => { var el = document.querySelector(s), cs = getComputedStyle(el), r = el.getBoundingClientRect();"
            " return {outline: cs.outlineStyle, cursor: cs.cursor, border: [cs.borderTopWidth, cs.borderRightWidth,"
            " cs.borderBottomWidth, cs.borderLeftWidth, cs.borderTopStyle], box: [r.x, r.y, r.width, r.height]}; }")
    deck.evaluate("() => document.fonts ? document.fonts.ready.then(function () { return true; }) : true")
    page.wait_for_timeout(800)                       # the kit's own entrance transitions have settled
    _edit_on(page, deck)
    page.mouse.move(2, 2)
    page.wait_for_timeout(200)
    plain = deck.evaluate(look, TITLE_RUN)
    assert plain["outline"] == "none", "no outline until the pointer is over it"
    deck.locator(TITLE_RUN).hover()
    page.wait_for_timeout(200)
    hovered = deck.evaluate(look, TITLE_RUN)
    assert hovered["outline"] != "none", "an outline shows what can be typed in"
    assert hovered["cursor"] == "text"
    assert hovered["border"] == plain["border"], "never a border"
    assert hovered["box"] == plain["box"], "the layout does not move"


# --- typing --------------------------------------------------------------------------------------------------------


def test_clicking_a_headline_run_starts_typing_without_moving_the_deck(server, context):
    page, deck = _host(server, context)
    assert _topic(deck)[:2] == (0, "title")
    _edit_on(page, deck)
    _start_typing(page, deck, TITLE_RUN)
    _round_trip(page)
    assert _topic(deck)[:2] == (0, "title"), "the click never reached the deck (builds off: a click advances)"
    assert _editable_state(deck, TITLE_RUN) == {"ce": "plaintext-only", "is": True, "focused": True,
                                                "caretInside": True, "count": 1}
    assert _ours(page) == [TYPING_ON], "one typing report, exactly its fields"


def test_typing_then_enter_posts_one_edit_with_html_it_s_own_text_and_the_typed_text(server, context):
    page, deck = _host(server, context)
    _edit_on(page, deck)
    _start_typing(page, deck, TITLE_RUN)
    _caret_to_end(deck)
    page.keyboard.type(" MK-TYPED")
    page.keyboard.press("Enter")
    _wait_typing_off(page, 1)
    page.wait_for_timeout(300)
    _round_trip(page)
    edit = {"type": "htmlit:text-edit", "version": 1, "id": TITLE_RUN_ID, "old": TITLE_RUN_TEXT,
            "before": TITLE_RUN_TEXT, "text": TITLE_RUN_TEXT + " MK-TYPED"}
    assert htmlit_deck._TEXT_ID.fullmatch(edit["id"])
    assert _ours(page) == [TYPING_ON, edit, TYPING_OFF], "typing brackets exactly one edit; Enter then blur is one"
    assert _text(deck, TITLE_RUN) == TITLE_RUN_TEXT + " MK-TYPED", "Enter inserts no line break"
    state = _editable_state(deck, TITLE_RUN)
    assert state["ce"] is None and state["count"] == 0
    assert _topic(deck)[:2] == (0, "title"), "Enter never reached the deck"
    assert _editing(deck), "editing stays on for the next element"


def test_a_card_value_deep_in_a_build_topic_posts_its_text_collapsed(server, context):
    """The card's source text holds a no-break space: old, before and text are all collapsed, so it is a space."""
    page, deck = _host(server, context)
    _edit_on(page, deck)
    _goto(page, deck, "story")
    assert deck.evaluate("document.querySelectorAll('section[data-slide-id=\"story\"] .step[data-b]').length") > 0, \
        "fixture drift: the story topic has builds"
    deck.wait_for_function("(s) => document.querySelector(s).getAttribute('data-tellr-text') !== null", arg=STORY_CARD)
    assert deck.evaluate("(s) => document.querySelector(s).getAttribute('data-tellr-text')", STORY_CARD) == STORY_CARD_ID
    _start_typing(page, deck, STORY_CARD)
    _caret_to_end(deck)
    page.keyboard.type(" MK-CARD")
    page.keyboard.press("Enter")
    _wait_typing_off(page, 1)
    _round_trip(page)
    assert _edits(page) == [{"type": "htmlit:text-edit", "version": 1, "id": STORY_CARD_ID, "old": STORY_CARD_TEXT,
                             "before": STORY_CARD_TEXT, "text": STORY_CARD_TEXT + " MK-CARD"}]
    assert _topic(deck)[:2] == (3, "story")


def test_a_second_edit_posts_html_it_s_own_text_as_old_and_the_last_text_as_before(server, context):
    page, deck = _host(server, context)
    _edit_on(page, deck)
    for n, suffix in enumerate((" MK-ONE", " MK-TWO"), start=1):
        _start_typing(page, deck, TITLE_RUN)
        _caret_to_end(deck)
        page.keyboard.type(suffix)
        page.keyboard.press("Enter")
        _wait_typing_off(page, n)
    _round_trip(page)
    assert [(e["old"], e["before"], e["text"]) for e in _edits(page)] == [
        (TITLE_RUN_TEXT, TITLE_RUN_TEXT, TITLE_RUN_TEXT + " MK-ONE"),
        (TITLE_RUN_TEXT, TITLE_RUN_TEXT + " MK-ONE", TITLE_RUN_TEXT + " MK-ONE MK-TWO"),
    ]


def test_escape_puts_back_the_exact_text_and_posts_no_edit(server, context):
    page, deck = _host(server, context)
    _edit_on(page, deck)
    _goto(page, deck, "story")
    raw = _text(deck, STORY_CARD)
    assert raw == "After valve surgery"
    deck.wait_for_function("(s) => document.querySelector(s).hasAttribute('data-tellr-text')", arg=STORY_CARD)
    _start_typing(page, deck, STORY_CARD)
    _caret_to_end(deck)
    page.keyboard.type(" MK-GONE")
    assert collapse(_text(deck, STORY_CARD)) == STORY_CARD_TEXT + " MK-GONE", "the typing reached the element"
    page.keyboard.press("Escape")
    _wait_typing_off(page, 1)
    page.wait_for_timeout(300)
    _round_trip(page)
    assert _text(deck, STORY_CARD) == raw, "the exact text from when typing began, no-break space and all"
    assert _ours(page) == [TYPING_ON, TYPING_OFF]
    assert _editable_state(deck, STORY_CARD)["count"] == 0
    assert _topic(deck)[:2] == (3, "story")


def test_keys_while_typing_never_move_the_deck(server, context):
    page, deck = _host(server, context)
    _edit_on(page, deck)
    _start_typing(page, deck, TITLE_RUN)
    at = _topic(deck)
    for key in ("ArrowRight", "ArrowDown", "PageDown", "ArrowLeft", "ArrowUp", "PageUp", "Space", "n", "t"):
        page.keyboard.press(key)
    page.wait_for_timeout(300)
    assert _topic(deck) == at, "no key reached the deck"
    assert deck.evaluate("document.documentElement.getAttribute('data-theme')") != "dark", "T did not flip the theme"
    assert _editable_state(deck, TITLE_RUN)["focused"], "still typing"
    page.keyboard.press("Escape")
    _wait_typing_off(page, 1)

    # control: with no one typing, ArrowRight moves the deck (builds off: to the next topic)
    deck.evaluate("() => { if (document.activeElement && document.activeElement.blur) document.activeElement.blur(); }")
    page.keyboard.press("ArrowRight")
    deck.wait_for_function("() => HTMLIT_DECK.getState().topic === 1")


def test_a_wheel_while_typing_posts_no_wheel(server, context):
    page, deck = _host(server, context)
    _edit_on(page, deck)
    _start_typing(page, deck, TITLE_RUN)
    slide = deck.locator("section.slide.active")
    _wheel_over(page, slide, 120, seen_in=deck)
    _wheel_over(page, deck.locator(TITLE_RUN), -120, seen_in=deck)
    page.wait_for_timeout(400)
    _round_trip(page)
    assert _posted(page, "htmlit:wheel") == [], "the wheel never pages while someone types"
    assert _topic(deck)[:2] == (0, "title")

    # control: once typing ends, the same wheel is reported
    page.keyboard.press("Escape")
    _wait_typing_off(page, 1)
    deck.evaluate("() => { if (document.activeElement && document.activeElement.blur) document.activeElement.blur(); }")
    _wheel_over(page, slide, 120)
    page.wait_for_function("() => window.__log.some(function (m) { return m.type === 'htmlit:wheel'; })")


def test_a_click_elsewhere_commits_and_does_not_move_the_deck(server, context):
    page, deck = _host(server, context)
    _edit_on(page, deck)
    _start_typing(page, deck, TITLE_RUN)
    _caret_to_end(deck)
    page.keyboard.type(" MK-AWAY")
    # the headline's own area off its words: the click lands on the h1, which is not text (Test edit, Task 16e: the
    # lead's words are a typed run now, rule 3, so the click that commits lands beside them, not on them)
    page.mouse.click(*_h1_off_words_point(page, deck))
    _wait_typing_off(page, 1)
    page.wait_for_timeout(300)
    _round_trip(page)
    assert _ours(page) == [TYPING_ON, {"type": "htmlit:text-edit", "version": 1, "id": TITLE_RUN_ID,
                                       "old": TITLE_RUN_TEXT, "before": TITLE_RUN_TEXT,
                                       "text": TITLE_RUN_TEXT + " MK-AWAY"}, TYPING_OFF]
    assert _topic(deck)[:2] == (0, "title"), "the committing click never reached the deck"
    assert _editable_state(deck, TITLE_RUN)["count"] == 0


def test_a_click_inside_the_element_being_typed_in_keeps_typing(server, context):
    page, deck = _host(server, context)
    _edit_on(page, deck)
    _start_typing(page, deck, TITLE_RUN)
    box = deck.locator(TITLE_RUN).bounding_box()
    page.mouse.click(box["x"] + 3, box["y"] + box["height"] / 2)
    page.wait_for_timeout(300)
    _round_trip(page)
    assert _ours(page) == [TYPING_ON], "no commit, no second typing report"
    assert _editable_state(deck, TITLE_RUN)["focused"]
    assert _topic(deck)[:2] == (0, "title")


def test_a_click_on_another_editable_element_commits_the_first(server, context):
    page, deck = _host(server, context)
    _edit_on(page, deck)
    _start_typing(page, deck, TITLE_EYEBROW)
    eyebrow = collapse(_text(deck, TITLE_EYEBROW))
    _caret_to_end(deck)
    page.keyboard.type(" MK-FIRST")
    deck.locator(TITLE_RUN).click()
    deck.wait_for_function("(s) => document.activeElement === document.querySelector(s)", arg=TITLE_RUN)
    page.wait_for_timeout(300)
    _round_trip(page)
    assert _ours(page) == [
        TYPING_ON,
        {"type": "htmlit:text-edit", "version": 1, "id": TITLE_EYEBROW_ID, "old": eyebrow, "before": eyebrow,
         "text": eyebrow + " MK-FIRST"},
        TYPING_OFF,
        TYPING_ON,
    ]
    assert deck.evaluate("(s) => document.querySelector(s).getAttribute('contenteditable')", TITLE_EYEBROW) is None
    assert _editable_state(deck, TITLE_RUN) == {"ce": "plaintext-only", "is": True, "focused": True,
                                                "caretInside": True, "count": 1}, "one element at a time"
    assert _topic(deck)[:2] == (0, "title")


def test_with_editing_off_a_click_advances_the_deck_as_before(server, context):
    page, deck = _host(server, context)
    deck.locator(TITLE_RUN).click()
    deck.wait_for_function("() => HTMLIT_DECK.getState().topic === 1")
    _round_trip(page)
    assert _ours(page) == []

    # on, then off again: the same click advances again
    _goto(page, deck, "title")
    _edit_on(page, deck)
    page.evaluate("window.__cmd({cmd: 'text-edit', value: false})")
    deck.wait_for_function("() => !document.documentElement.classList.contains('tellr-text-on')")
    deck.locator(TITLE_RUN).click()
    deck.wait_for_function("() => HTMLIT_DECK.getState().topic === 1")
    _round_trip(page)
    assert _ours(page) == []
    assert deck.evaluate("document.querySelectorAll('[contenteditable]').length") == 0


def test_text_edit_false_while_typing_commits_as_blur_does(server, context):
    page, deck = _host(server, context)
    _edit_on(page, deck)
    _start_typing(page, deck, TITLE_RUN)
    _caret_to_end(deck)
    page.keyboard.type(" MK-OFF")
    page.evaluate("window.__cmd({cmd: 'text-edit', value: false})")
    _wait_typing_off(page, 1)
    _round_trip(page)
    assert [m.get("text") for m in _edits(page)] == [TITLE_RUN_TEXT + " MK-OFF"]
    assert not _editing(deck) and _marked(deck) == {}
    assert deck.evaluate("document.querySelectorAll('[contenteditable]').length") == 0


def test_the_notes_and_a_page_number_are_never_made_editable_and_a_docs_link_label_is(server, context):
    page, deck = _host(server, context)
    _edit_on(page, deck)
    page.evaluate("window.__cmd({cmd: 'notes'})")
    notes = deck.locator(NOTES_P)
    notes.wait_for(state="visible")
    assert notes.evaluate("(el) => el.children.length === 0 && el.textContent.trim() !== ''"), \
        "a notes paragraph would otherwise qualify"
    notes.click()
    page.wait_for_timeout(300)
    _round_trip(page)
    assert notes.evaluate("(el) => el.hasAttribute('contenteditable') || el.hasAttribute('data-tellr-text')") is False
    assert _ours(page) == []

    page.evaluate("window.__cmd({cmd: 'notes'})")
    _goto(page, deck, "platform")
    deck.wait_for_function("() => !!document.querySelector('section.slide.active [data-tellr-text]')")
    assert deck.evaluate("(s) => { var el = document.querySelector(s);"
                         " return el.hasAttribute('data-tellr-text') || el.hasAttribute('contenteditable'); }",
                         PLATFORM_PNUM) is False
    # Task 16e rule 1 (Test edit: the docs link was never editable): its label carries its typing mark
    assert deck.evaluate("(s) => document.querySelector(s).getAttribute('data-tellr-text')", DOCS_LINK) == \
        _path_of(deck, DOCS_LINK)
    # a click on the page number is not a click on typed text (the link is left alone: it opens a new tab)
    deck.locator(PLATFORM_PNUM).click()
    page.wait_for_timeout(300)
    _round_trip(page)
    assert deck.evaluate("(s) => document.querySelector(s).hasAttribute('contenteditable')", PLATFORM_PNUM) is False
    assert _ours(page) == []


def test_an_empty_commit_posts_an_empty_text_and_shows_html_it_s_own_text(server, context):
    page, deck = _host(server, context)
    _edit_on(page, deck)
    _start_typing(page, deck, TITLE_RUN)
    _caret_to_end(deck)
    page.keyboard.type(" X")
    page.keyboard.press("Enter")
    _wait_typing_off(page, 1)

    _start_typing(page, deck, TITLE_RUN)
    _caret_to_end(deck)
    for _ in range(len(TITLE_RUN_TEXT + " X") + 3):
        page.keyboard.press("Backspace")
    assert collapse(_text(deck, TITLE_RUN)) == "", "every character was deleted"
    page.keyboard.press("Enter")
    _wait_typing_off(page, 2)
    _round_trip(page)
    assert _edits(page)[-1] == {"type": "htmlit:text-edit", "version": 1, "id": TITLE_RUN_ID, "old": TITLE_RUN_TEXT,
                                "before": TITLE_RUN_TEXT + " X", "text": ""}
    assert len(_edits(page)) == 2
    assert _text(deck, TITLE_RUN) == TITLE_RUN_TEXT, "html-it's own text again"
    assert deck.evaluate("(s) => document.querySelector(s).children.length", TITLE_RUN) == 0


def test_a_long_text_is_cut_at_2000_characters(server, context):
    page, deck = _host(server, context)
    _edit_on(page, deck)
    _start_typing(page, deck, TITLE_RUN)
    _caret_to_end(deck)
    long = " " + "MK-LONG " * 300                     # 2401 characters after the run's own text
    page.keyboard.insert_text(long)
    page.keyboard.press("Enter")
    _wait_typing_off(page, 1)
    _round_trip(page)
    [edit] = _edits(page)
    expected = collapse(TITLE_RUN_TEXT + long)[:2000]
    assert len(expected) == 2000
    assert edit["text"] == expected
    assert collapse(_text(deck, TITLE_RUN)) == expected, "the slide shows what was posted"


# --- the host's text command ---------------------------------------------------------------------------------------


def test_the_text_command_sets_text_in_place_and_an_empty_text_puts_html_it_s_own_back(server, context):
    page, deck = _host(server, context)
    h1_html = deck.evaluate("(s) => document.querySelector(s).innerHTML", TITLE_H1)
    page.evaluate("(id) => window.__cmd({cmd: 'text', id: id, text: 'MK-SET'})", TITLE_RUN_ID)
    deck.wait_for_function("(s) => document.querySelector(s).textContent === 'MK-SET'", arg=TITLE_RUN)
    # a topic that is not on screen
    page.evaluate("(id) => window.__cmd({cmd: 'text', id: id, text: 'MK-CARD-SET'})", STORY_CARD_ID)
    deck.wait_for_function("(s) => document.querySelector(s).textContent === 'MK-CARD-SET'", arg=STORY_CARD)
    assert _topic(deck)[:2] == (0, "title"), "setting text moves nothing"

    # an element with element children, a path that is not there, and wrong field types: nothing
    for bad in (f"{{cmd: 'text', id: '{TITLE_H1_ID}', text: 'MK-H1'}}", "{cmd: 'text', id: 'title/9.9', text: 'MK'}",
                "{cmd: 'text', id: 'no-such-topic/0', text: 'MK'}", f"{{cmd: 'text', id: '{TITLE_RUN_ID}', text: 5}}",
                f"{{cmd: 'text', id: ['{TITLE_RUN_ID}'], text: 'MK-X'}}", f"{{cmd: 'text', id: '{TITLE_RUN_ID}'}}",
                "{cmd: 'text', text: 'MK-X'}"):
        page.evaluate(f"window.__cmd({bad})")
    _round_trip(page)
    assert deck.evaluate("(s) => document.querySelector(s).innerHTML", TITLE_H1).replace(
        "MK-SET", TITLE_RUN_TEXT) == h1_html
    assert _text(deck, TITLE_RUN) == "MK-SET"

    page.evaluate("(id) => window.__cmd({cmd: 'text', id: id, text: ''})", TITLE_RUN_ID)
    deck.wait_for_function("(s) => document.querySelector(s).textContent === 'to a plan'", arg=TITLE_RUN)
    page.evaluate("(id) => window.__cmd({cmd: 'text', id: id, text: ''})", STORY_CARD_ID)
    deck.wait_for_function("(s) => document.querySelector(s).textContent.replace(/\\s+/g, ' ') === 'After valve surgery'",
                           arg=STORY_CARD)
    _round_trip(page)
    assert _ours(page) == [], "a host command posts no edit"


def test_commands_from_a_non_parent_window_or_of_another_type_change_nothing(server, context):
    page, deck = _host(server, context)
    # the deck's own window posting to itself
    deck.evaluate("() => window.postMessage({type: 'htmlit:host-cmd', cmd: 'text-edit', value: true}, '*')")
    deck.evaluate("(id) => window.postMessage({type: 'htmlit:host-cmd', cmd: 'text', id: id, text: 'MK-SELF'}, '*')",
                  TITLE_RUN_ID)
    # a sibling frame on the host's origin
    page.evaluate(
        "(id) => { var s = document.createElement('iframe'); s.id = 'mk-sibling'; document.body.appendChild(s);"
        " var w = s.contentWindow; w.__id = id; var sc = w.document.createElement('script');"
        " sc.textContent = \"var d = parent.document.querySelector('iframe[name=" + FRAME_NAME + "]')"
        ".contentWindow; d.postMessage({type: 'htmlit:host-cmd', cmd: 'text-edit', value: true}, '*');"
        " d.postMessage({type: 'htmlit:host-cmd', cmd: 'text', id: window.__id, text: 'MK-SIBLING'}, '*');"
        " window.__posted = true;\"; w.document.body.appendChild(sc); return w.__posted === true; }",
        TITLE_RUN_ID)
    assert page.evaluate("document.getElementById('mk-sibling').contentWindow.__posted") is True
    # the parent, with another type, and with a value that is not a boolean
    page.evaluate("window.__cmd({type: 'mk-other', cmd: 'text-edit', value: true})")
    page.evaluate("(id) => window.__cmd({type: 'mk-other', cmd: 'text', id: id, text: 'MK-OTHER'})", TITLE_RUN_ID)
    for bad in ("'true'", "1", "null"):
        page.evaluate(f"window.__cmd({{cmd: 'text-edit', value: {bad}}})")
    page.evaluate("window.__cmd({cmd: 'text-edit'})")
    _round_trip(page)
    page.wait_for_timeout(200)
    assert not _editing(deck) and _marked(deck) == {}
    assert _text(deck, TITLE_RUN) == TITLE_RUN_TEXT

    # control: the real host commands are heard
    page.evaluate("(id) => window.__cmd({cmd: 'text', id: id, text: 'MK-PARENT'})", TITLE_RUN_ID)
    deck.wait_for_function("(s) => document.querySelector(s).textContent === 'MK-PARENT'", arg=TITLE_RUN)
    _edit_on(page, deck)


def test_a_deck_opened_on_its_own_or_as_a_preview_takes_no_editing_and_posts_nothing(server, context):
    # on its own (its parent is itself): even its own text-edit command does nothing
    alone = context.new_page()
    alone.goto(server + f"/api/sessions/{SESSION}/htmlit/deck.html?v=1&builds=off", wait_until="domcontentloaded")
    alone.wait_for_function("() => !!window.HTMLIT_DECK")
    alone.evaluate("() => { window.__posted = []; window.addEventListener('message', function (e) {"
                   " if (e.data && /^htmlit:(typing|text-edit)$/.test(e.data.type)) window.__posted.push(e.data); });"
                   " window.postMessage({type: 'htmlit:host-cmd', cmd: 'state'}, '*');"
                   " window.postMessage({type: 'htmlit:host-cmd', cmd: 'text-edit', value: true}, '*'); }")
    alone.wait_for_timeout(300)
    assert alone.evaluate("document.documentElement.classList.contains('tellr-text-on')") is False
    alone.locator(TITLE_RUN).click()
    alone.wait_for_timeout(300)
    assert alone.evaluate("(s) => document.querySelector(s).hasAttribute('contenteditable')", TITLE_RUN) is False
    assert alone.evaluate("window.__posted") == []

    # an ?embed=1 preview, framed by the host, which asks and turns editing on
    page, deck = _host(server, context, "?embed=1", answered=False)
    assert deck.evaluate("document.documentElement.classList.contains('embed')")
    page.evaluate("window.__cmd({cmd: 'state'})")
    page.evaluate("window.__cmd({cmd: 'text-edit', value: true})")
    page.wait_for_timeout(400)
    assert not _editing(deck) and _marked(deck) == {}
    assert _ours(page) == []


def test_before_the_host_asks_the_deck_posts_no_typing_or_edit(server, context):
    page, deck = _host(server, context, "?ask=0", answered=False)
    page.evaluate("window.__cmd({cmd: 'text-edit', value: true})")
    page.wait_for_timeout(300)
    if _editing(deck):
        deck.locator(TITLE_RUN).click()
        _caret_to_end(deck)
        page.keyboard.type(" MK-EARLY")
        page.keyboard.press("Enter")
    page.wait_for_timeout(400)
    assert _ours(page) == [], "nothing is posted to the parent before it asks"

    # control: once the host asks, a typing session is reported
    page.evaluate("window.__cmd({cmd: 'state'})")
    page.wait_for_function("() => window.__log.some(function (m) { return m.type === 'htmlit:host-state'; })")
    page.evaluate("window.__cmd({cmd: 'text-edit', value: false})")
    page.evaluate("(id) => window.__cmd({cmd: 'text', id: id, text: ''})", TITLE_RUN_ID)
    _edit_on(page, deck)
    _start_typing(page, deck, TITLE_RUN)
    assert _ours(page) == [TYPING_ON]


# --- builds on (PLAN-CORRECTIONS Addendum (Task 2b)) ----------------------------------------------------------------


def test_text_edit_true_on_a_deck_with_builds_on_is_refused(server, context):
    page, deck = _host(server, context, "?builds=on")
    assert deck.evaluate("document.body.classList.contains('builds-off')") is False, "this frame has builds on"
    page.evaluate("window.__cmd({cmd: 'text-edit', value: true})")
    _round_trip(page)
    page.wait_for_timeout(200)
    assert not _editing(deck) and _marked(deck) == {}
    deck.locator(TITLE_RUN).click()
    page.wait_for_timeout(300)
    _round_trip(page)
    assert deck.evaluate("document.querySelectorAll('[contenteditable]').length") == 0
    assert _ours(page) == []

    # control: with builds off, the same command turns editing on
    page.evaluate("window.__cmd({cmd: 'builds', value: false})")
    deck.wait_for_function("() => document.body.classList.contains('builds-off')")
    _edit_on(page, deck)


def test_turning_builds_on_while_typing_commits_and_turns_editing_off(server, context):
    page, deck = _host(server, context)
    _edit_on(page, deck)
    _start_typing(page, deck, TITLE_RUN)
    _caret_to_end(deck)
    page.keyboard.type(" MK-BUILDS")
    page.evaluate("window.__cmd({cmd: 'builds', value: true})")
    deck.wait_for_function("() => !document.body.classList.contains('builds-off')")
    _wait_typing_off(page, 1)
    deck.wait_for_function("() => !document.documentElement.classList.contains('tellr-text-on')")
    _round_trip(page)
    assert _ours(page) == [TYPING_ON, {"type": "htmlit:text-edit", "version": 1, "id": TITLE_RUN_ID,
                                       "old": TITLE_RUN_TEXT, "before": TITLE_RUN_TEXT,
                                       "text": TITLE_RUN_TEXT + " MK-BUILDS"}, TYPING_OFF]
    assert _marked(deck) == {}
    assert deck.evaluate("document.querySelectorAll('[contenteditable]').length") == 0
    # and the deck refuses to turn it back on while builds are on
    page.evaluate("window.__cmd({cmd: 'text-edit', value: true})")
    _round_trip(page)
    assert not _editing(deck)


# --- boot apply: a stored edit, in every context ---------------------------------------------------------------------


def _stored_story(built: str) -> dict:
    """The demo story with four stored edits: two whose element still holds old, one whose old no longer matches,
    and one whose element has element children. Plus one whose path is not there."""
    title_h1 = _elements(built)[TITLE_H1_ID]
    story = htmlit_deck.with_text(STORY, TITLE_RUN_ID, TITLE_RUN_TEXT, "MK-BOOT-RUN")
    story = htmlit_deck.with_text(story, STORY_CARD_ID, STORY_CARD_TEXT, "MK-BOOT-CARD")
    story = htmlit_deck.with_text(story, TITLE_EYEBROW_ID, "MK not the eyebrow's text", "MK-BOOT-WRONG")
    story = htmlit_deck.with_text(story, TITLE_H1_ID, collapse(title_h1["text"]), "MK-BOOT-H1")
    story = htmlit_deck.with_text(story, "title/9.9.9", "MK", "MK-BOOT-NOWHERE")
    assert len(htmlit_deck.texts(story)) == 5
    return story


def _assert_boot_applied(target, built: str) -> None:
    target.wait_for_function("(s) => document.querySelector(s).textContent === 'MK-BOOT-RUN'", arg=TITLE_RUN)
    assert _text(target, STORY_CARD) == "MK-BOOT-CARD", "old matched once collapsed (the no-break space)"
    assert collapse(_text(target, TITLE_EYEBROW)) == collapse(_elements(built)[TITLE_EYEBROW_ID]["text"]), \
        "a wrong old leaves html-it's own text"
    h1 = target.evaluate("(s) => { var el = document.querySelector(s);"
                         " return {kids: el.children.length, text: el.textContent}; }", TITLE_H1)
    assert h1["kids"] == 1 and "MK-BOOT-H1" not in h1["text"], "an element with element children is skipped"
    assert target.evaluate("(s) => document.querySelector(s).closest('h1').firstChild.nodeType", TITLE_RUN) == 3
    assert target.evaluate("!!window.HTMLIT_DECK"), "a path that is not there breaks nothing"


@pytest.mark.parametrize("where", ["frame", "alone", "embed", "topic-preview", "single-file"])
def test_a_stored_edit_shows_where_its_element_still_holds_old_in_every_context(where, server, context, built,
                                                                                 tmp_path):
    session = f"text-boot-{where}"
    story = _stored_story(built)
    _store(session, story)
    folder = f"/api/sessions/{session}/htmlit/"
    if where == "frame":
        page, target = _host(server, context, f"?session={session}")
    elif where == "embed":
        page, target = _host(server, context, f"?session={session}&embed=1", answered=False)
        assert target.evaluate("document.documentElement.classList.contains('embed')")
    elif where == "alone":
        target = context.new_page()
        target.goto(server + folder + "deck.html?v=1", wait_until="domcontentloaded")
    elif where == "topic-preview":
        target = context.new_page()
        target.goto(server + folder + "topics/title.html?v=1", wait_until="domcontentloaded")
        assert target.evaluate("document.documentElement.classList.contains('htmlit-capture')")
    else:
        htmlit_deck.clear_build_cache()
        try:
            body = htmlit_deck.render(story, htmlit_deck.SINGLE_FILE_NAME)
        finally:
            htmlit_deck.clear_build_cache()
        path = tmp_path / "download" / "Readmissions.html"
        path.parent.mkdir()
        path.write_text(body, encoding="utf-8")
        target = context.new_page()
        target.goto(path.resolve().as_uri())
        assert target.url.startswith("file://")
    target.wait_for_function("() => !!window.HTMLIT_DECK")
    _assert_boot_applied(target, built)


def test_an_edit_on_text_a_person_already_changed_posts_html_it_s_own_text_as_old(server, context):
    story = htmlit_deck.with_text(STORY, TITLE_RUN_ID, TITLE_RUN_TEXT, "MK-STORED")
    _store("text-own-old", story)
    page, deck = _host(server, context, "?session=text-own-old")
    assert _text(deck, TITLE_RUN) == "MK-STORED"
    _edit_on(page, deck)
    _start_typing(page, deck, TITLE_RUN)
    _caret_to_end(deck)
    page.keyboard.type(" MK-MORE")
    page.keyboard.press("Enter")
    _wait_typing_off(page, 1)
    _round_trip(page)
    assert _edits(page) == [{"type": "htmlit:text-edit", "version": 1, "id": TITLE_RUN_ID, "old": TITLE_RUN_TEXT,
                             "before": "MK-STORED", "text": "MK-STORED MK-MORE"}]


# --- the save-then-reload round trip ---------------------------------------------------------------------------------


def _type_an_edit(page, deck, selector: str, suffix: str, count: int) -> dict:
    deck.wait_for_function("(s) => document.querySelector(s).hasAttribute('data-tellr-text')", arg=selector)
    _start_typing(page, deck, selector)
    _caret_to_end(deck)
    page.keyboard.type(suffix)
    page.keyboard.press("Enter")
    _wait_typing_off(page, count)
    _round_trip(page)
    edits = _edits(page)
    assert len(edits) == count
    return edits[-1]


def _reload_and_check(server, context, posted: list, selectors: list, *, whitespace: bool, tag: str) -> None:
    """Save each posted edit exactly as the host received it, render, load the deck fresh in a new frame, and check
    each element (found by the same selector the test clicked) shows its text, and nothing else changed."""
    plain = copy.deepcopy(STORY)
    _store(f"rt-plain-{tag}", plain, whitespace=whitespace)
    saved = STORY
    for edit in posted:
        saved = htmlit_deck.with_text(saved, edit["id"], edit["old"], edit["text"])
    assert htmlit_deck.texts(saved) == {e["id"]: {"old": e["old"], "text": e["text"]} for e in posted}
    _store(f"rt-saved-{tag}", saved, whitespace=whitespace)

    page_a, before = _host(server, context, f"?session=rt-plain-{tag}")
    page_b, after = _host(server, context, f"?session=rt-saved-{tag}")
    for edit, selector in zip(posted, selectors):
        assert _text(after, selector) == edit["text"], f"{selector} does not show the saved text"
        assert _path_of(after, selector) == edit["id"], "the element at the id's path is the one the test clicked"
    plain_snapshot, saved_snapshot = _snapshot(before), _snapshot(after)
    assert set(plain_snapshot) == set(saved_snapshot)
    changed = {k for k in plain_snapshot if plain_snapshot[k] != saved_snapshot[k]}
    assert changed == {e["id"] for e in posted}, "no other element changed"

    # the reloaded deck finds the same element under the same id when editing is on
    _edit_on(page_b, after)
    assert after.evaluate("(s) => document.querySelector(s).getAttribute('data-tellr-text')", selectors[0]) == \
        posted[0]["id"]
    page_a.close()
    page_b.close()


def test_a_typed_edit_finds_its_element_after_a_reload(server, context):
    """A headline run, and a card's text deep in a build-bearing topic (its source text holds a no-break space)."""
    page, deck = _host(server, context)
    _edit_on(page, deck)
    first = _type_an_edit(page, deck, TITLE_RUN, " MK-RT-RUN", 1)
    _goto(page, deck, "story")
    second = _type_an_edit(page, deck, STORY_CARD, " MK-RT-CARD", 2)
    assert (first["id"], first["old"]) == (TITLE_RUN_ID, TITLE_RUN_TEXT)
    assert (second["id"], second["old"], second["text"]) == (STORY_CARD_ID, STORY_CARD_TEXT,
                                                             STORY_CARD_TEXT + " MK-RT-CARD")
    page.close()
    _reload_and_check(server, context, [first, second], [TITLE_RUN, STORY_CARD], whitespace=False, tag="nbsp")


def test_a_typed_edit_on_source_text_with_a_line_break_finds_its_element_after_a_reload(server, context):
    """The same round trip on a deck whose title accent run is ``to  a\\n          plan`` as built: the posted old is
    collapsed, the stored old is that, and the boot apply compares the collapsed element text with it."""
    _store("rt-ws-edit", copy.deepcopy(STORY), whitespace=True)
    page, deck = _host(server, context, "?session=rt-ws-edit")
    assert "\n" in _text(deck, TITLE_RUN), "the served deck holds the line break"
    _edit_on(page, deck)
    edit = _type_an_edit(page, deck, TITLE_RUN, " MK-RT-WS", 1)
    assert (edit["id"], edit["old"], edit["before"], edit["text"]) == (
        TITLE_RUN_ID, TITLE_RUN_TEXT, TITLE_RUN_TEXT, TITLE_RUN_TEXT + " MK-RT-WS")
    page.close()
    _reload_and_check(server, context, [edit], [TITLE_RUN], whitespace=True, tag="ws")
