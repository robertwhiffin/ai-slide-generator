"""The topic ribbon's thumbnails in a real browser (Robert point 1b, Requirement 4, Task 4).

A host page frames ``/api/sessions/{id}/htmlit/topics/<id>.html?v=1`` for two topics exactly as Tellr's ribbon
(``HtmlitTopicRibbon``) does: a 1280x720 iframe with ``sandbox="allow-scripts"``, ``scrolling="no"``, ``tabindex=-1``,
``pointer-events:none``, ``loading="lazy"``, scaled by ``134 / 1280`` inside a 16:9 box 134 px wide. The topic files come
from Tellr's own topic route (found on ``sessions.router`` by its path, with the story read and the permission check
stubbed) through the real ``SecurityHeadersMiddleware``, so each thumbnail runs under the page policy it ships with.

What is pinned: the context records no CSP violation (``frame-ancestors 'self'`` must let Tellr's own page frame a
thumbnail; if it does not, the fix belongs in the route, not here); in each frame the topic on screen is that topic,
its ``section.slide`` visible and wider than 100 px; and no deck toolbar, rail or dots show.

Same rules as test_htmlit_browser.py: the module skips unless ``SHARED_BROWSER_CDP`` (attach to the shared headless
browser, one new context per test, closed after it) or ``CI`` is set. The browser fixture, the CSP violation listener
and ``_is_violation`` are that file's.
"""
from __future__ import annotations

import json
import os
import pathlib
import re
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

CDP = os.environ.get("SHARED_BROWSER_CDP")
pytestmark = [
    pytest.mark.network,
    pytest.mark.skipif(
        not (CDP or os.environ.get("CI")),
        reason="browser checks run only on the shared browser (SHARED_BROWSER_CDP) or in CI",
    ),
]

STORY = json.loads((pathlib.Path(__file__).parent / "fixtures/htmlit_stories/demo_example.json").read_text())
SESSION = "topic-ribbon-check"
TOPICS_FOLDER = f"/api/sessions/{SESSION}/htmlit/topics/"
#: ThumbnailRibbon's PREVIEW_SCALE, which HtmlitTopicRibbon copies (Correction 10).
SCALE = 134 / 1280
#: The route the brief names; its parameter name is the implementer's.
_TOPIC_ROUTE = re.compile(r"^/api/sessions/\{session_id\}/htmlit/topics/\{[A-Za-z_]+\}\.html$")


def _two_topics():
    topics = htmlit_deck.topics(STORY)
    # the first topic and a later one with a different layout
    return [topics[0].id, topics[3].id]


def _host_page(tids) -> str:
    thumbs = "".join(
        f"""<div class="thumb" style="position:relative;width:134px;padding-top:56.25%;overflow:hidden;background:#fff">
  <iframe data-topic="{tid}" title="Slide {i + 1} preview" src="{TOPICS_FOLDER}{tid}.html?v=1"
          sandbox="allow-scripts" scrolling="no" tabindex="-1" loading="lazy"
          style="position:absolute;top:0;left:0;width:1280px;height:720px;border:0;background:#fff;
                 transform:scale({SCALE!r});transform-origin:top left;pointer-events:none"></iframe>
</div>"""
        for i, tid in enumerate(tids)
    )
    return f"""<!doctype html><html><head><meta charset="utf-8"><title>Tellr ribbon</title></head>
<body style="margin:0"><div class="ribbon" style="display:flex;flex-direction:column;gap:8px;width:160px;padding:8px">
{thumbs}</div></body></html>"""


def _topic_endpoint():
    for route in sessions_routes.router.routes:
        if _TOPIC_ROUTE.match(getattr(route, "path", "")) and "GET" in getattr(route, "methods", ()):
            return route.path, route.endpoint
    pytest.fail("Tellr has no GET /api/sessions/{session_id}/htmlit/topics/{topic_id}.html route")


@pytest.fixture(scope="module")
def server(browser):  # noqa: F811
    path, endpoint = _topic_endpoint()
    app = FastAPI()
    app.add_middleware(SecurityHeadersMiddleware)
    app.add_api_route(path, endpoint, methods=["GET"], response_class=HTMLResponse)
    page_html = _host_page(_two_topics())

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
def browsing(browser):  # noqa: F811
    """One new context per test, closed after it; every CSP violation in it is recorded."""
    context = browser.new_context(viewport={"width": 1400, "height": 860})
    context.set_default_timeout(15_000)
    context.add_init_script(_REPORT_VIOLATIONS)
    violations: list = []
    context.on("console", lambda message: violations.append(message.text) if _is_violation(message.text) else None)
    try:
        yield context, violations
    finally:
        context.close()


def _thumb_frame(page, tid):
    handle = page.locator(f'iframe[data-topic="{tid}"]').element_handle()
    frame = handle.content_frame()
    for _ in range(50):
        if frame is not None:
            break
        page.wait_for_timeout(100)
        frame = handle.content_frame()
    assert frame is not None, f"the {tid} thumbnail frame never attached"
    return frame


def test_each_thumbnail_shows_its_topic_settled_with_no_chrome_and_no_csp_violation(server, browsing):
    context, violations = browsing
    tids = _two_topics()
    assert len(set(tids)) == 2
    page = context.new_page()
    response = page.goto(server + "/host")
    assert response is not None and response.ok

    for tid in tids:
        frame = _thumb_frame(page, tid)
        # The kit has opened the topic: its active section is this topic (never the deck's first by accident).
        frame.wait_for_function(
            "(id) => { var s = document.querySelector('section.slide.active');"
            " return !!s && s.dataset.slideId === id; }",
            arg=tid,
        )
        assert frame.url.startswith(server + TOPICS_FOLDER + f"{tid}.html?v=1")
        assert frame.url.endswith(f"#{tid}/settled"), frame.url
        assert frame.evaluate("self.origin") == "null", "the thumbnail must run with an opaque origin"

        slide = frame.locator(f'section.slide[data-slide-id="{tid}"]')
        assert slide.count() == 1
        assert slide.is_visible(), f"{tid}: its slide is not visible"
        box = slide.bounding_box()
        # In the frame's own pixels (Playwright does not apply the host's scale): a laid-out slide, not a sliver.
        assert box is not None and box["width"] > 100, (tid, box)

        # The only visible slide is this topic's.
        visible = frame.evaluate(
            "() => [...document.querySelectorAll('section.slide')].filter((s) => {"
            " var r = s.getBoundingClientRect(), cs = getComputedStyle(s);"
            " return r.width > 0 && r.height > 0 && cs.visibility !== 'hidden' && cs.display !== 'none'"
            " && parseFloat(cs.opacity) > 0; }).map((s) => s.dataset.slideId)"
        )
        assert visible == [tid], (tid, visible)

        for chrome in (".toolbar", ".rail", ".dots"):
            shown = [i for i in range(frame.locator(chrome).count()) if frame.locator(chrome).nth(i).is_visible()]
            assert shown == [], f"{tid}: {chrome} is visible in the thumbnail"

    assert not violations, violations
