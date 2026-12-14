"""Moving and resizing boxes on html-it slides (Task 9, the way #406 lays out Tellr slides), in a real browser:
box_layout.py's kit patch.

The gate (first): the kit as it is keeps a hand ``translate`` and ``width`` on a card through every build of a
build-bearing topic and back to settled, and at settled the card sits 40 canvas px right of where it sat with no
translate. It needs no patch. If it fails, the task parks.

What is pinned after the gate (task-9-constraints.md, read with PLAN-CORRECTIONS Addendum (Task 2b): box moves work
only with builds off):

* A box is an element with an as-built id (``<topic id>/<child-index path>``, Task 8's format, taken at boot) inside a
  section, not the section, not inside ``svg, .notes`` or the deck's controls, not ``a``/``button``, with a visible
  background or border. With ``{cmd:'layout-edit', value:true}`` (refused unless the host asked for ``state`` and builds
  are off) ``<html>`` has ``tellr-layout-on``; a box under the pointer shows a ``move`` cursor and an outline.
* A press inside a box selects it (one bottom-right handle, outside every section). Past 4 screen px it is a drag: the
  box moves by the pointer's offset / ``--fit``, rounded to whole canvas px, clamped inside the 1360x765 canvas. On
  release the following click is swallowed and the deck posts ``{type:'htmlit:layout-edit', version:1, id, before,
  styles}`` (each ``null`` when it holds none of ``translate``, ``width``, ``height``). A drag back to the start, a
  press under 4 px, and Escape during a drag post nothing; Escape puts the inline styles back exactly. A drag on the
  handle sets ``width`` and ``height`` (computed size at the press plus the offset / ``--fit``). A plain click inside a
  box never advances the deck while layout editing is on, but a click on typed text (``[data-tellr-text]``) still
  starts typing.
* ``{cmd:'layout', id, styles}`` sets a box's three properties (``null`` clears them) and is what the next ``before``
  reports. Commands are heard only from ``window.parent``, on the deck's own origin, typed ``htmlit:host-cmd``; nothing
  is posted before ``state``, unframed, or from ``?embed=1``. Builds turning on cancels a drag and turns editing off.
* Boot apply, in every context (Tellr's frame, alone, ``?embed=1``, the topic preview, the single file on ``file://``):
  each ``tellr-layout`` entry whose as-built id is a box gets its valid ``translate``/``width``/``height`` with
  ``style.setProperty``; anything else is skipped. The patch adds no node inside a section, so Task 8's ids hold.

Fixture facts (each asserted where used): in the demo deck the big picture's three cards are build steps that are
boxes (``.node``, a background and a border) at ``big-picture/1.0.0`` to ``1.0.2``; its hero (``big-picture/1.0``) and
eyebrow (``big-picture/0.0``) are not boxes; the signal card's value ``.v`` (``big-picture/1.0.1.0.1``) is typed text.
Its hero has ``--hz:1.0``, so a canvas px of translate is a canvas px on screen apart from the settled stage's own
``scale(1.02)``.

Task 16a (task-16a-constraints.md rule 22) reverses three of these rules, and the tests here say so where they change:
a box is now any *selectable* (rule 1: an element with an id that is not inline, not inside ``svg`` or the deck's
controls; no visible background or border needed), so the hero and the eyebrow are selectable and boot apply and the
``layout`` command set them; a move or resize is the pointer's offset over the element's *own* screen px per canvas px
(rule 5, ``_k``), not over ``--fit``, and snaps to other elements unless Alt is held (rule 8), so exact-value drags here
hold Alt; a resize keeps its opposite edge still on screen by also writing ``translate`` (rule 6), so a resize may post
``translate`` too. Multi-selection, the eight handles, nudges and snapping are pinned in
test_htmlit_hand_layout_browser.py.

Same rules as test_htmlit_text_edit_browser.py: the module skips unless ``SHARED_BROWSER_CDP`` (attach to the shared
headless browser, one new context per test, closed after it) or ``CI`` is set. The deck is a real built deck served by
Tellr's own routes through the real ``SecurityHeadersMiddleware``, so it runs with an opaque origin, as in Tellr. Every
CSP violation and every page error in a test's context fails that test. The host page frames ``deck.html`` with the
query read from ``HtmlitDeckFrame.tsx`` (``?v=1&builds=off``) and records every message the deck posts.
"""
from __future__ import annotations

import copy
import json
import math
import os
import pathlib
import threading
import time
from unittest import mock

import pytest
import uvicorn
from fastapi import FastAPI
from fastapi.responses import HTMLResponse

from src.api.middleware.security_headers import SecurityHeadersMiddleware
from src.api.routes import sessions as sessions_routes
from src.services import htmlit_deck
from tests.unit.test_htmlit_browser import (
    _REPORT_VIOLATIONS,
    _free_port,
    _is_violation,
    browser,  # noqa: F401  (fixture)
)
from tests.unit.test_htmlit_builds_present_browser import _tellr_query_template
from tests.unit.test_htmlit_text_edit_browser import _deck, _elements, _eligible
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
# Task 17a: the gate steps a hand translate through every one of html-it's own builds, so the deck is pinned to builds
# level On (Medium, the default, merges the big picture to two builds; test_htmlit_builds_medium_browser.py covers it).
STORY["deck"]["builds"] = {"level": "on"}
FRAME_NAME = "htmlit-deck"
FRAME_SANDBOX = "allow-scripts allow-popups allow-popups-to-escape-sandbox allow-modals allow-downloads"
SESSION = "box-layout-check"

# The gate's card: the big picture's signal card, a build step itself (the kit scales, blurs and hides it while the
# topic builds). The big picture's hero has --hz 1.0, so at settled a canvas px of translate is a canvas px on screen
# (the settled stage's own scale(1.02) aside, which the 1 px tolerance covers: 40 px shows as 40.8).
GATE_TOPIC = "big-picture"
GATE_CARD = 'section[data-slide-id="big-picture"] [data-build-id="bp-signal"]'

BP = 'section[data-slide-id="big-picture"]'
CARD = BP + ' [data-build-id="bp-signal"]'            # "The signal", the middle card
CARD_ID = "big-picture/1.0.1"
FIRST_CARD = BP + ' [data-build-id="bp-system"]'      # "The system", the left card
FIRST_CARD_ID = "big-picture/1.0.0"
CARD_VALUE = CARD + " .v"                               # "11% to 18%", typed text (Task 8)
CARD_VALUE_ID = "big-picture/1.0.1.0.1"
HERO = BP + " .hero"                                    # no background, no border: a selectable since Task 16a
HERO_ID = "big-picture/1.0"
EYEBROW = BP + " .eyebrow"
EYEBROW_ID = "big-picture/0.0"
CHART_DOT = CARD + " svg circle:nth-of-type(1)"         # inside the signal card's svg: never selectable
CHART_DOT_ID = "big-picture/1.0.1.0.3.1"
NOTES_HEAD = BP + " aside.notes h2"                      # inside the speaker notes: never selectable
NOTES_HEAD_ID = "big-picture/3.0"
STORY_CARD = 'section[data-slide-id="story"] [data-build-id="detail-2"]'
STORY_CARD_ID = "story/1.0.0.1"

LAYOUT_EDIT = "htmlit:layout-edit"
TYPING_ON = {"type": "htmlit:typing", "version": 1, "on": True}

# Sessions the server answers with a story set by a test; a story in _RAW is served with that raw text as its
# tellr-layout block (a block the server's own filter would never write).
STORIES: dict = {}
_RAW: dict = {}


# --- the host page and the server --------------------------------------------------------------------------------


def _host_page(query: str) -> str:
    """Tellr's frame, plus a recorder of everything the deck posts. ``?session=`` picks the stored story, ``?ask=0``
    skips the load-time state ask, ``?embed=1`` frames the deck as the presenter's preview does, ``?builds=on`` frames
    it without ``&builds=off``, ``?w=&h=`` sizes the frame (default 1360x765)."""
    return f"""<!doctype html><html><head><meta charset="utf-8"><title>Tellr host</title>
<style>html,body{{margin:0;padding:0}}</style></head><body>
<iframe name="{FRAME_NAME}" sandbox="{FRAME_SANDBOX}"
        allow="fullscreen; clipboard-write" style="display:block;width:1360px;height:765px;border:0"></iframe>
<script>
(function () {{
  var q = new URLSearchParams(location.search);
  var folder = '/api/sessions/' + (q.get('session') || '{SESSION}') + '/htmlit/';
  var frame = document.querySelector('iframe[name="{FRAME_NAME}"]');
  if (q.get('w')) frame.style.width = q.get('w') + 'px';
  if (q.get('h')) frame.style.height = q.get('h') + 'px';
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
def server(browser, frame_query):  # noqa: F811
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

    def load(session_id):
        return {"story": STORIES.get(session_id, STORY)}

    real_render = htmlit_deck.render

    def render(story, which):
        out = real_render(story, which)
        if which == "deck.html" and id(story) in _RAW:
            assert 'id="tellr-layout"' not in out
            at = out.index("</head>")
            out = out[:at] + f'<script type="application/json" id="tellr-layout">{_RAW[id(story)]}</script>' + out[at:]
        return out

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
            _RAW.clear()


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
    if answered:
        page.wait_for_function("() => window.__log.some(function (m) { return m.type === 'htmlit:host-state'; })")
    return page, deck


def _goto(page, deck, topic_id: str) -> None:
    page.evaluate("(id) => window.__cmd({cmd: 'goto', id: id})", topic_id)
    deck.wait_for_function("(id) => HTMLIT_DECK.getState().slideId === id", arg=topic_id)


def _settle(target) -> None:
    """Wait until no transition or animation is running (the shimmer on the headline accent runs forever, so only
    finite ones count), then once more after a beat, so a box is measured where it rests."""
    for _ in range(2):
        target.wait_for_function(
            "() => (document.fonts ? document.fonts.status === 'loaded' : true) && document.getAnimations().every("
            "function (a) { var t = a.effect && a.effect.getComputedTiming();"
            " return a.playState !== 'running' || !t || t.endTime === Infinity; })")
        target.wait_for_timeout(120)


def _fit(target) -> float:
    return target.evaluate("parseFloat(getComputedStyle(document.querySelector('.deck')).getPropertyValue('--fit'))"
                           " || 1")


def _inline(target, selector: str) -> dict:
    return target.evaluate(
        "(s) => { var st = document.querySelector(s).style;"
        " return {translate: st.getPropertyValue('translate'), width: st.getPropertyValue('width'),"
        " height: st.getPropertyValue('height')}; }", selector)


def _rect(target, selector: str) -> dict:
    return target.evaluate("(s) => { var r = document.querySelector(s).getBoundingClientRect();"
                           " return {x: r.x, y: r.y, w: r.width, h: r.height}; }", selector)


# --- the gate ------------------------------------------------------------------------------------------------------


def test_the_kit_keeps_a_hand_translate_through_every_build(server, context):
    """Builds on (the deck's own default without ``&builds=off``): set ``translate: 40px 0px`` and the card's own
    computed width inline on a card of a build-bearing topic, step through every build with the deck's own next and
    back, and the kit never rewrites either; at settled the card sits 40 canvas px right of where it sat settled with
    no translate, and keeps its width."""
    page, deck = _host(server, context, "?builds=on")
    assert deck.evaluate("document.body.classList.contains('builds-off')") is False, "this frame has builds on"
    _goto(page, deck, GATE_TOPIC)
    state = deck.evaluate("HTMLIT_DECK.getState()")
    last = deck.evaluate("(id) => { var s = document.querySelector('section[data-slide-id=\"' + id + '\"]');"
                         " return Math.max.apply(null, Array.prototype.map.call(s.querySelectorAll('.step[data-b]'),"
                         " function (e) { return Number(e.dataset.b) || 0; })); }", GATE_TOPIC)
    assert last >= 2, "fixture drift: the big picture builds in at least three steps"
    assert state["build"] == 0, f"the topic opens at its first build: {state}"
    card = deck.evaluate(
        "(s) => { var el = document.querySelector(s), cs = getComputedStyle(el);"
        " return {step: el.matches('.step[data-b]'), b: Number(el.dataset.b), bg: cs.backgroundColor,"
        " border: cs.borderTopWidth + ' ' + cs.borderTopStyle, zoom: getComputedStyle(el.parentElement).zoom}; }",
        GATE_CARD)
    assert card["step"] and card["b"] == 1, f"fixture drift: the signal card is build step 1: {card}"
    assert card["bg"] not in ("rgba(0, 0, 0, 0)", "transparent") or not card["border"].startswith("0px"), \
        f"the card has a visible background or border: {card}"

    def walk_to_settled() -> list:
        seen = []
        while not deck.evaluate("HTMLIT_DECK.getState().settled"):
            deck.evaluate("HTMLIT_DECK.next()")
            _settle(deck)
            seen.append(deck.evaluate("HTMLIT_DECK.getState()"))
            assert seen[-1]["slideId"] == GATE_TOPIC, f"next left the topic: {seen}"
            assert len(seen) <= last + 1, f"never settled: {seen}"
        return seen

    # where the card rests at settled with no hand layout
    walk_to_settled()
    assert _inline(deck, GATE_CARD) == {"translate": "", "width": "", "height": ""}, "the kit sets none of the three"
    plain = _rect(deck, GATE_CARD)
    width = deck.evaluate("(s) => getComputedStyle(document.querySelector(s)).width", GATE_CARD)
    assert width.endswith("px") and float(width[:-2]) > 50, width

    # back to the first build, then the hand layout
    while deck.evaluate("HTMLIT_DECK.getState().build") != 0:
        deck.evaluate("HTMLIT_DECK.prev()")
    _settle(deck)
    assert deck.evaluate("HTMLIT_DECK.getState().slideId") == GATE_TOPIC
    deck.evaluate("([s, w]) => { var el = document.querySelector(s); el.style.translate = '40px 0px';"
                  " el.style.width = w; }", [GATE_CARD, width])
    # the browser's own serialization of what was set (it writes "40px 0px" as "40px"): this is the baseline
    want = _inline(deck, GATE_CARD)
    assert want == {"translate": "40px", "width": width, "height": ""}, want
    assert deck.evaluate("(s) => getComputedStyle(document.querySelector(s)).translate", GATE_CARD) == "40px"

    # every build, forward to settled: the kit's spotlight, recede and hide never rewrite the inline values
    builds = []
    while True:
        state = deck.evaluate("HTMLIT_DECK.getState()")
        builds.append("settled" if state["settled"] else state["build"])
        assert _inline(deck, GATE_CARD) == want, f"at build {builds[-1]} the kit changed the hand layout"
        if state["settled"]:
            break
        deck.evaluate("HTMLIT_DECK.next()")
        _settle(deck)
        assert deck.evaluate("HTMLIT_DECK.getState().slideId") == GATE_TOPIC
    assert builds == list(range(last + 1)) + ["settled"], builds

    # back through every build, and forward to settled again
    while deck.evaluate("HTMLIT_DECK.getState().build") != 0:
        deck.evaluate("HTMLIT_DECK.prev()")
        _settle(deck)
        assert _inline(deck, GATE_CARD) == want, "stepping back changed the hand layout"
    walk_to_settled()
    assert _inline(deck, GATE_CARD) == want

    fit = _fit(deck)
    assert 0.5 < fit < 1.01, fit
    moved = _rect(deck, GATE_CARD)
    dx, dy = (moved["x"] - plain["x"]) / fit, (moved["y"] - plain["y"]) / fit
    assert abs(dx - 40) <= 1, f"the card moved {dx:.2f} canvas px, not 40 (fit {fit})"
    assert abs(dy) <= 1, f"the card moved {dy:.2f} canvas px down"
    assert abs(moved["w"] - plain["w"]) <= 1, "the hand width holds the card's width"


# --- after the gate: fixture facts and helpers -------------------------------------------------------------------


@pytest.fixture(scope="module")
def built():
    """The demo deck as built, and the fixture facts the tests rely on."""
    deck_html = _deck(STORY)
    elements = _elements(deck_html)
    for eid in (CARD_ID, FIRST_CARD_ID, HERO_ID, STORY_CARD_ID):
        assert eid in elements and elements[eid]["leaf"] is False, f"fixture drift: {eid}"
    assert elements[CARD_VALUE_ID]["eligible"], "fixture drift: the signal card's value is typed text"
    assert elements[EYEBROW_ID]["eligible"], "fixture drift: the eyebrow"
    return deck_html


def _jsround(value: float) -> int:
    """JavaScript's Math.round."""
    return int(math.floor(value + 0.5))


def _as_set(target, prop: str, value: str) -> str:
    """What the browser reads back from an inline ``prop: value`` (it writes ``40px 0px`` as ``40px``)."""
    return target.evaluate("([p, v]) => { var d = document.createElement('div'); d.style.setProperty(p, v);"
                           " return d.style.getPropertyValue(p); }", [prop, value])


def _round_trip(page) -> None:
    """Ask the deck for its state and wait for the answer, so every message sent or posted before has landed."""
    count = page.evaluate("window.__log.filter(function (m) { return m.type === 'htmlit:host-state'; }).length")
    page.evaluate("window.__cmd({cmd: 'state'})")
    page.wait_for_function(
        "(n) => window.__log.filter(function (m) { return m.type === 'htmlit:host-state'; }).length > n", arg=count)
    page.wait_for_timeout(200)


def _posted(page, kind: str) -> list:
    return page.evaluate("(t) => window.__log.filter(function (m) { return m.type === t; })", kind)


def _moves(page) -> list:
    return _posted(page, LAYOUT_EDIT)


def _ours(page) -> list:
    """The deck's layout, typing and text edit messages, in the order the host received them."""
    return page.evaluate("window.__log.filter(function (m) { return m.type === 'htmlit:layout-edit'"
                         " || m.type === 'htmlit:typing' || m.type === 'htmlit:text-edit'; })")


def _where(deck) -> tuple:
    state = deck.evaluate("HTMLIT_DECK.getState()")
    return state["topic"], state["slideId"], state["build"], state["settled"]


def _layout_editing(deck) -> bool:
    return deck.evaluate("document.documentElement.classList.contains('tellr-layout-on')")


def _layout_on(page, deck) -> None:
    page.evaluate("window.__cmd({cmd: 'layout-edit', value: true})")
    deck.wait_for_function("() => document.documentElement.classList.contains('tellr-layout-on')")


def _layout_off(page, deck) -> None:
    page.evaluate("window.__cmd({cmd: 'layout-edit', value: false})")
    deck.wait_for_function("() => !document.documentElement.classList.contains('tellr-layout-on')")


def _ready(page, deck, topic: str = "big-picture", *, on: bool = True) -> None:
    _goto(page, deck, topic)
    _settle(deck)
    if on:
        _layout_on(page, deck)


def _frame_xy(page) -> tuple:
    box = page.locator(f'iframe[name="{FRAME_NAME}"]').bounding_box()
    return box["x"], box["y"]


def _at(page, deck, selector: str, where: str = "pad") -> tuple:
    """A page point on an element, in whole px: ``pad`` is in its left padding, halfway down (the press hits the box
    itself); ``center`` is its middle (the press hits it or a child)."""
    fx, fy = _frame_xy(page)
    r = _rect(deck, selector)
    x, y = (r["x"] + 10, r["y"] + r["h"] / 2) if where == "pad" else (r["x"] + r["w"] / 2, r["y"] + r["h"] / 2)
    px, py = round(fx + x), round(fy + y)
    hit = deck.evaluate("([s, x, y, exact]) => { var e = document.elementFromPoint(x, y),"
                        " el = document.querySelector(s); return exact ? e === el : !!e && el.contains(e); }",
                        [selector, px - fx, py - fy, where == "pad"])
    assert hit, f"the point on {selector} does not hit it"
    return px, py


def _press(page, start) -> None:
    page.mouse.move(*start)
    page.mouse.down()


def _drag(page, start, delta, *, steps: int = 8, release: bool = True, keys: tuple = ()) -> None:
    """``keys`` are held from before the press to after the release (Task 16a: Alt turns snapping off)."""
    assert release or not keys, "keys are released with the mouse"
    for key in keys:
        page.keyboard.down(key)
    _press(page, start)
    page.mouse.move(start[0] + delta[0], start[1] + delta[1], steps=steps)
    if release:
        page.mouse.up()
    for key in reversed(keys):
        page.keyboard.up(key)


def _k(target, selector: str) -> float:
    """The element's own screen px per canvas px (Task 16a rule 5): its drawn width over its layout width."""
    return target.evaluate("(s) => { var el = document.querySelector(s); return el.getBoundingClientRect().width"
                           " / el.offsetWidth; }", selector)


def _whole(value: float) -> int:
    """JavaScript's Math.round of a canvas px value. A value within 0.05 of a half is fixture drift: its rounding would
    depend on how ``k`` is measured, so the test picks another offset."""
    assert abs(abs(value) % 1 - 0.5) > 0.05, f"fixture drift: {value:.3f} canvas px rounds either way"
    return _jsround(value)


def _canvas_k(k: float, dx: float, dy: float) -> tuple:
    """Whole canvas px for a pointer offset of (dx, dy) screen px over the element's own ``k`` (Task 16a rule 5)."""
    return _whole(dx / k), _whole(dy / k)


def _canvas(fit: float, dx: float, dy: float) -> tuple:
    return _jsround(dx / fit), _jsround(dy / fit)


def _translate(x: int, y: int) -> str:
    return f"{x}px {y}px"


def _edit(eid: str, before, styles) -> dict:
    return {"type": LAYOUT_EDIT, "version": 1, "id": eid, "before": before, "styles": styles}


def _assert_resize(edit: dict, eid: str, before, width: int | None, height: int | None) -> None:
    """A resize post (Task 16a rule 6): exactly the id and before, ``width`` and ``height`` as given (``None``: absent
    or the size at the press, which the caller checks), and at most a ``translate`` besides (the opposite edge kept
    still), never ``flex`` or anything else."""
    assert {k: v for k, v in edit.items() if k != "styles"} == {"type": LAYOUT_EDIT, "version": 1, "id": eid,
                                                               "before": before}, edit
    styles = edit["styles"]
    assert isinstance(styles, dict) and set(styles) <= {"translate", "width", "height"}, edit
    if width is not None:
        assert styles.get("width") == f"{width}px", edit
    if height is not None:
        assert styles.get("height") == f"{height}px", edit


def _assert_corner_still(before: dict, after: dict, k: float, corner: str = "nw") -> None:
    """The edges a south-east drag does not hold stay where they were on screen, within 1 canvas px."""
    assert abs(after["x"] - before["x"]) <= k + 0.05, f"the left edge stays still: {before} -> {after}"
    assert abs(after["y"] - before["y"]) <= k + 0.05, f"the top edge stays still: {before} -> {after}"


def _handle(deck, selector: str):
    """The resize handle of the selected box: an element outside every section at the box's bottom-right corner.
    Before a box is selected, those corner points hit the slide itself (asserted by the callers), so a hit outside the
    sections is the patch's handle. Kept as ``window.__handle`` for ``_handle_shown``."""
    return deck.evaluate(
        "(s) => { var r = document.querySelector(s).getBoundingClientRect();"
        " var pts = [[r.right - 1, r.bottom - 1], [r.right - 3, r.bottom - 3], [r.right, r.bottom],"
        " [r.right + 2, r.bottom + 2], [r.right - 6, r.bottom - 6]];"
        " for (var i = 0; i < pts.length; i++) { var e = document.elementFromPoint(pts[i][0], pts[i][1]);"
        " if (e && !e.closest('section.slide')) { window.__handle = e; var b = e.getBoundingClientRect();"
        " return {x: b.x + b.width / 2, y: b.y + b.height / 2, inSection: !!e.closest('section.slide')}; } }"
        " return null; }", selector)


def _corner_hits_the_slide(deck, selector: str) -> bool:
    return deck.evaluate(
        "(s) => { var r = document.querySelector(s).getBoundingClientRect();"
        " return [[r.right - 1, r.bottom - 1], [r.right - 3, r.bottom - 3], [r.right - 6, r.bottom - 6]].every("
        "function (p) { var e = document.elementFromPoint(p[0], p[1]); return !!e && !!e.closest('section.slide'); }); }",
        selector)


def _handle_shown(deck) -> bool:
    return deck.evaluate(
        "() => { var h = window.__handle; if (!h || !h.isConnected) return false;"
        " var cs = getComputedStyle(h), r = h.getBoundingClientRect();"
        " return cs.display !== 'none' && cs.visibility !== 'hidden' && Number(cs.opacity) > 0"
        " && r.width > 0 && r.height > 0; }")


def _select(page, deck, selector: str) -> dict:
    """A plain click in the box's padding: it selects the box, and its handle shows."""
    assert _corner_hits_the_slide(deck, selector), "before selecting, the box's corner is the slide's own"
    page.mouse.click(*_at(page, deck, selector))
    deck.wait_for_function(
        "(s) => { var r = document.querySelector(s).getBoundingClientRect(),"
        " e = document.elementFromPoint(r.right - 3, r.bottom - 3);"
        " var f = document.elementFromPoint(r.right - 1, r.bottom - 1), g = document.elementFromPoint(r.right, r.bottom);"
        " return [e, f, g].some(function (x) { return x && !x.closest('section.slide'); }); }", arg=selector)
    handle = _handle(deck, selector)
    assert handle is not None and handle["inSection"] is False, "the handle lives outside every section"
    return handle


def _structure(deck) -> dict:
    """Every element inside every section: ``{topic id: [(child-index path, tag), ...]}``."""
    return deck.evaluate(
        "() => { var out = {}; document.querySelectorAll('section.slide[data-slide-id]').forEach(function (sec) {"
        " var list = []; sec.querySelectorAll('*').forEach(function (el) { var path = [], e = el;"
        " while (e !== sec) { path.unshift(Array.prototype.indexOf.call(e.parentElement.children, e));"
        " e = e.parentElement; } list.push(path.join('.') + ' ' + el.tagName); });"
        " out[sec.dataset.slideId] = list; }); return out; }")


def _path_of(target, selector: str) -> str:
    return target.evaluate(
        "(s) => { var el = document.querySelector(s), sec = el.closest('section.slide[data-slide-id]'), path = [];"
        " for (var e = el; e !== sec; e = e.parentElement) path.unshift(Array.prototype.indexOf.call("
        "e.parentElement.children, e)); return sec.dataset.slideId + '/' + path.join('.'); }", selector)


def _marked(deck) -> dict:
    return deck.evaluate("() => { var out = {}; document.querySelectorAll('[data-tellr-text]').forEach(function (el) {"
                         " out[el.getAttribute('data-tellr-text')] = el.textContent.replace(/\\s+/g, ' ').trim(); });"
                         " return out; }")


def _store(session: str, story: dict) -> None:
    STORIES[session] = story


def _store_raw(session: str, raw: str) -> None:
    story = copy.deepcopy(STORY)
    STORIES[session] = story
    _RAW[id(story)] = raw


# --- editing on and off, and the look ------------------------------------------------------------------------------


def test_the_ids_this_file_uses_are_the_as_built_paths_in_the_live_deck(server, context, built):
    page, deck = _host(server, context)
    for selector, eid in ((CARD, CARD_ID), (FIRST_CARD, FIRST_CARD_ID), (CARD_VALUE, CARD_VALUE_ID),
                          (HERO, HERO_ID), (EYEBROW, EYEBROW_ID), (STORY_CARD, STORY_CARD_ID)):
        assert _path_of(deck, selector) == eid, selector
    assert not _layout_editing(deck), "layout editing starts off"


def test_ids_stay_the_as_built_paths_when_nodes_are_added_after_boot(server, context):
    """Paths are taken once, at boot, on the sections as built: a node added later (as the kit or another patch may
    add one) shifts no id, and the boot map is used for the posted id and for the layout command."""
    page, deck = _host(server, context)
    _ready(page, deck)
    deck.evaluate("(s) => { var sec = document.querySelector(s); var add = document.createElement('div');"
                  " add.className = 'mk-added'; sec.insertBefore(add, sec.firstElementChild); }", BP)
    assert _path_of(deck, CARD) == "big-picture/2.0.1", "the card's place in the DOM has moved"
    _settle(deck)
    k = _k(deck, CARD)
    _drag(page, _at(page, deck, CARD), (30, 0), keys=("Alt",))
    _round_trip(page)
    assert _moves(page) == [_edit(CARD_ID, None, {"translate": _translate(_canvas_k(k, 30, 0)[0], 0)})]
    page.evaluate("(id) => window.__cmd({cmd: 'layout', id: id, styles: {height: '280px'}})", CARD_ID)
    deck.wait_for_function("(s) => document.querySelector(s).style.height === '280px'", arg=CARD)
    page.evaluate("() => window.__cmd({cmd: 'layout', id: 'big-picture/2.0.1', styles: {height: '200px'}})")
    _round_trip(page)
    assert _inline(deck, CARD)["height"] == "280px", "a live path is not an id"


def test_hovering_a_box_shows_a_move_cursor_and_an_outline_and_moves_nothing(server, context):
    page, deck = _host(server, context)
    _ready(page, deck)
    look = ("(s) => { var el = document.querySelector(s), cs = getComputedStyle(el), r = el.getBoundingClientRect();"
            " return {outline: cs.outlineStyle, cursor: cs.cursor, border: [cs.borderTopWidth, cs.borderRightWidth,"
            " cs.borderBottomWidth, cs.borderLeftWidth, cs.borderTopStyle, cs.borderTopColor],"
            " box: [r.x, r.y, r.width, r.height]}; }")
    page.mouse.move(2, 2)
    page.wait_for_timeout(200)
    plain = deck.evaluate(look, CARD)
    assert plain["outline"] == "none", "no outline until the pointer is over it"
    page.mouse.move(*_at(page, deck, CARD))
    page.wait_for_timeout(200)
    hovered = deck.evaluate(look, CARD)
    assert hovered["outline"] != "none", "an outline shows what can be moved"
    assert hovered["cursor"] == "move"
    assert hovered["border"] == plain["border"], "never a border"
    assert hovered["box"] == plain["box"], "the layout does not move"
    # Task 16a: the eyebrow has no background or border but is selectable now, so it shows the look too
    page.mouse.move(*_at(page, deck, EYEBROW, "center"))
    page.wait_for_timeout(200)
    eyebrow = deck.evaluate(look, EYEBROW)
    assert eyebrow["cursor"] == "move" and eyebrow["outline"] != "none", eyebrow
    # the slide's own area (the section, never selectable): no move cursor, no outline on the section
    fx, fy = _frame_xy(page)
    bare = deck.evaluate("(s) => { var sec = document.querySelector(s), r = sec.getBoundingClientRect(),"
                         " y = r.top + r.height / 2; for (var x = r.left + 3; x < r.left + 60; x += 2)"
                         " if (document.elementFromPoint(x, y) === sec) return [x, y]; return null; }", BP)
    assert bare, "fixture drift: no bare slide area left of the stage"
    page.mouse.move(round(fx + bare[0]), round(fy + bare[1]))
    page.wait_for_timeout(200)
    section = deck.evaluate(look, BP)
    assert section["cursor"] != "move" and section["outline"] == "none", section
    # off: the look goes
    _layout_off(page, deck)
    page.mouse.move(*_at(page, deck, CARD))
    page.wait_for_timeout(200)
    off = deck.evaluate(look, CARD)
    assert off["outline"] == "none" and off["cursor"] != "move"


# --- moving -------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("frame", ["fit-1", "small"])
def test_a_drag_moves_a_card_and_posts_one_layout_edit_in_canvas_px(frame, server, context):
    size = "?w=1384&h=789" if frame == "fit-1" else "?w=1000&h=600"
    page, deck = _host(server, context, size)
    _ready(page, deck)
    fit = _fit(deck)
    if frame == "fit-1":
        assert fit == 1, fit
    else:
        assert fit < 0.8, fit
    k = _k(deck, CARD)   # Task 16a rule 5: the card's own scale (--fit times the settled stage's 1.02), not --fit
    assert abs(k - fit * 1.02) < 0.005, f"fixture drift: {k} vs {fit}"
    at = _where(deck)
    plain = _rect(deck, CARD)
    start = _at(page, deck, CARD)

    # mid-drag the card follows the pointer (Alt held: no snapping, Task 16a rule 8)
    page.keyboard.down("Alt")
    _drag(page, start, (110, -60), release=False)
    x1, y1 = _canvas_k(k, 110, -60)
    assert _inline(deck, CARD)["translate"] == _as_set(deck, "translate", _translate(x1, y1)), "the box moves live"
    page.mouse.up()
    page.keyboard.up("Alt")
    _round_trip(page)
    assert _moves(page) == [_edit(CARD_ID, None, {"translate": _translate(x1, y1)})], "one edit, exactly its fields"
    assert _inline(deck, CARD) == {"translate": _as_set(deck, "translate", _translate(x1, y1)), "width": "",
                                   "height": ""}
    _settle(deck)
    moved = _rect(deck, CARD)
    for shift, want in (((moved["x"] - plain["x"]) / k, x1), ((moved["y"] - plain["y"]) / k, y1)):
        assert abs(shift - want) <= max(1.5, abs(want) * 0.03), f"moved {shift:.1f} canvas px, posted {want}"
    assert _where(deck) == at, "a drag never moves the deck"

    # a second drag of the same card starts from where it is: before is the first edit's styles
    _drag(page, _at(page, deck, CARD), (-30, 20), keys=("Alt",))
    dx2, dy2 = _canvas_k(k, -30, 20)
    _round_trip(page)
    assert _moves(page)[1:] == [_edit(CARD_ID, {"translate": _translate(x1, y1)},
                                      {"translate": _translate(x1 + dx2, y1 + dy2)})]

    # another card, straight across: canonical whole numbers, "0px" for no move down
    k1 = _k(deck, FIRST_CARD)
    _drag(page, _at(page, deck, FIRST_CARD), (50, 0), keys=("Alt",))
    _round_trip(page)
    assert _moves(page)[2:] == [_edit(FIRST_CARD_ID, None, {"translate": _translate(_canvas_k(k1, 50, 0)[0], 0)})]
    assert len(_moves(page)) == 3
    assert _where(deck) == at


def test_a_drag_back_to_the_start_posts_nothing(server, context):
    page, deck = _host(server, context)
    _ready(page, deck)
    at = _where(deck)
    plain = _rect(deck, CARD)
    start = _at(page, deck, CARD)
    page.keyboard.down("Alt")   # Task 16a rule 8: no snapping, so the pointer's own start is where it lands
    _drag(page, start, (60, 25), release=False)
    assert _inline(deck, CARD)["translate"] != "", "the box moved while dragged"
    page.mouse.move(*start, steps=6)
    page.mouse.up()
    page.keyboard.up("Alt")
    _round_trip(page)
    assert _moves(page) == []
    st = _inline(deck, CARD)
    assert st["translate"] in ("", _as_set(deck, "translate", "0px 0px")) and st["width"] == st["height"] == "", st
    _settle(deck)
    back = _rect(deck, CARD)
    assert abs(back["x"] - plain["x"]) <= 0.5 and abs(back["y"] - plain["y"]) <= 0.5, "the box is where it started"
    assert _where(deck) == at


def test_escape_during_a_drag_puts_the_styles_back_and_posts_nothing(server, context):
    page, deck = _host(server, context)
    _ready(page, deck)
    page.evaluate("(id) => window.__cmd({cmd: 'layout', id: id, styles: {translate: '20px 10px'}})", CARD_ID)
    deck.wait_for_function("([s, v]) => document.querySelector(s).style.translate === v",
                           arg=[CARD, _as_set(deck, "translate", "20px 10px")])
    _settle(deck)
    at = _where(deck)
    start = _at(page, deck, CARD)
    _drag(page, start, (0, 200), release=False)
    assert _inline(deck, CARD)["translate"] != _as_set(deck, "translate", "20px 10px"), "the drag moved the box"
    page.keyboard.press("Escape")
    assert _inline(deck, CARD) == {"translate": _as_set(deck, "translate", "20px 10px"), "width": "", "height": ""}, \
        "Escape puts back exactly the styles at the press"
    # the box is back, so the pointer is now below it: the click the release makes lands on the slide, not the box
    fx, fy = _frame_xy(page)
    assert deck.evaluate("([s, x, y]) => { var e = document.elementFromPoint(x, y);"
                         " return !!e && !document.querySelector(s).contains(e); }",
                         [CARD, start[0] - fx, start[1] + 200 - fy]), "the release point is off the box"
    page.mouse.up()
    _round_trip(page)
    assert _moves(page) == []
    assert _inline(deck, CARD)["translate"] == _as_set(deck, "translate", "20px 10px")
    assert _where(deck) == at, "neither the cancelled drag nor its Escape moved the deck"


def test_a_press_and_release_within_4px_posts_nothing_and_never_advances_the_deck(server, context):
    page, deck = _host(server, context)
    _ready(page, deck)
    at = _where(deck)
    for delta in ((3, 0), (2, 2), (4, 0), (0, -4)):
        _drag(page, _at(page, deck, CARD), delta, steps=2)
        _round_trip(page)
        assert _moves(page) == [], f"a press that moved {delta} is not a drag"
        assert _inline(deck, CARD)["translate"] == ""
        assert _where(deck) == at, f"the click after a {delta} press never reaches the deck"
    page.mouse.click(*_at(page, deck, CARD))
    page.mouse.click(*_at(page, deck, FIRST_CARD))
    _round_trip(page)
    assert _where(deck) == at, "a plain click inside a box only selects it"
    assert _moves(page) == []

    # control: with layout editing off, the same click advances the deck (builds off: to the next topic)
    _layout_off(page, deck)
    page.mouse.click(*_at(page, deck, CARD))
    deck.wait_for_function("(n) => HTMLIT_DECK.getState().topic === n", arg=at[0] + 1)


def test_a_drag_is_clamped_inside_the_canvas(server, context):
    page, deck = _host(server, context, "?w=1384&h=789")
    _ready(page, deck)
    assert _fit(deck) == 1
    canvas = deck.evaluate("(() => { var r = document.querySelector('.deck').getBoundingClientRect();"
                           " return {x: r.x, y: r.y, w: r.width, h: r.height}; })()")
    assert canvas["w"] == 1360 and canvas["h"] == 765
    at = _where(deck)
    card = _rect(deck, CARD)
    room = canvas["y"] + canvas["h"] - (card["y"] + card["h"])
    assert 100 < room < 280, f"fixture drift: the card sits {room} px above the canvas bottom"
    _drag(page, _at(page, deck, CARD), (0, 300), keys=("Alt",))
    _round_trip(page)
    [edit] = _moves(page)
    assert edit["id"] == CARD_ID and edit["before"] is None and set(edit["styles"]) == {"translate"}
    x, y = (int(v[:-2]) for v in edit["styles"]["translate"].split(" "))
    assert x == 0 and 0 < y < 300, edit
    assert edit["styles"]["translate"] == _translate(0, y), "canonical"
    _settle(deck)
    moved = _rect(deck, CARD)
    bottom = canvas["y"] + canvas["h"]
    assert moved["y"] + moved["h"] <= bottom + 1, "the box stays inside the canvas"
    assert moved["y"] + moved["h"] >= bottom - 2.5, "the clamp stops at the canvas edge, not short of it"
    # the pointer ended below the clamped box, so the click that follows lands on the slide, not the box: it is
    # swallowed all the same
    assert _where(deck) == at, "the click after a drag never reaches the deck"


# --- resizing -----------------------------------------------------------------------------------------------------


def test_a_resize_through_the_handle_posts_width_and_height(server, context):
    """Task 16a: the south-east handle (``_handle`` finds the one on the corner) adds the pointer's offset over the
    card's own ``k``, held with Alt (no snap); the card's top-left stays still on screen, which in its centred flex row
    the deck may do with a ``translate`` (rule 6)."""
    page, deck = _host(server, context)
    _ready(page, deck)
    k = _k(deck, CARD)
    at = _where(deck)
    handle = _select(page, deck, CARD)
    assert _handle_shown(deck)
    _round_trip(page)
    assert _moves(page) == [], "selecting posts nothing"
    size = deck.evaluate("(s) => { var cs = getComputedStyle(document.querySelector(s));"
                         " return [parseFloat(cs.width), parseFloat(cs.height)]; }", CARD)
    plain = _rect(deck, CARD)
    fx, fy = _frame_xy(page)
    grip = (round(fx + handle["x"]), round(fy + handle["y"]))
    _drag(page, grip, (40, 30), keys=("Alt",))
    _round_trip(page)
    width, height = _whole(size[0] + 40 / k), _whole(size[1] + 30 / k)
    [edit] = _moves(page)
    _assert_resize(edit, CARD_ID, None, width, height)
    kept = edit["styles"].get("translate")
    assert _inline(deck, CARD) == {"translate": _as_set(deck, "translate", kept) if kept else "",
                                   "width": f"{width}px", "height": f"{height}px"}
    _settle(deck)
    resized = _rect(deck, CARD)
    assert abs(resized["h"] / plain["h"] - height / size[1]) < 0.01, "the box is drawn at its new height"
    _assert_corner_still(plain, resized, k)
    assert _where(deck) == at, "a resize never moves the deck"

    # a second resize, cancelled with Escape: the size at its press comes back, and nothing is posted
    handle = _handle(deck, CARD)
    assert handle is not None and _handle_shown(deck), "the handle follows the resized box"
    _drag(page, (round(fx + handle["x"]), round(fy + handle["y"])), (50, 20), release=False)
    assert _inline(deck, CARD)["height"] != f"{height}px", "the drag resized the box"
    page.keyboard.press("Escape")
    assert _inline(deck, CARD) == {"translate": _as_set(deck, "translate", kept) if kept else "",
                                   "width": f"{width}px", "height": f"{height}px"}
    page.mouse.up()
    _round_trip(page)
    assert len(_moves(page)) == 1


def test_a_resize_of_a_box_with_a_translate_reports_it_as_before_and_keeps_its_top_left_still(server, context):
    """Task 9 kept the translate unchanged; Task 16a rule 6 keeps the box's top-left still on screen instead (its
    centred flex row recentres it as it narrows), so the posted translate is whatever does that, and before is the
    translate the box had."""
    page, deck = _host(server, context)
    _ready(page, deck)
    page.evaluate("(id) => window.__cmd({cmd: 'layout', id: id, styles: {translate: '-30px 12px'}})", CARD_ID)
    deck.wait_for_function("(s) => document.querySelector(s).style.translate !== ''", arg=CARD)
    _settle(deck)
    k = _k(deck, CARD)
    plain = _rect(deck, CARD)
    handle = _select(page, deck, CARD)
    size = deck.evaluate("(s) => { var cs = getComputedStyle(document.querySelector(s));"
                         " return [parseFloat(cs.width), parseFloat(cs.height)]; }", CARD)
    fx, fy = _frame_xy(page)
    _drag(page, (round(fx + handle["x"]), round(fy + handle["y"])), (-20, 24), keys=("Alt",))
    _round_trip(page)
    [edit] = _moves(page)
    _assert_resize(edit, CARD_ID, {"translate": "-30px 12px"}, _whole(size[0] - 20 / k), _whole(size[1] + 24 / k))
    assert "translate" in edit["styles"], "the box keeps a translate"
    _settle(deck)
    _assert_corner_still(plain, _rect(deck, CARD), k)


# --- builds, selection and commands --------------------------------------------------------------------------------


def test_layout_edit_true_on_a_deck_with_builds_on_is_refused(server, context):
    page, deck = _host(server, context, "?builds=on")
    assert deck.evaluate("document.body.classList.contains('builds-off')") is False, "this frame has builds on"
    _goto(page, deck, "big-picture")
    _settle(deck)
    page.evaluate("window.__cmd({cmd: 'layout-edit', value: true})")
    _round_trip(page)
    assert not _layout_editing(deck)
    _drag(page, _at(page, deck, FIRST_CARD), (60, 20))
    _round_trip(page)
    assert _moves(page) == []
    assert _inline(deck, FIRST_CARD)["translate"] == ""

    # control: with builds off, the same command turns layout editing on
    page.evaluate("window.__cmd({cmd: 'builds', value: false})")
    deck.wait_for_function("() => document.body.classList.contains('builds-off')")
    _layout_on(page, deck)


def test_turning_builds_on_during_a_drag_cancels_it_and_turns_layout_editing_off(server, context):
    page, deck = _host(server, context)
    _ready(page, deck)
    _drag(page, _at(page, deck, CARD), (80, 0), release=False)
    assert _inline(deck, CARD)["translate"] != "", "the drag moved the box"
    page.evaluate("window.__cmd({cmd: 'builds', value: true})")
    deck.wait_for_function("() => !document.body.classList.contains('builds-off')")
    deck.wait_for_function("() => !document.documentElement.classList.contains('tellr-layout-on')")
    assert _inline(deck, CARD) == {"translate": "", "width": "", "height": ""}, "as Escape: the styles at the press"
    page.mouse.up()
    _round_trip(page)
    assert _moves(page) == []
    page.evaluate("window.__cmd({cmd: 'layout-edit', value: true})")
    _round_trip(page)
    assert not _layout_editing(deck), "and the deck refuses it while builds are on"


def test_the_selection_goes_on_escape_on_a_topic_change_and_when_editing_turns_off(server, context):
    page, deck = _host(server, context)
    _ready(page, deck)
    at = _where(deck)
    _select(page, deck, CARD)
    assert _handle_shown(deck)
    page.keyboard.press("Escape")
    deck.wait_for_function("() => { var h = window.__handle; return !h || !h.isConnected"
                           " || getComputedStyle(h).display === 'none' || getComputedStyle(h).visibility === 'hidden'"
                           " || !h.getBoundingClientRect().width; }")
    assert not _handle_shown(deck), "Escape with no drag clears the selection"
    assert _where(deck) == at

    _select(page, deck, CARD)
    _goto(page, deck, "story")
    page.wait_for_timeout(200)
    assert not _handle_shown(deck), "a topic change clears the selection"
    _goto(page, deck, "big-picture")
    _settle(deck)

    _select(page, deck, FIRST_CARD)
    assert _handle_shown(deck)
    _select(page, deck, CARD)
    second = _handle(deck, CARD)
    assert second is not None and _handle_shown(deck), "one box at a time: the handle moved to the new box"
    _layout_off(page, deck)
    page.wait_for_timeout(200)
    assert not _handle_shown(deck), "editing off clears the selection and the handle"
    page.mouse.click(*_at(page, deck, CARD))
    deck.wait_for_function("(n) => HTMLIT_DECK.getState().topic === n", arg=at[0] + 1)


def test_commands_from_a_non_parent_window_or_of_another_type_change_nothing(server, context):
    page, deck = _host(server, context)
    _goto(page, deck, "big-picture")
    _settle(deck)
    styles = "{translate: '25px 25px', height: '300px'}"
    # the deck's own window posting to itself
    deck.evaluate("() => window.postMessage({type: 'htmlit:host-cmd', cmd: 'layout-edit', value: true}, '*')")
    deck.evaluate(f"(id) => window.postMessage({{type: 'htmlit:host-cmd', cmd: 'layout', id: id, styles: {styles}}},"
                  " '*')", CARD_ID)
    # a sibling frame on the host's origin
    page.evaluate(
        "([id, st]) => { var s = document.createElement('iframe'); s.id = 'mk-sibling'; document.body.appendChild(s);"
        " var w = s.contentWindow; w.__id = id; w.__st = st; var sc = w.document.createElement('script');"
        " sc.textContent = \"var d = parent.document.querySelector('iframe[name=" + FRAME_NAME + "]')"
        ".contentWindow; d.postMessage({type: 'htmlit:host-cmd', cmd: 'layout-edit', value: true}, '*');"
        " d.postMessage({type: 'htmlit:host-cmd', cmd: 'layout', id: window.__id, styles: window.__st}, '*');"
        " window.__posted = true;\"; w.document.body.appendChild(sc); return w.__posted === true; }",
        [CARD_ID, {"translate": "25px 25px", "height": "300px"}])
    assert page.evaluate("document.getElementById('mk-sibling').contentWindow.__posted") is True
    # the parent, with another type, and with fields of the wrong type
    page.evaluate("window.__cmd({type: 'mk-other', cmd: 'layout-edit', value: true})")
    page.evaluate(f"(id) => window.__cmd({{type: 'mk-other', cmd: 'layout', id: id, styles: {styles}}})", CARD_ID)
    for bad in ("'true'", "1", "null"):
        page.evaluate(f"window.__cmd({{cmd: 'layout-edit', value: {bad}}})")
    page.evaluate("window.__cmd({cmd: 'layout-edit'})")
    for bad in (f"{{cmd: 'layout', id: 5, styles: {styles}}}", f"{{cmd: 'layout', styles: {styles}}}",
                f"{{cmd: 'layout', id: '{CARD_ID}', styles: 'translate: 25px 25px'}}",
                f"{{cmd: 'layout', id: '{CARD_ID}', styles: ['25px 25px']}}", f"{{cmd: 'layout', id: '{CARD_ID}'}}"):
        page.evaluate(f"window.__cmd({bad})")
    _round_trip(page)
    page.wait_for_timeout(200)
    assert not _layout_editing(deck)
    assert _inline(deck, CARD) == {"translate": "", "width": "", "height": ""}
    _drag(page, _at(page, deck, CARD), (60, 20), release=False)
    assert _inline(deck, CARD)["translate"] == "", "no drag while editing is off"
    page.mouse.up()
    _round_trip(page)
    assert _moves(page) == []

    # control: the real host commands are heard
    _goto(page, deck, "big-picture")
    page.evaluate(f"(id) => window.__cmd({{cmd: 'layout', id: id, styles: {styles}}})", CARD_ID)
    deck.wait_for_function("(s) => document.querySelector(s).style.height === '300px'", arg=CARD)
    _layout_on(page, deck)


def test_before_the_host_asks_layout_editing_is_refused_and_nothing_is_posted(server, context):
    page, deck = _host(server, context, "?ask=0", answered=False)
    _goto(page, deck, "big-picture")
    _settle(deck)
    page.evaluate("window.__cmd({cmd: 'layout-edit', value: true})")
    page.wait_for_timeout(300)
    assert not _layout_editing(deck), "layout-edit true waits for the host's state ask"
    _drag(page, _at(page, deck, CARD), (60, 20))
    page.wait_for_timeout(400)
    assert _moves(page) == [], "nothing is posted to the parent before it asks"

    # control: once the host asks, a drag is reported
    page.evaluate("window.__cmd({cmd: 'state'})")
    page.wait_for_function("() => window.__log.some(function (m) { return m.type === 'htmlit:host-state'; })")
    _goto(page, deck, "big-picture")
    _settle(deck)
    _layout_on(page, deck)
    _drag(page, _at(page, deck, CARD), (30, 0))
    _round_trip(page)
    assert [m["id"] for m in _moves(page)] == [CARD_ID]


def test_a_deck_opened_on_its_own_or_as_a_preview_takes_no_layout_editing_and_posts_nothing(server, context):
    # on its own (its parent is itself): even its own layout-edit command does nothing
    alone = context.new_page()
    alone.goto(server + f"/api/sessions/{SESSION}/htmlit/deck.html?v=1&builds=off", wait_until="domcontentloaded")
    alone.wait_for_function("() => !!window.HTMLIT_DECK")
    alone.evaluate("() => HTMLIT_DECK.setState({slideId: 'big-picture'})")
    alone.wait_for_function("() => HTMLIT_DECK.getState().slideId === 'big-picture'")
    _settle(alone)
    alone.evaluate("() => { window.__posted = []; window.addEventListener('message', function (e) {"
                   " if (e.data && e.data.type === 'htmlit:layout-edit') window.__posted.push(e.data); });"
                   " window.postMessage({type: 'htmlit:host-cmd', cmd: 'state'}, '*');"
                   " window.postMessage({type: 'htmlit:host-cmd', cmd: 'layout-edit', value: true}, '*'); }")
    alone.wait_for_timeout(300)
    assert alone.evaluate("document.documentElement.classList.contains('tellr-layout-on')") is False
    r = _rect(alone, CARD)
    x, y = round(r["x"] + 10), round(r["y"] + r["h"] / 2)
    alone.mouse.move(x, y)
    alone.mouse.down()
    alone.mouse.move(x + 60, y + 20, steps=6)
    assert _inline(alone, CARD)["translate"] == ""
    alone.mouse.up()
    alone.wait_for_timeout(300)
    assert alone.evaluate("window.__posted") == []

    # an ?embed=1 preview, framed by the host, which asks and turns layout editing on
    page, deck = _host(server, context, "?embed=1", answered=False)
    assert deck.evaluate("document.documentElement.classList.contains('embed')")
    page.evaluate("window.__cmd({cmd: 'state'})")
    page.evaluate("window.__cmd({cmd: 'layout-edit', value: true})")
    page.wait_for_timeout(400)
    assert not _layout_editing(deck)
    assert _moves(page) == []

    # control: the same deck framed by Tellr, not as a preview, takes the same command
    page, deck = _host(server, context)
    _layout_on(page, deck)


# --- the host's layout command ---------------------------------------------------------------------------------------


def test_the_layout_command_sets_and_clears_styles_and_is_what_the_next_before_reports(server, context):
    page, deck = _host(server, context)
    _ready(page, deck, on=False)
    full = {"translate": "30px -10px", "width": "300px", "height": "250px"}
    page.evaluate("([id, st]) => window.__cmd({cmd: 'layout', id: id, styles: st})", [CARD_ID, full])
    deck.wait_for_function("(s) => document.querySelector(s).style.height === '250px'", arg=CARD)
    assert _inline(deck, CARD) == {"translate": _as_set(deck, "translate", "30px -10px"), "width": "300px",
                                   "height": "250px"}
    assert deck.evaluate("(s) => getComputedStyle(document.querySelector(s)).translate", CARD) == "30px -10px"

    # null clears all three
    page.evaluate("(id) => window.__cmd({cmd: 'layout', id: id, styles: null})", CARD_ID)
    deck.wait_for_function("(s) => document.querySelector(s).style.height === ''", arg=CARD)
    assert _inline(deck, CARD) == {"translate": "", "width": "", "height": ""}

    # a new set replaces all three; an invalid value or another property is skipped
    page.evaluate("([id, st]) => window.__cmd({cmd: 'layout', id: id, styles: st})", [CARD_ID, full])
    deck.wait_for_function("(s) => document.querySelector(s).style.width === '300px'", arg=CARD)
    page.evaluate("([id, st]) => window.__cmd({cmd: 'layout', id: id, styles: st})",
                  [CARD_ID, {"translate": "12.5px 0px", "height": "260px", "width": "9999px", "color": "red",
                             "margin-right": "5px"}])
    deck.wait_for_function("(s) => document.querySelector(s).style.height === '260px'", arg=CARD)
    assert _inline(deck, CARD) == {"translate": "", "width": "", "height": "260px"}
    assert deck.evaluate("(s) => { var st = document.querySelector(s).style; return st.color + st.marginRight; }", CARD) == ""

    # a box on another topic is set too; an element that is not selectable (Task 16a rule 13: an inline span, a shape
    # inside an svg, a heading inside the notes), a path that is not there, and a stray field change nothing
    page.evaluate("(id) => window.__cmd({cmd: 'layout', id: id, styles: {translate: '-15px 5px'}})", STORY_CARD_ID)
    deck.wait_for_function("(s) => document.querySelector(s).style.translate !== ''", arg=STORY_CARD)
    assert _inline(deck, STORY_CARD)["translate"] == _as_set(deck, "translate", "-15px 5px")
    for eid in (CARD_VALUE_ID, CHART_DOT_ID, NOTES_HEAD_ID, "big-picture/9.9", "nope/0"):
        page.evaluate("(id) => window.__cmd({cmd: 'layout', id: id, styles: {translate: '5px 5px'}})", eid)
    _round_trip(page)
    for selector in (CARD_VALUE, CHART_DOT, NOTES_HEAD):
        assert _inline(deck, selector)["translate"] == "", selector
    # Task 16a rule 13: the hero and the eyebrow (no background, no border) are selectable, so the command sets them
    for eid, selector in ((HERO_ID, HERO), (EYEBROW_ID, EYEBROW)):
        page.evaluate("(id) => window.__cmd({cmd: 'layout', id: id, styles: {translate: '5px 5px'}})", eid)
        deck.wait_for_function("(s) => document.querySelector(s).style.translate !== ''", arg=selector)
        assert _inline(deck, selector) == {"translate": _as_set(deck, "translate", "5px 5px"), "width": "",
                                           "height": ""}, selector
        page.evaluate("(id) => window.__cmd({cmd: 'layout', id: id, styles: null})", eid)
        deck.wait_for_function("(s) => document.querySelector(s).style.translate === ''", arg=selector)
    assert _inline(deck, CARD) == {"translate": "", "width": "", "height": "260px"}
    assert _moves(page) == [], "a host command posts no edit"

    # the command's styles are the box's current styles: the next drag reports them as before
    _layout_on(page, deck)
    _settle(deck)
    k = _k(deck, CARD)
    _drag(page, _at(page, deck, CARD), (50, 0), keys=("Alt",))
    _round_trip(page)
    assert _moves(page) == [_edit(CARD_ID, {"height": "260px"},
                                  {"height": "260px", "translate": _translate(_canvas_k(k, 50, 0)[0], 0)})]


# --- boot apply: a stored layout, in every context -------------------------------------------------------------------


def _stored_layout_story() -> dict:
    story = copy.deepcopy(STORY)
    story.setdefault("deck", {})["layout"] = {
        CARD_ID: {"translate": "40px -20px", "height": "300px"},
        STORY_CARD_ID: {"translate": "-15px 5px"},
        HERO_ID: {"translate": "10px 10px"},              # no box look, but selectable (Task 16a rule 13): applied
        EYEBROW_ID: {"width": "500px"},                   # the same
        CARD_VALUE_ID: {"translate": "10px 10px"},        # an inline span: not selectable, skipped
        CHART_DOT_ID: {"translate": "10px 10px"},         # inside an svg: skipped
        NOTES_HEAD_ID: {"translate": "10px 10px"},        # inside the notes: skipped
        "big-picture/9.9.9": {"width": "100px"},          # no element: skipped
        "nope/0": {"width": "100px"},                     # no topic: skipped
    }
    return story


def _assert_layout_applied(target) -> None:
    target.wait_for_function("(s) => document.querySelector(s).style.height === '300px'", arg=CARD)
    assert _inline(target, CARD) == {"translate": _as_set(target, "translate", "40px -20px"), "width": "",
                                     "height": "300px"}
    assert target.evaluate("(s) => getComputedStyle(document.querySelector(s)).translate", CARD) == "40px -20px"
    assert _inline(target, STORY_CARD)["translate"] == _as_set(target, "translate", "-15px 5px")
    assert _inline(target, HERO) == {"translate": _as_set(target, "translate", "10px 10px"), "width": "", "height": ""}
    assert _inline(target, EYEBROW) == {"translate": "", "width": "500px", "height": ""}
    for selector in (CARD_VALUE, CHART_DOT, NOTES_HEAD, FIRST_CARD):
        assert _inline(target, selector) == {"translate": "", "width": "", "height": ""}, selector
    assert target.evaluate("!!window.HTMLIT_DECK"), "an entry with no element breaks nothing"


@pytest.mark.parametrize("where", ["frame", "alone", "embed", "topic-preview", "single-file"])
def test_a_stored_layout_shows_at_boot_in_every_context(where, server, context, tmp_path):
    session = f"layout-boot-{where}"
    story = _stored_layout_story()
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
        target.goto(server + folder + "topics/big-picture.html?v=1", wait_until="domcontentloaded")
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
    _assert_layout_applied(target)


def test_the_boot_apply_skips_a_bad_value_another_property_and_an_element_that_is_not_selectable(server, context):
    raw = json.dumps({
        CARD_ID: {"translate": "12.5px 0px", "height": "300px", "width": "9999px", "color": "red", "margin-right": "4px"},
        FIRST_CARD_ID: {"translate": "05px 0px", "width": "200px", "height": 300},
        STORY_CARD_ID: "translate: 5px 5px",
        CHART_DOT_ID: {"height": "100px"},     # Task 16a: the hero and eyebrow are selectable now, so these two
        NOTES_HEAD_ID: {"width": "100px"},     # are the elements that are not
        "big-picture/1.0.2": None,
    })
    _store_raw("layout-raw", raw)
    page, deck = _host(server, context, "?session=layout-raw")
    deck.wait_for_function("(s) => document.querySelector(s).style.height === '300px'", arg=CARD)
    assert _inline(deck, CARD) == {"translate": "", "width": "", "height": "300px"}
    assert deck.evaluate("(s) => { var st = document.querySelector(s).style; return st.color + st.marginRight; }", CARD) == ""
    assert _inline(deck, FIRST_CARD) == {"translate": "", "width": "200px", "height": ""}
    for selector in (STORY_CARD, CHART_DOT, NOTES_HEAD, BP + ' [data-build-id="bp-stakes"]'):
        assert _inline(deck, selector) == {"translate": "", "width": "", "height": ""}, selector

    # a block that is not JSON: nothing, and the deck runs
    _store_raw("layout-raw-bad", "{not json")
    page, deck = _host(server, context, "?session=layout-raw-bad")
    assert deck.evaluate("!!window.HTMLIT_DECK")
    assert deck.evaluate("document.querySelectorAll('section.slide [style*=\"translate\"]').length") == 0


# --- with text editing (Task 8) --------------------------------------------------------------------------------------


def test_a_click_on_text_inside_a_card_still_starts_typing_and_a_drag_from_it_moves_the_card(server, context):
    page, deck = _host(server, context)
    _ready(page, deck)
    page.evaluate("window.__cmd({cmd: 'text-edit', value: true})")
    deck.wait_for_function("(s) => document.querySelector(s).getAttribute('data-tellr-text') !== null",
                           arg=CARD_VALUE)
    assert deck.evaluate("(s) => document.querySelector(s).getAttribute('data-tellr-text')", CARD_VALUE) == \
        CARD_VALUE_ID
    at = _where(deck)

    # a click on the card's text types in it (Task 8), and moves nothing
    deck.locator(CARD_VALUE).click()
    page.wait_for_function("() => window.__log.some(function (m) { return m.type === 'htmlit:typing'; })")
    deck.wait_for_function("(s) => document.activeElement === document.querySelector(s)", arg=CARD_VALUE)
    assert deck.evaluate("(s) => document.querySelector(s).getAttribute('contenteditable')", CARD_VALUE) == \
        "plaintext-only"
    # a press and drag inside the text being typed in selects text; it never starts a drag
    _drag(page, _at(page, deck, CARD_VALUE, "center"), (20, 0), steps=4)
    _round_trip(page)
    assert _moves(page) == [] and _inline(deck, CARD)["translate"] == ""
    assert deck.evaluate("(s) => document.activeElement === document.querySelector(s)", CARD_VALUE), "still typing"
    page.keyboard.press("Escape")
    page.wait_for_function("() => window.__log.filter(function (m) { return m.type === 'htmlit:typing'; }).length >= 2")
    deck.evaluate("() => { if (document.activeElement && document.activeElement.blur) document.activeElement.blur(); }")
    assert _ours(page) == [TYPING_ON, {"type": "htmlit:typing", "version": 1, "on": False}]

    # a drag that starts on the text moves the card (the text is a span, so the card is the innermost selectable
    # under it, Task 16a rule 3), and typing never starts
    k = _k(deck, CARD)
    _drag(page, _at(page, deck, CARD_VALUE, "center"), (60, 30), keys=("Alt",))
    _round_trip(page)
    x, y = _canvas_k(k, 60, 30)
    assert _ours(page)[2:] == [_edit(CARD_ID, None, {"translate": _translate(x, y)})], "one layout edit, no typing"
    assert deck.evaluate("(s) => document.querySelector(s).hasAttribute('contenteditable')", CARD_VALUE) is False
    assert deck.evaluate("document.querySelectorAll('[contenteditable]').length") == 0
    assert _where(deck) == at


def test_the_patch_adds_no_node_inside_a_section_and_text_ids_are_unchanged(server, context, built):
    page, deck = _host(server, context)
    _ready(page, deck, on=False)
    before = _structure(deck)
    page.evaluate("window.__cmd({cmd: 'text-edit', value: true})")
    deck.wait_for_function("() => !!document.querySelector('section.slide.active [data-tellr-text]')")
    assert _marked(deck) == _eligible(built, "big-picture"), "Task 8's ids are the as-built paths"
    _layout_on(page, deck)
    page.mouse.move(*_at(page, deck, CARD))
    handle = _select(page, deck, CARD)
    fx, fy = _frame_xy(page)
    _drag(page, (round(fx + handle["x"]), round(fy + handle["y"])), (20, 10))
    _drag(page, _at(page, deck, FIRST_CARD), (30, -10))
    _round_trip(page)
    assert len(_moves(page)) == 2
    assert _structure(deck) == before, "nothing was added inside any section"
    assert deck.evaluate("() => !window.__handle.closest('section.slide')"), "the handle is outside every section"
    assert _marked(deck) == _eligible(built, "big-picture")


# --- the save-then-reload round trip ---------------------------------------------------------------------------------


def test_a_dragged_box_lands_in_the_same_place_after_a_save_and_reload(server, context):
    page, deck = _host(server, context)
    _ready(page, deck)
    _drag(page, _at(page, deck, CARD), (70, 40))
    _round_trip(page)
    [edit] = _moves(page)
    _settle(deck)
    placed = _rect(deck, CARD)

    saved = htmlit_deck.with_layout(STORY, edit["id"], edit["styles"])
    assert htmlit_deck.layouts(saved) == {CARD_ID: edit["styles"]}
    _store("layout-rt-saved", saved)
    page_b, after = _host(server, context, "?session=layout-rt-saved")
    _goto(page_b, after, "big-picture")
    _settle(after)
    assert _inline(after, CARD)["translate"] == _as_set(after, "translate", edit["styles"]["translate"])
    landed = _rect(after, CARD)
    assert abs(landed["x"] - placed["x"]) <= 1 and abs(landed["y"] - placed["y"]) <= 1, (placed, landed)
    assert after.evaluate("document.querySelectorAll('section.slide [style*=\"translate\"]').length") == 1, \
        "no other element moved"


# --- a size on a flex item (supervisor ruling after the gate) ------------------------------------------------------
# html-it's cards are flex items (``.node``: ``flex:1 1 0`` in a row hero), so a hand width shows only with ``flex:none``.
# The patch sets inline ``flex: none`` while the size on the parent's main axis (width, for a row) is among the box's
# styles, removes it when that size goes, and never stores or posts it.


def _flex(target, selector: str) -> dict:
    return target.evaluate(
        "(s) => { var el = document.querySelector(s), cs = getComputedStyle(el),"
        " p = getComputedStyle(el.parentElement); return {inline: el.style.getPropertyValue('flex'),"
        " grow: cs.flexGrow, shrink: cs.flexShrink, width: parseFloat(cs.width), parentDisplay: p.display,"
        " parentDirection: p.flexDirection}; }", selector)


def _assert_row_flex_card(target, selector: str) -> None:
    f = _flex(target, selector)
    assert f["parentDisplay"] in ("flex", "inline-flex") and f["parentDirection"] == "row", \
        f"fixture drift: the card is a row flex item: {f}"
    assert f["grow"] == "1" and f["inline"] == "", f"fixture drift: the card grows with the row: {f}"


def test_a_width_resize_of_a_flex_card_shows_at_its_new_width_and_posts_only_the_three_properties(server, context):
    page, deck = _host(server, context)
    _ready(page, deck)
    _assert_row_flex_card(deck, CARD)
    k = _k(deck, CARD)
    plain = _rect(deck, CARD)
    handle = _select(page, deck, CARD)
    size = deck.evaluate("(s) => { var cs = getComputedStyle(document.querySelector(s));"
                         " return [parseFloat(cs.width), parseFloat(cs.height)]; }", CARD)
    fx, fy = _frame_xy(page)
    _drag(page, (round(fx + handle["x"]), round(fy + handle["y"])), (40, 0), keys=("Alt",))
    _round_trip(page)
    width, height = _whole(size[0] + 40 / k), _jsround(size[1])
    assert width <= 380, "fixture drift: the card's own max-width is 380px"
    [edit] = _moves(page)
    # flex is derived: never posted; Task 16a rule 6: the height stays the size at the press (or is left out) and a
    # translate may keep the card's left edge still as its centred row reflows
    _assert_resize(edit, CARD_ID, None, width, None)
    assert edit["styles"].get("height", f"{height}px") == f"{height}px", edit
    f = _flex(deck, CARD)
    assert f["inline"] == _as_set(deck, "flex", "none") and f["grow"] == "0" and f["shrink"] == "0", f
    assert abs(f["width"] - width) < 0.5, f"the card's used width is the posted width: {f}"
    _settle(deck)
    resized = _rect(deck, CARD)
    assert abs(resized["w"] / plain["w"] - width / size[0]) < 0.01, \
        f"the card is drawn at its new width: {plain['w']:.1f} -> {resized['w']:.1f} px, want x{width / size[0]:.3f}"


def _width_story(entry: dict) -> dict:
    story = copy.deepcopy(STORY)
    story.setdefault("deck", {})["layout"] = {CARD_ID: entry}
    return story


def test_a_stored_width_on_a_flex_card_shows_at_boot_and_null_puts_back_its_flex_width(server, context):
    page_a, plain_deck = _host(server, context)
    _ready(page_a, plain_deck, on=False)
    _assert_row_flex_card(plain_deck, CARD)
    plain = _rect(plain_deck, CARD)
    plain_width = _flex(plain_deck, CARD)["width"]
    assert abs(plain_width - 360) > 20, "fixture drift: 360px is a visible change"

    _store("layout-flex-width", _width_story({"width": "360px"}))
    page, deck = _host(server, context, "?session=layout-flex-width")
    _ready(page, deck, on=False)
    f = _flex(deck, CARD)
    assert _inline(deck, CARD) == {"translate": "", "width": "360px", "height": ""}
    assert f["inline"] == _as_set(deck, "flex", "none") and f["grow"] == "0", f
    assert abs(f["width"] - 360) < 0.5, f
    stored = _rect(deck, CARD)
    assert abs(stored["w"] / plain["w"] - 360 / plain_width) < 0.01, "the stored width is what shows"

    # a layout without width removes the flex the patch set: the card is back at its flex width
    page.evaluate("(id) => window.__cmd({cmd: 'layout', id: id, styles: {height: '300px'}})", CARD_ID)
    deck.wait_for_function("(s) => document.querySelector(s).style.height === '300px'", arg=CARD)
    f = _flex(deck, CARD)
    assert _inline(deck, CARD) == {"translate": "", "width": "", "height": "300px"}
    assert f["inline"] == "" and f["grow"] == "1", f
    assert abs(f["width"] - plain_width) < 0.5, f

    # width again through the command, then null: no inline flex is left and the card is as html-it lays it out
    page.evaluate("(id) => window.__cmd({cmd: 'layout', id: id, styles: {width: '360px'}})", CARD_ID)
    deck.wait_for_function("(s) => document.querySelector(s).style.width === '360px'", arg=CARD)
    assert _flex(deck, CARD)["inline"] == _as_set(deck, "flex", "none")
    page.evaluate("(id) => window.__cmd({cmd: 'layout', id: id, styles: null})", CARD_ID)
    deck.wait_for_function("(s) => document.querySelector(s).style.width === ''", arg=CARD)
    f = _flex(deck, CARD)
    assert _inline(deck, CARD) == {"translate": "", "width": "", "height": ""}
    assert f["inline"] == "" and f["grow"] == "1", f
    _settle(deck)
    back = _rect(deck, CARD)
    assert abs(back["w"] - plain["w"]) <= 0.5 and abs(back["x"] - plain["x"]) <= 0.5, (plain, back)
    assert deck.evaluate("(s) => document.querySelector(s).getAttribute('style') || ''", CARD).strip(" ;") == "", \
        "nothing the patch set is left on the card"


def test_a_height_alone_on_a_row_flex_card_leaves_its_width_and_sets_no_flex(server, context):
    page_a, plain_deck = _host(server, context)
    _ready(page_a, plain_deck, on=False)
    plain_width = _flex(plain_deck, CARD)["width"]

    _store("layout-flex-height", _width_story({"height": "300px"}))
    page, deck = _host(server, context, "?session=layout-flex-height")
    _ready(page, deck, on=False)
    f = _flex(deck, CARD)
    assert _inline(deck, CARD) == {"translate": "", "width": "", "height": "300px"}, "the stored height shows at boot"
    assert f["inline"] == "" and f["grow"] == "1", f"height is the cross axis of a row: no flex set: {f}"
    assert abs(f["width"] - plain_width) < 0.5, f

    # the same through the layout command
    page.evaluate("(id) => window.__cmd({cmd: 'layout', id: id, styles: {height: '320px', translate: '5px 5px'}})",
                  CARD_ID)
    deck.wait_for_function("(s) => document.querySelector(s).style.height === '320px'", arg=CARD)
    f = _flex(deck, CARD)
    assert f["inline"] == "" and abs(f["width"] - plain_width) < 0.5, f


def test_a_resize_is_clamped_so_the_box_stays_inside_the_canvas(server, context):
    """A drag on the handle past the canvas bottom stops the height where the box's border box meets the canvas edge
    (task-9-constraints.md "Resize": clamped to the ranges and so the box's border box stays inside the canvas)."""
    page, deck = _host(server, context, "?w=1384&h=860")
    _ready(page, deck)
    assert _fit(deck) == 1
    canvas = deck.evaluate("(() => { var r = document.querySelector('.deck').getBoundingClientRect();"
                           " return {x: r.x, y: r.y, w: r.width, h: r.height}; })()")
    assert canvas["w"] == 1360 and canvas["h"] == 765
    at = _where(deck)
    handle = _select(page, deck, CARD)
    size = deck.evaluate("(s) => { var cs = getComputedStyle(document.querySelector(s));"
                         " return [parseFloat(cs.width), parseFloat(cs.height)]; }", CARD)
    card = _rect(deck, CARD)
    bottom = canvas["y"] + canvas["h"]
    room = bottom - (card["y"] + card["h"])
    fx, fy = _frame_xy(page)
    grip = (round(fx + handle["x"]), round(fy + handle["y"]))
    frame_bottom = fy + 860
    delta_y = int(frame_bottom - 6 - grip[1])
    assert delta_y > room + 30, f"fixture drift: the pointer cannot pass the canvas bottom by 30 px ({delta_y}, {room})"
    _drag(page, grip, (0, delta_y), keys=("Alt",))
    _round_trip(page)
    [edit] = _moves(page)
    # Task 16a rule 6: the width stays the size at the press (or is left out), and a translate may keep the top still
    assert edit["id"] == CARD_ID and edit["before"] is None and "height" in edit["styles"], edit
    assert set(edit["styles"]) <= {"translate", "width", "height"}, edit
    assert edit["styles"].get("width", f"{_jsround(size[0])}px") == f"{_jsround(size[0])}px", edit
    height = int(edit["styles"]["height"][:-2])
    unclamped = _jsround(size[1] + delta_y)
    assert size[1] < height <= size[1] + room + 1, f"the height stops at the canvas edge: {height} (unclamped {unclamped})"
    assert height < unclamped - 20
    _settle(deck)
    resized = _rect(deck, CARD)
    assert resized["y"] + resized["h"] <= bottom + 1, "the resized box stays inside the canvas"
    assert _where(deck) == at
