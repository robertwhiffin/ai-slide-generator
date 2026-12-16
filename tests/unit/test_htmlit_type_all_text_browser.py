"""Task 16e, sections A and B, in a real browser: every piece of visible slide text takes typing (text inside a
``<button>`` or an ``<a>``, and a run of words beside an icon or another element), and a link's address can change.
text_edit.py's kit patch, grown.

What is pinned (task-16e-constraints.md rules 1 to 11 and rule 17; brief items 1 to 6 and Morgan's answer 1, approved
on 2026-12-14). Every gesture is real, trusted mouse and keyboard input through Playwright on Tellr's frame, with Edit
on through Tellr's one switch ``{cmd:'edit', value:true}``, on the demo fixture and the POV fixture
(``governance_pov.json``). The five pieces of text, found the way a person finds them:

* a path row's title and subtitle, ``span.it`` / ``span.is`` inside ``<button class="iact" data-goto="story">``
  (``intro/1.0.0.2.0.1.1.0`` / ``.1.1``), leaves today, typed now (rule 1);
* a checklist row's words, the bare text beside ``<span class="ck">&#10003;</span>`` in ``div.idec``
  (``intro/1.0.0.4.0.1~0``, rule 3);
* the intro heading's lead, the bare text before ``<span class="g">`` in the ``h1`` (``intro/0.1~0``, rule 3);
* a docs link label, ``<a href=".../genie-ontology" target="_blank" rel="noopener">Genie Ontology</a>`` on the platform
  topic (``platform/1.0.2.0.1.0``, rule 1).

For each: a plain click on its words types (caret at the press, the innermost selectable selected unarmed); keys,
including a space, go to the text and never press the button or follow the link; Enter posts exactly
``htmlit:text-edit {version:1, id, old, before, text}``; the DOM after keeps every sibling element's ``outerHTML`` and
the button's or link's attributes, and a run is one text node with its raw leading and trailing whitespace (rule 4);
the frame's put-back ``{cmd:'text'}`` sets it; ⌘Z / ⌘⇧Z undo and redo it (16d's text steps); the saved edit (through
``with_text``) and a chat turn (``keep_person_edits``) show at boot; Edit off still navigates (the path row jumps to
its topic, the link keeps ``href``, ``target`` and ``rel`` and its click reaches the page); and every context
(``deck.html`` alone, a topic preview, the single file on ``file://``, an export document) shows it.

Section B, a link's address: a plain click on a link's words makes it the pointed link and posts
``{type:'htmlit:link', version:1, href}``; a press elsewhere, Edit off and a topic change clear it (``href: null``);
``{cmd:'link', href}`` sets the address, keeps ``target="_blank"`` and ``rel="noopener"``, and posts
``htmlit:text-edit`` under ``<link id>@href``; ``javascript:``, ``data:``, ``ftp:`` and a no-host ``http:`` are
refused in the deck; ``""`` puts back html-it's own; an unchanged address posts nothing; boot apply sets it only on an
``<a>`` whose own ``href`` equals ``old``; undo and redo replay it; ``{cmd:'text', id:'<link id>@href'}`` puts it back.

GAP RULINGS (test author, flagged in the report):
  - The caret is put at the start of the words by the test (a collapsed Range at the first non-space character of the
    text node that holds them, wherever the patch wraps it while typing); where the click put it is pinned only as
    "inside the element being typed" (the patch's business, Task 8's ruling).
  - The hover look of a run (rule 5) is pinned on the checklist row as: hovering its words changes no node, text or
    attribute of the slide other than box_layout.py's own ``data-tellr-hover`` mark (16a), and paints accent-coloured
    outline pixels in a strip just left of the words, inside the row, that the row's own hover outline does not reach
    (measured, asserted as a fixture fact). The dash pattern is not pinned. (The heading's lead starts at the heading's
    own left edge, so it has no such strip.)
  - Whether ``htmlit:link`` is posted again when ``{cmd:'link'}`` changes the pointed link's address is not pinned; its
    posts on a click, a press elsewhere, Edit off and a topic change are.
  - A link command sent while the link is being typed in is not pinned; the tests commit or revert typing first.
  - "Edit off still navigates" for a link is pinned without opening a page: a bubbling ``click`` listener the test
    adds to the deck's document records that the click reached it with ``defaultPrevented`` false, then prevents the
    navigation itself. Every request off the test server is aborted by the test's context.
  - The ``▸`` glyph (``span.ig``) and the row number (``span.in``) are leaves inside the button and so typeable (rule 1
    names them); one parametrised check covers them, the full flow uses the title and subtitle.

Same rules as test_htmlit_box_layout_browser.py, whose host page, server and helpers this file uses: the module skips
unless ``SHARED_BROWSER_CDP`` (attach to the shared headless browser, one new context per test, closed after it) or
``CI`` is set; every CSP violation and page error in a test's context fails that test.

SABOTAGE (for the reviewer):
  - keep ``a`` or ``button`` in ``NOT_TEXT``              -> every path-row and link test RED.
  - leaves only (no runs)                                -> every checklist and heading test RED.
  - a permanent wrapper or attribute on the run          -> the DOM-after checks RED.
  - trim the run's raw whitespace                        -> the heading's "lead keeps its space" check RED.
  - let a space press the button                         -> "a space never presses the button" RED.
  - change ``data-goto`` or ``href`` with the words       -> the attributes checks RED.
  - accept ``javascript:`` in the deck                   -> the address refusal tests RED.
  - boot apply of an address without the ``<a>`` and ``old`` check -> the boot guard test RED.
"""
from __future__ import annotations

import copy
import io
import json
import os
import pathlib

import pytest

from src.services import htmlit_deck
from tests.unit.test_htmlit_box_layout_browser import (
    _goto,
    _host,
    _posted,
    _round_trip,
    _settle,
    _store,
    _where,
    context,  # noqa: F401  (fixture)
    frame_query,  # noqa: F401  (fixture)
    server,  # noqa: F401  (fixture)
)
from tests.unit.test_htmlit_browser import browser  # noqa: F401  (fixture)
from tests.unit.test_htmlit_hand_layout_browser import (
    _click,
    _edit_off,
    _edit_on,
    _editable,
    _handles,
    _install_clock,
    _page_pt,
    _typing,
)
from tests.unit.test_htmlit_selection_bar_browser import _sel_ids

CDP = os.environ.get("SHARED_BROWSER_CDP")
pytestmark = [
    pytest.mark.network,
    pytest.mark.skipif(
        not (CDP or os.environ.get("CI")),
        reason="browser checks run only on the shared browser (SHARED_BROWSER_CDP) or in CI",
    ),
]

FIX = pathlib.Path(__file__).parent / "fixtures" / "htmlit_stories"
STORIES_BY = {"demo": json.loads((FIX / "demo_example.json").read_text()),
              "pov": json.loads((FIX / "governance_pov.json").read_text())}

TEXT_EDIT, LINK = "htmlit:text-edit", "htmlit:link"
TYPING_ON = {"type": "htmlit:typing", "version": 1, "on": True}
TYPING_OFF = {"type": "htmlit:typing", "version": 1, "on": False}
UNDO, REDO = "Meta+z", "Meta+Shift+z"

INTRO = 'section[data-slide-id="intro"]'
PLATFORM = 'section[data-slide-id="platform"]'
ROW_BUTTON = INTRO + " .icard.path > button.iact:nth-of-type(1)"
ROW_BUTTON_ID = "intro/1.0.0.2.0.1"
CHECK_ROW = INTRO + " .icard.decide > div.idec:nth-of-type(1)"
CHECK_ROW_ID = "intro/1.0.0.4.0.1"
HEAD = INTRO + " h1"
HEAD_ID = "intro/0.1"
DOCS_ID = "platform/1.0.2.0.1.0"


def _path_selector(eid: str) -> str:
    """The element at a boot id's path (element children from the topic's section), so it is found by where it sits,
    never by an attribute that typing or an address change can rewrite."""
    topic, path = eid.split("/")
    return f'section[data-slide-id="{topic}"]' + "".join(f" > :nth-child({int(i) + 1})" for i in path.split("."))


# Test edit (Task 16e escalation): the docs link is found by its boot path, not by a[href*="genie-ontology"], which
# stops matching once its address changes; test_the_fixture_facts_this_file_uses pins that both name the same link.
DOCS_LINK = _path_selector(DOCS_ID)
DOCS_LINK_BY_HREF = PLATFORM + ' a[href*="genie-ontology"]'
OWN_HREF = "https://docs.databricks.com/aws/en/genie/genie-ontology"
NEW_HREF = "https://example.com/mk-new"

# name -> (topic, the element holding the words, the typed id, the innermost selectable a click selects, run?)
TARGETS = {
    "path-title": ("intro", ROW_BUTTON + " .it", "intro/1.0.0.2.0.1.1.0", ROW_BUTTON_ID, False),
    "path-sub": ("intro", ROW_BUTTON + " .is", "intro/1.0.0.2.0.1.1.1", ROW_BUTTON_ID, False),
    "check-run": ("intro", CHECK_ROW, CHECK_ROW_ID + "~0", CHECK_ROW_ID, True),
    "head-run": ("intro", HEAD, HEAD_ID + "~0", HEAD_ID, True),
    "docs-link": ("platform", DOCS_LINK, DOCS_ID, "platform/1.0.2.0", False),
}
# html-it's own words (collapsed) per fixture, and the raw run text (for the whitespace rule)
OWN = {
    "demo": {"path-title": "The story", "path-sub": "A hospital, one morning", "check-run": "A first use case",
             "head-run": "Today's session,", "docs-link": "Genie Ontology"},
    "pov": {"path-title": "The story", "path-sub": "The details, step by step", "check-run": "A first use case",
            "head-run": "Today's conversation,", "docs-link": "Genie Ontology"},
}
RAW_RUN = {"check-run": ("", ""), "head-run": ("", " ")}   # (leading, trailing) whitespace of html-it's raw run
FIXTURES = ["demo", "pov"]
CASES = [(f, t) for f in FIXTURES for t in TARGETS]
CASE_IDS = [f"{f}-{t}" for f, t in CASES]

# --- the page -------------------------------------------------------------------------------------------------------

# Every text node under a container that holds the needle (the run's words, wherever the patch wraps them).
_TEXT_NODES_JS = (
    "function textNodes(root, needle){ var out = [], w = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);"
    " for (var n = w.nextNode(); n; n = w.nextNode()) if (n.data.indexOf(needle) >= 0) out.push(n); return out; }"
)


def _session_for(fixture: str) -> str:
    session = f"t16e-{fixture}"
    _store(session, copy.deepcopy(STORIES_BY[fixture]))
    return session


def _open(server, context, fixture: str, topic: str, *, story: dict | None = None, session: str | None = None,
          edit: bool = True):
    context.route("**/*", lambda route: route.continue_() if route.request.url.startswith(server)
                  else route.abort())
    if story is not None:
        _store(session, story)
    else:
        session = _session_for(fixture)
    page, deck = _host(server, context, f"?session={session}")
    _goto(page, deck, topic)
    _settle(deck)
    if edit:
        _edit_on(page, deck)
    deck.evaluate("() => window.focus()")
    _install_clock(page)
    return page, deck


def _words_rect(deck, container: str, needle: str) -> dict:
    """The first client rect of the words (a Range over the text node that holds the needle)."""
    r = deck.evaluate(
        "([s, needle]) => { " + _TEXT_NODES_JS + " var el = document.querySelector(s); if (!el) return null;"
        " var ns = textNodes(el, needle); if (!ns.length) return null; var n = ns[0], i = n.data.indexOf(needle);"
        " var r = document.createRange(); r.setStart(n, i); r.setEnd(n, i + needle.length);"
        " var b = r.getClientRects()[0]; return b ? {left: b.left, top: b.top, right: b.right, bottom: b.bottom,"
        " w: b.width, h: b.height} : null; }", [container, needle])
    assert r, f"fixture drift: no words {needle!r} in {container}"
    return r


def _words_point(page, deck, container: str, needle: str) -> tuple:
    r = _words_rect(deck, container, needle)
    x, y = r["left"] + min(12, r["w"] / 2), r["top"] + r["h"] / 2
    hit = deck.evaluate("([s, x, y]) => { var e = document.elementFromPoint(x, y), el = document.querySelector(s);"
                        " return !!e && (el === e || el.contains(e)); }", [container, x, y])
    assert hit, f"fixture drift: the words of {container} are not under the pointer"
    return _page_pt(page, x, y)


def _caret_at_start(deck, container: str, needle: str) -> bool:
    """Put the caret before the first character of the words; True when that caret is inside the open element."""
    return deck.evaluate(
        "([s, needle]) => { " + _TEXT_NODES_JS + " var ns = textNodes(document.querySelector(s), needle);"
        " var n = ns[0], r = document.createRange(); r.setStart(n, n.data.indexOf(needle)); r.collapse(true);"
        " var sel = getSelection(); sel.removeAllRanges(); sel.addRange(r); var at = document.activeElement;"
        " return !!at && at.isContentEditable && at.contains(n); }", [container, needle])


def _open_typing(page, deck, container: str, needle: str) -> None:
    before = len(_typing(page))
    _click(page, _words_point(page, deck, container, needle))
    page.wait_for_function("(n) => window.__log.filter(function (m) { return m.type === 'htmlit:typing'; })"
                           ".length > n", arg=before)
    deck.wait_for_function("() => !!document.activeElement && document.activeElement.isContentEditable")


def _type_words(page, deck, container: str, needle: str, typed: str) -> None:
    """Open the words, type ``typed`` before them, and press Enter."""
    _open_typing(page, deck, container, needle)
    assert _caret_at_start(deck, container, needle), "the words are inside the element being typed in"
    page.keyboard.type(typed)
    page.keyboard.press("Enter")
    page.wait_for_function("() => window.__log.filter(function (m) { return m.type === 'htmlit:typing'"
                           " && m.on === false; }).length > 0")
    _round_trip(page)


def _ours(page) -> list:
    return page.evaluate("window.__log.filter(function (m) { return m.type === 'htmlit:typing'"
                         " || m.type === 'htmlit:text-edit'; })")


def _edit_msg(eid: str, old: str, before: str, text: str) -> dict:
    return {"type": TEXT_EDIT, "version": 1, "id": eid, "old": old, "before": before, "text": text}


_BOX_MARKS = ("data-tellr-box", "data-tellr-hover", "data-tellr-selected")


def _dom(target, selector: str) -> dict:
    """An element as built: its attributes (without box_layout.py's marks), its element children's outerHTML, and its
    child nodes (text by its data, elements by tag)."""
    return target.evaluate(
        "([s, marks]) => { var el = document.querySelector(s), attrs = {};"
        " Array.prototype.forEach.call(el.attributes, function (a) { if (marks.indexOf(a.name) < 0) attrs[a.name] = a.value; });"
        " return {attrs: attrs, kids: Array.prototype.map.call(el.children, function (c) { return c.outerHTML; }),"
        " nodes: Array.prototype.map.call(el.childNodes, function (n) { return n.nodeType === 3 ? ['#text', n.data]"
        " : n.nodeType === 1 ? [n.localName, null] : ['#' + n.nodeType, null]; })}; }", [selector, list(_BOX_MARKS)])


def _rects(deck, selector: str) -> list:
    """The measured box of every element child of ``selector``."""
    return deck.evaluate("(s) => Array.prototype.map.call(document.querySelector(s).children, function (c) {"
                         " var r = c.getBoundingClientRect(); return [r.left, r.top, r.width, r.height]; })", selector)


def _same_rects(a: list, b: list, tol: float = 0.5) -> bool:
    return len(a) == len(b) and all(abs(x - y) <= tol for ra, rb in zip(a, b) for x, y in zip(ra, rb))


def _shown(target, container: str, run: bool) -> str:
    """The collapsed words shown: a leaf's text, or a run's text (the parent's own text nodes)."""
    return target.evaluate(
        "([s, run]) => { var el = document.querySelector(s); if (!run) return el.textContent.replace(/\\s+/g, ' ').trim();"
        " return Array.prototype.filter.call(el.childNodes, function (n) { return n.nodeType === 3; })"
        ".map(function (n) { return n.data; }).join('').replace(/\\s+/g, ' ').trim(); }", [container, run])


def _expected_nodes(target_name: str, before_nodes: list, text: str) -> list:
    """Rule 4: the parent's child nodes after a run commit: the same elements, and the run as one text node holding
    the raw run's leading whitespace, the text, then its trailing whitespace."""
    lead, trail = RAW_RUN[target_name]
    out, done = [], False
    for kind, data in before_nodes:
        if kind == "#text" and data.strip():
            if not done:
                out.append(["#text", lead + text + trail])
                done = True
        else:
            out.append([kind, data])
    return out


# --- fixture facts --------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("fixture", FIXTURES)
def test_the_fixture_facts_this_file_uses(fixture, server, context):
    page, deck = _open(server, context, fixture, "intro", edit=False)
    assert deck.evaluate("(s) => { var b = document.querySelector(s); return [b.tagName, b.getAttribute('type'),"
                         " b.getAttribute('data-goto')]; }", ROW_BUTTON) == ["BUTTON", "button", "story"]
    row = _dom(deck, CHECK_ROW)
    assert row["nodes"] == [["span", None], ["#text", OWN[fixture]["check-run"]]], row
    head = _dom(deck, HEAD)
    assert head["nodes"] == [["#text", OWN[fixture]["head-run"] + " "], ["span", None]], head
    for name in ("path-title", "path-sub"):
        assert _shown(deck, TARGETS[name][1], False) == OWN[fixture][name]
    _goto(page, deck, "platform")
    assert deck.evaluate("([a, b]) => !!document.querySelector(a) && document.querySelector(a) ==="
                         " document.querySelector(b)", [DOCS_LINK, DOCS_LINK_BY_HREF]), "fixture drift: DOCS_ID's path"
    link = _dom(deck, DOCS_LINK)
    assert link["attrs"] == {"href": OWN_HREF, "target": "_blank", "rel": "noopener"}, link
    assert link["nodes"] == [["#text", "Genie Ontology"]]


# --- rules 1 to 6: typing every piece of text ------------------------------------------------------------------------


@pytest.mark.parametrize("fixture, name", CASES, ids=CASE_IDS)
def test_a_plain_click_types_the_words_and_enter_posts_one_exact_text_edit_and_leaves_the_rest_as_built(
        fixture, name, server, context):
    topic, container, eid, holder, run = TARGETS[name]
    own = OWN[fixture][name]
    page, deck = _open(server, context, fixture, topic)
    parent = ROW_BUTTON if name.startswith("path") else container
    dom0, rects0, at = _dom(deck, parent), _rects(deck, parent), _where(deck)
    _open_typing(page, deck, container, own.split(" ")[0])
    # the innermost selectable is the selection, unarmed (16a), and nothing paged
    assert _sel_ids(deck) == [holder] and _handles(deck) == [], "a click on words types and selects unarmed"
    assert _where(deck) == at
    assert _same_rects(_rects(deck, parent), rects0), "the siblings' boxes do not move while typing"
    assert _caret_at_start(deck, container, own.split(" ")[0])
    page.keyboard.type("MK ")
    page.keyboard.press("Enter")
    page.wait_for_function("() => window.__log.some(function (m) { return m.type === 'htmlit:typing' && !m.on; })")
    _round_trip(page)
    assert _ours(page) == [TYPING_ON, _edit_msg(eid, own, own, "MK " + own), TYPING_OFF]
    assert _where(deck) == at, "neither the space nor Enter pressed the button or followed the link"
    assert _editable(deck) == 0
    assert _shown(deck, container, run) == "MK " + own
    after = _dom(deck, parent)
    assert after["attrs"] == dom0["attrs"], "the parent's attributes are as built (data-goto, type, class, href ...)"
    if run:
        assert after["nodes"] == _expected_nodes(name, dom0["nodes"], "MK " + own), after
        assert after["kids"] == dom0["kids"], "every sibling element keeps its outerHTML"
    elif name.startswith("path"):
        other = " .is" if name == "path-title" else " .it"
        assert _shown(deck, ROW_BUTTON + other, False) == OWN[fixture]["path-sub" if name == "path-title"
                                                                       else "path-title"], "the other words stay"
        assert deck.evaluate("(s) => document.querySelector(s).outerHTML", ROW_BUTTON + " .in") == dom0["kids"][0]
        assert deck.evaluate("(s) => document.querySelector(s).outerHTML", ROW_BUTTON + " .ig") == dom0["kids"][2]
        assert deck.evaluate("(s) => document.querySelector(s).children.length", container) == 0
    # Test edit (Task 16e escalation): rule 4 pins the siblings' boxes after a commit of the SAME text (the test below);
    # this commit lengthens the run, so a sibling after the run follows the longer words. A sibling before the run keeps
    # its box; one after it keeps its size.
    if not name.startswith("path"):
        k = next(i for i, (kind, data) in enumerate(dom0["nodes"]) if kind == "#text" and data.strip()) if run else 0
        before = sum(1 for kind, _ in dom0["nodes"][:k] if kind != "#text" and not kind.startswith("#"))
        now = _rects(deck, parent)
        assert _same_rects(now[:before], rects0[:before]), "the siblings before the run did not move"
        assert _same_rects([r[2:] for r in now[before:]], [r[2:] for r in rects0[before:]]), \
            "the siblings after the run keep their size"


@pytest.mark.parametrize("fixture, name", [("demo", "check-run"), ("demo", "head-run"), ("pov", "head-run")])
def test_typing_a_run_moves_no_sibling_and_an_unchanged_commit_leaves_the_exact_nodes(fixture, name, server, context):
    topic, container, eid, holder, run = TARGETS[name]
    own = OWN[fixture][name]
    page, deck = _open(server, context, fixture, topic)
    dom0, rects0 = _dom(deck, container), _rects(deck, container)
    _open_typing(page, deck, container, own.split(" ")[0])
    assert _same_rects(_rects(deck, container), rects0), "rule 4: the siblings' boxes do not move while typing"
    page.keyboard.press("Enter")
    _round_trip(page)
    assert _ours(page) == [TYPING_ON, TYPING_OFF], "an unchanged commit posts no edit"
    assert _dom(deck, container) == dom0, "no wrapper, no attribute, the run's raw text node as built"
    assert _same_rects(_rects(deck, container), rects0)
    # Escape after typing puts the exact nodes back too
    _open_typing(page, deck, container, own.split(" ")[0])
    page.keyboard.type("zz")
    page.keyboard.press("Escape")
    _round_trip(page)
    assert _posted(page, TEXT_EDIT) == []
    assert _dom(deck, container) == dom0


@pytest.mark.parametrize("fixture, name", [("demo", "check-run"), ("demo", "head-run"), ("pov", "head-run")])
def test_a_paste_into_a_run_lands_in_its_words_and_a_paste_over_the_element_beside_it_changes_nothing(
        fixture, name, server, context):
    """Rule 4 (Task 16e escalation): a paste changes only the run; one whose selection reaches the element beside it
    is refused, so the sibling is never deleted."""
    topic, container, eid, holder, run = TARGETS[name]
    own = OWN[fixture][name]
    word = own.split(" ")[0]
    page, deck = _open(server, context, fixture, topic)
    dom0 = _dom(deck, container)
    _open_typing(page, deck, container, word)
    # copy the run's first word (a trusted Cmd+C over a range inside the run), then paste it before the words
    deck.evaluate("([s, needle]) => { " + _TEXT_NODES_JS + " var n = textNodes(document.querySelector(s), needle)[0],"
                  " i = n.data.indexOf(needle), r = document.createRange(); r.setStart(n, i); r.setEnd(n, i + needle.length);"
                  " var sel = getSelection(); sel.removeAllRanges(); sel.addRange(r); }", [container, word])
    page.keyboard.press("Meta+c")
    assert _caret_at_start(deck, container, word)
    page.keyboard.press("Meta+v")
    _round_trip(page)
    assert _shown(deck, container, True) == word + own, "the paste lands in the run's words"
    # a selection over the whole parent, sibling included (what Cmd+A gives in the heading): a paste over it is refused
    deck.evaluate("(s) => { var r = document.createRange(); r.selectNodeContents(document.querySelector(s));"
                  " var sel = getSelection(); sel.removeAllRanges(); sel.addRange(r); }", container)
    page.keyboard.press("Meta+v")
    _round_trip(page)
    assert _shown(deck, container, True) == word + own
    assert [k.replace(' contenteditable="false"', "") for k in _dom(deck, container)["kids"]] == dom0["kids"], \
        "the element beside the run is still there, as built"
    page.keyboard.press("Enter")
    _round_trip(page)
    assert _posted(page, TEXT_EDIT) == [_edit_msg(eid, own, own, word + own)]
    after = _dom(deck, container)
    assert after["kids"] == dom0["kids"] and after["attrs"] == dom0["attrs"]
    assert after["nodes"] == _expected_nodes(name, dom0["nodes"], word + own), after


@pytest.mark.parametrize("fixture, name, key, edge", [("demo", "check-run", "Backspace", "start"),
                                                     ("pov", "check-run", "Backspace", "start"),
                                                     ("demo", "head-run", "Delete", "end"),
                                                     ("pov", "head-run", "Delete", "end")])
def test_a_delete_at_a_run_s_edge_never_takes_the_element_beside_it(fixture, name, key, edge, server, context):
    """Rule 4 (Task 16e review): a Backspace at a run's start (the check mark before the checklist row's words) or a
    Delete at its end (the accent run after the heading's lead) is stopped, so the element beside the run stays, and
    Escape then leaves the exact nodes as built with no edit posted."""
    topic, container, eid, holder, run = TARGETS[name]
    own = OWN[fixture][name]
    word = own.split(" ")[0]
    page, deck = _open(server, context, fixture, topic)
    dom0 = _dom(deck, container)
    _open_typing(page, deck, container, word)
    placed = deck.evaluate(
        "([s, needle, edge]) => { " + _TEXT_NODES_JS + " var n = textNodes(document.querySelector(s), needle)[0],"
        " r = document.createRange(); r.setStart(n, edge === 'start' ? 0 : n.data.length); r.collapse(true);"
        " var sel = getSelection(); sel.removeAllRanges(); sel.addRange(r); var at = document.activeElement;"
        " return !!at && at.isContentEditable && at.contains(n); }", [container, word, edge])
    assert placed, "the caret is at the run's edge, inside the element being typed in"
    page.keyboard.press(key)
    page.keyboard.press(key)
    _round_trip(page)
    assert [k.replace(' contenteditable="false"', "") for k in _dom(deck, container)["kids"]] == dom0["kids"], \
        "the element beside the run is still there, as built"
    assert _shown(deck, container, True) == own, "the run's words are unchanged"
    page.keyboard.press("Escape")
    _round_trip(page)
    assert _posted(page, TEXT_EDIT) == []
    assert _dom(deck, container) == dom0


@pytest.mark.parametrize("part, own", [(" .in", "4"), (" .ig", "▸")])
def test_the_row_number_and_glyph_of_a_path_row_are_leaves_that_take_typing(part, own, server, context):
    page, deck = _open(server, context, "demo", "intro")
    container = ROW_BUTTON + part
    eid = ROW_BUTTON_ID + (".0" if part == " .in" else ".2")
    _type_words(page, deck, container, own, "MK")
    assert _posted(page, TEXT_EDIT) == [_edit_msg(eid, own, own, "MK" + own)]
    assert _where(deck)[1] == "intro"


def test_a_space_while_typing_in_a_path_row_never_presses_the_button(server, context):
    page, deck = _open(server, context, "demo", "intro")
    container = TARGETS["path-title"][1]
    at = _where(deck)
    _open_typing(page, deck, container, "The")
    for _ in range(3):
        page.keyboard.press(" ")
    page.wait_for_timeout(300)
    assert _where(deck) == at, "a space in a button's words is a space, never the button's click (data-goto)"
    assert deck.evaluate("() => !!document.activeElement && document.activeElement.isContentEditable"), \
        "the typing is still open"
    assert _posted(page, TEXT_EDIT) == [], "nothing was committed by a synthetic click"


def test_a_second_click_inside_a_link_being_typed_in_moves_the_caret_and_opens_nothing(server, context):
    page, deck = _open(server, context, "demo", "platform")
    pages = len(context.pages)
    _open_typing(page, deck, DOCS_LINK, "Genie")
    _click(page, _words_point(page, deck, DOCS_LINK, "Ontology"))
    page.wait_for_timeout(400)
    assert len(context.pages) == pages, "the link opened nothing"
    assert deck.evaluate("(s) => document.activeElement === document.querySelector(s)", DOCS_LINK)
    assert _typing(page) == [TYPING_ON], "still the same typing session"


def test_hovering_a_run_s_words_outlines_them_and_changes_nothing_on_the_slide(server, context):
    from PIL import Image

    page, deck = _open(server, context, "demo", "intro")
    words = _words_rect(deck, CHECK_ROW, "A first")
    row = deck.evaluate("(s) => { var r = document.querySelector(s).getBoundingClientRect();"
                        " return {left: r.left, top: r.top, bottom: r.bottom}; }", CHECK_ROW)
    # the strip just left of the words, between the check mark and them: inside the row, clear of the row's own
    # hover outline (which sits outside the row's box)
    strip = {"x": words["left"] - 5, "y": words["top"], "width": 4, "height": words["h"]}
    assert strip["x"] > row["left"] + 6 and words["top"] >= row["top"] and words["bottom"] <= row["bottom"], \
        "fixture drift: the strip left of the checklist row's words lies inside the row"
    box = page.locator('iframe[name="htmlit-deck"]').bounding_box()
    clip = {"x": box["x"] + strip["x"], "y": box["y"] + strip["y"], "width": strip["width"], "height": strip["height"]}

    def reds() -> int:
        img = Image.open(io.BytesIO(page.screenshot(clip=clip))).convert("RGB")
        return sum(1 for (r, g, b) in img.getdata() if r > 200 and g < 120 and b < 110)

    page.mouse.move(*_page_pt(page, 5, 5))
    page.wait_for_timeout(250)
    plain = reds()
    deck.evaluate("(s) => { window.__mut = 0; new MutationObserver(function (ms) { ms.forEach(function (m) {"
                  " if (m.type === 'attributes' && m.attributeName === 'data-tellr-hover') return; window.__mut++; });"
                  " }).observe(document.querySelector(s), {subtree: true, childList: true, characterData: true,"
                  " attributes: true}); }", INTRO)
    page.mouse.move(*_words_point(page, deck, CHECK_ROW, "A first"))
    page.wait_for_timeout(250)
    assert reds() > plain, "the run's words show the accent outline"
    assert deck.evaluate("window.__mut") == 0, "hovering changes no node, text or attribute of the slide"


# --- rule 6: put-back, undo and redo ----------------------------------------------------------------------------------


@pytest.mark.parametrize("fixture, name", CASES, ids=CASE_IDS)
def test_the_put_back_command_and_undo_and_redo_replay_a_typed_commit(fixture, name, server, context):
    topic, container, eid, holder, run = TARGETS[name]
    own = OWN[fixture][name]
    page, deck = _open(server, context, fixture, topic)
    parent = ROW_BUTTON if name.startswith("path") else container
    dom0 = _dom(deck, parent)
    _type_words(page, deck, container, own.split(" ")[0], "MK ")
    first = _edit_msg(eid, own, own, "MK " + own)
    assert _posted(page, TEXT_EDIT) == [first]
    # undo: html-it's own again, posted as "" (16d rule 7); redo: the original message again
    deck.evaluate("() => window.focus()")
    page.keyboard.press(UNDO)
    page.wait_for_function("() => window.__log.filter(function (m) { return m.type === 'htmlit:text-edit'; }).length >= 2")
    assert _posted(page, TEXT_EDIT)[1] == _edit_msg(eid, own, "MK " + own, "")
    assert _shown(deck, container, run) == own
    assert _dom(deck, parent) == dom0, "undo puts the exact nodes back"
    page.keyboard.press(REDO)
    page.wait_for_function("() => window.__log.filter(function (m) { return m.type === 'htmlit:text-edit'; }).length >= 3")
    assert _posted(page, TEXT_EDIT)[2] == first
    assert _shown(deck, container, run) == "MK " + own
    # the frame's put-back sets it in place, and "" puts back html-it's own
    page.evaluate("([id]) => window.__cmd({cmd: 'text', id: id, text: 'MK put back'})", [eid])
    deck.wait_for_function("([s, run]) => { var el = document.querySelector(s); var t = run ? Array.prototype.filter"
                           ".call(el.childNodes, function (n) { return n.nodeType === 3; }).map(function (n) {"
                           " return n.data; }).join('') : el.textContent; return t.indexOf('MK put back') >= 0; }",
                           arg=[container, run])
    assert _shown(deck, container, run) == "MK put back"
    page.evaluate("([id]) => window.__cmd({cmd: 'text', id: id, text: ''})", [eid])
    _round_trip(page)
    assert _shown(deck, container, run) == own
    assert _dom(deck, parent) == dom0
    assert len(_posted(page, TEXT_EDIT)) == 3, "a put-back posts nothing"


@pytest.mark.parametrize("fixture, name", [("demo", "check-run"), ("demo", "head-run"), ("pov", "head-run")])
def test_a_run_s_put_back_lands_while_another_element_is_being_typed_in(fixture, name, server, context):
    """Rule 6 and 10's refusal put-back (Task 16e review): the frame's ``{cmd:'text', id, text}`` for a run is applied
    even while a person types in another element (a refused save answered after the next click), so the slide never
    keeps words the server refused."""
    topic, container, eid, holder, run = TARGETS[name]
    own = OWN[fixture][name]
    page, deck = _open(server, context, fixture, topic)
    dom0 = _dom(deck, container)
    _type_words(page, deck, container, own.split(" ")[0], "MK ")
    assert _shown(deck, container, True) == "MK " + own
    # the person goes on typing in a path row's title while the run's save comes back refused
    other = TARGETS["path-title"][1]
    _open_typing(page, deck, other, OWN[fixture]["path-title"].split(" ")[0])
    page.evaluate("([id]) => window.__cmd({cmd: 'text', id: id, text: ''})", [eid])
    _round_trip(page)
    assert deck.evaluate("(s) => document.activeElement === document.querySelector(s)", other), \
        "the other element is still being typed in"
    assert _shown(deck, container, True) == own, "the refused run shows html-it's own words again"
    page.keyboard.press("Escape")
    _round_trip(page)
    assert _dom(deck, container) == dom0


# --- rules 2 and 3: Edit off still navigates --------------------------------------------------------------------------


@pytest.mark.parametrize("fixture", FIXTURES)
def test_with_edit_off_a_typed_path_row_still_jumps_to_its_topic_and_keeps_its_attributes(fixture, server, context):
    page, deck = _open(server, context, fixture, "intro")
    attrs0 = _dom(deck, ROW_BUTTON)["attrs"]
    _type_words(page, deck, TARGETS["path-title"][1], "The", "MK ")
    assert _dom(deck, ROW_BUTTON)["attrs"] == attrs0
    _edit_off(page, deck)
    _click(page, _words_point(page, deck, TARGETS["path-title"][1], "MK"))
    deck.wait_for_function("() => HTMLIT_DECK.getState().slideId === 'story'")
    assert _typing(page) == [TYPING_ON, TYPING_OFF], "with Edit off a click never types"


@pytest.mark.parametrize("fixture", FIXTURES)
def test_with_edit_off_a_typed_link_keeps_its_address_and_its_click_reaches_the_page(fixture, server, context):
    page, deck = _open(server, context, fixture, "platform")
    _type_words(page, deck, DOCS_LINK, "Genie", "MK ")
    assert _href(deck) == {"href": OWN_HREF, "target": "_blank", "rel": "noopener"}
    _edit_off(page, deck)
    deck.evaluate("() => { window.__reached = []; document.addEventListener('click', function (e) {"
                  " var a = e.target.closest && e.target.closest('a'); window.__reached.push({a: !!a,"
                  " href: a ? a.getAttribute('href') : null, prevented: e.defaultPrevented}); e.preventDefault(); }); }")
    pages = len(context.pages)
    _click(page, _words_point(page, deck, DOCS_LINK, "MK"))
    page.wait_for_timeout(300)
    assert deck.evaluate("window.__reached") == [{"a": True, "href": OWN_HREF, "prevented": False}], \
        "the click reached the page with the link's own address, not prevented"
    assert len(context.pages) == pages
    assert _typing(page) == [TYPING_ON, TYPING_OFF]


# --- rules 5, 6 and 11: saved, kept through a chat turn, and shown in every context ----------------------------------


def _typed_story(fixture: str, entries: dict) -> dict:
    """The story with ``deck.text`` written directly (as a saved story holds it), so these boot tests do not lean on
    the server's ``with_text`` (pinned in test_htmlit_typed_ids.py)."""
    story = copy.deepcopy(STORIES_BY[fixture])
    story.setdefault("deck", {})["text"] = {eid: {"old": old, "text": text} for eid, (old, text) in entries.items()}
    return story


def _all_entries(fixture: str) -> dict:
    out = {TARGETS[n][2]: (OWN[fixture][n], f"MK-{n} " + OWN[fixture][n]) for n in TARGETS}
    out[DOCS_ID + "@href"] = (OWN_HREF, NEW_HREF)
    return out


def _assert_shows(target, fixture: str, topic: str, entries: dict) -> None:
    for name, (t, container, eid, _holder, run) in TARGETS.items():
        if t != topic:
            continue
        want = entries[eid][1]
        assert _shown(target, container, run) == want, (name, _shown(target, container, run))
        if run:
            lead, trail = RAW_RUN[name]
            texts = target.evaluate("(s) => Array.prototype.filter.call(document.querySelector(s).childNodes,"
                                    " function (n) { return n.nodeType === 3 && n.data.trim(); }).map(function (n) {"
                                    " return n.data; })", container)
            assert texts == [lead + want + trail], (name, texts)
    if topic == "intro":
        assert target.evaluate("(s) => document.querySelector(s).getAttribute('data-goto')", ROW_BUTTON) == "story"
    if topic == "platform":
        assert _dom(target, DOCS_LINK)["attrs"] == {"href": NEW_HREF, "target": "_blank", "rel": "noopener"}


@pytest.mark.parametrize("fixture", FIXTURES)
def test_a_typed_edit_saved_and_kept_through_a_chat_turn_shows_on_its_own_words_after_a_reload(
        fixture, server, context):
    page, deck = _open(server, context, fixture, "intro")
    _type_words(page, deck, TARGETS["check-run"][1], "A", "MK ")
    _type_words(page, deck, TARGETS["head-run"][1], "Today", "MK ")
    posted = _posted(page, TEXT_EDIT)
    assert [m["id"] for m in posted] == [CHECK_ROW_ID + "~0", HEAD_ID + "~0"]
    saved = copy.deepcopy(STORIES_BY[fixture])
    for m in posted:
        saved = htmlit_deck.with_text(saved, m["id"], m["old"], m["text"])
    kept = htmlit_deck.keep_person_edits(copy.deepcopy(STORIES_BY[fixture]), saved, pasted=False)
    assert htmlit_deck.texts(kept) == htmlit_deck.texts(saved)
    for label, story in (("saved", saved), ("chat-turn", kept)):
        page2, deck2 = _open(server, context, fixture, "intro", story=story, session=f"t16e-reload-{fixture}-{label}",
                             edit=False)
        assert _shown(deck2, CHECK_ROW, True) == "MK " + OWN[fixture]["check-run"], label
        assert _dom(deck2, HEAD)["nodes"] == [["#text", "MK " + OWN[fixture]["head-run"] + " "], ["span", None]], label
        page2.close()


@pytest.mark.parametrize("where", ["frame", "alone", "topic-preview", "single-file", "export"])
@pytest.mark.parametrize("fixture", FIXTURES)
def test_every_typed_kind_shows_at_boot_in_every_context(where, fixture, server, context, tmp_path):
    entries = _all_entries(fixture)
    story = _typed_story(fixture, entries)
    session = f"t16e-boot-{fixture}-{where}"
    _store(session, story)
    folder = f"/api/sessions/{session}/htmlit/"
    for topic in ("intro", "platform"):
        if where == "frame":
            page, target = _host(server, context, f"?session={session}")
            _goto(page, target, topic)
        elif where == "alone":
            target = context.new_page()
            target.goto(server + folder + f"deck.html?v=1#{topic}", wait_until="domcontentloaded")
        elif where == "topic-preview":
            target = context.new_page()
            target.goto(server + folder + f"topics/{topic}.html?v=1", wait_until="domcontentloaded")
        else:
            htmlit_deck.clear_build_cache()
            try:
                if where == "single-file":
                    body = htmlit_deck.render(story, htmlit_deck.SINGLE_FILE_NAME)
                else:
                    [doc] = [d for d in htmlit_deck.export_documents(story) if f'"#{topic}/settled"' in d["html"]]
                    body = doc["html"]
            finally:
                htmlit_deck.clear_build_cache()
            path = tmp_path / f"{where}-{topic}" / "deck.html"
            path.parent.mkdir()
            path.write_text(body, encoding="utf-8")
            target = context.new_page()
            target.goto(path.resolve().as_uri())
        target.wait_for_function("() => !!window.HTMLIT_DECK")
        _assert_shows(target, fixture, topic, entries)
        assert target.evaluate("document.querySelectorAll('[contenteditable], [data-tellr-text]').length") == 0


def test_boot_apply_shows_a_run_or_an_address_only_where_it_still_holds_old(server, context):
    story = copy.deepcopy(STORIES_BY["demo"])
    story["deck"]["text"] = {
        CHECK_ROW_ID + "~0": {"old": "Not the row's words", "text": "MK wrong old"},
        "intro/1.0.0.4.0.2~0": {"old": "Who owns it", "text": "MK right old"},
        CHECK_ROW_ID + "~1": {"old": "A first use case", "text": "MK no second run"},
        HEAD_ID + "~0": {"old": "Today's session,", "text": "MK lead"},
        DOCS_ID + "@href": {"old": "https://example.com/not-own", "text": "https://example.com/wrong-old"},
        "platform/1.0.3.2.1.0@href": {"old": "https://docs.databricks.com/aws/en/dev-tools/databricks-apps/",
                                      "text": "https://example.com/apps"},
        "platform/1.0.2.0.1@href": {"old": OWN_HREF, "text": "https://example.com/not-a-link"},
        "platform/1.0.0.0@href": {"old": "", "text": "https://example.com/no-href"},
    }
    page, deck = _open(server, context, "demo", "intro", story=story, session="t16e-boot-guard", edit=False)
    assert _shown(deck, CHECK_ROW, True) == "A first use case", "old differs: html-it's own stays"
    assert _shown(deck, INTRO + " .icard.decide > div.idec:nth-of-type(2)", True) == "MK right old"
    assert _dom(deck, HEAD)["nodes"] == [["#text", "MK lead "], ["span", None]]
    _goto(page, deck, "platform")
    assert deck.evaluate("(s) => document.querySelector(s).getAttribute('href')", DOCS_LINK) == OWN_HREF
    assert deck.evaluate("() => document.querySelector('" + PLATFORM + " a[href=\"https://example.com/apps\"]')"
                         " !== null")
    assert deck.evaluate("() => document.querySelectorAll('" + PLATFORM + " [href=\"https://example.com/not-a-link\"],"
                         " " + PLATFORM + " [href=\"https://example.com/no-href\"]').length") == 0, \
        "an address is set only on an <a> whose own href equals old"


@pytest.mark.parametrize("bad", ["javascript:alert(1)", "data:text/html,hi", "ftp://example.com/x", "http:foo"])
def test_boot_apply_never_sets_a_stored_address_the_deck_would_refuse(bad, server, context):
    story = copy.deepcopy(STORIES_BY["demo"])
    story["deck"]["text"] = {DOCS_ID + "@href": {"old": OWN_HREF, "text": bad}}
    page, deck = _open(server, context, "demo", "platform", story=story, session="t16e-boot-bad", edit=False)
    assert deck.evaluate("(s) => document.querySelector(s).getAttribute('href')", DOCS_LINK) == OWN_HREF


# --- section B: the pointed link and its address ----------------------------------------------------------------------


def _links(page) -> list:
    return _posted(page, LINK)


def _point_link(page, deck) -> None:
    _open_typing(page, deck, DOCS_LINK, "Genie")
    page.keyboard.press("Escape")
    _round_trip(page)


def _link_cmd(page, href: str) -> None:
    page.evaluate("(h) => window.__cmd({cmd: 'link', href: h})", href)
    _round_trip(page)


def _href(deck, edit: bool = True) -> dict:
    """The docs link's attributes. Test edit (Task 16e escalation): with Edit on the link is a typeable leaf, so it also
    carries Tellr's own typing mark ``data-tellr-text`` = its id (Task 8, pinned in test_htmlit_text_edit_browser.py);
    that mark, and nothing else, is taken off before the exact compare, and with Edit off it must be absent."""
    attrs = dict(_dom(deck, DOCS_LINK)["attrs"])
    assert attrs.pop("data-tellr-text", None) == (DOCS_ID if edit else None), attrs
    return attrs


@pytest.mark.parametrize("fixture", FIXTURES)
def test_a_click_on_a_link_s_words_points_at_it_and_a_press_elsewhere_clears_it(fixture, server, context):
    page, deck = _open(server, context, fixture, "platform")
    assert _links(page) == []
    _open_typing(page, deck, DOCS_LINK, "Genie")
    _round_trip(page)
    assert _links(page) == [{"type": LINK, "version": 1, "href": OWN_HREF}]
    # a press on other words clears it
    other = PLATFORM + " .eyebrow"
    assert deck.evaluate("(s) => !!document.querySelector(s) && !document.querySelector(s).closest('a')", other)
    _click(page, _words_point(page, deck, other, deck.evaluate("(s) => document.querySelector(s).textContent"
                                                                ".trim().split(' ')[0]", other)))
    _round_trip(page)
    assert _links(page) == [{"type": LINK, "version": 1, "href": OWN_HREF}, {"type": LINK, "version": 1, "href": None}]
    page.keyboard.press("Escape")
    # pointed again, then Edit off clears it
    _point_link(page, deck)
    _edit_off(page, deck)
    _round_trip(page)
    assert _links(page)[-2:] == [{"type": LINK, "version": 1, "href": OWN_HREF},
                                 {"type": LINK, "version": 1, "href": None}]
    # pointed again, then a topic change clears it
    _edit_on(page, deck)
    _point_link(page, deck)
    _goto(page, deck, "intro")
    _round_trip(page)
    assert _links(page)[-1] == {"type": LINK, "version": 1, "href": None}


def test_a_click_on_text_that_is_not_a_link_posts_no_link(server, context):
    page, deck = _open(server, context, "demo", "intro")
    _open_typing(page, deck, TARGETS["path-title"][1], "The")
    page.keyboard.press("Escape")
    _round_trip(page)
    assert _links(page) == []


@pytest.mark.parametrize("fixture", FIXTURES)
def test_the_link_command_sets_the_address_keeps_target_and_rel_and_posts_one_address_edit(fixture, server, context):
    page, deck = _open(server, context, fixture, "platform")
    _point_link(page, deck)
    _link_cmd(page, NEW_HREF)
    assert _posted(page, TEXT_EDIT) == [_edit_msg(DOCS_ID + "@href", OWN_HREF, OWN_HREF, NEW_HREF)]
    assert _href(deck) == {"href": NEW_HREF, "target": "_blank", "rel": "noopener"}
    assert _shown(deck, DOCS_LINK, False) == "Genie Ontology", "the words never change with the address"
    # unchanged: nothing
    _link_cmd(page, NEW_HREF)
    assert len(_posted(page, TEXT_EDIT)) == 1
    # "" puts back html-it's own
    _link_cmd(page, "")
    assert _posted(page, TEXT_EDIT)[1] == _edit_msg(DOCS_ID + "@href", OWN_HREF, NEW_HREF, "")
    assert _href(deck)["href"] == OWN_HREF
    # mailto and http with a host are accepted
    _link_cmd(page, "mailto:team@example.com")
    _link_cmd(page, "http://example.com/plain")
    assert [m["text"] for m in _posted(page, TEXT_EDIT)[2:]] == ["mailto:team@example.com", "http://example.com/plain"]
    assert _href(deck) == {"href": "http://example.com/plain", "target": "_blank", "rel": "noopener"}


@pytest.mark.parametrize("bad", ["javascript:alert(1)", "JavaScript:alert(1)", "data:text/html,hi",
                                 "ftp://example.com/x", "http:foo", "http://", "https://exa mple.com",
                                 "https://" + "a" * 1993])
def test_the_deck_refuses_an_address_that_is_not_https_http_with_a_host_or_mailto(bad, server, context):
    page, deck = _open(server, context, "demo", "platform")
    _point_link(page, deck)
    _link_cmd(page, bad)
    assert _posted(page, TEXT_EDIT) == []
    assert _href(deck) == {"href": OWN_HREF, "target": "_blank", "rel": "noopener"}


def test_the_link_command_does_nothing_without_a_pointed_link_or_with_edit_off(server, context):
    page, deck = _open(server, context, "demo", "platform")
    _link_cmd(page, NEW_HREF)
    assert _posted(page, TEXT_EDIT) == [] and _href(deck)["href"] == OWN_HREF
    _point_link(page, deck)
    _edit_off(page, deck)
    _link_cmd(page, NEW_HREF)
    assert _posted(page, TEXT_EDIT) == [] and _href(deck, edit=False)["href"] == OWN_HREF


def test_undo_and_redo_replay_an_address_and_the_put_back_restores_it(server, context):
    page, deck = _open(server, context, "demo", "platform")
    _point_link(page, deck)
    _link_cmd(page, NEW_HREF)
    first = _edit_msg(DOCS_ID + "@href", OWN_HREF, OWN_HREF, NEW_HREF)
    deck.evaluate("() => window.focus()")
    page.keyboard.press(UNDO)
    _round_trip(page)
    assert _posted(page, TEXT_EDIT) == [first, _edit_msg(DOCS_ID + "@href", OWN_HREF, NEW_HREF, "")]
    assert _href(deck) == {"href": OWN_HREF, "target": "_blank", "rel": "noopener"}
    assert _shown(deck, DOCS_LINK, False) == "Genie Ontology", "an address step never sets the words"
    page.keyboard.press(REDO)
    _round_trip(page)
    assert _posted(page, TEXT_EDIT)[2] == first
    assert _href(deck)["href"] == NEW_HREF
    # the frame's refusal put-back restores the address before
    page.evaluate("([id, h]) => window.__cmd({cmd: 'text', id: id, text: h})", [DOCS_ID + "@href", OWN_HREF])
    _round_trip(page)
    assert _href(deck)["href"] == OWN_HREF
    page.evaluate("([id]) => window.__cmd({cmd: 'text', id: id, text: 'https://example.com/put'})", [DOCS_ID + "@href"])
    _round_trip(page)
    assert _href(deck)["href"] == "https://example.com/put"
    page.evaluate("([id]) => window.__cmd({cmd: 'text', id: id, text: ''})", [DOCS_ID + "@href"])
    _round_trip(page)
    assert _href(deck)["href"] == OWN_HREF
    page.evaluate("([id]) => window.__cmd({cmd: 'text', id: id, text: 'javascript:alert(1)'})", [DOCS_ID + "@href"])
    _round_trip(page)
    assert _href(deck)["href"] == OWN_HREF, "a put-back the deck would refuse sets nothing"
    assert _shown(deck, DOCS_LINK, False) == "Genie Ontology"
    assert len(_posted(page, TEXT_EDIT)) == 3, "put-backs post nothing"


def test_a_saved_address_shows_after_a_reload_and_a_chat_turn(server, context):
    page, deck = _open(server, context, "pov", "platform")
    _point_link(page, deck)
    _link_cmd(page, NEW_HREF)
    [m] = _posted(page, TEXT_EDIT)
    saved = htmlit_deck.with_text(copy.deepcopy(STORIES_BY["pov"]), m["id"], m["old"], m["text"])
    kept = htmlit_deck.keep_person_edits(copy.deepcopy(STORIES_BY["pov"]), saved, pasted=False)
    for label, story in (("saved", saved), ("chat-turn", kept)):
        page2, deck2 = _open(server, context, "pov", "platform", story=story, session=f"t16e-href-{label}", edit=False)
        assert _href(deck2, edit=False) == {"href": NEW_HREF, "target": "_blank", "rel": "noopener"}, label
        page2.close()
