"""The wheel pages the deck (Robert point 1a, Requirement 3, Task 3), in a real browser: host_nav.py's kit patch.

The patch hears two host commands, checked as host_toolbar.py checks its own (from ``window.parent``, on the deck's own
origin, a known name, only the typed fields it names): ``{cmd:'page', value: 1 | -1}`` moves one topic, and
``{cmd:'goto', id}`` shows the topic whose ``data-slide-id`` is ``id`` (an unknown id changes nothing). Once the host has
asked with ``{cmd:'state'}``, the deck posts ``{type:'htmlit:wheel', version:1, deltaY}`` to its parent for each wheel
over it, unless the wheel is over the notes, a detail or edit panel, a form field or editable text, or the focused
element is editable. It never posts before the host asks, when it is not framed, or as an ``?embed=1`` preview.

Same rules as test_htmlit_host_toolbar_browser.py: the module skips unless ``SHARED_BROWSER_CDP`` (attach to the shared
headless browser, one new context per test, closed after it) or ``CI`` is set. The deck is a real built deck (the demo
story through the vendored, patched kit), served by Tellr's own route through the real ``SecurityHeadersMiddleware``,
so it runs with an opaque origin, as in Tellr. Every CSP violation in a test's context fails that test. The browser
fixture is test_htmlit_browser.py's; the frame's query (``?v=1&builds=off``) is read from ``HtmlitDeckFrame.tsx`` the
way test_htmlit_builds_present_browser.py reads it.

The deck's topic is read from the kit's own state (``HTMLIT_DECK.getState()``) and the active section, never from a
test hook. The host page records what the deck posts; it does not page the deck itself, so a moved topic is the
deck's own answer to a command, and a wheel alone never moves it.
"""
from __future__ import annotations

import json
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
from tests.unit.test_htmlit_browser import _REPORT_VIOLATIONS, _free_port, _is_violation
from tests.unit.test_htmlit_browser import browser  # noqa: F401  (fixture)
from tests.unit.test_htmlit_builds_present_browser import _tellr_query_template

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
SESSION = "host-nav-check"
FOLDER = f"/api/sessions/{SESSION}/htmlit/"


def _host_page(query: str) -> str:
    """Tellr's frame, plus a recorder. ``?ask=0`` skips the load-time state ask; ``?embed=1`` (or ``?embed=live``)
    frames the deck as the presenter's preview does."""
    return f"""<!doctype html><html><head><meta charset="utf-8"><title>Tellr host</title></head><body>
<iframe name="{FRAME_NAME}" sandbox="{FRAME_SANDBOX}"
        allow="fullscreen; clipboard-write" style="width:1360px;height:765px;border:0"></iframe>
<script>
(function () {{
  var q = new URLSearchParams(location.search);
  var frame = document.querySelector('iframe[name="{FRAME_NAME}"]');
  window.__states = []; window.__wheels = []; window.__sent = [];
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
    var fromDeck = event.source === frame.contentWindow;
    if (fromDeck && data.type === 'htmlit:host-state') window.__states.push(data);
    else if (data.type === 'htmlit:wheel') window.__wheels.push({{fromDeck: fromDeck, data: data}});
  }});
  var embed = q.get('embed') === '1' ? '&embed=1' : q.get('embed') === 'live' ? '&embed=1&live=1' : '';
  frame.src = '{FOLDER}deck.html{query}' + embed;
}})();
</script></body></html>"""


@pytest.fixture(scope="module")
def frame_query():
    """The query Tellr's frame puts on deck.html, for version 1."""
    template = _tellr_query_template()
    if template is None:
        pytest.fail("cannot read the frame's src template from HtmlitDeckFrame.tsx")
    query = template.replace("${frameVersion}", "1")
    assert "${" not in query, f"the frame's src carries more than the version: {template!r}"
    return query


@pytest.fixture(scope="module")
def server(browser, frame_query):  # noqa: F811
    app = FastAPI()
    app.add_middleware(SecurityHeadersMiddleware)
    app.add_api_route("/api/sessions/{session_id}/htmlit/{file_name}", sessions_routes.get_htmlit_file,
                      methods=["GET"], response_class=HTMLResponse)
    page_html = _host_page(frame_query)

    @app.get("/host", response_class=HTMLResponse)
    def host():
        return HTMLResponse(page_html)

    port = _free_port()
    srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    no_check = mock.patch.object(sessions_routes, "_check_deck_permission_for_session", lambda *a, **k: None)
    stored = mock.patch.object(htmlit_deck, "load", lambda session_id: {"story": STORY})
    with no_check, stored:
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


@pytest.fixture
def context(browser):  # noqa: F811
    ctx = browser.new_context(viewport={"width": 1400, "height": 860})
    ctx.set_default_timeout(15_000)
    ctx.add_init_script(_REPORT_VIOLATIONS)
    violations: list[str] = []
    ctx.on("console", lambda message: violations.append(message.text) if _is_violation(message.text) else None)
    try:
        yield ctx
        assert not violations, violations
    finally:
        ctx.close()


# --- helpers ---------------------------------------------------------------------------


def _host(server, context, query: str = "", *, answered: bool = True):
    page = context.new_page()
    # not "load": that also waits for the deck's web fonts, which a cold cache can take long to fetch
    page.goto(server + "/host" + query, wait_until="domcontentloaded")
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
        page.wait_for_function("() => window.__states.length > 0")     # the deck answered the load-time ask
    return page, deck


def _count_wheels_seen(target) -> None:
    """Count, in the deck's own window, every wheel event that reaches it, so a 'posts nothing' check is never
    vacuous: the wheel did arrive, and the deck chose not to post."""
    target.evaluate(
        "() => { if (window.__seen !== undefined) return; window.__seen = 0;"
        " window.addEventListener('wheel', function () { window.__seen++; }, {capture: true, passive: true}); }"
    )


def _deck_state(deck) -> dict:
    return deck.evaluate("HTMLIT_DECK.getState()")


def _active_id(deck) -> str:
    return deck.evaluate("document.querySelector('section.slide.active').dataset.slideId")


def _topic(deck) -> tuple[int, str, str]:
    state = _deck_state(deck)
    return state["topic"], state["slideId"], _active_id(deck)


def _wait_topic(deck, index: int) -> None:
    deck.wait_for_function("(t) => HTMLIT_DECK.getState().topic === t", arg=index)


def _round_trip(page) -> None:
    """Ask the deck for its state and wait for the answer, so every message sent or posted before has landed."""
    count = page.evaluate("window.__states.length")
    page.evaluate("window.__cmd({cmd: 'state'})")
    page.wait_for_function("(n) => window.__states.length > n", arg=count)
    page.wait_for_timeout(200)


def _wheel_over(page, locator, delta_y: float, *, seen_in=None) -> None:
    """A real mouse wheel (CDP input, isTrusted) at the centre of ``locator``, which may be inside the deck's frame.
    With ``seen_in`` (the deck), wait until that wheel has reached the deck's window, so a later 'posted nothing'
    is the deck's choice, not a wheel that never arrived."""
    box = locator.bounding_box()
    assert box is not None and box["width"] > 0 and box["height"] > 0, "nothing to wheel over"
    before = _seen(seen_in) if seen_in is not None else 0
    page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    page.mouse.wheel(0, delta_y)
    if seen_in is not None:
        seen_in.wait_for_function("(n) => window.__seen > n", arg=before)


def _wheels(page) -> list:
    return page.evaluate("window.__wheels")


def _seen(deck) -> int:
    return deck.evaluate("window.__seen")


# --- the host's commands -----------------------------------------------------------------


def test_after_state_page_one_moves_to_the_next_topic_and_page_minus_one_back(server, context, frame_query):
    topics = htmlit_deck.topics(STORY)
    assert len(topics) >= 3, "fixture drift: the demo deck needs three topics"
    page, deck = _host(server, context)
    assert _topic(deck) == (0, topics[0].id, topics[0].id)

    page.evaluate("window.__cmd({cmd: 'page', value: 1})")
    _wait_topic(deck, 1)
    assert _topic(deck) == (1, topics[1].id, topics[1].id)

    page.evaluate("window.__cmd({cmd: 'page', value: -1})")
    _wait_topic(deck, 0)
    assert _topic(deck) == (0, topics[0].id, topics[0].id)

    # one topic per command: two pages forward land on the third topic, not further
    page.evaluate("window.__cmd({cmd: 'page', value: 1})")
    page.evaluate("window.__cmd({cmd: 'page', value: 1})")
    _wait_topic(deck, 2)
    _round_trip(page)
    assert _topic(deck) == (2, topics[2].id, topics[2].id)


def test_goto_shows_the_topic_with_that_id_and_an_unknown_id_changes_nothing(server, context, frame_query):
    topics = htmlit_deck.topics(STORY)
    third = topics[2].id
    later = topics[-1].id
    assert third != later
    page, deck = _host(server, context)
    assert _topic(deck)[0] == 0

    # Unknown ids from the first topic: none moves it. The second is a selector-shaped id: a deck that builds a CSS
    # selector from it would land on the third topic, which comes first in the page.
    page.evaluate("window.__cmd({cmd: 'goto', id: 'mk-no-such-topic'})")
    page.evaluate("(id) => window.__cmd({cmd: 'goto', id: id})", f'{later}"], .slide[data-slide-id="{third}')
    page.evaluate("window.__cmd({cmd: 'goto', id: ''})")
    _round_trip(page)
    assert _topic(deck) == (0, topics[0].id, topics[0].id)

    page.evaluate("(id) => window.__cmd({cmd: 'goto', id: id})", third)
    _wait_topic(deck, 2)
    assert _topic(deck) == (2, third, third)

    page.evaluate("window.__cmd({cmd: 'goto', id: 'mk-no-such-topic'})")
    _round_trip(page)
    assert _topic(deck) == (2, third, third)

    page.evaluate("(id) => window.__cmd({cmd: 'goto', id: id})", topics[0].id)
    _wait_topic(deck, 0)
    assert _topic(deck) == (0, topics[0].id, topics[0].id)


def test_page_and_goto_are_heard_only_from_the_parent_with_their_own_typed_fields(server, context, frame_query):
    topics = htmlit_deck.topics(STORY)
    page, deck = _host(server, context)
    assert _topic(deck)[0] == 0

    # the deck's own window posting to itself is not its parent
    deck.evaluate("window.postMessage({type: 'htmlit:host-cmd', cmd: 'page', value: 1}, '*')")
    deck.evaluate("(id) => window.postMessage({type: 'htmlit:host-cmd', cmd: 'goto', id: id}, '*')", topics[2].id)
    # a page value that is not exactly 1 or -1, and a goto id that is not a string
    for bad in ("{cmd: 'page', value: '1'}", "{cmd: 'page', value: 2}", "{cmd: 'page', value: 0}",
                "{cmd: 'page', value: true}", "{cmd: 'page', value: 1.5}", "{cmd: 'page', value: null}",
                "{cmd: 'page'}", "{cmd: 'page', value: [1]}", "{cmd: 'goto', id: 2}", "{cmd: 'goto'}",
                "{cmd: 'goto', id: ['" + topics[2].id + "']}", "{cmd: 'pages', value: 1}"):
        page.evaluate(f"window.__cmd({bad})")
    _round_trip(page)
    assert _topic(deck) == (0, topics[0].id, topics[0].id)

    # control: the same page command from the parent is heard
    page.evaluate("window.__cmd({cmd: 'page', value: 1})")
    _wait_topic(deck, 1)
    assert _topic(deck) == (1, topics[1].id, topics[1].id)


def test_a_same_origin_window_that_is_not_the_parent_is_not_heard(server, context, frame_query):
    """The deck's own window posting to itself has an opaque origin, so the origin check alone refuses it. A sibling
    frame on the host's origin passes the origin check: only the source check refuses its commands."""
    topics = htmlit_deck.topics(STORY)
    page, deck = _host(server, context)
    assert _topic(deck)[0] == 0
    page.evaluate(
        "(id) => { var s = document.createElement('iframe'); s.id = 'mk-sibling'; document.body.appendChild(s);"
        " var w = s.contentWindow; w.__goto = id; var sc = w.document.createElement('script');"
        " sc.textContent = \"var d = parent.document.querySelector('iframe[name=" + FRAME_NAME + "]')"
        ".contentWindow; d.postMessage({type: 'htmlit:host-cmd', cmd: 'page', value: 1}, '*');"
        " d.postMessage({type: 'htmlit:host-cmd', cmd: 'goto', id: window.__goto}, '*'); window.__posted = true;\";"
        " w.document.body.appendChild(sc); return w.__posted === true; }",
        topics[2].id,
    )
    assert page.evaluate("document.getElementById('mk-sibling').contentWindow.__posted") is True
    _round_trip(page)
    assert _topic(deck) == (0, topics[0].id, topics[0].id)


def test_a_parent_message_that_is_not_a_host_command_is_not_heard(server, context, frame_query):
    """Like html-it's own host listener, the deck hears only {type:'htmlit:host-cmd'}: another type naming page, goto
    or state moves nothing and does not open the wheel report."""
    topics = htmlit_deck.topics(STORY)
    page, deck = _host(server, context, "?ask=0", answered=False)
    page.evaluate("window.__cmd({type: 'mk-other', cmd: 'state'})")
    page.evaluate("window.__cmd({type: 'mk-other', cmd: 'page', value: 1})")
    page.evaluate("(id) => window.__cmd({type: 'mk-other', cmd: 'goto', id: id})", topics[2].id)
    page.wait_for_timeout(300)
    slide = deck.locator("section.slide.active")
    _wheel_over(page, slide, 120, seen_in=deck)
    page.wait_for_timeout(400)
    assert _wheels(page) == [], "a state of another type does not let the deck report the wheel"
    assert _topic(deck) == (0, topics[0].id, topics[0].id)

    # control: the real host command is heard
    page.evaluate("window.__cmd({cmd: 'state'})")
    page.wait_for_function("() => window.__states.length > 0")
    page.evaluate("window.__cmd({cmd: 'page', value: 1})")
    _wait_topic(deck, 1)


# --- the wheel ---------------------------------------------------------------------------


def test_a_wheel_over_the_frame_posts_htmlit_wheel_with_the_gesture_s_sign(server, context, frame_query):
    page, deck = _host(server, context)
    slide = deck.locator("section.slide.active")

    _wheel_over(page, slide, 120)
    page.wait_for_function("() => window.__wheels.length > 0")
    _round_trip(page)
    down = _wheels(page)
    assert down, "a wheel down over the deck must reach the host"
    for got in down:
        assert got["fromDeck"] is True, "only the deck's own frame posts htmlit:wheel"
        msg = got["data"]
        assert set(msg) == {"type", "version", "deltaY"}, msg
        assert msg["type"] == "htmlit:wheel" and msg["version"] == 1
        assert isinstance(msg["deltaY"], (int, float)) and msg["deltaY"] > 0, msg

    _wheel_over(page, slide, -120)
    page.wait_for_function("(n) => window.__wheels.length > n", arg=len(down))
    _round_trip(page)
    up = _wheels(page)[len(down):]
    assert up
    for got in up:
        assert got["fromDeck"] is True
        assert set(got["data"]) == {"type", "version", "deltaY"}
        assert got["data"]["deltaY"] < 0, got

    # the deck only reports the wheel; paging is the host's answer, and this host gives none
    assert _topic(deck)[0] == 0


def test_before_state_a_wheel_posts_nothing(server, context, frame_query):
    page, deck = _host(server, context, "?ask=0", answered=False)
    slide = deck.locator("section.slide.active")
    _wheel_over(page, slide, 120, seen_in=deck)
    _wheel_over(page, slide, -120, seen_in=deck)
    page.wait_for_timeout(400)
    assert _wheels(page) == [], "the deck posts nothing to its parent until the host asks"
    assert page.evaluate("window.__states") == []

    # control: once the host asks, the same wheel is reported
    page.evaluate("window.__cmd({cmd: 'state'})")
    page.wait_for_function("() => window.__states.length > 0")
    _wheel_over(page, slide, 120)
    page.wait_for_function("() => window.__wheels.length > 0")


@pytest.mark.parametrize("embed", ["1", "live"], ids=["embed", "embed-live"])
def test_an_embed_copy_of_the_deck_never_posts(embed, server, context, frame_query):
    page, deck = _host(server, context, f"?embed={embed}", answered=False)
    assert deck.evaluate("document.documentElement.classList.contains('embed')")
    page.evaluate("window.__cmd({cmd: 'state'})")                 # even when asked
    page.wait_for_timeout(200)
    _wheel_over(page, page.locator(f'iframe[name="{FRAME_NAME}"]'), 120, seen_in=deck)
    _wheel_over(page, page.locator(f'iframe[name="{FRAME_NAME}"]'), -120, seen_in=deck)
    page.wait_for_timeout(400)
    assert _wheels(page) == []


def test_a_deck_opened_on_its_own_never_posts_a_wheel(server, context):
    """Not framed: even with a state command from itself (its own window is its parent), the deck posts nothing."""
    page = context.new_page()
    page.goto(server + FOLDER + "deck.html?v=1", wait_until="domcontentloaded")
    page.wait_for_function("() => !!window.HTMLIT_DECK")
    _count_wheels_seen(page)
    page.evaluate(
        "() => { window.__posted = []; window.addEventListener('message', function (e) {"
        " if (e.data && e.data.type === 'htmlit:wheel') window.__posted.push(e.data); });"
        " window.postMessage({type: 'htmlit:host-cmd', cmd: 'state'}, '*'); }"
    )
    page.wait_for_timeout(200)
    _wheel_over(page, page.locator("section.slide.active"), 120, seen_in=page)
    page.wait_for_timeout(400)
    assert page.evaluate("window.__posted") == []


def test_a_wheel_over_the_notes_or_editable_text_posts_nothing(server, context, frame_query):
    page, deck = _host(server, context)
    header = deck.locator("section.slide.active .hd")

    # the notes: shown with the host's own Notes command
    page.evaluate("window.__cmd({cmd: 'notes'})")
    notes = deck.locator("section.slide.active .notes")
    notes.wait_for(state="visible")
    _wheel_over(page, notes, 120, seen_in=deck)
    _wheel_over(page, notes.locator("p").first, -120, seen_in=deck)

    # a textarea and an editable element, put on the slide as a person's text box would be
    deck.evaluate(
        "() => { var s = document.querySelector('section.slide.active');"
        " var ta = document.createElement('textarea'); ta.id = 'mk-ta';"
        " ta.style.cssText = 'position:absolute;left:40px;top:220px;width:240px;height:90px;z-index:50';"
        " var ed = document.createElement('div'); ed.id = 'mk-ed'; ed.setAttribute('contenteditable', 'true');"
        " ed.style.cssText = 'position:absolute;left:320px;top:220px;width:240px;height:90px;z-index:50;background:#eee';"
        " ed.innerHTML = '<span id=\"mk-ed-inner\">MK editable text</span>';"
        " s.appendChild(ta); s.appendChild(ed); }"
    )
    _wheel_over(page, deck.locator("#mk-ta"), 120, seen_in=deck)
    _wheel_over(page, deck.locator("#mk-ed"), 120, seen_in=deck)
    _wheel_over(page, deck.locator("#mk-ed-inner"), -120, seen_in=deck)

    # the focused element is editable: a wheel anywhere on the slide posts nothing while someone types
    deck.evaluate("() => document.getElementById('mk-ed').focus()")
    assert deck.evaluate("document.activeElement && document.activeElement.id") == "mk-ed"
    _wheel_over(page, header, 120, seen_in=deck)

    _round_trip(page)
    assert _wheels(page) == []

    # control: with nothing focused and the boxes gone, the same wheel over the slide's header is reported
    deck.evaluate("() => { document.activeElement && document.activeElement.blur();"
                  " document.getElementById('mk-ta').remove(); document.getElementById('mk-ed').remove(); }")
    assert deck.evaluate("document.activeElement === document.body || document.activeElement === null")
    _wheel_over(page, header, 120)
    page.wait_for_function("() => window.__wheels.length > 0")
    assert all(w["data"]["deltaY"] > 0 for w in _wheels(page))
