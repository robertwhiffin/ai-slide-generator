"""Task 17a in a real browser: a Medium deck in Tellr's frame, presented (Morgan, 2026-12-14).

The brief is ``TASK-17-builds-medium.md`` (Task 17a, Behaviour 3, 4, 7 and 10, Morgan's answer 4); the mechanics are
the supervisor's ``task-17a-constraints.md`` (C3, C4, C7 "Browser"). What is pinned here, on the deck html-it's
builder writes with Tellr's ``builds_level.py`` patch, run by html-it's own engine and presenter:

* With Present on (builds on), the deck builds only on the topics ``deck.builds.topics`` lists, 2 builds each. At
  build 2 every step the merge folded into it is spotted together, then the topic settles. Every other topic is one
  settled view.
* On a topic Medium shows whole, the presenter reads the whole-slide script with builds on and with builds off (its
  settled script is its whole-slide script). On the On deck the same topic, settled, reads its own settled script.
* A stored move on a whole topic's box lands where it lands on the On deck (ids are child-index paths, and the level
  moves no element).
* A stored line for a build the merge folds away changes nothing on the Medium deck, and is live on the On deck.

The host page does what Tellr does (HtmlitDeckFrame.tsx): it frames ``deck.html`` with the query read from the
``.tsx`` (``?v=1&builds=off``), opens the presenter from its Present button, and mirrors Tellr's Task 2b Present rule
(``RULE_TEXTS``, kept in step by test_htmlit_builds_present_browser.py). ``?session=`` picks the stored story;
``?builds=on`` frames the deck without ``&builds=off``. The stepping is the presenter's own Next button; the classes
and the presenter's payloads are read from the live pages, never recomputed here.

Same rules as test_htmlit_builds_toggle_browser.py: the module skips unless ``SHARED_BROWSER_CDP`` (attach to the
shared headless browser, one new context per test, closed after it) or ``CI`` is set; the files come from Tellr's own
route through the real ``SecurityHeadersMiddleware``. Every CSP violation and page error in a test's context fails it.
"""
from __future__ import annotations

import copy
import html as _html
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
from tests.unit.test_htmlit_builds_present_browser import RULE_TEXTS, _tellr_query_template

CDP = os.environ.get("SHARED_BROWSER_CDP")
pytestmark = [
    pytest.mark.network,
    pytest.mark.skipif(
        not (CDP or os.environ.get("CI")),
        reason="browser checks run only on the shared browser (SHARED_BROWSER_CDP) or in CI",
    ),
]

FIX = pathlib.Path(__file__).parent / "fixtures" / "htmlit_stories"
POV = json.loads((FIX / "pov_example.json").read_text())
FRAME_NAME = "htmlit-deck"
FRAME_SANDBOX = "allow-scripts allow-popups allow-popups-to-escape-sandbox allow-modals allow-downloads"
HOME_PATH = "/sessions/builds-medium/edit"
COST = 'section[data-slide-id="one-decision"] [data-build-id="cost"]'   # a card of a topic Medium shows whole
FOLDED_LINE = "MK-FOLDED evidence line."


def _at(story: dict, builds) -> dict:
    out = copy.deepcopy(story)
    if builds is not ...:
        out.setdefault("deck", {})["builds"] = copy.deepcopy(builds)
    return out


# Sessions the server answers; a test may add one before it opens the page.
STORIES: dict = {
    "pick": _at(POV, {"level": "medium", "topics": ["story", "one-decision"]}),
    "default": _at(POV, ...),                                   # no field: Medium on big-picture and story
    "on": _at(POV, {"level": "on"}),
}


def _host_page(query: str) -> str:
    return f"""<!doctype html><html><head><meta charset="utf-8"><title>Tellr host</title>
<style>html,body{{margin:0;padding:0}}</style></head><body>
<button id="present" type="button">Present</button>
<iframe name="{FRAME_NAME}" sandbox="{FRAME_SANDBOX}"
        allow="fullscreen; clipboard-write" style="display:block;width:1360px;height:765px;border:0"></iframe>
<script>
(function () {{
  var q = new URLSearchParams(location.search);
  var folder = '/api/sessions/' + (q.get('session') || 'pick') + '/htmlit/';
  var frame = document.querySelector('iframe[name="{FRAME_NAME}"]');
  window.__state = null; window.__states = []; window.__sent = [];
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
      window.open(url, 'htmlit-presenter');
    }}
    window.addEventListener('message', onMessage);
    cmd({{cmd: 'state'}});
  }}
  document.getElementById('present').addEventListener('click', present);
  window.addEventListener('message', function (event) {{
    var data = event.data;
    if (!data || typeof data !== 'object' || event.source !== frame.contentWindow) return;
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
  var query = '{query}';
  if (q.get('builds') === 'on') query = query.replace('&builds=off', '');
  frame.src = folder + 'deck.html' + query;
}})();
</script></body></html>"""


@pytest.fixture(scope="module")
def frame_query():
    template = _tellr_query_template()
    if template is None:
        pytest.fail("cannot read the frame's src template from HtmlitDeckFrame.tsx")
    query = template.replace("${frameVersion}", "1")
    assert query == "?v=1&builds=off", f"the frame's src changed: {template!r}"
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


def _host(server, context, params: str = ""):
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
    page.wait_for_function("() => window.__states.length > 0")     # the deck answered the load-time ask
    return page, deck


# Records every htmlit:sync payload the presenter window receives, from its first load on.
_SYNC_RECORDER = ("window.__syncs = []; window.addEventListener('message', function (e) {"
                  " if (e.data && e.data.type === 'htmlit:sync') window.__syncs.push(e.data); });")


def _open_presenter(page, context):
    context.add_init_script(_SYNC_RECORDER)
    with context.expect_page() as popup:
        page.click("#present")
    presenter = popup.value
    presenter.wait_for_load_state("load")
    presenter.wait_for_function("() => document.getElementById('link').textContent === 'deck: linked'")
    page.wait_for_function("() => window.__state.present === true")
    page.wait_for_function("() => window.__state.builds === true")
    return presenter


def _where(deck):
    s = deck.evaluate("HTMLIT_DECK.getState()")
    return (s["slideId"], "settled" if s["settled"] else s["build"])


def _next(presenter, deck):
    before = _where(deck)
    presenter.click("#next-btn")
    deck.wait_for_function(
        "(b) => { var s = HTMLIT_DECK.getState(); var w = s.settled ? 'settled' : s.build;"
        " return s.slideId !== b[0] || w !== b[1]; }", arg=list(before))
    return _where(deck)


def _classes(deck, topic: str) -> dict:
    """Each build step of a topic (by data-build-id): which of the engine's three build classes it carries."""
    return deck.evaluate(
        "(t) => { var out = {}; document.querySelectorAll('section[data-slide-id=\"' + t + '\"] [data-build-id]')"
        ".forEach(function (el) { out[el.dataset.buildId] = ['is-spotted', 'is-receded', 'is-hidden'].filter("
        "function (c) { return el.classList.contains(c); }); }); return out; }", topic)


def _section_class(deck, topic: str) -> list:
    return deck.evaluate("(t) => Array.prototype.slice.call(document.querySelector("
                         "'section[data-slide-id=\"' + t + '\"]').classList)", topic)


_AT = ("function at(d, w) { return d.state.slideId === w[0] && (w[1] === 'settled' ? d.state.settled === true"
       " : (d.state.settled === false && d.state.build === w[1])); }")


def _last_sync(presenter, where):
    """The last sync the presenter received for *where* (slideId, build or 'settled'), waited for."""
    presenter.wait_for_function(
        "(w) => { " + _AT + " return window.__syncs.some(function (d) { return at(d, w); }); }", arg=list(where))
    return presenter.evaluate(
        "(w) => { " + _AT + " return window.__syncs.filter(function (d) { return at(d, w); }).pop(); }", list(where))


def _topic(story: dict, tid: str):
    return next(t for t in htmlit_deck.topics(story) if t.id == tid)


def _on_steps(story: dict, tid: str) -> dict:
    """The data-say of each build step of a topic in the On deck, unescaped, by data-build-id (Python-side, from the
    built HTML, to compare the presenter's reading with)."""
    section = htmlit_deck.topic_sections(htmlit_deck.on_deck(story))[tid]
    out = {}
    for tag in re.findall(r"<[a-zA-Z][^>]*\sdata-b=\"\d+\"[^>]*>", section):
        bid = re.search(r'\sdata-build-id="([^"]*)"', tag).group(1)
        say = re.search(r'\sdata-say="([^"]*)"', tag)
        out[bid] = _html.unescape(say.group(1)) if say else None
    return out


def _settle(target) -> None:
    for _ in range(2):
        target.wait_for_function(
            "() => (document.fonts ? document.fonts.status === 'loaded' : true) && document.getAnimations().every("
            "function (a) { var t = a.effect && a.effect.getComputedTiming();"
            " return a.playState !== 'running' || !t || t.endTime === Infinity; })")
        target.wait_for_timeout(120)


def _rect(target, selector: str) -> dict:
    return target.evaluate("(s) => { var r = document.querySelector(s).getBoundingClientRect();"
                           " return {x: r.x, y: r.y, w: r.width, h: r.height}; }", selector)


def _path_of(target, selector: str) -> str:
    return target.evaluate(
        "(s) => { var el = document.querySelector(s), sec = el.closest('section.slide[data-slide-id]'), path = [];"
        " for (var e = el; e !== sec; e = e.parentElement) path.unshift(Array.prototype.indexOf.call("
        "e.parentElement.children, e)); return sec.dataset.slideId + '/' + path.join('.'); }", selector)


# --- Present steps builds only on the chosen topics, two each ---------------------------------------------------------


def test_present_steps_builds_only_on_the_listed_topics_two_each_then_settles(server, context):
    page, deck = _host(server, context, "?session=pick")
    presenter = _open_presenter(page, context)
    assert _where(deck) == ("title", "settled")
    seen = [_where(deck)]
    for _ in range(12):
        seen.append(_next(presenter, deck))
    assert seen == [
        ("title", "settled"), ("big-picture", "settled"), ("intro", "settled"),
        ("story", 0), ("story", 1), ("story", "settled"),
        ("one-decision", 0), ("one-decision", 1), ("one-decision", "settled"),
        ("platform", "settled"), ("phases", "settled"), ("close", "settled"), ("end", "settled"),
    ]
    counts = deck.evaluate(
        "() => { var out = {}; HTMLIT_DECK.listStates().forEach(function (s) {"
        " if (typeof s.build === 'number' && !s.interaction) out[s.slideId] = (out[s.slideId] || 0) + 1; });"
        " return out; }")
    assert counts == {"story": 2, "one-decision": 2}


def test_build_2_spots_every_folded_step_together_and_the_topic_then_settles(server, context):
    page, deck = _host(server, context, "?session=pick")
    presenter = _open_presenter(page, context)
    while _where(deck) != ("story", 0):
        _next(presenter, deck)
    assert _classes(deck, "story") == {"challenge": ["is-spotted"], "journey": ["is-spotted"],
                                       "resolution": ["is-hidden"], "evidence": ["is-hidden"]}
    presenter.wait_for_function("() => document.getElementById('build').textContent === 'build 1 of 2'")
    assert _next(presenter, deck) == ("story", 1)
    assert _classes(deck, "story") == {"challenge": ["is-receded"], "journey": ["is-receded"],
                                       "resolution": ["is-spotted"], "evidence": ["is-spotted"]}
    presenter.wait_for_function("() => document.getElementById('build').textContent === 'build 2 of 2'")
    assert _next(presenter, deck) == ("story", "settled")
    assert _classes(deck, "story") == {"challenge": [], "journey": [], "resolution": [], "evidence": []}
    assert "settled" in _section_class(deck, "story") and "building" not in _section_class(deck, "story")

    assert _next(presenter, deck) == ("one-decision", 0)
    assert _classes(deck, "one-decision") == {"decision": ["is-spotted"], "context": ["is-hidden"],
                                              "control": ["is-hidden"], "cost": ["is-hidden"],
                                              "choice": ["is-hidden"]}
    assert _next(presenter, deck) == ("one-decision", 1)
    assert _classes(deck, "one-decision") == {"decision": ["is-receded"], "context": ["is-spotted"],
                                              "control": ["is-spotted"], "cost": ["is-spotted"],
                                              "choice": ["is-spotted"]}
    assert _next(presenter, deck) == ("one-decision", "settled")
    assert all(v == [] for v in _classes(deck, "one-decision").values())


def test_each_merged_build_reads_its_steps_joined_script_in_the_presenter(server, context):
    story = STORIES["pick"]
    says = _on_steps(story, "story")
    page, deck = _host(server, context, "?session=pick")
    presenter = _open_presenter(page, context)
    while _where(deck) != ("story", 0):
        _next(presenter, deck)
    assert _last_sync(presenter, ("story", 0))["say"] == says["challenge"] + " " + says["journey"]
    _next(presenter, deck)
    assert _last_sync(presenter, ("story", 1))["say"] == says["resolution"] + " " + says["evidence"]
    presenter.wait_for_function("(t) => document.getElementById('say').textContent === t",
                                arg=says["resolution"] + " " + says["evidence"])


def test_a_topic_shown_whole_has_no_build_step_in_the_live_deck(server, context):
    page, deck = _host(server, context, "?session=default")
    assert deck.evaluate("document.body.getAttribute('data-builds-level')") == "medium"
    built = deck.evaluate(
        "() => Array.prototype.map.call(document.querySelectorAll('section[data-slide-id]'), function (s) {"
        " return [s.dataset.slideId, s.querySelectorAll('.step[data-b]').length]; })")
    assert [sid for sid, n in built if n] == ["big-picture", "story"]
    assert not deck.evaluate("document.getElementById('btnBuilds').hidden"), "the deck still has builds"


# --- the presenter reads the whole-slide script on a whole topic ----------------------------------------------------


def test_the_presenter_reads_the_whole_slide_script_on_a_whole_topic_with_builds_on_and_off(server, context):
    whole = _topic(STORIES["default"], "one-decision").whole_say
    assert whole, "the fixture has a whole-slide script for one-decision"
    page, deck = _host(server, context, "?session=default")
    presenter = _open_presenter(page, context)
    while _where(deck)[0] != "one-decision":
        _next(presenter, deck)
    assert _where(deck) == ("one-decision", "settled"), "a whole topic is one settled view"
    on = _last_sync(presenter, ("one-decision", "settled"))
    assert (on["say"], on["buildLabel"]) == (whole, "settled")
    presenter.wait_for_function("(t) => document.getElementById('say').textContent === t", arg=whole)

    presenter.click("#buildsBtn")                                   # builds off, from the presenter
    page.wait_for_function("() => window.__state.builds === false")
    presenter.wait_for_function("() => document.getElementById('build').textContent === 'whole slide'")
    off = presenter.evaluate("window.__syncs.filter(function (d) { return d.state.slideId === 'one-decision'"
                             " && d.builds === false; }).pop()")
    assert off is not None and off["say"] == whole
    assert presenter.evaluate("document.getElementById('say').textContent") == whole


def test_on_the_on_deck_the_same_topic_settled_reads_its_own_settled_script(server, context):
    on_story = STORIES["on"]
    topic = _topic(on_story, "one-decision")
    assert topic.settled_say and topic.settled_say != topic.whole_say, "the two scripts differ in the fixture"
    page, deck = _host(server, context, "?session=on")
    presenter = _open_presenter(page, context)
    while _where(deck) != ("one-decision", "settled"):
        _next(presenter, deck)
    assert _last_sync(presenter, ("one-decision", "settled"))["say"] == topic.settled_say


# --- hand edits and lines across a level change -----------------------------------------------------------------------


def test_a_stored_move_on_a_whole_topic_s_box_lands_where_it_lands_on_the_on_deck(server, context):
    page, deck = _host(server, context, "?session=on")
    path = _path_of(deck, COST)
    assert path.startswith("one-decision/")
    layout = {path: {"translate": "40px 24px"}}
    STORIES["moved-on"] = _at(_at(POV, {"level": "on"}), {"level": "on"})
    STORIES["moved-on"]["deck"]["layout"] = copy.deepcopy(layout)
    STORIES["moved-medium"] = _at(POV, ...)
    STORIES["moved-medium"]["deck"]["layout"] = copy.deepcopy(layout)

    rects = {}
    for session, params in (("moved-on", ""), ("moved-medium", ""), ("moved-medium", "&builds=on"),
                            ("default", "")):
        page, deck = _host(server, context, f"?session={session}{params}")
        assert _path_of(deck, COST) == path, "the box keeps its child-index path at every level"
        deck.evaluate("HTMLIT_DECK.setState({slideId: 'one-decision', build: 'settled'})")
        deck.wait_for_function("() => HTMLIT_DECK.getState().slideId === 'one-decision'")
        _settle(deck)
        rects[session + params] = _rect(deck, COST)
        assert deck.evaluate("(s) => document.querySelector(s).style.getPropertyValue('translate')", COST) == (
            "" if session == "default" else "40px 24px")
    want = rects["moved-on"]
    for key in ("moved-medium", "moved-medium&builds=on"):
        got = rects[key]
        assert all(abs(got[k] - want[k]) <= 0.5 for k in ("x", "y", "w", "h")), (key, got, want)
    assert abs(rects["default"]["x"] - want["x"]) > 20, "the move is applied (control: the unmoved card)"


def test_a_stored_line_for_a_folded_build_changes_nothing_on_the_medium_deck_and_is_live_on_the_on_deck(
        server, context):
    STORIES["line-medium"] = _at(POV, ...)
    STORIES["line-medium"]["deck"]["lines"] = {"story/3": FOLDED_LINE}
    STORIES["line-on"] = _at(POV, {"level": "on"})
    STORIES["line-on"]["deck"]["lines"] = {"story/3": FOLDED_LINE}

    def story_reads(session):
        page, deck = _host(server, context, f"?session={session}")
        presenter = _open_presenter(page, context)
        while _where(deck)[0] != "story":
            _next(presenter, deck)
        reads = [_last_sync(presenter, _where(deck))["say"]]
        while _where(deck) != ("story", "settled"):
            reads.append(_last_sync(presenter, _next(presenter, deck))["say"])
        says = deck.evaluate("() => Array.prototype.map.call(document.querySelectorAll("
                             "'section[data-slide-id=\"story\"] [data-say]'), function (el) { return el.dataset.say; })")
        presenter.close()
        return reads, says

    with_line, with_line_says = story_reads("line-medium")
    without, without_says = story_reads("default")
    assert len(with_line) == 3, "Medium story: build 1, build 2, settled"
    assert with_line == without and with_line_says == without_says
    assert FOLDED_LINE not in with_line and FOLDED_LINE not in with_line_says

    on_reads, _ = story_reads("line-on")
    assert len(on_reads) == 5 and on_reads[3] == FOLDED_LINE, "the line is the On deck's build 4"


def test_the_host_page_mirrors_tellr_s_present_rule():
    page = _host_page("?v=1&builds=off")
    for text in RULE_TEXTS:
        assert text in page, f"the host page lacks {text!r}"
