"""Tellr's html-it kit patches in a real browser: the header bar runs the deck's toolbar, and "deck: linked" comes back.

Same rules as test_htmlit_browser.py: the module skips unless ``SHARED_BROWSER_CDP`` (attach to the shared headless
browser, one new context per test, closed after it) or ``CI`` (headless Chromium where Playwright's is installed) is
set. The three html-it files come from Tellr's own route through the real ``SecurityHeadersMiddleware``, so the deck and
the presenter run with opaque origins, as in Tellr.

The host page does what Tellr does (HtmlitDeckFrame and presentBridge.openHtmlitPresenter): it asks the deck for its
state when the frame loads, sends ``htmlit:host-cmd`` commands, opens the presenter from its own click with ``home=``
after naming its own window ``htmlit-deck-<token>``, opens it also when the deck asks with ``htmlit:present``, and
records ``htmlit:host-back`` from the presenter window it opened. test_the_host_page_does_what_tellr_does keeps it in
step with the frontend source.

A headless browser has no OS focus, so these tests prove what the pill does (it posts the back message, and its
``window.open('', name)`` resolves to Tellr's window rather than a new one), not that the window comes to the front.
"""
from __future__ import annotations

import json
import os
import pathlib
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

CDP = os.environ.get("SHARED_BROWSER_CDP")
pytestmark = [
    pytest.mark.network,
    pytest.mark.skipif(
        not (CDP or os.environ.get("CI")),
        reason="browser checks run only on the shared browser (SHARED_BROWSER_CDP) or in CI",
    ),
]

REPO = pathlib.Path(__file__).resolve().parents[2]
STORY = json.loads((pathlib.Path(__file__).parent / "fixtures/htmlit_stories/demo_example.json").read_text())
FRAME_NAME = "htmlit-deck"
FRAME_SANDBOX = "allow-scripts allow-popups allow-popups-to-escape-sandbox allow-modals allow-downloads"
SESSION = "toolbar-check"
FOLDER = f"/api/sessions/{SESSION}/htmlit/"
HOME_PATH = f"/sessions/{SESSION}/edit"

_HOST_PAGE = f"""<!doctype html><html><head><meta charset="utf-8"><title>Tellr host</title></head><body>
<button id="present" type="button">Present</button>
<iframe name="{FRAME_NAME}" src="{FOLDER}deck.html?v=1" sandbox="{FRAME_SANDBOX}"
        allow="fullscreen; clipboard-write" style="width:1360px;height:765px;border:0"></iframe>
<script>
(function () {{
  var frame = document.querySelector('iframe[name="{FRAME_NAME}"]');
  window.__state = null; window.__presentAsked = 0; window.__back = []; window.__presenter = null;
  function cmd(message) {{ frame.contentWindow.postMessage(Object.assign({{type: 'htmlit:host-cmd'}}, message), '*'); }}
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
    if (event.source === frame.contentWindow && data.type === 'htmlit:host-state') window.__state = data;
    else if (event.source === frame.contentWindow && data.type === 'htmlit:present') {{ window.__presentAsked++; present(); }}
    else if (data.type === 'htmlit:host-back') window.__back.push(event.source === window.__presenter);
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
def server(browser):
    app = FastAPI()
    app.add_middleware(SecurityHeadersMiddleware)
    app.add_api_route(
        "/api/sessions/{session_id}/htmlit/{file_name}",
        sessions_routes.get_htmlit_file,
        methods=["GET"],
        response_class=HTMLResponse,
    )

    @app.get("/host", response_class=HTMLResponse)
    def host():
        return HTMLResponse(_HOST_PAGE)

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
    try:
        yield ctx
    finally:
        ctx.close()


def _host(server, context):
    page = context.new_page()
    # not "load": that also waits for the deck's web fonts, which a cold cache can take long to fetch
    page.goto(server + "/host", wait_until="domcontentloaded")
    deadline = time.monotonic() + 15
    deck = None
    while deck is None or not deck.url.split("#")[0].endswith("/deck.html?v=1"):   # the deck writes its place in the hash
        if time.monotonic() > deadline:
            pytest.fail("the deck's frame did not load")
        page.wait_for_timeout(50)
        deck = page.frame(name=FRAME_NAME)
    deck.wait_for_selector("#btnPresent", state="attached")
    page.wait_for_function("() => window.__state !== null")     # the deck answered the load-time ask
    return page, deck


def _state(page, key, value):
    page.wait_for_function("([k, v]) => window.__state && window.__state[k] === v", arg=[key, value])


def _open_presenter(page, context):
    with context.expect_page() as popup:
        page.click("#present")
    presenter = popup.value
    presenter.wait_for_load_state("load")
    presenter.wait_for_function("() => document.getElementById('link').textContent === 'deck: linked'")
    return presenter


def test_the_bar_s_commands_press_the_deck_s_own_buttons_and_the_state_follows(server, context):
    page, deck = _host(server, context)
    assert page.evaluate("window.__state.theme") == "warm"

    page.evaluate("window.__cmd({cmd: 'theme'})")
    _state(page, "theme", "dark")
    assert deck.evaluate("document.documentElement.dataset.theme") == "dark"
    assert deck.get_attribute("#btnTheme", "aria-pressed") == "true"

    page.evaluate("window.__cmd({cmd: 'notes'})")
    _state(page, "notes", True)
    assert deck.evaluate("document.body.classList.contains('show-notes')")

    page.evaluate("window.__cmd({cmd: 'builds', value: false})")
    _state(page, "builds", False)
    assert deck.get_attribute("#btnBuilds", "aria-pressed") == "false"

    # Print: the PDF item prints (stubbed here), the PowerPoint item is clicked (stopped before the export runs).
    deck.evaluate(
        "() => { window.print = () => { window.__printed = true; };"
        " document.querySelector('#printMenu [data-export=\"slides\"]').addEventListener('click',"
        "   (e) => { window.__slides = true; e.stopPropagation(); }, true);"
        " document.getElementById('btnFull').addEventListener('click', () => { window.__fit = true; }, true); }"
    )
    page.evaluate("window.__cmd({cmd: 'pdf'})")
    deck.wait_for_function("() => window.__printed === true")
    page.evaluate("window.__cmd({cmd: 'slides'})")
    deck.wait_for_function("() => window.__slides === true")
    page.evaluate("window.__cmd({cmd: 'fit'})")
    deck.wait_for_function("() => window.__fit === true")


def test_the_deck_ignores_edit_unknown_names_and_any_window_but_its_parent(server, context):
    page, deck = _host(server, context)
    page.evaluate("window.__cmd({cmd: 'edit'})")
    page.evaluate("window.__cmd({cmd: 'toString'})")
    page.evaluate("window.__cmd({cmd: ['theme']})")
    # the deck's own window posting to itself is not its parent
    deck.evaluate("window.postMessage({type: 'htmlit:host-cmd', cmd: 'theme'}, '*')")
    deck.evaluate("window.postMessage({type: 'htmlit:host-cmd', cmd: 'notes'}, '*')")
    page.evaluate("window.__cmd({cmd: 'state'})")          # a round trip, so every message above has landed
    page.wait_for_timeout(200)
    assert deck.get_attribute("#btnEdit", "aria-pressed") == "false"
    assert deck.evaluate("document.documentElement.dataset.theme") == "warm"
    assert not deck.evaluate("document.body.classList.contains('show-notes')")

    # control: the same theme command from the parent is heard
    page.evaluate("window.__cmd({cmd: 'theme'})")
    _state(page, "theme", "dark")


def test_the_deck_s_own_present_asks_tellr_which_opens_the_presenter(server, context):
    page, deck = _host(server, context)
    with context.expect_page() as popup:
        deck.hover(".toolbar")                                # html-it idles its toolbar after 4 s
        deck.click("#btnPresent")
    presenter = popup.value
    presenter.wait_for_load_state("load")
    assert page.evaluate("window.__presentAsked") == 1
    assert presenter.url.startswith(server + FOLDER + "deck_presenter.html?htmlit=")
    assert "&deck=" + FRAME_NAME in presenter.url
    assert "&home=" in presenter.url
    presenter.wait_for_function("() => document.getElementById('link').textContent === 'deck: linked'")
    assert len(context.pages) == 2                            # Tellr and one presenter, nothing opened by the deck


def test_deck_linked_tells_tellr_and_raises_tellr_s_own_window(server, context):
    page, _ = _host(server, context)
    presenter = _open_presenter(page, context)
    token = presenter.evaluate("new URL(location.href).searchParams.get('htmlit')")
    assert page.evaluate("window.name") == "htmlit-deck-" + token
    presenter.evaluate(
        "() => { const open = window.open; window.__raised = [];"
        " window.open = function (url, name) { const w = open.apply(window, arguments);"
        "   window.__raised.push({url: url, name: name, isTellr: w === window.opener, isNull: w === null}); return w; }; }"
    )
    pages_before = len(context.pages)

    presenter.click("#link")
    page.wait_for_function("() => window.__back.length === 1")
    assert page.evaluate("window.__back") == [True], "the back message must come from the presenter Tellr opened"
    raised = presenter.evaluate("window.__raised")
    assert raised == [{"url": "", "name": "htmlit-deck-" + token, "isTellr": True, "isNull": False}]
    page.wait_for_timeout(300)
    assert len(context.pages) == pages_before, "the pill must not open a new window"
    # the presenter stays linked to the deck
    assert presenter.text_content("#link") == "deck: linked"


def test_the_host_page_does_what_tellr_does():
    folder = REPO / "frontend/src/components/HtmlitDeck"
    bridge = (folder / "presentBridge.ts").read_text(encoding="utf-8")
    frame = (folder / "HtmlitDeckFrame.tsx").read_text(encoding="utf-8")
    assert "const DECK_WINDOW_PREFIX = 'htmlit-deck-';" in bridge
    assert "/^[\\w-]{1,128}$/" in bridge
    assert "home=${encodeURIComponent(home)}" in bridge
    assert "window.name = DECK_WINDOW_PREFIX + token;" in bridge
    assert bridge.index("window.name = DECK_WINDOW_PREFIX + token;") < bridge.index("window.open(url, 'htmlit-presenter')")
    assert "export const HTMLIT_BACK_TYPE = 'htmlit:host-back';" in bridge
    assert "onLoad={() => send({ cmd: 'state' })}" in frame
    assert "data.type === 'htmlit:present'" in frame
    assert "postMessage({ type: 'htmlit:host-cmd', ...message }, '*')" in frame
