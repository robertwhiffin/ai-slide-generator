"""Builds off in the editor, on in Present (Robert point 7, Task 2; revised by Task 2b, Morgan 2026-12-10), in a real
browser.

The editor's deck shows each slide finished: Tellr frames ``deck.html?v=N&builds=off``. Task 2b's rule (it replaces
Task 2's "builds = present"): on each ``htmlit:host-state`` from the frame with a boolean ``builds``, Present opening
(``present === true`` after a report that was not presenting) sends ``{cmd:'builds', value:true}`` once when builds are
off; while presenting nothing is enforced (the presenter's own Builds toggle wins); Present closing sends the person's
own choice (``wantBuilds``, off unless they turned Builds on in the editor before Present) when the deck differs. So a
linked presenter turns builds on in the framed deck, and closing it turns them off again for someone who never turned
them on. The presenter's toggle is in test_htmlit_builds_toggle_browser.py.

Same rules as test_htmlit_host_toolbar_browser.py: the module skips unless ``SHARED_BROWSER_CDP`` (attach to the shared
headless browser, one new context per test, closed after it) or ``CI`` is set. The html-it files come from Tellr's own
route through the real ``SecurityHeadersMiddleware``, so the deck and the presenter run with opaque origins, as in
Tellr. Every CSP violation in a test's context fails that test.

The host page does what Tellr does. Its frame's query is read from ``HtmlitDeckFrame.tsx`` itself (the ``src``
template, with ``frameVersion`` 1), so the page frames whatever Tellr frames, and its message handler mirrors Tellr's
Present rule (Task 2b). test_tellr_s_frame_loads_builds_off_and_follows_present keeps that mirror in step with the
frontend source.
"""
from __future__ import annotations

import json
import os
import pathlib
import re
import socket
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
from tests.unit.test_htmlit_browser import _REPORT_VIOLATIONS, _is_violation

CDP = os.environ.get("SHARED_BROWSER_CDP")
pytestmark = [
    pytest.mark.network,
    pytest.mark.skipif(
        not (CDP or os.environ.get("CI")),
        reason="browser checks run only on the shared browser (SHARED_BROWSER_CDP) or in CI",
    ),
]

REPO = pathlib.Path(__file__).resolve().parents[2]
FRAME_SOURCE = REPO / "frontend/src/components/HtmlitDeck/HtmlitDeckFrame.tsx"
STORY = json.loads((pathlib.Path(__file__).parent / "fixtures/htmlit_stories/demo_example.json").read_text())
FRAME_NAME = "htmlit-deck"
FRAME_SANDBOX = "allow-scripts allow-popups allow-popups-to-escape-sandbox allow-modals allow-downloads"
SESSION = "builds-present-check"
FOLDER = f"/api/sessions/{SESSION}/htmlit/"
HOME_PATH = f"/sessions/{SESSION}/edit"

# Tellr's frame src, as HtmlitDeckFrame renders it: `${htmlitFileUrl(sessionId, 'deck.html')}<query>`.
_FRAME_SRC = re.compile(r"src=\{`\$\{htmlitFileUrl\(sessionId, 'deck\.html'\)\}(\?[^`]*)`\}")
WANT_QUERY_TEMPLATE = "?v=${frameVersion}&builds=off"


def _tellr_query_template() -> str | None:
    match = _FRAME_SRC.search(FRAME_SOURCE.read_text(encoding="utf-8"))
    return match.group(1) if match else None


def _host_page(query: str) -> str:
    return f"""<!doctype html><html><head><meta charset="utf-8"><title>Tellr host</title></head><body>
<button id="present" type="button">Present</button>
<iframe name="{FRAME_NAME}" src="{FOLDER}deck.html{query}" sandbox="{FRAME_SANDBOX}"
        allow="fullscreen; clipboard-write" style="width:1360px;height:765px;border:0"></iframe>
<script>
(function () {{
  var frame = document.querySelector('iframe[name="{FRAME_NAME}"]');
  window.__state = null; window.__states = []; window.__sent = []; window.__presenter = null;
  // Tellr's two refs (HtmlitDeckFrame.tsx): the person's own Builds choice outside Present, and the last present.
  var wantBuilds = {{current: false}}, wasPresent = {{current: false}};
  function cmd(message) {{
    var full = Object.assign({{type: 'htmlit:host-cmd'}}, message);
    window.__sent.push(full);
    frame.contentWindow.postMessage(full, '*');
  }}
  window.__cmd = cmd;
  frame.addEventListener('load', function () {{ cmd({{cmd: 'state'}}); }});
  function present() {{
    var target = frame.contentWindow;
    function onMessage(event) {{
      if (event.source !== target) return;
      var data = event.data;
      if (!data || data.type !== 'htmlit:host-state' || typeof data.presenter !== 'string') return;
      window.removeEventListener('message', onMessage);
      var url = new URL(data.presenter, frame.src).toString();
      var token = new URL(url).searchParams.get('htmlit');
      if (token && /^[\\w-]{{1,128}}$/.test(token)) window.name = 'htmlit-deck-' + token;
      url = url + (url.indexOf('?') >= 0 ? '&' : '?') + 'home=' +
        encodeURIComponent(new URL('{HOME_PATH}', location.href).toString());
      window.__presenter = window.open(url, 'htmlit-presenter');
    }}
    window.addEventListener('message', onMessage);
    cmd({{cmd: 'state'}});
  }}
  document.getElementById('present').addEventListener('click', present);
  window.addEventListener('message', function (event) {{
    var data = event.data;
    if (!data || typeof data !== 'object') return;
    if (event.source !== frame.contentWindow || data.type !== 'htmlit:host-state') return;
    window.__state = data; window.__states.push(data);
    // Tellr's rule (HtmlitDeckFrame.tsx, Task 2b): Present opening turns builds on once; while presenting nothing is
    // enforced; Present closing puts back the person's own choice.
    var present = data.present === true;
    if (typeof data.builds === 'boolean') {{
      if (present && !wasPresent.current) {{ if (!data.builds) cmd({{cmd: 'builds', value: true}}); }}
      else if (!present && wasPresent.current) {{
        if (data.builds !== wantBuilds.current) cmd({{cmd: 'builds', value: wantBuilds.current}});
      }}
      wasPresent.current = present;
    }}
  }});
}})();
</script></body></html>"""


def _free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


@pytest.fixture(scope="module")
def browser():
    from playwright.sync_api import Error as PlaywrightError
    from playwright.sync_api import sync_playwright

    if not CDP:
        from evals.harness import render

        if not render.chromium_available():
            pytest.skip("CI without Playwright's Chromium: the browser checks need it installed")
    with sync_playwright() as p:
        if CDP:
            yield p.chromium.connect_over_cdp(CDP)   # the shared browser: never closed here
            return
        try:
            launched = p.chromium.launch(headless=True)
        except PlaywrightError as exc:
            pytest.skip(f"CI: Playwright's Chromium cannot start here ({exc.message.splitlines()[0]})")
        try:
            yield launched
        finally:
            launched.close()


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
def server(browser, frame_query):
    app = FastAPI()
    app.add_middleware(SecurityHeadersMiddleware)
    app.add_api_route(
        "/api/sessions/{session_id}/htmlit/{file_name}",
        sessions_routes.get_htmlit_file,
        methods=["GET"],
        response_class=HTMLResponse,
    )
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
def context(browser):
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


def _host(server, context, frame_query):
    page = context.new_page()
    # not "load": that also waits for the deck's web fonts, which a cold cache can take long to fetch
    page.goto(server + "/host", wait_until="domcontentloaded")
    deadline = time.monotonic() + 15
    deck = None
    while deck is None or "/deck.html" not in deck.url:
        if time.monotonic() > deadline:
            pytest.fail("the deck's frame did not load")
        page.wait_for_timeout(50)
        deck = page.frame(name=FRAME_NAME)
    deck.wait_for_selector("#btnPresent", state="attached")
    page.wait_for_function("() => window.__states.length > 0")     # the deck answered the load-time ask
    return page, deck


def _builds_sent(page):
    return page.evaluate("window.__sent.filter(function (m) { return m.cmd === 'builds'; })")


def _deck_state(deck):
    return deck.evaluate("HTMLIT_DECK.getState()")


def _build_count(deck, topic: int) -> int:
    """How many build steps a topic has (its numbered builds, not counting the settled view)."""
    return deck.evaluate(
        "(t) => HTMLIT_DECK.listStates().filter(function (s) {"
        " return s.topic === t && typeof s.build === 'number' && !s.interaction; }).length",
        topic,
    )


def _round_trip(page):
    """Ask the deck for its state and wait for the answer, so every message sent before has landed."""
    count = page.evaluate("window.__states.length")
    page.evaluate("window.__cmd({cmd: 'state'})")
    page.wait_for_function("(n) => window.__states.length > n", arg=count)


def _open_presenter(page, context):
    with context.expect_page() as popup:
        page.click("#present")
    presenter = popup.value
    presenter.wait_for_load_state("load")
    presenter.wait_for_function("() => document.getElementById('link').textContent === 'deck: linked'")
    return presenter


def test_the_framed_deck_opens_on_topic_one_s_settled_view_with_builds_off(server, context, frame_query):
    topics = htmlit_deck.topics(STORY)
    page, deck = _host(server, context, frame_query)

    first = page.evaluate("window.__states[0]")
    assert first["builds"] is False, "the deck must open with builds off, from its own address"
    assert first["present"] is False
    assert deck.evaluate("document.body.classList.contains('builds-off')")
    state = _deck_state(deck)
    assert (state["topic"], state["slideId"], state["settled"]) == (0, topics[0].id, True)

    # The next topic, which has builds, also shows finished: a step is a whole topic.
    assert _build_count(deck, 1) > 1, "the fixture's second topic must have more than one build"
    deck.evaluate("HTMLIT_DECK.next()")
    state = _deck_state(deck)
    assert (state["topic"], state["slideId"], state["settled"]) == (1, topics[1].id, True)

    _round_trip(page)
    page.wait_for_timeout(600)          # longer than the kit's 500 ms presenter check
    assert _builds_sent(page) == [], "a deck nobody presents needs no builds command"
    assert [s["builds"] for s in page.evaluate("window.__states")] == [False] * page.evaluate("window.__states.length")


def test_present_turns_builds_on_and_the_presenter_builds_from_the_next_topic(server, context, frame_query):
    topics = htmlit_deck.topics(STORY)
    page, deck = _host(server, context, frame_query)
    assert _build_count(deck, 1) > 1, "the fixture's second topic must have more than one build"

    presenter = _open_presenter(page, context)
    page.wait_for_function("() => window.__state.present === true")
    page.wait_for_function("() => window.__state.builds === true")
    assert _builds_sent(page) == [{"type": "htmlit:host-cmd", "cmd": "builds", "value": True}]
    assert not deck.evaluate("document.body.classList.contains('builds-off')")
    # Turning builds on leaves the current topic settled.
    state = _deck_state(deck)
    assert (state["topic"], state["settled"]) == (0, True)

    presenter.click("#next-btn")
    deck.wait_for_function("() => { var s = HTMLIT_DECK.getState(); return s.topic === 1 && s.build === 0; }")
    state = _deck_state(deck)
    assert (state["topic"], state["slideId"], state["build"], state["settled"]) == (1, topics[1].id, 0, False)

    presenter.click("#next-btn")
    deck.wait_for_function("() => { var s = HTMLIT_DECK.getState(); return s.topic === 1 && s.build === 1; }")
    state = _deck_state(deck)
    assert (state["topic"], state["build"], state["settled"]) == (1, 1, False)

    presenter.close()
    page.wait_for_function("() => window.__state.present === false")
    page.wait_for_function("() => window.__state.builds === false")
    assert _builds_sent(page) == [
        {"type": "htmlit:host-cmd", "cmd": "builds", "value": True},
        {"type": "htmlit:host-cmd", "cmd": "builds", "value": False},
    ]
    assert deck.evaluate("document.body.classList.contains('builds-off')")
    state = _deck_state(deck)
    assert (state["topic"], state["settled"]) == (1, True), "with builds off again, the topic shows finished"


# The texts of Task 2b's Present rule, which the frame and the host page above both carry (Task 2's
# "cmd: 'builds', value: present" is gone from both).
RULE_TEXTS = (
    "data.present === true",
    "typeof data.builds === 'boolean'",
    "present && !wasPresent.current",
    "!present && wasPresent.current",
    "cmd: 'builds', value: true",
    "data.builds !== wantBuilds.current",
    "cmd: 'builds', value: wantBuilds.current",
    "wasPresent.current = present",
)


def test_tellr_s_frame_loads_builds_off_and_follows_present():
    """The host page above mirrors HtmlitDeckFrame.tsx: its frame query and its Present rule (Task 2b)."""
    frame = FRAME_SOURCE.read_text(encoding="utf-8")
    assert _tellr_query_template() == WANT_QUERY_TEMPLATE
    page = _host_page("?v=1&builds=off")
    for text in RULE_TEXTS:
        assert text in frame, f"HtmlitDeckFrame.tsx lacks {text!r}"
        assert text in page, f"the host page lacks {text!r}"
    # Task 2's rule (builds = present on every mismatched report) is gone from both
    assert "value: present" not in frame
    assert "value: present" not in page
