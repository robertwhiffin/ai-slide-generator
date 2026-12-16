"""A Builds toggle in the editor (off by default) and in Present (Task 2b, Morgan 2026-12-10), in a real browser.

Two kit patches, read with the supervisor's rulings (task-2b-constraints.md):

* ``builds_toggle.py`` (the deck): the linked presenter's ``{type:'htmlit:cmd', cmd:'builds', value, token}`` runs the
  kit's own ``setBuilds(value)``, only with the presenter's link token, a boolean value, never in an ``?embed=1``
  preview, and only when the deck has builds. Every presenter sync carries ``builds`` and ``hasBuilds``. On the host's
  ``{cmd:'state'}`` the framed deck posts ``{type:'htmlit:host-builds', version:1, has}`` to its parent, on its own
  origin, and nothing else.
* ``presenter_builds.py`` (the presenter): a ``#buildsBtn`` right after ``#notesBtn``, hidden unless the last sync said
  ``hasBuilds === true``, reading ``Builds on`` / ``Builds off`` (``aria-pressed`` to match) from the last sync. A click
  sends the deck the opposite of the last synced ``builds``; the button changes only on the deck's next sync. With
  builds off, the presenter's script row, build pill and next preview follow html-it's own code (``/whole``, "whole
  slide", the next topic settled).

The host page does what Tellr does (HtmlitDeckFrame.tsx): it frames ``deck.html`` with the query read from the
``.tsx`` (``?v=1&builds=off``), opens the presenter from its Present button with ``deck=htmlit-deck`` and ``home=``,
and mirrors Tellr's Task 2b Present rule and its Builds click (test_tellr_s_builds_click_is_mirrored keeps the mirror
in step with the source). Its ``window.__toggle()`` is Tellr's bar button.

A deck with no builds: html-it's builder gives every content topic build steps, so a story cannot ask for none. The
server here serves the fixture's deck with every ``data-b`` attribute removed (the kit's ``maxBuild`` then is -1 for
every topic, which is the kit's own "no build steps: the topic opens settled", and its Builds button hides). That
deck is served only for the session ``NO_BUILDS_SESSION``, through the same route and middleware.

Same rules as test_htmlit_host_toolbar_browser.py: the module skips unless ``SHARED_BROWSER_CDP`` (attach to the shared
headless browser, one new context per test, closed after it) or ``CI`` is set; the files come from Tellr's own route
through the real ``SecurityHeadersMiddleware``, so the deck and the presenter run with opaque origins, as in Tellr.
Every CSP violation in a test's context fails that test.

SABOTAGE (for the reviewer):
  - drop the deck's token check                 -> "without the presenter's link token" RED.
  - drop the deck's ``has`` check               -> "no builds ... changes nothing" RED.
  - post host-builds before the host asks       -> "only after the host asks" RED.
  - the presenter button flips on click itself  -> "changes only on the deck's next sync" RED.
  - leave the button shown with no builds       -> "hides #buildsBtn" RED.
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
from tests.unit.test_htmlit_browser import _REPORT_VIOLATIONS, _free_port, _is_violation
from tests.unit.test_htmlit_browser import browser  # noqa: F401  (fixture)
from tests.unit.test_htmlit_builds_present_browser import FRAME_SOURCE, RULE_TEXTS, _tellr_query_template

CDP = os.environ.get("SHARED_BROWSER_CDP")
pytestmark = [
    pytest.mark.network,
    pytest.mark.skipif(
        not (CDP or os.environ.get("CI")),
        reason="browser checks run only on the shared browser (SHARED_BROWSER_CDP) or in CI",
    ),
]

STORY = json.loads((pathlib.Path(__file__).parent / "fixtures/htmlit_stories/demo_example.json").read_text())
# Task 17a: this file is about the Builds toggle over html-it's own builds, so its deck is pinned to builds level On
# (Medium, the default, shows most topics whole; test_htmlit_builds_medium_browser.py presents that).
STORY["deck"]["builds"] = {"level": "on"}
NO_BUILDS = json.loads(json.dumps(STORY))   # a distinct object: the server serves it with every build step removed
FRAME_NAME = "htmlit-deck"
FRAME_SANDBOX = "allow-scripts allow-popups allow-popups-to-escape-sandbox allow-modals allow-downloads"
SESSION = "builds-toggle-check"
NO_BUILDS_SESSION = "builds-toggle-none"
HOME_PATH = f"/sessions/{SESSION}/edit"
HOST_BUILDS_TRUE = {"type": "htmlit:host-builds", "version": 1, "has": True}
HOST_BUILDS_FALSE = {"type": "htmlit:host-builds", "version": 1, "has": False}
_DATA_B = re.compile(r'\sdata-b="\d+"')


def _host_page(query: str) -> str:
    """Tellr's frame and Present, plus a recorder of every message in and out. ``?session=`` picks the stored deck,
    ``?ask=0`` skips the load-time state ask, ``?embed=1`` frames the deck as a presenter preview."""
    return f"""<!doctype html><html><head><meta charset="utf-8"><title>Tellr host</title></head><body>
<button id="present" type="button">Present</button>
<iframe name="{FRAME_NAME}" sandbox="{FRAME_SANDBOX}"
        allow="fullscreen; clipboard-write" style="width:1360px;height:765px;border:0"></iframe>
<script>
(function () {{
  var q = new URLSearchParams(location.search);
  var folder = '/api/sessions/' + (q.get('session') || '{SESSION}') + '/htmlit/';
  var frame = document.querySelector('iframe[name="{FRAME_NAME}"]');
  window.__state = null; window.__states = []; window.__sent = []; window.__log = []; window.__hostBuilds = [];
  window.__wheres = [];
  // Tellr's two refs (HtmlitDeckFrame.tsx): the person's own Builds choice outside Present, and the last present.
  var wantBuilds = {{current: false}}, wasPresent = {{current: false}};
  function cmd(message) {{
    var full = Object.assign({{type: 'htmlit:host-cmd'}}, message);
    window.__sent.push(full); window.__log.push({{out: full}});
    frame.contentWindow.postMessage(full, '*');
  }}
  window.__cmd = cmd;
  // Tellr's Builds button: send the opposite of the reported state; outside Present it is the person's own choice.
  window.__toggle = function () {{
    var value = !(window.__state && window.__state.builds === true);
    cmd({{cmd: 'builds', value: value}});
    if (!wasPresent.current) wantBuilds.current = value;
  }};
  if (q.get('ask') !== '0') frame.addEventListener('load', function () {{ cmd({{cmd: 'state'}}); }});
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
      window.open(url, 'htmlit-presenter');
    }}
    window.addEventListener('message', onMessage);
    cmd({{cmd: 'state'}});
  }}
  document.getElementById('present').addEventListener('click', present);
  window.addEventListener('message', function (event) {{
    var data = event.data;
    if (!data || typeof data !== 'object' || event.source !== frame.contentWindow) return;
    window.__log.push({{in: data}});
    if (data.type === 'htmlit:host-builds') {{ window.__hostBuilds.push(data); return; }}
    if (data.type === 'htmlit:host-where') {{ window.__wheres.push(data); return; }}
    if (data.type !== 'htmlit:host-state') return;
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
  var embed = q.get('embed') === '1' ? '&embed=1' : '';
  frame.src = folder + 'deck.html{query}' + embed;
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
    assert query == "?v=1&builds=off"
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

    real_render = htmlit_deck.render

    def render(story, which):
        if story is NO_BUILDS:
            out = real_render(STORY, which)
            return _DATA_B.sub("", out) if which == "deck.html" else out
        return real_render(story, which)

    def load(session_id):
        return {"story": NO_BUILDS if session_id == NO_BUILDS_SESSION else STORY}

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


def _host(server, context, params: str = "", wait_state: bool = True):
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
    deck.wait_for_selector("#btnPresent", state="attached")
    if wait_state:
        page.wait_for_function("() => window.__states.length > 0")     # the deck answered the load-time ask
    return page, deck


def _round_trip(page):
    """Ask the deck for its state and wait for the answer, so every message sent before has landed."""
    count = page.evaluate("window.__states.length")
    page.evaluate("window.__cmd({cmd: 'state'})")
    page.wait_for_function("(n) => window.__states.length > n", arg=count)


def _builds_sent(page):
    return page.evaluate("window.__sent.filter(function (m) { return m.cmd === 'builds'; })")


def _deck_state(deck):
    return deck.evaluate("HTMLIT_DECK.getState()")


def _open_presenter(page, context):
    with context.expect_page() as popup:
        page.click("#present")
    presenter = popup.value
    presenter.wait_for_load_state("load")
    presenter.wait_for_function("() => document.getElementById('link').textContent === 'deck: linked'")
    page.wait_for_function("() => window.__state.present === true")
    return presenter


def _button(presenter):
    return presenter.evaluate(
        "() => { var b = document.getElementById('buildsBtn'); if (!b) return null;"
        " return {hidden: b.hidden, text: b.textContent.trim(), pressed: b.getAttribute('aria-pressed'),"
        " type: b.getAttribute('type'), after: b.previousElementSibling && b.previousElementSibling.id}; }")


def _wait_button(presenter, text: str):
    presenter.wait_for_function(
        "(t) => { var b = document.getElementById('buildsBtn'); return !!b && !b.hidden && b.textContent.trim() === t; }",
        arg=text)


def _slide_attr(deck, index: int, name: str) -> str:
    return deck.evaluate("([i, n]) => document.querySelectorAll('section[data-slide-id]')[i].getAttribute(n)",
                         [index, name])


def _post_from_presenter(presenter, message: dict, token: str | None = "own"):
    """Posts one htmlit:cmd from the presenter window to the deck's frame, as html-it's cmd() does (target '*': the
    presenter's origin is opaque). ``token='own'`` uses the presenter's own link token from its address."""
    presenter.evaluate(
        "([m, t]) => { var own = new URLSearchParams(location.search).get('htmlit');"
        " var msg = Object.assign({}, m); if (t === 'own') msg.token = own; else if (t !== null) msg.token = t;"
        " window.opener['htmlit-deck'].postMessage(msg, '*'); }",
        [message, token])


# --- the deck reports whether it has builds -----------------------------------------------------------------------


def test_the_deck_reports_it_has_builds_only_after_the_host_asks_once_per_ask(server, context):
    page, deck = _host(server, context)
    _round_trip(page)
    _round_trip(page)
    page.wait_for_function("() => window.__hostBuilds.length >= 3")
    page.wait_for_timeout(300)
    log = page.evaluate("window.__log")
    first_ask = next(i for i, e in enumerate(log) if "out" in e and e["out"].get("cmd") == "state")
    assert not [e for e in log[:first_ask] if "in" in e], "the deck posts nothing before the host asks"
    assert page.evaluate("window.__hostBuilds") == [HOST_BUILDS_TRUE] * 3, "one exact report per state ask"
    asks = [e for e in log if "out" in e and e["out"].get("cmd") == "state"]
    assert len(asks) == 3
    # the deck has builds, as the kit sees it: its own Builds button shows
    assert deck.evaluate("!document.getElementById('btnBuilds').hidden")


def test_the_deck_posts_no_builds_report_before_the_host_asks_or_as_a_preview(server, context):
    page, deck = _host(server, context, "?ask=0", wait_state=False)
    page.wait_for_timeout(800)
    assert page.evaluate("window.__log") == [], "nothing before the host asks"

    page, deck = _host(server, context, "?embed=1", wait_state=False)
    page.wait_for_timeout(800)
    assert page.evaluate("window.__hostBuilds") == [], "an ?embed=1 preview never reports"
    assert page.evaluate("window.__log.filter(function (e) { return 'in' in e; })") == []


# --- Present and the presenter's toggle -----------------------------------------------------------------------------


def test_present_turns_builds_on_and_the_presenter_shows_builds_on_after_topic_notes(server, context):
    page, deck = _host(server, context)
    presenter = _open_presenter(page, context)
    page.wait_for_function("() => window.__state.builds === true")
    _wait_button(presenter, "Builds on")
    assert _button(presenter) == {"hidden": False, "text": "Builds on", "pressed": "true", "type": "button",
                                  "after": "notesBtn"}
    assert _builds_sent(page) == [{"type": "htmlit:host-cmd", "cmd": "builds", "value": True}]


def test_the_presenter_s_toggle_turns_the_presented_deck_s_builds_off_and_on(server, context):
    topics = htmlit_deck.topics(STORY)
    page, deck = _host(server, context)
    presenter = _open_presenter(page, context)
    page.wait_for_function("() => window.__state.builds === true")
    _wait_button(presenter, "Builds on")

    # step into topic 1's first build, as Task 2's Present does
    presenter.click("#next-btn")
    deck.wait_for_function("() => { var s = HTMLIT_DECK.getState(); return s.topic === 1 && s.build === 0; }")
    presenter.wait_for_function("() => /^build 1 of /.test(document.getElementById('build').textContent)")

    # Builds off, from the presenter
    presenter.click("#buildsBtn")
    page.wait_for_function("() => window.__state.builds === false")
    state = _deck_state(deck)
    assert (state["topic"], state["slideId"], state["settled"]) == (1, topics[1].id, True)
    assert deck.evaluate("document.body.classList.contains('builds-off')")
    _wait_button(presenter, "Builds off")
    assert _button(presenter)["pressed"] == "false"
    # the script row reads the topic's whole-slide line, the pill says so, and the next preview is the next topic
    whole = _slide_attr(deck, 1, "data-whole-say")
    assert whole, "the fixture's topic 1 carries a whole-slide line"
    presenter.wait_for_function("() => document.getElementById('build').textContent === 'whole slide'")
    assert presenter.evaluate("document.getElementById('say').textContent") == whole
    next_title = _slide_attr(deck, 2, "aria-label")
    assert presenter.evaluate("document.getElementById('nextCap').textContent") == f"{next_title} · whole slide"
    # while presenting, the host enforces nothing: the deck's builds:false report posts no builds command
    _round_trip(page)
    page.wait_for_timeout(600)          # longer than the kit's 500 ms presenter check
    assert _builds_sent(page) == [{"type": "htmlit:host-cmd", "cmd": "builds", "value": True}]
    assert page.evaluate("window.__state.builds") is False

    # Builds on again, from the presenter: the current topic stays settled, the next topic opens at its first build
    presenter.click("#buildsBtn")
    page.wait_for_function("() => window.__state.builds === true")
    assert not deck.evaluate("document.body.classList.contains('builds-off')")
    state = _deck_state(deck)
    assert (state["topic"], state["settled"]) == (1, True)
    _wait_button(presenter, "Builds on")
    assert _button(presenter)["pressed"] == "true"
    presenter.wait_for_function("() => document.getElementById('build').textContent === 'settled'")
    assert presenter.evaluate("document.getElementById('nextCap').textContent").startswith(f"{next_title} · build 1 of ")
    assert _builds_sent(page) == [{"type": "htmlit:host-cmd", "cmd": "builds", "value": True}]

    # closing Present puts back the person's own choice: off, since they never turned Builds on
    presenter.close()
    page.wait_for_function("() => window.__state.present === false")
    page.wait_for_function("() => window.__state.builds === false")
    assert _builds_sent(page) == [
        {"type": "htmlit:host-cmd", "cmd": "builds", "value": True},
        {"type": "htmlit:host-cmd", "cmd": "builds", "value": False},
    ]


def test_the_presenter_s_button_changes_only_on_the_deck_s_next_sync(server, context):
    """The click sends the command; the label follows the deck's answer, not the click: right after the click (before
    any message can arrive) the button still reads what the last sync said."""
    page, deck = _host(server, context)
    presenter = _open_presenter(page, context)
    _wait_button(presenter, "Builds on")
    at_click = presenter.evaluate(
        "() => { var b = document.getElementById('buildsBtn'); b.click();"
        " return [b.textContent.trim(), b.getAttribute('aria-pressed')]; }")
    assert at_click == ["Builds on", "true"]
    page.wait_for_function("() => window.__state.builds === false")
    _wait_button(presenter, "Builds off")
    assert _button(presenter)["pressed"] == "false"


def test_closing_present_puts_back_builds_on_when_the_person_had_turned_them_on(server, context):
    page, deck = _host(server, context)
    page.evaluate("window.__toggle()")                       # the editor's Builds: on, before Present
    page.wait_for_function("() => window.__state.builds === true")
    presenter = _open_presenter(page, context)
    _wait_button(presenter, "Builds on")
    presenter.click("#buildsBtn")                            # off while presenting
    page.wait_for_function("() => window.__state.builds === false")
    _wait_button(presenter, "Builds off")
    presenter.close()
    page.wait_for_function("() => window.__state.present === false")
    page.wait_for_function("() => window.__state.builds === true")
    assert not deck.evaluate("document.body.classList.contains('builds-off')")
    assert _builds_sent(page) == [
        {"type": "htmlit:host-cmd", "cmd": "builds", "value": True},   # the person's click
        {"type": "htmlit:host-cmd", "cmd": "builds", "value": True},   # Present closing puts it back
    ]


# --- what the deck refuses ------------------------------------------------------------------------------------------


def test_a_builds_command_without_the_presenter_s_link_token_changes_nothing(server, context):
    page, deck = _host(server, context)
    presenter = _open_presenter(page, context)
    page.wait_for_function("() => window.__state.builds === true")
    _wait_button(presenter, "Builds on")
    before = len(page.evaluate("window.__states"))

    _post_from_presenter(presenter, {"type": "htmlit:cmd", "cmd": "builds", "value": False}, token="not-the-token")
    _post_from_presenter(presenter, {"type": "htmlit:cmd", "cmd": "builds", "value": False}, token=None)
    _post_from_presenter(presenter, {"type": "htmlit:cmd", "cmd": "builds", "value": "off"})      # not a boolean
    _post_from_presenter(presenter, {"type": "htmlit:cmd", "cmd": "build", "value": False})       # not the name
    # the host page is the deck's parent on another origin, and has the token in hand: still not the presenter
    token = presenter.evaluate("new URLSearchParams(location.search).get('htmlit')")
    page.evaluate("(t) => document.querySelector('iframe').contentWindow.postMessage("
                  "{type: 'htmlit:cmd', cmd: 'builds', value: false, token: t}, '*')", token)
    _round_trip(page)
    page.wait_for_timeout(300)
    assert page.evaluate("window.__state.builds") is True
    assert not deck.evaluate("document.body.classList.contains('builds-off')")
    assert all(s["builds"] is True for s in page.evaluate("window.__states")[before:])
    assert _button(presenter)["text"] == "Builds on"

    # positive control: the same message with the presenter's own token turns builds off
    _post_from_presenter(presenter, {"type": "htmlit:cmd", "cmd": "builds", "value": False})
    page.wait_for_function("() => window.__state.builds === false")
    _wait_button(presenter, "Builds off")


def test_a_deck_with_no_builds_reports_has_false_and_its_presenter_hides_the_toggle(server, context):
    page, deck = _host(server, context, f"?session={NO_BUILDS_SESSION}")
    # the served deck has no build steps at all, and the kit hides its own Builds button
    assert deck.evaluate("document.querySelectorAll('.step[data-b]').length") == 0
    assert deck.evaluate("HTMLIT_DECK.listStates().filter(function (s) { return typeof s.build === 'number'; }).length") == 0
    assert deck.evaluate("document.getElementById('btnBuilds').hidden")
    page.wait_for_function("() => window.__hostBuilds.length > 0")
    assert page.evaluate("window.__hostBuilds") == [HOST_BUILDS_FALSE]

    presenter = _open_presenter(page, context)
    presenter.wait_for_function("() => !!document.getElementById('buildsBtn')")
    presenter.wait_for_timeout(300)
    button = _button(presenter)
    assert button["hidden"] is True, "a deck with no builds hides the presenter's toggle"
    assert button["after"] == "notesBtn"
    assert presenter.is_hidden("#buildsBtn")

    # and the deck takes no builds command from its presenter, even with the right token. (Present opening still
    # sends the kit's own builds on, which its host block runs: a deck with no builds shows every topic whole anyway.)
    page.wait_for_function("() => window.__state.builds === true")
    builds_now = page.evaluate("window.__state.builds")
    _post_from_presenter(presenter, {"type": "htmlit:cmd", "cmd": "builds", "value": not builds_now})
    _round_trip(page)
    page.wait_for_timeout(300)
    assert page.evaluate("window.__state.builds") is builds_now
    assert _button(presenter)["hidden"] is True


def test_tellr_s_builds_click_is_mirrored():
    """The host page above mirrors HtmlitDeckFrame.tsx: the Present rule and the Builds click."""
    frame = FRAME_SOURCE.read_text(encoding="utf-8")
    page = _host_page("?v=1&builds=off")
    for text in RULE_TEXTS:
        assert text in page, f"the host page lacks {text!r}"
        assert text in frame, f"HtmlitDeckFrame.tsx lacks {text!r}"
    # the click: the person's own choice changes only outside Present
    assert "if (!wasPresent.current) wantBuilds.current = value;" in page
    assert "if (!wasPresent.current) wantBuilds.current = value;" in frame
    assert "'htmlit:host-builds'" in frame and "data.version === 1" in frame and "typeof data.has === 'boolean'" in frame
