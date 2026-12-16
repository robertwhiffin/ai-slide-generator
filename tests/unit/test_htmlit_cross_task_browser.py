"""Integration: Tasks 16e, 17a and 17b together on the merged branch, in a real browser.

The deck is html-it's builder with every Tellr kit patch, served by Tellr's own file route through the real
``SecurityHeadersMiddleware``. The host page is a small Tellr: it frames ``deck.html`` with the frame's query read from
``HtmlitDeckFrame.tsx``, records every message the deck posts, saves each ``htmlit:text-edit`` and
``htmlit:layout-edit`` into the stored story with Tellr's own story functions (``with_text``, ``with_layout``), and has
a Builds select that saves ``deck.builds_level`` (``with_builds_level``) and reloads the frame on the topic on screen.
Its rules are the frame's (PLAN-CORRECTIONS.md, the Task 17b addendum, and ``HtmlitDeckFrame.tsx``): every save runs in
one queue, in order; a new version waits while the deck says it is typing or a save is in flight, and the frame reloads
once both end; the reloaded frame gets one ``goto`` for the topic that was on screen at the change, and Edit is off
after every reload.

What is pinned:

3. On a merged Medium topic, ``htmlit:host-where``'s ``cue`` (16e) is the folded steps' joined ``data-cue`` (17a) on
   the build that folds them, the remaining step's own cue on the next build, and the settled cue once settled. On a
   topic Medium shows whole it is the settled cue.
4. The grab band (16e, ``BAND_PX`` = 6 screen px) moves a typed box on a topic Medium shows whole, and the move
   survives a switch from Medium to On (17b): the reloaded deck places it where it was.
5. A link's address changed (16e), then the level (17b): with Edit off, the reloaded deck's ``<a href>`` is the new
   address, and the link still opens in a new tab.
6. The Builds select changed while a run is being typed (16e runs, 17b select): the typed words are saved before the
   reload, and the reloaded deck shows them.

Attach-only: the module skips unless ``SHARED_BROWSER_CDP`` is set, and it never starts or closes a browser (one new
context per test, closed after it). Every CSP violation and page error in a test's context fails it.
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
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse

from src.api.middleware.security_headers import SecurityHeadersMiddleware
from src.api.routes import sessions as sessions_routes
from src.services import htmlit_deck
from tests.unit.test_htmlit_browser import _REPORT_VIOLATIONS, _free_port, _is_violation
from tests.unit.test_htmlit_builds_present_browser import _tellr_query_template

CDP = os.environ.get("SHARED_BROWSER_CDP")
pytestmark = [
    pytest.mark.network,
    pytest.mark.skipif(not CDP, reason="attach-only: runs only on the shared browser (SHARED_BROWSER_CDP)"),
]

FIX = pathlib.Path(__file__).parent / "fixtures" / "htmlit_stories"
DEMO = json.loads((FIX / "demo_example.json").read_text())
FRAME_NAME = "htmlit-deck"
FRAME_SANDBOX = "allow-scripts allow-popups allow-popups-to-escape-sandbox allow-modals allow-downloads"
BAND_PX = 6
DX = 40

CHECK_RUN = "intro/1.0.0.4.0.1~0"         # the first checklist row's words, beside its check mark
CHECK_ROW = "intro/1.0.0.4.0.1"
DOCS = "platform/1.0.2.0.1.0"             # the docs link "Genie Ontology"
DOCS_HREF = DOCS + "@href"
OWN_HREF = "https://docs.databricks.com/aws/en/genie/genie-ontology"
NEW_HREF = "https://example.com/mk-cross-task"
PLATFORM_LEAF = "platform/1.0.1.0.1"      # "Unity Catalog", a leaf of a platform layer

# Sessions: the stored story and its version, set by each test before it opens the page.
STORE: dict = {}


def _at(story: dict, builds) -> dict:
    out = copy.deepcopy(story)
    if builds is not ...:
        out.setdefault("deck", {})["builds"] = copy.deepcopy(builds)
    return out


def _store(session: str, story: dict) -> None:
    STORE[session] = {"story": copy.deepcopy(story), "version": 1}


# --- the host page and the server --------------------------------------------------------------------------------


def _host_page(template: str) -> str:
    return f"""<!doctype html><html><head><meta charset="utf-8"><title>Tellr host</title>
<style>html,body{{margin:0;padding:0}} #bar{{height:40px}}</style></head><body>
<div id="bar"><select id="builds" aria-label="Builds">
  <option value="medium">Medium</option><option value="on">On</option><option value="off">Off</option>
</select></div>
<iframe name="{FRAME_NAME}" sandbox="{FRAME_SANDBOX}"
        allow="fullscreen; clipboard-write" style="display:block;width:1360px;height:765px;border:0"></iframe>
<script>
(function () {{
  var q = new URLSearchParams(location.search);
  var session = q.get('session');
  var folder = '/api/sessions/' + session + '/htmlit/';
  var frame = document.querySelector('iframe[name="{FRAME_NAME}"]');
  var template = {json.dumps(template)};
  var buildsOn = q.get('builds') === 'on';
  window.__log = []; window.__sent = []; window.__saves = []; window.__where = null; window.__loads = 0;
  var typing = false, saving = 0, held = false, latest = 1, frameVersion = 1, gotoAfter = null;
  function cmd(message) {{
    var full = Object.assign({{type: 'htmlit:host-cmd'}}, message);
    window.__sent.push(full);
    frame.contentWindow.postMessage(full, '*');
  }}
  window.__cmd = cmd;
  function src(v) {{
    var query = template.split('${{frameVersion}}').join(String(v));
    if (buildsOn) query = query.replace('&builds=off', '');
    return folder + 'deck.html' + query;
  }}
  frame.addEventListener('load', function () {{ window.__loads += 1; cmd({{cmd: 'state'}}); }});
  // One queue for every save, in order (HtmlitDeckFrame.tsx's enqueue).
  var queue = Promise.resolve();
  function enqueue(job) {{ var run = queue.then(job); queue = run.then(function () {{}}, function () {{}}); return run; }}
  function patch(kind, body) {{
    return fetch('/t/' + session + '/' + kind, {{method: 'PATCH', headers: {{'content-type': 'application/json'}},
      body: JSON.stringify(body)}}).then(function (r) {{ return r.json(); }});
  }}
  function reload(v) {{ frameVersion = v; frame.src = src(v); }}
  // A new version waits while the deck types or a save is in flight; the frame reloads once both end.
  function newVersion(v) {{ latest = v; if (typing || saving > 0) {{ held = true; return; }} reload(v); }}
  function release() {{
    if (!held || typing || saving > 0) return;
    held = false;
    if (latest !== frameVersion) reload(latest);
  }}
  function save(kind, body) {{
    saving += 1;
    return enqueue(function () {{
      return patch(kind, body).then(function (r) {{
        latest = r.version; window.__saves.push({{kind: kind, body: body, version: r.version, typing: typing}});
      }});
    }}).finally(function () {{ saving -= 1; release(); }});
  }}
  window.addEventListener('message', function (event) {{
    var data = event.data;
    if (!data || typeof data !== 'object' || event.source !== frame.contentWindow) return;
    window.__log.push(data);
    if (data.type === 'htmlit:host-state') {{
      if (gotoAfter && gotoAfter.fromVersion !== frameVersion) {{ var id = gotoAfter.id; gotoAfter = null; cmd({{cmd: 'goto', id: id}}); }}
    }} else if (data.type === 'htmlit:host-where') window.__where = data;
    else if (data.type === 'htmlit:typing') {{ typing = data.on; if (!data.on) release(); }}
    else if (data.type === 'htmlit:text-edit') save('text', {{id: data.id, old: data.old, text: data.text}});
    else if (data.type === 'htmlit:layout-edit') save('layout', {{id: data.id, styles: data.styles}});
  }});
  document.getElementById('builds').addEventListener('change', function (e) {{
    var level = e.target.value, topic = window.__where ? window.__where.slideId : null;
    window.__saves.push({{kind: 'select', level: level, typing: typing}});
    enqueue(function () {{
      return patch('builds', {{level: level}}).then(function (r) {{
        window.__saves.push({{kind: 'builds', body: {{level: level}}, version: r.version, typing: typing}});
        gotoAfter = topic ? {{id: topic, fromVersion: frameVersion}} : null;
        newVersion(r.version);
      }});
    }});
  }});
  frame.src = src(1);
}})();
</script></body></html>"""


@pytest.fixture(scope="module")
def browser():
    """The shared headless browser, attached over CDP. Never launched and never closed here."""
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        yield p.chromium.connect_over_cdp(CDP)


@pytest.fixture(scope="module")
def server(browser):
    template = _tellr_query_template()
    if template is None:
        pytest.fail("cannot read the frame's src template from HtmlitDeckFrame.tsx")
    assert template.replace("${frameVersion}", "1") == "?v=1&builds=off", f"the frame's src changed: {template!r}"
    app = FastAPI()
    app.add_middleware(SecurityHeadersMiddleware)
    app.add_api_route("/api/sessions/{session_id}/htmlit/{file_name}", sessions_routes.get_htmlit_file,
                      methods=["GET"], response_class=HTMLResponse)
    page_html = _host_page(template)

    @app.get("/host", response_class=HTMLResponse)
    def host():
        return HTMLResponse(page_html)

    @app.patch("/t/{session_id}/{kind}")
    async def save(session_id: str, kind: str, request: Request):
        body = await request.json()
        row = STORE[session_id]
        story = row["story"]
        if kind == "text":
            story = htmlit_deck.with_text(story, body["id"], body["old"], body["text"])
        elif kind == "layout":
            story = htmlit_deck.with_layout(story, body["id"], body["styles"])
        elif kind == "builds":
            story = htmlit_deck.with_builds_level(story, body["level"])
        else:
            return JSONResponse({"detail": kind}, status_code=404)
        row["story"], row["version"] = story, row["version"] + 1
        return {"version": row["version"]}

    def load(session_id):
        return {"story": STORE[session_id]["story"], "version": STORE[session_id]["version"]}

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
            STORE.clear()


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


# --- helpers ---------------------------------------------------------------------------------------------------------


def _frame(page):
    deadline = time.monotonic() + 15
    deck = None
    while deck is None or "/deck.html" not in deck.url:
        if time.monotonic() > deadline:
            pytest.fail("the deck's frame did not load")
        page.wait_for_timeout(50)
        deck = page.frame(name=FRAME_NAME)
    return deck


def _states(page) -> int:
    return page.evaluate("window.__log.filter(function (m) { return m.type === 'htmlit:host-state'; }).length")


def _open(server, context, session: str, topic: str, *, builds_on: bool = False, edit: bool = False):
    page = context.new_page()
    page.goto(f"{server}/host?session={session}" + ("&builds=on" if builds_on else ""), wait_until="domcontentloaded")
    deck = _frame(page)
    deck.wait_for_function("() => !!window.HTMLIT_DECK")
    page.wait_for_function("() => window.__log.some(function (m) { return m.type === 'htmlit:host-state'; })")
    _goto(page, deck, topic)
    _settle(deck)
    if edit:
        _edit_on(page, deck)
    deck.evaluate("() => window.focus()")
    return page, deck


def _goto(page, deck, topic: str) -> None:
    page.evaluate("(id) => window.__cmd({cmd: 'goto', id: id})", topic)
    deck.wait_for_function("(id) => HTMLIT_DECK.getState().slideId === id", arg=topic)


def _settle(target) -> None:
    for _ in range(2):
        target.wait_for_function(
            "() => (document.fonts ? document.fonts.status === 'loaded' : true) && document.getAnimations().every("
            "function (a) { var t = a.effect && a.effect.getComputedTiming();"
            " return a.playState !== 'running' || !t || t.endTime === Infinity; })")
        target.wait_for_timeout(120)


def _edit_on(page, deck) -> None:
    page.evaluate("window.__cmd({cmd: 'edit', value: true})")
    deck.wait_for_function("() => document.documentElement.classList.contains('tellr-layout-on')"
                           " && document.documentElement.classList.contains('tellr-text-on')")


def _round_trip(page) -> None:
    n = _states(page)
    page.evaluate("window.__cmd({cmd: 'state'})")
    page.wait_for_function(
        "(n) => window.__log.filter(function (m) { return m.type === 'htmlit:host-state'; }).length > n", arg=n)
    page.wait_for_timeout(200)


def _css(path_id: str) -> str:
    """A CSS selector for a built element's id (``<topic>/<child-index path>``)."""
    topic, path = path_id.split("/", 1)
    return f'section.slide[data-slide-id="{topic}"]' + "".join(f" > :nth-child({int(i) + 1})" for i in path.split("."))


def _frame_xy(page) -> tuple:
    box = page.locator(f'iframe[name="{FRAME_NAME}"]').bounding_box()
    return box["x"], box["y"]


def _page_pt(page, x: float, y: float) -> tuple:
    fx, fy = _frame_xy(page)
    return round(fx + x), round(fy + y)


def _box(deck, selector: str) -> dict:
    return deck.evaluate("(s) => { var r = document.querySelector(s).getBoundingClientRect();"
                         " return {left: r.left, top: r.top, right: r.right, bottom: r.bottom,"
                         " w: r.width, h: r.height}; }", selector)


def _words_point(page, deck, selector: str, needle: str) -> tuple:
    r = deck.evaluate(
        "([s, needle]) => { var el = document.querySelector(s), w = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);"
        " for (var n = w.nextNode(); n; n = w.nextNode()) { var i = n.data.indexOf(needle); if (i < 0) continue;"
        " var r = document.createRange(); r.setStart(n, i); r.setEnd(n, i + needle.length);"
        " var b = r.getClientRects()[0]; return [b.left + Math.min(8, b.width / 2), b.top + b.height / 2]; }"
        " return null; }", [selector, needle])
    assert r, f"fixture drift: no words {needle!r} in {selector}"
    return _page_pt(page, *r)


def _posted(page, kind: str) -> list:
    return page.evaluate("(t) => window.__log.filter(function (m) { return m.type === t; })", kind)


def _typing_now(page) -> bool:
    typing = _posted(page, "htmlit:typing")
    return bool(typing) and typing[-1]["on"] is True


def _start_typing(page, deck, selector: str, words: str) -> None:
    before = len(_posted(page, "htmlit:typing"))
    page.mouse.click(*_words_point(page, deck, selector, words))
    page.wait_for_function("(n) => window.__log.filter(function (m) { return m.type === 'htmlit:typing'; }).length > n",
                           arg=before)
    assert _typing_now(page)


def _caret_to_end_of(deck, selector: str, words: str) -> None:
    """Put the caret right after *words* inside *selector* (the typed run's own text node)."""
    ok = deck.evaluate(
        "([s, needle]) => { var el = document.querySelector(s), w = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);"
        " for (var n = w.nextNode(); n; n = w.nextNode()) { var i = n.data.indexOf(needle); if (i < 0) continue;"
        " var r = document.createRange(); r.setStart(n, i + needle.length); r.collapse(true);"
        " var g = getSelection(); g.removeAllRanges(); g.addRange(r); return true; } return false; }",
        [selector, words])
    assert ok


def _choose_level(page, level: str) -> None:
    """A person picks a level in the deck bar's Builds select: a press on it (focus leaves the deck), then the option."""
    page.mouse.click(*_center_of(page, "#builds"))
    page.select_option("#builds", level)


def _center_of(page, selector: str) -> tuple:
    b = page.locator(selector).bounding_box()
    return b["x"] + b["width"] / 2, b["y"] + b["height"] / 2


def _wait_reload(page, deck, loads_before: int, level: str):
    page.wait_for_function("(n) => window.__loads > n", arg=loads_before)
    deck = _frame(page)
    deck.wait_for_function("() => !!window.HTMLIT_DECK")
    deck.wait_for_function("(l) => document.body.getAttribute('data-builds-level') === l", arg=level)
    return deck


# --- 3: the Do cue on a merged topic and on a whole topic ---------------------------------------------------------


ACTS = [a["cue"] for a in DEMO["deck"]["live_demo"]["acts"]]
SETTLED_CUE = "Switch to the workspace. The runbook lists every link in order."


def _cue_at(page, deck, build) -> str:
    page.wait_for_function(
        "(b) => window.__where && window.__where.slideId === 'live-demo' && window.__where.build === b", arg=build)
    return page.evaluate("window.__where.cue")


def test_the_do_cue_on_a_merged_medium_topic_is_the_folded_steps_joined_cue(server, context):
    assert len(ACTS) == 5
    _store("cue-merged", _at(DEMO, {"level": "medium", "topics": ["big-picture", "live-demo"]}))
    page, deck = _open(server, context, "cue-merged", "live-demo", builds_on=True)
    assert deck.evaluate("document.body.getAttribute('data-builds-level')") == "medium"
    # The deck as built: the first four acts fold into build 1 (data-b 0), the fifth is build 2 (data-b 1).
    built = deck.evaluate(
        "() => Array.prototype.map.call(document.querySelectorAll("
        "'section.slide[data-slide-id=\"live-demo\"] [data-b]'), function (el) {"
        " return [el.getAttribute('data-build-id'), el.getAttribute('data-b'), el.getAttribute('data-cue')]; })")
    assert [b[:2] for b in built] == [["act-1", "0"], ["act-2", "0"], ["act-3", "0"], ["act-4", "0"], ["act-5", "1"]]

    page.evaluate("window.__cmd({cmd: 'goto', id: 'live-demo'})")
    assert _cue_at(page, deck, 0) == " ".join(ACTS[:4]), "build 1 folds four acts: their cues, joined"
    deck.evaluate("window.focus()")
    page.keyboard.press("ArrowRight")
    assert _cue_at(page, deck, 1) == ACTS[4], "build 2 is the last act, with its own cue"
    page.keyboard.press("ArrowRight")
    assert _cue_at(page, deck, "settled") == SETTLED_CUE


@pytest.mark.parametrize("builds_on", [True, False], ids=["builds-on", "builds-off"])
def test_the_do_cue_on_a_topic_medium_shows_whole_is_the_settled_cue(server, context, builds_on):
    _store("cue-whole", _at(DEMO, ...))   # Medium on big-picture and story: live-demo shows whole
    page, deck = _open(server, context, "cue-whole", "title", builds_on=builds_on)
    assert deck.evaluate("document.body.getAttribute('data-builds-level')") == "medium"
    assert deck.evaluate("document.querySelectorAll('section.slide[data-slide-id=\"live-demo\"] [data-b]').length") == 0
    page.evaluate("window.__cmd({cmd: 'goto', id: 'live-demo'})")
    page.wait_for_function("() => window.__where && window.__where.slideId === 'live-demo'")
    assert page.evaluate("window.__where.build") == "settled", "a whole topic has only its settled view"
    assert page.evaluate("window.__where.cue") == SETTLED_CUE


# --- 4: the grab band on a topic Medium shows whole, then Medium to On --------------------------------------------


def test_the_grab_band_moves_a_typed_box_on_a_whole_topic_and_the_move_survives_medium_to_on(server, context):
    _store("band", _at(DEMO, ...))   # platform shows whole under Medium
    page, deck = _open(server, context, "band", "platform", edit=True)
    assert deck.evaluate("document.body.getAttribute('data-builds-level')") == "medium"
    assert deck.evaluate("document.querySelectorAll('section.slide[data-slide-id=\"platform\"] [data-b]').length") == 0
    leaf = _css(PLATFORM_LEAF)
    assert deck.evaluate("(s) => document.querySelector(s).textContent.trim()", leaf) == "Unity Catalog"

    _start_typing(page, deck, leaf, "Unity")
    _caret_to_end_of(deck, leaf, "Catalog")
    page.keyboard.type(" MK")
    b = _box(deck, leaf)
    n = len(page.evaluate("window.__log"))
    # A band point 3 screen px outside the open element's left edge: on <body>, outside every section.
    bx, by = b["left"] - 3, (b["top"] + b["bottom"]) / 2
    hit = deck.evaluate("([x, y]) => { var e = document.elementFromPoint(x, y);"
                        " return !!e && !e.closest('section.slide') && document.body.contains(e); }", [bx, by])
    assert hit, f"a grab band {BAND_PX} px wide rings the open element"
    start = _page_pt(page, bx, by)
    page.keyboard.down("Alt")
    page.mouse.move(*start)
    page.mouse.down()
    page.mouse.move(start[0] + DX, start[1], steps=8)
    page.mouse.up()
    page.keyboard.up("Alt")
    _round_trip(page)
    posts = [m for m in page.evaluate("(n) => window.__log.slice(n)", n)
             if m["type"] in ("htmlit:text-edit", "htmlit:layout-edit")]
    assert [m["type"] for m in posts] == ["htmlit:text-edit", "htmlit:layout-edit"], posts
    typed, moved = posts
    assert typed["id"] == PLATFORM_LEAF and typed["text"] == "Unity Catalog MK"
    holder = _css(moved["id"])
    page.wait_for_function("() => window.__saves.filter(function (s) { return s.kind === 'layout'; }).length === 1")
    before = _box(deck, holder)
    translate = deck.evaluate("(s) => document.querySelector(s).style.getPropertyValue('translate')", holder)
    assert translate, "the band drag moved the holder"

    loads = page.evaluate("window.__loads")
    _choose_level(page, "on")
    deck = _wait_reload(page, deck, loads, "on")
    deck.wait_for_function("() => HTMLIT_DECK.getState().slideId === 'platform'")
    _settle(deck)
    story = STORE["band"]["story"]
    assert story["deck"]["builds_level"] == "on"
    assert htmlit_deck.layouts(story) == {moved["id"]: moved["styles"]}
    assert deck.evaluate("document.querySelectorAll('section.slide[data-slide-id=\"platform\"] [data-b]').length") > 0, \
        "under On the platform topic builds again"
    assert deck.evaluate("(s) => document.querySelector(s).style.getPropertyValue('translate')", holder) == translate
    after = _box(deck, holder)
    assert abs(after["left"] - before["left"]) <= 1 and abs(after["top"] - before["top"]) <= 1, (before, after)
    assert deck.evaluate("(s) => document.querySelector(s).textContent.trim()", leaf) == "Unity Catalog MK"


# --- 5: a link's address, then the level --------------------------------------------------------------------------


def test_a_changed_link_address_survives_a_level_change_with_edit_off(server, context):
    _store("link", _at(DEMO, {"level": "medium", "topics": ["story", "platform"]}))   # platform is merged
    page, deck = _open(server, context, "link", "platform", edit=True)
    link = _css(DOCS)
    assert deck.evaluate("(s) => document.querySelector(s).getAttribute('href')", link) == OWN_HREF
    page.mouse.click(*_words_point(page, deck, link, "Genie"))
    page.wait_for_function("(h) => window.__log.some(function (m) { return m.type === 'htmlit:link' && m.href === h; })",
                           arg=OWN_HREF)
    page.evaluate("(h) => window.__cmd({cmd: 'link', href: h})", NEW_HREF)
    page.wait_for_function("() => window.__saves.some(function (s) { return s.kind === 'text'"
                           " && /@href$/.test(s.body.id); })")
    [saved] = [s for s in page.evaluate("window.__saves") if s["kind"] == "text"]
    assert saved["body"] == {"id": DOCS_HREF, "old": OWN_HREF, "text": NEW_HREF}
    page.keyboard.press("Escape")
    _round_trip(page)

    loads = page.evaluate("window.__loads")
    _choose_level(page, "off")
    deck = _wait_reload(page, deck, loads, "off")
    deck.wait_for_function("() => HTMLIT_DECK.getState().slideId === 'platform'")
    _round_trip(page)
    assert not deck.evaluate("document.documentElement.classList.contains('tellr-text-on')"), "Edit is off after a reload"
    a = deck.evaluate("(s) => { var a = document.querySelector(s); return [a.getAttribute('href'),"
                      " a.getAttribute('target'), a.getAttribute('rel'), a.textContent.trim()]; }", link)
    assert a == [NEW_HREF, "_blank", "noopener", "Genie Ontology"]
    story = STORE["link"]["story"]
    assert story["deck"]["builds_level"] == "off"
    assert htmlit_deck.texts(story) == {DOCS_HREF: {"old": OWN_HREF, "text": NEW_HREF}}


# --- 6: the Builds select changed while a run is being typed ------------------------------------------------------


@pytest.mark.parametrize("level", ["on", "off"])
def test_a_builds_select_change_while_a_run_is_typed_saves_the_run_before_the_reload(server, context, level):
    session = f"run-{level}"
    _store(session, _at(DEMO, ...))
    page, deck = _open(server, context, session, "intro", edit=True)
    row = _css(CHECK_ROW)
    assert deck.evaluate("(s) => document.querySelector(s).textContent.replace(/\\s+/g, ' ').trim()", row) \
        == "✓A first use case"
    _start_typing(page, deck, row, "first use")
    _caret_to_end_of(deck, row, "use case")
    page.keyboard.type(" MK")
    loads = page.evaluate("window.__loads")

    _choose_level(page, level)
    deck = _wait_reload(page, deck, loads, level)
    deck.wait_for_function("() => HTMLIT_DECK.getState().slideId === 'intro'")

    # The deck posts the run's commit when focus leaves it for the select; the frame's queue saves it and the level in
    # the order they reach it, and the reload waits for both, so it is built from the story holding both.
    saves = [s for s in page.evaluate("window.__saves") if s["kind"] in ("text", "builds")]
    assert sorted(s["kind"] for s in saves) == ["builds", "text"], saves
    [text_save] = [s for s in saves if s["kind"] == "text"]
    assert text_save["body"] == {"id": CHECK_RUN, "old": "A first use case", "text": "A first use case MK"}
    assert page.evaluate("window.__loads") == loads + 1, "one reload, after the saves"
    assert f"v={STORE[session]['version']}&" in deck.url, (deck.url, STORE[session]["version"])
    story = STORE[session]["story"]
    assert story["deck"]["builds_level"] == level
    assert htmlit_deck.texts(story) == {CHECK_RUN: {"old": "A first use case", "text": "A first use case MK"}}
    shown = deck.evaluate("(s) => { var el = document.querySelector(s); return [el.children.length,"
                          " el.children[0].textContent, el.textContent.replace(/\\s+/g, ' ').trim()]; }", row)
    assert shown == [1, "✓", "✓A first use case MK"], "the run shows typed, beside its untouched check mark"
