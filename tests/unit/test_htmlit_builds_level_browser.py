"""Task 17b (phase 2) in a real browser: the Builds select's level is the level the live deck steps at.

Contract: ``.superpowers/sdd/2026-12-09-htmlit-robert-feedback/task-17b-constraints.md`` S9 and S12 "Browser". One
check: on a Medium deck a topic Medium shows whole has no build step when it is stepped with builds on; once the person
sets ``builds_level`` "on" (``with_builds_level``, then the deck served again), the same topic steps its builds.

The deck comes from Tellr's own file route through the real ``SecurityHeadersMiddleware``, framed by the Task 17a host
page (``test_htmlit_builds_medium_browser.py``) with the frame's query read from ``HtmlitDeckFrame.tsx`` and
``&builds=off`` dropped, so builds are on. The stepping is the deck engine's own ``HTMLIT_DECK.next()``.

Attach-only: the module skips unless ``SHARED_BROWSER_CDP`` is set, and it never starts or closes a browser (one new
context per test, closed after it). Every CSP violation and page error in the test's context fails it.
"""
from __future__ import annotations

import copy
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
from tests.unit.test_htmlit_builds_medium_browser import (  # noqa: F401  (frame_query is a fixture)
    FRAME_NAME,
    _host_page,
    frame_query,
)

CDP = os.environ.get("SHARED_BROWSER_CDP")
pytestmark = [
    pytest.mark.network,
    pytest.mark.skipif(not CDP, reason="attach-only: runs only on the shared browser (SHARED_BROWSER_CDP)"),
]

FIX = pathlib.Path(__file__).parent / "fixtures" / "htmlit_stories"
POV = json.loads((FIX / "pov_example.json").read_text())
WHOLE = "one-decision"          # a topic Medium shows whole (the default pick is big-picture and story)
BEFORE = "story"                # the topic just before it
AFTER = "platform"              # the topic just after it

# The story as Task 17a stores it, then the same story once the person picks On in the select.
MEDIUM_STORY, _ = htmlit_deck.with_builds(copy.deepcopy(POV))
STORIES: dict = {"medium": MEDIUM_STORY}


@pytest.fixture(scope="module")
def browser():
    """The shared headless browser, attached over CDP. Never launched and never closed here."""
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        yield p.chromium.connect_over_cdp(CDP)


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

    def load(session_id):
        return {"story": STORIES[session_id]}

    port = _free_port()
    srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    no_check = mock.patch.object(sessions_routes, "_check_deck_permission_for_session", lambda *a, **k: None)
    stored = mock.patch.object(htmlit_deck, "load", load)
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
    errors: list[str] = []
    ctx.on("console", lambda message: violations.append(message.text) if _is_violation(message.text) else None)
    ctx.on("page", lambda page: page.on("pageerror", lambda exc: errors.append(f"{page.url}: {exc}")))
    try:
        yield ctx
        assert not violations, violations
        assert not errors, errors
    finally:
        ctx.close()


def _deck(server, context, session: str):
    """The host page framing *session*'s deck with builds on; the deck's frame once it has answered."""
    page = context.new_page()
    page.goto(f"{server}/host?session={session}&builds=on", wait_until="domcontentloaded")
    deadline = time.monotonic() + 15
    deck = None
    while deck is None or "/deck.html" not in deck.url:
        if time.monotonic() > deadline:
            pytest.fail("the deck's frame did not load")
        page.wait_for_timeout(50)
        deck = page.frame(name=FRAME_NAME)
    assert "builds=off" not in deck.url
    deck.wait_for_selector("#btnPresent", state="attached")
    page.wait_for_function("() => window.__states.length > 0")
    page.wait_for_function("() => window.__state.builds === true")
    return page, deck


def _where(deck):
    s = deck.evaluate("HTMLIT_DECK.getState()")
    return (s["slideId"], "settled" if s["settled"] else s["build"])


def _step_through(deck, topic: str) -> list:
    """Every place the deck's own Next lands on *topic*, from the topic before it settled to the topic after it."""
    deck.evaluate("(t) => HTMLIT_DECK.setState({slideId: t, build: 'settled'})", BEFORE)
    deck.wait_for_function("(t) => HTMLIT_DECK.getState().slideId === t", arg=BEFORE)
    assert _where(deck) == (BEFORE, "settled")
    seen = []
    for _ in range(12):
        before = _where(deck)
        deck.evaluate("HTMLIT_DECK.next()")
        deck.wait_for_function(
            "(b) => { var s = HTMLIT_DECK.getState(); var w = s.settled ? 'settled' : s.build;"
            " return s.slideId !== b[0] || w !== b[1]; }", arg=list(before))
        where = _where(deck)
        if where[0] == AFTER:
            return seen
        assert where[0] == topic, where
        seen.append(where)
    pytest.fail(f"stepping never left {topic}: {seen}")


def test_the_select_s_on_makes_a_whole_medium_topic_step_its_builds(server, context):
    page, deck = _deck(server, context, "medium")
    assert deck.evaluate("document.body.getAttribute('data-builds-level')") == "medium"
    assert _step_through(deck, WHOLE) == [(WHOLE, "settled")], "Medium shows the topic whole: no build step"
    page.close()

    STORIES["person-on"] = htmlit_deck.with_builds_level(MEDIUM_STORY, "on")
    assert STORIES["person-on"]["deck"]["builds"] == MEDIUM_STORY["deck"]["builds"], "deck.builds stays as stored"
    page, deck = _deck(server, context, "person-on")
    assert deck.evaluate("document.body.getAttribute('data-builds-level')") == "on"
    stepped = _step_through(deck, WHOLE)
    builds = [w for w in stepped if w[1] != "settled"]
    assert builds == [(WHOLE, n) for n in range(len(builds))] and len(builds) > 2, stepped
    assert stepped[-1] == (WHOLE, "settled")
