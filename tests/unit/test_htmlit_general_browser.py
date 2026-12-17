# ruff: noqa: F811 — fixtures are imported, then requested by name.
"""A general deck in a real browser, part 1 (plan Task 13a): builds, typing, hand layout, the presenter, agenda jumps
and reveal-detail.

The deck is the 12-topic general fixture ``tests/unit/fixtures/htmlit_general/features_story.json`` (every kind, an
agenda whose items jump, three ``detail`` items, a ``cue``, a link, and the agenda's own ``say``), stored with its
Medium builds (``with_builds``: ``reasons`` and ``options``). Tellr's own file route serves it through the real
``SecurityHeadersMiddleware``; two host pages frame it as Tellr does: the hand-layout host of
``test_htmlit_box_layout_browser.py`` (``?v=1&builds=off``, every message the deck posts recorded in ``__log``) and the
Present host of ``test_htmlit_builds_medium_browser.py`` (its Present button and Tellr's Present rule). Both servers
are module fixtures that patch ``htmlit_deck.load``, so every session is stored in both servers' story maps.

What is pinned (each one behavioural, read from the live pages):

1. Builds. On the Medium deck, the Right key walks every topic: the two picked topics take two builds each and then
   settle, every other topic is one settled view. At each build the active ``.slide`` is that topic and exactly the
   steps of that build and the ones before it are shown (by ``data-build-id``, and by computed opacity); at each
   settled view of a content topic exactly the story's items show (an empty part, such as the hidden change card of a
   compare with no ``change``, never does). The presenter's Builds button shows, reading Builds on. On steps every
   build of every content topic; Off shows every topic whole.
2. Edit and typing. With builds off and Edit on, every typeable unit of every topic (the T12a table,
   ``units_by_id``) takes typed words: the deck posts the one exact ``htmlit:text-edit`` and shows the new words in
   place, and the topic never changes. The link's address changes through the pointed link and ``{cmd:'link'}``. A
   click on an agenda card with Edit on leaves the active topic unchanged.
3. Hand layout. One card per content kind is moved and resized, and Add text box and Add box land on a figures
   topic. The posts are saved as Tellr saves them (``with_layout``, ``_with_layouts``, ``_with_hand_edits``), and a
   reload shows every card and both added elements where they were left.
4. Notes and the presenter. At Medium, with builds on and off, the presenter reads the agenda's whole-slide script
   paragraph by paragraph: its headline, each item, then its own ``say`` last (T12d). The topic's notes show, and on
   the figures topic the Do cue shows in ``#cue`` and is never read aloud.
5. Agenda jumps. With Edit off, a click on each agenda card makes its target topic the ``.slide.active`` one, at the
   position its number shows.
6. Reveal-detail. On the settled view, a click on each detail trigger opens its own panel (``on``, visible, the
   trigger's ``aria-expanded="true"``); a second click, or the panel's close button, closes it; before the click the
   panel is not visible.

Part 2 (plan Task 13b, tests 7 to 11; the module's own test 7 above is T13a's reviewer test):

7. PDF. Under print media every section is drawn, every item of a content topic shows, each section is one 1360 by 765
   page starting where the one before it ends with a page break after it, and Chromium's PDF has one page per topic.
8. The canvas. Every kind at ``GENERAL_SCHEMA``'s limits (read from the schema; the story passes ``check_story``),
   including a six-item agenda with ``goto`` and ``sub``, lays out at 1360 by 765 with no overflow of the section,
   its stage or an item card, on the live settled view and in the kit's PowerPoint capture. So does every shorter
   agenda, points list and compare side with every string still at its longest (the CSS compacts by item count).
9. Save as HTML. The single file, alone in its folder, opens from ``file://``, walks every topic and reads the saved
   lines in its own presenter.
10. No Databricks (any case) in the served deck's visible text, names (aria-label, alt, title) or ``document.title``,
    nor in ``export_documents``' notes and documents, on a non-Databricks install, with no look and with a look.
11. The logo. A look's logo shows (loaded, drawn) on the title and end topics only.

Part 3 (plan Task 13c, tests 12 to 15):

12. A look's colours and font. With a look (a realistic ``Brand`` through ``branded`` and ``apply_brand``), in the
    light theme, on every general kind: the headline accent (under ``html.no-shimmer``) is the look's accent, the
    title topic's shapes are the accent, the title, section and end grounds are the look's ink with its surface as
    their headline colour, a content headline is the ink, the agenda number is the surface, and the headline, an
    eyebrow, a figure label, a compare label, the agenda number and its arrow are all set in the look's font. With
    no look the same checks give the house values.
13. The default look. On a non-Databricks install a general story with no look wears the org's default design
    system, and test 12's look checks hold on the deck ``branded`` serves.
14. Empty parts take no space: a compare with no change hides its change card and splits into two equal columns, a
    title with no subtitle hides its byline, and an empty eyebrow, item sub, agenda sub, figure note, compare title,
    links row and end subtitle each have a 0 by 0 box.
15. Export chrome: under print media and in the PowerPoint capture, a compare side's Details button has a 0 by 0 box.

RED at 55286142 (product gaps, see task-13c-tests-report.md): tests 12 (with a look) and 13, only on the font of the
eyebrow, the figure label, the compare label, the agenda number and its arrow (the shell's ``font:`` shorthands name
DM Sans), and on the agenda number's colour (the shell's ``#fff``).

RED at 7364ce13 (product gaps, see task-13b-tests-report.md): test 8 for the agenda, the points topic and the compare
topic, live and in the capture. RED at 7a1e6ea6 (T13b review): the sub-maximum fit for four detail points (4 px), two
compare points a side (40 px live) and a compare of three points against two (20 px live).

Attach-only: the module skips unless ``SHARED_BROWSER_CDP`` is set (its own ``browser`` fixture, never a launch), one
new context per test, closed after it. Every CSP violation and page error in a test's context fails it.

RED at 94d55e88, before the T13a fix (product gaps, see the report):
  - test 2 [options]: a space typed in the compare side's ``button.detail-open`` ("Details") is dropped ("MKDetails").
  - test 3: a resized points card never grows wider: ``GENERAL_CSS`` caps ``.icard.points`` at ``max-width:880px``.

SABOTAGE (see task-13a-tests-report.md for the runs):
  - ``data-topic-kind`` dropped from a general section            -> test 1 RED (the hidden change card shows).
  - the own ``say`` left off the whole-slide script                -> test 4 RED (the last paragraph).
  - ``data-goto`` dropped from an agenda card                      -> test 5 RED (and test 1: the Medium pick).
  - a detail panel's id differs from its trigger's                 -> test 6 RED.
  - text_edit.py lets a click on words reach the deck              -> test 2 RED (the deck moves while typing).
  - box_layout.py's boot apply skips the stored layout             -> test 3 RED (on the reload check).
  (part 2, see task-13b-tests-report.md)
  - a print rule hides a general section, or drops its page break -> test 7 (part 2) RED.
  - a GENERAL_CSS rule grows the headings, or widens figure cards -> test 8 RED for the kinds that fit.
  - single_file_html skips bake_lines                             -> test 9 RED (Read aloud is the default line).
  - aria-label="Databricks" on a figures hero, or in the notes    -> test 10 RED.
  - apply_brand skips the general logo slot                       -> test 11 RED.
  (T13b review, see task-13b-review-report.md)
  - "databricks" in the general deck's <title> only, or alt="Databricks" on the look's logo -> test 10 RED.
  - the logo slot on every content topic too                       -> test 11 RED.
  - the compacted stage's padding rule dropped                     -> test 8 RED (max-points).
  - the compare compaction scoped back to one card                 -> test 8 (fewer) RED (the sides' sizes differ).
  (part 3, see task-13c-tests-report.md)
  - ``#FF3621`` back on the title topic's ``.brand-shapes i``        -> test 12 (a look) and 13 RED (the shapes).
  - the ground's headline colour rule dropped    -> test 12 (a look) and 13 RED (white, not the surface).
  - the light ``--on-ground`` rule dropped         -> test 12 (both) and 13 RED (the ground headlines).
  - an added rule recolours ``h1 .g``, a section ground or a content ``h1``, or sets ``h1`` in DM Sans -> test 12 RED.
  - ``.compare.two .change-card{display:none}`` or ``.compare.two``'s columns dropped -> test 14 RED.
  - each ``:empty`` rule, or the byline's ``:has(> b:empty)`` rule, dropped          -> test 14 RED for that part.
  - the ``html.htmlit-capture`` or the print ``.detail-open`` rule dropped          -> test 15 RED for that mode.
"""
from __future__ import annotations

import base64
import copy
import os
import re

import pytest

from src.services import htmlit_deck
from tests.unit.conftest_design_system import png_bytes
from tests.unit.test_htmlit_add_elements_browser import _hit_point
from tests.unit.test_htmlit_box_layout_browser import STORIES as BOX_STORIES
from tests.unit.test_htmlit_box_layout_browser import (
    _goto,
    _host,
    _posted,
    _round_trip,
    _settle,
    _where,
    context,  # noqa: F401  (fixture)
    frame_query,  # noqa: F401  (fixture)
    server,  # noqa: F401  (fixture)
)
from tests.unit.test_htmlit_builds_medium_browser import STORIES as MEDIUM_STORIES
from tests.unit.test_htmlit_builds_medium_browser import _host as _present_host
from tests.unit.test_htmlit_builds_medium_browser import _open_presenter
from tests.unit.test_htmlit_builds_medium_browser import (
    server as present_server,  # noqa: F401  (fixture)
)
from tests.unit.test_htmlit_general_features import (
    CUE,
    MEDIUM_TOPICS,
    features_story,
    topic_by_id,
    units_by_id,
)
from tests.unit.test_htmlit_hand_layout_browser import (
    _box,
    _click,
    _drag,
    _edit_off,
    _edit_on,
    _handle_point,
    _handles,
    _own_point,
)
from tests.unit.test_htmlit_selection_bar_browser import HAND_EDIT, _copy_sel, _hand, _wait_type
from tests.unit.test_htmlit_type_all_text_browser import (
    LINK,
    TEXT_EDIT,
    _caret_at_start,
    _edit_msg,
    _link_cmd,
    _open_typing,
    _path_selector,
)

CDP = os.environ.get("SHARED_BROWSER_CDP")
pytestmark = [
    pytest.mark.network,
    pytest.mark.skipif(not CDP, reason="attach-only: runs only on the shared browser (SHARED_BROWSER_CDP)"),
]

STORY = features_story()
# The story as Tellr stores it after with_builds (test 1 checks with_builds still gives this pick).
MEDIUM = copy.deepcopy(STORY)
MEDIUM.setdefault("deck", {})["builds"] = {"level": "medium", "topics": list(MEDIUM_TOPICS)}
IDS = [t["id"] for t in STORY["topics"]]
CONTENT_KINDS = ("points", "compare", "figures", "close")
TYPED = "MK "
NEW_HREF = "https://example.com/mk-new-guide"


def _sec(tid: str) -> str:
    return f'section[data-slide-id="{tid}"]'


def _put(session: str, story: dict) -> str:
    """Store *story* under *session* for both servers: both patch ``htmlit_deck.load``, and the later patch answers."""
    BOX_STORIES[session] = story
    MEDIUM_STORIES[session] = story
    return session


@pytest.fixture(scope="module")
def browser():
    """The shared headless browser, attached over CDP. Never launched and never closed here."""
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        yield p.chromium.connect_over_cdp(CDP)


# --- the story, read independently of the deck ------------------------------------------------------------------------


def _sentence(text: str) -> str:
    t = text.strip()
    return t if not t or t[-1] in ".!?" else t + "."


def _item_count(t: dict) -> int:
    """How many items a content topic shows: its points, its figures, or a compare's two sides plus its change."""
    if t["kind"] == "compare":
        return 2 + (1 if (t.get("change") or "").strip() else 0)
    return len(t["figures"] if t["kind"] == "figures" else t["points"])


def _build_ids(t: dict) -> list:
    """The ``data-build-id`` of each item of a content topic, in item order (the kind table's Steps column)."""
    if t["kind"] == "compare":
        return ["current"] + (["change"] if (t.get("change") or "").strip() else []) + ["future"]
    prefix = {"points": "point", "figures": "figure", "close": "close"}[t["kind"]]
    return [f"{prefix}-{n}" for n in range(1, _item_count(t) + 1)]


_ITEMS = {
    "points": " .stage > .hero > .icard.points > *",
    "compare": " .stage > .compare > article",
    "figures": " .stage > .hero > .node",
    "close": " .stage > .hero > .node",
}

# True when an element is drawn for the eye: it has a box, is not visibility-hidden, and neither it nor an ancestor is
# faded out.
_SHOWN_JS = ("function shown(el){ if(!el || !el.getClientRects().length) return false;"
             " if(getComputedStyle(el).visibility === 'hidden') return false;"
             " for(var e = el; e; e = e.parentElement){ if(parseFloat(getComputedStyle(e).opacity) < 0.05) return false; }"
             " return true; }")


def _shown_items(deck, tid: str) -> int:
    kind = topic_by_id(STORY, tid)["kind"]
    return deck.evaluate("(s) => { " + _SHOWN_JS + " return Array.prototype.filter.call("
                         "document.querySelectorAll(s), shown).length; }", _sec(tid) + _ITEMS[kind])


def _shown_steps(deck, tid: str) -> dict:
    """Each build step of the topic (by ``data-build-id``): shown or not, by the engine's class AND by the eye."""
    return deck.evaluate(
        "(s) => { " + _SHOWN_JS + " var out = {}; document.querySelectorAll(s + ' .step[data-b]').forEach(function (el) {"
        " out[el.dataset.buildId] = [!el.classList.contains('is-hidden'), shown(el)]; }); return out; }", _sec(tid))


def _active(deck) -> str:
    return deck.evaluate("() => { var s = document.querySelectorAll('section.slide.active');"
                         " return s.length === 1 ? s[0].dataset.slideId : 'active: ' + s.length; }")


def _at(deck) -> tuple:
    s = deck.evaluate("HTMLIT_DECK.getState()")
    return (s["slideId"], "settled" if s["settled"] else s["build"])


# --- test 1: builds ---------------------------------------------------------------------------------------------------


def _expected_walk(level: str) -> list:
    out = []
    for t in STORY["topics"]:
        tid = t["id"]
        if t["kind"] in CONTENT_KINDS and (level == "on" or (level == "medium" and tid in MEDIUM_TOPICS)):
            out += [(tid, b) for b in range(_item_count(t))]
        out.append((tid, "settled"))
    return out


def _revealed(t: dict, level: str, build: int) -> set:
    """The build ids shown at *build*: each item is its own build, at On and for a Medium pick alike (decision 10: a
    general Medium pick keeps every build, no merge)."""
    ids = _build_ids(t)
    return set(ids[:build + 1])


@pytest.mark.parametrize("level", ["medium", "on", "off"])
def test_1_right_steps_the_picked_topics_builds_and_shows_every_other_topic_whole(level, present_server, context):
    assert htmlit_deck.with_builds(copy.deepcopy(STORY))[0]["deck"]["builds"] == MEDIUM["deck"]["builds"], \
        "with_builds picks every diagram topic (decision 10)"
    story = MEDIUM if level == "medium" else htmlit_deck.with_builds_level(MEDIUM, level)
    session = _put(f"t13a-builds-{level}", story)
    page, deck = _present_host(present_server, context, f"?session={session}&builds=on")
    assert deck.evaluate("document.body.getAttribute('data-builds-level')") == level
    page.wait_for_function("() => window.__state.builds === true")
    deck.evaluate("() => window.focus()")
    walk = [_at(deck)]
    for _ in range(60):
        where = walk[-1]
        tid, build = where
        _settle(deck)
        assert _active(deck) == tid, f"the active .slide is the deck's topic at {where}"
        t = topic_by_id(STORY, tid)
        if build != "settled":
            want = _revealed(t, level, build)
            steps = _shown_steps(deck, tid)
            assert {b for b, (on, _) in steps.items() if on} == want, (where, steps)
            assert {b for b, (_, eye) in steps.items() if eye} == want, f"what the eye sees at {where}: {steps}"
        elif t["kind"] in CONTENT_KINDS:
            assert _shown_items(deck, tid) == _item_count(t), f"{tid} settled shows exactly its items"
            if level != "on" and tid not in MEDIUM_TOPICS:
                assert _shown_steps(deck, tid) == {}, f"{tid} is whole at {level}: no build step"
        if where == (IDS[-1], "settled"):
            break
        page.keyboard.press("ArrowRight")
        deck.wait_for_function(
            "(b) => { var s = HTMLIT_DECK.getState(); var w = s.settled ? 'settled' : s.build;"
            " return s.slideId !== b[0] || w !== b[1]; }", arg=list(where))
        walk.append(_at(deck))
    assert walk == _expected_walk(level)
    if level == "off":
        assert deck.evaluate("document.querySelectorAll('.step[data-b]').length") == 0
    if level == "medium":
        presenter = _open_presenter(page, context)
        btn = presenter.evaluate("() => { var b = document.getElementById('buildsBtn'); return b ? {hidden: b.hidden,"
                                 " shown: b.getClientRects().length > 0, text: b.textContent,"
                                 " pressed: b.getAttribute('aria-pressed')} : null; }")
        assert btn == {"hidden": False, "shown": True, "text": "Builds on", "pressed": "true"}, btn


# --- test 2: Edit and typing ------------------------------------------------------------------------------------------


_RUNS_JS = ("(s) => { var el = document.querySelector(s), out = [], cur = null;"
            " el.childNodes.forEach(function (n) { if (n.nodeType === 3) { if (cur === null) { cur = ''; out.push(null); }"
            " cur += n.data; out[out.length - 1] = cur; } else cur = null; });"
            " return out.map(function (r) { return r.replace(/\\s+/g, ' ').trim(); }).filter(Boolean); }")


def _unit_text(deck, eid: str) -> str:
    """The words a typeable unit shows: a leaf's collapsed text, or the k-th run of words beside its parent's elements."""
    base, _, k = eid.partition("~")
    selector = _path_selector(base)
    if not k:
        return deck.evaluate("(s) => document.querySelector(s).textContent.replace(/\\s+/g, ' ').trim()", selector)
    runs = deck.evaluate(_RUNS_JS, selector)
    return runs[int(k)] if int(k) < len(runs) else f"no run {k}: {runs}"


def _type_unit(page, deck, eid: str, own: str) -> None:
    base = eid.partition("~")[0]
    needle = own.split()[0]
    offs = len(_posted(page, "htmlit:typing"))
    _open_typing(page, deck, _path_selector(base), needle)
    assert _caret_at_start(deck, _path_selector(base), needle), f"{eid}: the words are inside the element being typed"
    page.keyboard.type(TYPED)
    page.keyboard.press("Enter")
    page.wait_for_function("(n) => window.__log.filter(function (m) { return m.type === 'htmlit:typing'; }).length >= n",
                           arg=offs + 2)
    _round_trip(page)


def _open_edit(server, context, session: str, tid: str):
    page, deck = _host(server, context, f"?session={session}")
    states = _posted(page, "htmlit:host-state")
    assert states and states[-1]["builds"] is False, "builds are off before any typing or layout (DIGEST F2)"
    _goto(page, deck, tid)
    _settle(deck)
    _edit_on(page, deck)
    deck.evaluate("() => window.focus()")
    return page, deck


_UNITS = units_by_id(htmlit_deck.render(MEDIUM, "deck.html"))


@pytest.mark.parametrize("tid", IDS)
def test_2_with_edit_on_and_builds_off_every_typeable_unit_of_every_kind_takes_typed_words(tid, server, context):
    units = [u for u in _UNITS.values() if u.id.startswith(tid + "/")]
    assert units, f"fixture drift: {tid} has no typeable unit"
    session = _put(f"t13a-type-{tid}", copy.deepcopy(MEDIUM))
    page, deck = _open_edit(server, context, session, tid)
    at = _where(deck)
    if tid == "agenda":
        cards = deck.evaluate("(s) => document.querySelectorAll(s + ' .icard.points > button.iact').length", _sec(tid))
        assert cards == 3, "fixture drift: three agenda cards"
        for n in range(1, cards + 1):
            card = f"{_sec(tid)} .icard.points > button.iact:nth-child({n})"
            _click(page, _own_point(page, deck, card))
            _round_trip(page)
            assert _where(deck) == at and _active(deck) == tid, f"a click on agenda card {n} with Edit on stays put"
    for unit in units:
        assert _unit_text(deck, unit.id) == unit.text, f"fixture drift: {unit}"
        _type_unit(page, deck, unit.id, unit.text)
        assert _posted(page, TEXT_EDIT)[-1] == _edit_msg(unit.id, unit.text, unit.text, TYPED + unit.text), unit
        assert _unit_text(deck, unit.id) == TYPED + unit.text, f"{unit.id} shows the typed words"
        assert _where(deck) == at and _active(deck) == tid, f"typing in {unit.id} never moved the deck"
    assert [m["id"] for m in _posted(page, TEXT_EDIT)] == [u.id for u in units], "one text edit per unit, in order"
    links = [u for u in units if u.holder == "a"]
    for unit in links:
        selector = _path_selector(unit.id)
        own = deck.evaluate("(s) => document.querySelector(s).getAttribute('href')", selector)
        _open_typing(page, deck, selector, TYPED.strip())
        page.keyboard.press("Escape")
        _round_trip(page)
        assert _posted(page, LINK)[-1] == {"type": LINK, "version": 1, "href": own}, "a click on its words points it"
        _link_cmd(page, NEW_HREF)
        assert _posted(page, TEXT_EDIT)[-1] == _edit_msg(unit.id + "@href", own, own, NEW_HREF)
        attrs = deck.evaluate("(s) => { var a = document.querySelector(s); return [a.getAttribute('href'),"
                              " a.getAttribute('target'), a.getAttribute('rel')]; }", selector)
        assert attrs == [NEW_HREF, "_blank", "noopener"], attrs
    assert (len(links) == 1) == (tid == "inputs"), "fixture drift: the one link sits on inputs"


# --- test 3: hand layout ----------------------------------------------------------------------------------------------


CARDS = {   # one card per content kind
    "points": ("reasons", _sec("reasons") + " .stage > .hero > .icard.points"),
    "compare": ("options", _sec("options") + " .stage > .compare > article:nth-child(1)"),
    "figures": ("inputs", _sec("inputs") + " .stage > .hero > .node:nth-child(1)"),
    "close": ("first-step", _sec("first-step") + " .stage > .hero > .node:nth-child(1)"),
}
ADD_TOPIC = "inputs"
MOVE, GROW = (40, 24), (30, 18)


def _saved(story: dict, posts: list) -> dict:
    """*story* with every hand post applied in order, as Tellr's frame saves them (save_layout, save_layouts,
    save_hand_edits)."""
    out = copy.deepcopy(story)
    for m in posts:
        if m["type"] == "htmlit:layout-edit":
            out = htmlit_deck.with_layout(out, m["id"], m["styles"])
        elif m["type"] == "htmlit:layout-edits":
            out = htmlit_deck._with_layouts(out, [{"id": i["id"], "styles": i["styles"]} for i in m["items"]])
        elif m["type"] == HAND_EDIT:
            out = htmlit_deck._with_hand_edits(
                out, [{"id": i["id"], "styles": i["styles"]} for i in m["layout"]],
                [{"id": i["id"], "entry": i["entry"]} for i in m["added"]],
                [{"id": i["id"], "entry": i["entry"]} for i in m["deleted"]])
    return out


def _rects(page, deck, session_changes: dict) -> dict:
    out = {}
    for tid, selectors in session_changes.items():
        _goto(page, deck, tid)
        _settle(deck)
        for s in selectors:
            out[s] = _box(deck, s)
    return out


def _near(a: dict, b: dict, tol: float = 1.0) -> bool:
    return all(abs(a[k] - b[k]) <= tol for k in ("left", "top", "w", "h"))


def test_3_moved_resized_and_added_boxes_on_general_topics_are_kept_after_a_reload(server, context):
    session = _put("t13a-layout", copy.deepcopy(MEDIUM))
    page, deck = _open_edit(server, context, session, CARDS["points"][0])
    where = {}
    for tid, sel in CARDS.values():
        where.setdefault(tid, []).append(sel)
    _edit_off(page, deck)
    built = _rects(page, deck, where)
    for kind, (tid, sel) in CARDS.items():
        _goto(page, deck, tid)
        _settle(deck)
        _edit_on(page, deck)
        _click(page, _own_point(page, deck, sel))
        assert _handles(deck), f"the {kind} card is selected and armed"
        before = len(_posted(page, "htmlit:layout-edit"))
        _drag(page, _own_point(page, deck, sel), MOVE, keys=("Alt",))
        _wait_type(page, "htmlit:layout-edit", before + 1)
        _drag(page, _handle_point(page, deck, "se"), GROW, keys=("Alt",))
        _wait_type(page, "htmlit:layout-edit", before + 2)
    _goto(page, deck, ADD_TOPIC)
    _settle(deck)
    hands = len(_posted(page, HAND_EDIT))
    _hand(page, "add-text")
    _wait_type(page, HAND_EDIT, hands + 1)
    _hand(page, "add-box")
    _wait_type(page, HAND_EDIT, hands + 2)
    _round_trip(page)
    added = [i["id"] for m in _posted(page, HAND_EDIT) for i in m["added"]]
    assert added == [f"{ADD_TOPIC}/h1", f"{ADD_TOPIC}/h2"], added
    where[ADD_TOPIC] += [_copy_sel(a) for a in added]
    posts = page.evaluate("window.__log.filter(function (m) { return m.type === 'htmlit:layout-edit'"
                          " || m.type === 'htmlit:layout-edits' || m.type === 'htmlit:hand-edit'; })")
    _edit_off(page, deck)
    left = _rects(page, deck, where)
    # The se handle was dragged GROW screen px right and down: a resized card is wider and taller than built (a move
    # alone, or a size a rule caps, is not a resize).
    stuck = {kind: (built[sel], left[sel]) for kind, (_tid, sel) in CARDS.items()
             if not (abs(left[sel]["left"] - built[sel]["left"]) > 20 and left[sel]["w"] - built[sel]["w"] > 15
                     and left[sel]["h"] - built[sel]["h"] > 8)}
    assert not stuck, f"each card moved, grew wider and grew taller (built, as left): {stuck}"
    page.close()

    saved = _saved(MEDIUM, posts)
    assert len(saved["deck"]["layout"]) == len(CARDS) + 2, saved["deck"]["layout"]   # four cards and two adds
    assert sorted(saved["deck"]["added"]) == added, saved["deck"].get("added")
    page2, deck2 = _host(server, context, f"?session={_put('t13a-layout-saved', saved)}")
    kept = _rects(page2, deck2, where)
    for sel, rect in left.items():
        assert _near(kept[sel], rect), f"{sel} after the reload: {kept[sel]}, as left: {rect}"


# --- test 4: notes and the presenter ----------------------------------------------------------------------------------


def _agenda_script() -> list:
    """The agenda's whole-slide script, from the story: its headline, each item (text, then sub), then its own say."""
    t = topic_by_id(STORY, "agenda")
    items = [_sentence(p["text"]) + (" " + _sentence(p["sub"]) if p.get("sub") else "") for p in t["points"]]
    return [_sentence(t["title"])] + items + [t["say"].strip()]


def _paragraphs(presenter) -> list:
    text = presenter.evaluate("document.getElementById('say').textContent")
    return [" ".join(p.split()) for p in re.split(r"\n\s*\n", text) if p.strip()]


def _presenter_at(page, presenter, tid: str, build: str) -> None:
    page.evaluate("(id) => window.__cmd({cmd: 'goto', id: id})", tid)
    title = topic_by_id(STORY, tid)["title"]
    presenter.wait_for_function("([t, b]) => document.getElementById('now').textContent === t"
                                " && document.getElementById('build').textContent === b", arg=[title, build])


def test_4_the_presenter_reads_the_headline_each_item_then_the_own_say_and_shows_the_do_cue(present_server, context):
    script = _agenda_script()
    assert len(script) == 5 and script[-1] == "That is the plan for the hour.", f"fixture drift: {script}"
    assert "agenda" not in MEDIUM_TOPICS, "fixture drift: the agenda is whole at Medium"
    session = _put("t13a-presenter", copy.deepcopy(MEDIUM))
    page, deck = _present_host(present_server, context, f"?session={session}")
    presenter = _open_presenter(page, context)                       # Present turns builds on
    _presenter_at(page, presenter, "agenda", "settled")
    assert _paragraphs(presenter) == script, "builds on: the headline, each item, then the own say last"
    assert presenter.evaluate("document.getElementById('cue').hidden") is True, "the agenda has no cue"
    assert "Name the parts in one breath." in presenter.evaluate("document.getElementById('notes').textContent")

    _presenter_at(page, presenter, "inputs", "settled")
    cue = presenter.evaluate("() => { var c = document.getElementById('cue'); return {hidden: c.hidden,"
                             " shown: c.getClientRects().length > 0, text: c.textContent, b: c.querySelector('b') ?"
                             " c.querySelector('b').textContent : null}; }")
    assert cue == {"hidden": False, "shown": True, "text": "Do" + CUE, "b": "Do"}, cue
    assert CUE not in presenter.evaluate("document.getElementById('say').textContent"), "the cue is never read aloud"

    presenter.click("#buildsBtn")                                   # builds off, from the presenter
    page.wait_for_function("() => window.__state.builds === false")
    _presenter_at(page, presenter, "agenda", "whole slide")
    assert _paragraphs(presenter) == script, "builds off: the same whole-slide script"


# --- test 5: agenda jumps ---------------------------------------------------------------------------------------------


def test_5_with_edit_off_each_agenda_card_jumps_to_its_topic(server, context):
    targets = [p["goto"] for p in topic_by_id(STORY, "agenda")["points"]]
    assert targets == ["why", "paths", "first-step"], "fixture drift: the agenda's targets"
    session = _put("t13a-agenda", copy.deepcopy(MEDIUM))
    page, deck = _host(server, context, f"?session={session}")
    for n, target in enumerate(targets, 1):
        _goto(page, deck, "agenda")
        _settle(deck)
        card = f"{_sec('agenda')} .icard.points > button.iact:nth-child({n})"
        shown = deck.evaluate("(s) => document.querySelector(s + ' .in').textContent", card)
        _click(page, _hit_point(page, deck, card))
        deck.wait_for_function("(t) => { var s = document.querySelector('section.slide.active');"
                               " return !!s && s.dataset.slideId === t; }", arg=target)
        assert _active(deck) == target
        index = deck.evaluate("() => Array.prototype.indexOf.call(document.querySelectorAll('section.slide'),"
                              " document.querySelector('section.slide.active'))")
        assert str(index + 1) == shown, f"card {n} shows the position of the topic it jumps to"
    assert _posted(page, "htmlit:typing") == [], "with Edit off a click never types"


# --- test 6: reveal-detail --------------------------------------------------------------------------------------------


def _details() -> list:
    """(topic, trigger selector, the detail's text) for each item of the story with a ``detail``."""
    out = []
    for t in STORY["topics"]:
        tid = t["id"]
        for n, p in enumerate(t.get("points") or [], 1):
            if isinstance(p, dict) and p.get("detail"):
                out.append((tid, f"{_sec(tid)} .icard.points > :nth-child({n})", p["detail"]))
        for n, f in enumerate(t.get("figures") or [], 1):
            if f.get("detail"):
                out.append((tid, f"{_sec(tid)} .stage > .hero > .node:nth-child({n})", f["detail"]))
        for k, side in (("left", 1), ("right", 3)):
            s = t.get(k) if isinstance(t.get(k), dict) else {}
            if s.get("detail"):
                out.append((tid, f"{_sec(tid)} .stage > .compare > article:nth-child({side}) .detail-open", s["detail"]))
    return out


DETAILS = _details()


def _panel(deck, tid: str, text: str) -> dict:
    """The detail panel of the topic that holds *text*, found by its words (never by an id): is it open and shown."""
    return deck.evaluate(
        "([s, text]) => { " + _SHOWN_JS + " var ps = Array.prototype.filter.call(document.querySelectorAll(s +"
        " ' .detail-panel'), function (p) { return p.textContent.indexOf(text) >= 0; });"
        " if (ps.length !== 1) return {found: ps.length};"
        " return {found: 1, on: ps[0].classList.contains('on'), shown: shown(ps[0])}; }", [_sec(tid), text])


def _expanded(deck, selector: str) -> str:
    return deck.evaluate("(s) => document.querySelector(s).getAttribute('aria-expanded')", selector)


@pytest.mark.parametrize("tid, trigger, text", DETAILS, ids=[d[0] for d in DETAILS])
def test_6_on_the_settled_view_a_detail_trigger_opens_its_own_panel_and_closes_it(tid, trigger, text, server,
                                                                                  context):
    assert len(DETAILS) == 3, "fixture drift: three details (a point, a compare side, a figure)"
    session = _put(f"t13a-detail-{tid}", copy.deepcopy(MEDIUM))
    page, deck = _host(server, context, f"?session={session}")
    _goto(page, deck, tid)
    _settle(deck)
    assert _at(deck) == (tid, "settled")
    assert deck.evaluate("(s) => { var b = document.querySelector(s); return [b.localName, b.type]; }", trigger) == [
        "button", "button"], "every inspect trigger is a button"
    closed = {"found": 1, "on": False, "shown": False}
    opened = {"found": 1, "on": True, "shown": True}
    assert _panel(deck, tid, text) == closed, "the panel is not visible before the click"
    assert _expanded(deck, trigger) == "false"
    for close in ("trigger", "close button"):
        _click(page, _hit_point(page, deck, trigger))
        _settle(deck)
        assert _panel(deck, tid, text) == opened, "a click opens the trigger's own panel"
        assert _expanded(deck, trigger) == "true"
        assert _at(deck) == (tid, "settled"), "the click never moved the deck"
        if close == "trigger":
            _click(page, _hit_point(page, deck, trigger))
        else:
            panel = deck.evaluate(
                "([s, text]) => { var ps = Array.prototype.filter.call(document.querySelectorAll(s + ' .detail-panel'),"
                " function (p) { return p.textContent.indexOf(text) >= 0; }); return ps[0].getAttribute("
                "'data-detail-panel'); }", [_sec(tid), text])
            _click(page, _hit_point(page, deck, f'{_sec(tid)} [data-detail-panel="{panel}"] [data-close-detail]'))
        _settle(deck)
        assert _panel(deck, tid, text) == closed, f"the {close} closes it"
        assert _expanded(deck, trigger) == "false"
        assert _at(deck) == (tid, "settled")


# --- test 7: a Space on a focused control, with Edit off (review: the typed-space script must stay out of the way) ----


def _space_on(page, deck, selector: str) -> None:
    deck.evaluate("(s) => document.querySelector(s).focus()", selector)
    assert deck.evaluate("(s) => document.activeElement === document.querySelector(s)", selector), "it has the focus"
    page.keyboard.press(" ")
    _settle(deck)


def test_7_with_edit_off_a_space_on_a_focused_detail_trigger_or_agenda_card_still_presses_it(server, context):
    """The general deck's typed-space script (``GENERAL_SPACE_JS``) acts only while a button is being typed in: with
    Edit off a Space on a focused button still presses it, so a detail opens and closes and an agenda card jumps."""
    session = _put("t13a-space", copy.deepcopy(MEDIUM))
    page, deck = _host(server, context, f"?session={session}")
    for tid, trigger, text in DETAILS:
        _goto(page, deck, tid)
        _settle(deck)
        assert _panel(deck, tid, text)["on"] is False
        _space_on(page, deck, trigger)
        assert _panel(deck, tid, text) == {"found": 1, "on": True, "shown": True}, f"{tid}: a Space opens the panel"
        assert _expanded(deck, trigger) == "true" and _at(deck) == (tid, "settled")
        _space_on(page, deck, trigger)
        assert _panel(deck, tid, text)["on"] is False, f"{tid}: a second Space closes it"
        assert _expanded(deck, trigger) == "false" and _at(deck) == (tid, "settled")
    target = topic_by_id(STORY, "agenda")["points"][0]["goto"]
    _goto(page, deck, "agenda")
    _settle(deck)
    _space_on(page, deck, f"{_sec('agenda')} .icard.points > button.iact:nth-child(1)")
    deck.wait_for_function("(t) => { var s = document.querySelector('section.slide.active');"
                           " return !!s && s.dataset.slideId === t; }", arg=target)
    assert _posted(page, "htmlit:typing") == [], "with Edit off a Space never types"


# === part 2 (plan Task 13b): print, the canvas at the schema's limits, the single file, no Databricks, the logo =====


def _deck_page(server, context, session: str):
    """deck.html as Tellr's file route serves it (``branded`` included), opened as the top document."""
    page = context.new_page()
    page.goto(f"{server}/api/sessions/{session}/htmlit/deck.html", wait_until="domcontentloaded")
    page.wait_for_function("() => !!(window.HTMLIT_DECK && window.HTMLIT_DECK.getState)")
    return page


# --- test 7 (plan test 7): PDF ----------------------------------------------------------------------------------------

_PRINT_JS = (
    "(items) => { " + _SHOWN_JS + " var deck = document.getElementById('deck').getBoundingClientRect();"
    " return Array.prototype.map.call(document.querySelectorAll('section.slide'), function (s) {"
    " var r = s.getBoundingClientRect(), cs = getComputedStyle(s), sel = items[s.dataset.topicKind];"
    " return {id: s.dataset.slideId, kind: s.dataset.topicKind || null, shown: shown(s), display: cs.display,"
    " top: Math.round(r.top - deck.top), w: Math.round(r.width), h: Math.round(r.height),"
    " breakAfter: cs.breakAfter, items: sel ? Array.prototype.filter.call(s.querySelectorAll(sel), shown).length"
    " : null}; }); }")


def _pdf_pages(pdf: bytes) -> int:
    return len(re.findall(rb"/Type\s*/Page(?![a-zA-Z])", pdf))


def test_7_under_print_every_general_section_shows_whole_one_per_page(server, context):
    """Ruling 16: the shell's print CSS prints a general deck one section per page. Under print media every section
    is drawn (a box, not hidden, not faded), with every item of a content topic shown, at the 1360 by 765 page the
    print CSS sets, each starting where the one before it ends with a page break after it; and the PDF Chromium
    prints has exactly one page per topic."""
    session = _put("t13b-print", copy.deepcopy(MEDIUM))
    page = _deck_page(server, context, session)
    page.emulate_media(media="print")
    _settle(page)
    page_size = page.evaluate(
        "() => { for (const sheet of document.styleSheets) { let rules; try { rules = sheet.cssRules; } catch (e) {"
        " continue; } for (const r of rules) { if (r.media && /print/.test(r.media.mediaText)) { for (const q of"
        " r.cssRules) { if (q.type === CSSRule.PAGE_RULE) return q.style.getPropertyValue('size'); } } } }"
        " return null; }")
    assert page_size == "1360px 765px", f"the print CSS's page: {page_size!r}"
    sections = page.evaluate(_PRINT_JS, {k: v.strip() for k, v in _ITEMS.items()})
    assert [s["id"] for s in sections] == IDS, "one printed section per topic, in order"
    assert all(s["kind"] for s in sections), "every section of a general deck names its kind"
    for n, s in enumerate(sections):
        assert s["shown"] and s["display"] != "none", f"{s['id']} is drawn under print: {s}"
        assert (s["w"], s["h"]) == (1360, 765), f"{s['id']} is one 1360 by 765 page: {s}"
        assert s["top"] == n * 765, f"{s['id']} starts where the section before it ends: {s}"
        if n < len(sections) - 1:
            assert s["breakAfter"] == "page", f"a page break follows {s['id']}: {s}"
        if s["kind"] in CONTENT_KINDS:
            assert s["items"] == _item_count(topic_by_id(STORY, s["id"])), f"{s['id']} prints every item: {s}"
    pdf = page.pdf(prefer_css_page_size=True, print_background=True)
    assert _pdf_pages(pdf) == len(IDS), f"the printed PDF has {_pdf_pages(pdf)} pages for {len(IDS)} topics"


# --- test 8 (plan test 8): the PowerPoint canvas at every kind's schema maximum ---------------------------------------


# Real words, title case, heavy in the widest letters (W, M, m, w): wider than ordinary prose, as a story at its limits
# can be, yet text a writer could send. (All-capital "WWWWWWW" runs overflow far more: see task-13b-tests-report.md.)
WIDE_WORDS = "Women Move Markets With Momentum "


def _wide(n: int) -> str:
    """Exactly *n* characters of WIDE_WORDS: wide, wrapping text, never blank at either end."""
    s = (WIDE_WORDS * (n // len(WIDE_WORDS) + 2))[:n]
    return s[:-1] + "W" if s.endswith(" ") else s


def _limits() -> dict:
    """Every limit test 8 fills, read from ``GENERAL_SCHEMA`` (so a lowered limit is the limit tested)."""
    from src.services.htmlit_general import GENERAL_SCHEMA

    item = GENERAL_SCHEMA["properties"]["topics"]["items"]
    p = item["properties"]
    rules = {r["if"]["properties"]["kind"]["const"]: r["then"].get("properties", {}) for r in item["allOf"]}
    points, close = rules["points"]["points"], rules["close"]["points"]
    point = points["items"]["oneOf"][1]["properties"]
    side, figures = rules["compare"]["left"], rules["figures"]["figures"]
    assert rules["compare"]["right"] == side, "both compare sides share one shape"
    fig = figures["items"]["properties"]
    return {
        "eyebrow": p["eyebrow"]["maxLength"], "title": p["title"]["maxLength"], "accent": p["accent"]["maxLength"],
        "subtitle": p["subtitle"]["maxLength"], "change": p["change"]["maxLength"],
        "links": p["links"]["maxItems"], "link_label": p["links"]["items"]["properties"]["label"]["maxLength"],
        "points": points["maxItems"], "point_text": point["text"]["maxLength"], "point_sub": point["sub"]["maxLength"],
        "point_detail": point["detail"]["maxLength"],
        "side_label": side["properties"]["label"]["maxLength"], "side_title": side["properties"]["title"]["maxLength"],
        "side_detail": side["properties"]["detail"]["maxLength"],
        "side_points": side["properties"]["points"]["maxItems"],
        "side_point": side["properties"]["points"]["items"]["maxLength"],
        "figures": figures["maxItems"], "fig_label": fig["label"]["maxLength"], "fig_value": fig["value"]["maxLength"],
        "fig_note": fig["note"]["maxLength"], "fig_detail": fig["detail"]["maxLength"],
        "close": close["maxItems"], "close_point": close["items"]["maxLength"],
    }


MAX_IDS = ("max-title", "max-agenda", "max-section", "max-points", "max-compare", "max-figures", "max-close", "max-end")


def _max_story() -> dict:
    """One general story with every kind at its schema maximum: every list at its most items and every string at its
    longest, a points topic of detail items and an agenda of items that each have a ``goto`` and a ``sub``."""
    m = _limits()
    w = _wide

    def headline():   # a title at its longest whose accent, at its longest, is its last words
        return {"title": w(m["title"] - m["accent"] - 1) + " " + w(m["accent"]), "accent": w(m["accent"])}

    def content(tid, kind, **fields):
        links = [{"label": w(m["link_label"]), "url": f"https://example.com/guide-{n}"} for n in range(m["links"])]
        return {"kind": kind, "id": tid, "eyebrow": w(m["eyebrow"]), **headline(), "links": links, **fields}

    side = {"label": w(m["side_label"]), "title": w(m["side_title"]), "detail": w(m["side_detail"]),
            "points": [w(m["side_point"]) for _ in range(m["side_points"])]}
    targets = [t for t in MAX_IDS if t not in ("max-title", "max-agenda")]
    assert len(targets) >= m["points"], "an agenda item per target topic"
    return {"mode": "general", "title": w(m["title"]), "topics": [
        {"kind": "title", "id": "max-title", "eyebrow": w(m["eyebrow"]), **headline(), "subtitle": w(m["subtitle"])},
        content("max-agenda", "points", points=[
            {"text": w(m["point_text"]), "sub": w(m["point_sub"]), "goto": targets[n]} for n in range(m["points"])]),
        {"kind": "section", "id": "max-section", "eyebrow": w(m["eyebrow"]), "title": w(m["title"])},
        content("max-points", "points", points=[
            {"text": w(m["point_text"]), "sub": w(m["point_sub"]), "detail": w(m["point_detail"])}
            for _ in range(m["points"])]),
        content("max-compare", "compare", left=copy.deepcopy(side), right=copy.deepcopy(side), change=w(m["change"])),
        content("max-figures", "figures", figures=[
            {"label": w(m["fig_label"]), "value": w(m["fig_value"]), "note": w(m["fig_note"]),
             "detail": w(m["fig_detail"])} for _ in range(m["figures"])]),
        content("max-close", "close", points=[w(m["close_point"]) for _ in range(m["close"])]),
        {"kind": "end", "id": "max-end", "title": w(m["title"]), "subtitle": w(m["subtitle"])},
    ]}


MAX_STORY = _max_story()

# Each element whose box must hold its content: the section, its stage, and each item card of a content topic. A
# closed detail panel is never drawn (visibility hidden) and out of flow (absolute), yet its resting box sits 16 px
# low and would count as overflow; it is set display:none while measuring, which moves nothing else. Anything else
# is measured as laid out.
_OVERFLOW_JS = (
    "([s, items]) => { var sec = document.querySelector(s), deck = document.getElementById('deck'), out = {};"
    " var closed = Array.prototype.filter.call(sec.querySelectorAll('[data-detail-panel]'), function (p) {"
    " return !p.classList.contains('on'); });"
    " var bad = closed.filter(function (p) { var c = getComputedStyle(p);"
    " return c.visibility !== 'hidden' || c.position !== 'absolute'; });"
    " if (bad.length) return {error: 'a closed detail panel is drawn or in flow'};"
    " closed.forEach(function (p) { p.style.setProperty('display', 'none', 'important'); });"
    " function over(el, name) { if (!el || !el.getClientRects().length) return;"
    " var dh = el.scrollHeight - el.clientHeight, dw = el.scrollWidth - el.clientWidth;"
    " if (dh > 1 || dw > 1) out[name] = {down: dh, across: dw}; }"
    " over(sec, 'section'); over(sec.querySelector(':scope > .stage'), '.stage');"
    " if (items) sec.querySelectorAll(items).forEach(function (el, n) { over(el, 'item ' + (n + 1)); });"
    " closed.forEach(function (p) { p.style.removeProperty('display'); });"
    " return {deck: [deck.offsetWidth, deck.offsetHeight], kind: sec.dataset.topicKind, over: out}; }")


@pytest.mark.parametrize("view", ["live", "capture"])
@pytest.mark.parametrize("tid", MAX_IDS)
def test_8_every_kind_at_its_schema_maximum_fits_the_1360_by_765_canvas(tid, view, server, context):
    """Ruling 17: a topic of any kind at ``GENERAL_SCHEMA``'s limits (its most items, every string at its longest, a
    six-item agenda with ``goto`` and ``sub``) lays out on the 1360 by 765 canvas with nothing overflowing the section,
    its stage or any item card: on the live settled view, and in the kit's PowerPoint capture (``exportSlides``'s
    ``htmlit-capture`` class and canvas media), where the deck must also be exactly 1360 by 765."""
    m = _limits()
    check = htmlit_deck.check_story(copy.deepcopy(MAX_STORY))
    assert check.errors == [], f"the story is valid at the limits, not past them: {check.errors}"
    t = topic_by_id(MAX_STORY, tid)
    kind = t["kind"]
    if kind in CONTENT_KINDS:   # the story really is at the maximum
        assert len(t["title"]) == m["title"] and len(t["eyebrow"]) == m["eyebrow"] and len(t["links"]) == m["links"]
    if tid == "max-agenda":
        assert len(t["points"]) == m["points"] and all(p.get("goto") and p.get("sub") for p in t["points"])
    _assert_fits(server, context, MAX_STORY, tid, view, f"t13b-max-{tid}-{view}")


def _assert_fits(server, context, story: dict, tid: str, view: str, session: str):
    """Topic *tid* of *story*, settled in Tellr's 1360 by 765 frame (live, or in the PowerPoint capture), overflows
    neither its section, its stage nor any item card."""
    kind = topic_by_id(story, tid)["kind"]
    page, deck = _host(server, context, f"?session={_put(session, copy.deepcopy(story))}")
    if view == "capture":
        deck.evaluate("() => { document.documentElement.classList.add('htmlit-capture');"
                      " window.HTMLIT_EXPORT.canvasMedia(true); document.body.classList.remove('show-notes'); }")
    _goto(page, deck, tid)
    _settle(deck)
    assert _at(deck) == (tid, "settled")
    got = deck.evaluate(_OVERFLOW_JS, [_sec(tid), _ITEMS[kind].strip() if kind in _ITEMS else None])
    assert "error" not in got and got["kind"] == kind, got
    if view == "capture":
        assert got["deck"] == [1360, 765], f"exportSlides stops unless the deck is 1360 by 765: {got['deck']}"
    assert got["over"] == {}, f"{tid} ({kind}) at its limits overflows (CSS px past the box): {got['over']}"
    return deck


def _fewer(what: str, n: int):
    """MAX_STORY with *n* items (every string still at its longest) in one list: the agenda's or the points topic's
    items, both compare sides ("compare"), or the left side only with the right at its most ("compare-left")."""
    story = copy.deepcopy(MAX_STORY)
    t = {x["id"]: x for x in story["topics"]}
    if what in ("agenda", "points"):
        t[f"max-{what}"]["points"] = t[f"max-{what}"]["points"][:n]
        return story, f"max-{what}"
    for side in ("left", "right") if what == "compare" else ("left",):
        t["max-compare"][side]["points"] = t["max-compare"][side]["points"][:n]
    return story, "max-compare"


_FEWER = ([(w, n) for w in ("agenda", "points") for n in range(1, _limits()["points"])]
          + [(w, n) for w in ("compare", "compare-left") for n in range(1, _limits()["side_points"])])


@pytest.mark.parametrize("view", ["live", "capture"])
@pytest.mark.parametrize("what,n", _FEWER, ids=[f"{w}-{n}" for w, n in _FEWER])
def test_8_every_item_count_under_the_maximum_fits_too(what, n, view, server, context):
    """(T13b review) The general CSS compacts a card by how many items it holds, so the limits alone do not prove a
    fit: an agenda or a points topic of every shorter length, and a compare with fewer points on both sides or on one,
    every string still at its longest, also fits the 1360 by 765 canvas, live and in the capture."""
    story, tid = _fewer(what, n)
    assert htmlit_deck.check_story(copy.deepcopy(story)).errors == []
    deck = _assert_fits(server, context, story, tid, view, f"t13b-fewer-{what}-{n}-{view}")
    if what.startswith("compare"):   # both sides compact together, so their type matches
        sizes = deck.evaluate("(s) => Array.prototype.map.call(document.querySelectorAll(s + ' .compare-card'),"
                              " function (c) { return ['h2', 'p'].map(function (t) {"
                              " return getComputedStyle(c.querySelector(t)).fontSize; }); })", _sec(tid))
        assert len(sizes) == 2 and sizes[0] == sizes[1], f"the two sides' heading and point sizes: {sizes}"


# --- test 9 (plan test 9): Save as HTML ------------------------------------------------------------------------------

SAVED_LINES = {
    "opening/settled": "MK-GENERAL-TITLE: a person's own welcome line, read from the downloaded file.",
    # options (compare) builds at Medium; reasons (points) is whole there (decision 10).
    "options/0": "MK-GENERAL-STEP: a person's own line for the first build of the options.",
    "inputs/whole": "MK-GENERAL-WHOLE: a person's own line for the whole figures topic.",
}


def test_9_the_single_file_opens_from_file_steps_through_every_topic_and_reads_the_saved_lines(tmp_path, context):
    """The downloaded single file of a general deck, alone in its folder, opens from ``file://``; the Right key walks
    it through every topic in order, each one laid out; and its own presenter reads a person's saved lines (a settled
    line, a build's line, a whole topic's line) where the deck's default lines were."""
    from tests.unit.test_htmlit_browser import _click_in_toolbar, _wait_active, _wait_linked

    story = copy.deepcopy(MEDIUM)
    story["deck"]["lines"] = dict(SAVED_LINES)
    htmlit_deck.clear_build_cache()
    try:
        body = htmlit_deck.render(story, htmlit_deck.SINGLE_FILE_NAME)
        plain = htmlit_deck.render(MEDIUM, "deck.html")
    finally:
        htmlit_deck.clear_build_cache()
    assert not any(line in plain for line in SAVED_LINES.values()), "the lines are the person's, not the deck's"
    assert '<script id="htmlit-general-space">' in body, "the single file keeps the general deck's typed-space script"
    folder = tmp_path / "download"
    folder.mkdir()
    path = folder / "Team move.html"
    path.write_text(body, encoding="utf-8")
    assert [p.name for p in folder.iterdir()] == ["Team move.html"], "the file must be alone"
    url = path.resolve().as_uri()
    failed: list = []
    context.on("requestfailed", lambda r: failed.append((r.url, r.failure or "")))

    page = context.new_page()
    page.goto(url)
    page.wait_for_function("() => !!(window.HTMLIT_DECK && window.HTMLIT_DECK.getState)")
    assert page.evaluate("document.querySelectorAll('section.slide[data-topic-kind]').length") == len(IDS)
    assert page.evaluate("!!document.querySelector('[data-notes-url]')") is False, "no link to a presenter file"
    _wait_active(page, IDS[0])
    page.evaluate("() => window.focus()")
    seen = [IDS[0]]
    for _ in range(60):
        box = page.locator("section.slide.active").bounding_box()
        assert box and box["width"] > 100 and box["height"] > 50, (seen[-1], box)
        if seen[-1] == IDS[-1] and page.evaluate("HTMLIT_DECK.getState().settled"):
            break
        before = page.evaluate("JSON.stringify(HTMLIT_DECK.getState())")
        page.keyboard.press("ArrowRight")
        page.wait_for_function("(b) => JSON.stringify(HTMLIT_DECK.getState()) !== b", arg=before)
        now = page.evaluate("HTMLIT_DECK.getState().slideId")
        if now != seen[-1]:
            seen.append(now)
    assert seen == IDS, "the Right key walks every topic, in order"

    page.evaluate("() => HTMLIT_DECK.setState({topic: 0, build: 'settled'})")
    _wait_active(page, IDS[0])
    with context.expect_page() as popup:
        _click_in_toolbar(page, "#btnPresent")
    presenter = popup.value
    presenter.wait_for_load_state("load")
    assert presenter.url.startswith(url + "#presenter&htmlit="), "the presenter is this same file"
    _wait_linked(presenter)
    say = "document.getElementById('say').textContent.replace(/\\s+/g, ' ').trim()"
    for line_id, line in SAVED_LINES.items():
        tid, part = line_id.split("/")
        build = "settled" if part in ("settled", "whole") else int(part)
        page.evaluate("([t, b]) => HTMLIT_DECK.setState({topic: t, build: b})", [IDS.index(tid), build])
        _wait_active(page, tid)
        try:
            presenter.wait_for_function(f"(t) => {say} === t", arg=line, timeout=5000)
        except Exception:
            pass
        assert presenter.evaluate(say) == line, f"Read aloud at {line_id} is the person's saved line"
    missing = [(u, e) for u, e in failed if "ERR_FILE_NOT_FOUND" in e]
    assert not missing, missing


# --- tests 10 and 11 (plan tests 10 and 11): no Databricks, and the logo ---------------------------------------------

LOGO = "data:image/png;base64," + base64.b64encode(png_bytes(48, 24)).decode("ascii")
LOOK_NAME = "Acme Field Team"
DEFAULT_LOOK_ID = 7


def _brand():
    from src.services.htmlit_brand import Brand

    return Brand(design_system_id=DEFAULT_LOOK_ID, name=LOOK_NAME, light={"--accent": "#0B6E4F"}, accent_dark=None,
                 font_family=None, font_faces=(), logo_data_url=LOGO)


class _NoDb:
    """Stands in for the session ``branded`` opens: every read it makes is patched, so any other use fails."""

    def __getattr__(self, name):
        raise AssertionError(f"an unpatched database read: {name}")


@pytest.fixture
def non_databricks_install(monkeypatch):
    """Tellr on an install not marked ``databricks_install``: ``branded`` runs its own path (the org default look),
    with the default look this test sets (``look.brand``, None for no default). No model may be called."""
    import contextlib

    from src.services import agent_runtime, gateway_clients, htmlit_brand, workspace_settings

    look = type("Look", (), {"brand": None})()
    calls: list = []

    @contextlib.contextmanager
    def session():
        yield _NoDb()

    monkeypatch.setattr("src.core.database.get_db_session", session)
    monkeypatch.setattr(workspace_settings, "databricks_install_db", lambda _db: False)
    monkeypatch.setattr(htmlit_deck, "_default_look_id", lambda _db: DEFAULT_LOOK_ID if look.brand else None)
    monkeypatch.setattr(htmlit_brand, "brand_from_design_system",
                        lambda _db, ds_id: look.brand if ds_id == DEFAULT_LOOK_ID else None)
    def trap(name):
        def called(*_a, **_k):
            calls.append(name)
            raise AssertionError(f"a model call: {name}")
        return called

    for name in ("gateway_chat_model", "gateway_openai_client"):
        monkeypatch.setattr(gateway_clients, name, trap(name))
    monkeypatch.setattr(agent_runtime, "get_agent_runtime", trap("get_agent_runtime"))
    yield look
    assert calls == [], f"no model call: {calls}"


# Every string a reader or a screen reader meets: the visible text of the page, the document's title, and the
# aria-label, alt and title of every element (inside the general sections and outside them).
_NAMES_JS = (
    "() => { var out = {text: document.body.innerText, title: document.title, attrs: []};"
    " document.querySelectorAll('[aria-label], [alt], [title]').forEach(function (el) {"
    " ['aria-label', 'alt', 'title'].forEach(function (a) { var v = el.getAttribute(a);"
    " if (v !== null) out.attrs.push({where: (el.closest('section[data-slide-id]') || {dataset: {}}).dataset.slideId"
    " || el.localName, attr: a, value: v, general: !!el.closest('section[data-topic-kind]')}); }); });"
    " return out; }")


def _databricks_in(names: dict) -> list:
    found = []
    if re.search("databricks", names["text"], re.I):
        found.append(("text", [ln for ln in names["text"].splitlines() if re.search("databricks", ln, re.I)]))
    if re.search("databricks", names["title"], re.I):
        found.append(("document.title", names["title"]))
    found += [("attr", a) for a in names["attrs"] if re.search("databricks", a["value"], re.I)]
    return found


@pytest.mark.parametrize("look", ["no look", "a default look"])
def test_10_no_databricks_in_the_text_the_names_or_the_powerpoint_input(look, non_databricks_install, server, context,
                                                                     tmp_path):
    """The general deck as Tellr serves it on a non-Databricks install (its file route, through ``branded``) has no
    "Databricks" (any case) in any topic's visible text, in any aria-label, alt or title, or in the document's title.
    Nor does the exact input the PowerPoint is built from (``export_documents``): each topic's notes, and each
    document's visible text and names, in the browser."""
    non_databricks_install.brand = _brand() if look == "a default look" else None
    session = _put(f"t13b-names-{look.replace(' ', '-')}", copy.deepcopy(MEDIUM))
    page, deck = _host(server, context, f"?session={session}")
    assert deck.evaluate("!!document.getElementById('tellr-brand')") is (look == "a default look"), \
        "the non-Databricks install path ran (the default look is worn only when it is set)"
    assert deck.evaluate("document.querySelectorAll('section[data-topic-kind]').length") == len(IDS)
    names = deck.evaluate(_NAMES_JS)
    assert sum(1 for a in names["attrs"] if a["general"]) > len(IDS), "fixture drift: the sections carry names"
    found = {"names": _databricks_in({**names, "text": ""})}
    for tid in IDS:
        _goto(page, deck, tid)
        _settle(deck)
        assert _active(deck) == tid
        text = deck.evaluate("document.body.innerText")
        found[tid] = _databricks_in({"text": text, "title": "", "attrs": []})
    assert all(not v for v in found.values()), f"'Databricks' in the served deck: {found}"

    documents = htmlit_deck.export_documents(copy.deepcopy(MEDIUM))
    assert len(documents) == len(IDS)
    bad = {}
    for n, (tid, doc) in enumerate(zip(IDS, documents)):
        if re.search("databricks", doc["notes"], re.I):
            bad[f"{tid} notes"] = doc["notes"]
        path = tmp_path / f"export-{n}.html"
        path.write_text(doc["html"], encoding="utf-8")
        p = context.new_page()
        p.goto(path.resolve().as_uri(), wait_until="domcontentloaded")
        p.wait_for_function("(id) => { var s = document.querySelector('section.slide.active');"
                            " return !!s && s.dataset.slideId === id; }", arg=tid)
        hits = _databricks_in(p.evaluate(_NAMES_JS))
        if hits:
            bad[f"{tid} document"] = hits
        p.close()
    assert bad == {}, f"'Databricks' in the PowerPoint input: {bad}"


def test_11_a_look_s_logo_shows_on_the_title_and_end_topics_only(non_databricks_install, server, context):
    """With a look that has a logo (a ``Brand`` worn through ``branded`` and ``apply_brand``, as Tellr's file route
    serves the deck), the title and end topics each show one ``img.lockup`` that loads and is drawn larger than 0 by
    0; no other topic has one."""
    non_databricks_install.brand = _brand()
    ends = [t["id"] for t in STORY["topics"] if t["kind"] in ("title", "end")]
    assert ends == ["opening", "thanks"], f"fixture drift: {ends}"
    session = _put("t13b-logo", copy.deepcopy(MEDIUM))
    page, deck = _host(server, context, f"?session={session}")
    seen = {}
    for tid in IDS:
        _goto(page, deck, tid)
        _settle(deck)
        seen[tid] = deck.evaluate(
            "(s) => { " + _SHOWN_JS + " return Array.prototype.map.call(document.querySelectorAll(s + ' img.lockup'),"
            " function (img) { var r = img.getBoundingClientRect(); return {complete: img.complete,"
            " natural: img.naturalWidth > 0, w: r.width > 0, h: r.height > 0, shown: shown(img), alt: img.alt}; }); }",
            _sec(tid))
    logo = {"complete": True, "natural": True, "w": True, "h": True, "shown": True, "alt": LOOK_NAME}
    assert seen == {tid: ([logo] if tid in ends else []) for tid in IDS}, seen
    assert deck.evaluate("document.querySelectorAll('img.lockup').length") == len(ends), "no logo outside a section"


# === part 3 (plan Task 13c): a look's colours and fonts on every part, the default look, empty parts, export chrome ==

# The house tokens (the shell's light :root, SHELL:39-46) and a look whose accent, ink, background, surface and font
# all differ from them and from each other.
HOUSE = {"accent": "#FF3621", "ink": "#1B3139", "bg": "#F9F7F4", "surface": "#FFFFFF", "family": "DM Sans"}
LOOK = {"accent": "#7A3EF0", "ink": "#2A1B47", "bg": "#F2EEE6", "surface": "#FFF8E1", "family": "Acme Grotesk"}
GROUND_KINDS = ("title", "section", "end")


def _look_brand():
    """A ``Brand`` as ``brand_from_design_system`` builds one: only kit variables ``_ROWS`` maps (the accent with its
    companions, the ink with its companions, the background and the surface), and a font family ``_FAMILY`` accepts
    that is not installed, so the computed ``font-family`` is the declared list and no font file is fetched."""
    from src.services.htmlit_brand import _FAMILY, Brand

    assert _FAMILY.fullmatch(LOOK["family"])
    a, ink = LOOK["accent"], LOOK["ink"]
    light = {"--accent": a, "--red": a, "--chart-1": a, "--logo-mark": a,
             "--ink": ink, "--navy": ink, "--logo-word": ink, "--bg": LOOK["bg"], "--paper": LOOK["surface"]}
    return Brand(design_system_id=DEFAULT_LOOK_ID, name=LOOK_NAME, light=light, accent_dark=None,
                 font_family=LOOK["family"], font_faces=(), logo_data_url=None)


def _rgb(hex_colour: str) -> str:
    """A ``#RRGGBB`` colour as the browser computes it (S5: both sides compared as computed values)."""
    h = hex_colour.lstrip("#")
    return "rgb({}, {}, {})".format(*(int(h[n:n + 2], 16) for n in (0, 2, 4)))


def _look_want(t: dict, v: dict) -> dict:
    """What topic *t* must compute under the values *v* (``LOOK`` or ``HOUSE``)."""
    kind = t["kind"]
    want = {"h1 font": v["family"]}
    if kind in GROUND_KINDS:
        # Decisions 1 and 2 (A8): the ground is the look's darkest passing brand colour, else html-it navy, never the
        # look's ink; the headline is on_ground, white on a dark ground. Neither HOUSE nor the hand-built
        # ``_look_brand()`` has a ground (correction 24), so both give navy with white.
        want.update({"ground": _rgb(v.get("ground", "#1B3139")), "h1": _rgb(v.get("on_ground", "#FFFFFF"))})
    else:
        want["h1"] = _rgb(v["ink"])
    if kind not in ("section", "end"):   # every title and content headline carries the accent span
        want["h1 .g"] = _rgb(v["accent"])
    if kind == "title":
        want["shapes"] = [_rgb(v["accent"])] * 3
    if kind == "section" or (t.get("eyebrow") or "").strip():   # a section's eyebrow is its own or "Part N"
        want["eyebrow font"] = v["family"]
    if kind == "figures":
        want["figure label font"] = v["family"]
    if kind == "compare":
        want["compare label font"] = v["family"]
    if kind == "points" and any(isinstance(p, dict) and p.get("goto") for p in t["points"]):
        want.update({"agenda number font": v["family"], "agenda number": _rgb(v["surface"]),
                     "agenda arrow font": v["family"]})
    return want


# Every value test 12 reads from one settled section: computed colours, and the first family of computed fonts.
_LOOK_JS = (
    "(s) => { var sec = document.querySelector(s), out = {};"
    " function cs(el) { return getComputedStyle(el); }"
    " function fam(el) { return cs(el).fontFamily.split(',')[0].trim().replace(/^[\"']|[\"']$/g, ''); }"
    " function one(sel) { return Array.prototype.find.call(sec.querySelectorAll(sel), function (el) {"
    " return el.textContent.trim() !== ''; }) || null; }"
    " var h1 = sec.querySelector('h1'), g = sec.querySelector('h1 .g'), n;"
    " out.ground = cs(sec).backgroundColor; out.h1 = cs(h1).color; out['h1 font'] = fam(h1);"
    " if (g) out['h1 .g'] = cs(g).color;"
    " out.shapes = Array.prototype.map.call(sec.querySelectorAll('.brand-shapes i'), function (i) {"
    " return cs(i).backgroundColor; });"
    " if ((n = one('.hd .eyebrow'))) out['eyebrow font'] = fam(n);"
    " if ((n = one('.node .k'))) out['figure label font'] = fam(n);"
    " if ((n = one('.compare-card .label'))) out['compare label font'] = fam(n);"
    " if ((n = one('.iact .in'))) { out['agenda number font'] = fam(n); out['agenda number'] = cs(n).color; }"
    " if ((n = sec.querySelector('.iact .ig'))) out['agenda arrow font'] = fam(n);"
    " return out; }")


def _look_misses(server, context, story: dict, session: str, v: dict) -> list:
    """Every check of test 12 that topic by topic does not hold on *story* as Tellr serves it, in the light theme
    and under ``html.no-shimmer``; empty when all hold."""
    page, deck = _host(server, context, f"?session={_put(session, story)}")
    assert deck.evaluate("!!document.getElementById('tellr-brand')") is (v is LOOK), "the look is worn, or not"
    deck.evaluate("() => { var h = document.documentElement; h.setAttribute('data-theme', 'warm');"
                  " h.classList.add('no-shimmer'); }")
    assert deck.evaluate("document.documentElement.getAttribute('data-theme')") != "dark"
    misses, kinds = [], set()
    for t in story["topics"]:
        tid = t["id"]
        _goto(page, deck, tid)
        _settle(deck)
        assert _active(deck) == tid
        got, want = deck.evaluate(_LOOK_JS, _sec(tid)), _look_want(t, v)
        kinds.add(t["kind"])
        misses += [f"{tid} ({t['kind']}) {k}: {got.get(k)!r}, want {w!r}" for k, w in want.items() if got.get(k) != w]
    assert kinds == {"title", "section", "points", "compare", "figures", "close", "end"}, f"fixture drift: {kinds}"
    return misses


@pytest.mark.parametrize("look", ["a look", "no look"])
def test_12_a_look_s_colours_and_font_reach_every_part_of_every_kind(look, non_databricks_install, server, context):
    """(B2, I1) With a look, in the light theme, on every general kind: ``h1 .g`` under ``html.no-shimmer`` is the
    look's accent; the title topic's ``.brand-shapes i`` are the accent; the title, section and end grounds are the
    look's ink and their ``h1`` its surface; a content ``h1`` is the ink; the computed ``font-family`` of ``h1``, an
    eyebrow, a figure label (``.node .k``), a compare label, an agenda number (``.iact .in``) and its arrow
    (``.iact .ig``) starts with the look's family; and the agenda number's colour is the surface. With no look the
    same checks give the house values."""
    story = copy.deepcopy(STORY)
    v = HOUSE
    if look == "a look":
        story, v = htmlit_deck.with_look(story, DEFAULT_LOOK_ID), LOOK
        non_databricks_install.brand = _look_brand()
    misses = _look_misses(server, context, story, f"t13c-look-{look.replace(' ', '-')}", v)
    assert misses == [], "the look does not reach every part:\n  " + "\n  ".join(misses)


def test_13_a_general_story_with_no_look_wears_the_org_default_look(non_databricks_install, server, context):
    """(R-look) On an install not marked ``databricks_install``, with the org's default design system set
    (``_default_look_id`` and ``brand_from_design_system`` patched, the session a dummy), ``branded`` dresses a
    general story that names no look in that look, and test 12's look checks hold on the deck it serves."""
    non_databricks_install.brand = _look_brand()
    story = copy.deepcopy(STORY)
    assert htmlit_deck.look_id(story) is None, "the story names no look"
    deck_html = htmlit_deck.render(story, "deck.html")
    worn = htmlit_deck.branded(story, deck_html)
    block = re.search(r'<style id="tellr-brand">.*?</style>', worn, re.S)
    assert block and LOOK["accent"] in block.group(0) and LOOK["family"] in block.group(0), "branded wears the look"
    assert htmlit_deck.look_id(story) is None, "the fallback never writes deck.look"
    misses = _look_misses(server, context, story, "t13c-default-look", LOOK)
    assert misses == [], "the default look does not reach every part:\n  " + "\n  ".join(misses)


# --- test 14: empty parts take no space -------------------------------------------------------------------------------

EMPTY_STORY = copy.deepcopy(STORY)
topic_by_id(EMPTY_STORY, "opening").pop("subtitle", None)

# part: (topic, the elements to measure inside its section, how each is empty). "empty" elements have no child node
# at all, as the kit emits an unset part; "typed empty" is emptied in the page first, as a person deleting every word
# would (the end topic's subtitle falls back to the neutral copy, so a story cannot leave it empty).
EMPTY_PARTS = {
    "change card": ("paths", ".compare.two > .change-card", "hidden"),
    "byline": ("opening", ".byline", "empty b"),
    "eyebrow": ("inputs", ".hd > .eyebrow", "empty"),
    "item sub (.qs)": ("reasons", ".qs", "empty"),
    "agenda sub (.is)": ("agenda", ".is", "empty"),
    "figure note (.node .s)": ("inputs", ".node .s", "empty"),
    "compare title (h2)": ("options", ".compare-card h2", "empty"),
    "links": ("reasons", ".links", "empty"),
    "end subtitle (.sub)": ("thanks", ".hd > .sub", "typed empty"),
}

_EMPTY_JS = (
    "([s, sel, how]) => { var sec = document.querySelector(s), r = sec.getBoundingClientRect();"
    " function box(el) { var b = el.getBoundingClientRect(); return [b.width, b.height]; }"
    " var els = Array.prototype.slice.call(sec.querySelectorAll(sel)), before = null;"
    " if (how === 'typed empty') { before = els.map(box); els.forEach(function (el) { el.textContent = ''; }); }"
    " if (how === 'empty') els = els.filter(function (el) { return el.childNodes.length === 0; });"
    " if (how === 'empty b') els = els.filter(function (el) { var b = el.querySelector(':scope > b');"
    " return !!b && b.childNodes.length === 0; });"
    " if (how === 'hidden') els = els.filter(function (el) { return el.hasAttribute('hidden'); });"
    " return {section: [r.width, r.height], before: before, boxes: els.map(box)}; }")


@pytest.mark.parametrize("part", list(EMPTY_PARTS))
def test_14_an_empty_part_takes_no_space(part, server, context):
    """(R-empty) Each empty optional part is emitted and has a 0 by 0 box on its settled topic: the change card of a
    compare with no ``change`` (whose two sides then share two equal columns), the byline of a title with no
    subtitle, an empty eyebrow, item sub, agenda sub, figure note, compare title, links row and end subtitle."""
    tid, sel, how = EMPTY_PARTS[part]
    session = _put("t13c-empty-" + re.sub("[^a-z]+", "-", part), copy.deepcopy(EMPTY_STORY))
    page, deck = _host(server, context, f"?session={session}")
    _goto(page, deck, tid)
    _settle(deck)
    got = deck.evaluate(_EMPTY_JS, [_sec(tid), sel, how])
    assert got["section"][0] > 0 and got["section"][1] > 0, f"{tid} is drawn: {got}"
    assert got["boxes"], f"fixture drift: {tid} emits no empty {part} ({sel})"
    if how == "typed empty":
        assert all(w > 0 and h > 0 for w, h in got["before"]), f"the {part} shows while it has words: {got}"
    assert all(b == [0, 0] for b in got["boxes"]), f"an empty {part} on {tid} takes space: {got['boxes']}"
    if part == "change card":
        cols = deck.evaluate("(s) => { var c = document.querySelector(s + ' .compare.two');"
                             " return {tracks: getComputedStyle(c).gridTemplateColumns.split(' '),"
                             " cards: Array.prototype.map.call(c.querySelectorAll(':scope > .compare-card'),"
                             " function (a) { return a.getBoundingClientRect().width; })}; }", _sec(tid))
        assert len(cols["tracks"]) == 2 and cols["tracks"][0] == cols["tracks"][1], f"two equal columns: {cols}"
        assert len(cols["cards"]) == 2 and abs(cols["cards"][0] - cols["cards"][1]) < 0.5, f"equal sides: {cols}"


# --- test 15: export chrome -------------------------------------------------------------------------------------------


@pytest.mark.parametrize("mode", ["print", "capture"])
def test_15_a_compare_side_s_details_button_takes_no_space_in_print_or_the_capture(mode, server, context):
    """A compare side's ``button.detail-open`` shows on screen and has a 0 by 0 box under print media and in the
    PowerPoint capture (``exportSlides``'s ``htmlit-capture`` class and canvas media)."""
    tid = "options"
    page, deck = _host(server, context, f"?session={_put(f't13c-chrome-{mode}', copy.deepcopy(STORY))}")
    _goto(page, deck, tid)
    _settle(deck)
    sel = _sec(tid) + " .compare-card button.detail-open"
    boxes = ("(s) => Array.prototype.map.call(document.querySelectorAll(s), function (b) {"
             " var r = b.getBoundingClientRect(); return [r.width, r.height]; })")
    shown = deck.evaluate(boxes, sel)
    assert shown and all(w > 0 and h > 0 for w, h in shown), f"the Details button shows on screen: {shown}"
    if mode == "print":
        page.emulate_media(media="print")
    else:
        deck.evaluate("() => { document.documentElement.classList.add('htmlit-capture');"
                      " window.HTMLIT_EXPORT.canvasMedia(true); }")
    _settle(deck)
    assert deck.evaluate(boxes, sel) == [[0, 0]] * len(shown), f"the Details button takes space under {mode}"
