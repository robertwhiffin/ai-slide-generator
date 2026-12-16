"""A person's own lines in a real browser: the deck applies them, the host sets one in place, the presenter edits.

host_toolbar.py's patch reads the built deck's ``tellr-lines`` block when the deck starts, takes
``{cmd:'line', id, text}`` from its parent on its own origin, and reports the line on screen with
``htmlit:host-where``. presenter_line_edit.py gives the presenter an Edit control on Read aloud and the notes when
Tellr, which opened it with ``home=``, answers its ``htmlit:line-edit-ask``; Save posts ``htmlit:line-edit`` to the
window that opened it.

The host page is test_htmlit_host_toolbar_browser.py's, plus three things Tellr does: it records
``htmlit:host-where``, it answers the presenter's ask to edit when told to, and it answers each ``htmlit:line-edit`` from its presenter
with ``htmlit:line-saved``. The deck is the demo story with two of a person's lines. The browser fixtures are that
module's, so these tests skip where it skips.
"""
from __future__ import annotations

import copy
import os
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
from tests.unit import test_htmlit_host_toolbar_browser as hostmod
from tests.unit.test_htmlit_host_toolbar_browser import browser, context  # noqa: F401  (fixtures)

pytestmark = [
    pytest.mark.network,
    pytest.mark.skipif(
        not (hostmod.CDP or os.environ.get("CI")),
        reason="browser checks run only on the shared browser (SHARED_BROWSER_CDP) or in CI",
    ),
]

TITLE_LINE = "MK-TITLE: a person's own welcome line."
NOTES = "MK-NOTE one: <b>not bold</b>.\n\nMK-NOTE two."
STORY = copy.deepcopy(hostmod.STORY)
STORY["deck"]["lines"] = {"title/settled": TITLE_LINE, "title/notes": NOTES}

_PAGE = hostmod._HOST_PAGE.replace(
    "else if (data.type === 'htmlit:host-back') window.__back.push(event.source === window.__presenter);",
    "else if (data.type === 'htmlit:host-back') window.__back.push(event.source === window.__presenter);\n"
    "    else if (event.source === frame.contentWindow && data.type === 'htmlit:host-where') window.__where = data;\n"
    "    else if (data.type === 'htmlit:line-edit-ask' && event.source === window.__presenter && window.__edit)\n"
    "      event.source.postMessage({type: 'htmlit:line-edit-ok', version: 1}, '*');\n"
    "    else if (data.type === 'htmlit:line-edit' && event.source === window.__presenter) {\n"
    "      window.__edits.push({id: data.id, text: data.text, origin: event.origin});\n"
    "      event.source.postMessage({type: 'htmlit:line-saved', id: data.id, ok: window.__saveOk,"
    " error: window.__saveOk ? undefined : 'MK-ERR: the deck changed.'}, '*');\n"
    "    }",
).replace(
    "window.__state = null;",
    "window.__state = null; window.__where = null; window.__edits = []; window.__edit = false; window.__saveOk = true;",
)
assert _PAGE.count("window.__edits") >= 2 and "htmlit:line-edit-ask" in _PAGE and "htmlit:host-where" in _PAGE


@pytest.fixture(scope="module")
def server(browser):  # noqa: F811
    app = FastAPI()
    app.add_middleware(SecurityHeadersMiddleware)
    app.add_api_route("/api/sessions/{session_id}/htmlit/{file_name}", sessions_routes.get_htmlit_file,
                      methods=["GET"], response_class=HTMLResponse)

    @app.get("/host", response_class=HTMLResponse)
    def host():
        return HTMLResponse(_PAGE)

    port = hostmod._free_port()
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


def _say(presenter) -> str:
    return presenter.evaluate("document.getElementById('say').textContent")


def _open(server, context, *, edit=False):
    page, deck = hostmod._host(server, context)
    if edit:
        page.evaluate("window.__edit = true")
    presenter = hostmod._open_presenter(page, context)
    presenter.wait_for_function("() => document.getElementById('say').textContent.length > 0")
    return page, deck, presenter


def test_the_deck_applies_the_stored_lines_and_reports_where_it_is(server, context):  # noqa: F811
    page, deck, presenter = _open(server, context)
    assert _say(presenter) == TITLE_LINE
    notes = presenter.evaluate("[...document.querySelectorAll('#notes p')].map(p => p.innerHTML)")
    assert notes == ["MK-NOTE one: &lt;b&gt;not bold&lt;/b&gt;.", "MK-NOTE two."], "notes are plain text paragraphs"
    page.wait_for_function("() => window.__where && window.__where.sayId === 'title/settled'")
    where = page.evaluate("window.__where")
    assert where["say"] == TITLE_LINE and where["notesId"] == "title/notes" and where["notes"] == NOTES
    assert where["slideId"] == "title" and where["build"] == "settled"

    deck.evaluate("window.focus()")
    page.keyboard.press("ArrowDown")                     # the next topic opens on its first build
    page.wait_for_function("() => window.__where && window.__where.sayId === 'big-picture/0'")
    assert page.evaluate("window.__where.notesId") == "big-picture/notes"


def test_a_line_command_from_the_parent_updates_the_open_presenter_in_place(server, context):  # noqa: F811
    page, deck, presenter = _open(server, context)
    page.evaluate("window.__cmd({cmd: 'line', id: 'title/settled', text: 'MK-CHANGED in place.'})")
    presenter.wait_for_function("() => document.getElementById('say').textContent === 'MK-CHANGED in place.'")
    page.wait_for_function("() => window.__where && window.__where.say === 'MK-CHANGED in place.'")
    assert presenter.text_content("#link") == "deck: linked", "no reload: the presenter stays linked"

    # an empty line puts back html-it's own text, the one the deck was built with
    built = htmlit_deck.topics({k: v for k, v in STORY.items()})[0].settled_say
    page.evaluate("window.__cmd({cmd: 'line', id: 'title/settled', text: ''})")
    presenter.wait_for_function("(t) => document.getElementById('say').textContent === t", arg=built)

    # the deck's own window, an unknown id, or a non-string text is not heard
    deck.evaluate("window.postMessage({type: 'htmlit:host-cmd', cmd: 'line', id: 'title/settled', text: 'MK-SELF'}, '*')")
    page.evaluate("window.__cmd({cmd: 'line', id: 'nope/settled', text: 'MK-NOPE'})")
    page.evaluate("window.__cmd({cmd: 'line', id: 'title/settled', text: 42})")
    page.evaluate("window.__cmd({cmd: 'state'})")
    page.wait_for_timeout(300)
    assert _say(presenter) == built


def test_the_presenter_edits_read_aloud_and_posts_it_to_tellr(server, context):  # noqa: F811
    page, deck, presenter = _open(server, context, edit=True)
    presenter.wait_for_selector('[data-line-edit="say"]')
    presenter.click('[data-line-edit="say"]')
    box = presenter.locator('[data-line-editor="say"] textarea')
    assert box.input_value() == TITLE_LINE
    box.fill("MK-EDITED from the presenter.")
    box.press("ArrowRight")                               # a key in the box is text, not the presenter's next
    presenter.locator('[data-line-editor="say"] button', has_text="Save").click()
    page.wait_for_function("() => window.__edits.length === 1")
    edit = page.evaluate("window.__edits[0]")
    assert edit["id"] == "title/settled" and edit["text"] == "MK-EDITED from the presenter."
    presenter.wait_for_function("() => document.querySelector('[data-line-editor=\"say\"]').hidden")
    assert page.evaluate("window.__where.build") == "settled", "the arrow key in the box did not move the deck"

    # a refused save keeps the editor open and shows Tellr's reason
    page.evaluate("window.__saveOk = false")
    presenter.click("#notesBtn")                          # the notes drawer opens, with its Edit control
    presenter.click('[data-line-edit="notes"]')
    notes = presenter.locator('[data-line-editor="notes"] textarea')
    assert notes.input_value() == NOTES
    presenter.locator('[data-line-editor="notes"] button', has_text="Save").click()
    presenter.wait_for_function(
        "() => document.querySelector('[data-line-editor=\"notes\"] [role=status]').textContent.includes('MK-ERR')")
    assert not presenter.evaluate("document.querySelector('[data-line-editor=\"notes\"]').hidden")
    assert page.evaluate("window.__edits[1].id") == "title/notes"


def test_without_tellr_s_yes_the_presenter_stays_read_only(server, context):  # noqa: F811
    page, deck, presenter = _open(server, context)
    presenter.wait_for_timeout(1500)                      # the presenter has asked, and asked again
    assert presenter.locator("[data-line-edit]").count() == 0
    from urllib.parse import parse_qs, urlparse

    assert "edit" not in parse_qs(urlparse(presenter.url).query), "the presenter's address is unchanged"


def test_host_where_carries_html_it_s_own_do_cue_for_each_build_the_settled_view_builds_off_and_none(server, context, monkeypatch):  # noqa: F811
    """Task 16e rule 15: ``htmlit:host-where`` carries ``cue``, html-it's own "Do" line for what is on screen: the
    build's ``data-cue``, the topic's ``data-settled-cue`` when settled or with builds off, and ``""`` for a topic
    with none. The expected cues come from the story (each act's ``cue``) and the built deck's own attributes."""
    # Integration (Task 17a's Medium default): this test steps through every live-demo act, html-it's own builds, so
    # its story is pinned to builds level On (Medium shows live-demo whole; test_htmlit_cross_task_browser.py covers
    # the cue on a merged Medium build).
    monkeypatch.setitem(STORY["deck"], "builds", {"level": "on"})
    acts = [a["cue"] for a in STORY["deck"]["live_demo"]["acts"]]
    assert len(acts) >= 2 and all(isinstance(c, str) and c for c in acts)
    page, deck = hostmod._host(server, context)
    # fixture facts, read from the built deck: the demo topic's settled cue, and a topic with no cue at all
    settled = deck.evaluate("() => document.querySelector('section.slide[data-slide-id=\"live-demo\"]').dataset.settledCue")
    assert settled == "Switch to the workspace. The runbook lists every link in order."
    assert deck.evaluate("() => { var s = document.querySelector('section.slide[data-slide-id=\"title\"]');"
                         " return !s.hasAttribute('data-settled-cue') && !s.querySelector('[data-cue]'); }")

    page.wait_for_function("() => window.__where && window.__where.slideId === 'title'")
    assert page.evaluate("window.__where.cue") == "", "a topic with no cue reports an empty cue"

    page.evaluate("window.__cmd({cmd: 'goto', id: 'live-demo'})")
    page.wait_for_function("() => window.__where && window.__where.slideId === 'live-demo' && window.__where.build === 0")
    assert page.evaluate("window.__where.cue") == acts[0]
    deck.evaluate("window.focus()")
    page.keyboard.press("ArrowRight")
    page.wait_for_function("() => window.__where.slideId === 'live-demo' && window.__where.build === 1")
    assert page.evaluate("window.__where.cue") == acts[1]
    for _ in range(len(acts)):
        if page.evaluate("window.__where.build") == "settled":
            break
        before = page.evaluate("window.__where.build")
        page.keyboard.press("ArrowRight")
        page.wait_for_function("(b) => window.__where.build !== b", arg=before)
    assert page.evaluate("[window.__where.slideId, window.__where.build]") == ["live-demo", "settled"]
    assert page.evaluate("window.__where.cue") == settled

    # builds off: the whole slide shows, so the cue is the settled one
    page.evaluate("window.__cmd({cmd: 'goto', id: 'title'})")
    page.wait_for_function("() => window.__where.slideId === 'title'")
    page.evaluate("window.__cmd({cmd: 'builds', value: false})")
    hostmod._state(page, "builds", False)
    page.evaluate("window.__cmd({cmd: 'goto', id: 'live-demo'})")
    page.wait_for_function("() => window.__where.slideId === 'live-demo'")
    assert page.evaluate("window.__where.cue") == settled
    page.evaluate("window.__cmd({cmd: 'goto', id: 'title'})")
    page.wait_for_function("() => window.__where.slideId === 'title'")
    assert page.evaluate("window.__where.cue") == ""
