"""html-it decks in a real browser: the CSP, the presenter's previews, and Builds off.

These tests never start a browser on a developer machine. The whole module skips unless
``SHARED_BROWSER_CDP`` or ``CI`` is set:

* ``SHARED_BROWSER_CDP`` (the shared headless browser, ``http://127.0.0.1:9555``): attach with
  ``connect_over_cdp``, open one new context per test, and close only that context.
* ``CI``: launch headless Chromium, but only where Playwright's Chromium is installed and starts.
  The unit job installs no Playwright browser, so there every browser test skips with a reason.

What the browser sees is Tellr's: the three files come from Tellr's own route
(``sessions.get_htmlit_file``, with the story read and the permission check stubbed) through the
real ``SecurityHeadersMiddleware``, and the host page frames the deck with the sandbox, name and
``allow`` list of ``HtmlitDeckFrame`` (``frontend/src/components/HtmlitDeck``). A last test, which
needs no browser, keeps those three values in step with the frontend source.

Every CSP violation in the context fails the test that caused it: one listener on the browser
context hears the host page, the deck's frame, the presenter popup and its two previews.
"""
from __future__ import annotations

import json
import os
import pathlib
import re
import socket
import threading
import time
from dataclasses import dataclass, field
from typing import Any, List
from unittest import mock

import pytest
import uvicorn
from fastapi import FastAPI
from fastapi.responses import HTMLResponse

from src.api.middleware.security_headers import SecurityHeadersMiddleware
from src.api.routes import sessions as sessions_routes
from src.services import htmlit_deck

SKIP_REASON = "browser checks run only on the shared browser (SHARED_BROWSER_CDP) or in CI"
CDP = os.environ.get("SHARED_BROWSER_CDP")
_NO_BROWSER = not (CDP or os.environ.get("CI"))
pytestmark = [
    pytest.mark.network,
    pytest.mark.skipif(_NO_BROWSER, reason=SKIP_REASON),
]

REPO = pathlib.Path(__file__).resolve().parents[2]
FIXTURE = pathlib.Path(__file__).parent / "fixtures/htmlit_stories/demo_example.json"
STORY = json.loads(FIXTURE.read_text())

# Tellr's frame, as HtmlitDeckFrame renders it: HTMLIT_FRAME_NAME and HTMLIT_FRAME_SANDBOX come
# from frontend/src/components/HtmlitDeck/presentBridge.ts, the allow list from
# HtmlitDeckFrame.tsx, and the presenter's window name from openHtmlitPresenter.
# test_the_host_frame_matches_tellr_s_frame keeps them in step.
FRAME_NAME = "htmlit-deck"
FRAME_SANDBOX = (
    "allow-scripts allow-popups allow-popups-to-escape-sandbox allow-modals allow-downloads"
)
FRAME_ALLOW = "fullscreen; clipboard-write"
PRESENTER_WINDOW = "htmlit-presenter"
SESSION = "browser-check"
FOLDER = f"/api/sessions/{SESSION}/htmlit/"

# The CDN hosts the deck CSP opens for the export: the two libraries, and the fonts
# html-to-image embeds.
CDN_HOSTS = ("cdn.jsdelivr.net", "fonts.googleapis.com", "fonts.gstatic.com")

# Turns each securitypolicyviolation event, in every frame of every page, into a console line
# the context listener below hears. Chrome's own "Refused to ..." lines are caught as well.
_REPORT_VIOLATIONS = """
document.addEventListener('securitypolicyviolation', function (e) {
  console.error('CSP violation: ' + e.violatedDirective + ' blocked ' +
                (e.blockedURI || '(inline)') + ' in ' + location.href);
}, true);
"""

# The host page: Tellr's frame plus a Present button that does what openHtmlitPresenter does.
# It asks the deck for its state, takes the presenter link the deck reports, resolves it
# against the frame's address, and opens it in the window named htmlit-presenter, without
# noopener.
_HOST_PAGE = f"""<!doctype html><html><head><meta charset="utf-8"><title>Tellr host</title>
</head><body>
<button id="present" type="button">Present</button>
<iframe name="{FRAME_NAME}" src="{FOLDER}deck.html?v=1" sandbox="{FRAME_SANDBOX}"
        allow="{FRAME_ALLOW}" style="width:1360px;height:765px;border:0"></iframe>
<script>
(function () {{
  var frame = document.querySelector('iframe[name="{FRAME_NAME}"]');
  document.getElementById('present').addEventListener('click', function () {{
    var target = frame.contentWindow;
    function onMessage(event) {{
      if (event.source !== target) return;
      var data = event.data;
      if (!data || data.type !== 'htmlit:host-state' || typeof data.presenter !== 'string') return;
      window.removeEventListener('message', onMessage);
      window.open(new URL(data.presenter, frame.src).toString(), '{PRESENTER_WINDOW}');
    }}
    window.addEventListener('message', onMessage);
    target.postMessage({{ type: 'htmlit:host-cmd', cmd: 'state' }}, '*');
  }});
}})();
</script></body></html>"""


def _free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def _reachable(*hosts: str) -> bool:
    for host in hosts:
        try:
            with socket.create_connection((host, 443), timeout=3):
                pass
        except OSError:
            return False
    return True


def _is_violation(text: str) -> bool:
    return (
        text.startswith("CSP violation:")
        or text.startswith("Refused to")
        or "violates the following Content Security Policy directive" in text
    )


@pytest.fixture(scope="module")
def server(browser):
    """Tellr's html-it route and security headers on a local port, plus the host page.

    It takes ``browser`` first, so where the browser checks skip (CI's unit job) no server
    starts and no patch is held."""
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
    no_check = mock.patch.object(
        sessions_routes, "_check_deck_permission_for_session", lambda *a, **k: None
    )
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
            first_line = exc.message.splitlines()[0]
            pytest.skip(f"CI: Playwright's Chromium cannot start here ({first_line})")
        try:
            yield launched
        finally:
            launched.close()


@dataclass
class Browsing:
    context: Any
    violations: List[str] = field(default_factory=list)


@pytest.fixture
def browsing(browser):
    """One new context per test, closed after it. Its console listener hears every page and
    frame in it."""
    context = browser.new_context(viewport={"width": 1400, "height": 860})
    context.set_default_timeout(15_000)
    context.add_init_script(_REPORT_VIOLATIONS)
    out = Browsing(context)

    def heard(message):
        text = message.text
        if _is_violation(text):
            out.violations.append(text)

    context.on("console", heard)
    try:
        yield out
    finally:
        context.close()


def _deck_frame(page):
    # The iframe element can exist before its document attaches: wait for the frame itself.
    handle = page.locator(f'iframe[name="{FRAME_NAME}"]').element_handle()
    deck = handle.content_frame()
    for _ in range(50):
        if deck is not None:
            break
        page.wait_for_timeout(100)
        deck = handle.content_frame()
    assert deck is not None, "the deck frame never attached"
    deck.wait_for_selector("#btnPresent", state="attached")
    return deck


def _wait_active(frame, slide_id: str) -> None:
    frame.wait_for_function(
        "(id) => { var s = document.querySelector('section.slide.active');"
        " return !!s && s.dataset.slideId === id; }",
        arg=slide_id,
    )


def _wait_linked(presenter) -> None:
    presenter.wait_for_function(
        "document.getElementById('link').textContent === 'deck: linked'"
    )


def _click_in_toolbar(deck, selector: str) -> None:
    """Click a deck toolbar button as a user does: point at the toolbar, then click.

    html-it idles its toolbar 4 s after load, and an idle toolbar's buttons ignore the pointer
    until the toolbar is hovered or holds focus (DEMO_DECK.html's ``.toolbar.idle`` rule and its
    4000 ms timer). Playwright checks the hit target before it moves the mouse, so a bare click
    on an idle button would wait out its timeout."""
    deck.hover(".toolbar")
    deck.click(selector)


def _open_presenter_from_the_deck(server, browsing):
    """Open the presenter the way a user does in the deck: its own Present button, inside
    Tellr's frame."""
    page = browsing.context.new_page()
    page.goto(server + "/host")
    deck = _deck_frame(page)
    with browsing.context.expect_page() as popup:
        _click_in_toolbar(deck, "#btnPresent")
    presenter = popup.value
    presenter.wait_for_load_state("load")
    return page, deck, presenter


def test_the_deck_csp_lets_the_export_libraries_and_fonts_load(server, browsing):
    if not _reachable(*CDN_HOSTS):
        pytest.skip("the deck CSP's CDN hosts cannot be reached from here")
    deck_html = htmlit_deck.render(STORY, "deck.html")
    libs = re.findall(r"src:'(https://cdn\.jsdelivr\.net/[^']+)', sri:'([^']+)'", deck_html)
    assert len(libs) == 2, f"fixture drift: html-it's EXPORT_LIBS changed shape: {libs}"

    page = browsing.context.new_page()
    page.goto(server + "/host")
    deck = _deck_frame(page)
    deck.wait_for_function("!!(window.HTMLIT_EXPORT && window.HTMLIT_EXPORT.loadLibs)")
    loaded = deck.evaluate(
        """async () => {
        const opaque = self.origin === 'null';
        // html-it's own loader: each EXPORT_LIBS entry as a <script> with its integrity hash.
        const libs = await window.HTMLIT_EXPORT.loadLibs().then(() => 'ok', (e) => String(e));
        const scripts = [...document.querySelectorAll('script[src^="https://cdn.jsdelivr.net/"]')]
          .map((s) => [s.src, s.integrity]);
        // The deck's own stylesheet link (style-src) and one of its faces (font-src).
        const faces = await document.fonts.load('16px "DM Sans"').catch(() => []);
        const font = faces.length > 0 && faces.every((f) => f.status === 'loaded');
        // What html-to-image fetches to embed the fonts in an export (connect-src): the CSS,
        // then a font file.
        const href = document.querySelector(
          'link[rel="stylesheet"][href^="https://fonts.googleapis.com/"]').href;
        const css = await fetch(href).then((r) => (r.ok ? r.text() : ''), () => '');
        const file = /url\\((https:\\/\\/fonts\\.gstatic\\.com\\/[^)]+)\\)/.exec(css);
        const fontFetch = file ? await fetch(file[1]).then((r) => r.ok, () => false) : false;
        return { opaque, libs, scripts, pptx: typeof window.PptxGenJS === 'function',
                 h2i: !!window.htmlToImage, font, css: css.length > 0, fontFetch };
    }"""
    )
    assert loaded["opaque"] is True, "the deck must run with an opaque origin (its CSP sandbox)"
    assert loaded["libs"] == "ok", loaded["libs"]
    assert sorted(map(tuple, loaded["scripts"])) == sorted(libs)
    assert {k: loaded[k] for k in ("pptx", "h2i", "font", "css", "fontFetch")} == {
        "pptx": True, "h2i": True, "font": True, "css": True, "fontFetch": True,
    }
    assert not browsing.violations, browsing.violations


def test_the_presenter_shows_the_deck_in_its_previews_from_an_opaque_origin(server, browsing):
    topics = htmlit_deck.topics(STORY)
    _, deck, presenter = _open_presenter_from_the_deck(server, browsing)
    assert presenter.url.startswith(server + FOLDER + "deck_presenter.html?htmlit=")
    assert presenter.evaluate("self.origin") == "null", "the presenter must have an opaque origin"
    assert deck.evaluate("self.origin") == "null", "the deck must have an opaque origin"
    _wait_linked(presenter)

    presenter.wait_for_function(
        "document.getElementById('nowFrame').src.indexOf('embed=1&live=1') >= 0"
    )
    previews = {}
    for frame_id, query in (("nowFrame", "?embed=1&live=1"), ("nextFrame", "?embed=1")):
        frame = presenter.locator("#" + frame_id).element_handle().content_frame()
        frame.wait_for_selector("section.slide", state="attached")
        # The deck writes its own location into the hash (#title/settled) once it loads.
        assert frame.url.split("#")[0] == server + FOLDER + "deck.html" + query
        count = frame.evaluate("document.querySelectorAll('section.slide').length")
        assert count == len(topics)
        # no sandbox attribute on these frames: only the deck CSP's sandbox makes them opaque
        assert frame.evaluate("self.origin") == "null"
        previews[frame_id] = frame

    # The presenter drives the deck, and the live preview follows the deck.
    presenter.click("#nextTopic")
    _wait_active(deck, topics[1].id)
    _wait_active(previews["nowFrame"], topics[1].id)
    assert not browsing.violations, browsing.violations


def test_builds_off_reads_each_topic_s_whole_slide_script(server, browsing):
    topics = htmlit_deck.topics(STORY)
    index = next(i for i, t in enumerate(topics) if t.whole_say)   # the title topic has none
    expected = " ".join(topics[index].whole_say.split())
    _, deck, presenter = _open_presenter_from_the_deck(server, browsing)
    _wait_linked(presenter)
    first_build = deck.evaluate(
        "(i) => { var s = document.querySelectorAll('section.slide')[i]"
        ".querySelector('.step[data-b=\"0\"][data-say]'); return s ? s.dataset.say : null; }",
        index,
    )
    assert first_build and " ".join(first_build.split()) != expected, (
        "fixture drift: the topic's first build must read differently from its whole-slide script"
    )

    assert deck.get_attribute("#btnBuilds", "aria-pressed") == "true"
    _click_in_toolbar(deck, "#btnBuilds")          # Builds off
    assert deck.get_attribute("#btnBuilds", "aria-pressed") == "false"
    for _ in range(index):
        # with Builds off, Down moves one whole topic (focus is on the deck's button)
        deck.locator("#btnBuilds").press("ArrowDown")
    _wait_active(deck, topics[index].id)
    presenter.wait_for_function(
        "(text) => document.getElementById('say').textContent"
        ".replace(/\\s+/g, ' ').trim() === text",
        arg=expected,
    )
    assert presenter.text_content("#build") == "whole slide"
    assert not browsing.violations, browsing.violations


def test_tellr_s_present_button_links_the_presenter_to_the_framed_deck(server, browsing):
    topics = htmlit_deck.topics(STORY)
    page = browsing.context.new_page()
    page.goto(server + "/host")
    deck = _deck_frame(page)
    with browsing.context.expect_page() as popup:
        page.click("#present")                     # the host's click, then a postMessage round trip
    presenter = popup.value
    presenter.wait_for_load_state("load")
    assert presenter.url.startswith(server + FOLDER + "deck_presenter.html?htmlit=")
    assert "&deck=" + FRAME_NAME in presenter.url
    assert presenter.evaluate("self.origin") == "null"
    _wait_linked(presenter)                        # reached the deck through the host's frame name

    presenter.click("#nextTopic")
    _wait_active(deck, topics[1].id)
    title = deck.evaluate(
        "document.querySelector('section.slide.active').getAttribute('aria-label')"
    )
    presenter.wait_for_function(
        "(t) => document.getElementById('now').textContent === t", arg=title
    )
    assert not browsing.violations, browsing.violations


def test_the_host_frame_matches_tellr_s_frame():
    folder = REPO / "frontend/src/components/HtmlitDeck"
    bridge = (folder / "presentBridge.ts").read_text(encoding="utf-8")
    frame = (folder / "HtmlitDeckFrame.tsx").read_text(encoding="utf-8")
    assert re.search(r"HTMLIT_FRAME_NAME = '([^']+)'", bridge).group(1) == FRAME_NAME
    assert re.search(r"HTMLIT_FRAME_SANDBOX =\s*'([^']+)'", bridge).group(1) == FRAME_SANDBOX
    assert re.search(r"window\.open\(url, '([^']+)'\)", bridge).group(1) == PRESENTER_WINDOW
    assert "{ type: 'htmlit:host-cmd', cmd: 'state' }" in bridge
    assert "sandbox={HTMLIT_FRAME_SANDBOX}" in frame
    assert "name={HTMLIT_FRAME_NAME}" in frame
    assert re.search(r'allow="([^"]+)"', frame).group(1) == FRAME_ALLOW
