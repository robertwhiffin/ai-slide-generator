# ruff: noqa: F811 — fixtures are imported, then requested by name.
"""Visual topics in a real browser (deck-quality plan, Task A14): build, settle, inspect, simulate, jump, print, export
and present, and fit the canvas.

The deck is ``tests/unit/fixtures/htmlit_general/visual_story.json`` (six visual topics: a flowing row with a source,
a detail and chips and a callout, a stack, a grid, a group with a labelled row and a ``goto`` node, ``sides`` with a
side detail, and ``states``), normalized and stored with the builds ``with_builds`` picks (Medium). Tellr's own file
route serves it through the real ``SecurityHeadersMiddleware``, framed at 1360 by 765 by the hand-layout host of
``test_htmlit_box_layout_browser.py`` (``?v=1&builds=off``) or the Present host of
``test_htmlit_builds_medium_browser.py``. Every expectation (builds, words, targets, options) is derived from the
story here, never read back from the deck it checks.

1. Builds. At Medium the Right key walks the whole deck: each picked topic takes one build per build part of its tree
   (a row's, group's or stack's direct parts, a grid's lanes, a sides part's left, change and right, a states part's
   ``before`` nodes then its output), every other topic (the plain ``points`` topic among them) is one settled view.
   While building, the step of the build is ``is-spotted`` and shows that build's words, the earlier steps are
   ``is-receded`` and still drawn, the later ones ``is-hidden`` and not drawn, and the section is ``.building``. The
   press after the last build settles the topic: no ``.building``, every step drawn with none of the three classes,
   and the hero shows every build's words.
2. Fit. Every visual topic, settled in the 1360 by 765 frame, overflows neither its section nor its ``.stage``, and
   its hero (``.hero.vis``) covers at least 45% of the stage. Addendum A5: also with a headline that wraps to two lines
   (each visual topic's title lengthened, the wrap checked in the page), and for a one-line hero whose row carries a
   label (``.vrow > .cap``). Two tall heroes whose own fit is under the range's top (a two-column group of six nodes,
   a stack of six layers) give the overflow half something that can overflow.
3. Inspect. A click on each trigger of a part with ``detail`` (a node, a sides side) adds ``on`` to the panel holding
   that detail's words, shows it, and sets ``aria-expanded="true"``; a second click, or the panel's close button,
   closes it. The deck never moves.
4. Simulate. A click on each option's button (found by its label) presses it alone (``aria-pressed``) and sets the
   output's ``data-sim-field`` words to that option's value and sub; Escape, and a second click on the pressed
   option, restore the default option's words and pressed state.
5. Goto. A node with ``goto`` and each map path card (one per ``section`` topic, found by the target's title) make
   their target the ``.slide.active`` one; a card's number is the target's position.
6. Print. Under print media every visual topic is drawn as one 1360 by 765 page with every step and hero part drawn
   inside it and nothing overflowing; Chromium's PDF has one page per section.
7. Export. ``export_documents`` gives one document per section of the deck; each visual topic's document, opened from
   ``file://``, is that topic settled under ``html.htmlit-capture``: every step drawn, every build's words shown, the
   states output at its default, no detail panel, Details button or sim control drawn, and no overflow.
8. Presenter. At Medium the presenter reads, at each build of each visual topic, that build's own line (its words,
   no other build's); settled, the topic's own ``say``. At Off it reads the whole-slide script: the headline, one
   paragraph per build with that build's words, then the own ``say``. A saved build line (``with_line``, stored as
   ``<tid>/@<build id>``, Addendum A10) is read at its build.

Attach-only: the module skips unless ``SHARED_BROWSER_CDP`` is set (the ``browser`` fixture of
``test_htmlit_general_browser.py``, never a launch); one new context per test, closed after it. Every CSP violation
and page error in a test's context fails it.

RED at a7791925 (product gaps, see the report): test 2 only, 13 of its 18 cases.
  - the hero's share of the stage, under 45% for every visual topic but the flowing row (``borrow-path``, the only hero
    the A5 ``min-height:60%`` rule reaches), and for the tall heroes: 22% to 38%; ``GENERAL_FIT_RANGE`` tops out at
    1.40, so a states hero (23%) or a labelled row (22%) cannot reach 45% through the fit alone.
  - the two-column group of six with a two-line headline overflows ``.stage`` by 10 px (Addendum A5: the fit cannot
    see the headline).

SABOTAGE (see .superpowers/sdd/PLAN-deck-quality/task-A14-tests-report.md for the runs):
  - ``data-b`` dropped from a row's parts                 -> test 1 RED.
  - ``general_fit`` forced to 1.4 (``--hz:1.4``)          -> test 2 RED (the tall group overflows by 167 px).
  - the sim buttons rendered without ``data-simulate-value`` -> test 4 RED.
"""
from __future__ import annotations

import copy
import json
import os
import pathlib
import re

import pytest

from src.services import htmlit_deck
from src.services import htmlit_general as GEN
from tests.unit.test_htmlit_add_elements_browser import _hit_point
from tests.unit.test_htmlit_box_layout_browser import (
    _goto,
    _host,
    _settle,
    context,  # noqa: F401  (fixture)
    frame_query,  # noqa: F401  (fixture)
    server,  # noqa: F401  (fixture)
)
from tests.unit.test_htmlit_builds_medium_browser import _host as _present_host
from tests.unit.test_htmlit_builds_medium_browser import _next, _open_presenter
from tests.unit.test_htmlit_builds_medium_browser import (
    server as present_server,  # noqa: F401  (fixture)
)
from tests.unit.test_htmlit_general_browser import (
    _OVERFLOW_JS,
    _SHOWN_JS,
    _at,
    _deck_page,
    _pdf_pages,
    _put,
    _sec,
    _sentence,
    browser,  # noqa: F401  (fixture)
    non_databricks_install,  # noqa: F401  (fixture)
)
from tests.unit.test_htmlit_hand_layout_browser import _click
from tests.unit.test_htmlit_visual_openness_browser import _GEOMETRY_JS, HERO_SHARE, NODES, PARTS

CDP = os.environ.get("SHARED_BROWSER_CDP")
pytestmark = [
    pytest.mark.network,
    pytest.mark.skipif(not CDP, reason="attach-only: runs only on the shared browser (SHARED_BROWSER_CDP)"),
]

REPO = pathlib.Path(__file__).resolve().parents[2]
VISUAL_STORY = REPO / "tests/unit/fixtures/htmlit_general/visual_story.json"


def _visual_story() -> dict:
    return GEN.normalize_general(json.loads(VISUAL_STORY.read_text(encoding="utf-8")))


STORY = _visual_story()
# The story as Tellr stores it after with_builds: Medium, with the builds it picks.
MEDIUM = htmlit_deck.with_builds(copy.deepcopy(STORY))[0]
PICK = list(MEDIUM["deck"]["builds"]["topics"])
OFF = htmlit_deck.with_builds_level(MEDIUM, "off")
VISUAL_IDS = [t["id"] for t in STORY["topics"] if isinstance(t.get("visual"), dict)]
# The topics that step at Medium, from the story: every visual topic (each fixture tree has a relation, so each is a
# diagram, decision 10), plus any other topic with_builds picks (the close). Never only with_builds' own answer, so a
# visual topic that stops building cannot drop out of the walk unnoticed.
STEPPED = set(VISUAL_IDS) | set(PICK)
# The deck's sections in order (the map is the renderer's own topic, inserted after the title).
DECK_IDS = list(htmlit_deck.topic_sections(htmlit_deck.render(MEDIUM, "deck.html")))


def _topic(story: dict, tid: str) -> dict:
    return next(t for t in story["topics"] if t.get("id") == tid)


def _norm(text: str) -> str:
    """Words as the eye reads them: every run of white space (the no-break space vx() puts in too) is one space."""
    return " ".join((text or "").split())


# --- each build's words, from the story -------------------------------------------------------------------------------


def _part_words(p: dict) -> list:
    """The words a part shows and says: a node's label, value and sub; a container's label then its parts' words."""
    if p["part"] == "node":
        return [w for w in (p.get("label"), p["value"], p.get("sub")) if w]
    if p["part"] == "grid":
        return [w for lane in p["lanes"] for w in _lane_words(lane)]
    return ([p["label"]] if p.get("label") else []) + [w for c in p.get("parts") or [] for w in _part_words(c)]


def _lane_words(lane: dict) -> list:
    return [lane["label"]] + [w for c in lane["parts"] for w in _part_words(c)]


def _side_words(side: dict) -> list:
    return [side["label"], *side["points"]]


def _builds(t: dict) -> list:
    """One list of words per build of a picked topic, in build order (the rule of render test 3, with no ``step``
    declared): a visual topic's build parts, or a plain topic's items."""
    if not isinstance(t.get("visual"), dict):
        return [[p if isinstance(p, str) else p["text"]] for p in t["points"]]
    hero = t["visual"]["hero"]
    kind = hero["part"]
    if kind == "node":
        return [_part_words(hero)]
    if kind in ("row", "group", "stack"):
        assert not any("step" in c for c in hero["parts"]), "fixture drift: a declared step (not modelled here)"
        return [_part_words(c) for c in hero["parts"]]
    if kind == "grid":
        return [_lane_words(lane) for lane in hero["lanes"]]
    if kind == "sides":
        change = (hero.get("change") or "").strip()
        return [_side_words(hero["left"])] + ([[change]] if change else []) + [_side_words(hero["right"])]
    if kind == "states":
        opt = next(o for o in hero["options"] if o["key"] == hero["default"])
        out = [w for w in (hero["label"], opt["value"], opt.get("sub")) if w]
        return [_part_words(c) for c in hero.get("before") or []] + [out]
    raise AssertionError(f"fixture drift: a {kind} hero")


def _expected_walk() -> list:
    out = []
    for tid in DECK_IDS:
        if tid in STEPPED:
            out += [(tid, n) for n in range(len(_builds(_topic(STORY, tid))))]
        out.append((tid, "settled"))
    return out


def test_0_the_fixture_is_what_this_file_reads():
    assert htmlit_deck.check_story(copy.deepcopy(MEDIUM)).errors == []
    assert len(VISUAL_IDS) == 6, f"fixture drift: {VISUAL_IDS}"
    assert {_topic(STORY, t)["visual"]["hero"]["part"] for t in VISUAL_IDS} == {
        "row", "stack", "grid", "group", "sides", "states"}
    assert set(VISUAL_IDS) <= set(PICK), f"Medium builds every diagram topic: {PICK}"
    plain = [t["id"] for t in STORY["topics"] if t["kind"] == "points" and "visual" not in t]
    assert plain and not set(plain) & STEPPED, f"a plain points topic is whole at Medium: {plain}, {PICK}"
    assert DECK_IDS == [STORY["topics"][0]["id"], "map"] + [t["id"] for t in STORY["topics"][1:]], DECK_IDS


# --- page helpers -----------------------------------------------------------------------------------------------------

_STEPS_JS = (
    "(s) => { " + _SHOWN_JS + " var sec = document.querySelector(s), out = [];"
    " sec.querySelectorAll('.step[data-b]').forEach(function (el) { out.push({b: Number(el.dataset.b),"
    " classes: ['is-spotted', 'is-receded', 'is-hidden'].filter(function (c) { return el.classList.contains(c); }),"
    " shown: shown(el), text: el.textContent}); });"
    " return {building: sec.classList.contains('building'), settled: sec.classList.contains('settled'),"
    " hero: (sec.querySelector('.hero') || sec).textContent, steps: out}; }")

# A selector for the one element of section *s* (matched by *sel*) whose host (its closest *host*, else itself) holds
# every word of *words*: a path of :nth-child steps from the section, so the page is never marked.
_FIND_JS = (
    "([s, sel, host, words]) => { var sec = document.querySelector(s);"
    " function norm(t) { return (t || '').replace(/\\s+/g, ' ').trim(); }"
    " var hits = Array.prototype.filter.call(sec.querySelectorAll(sel), function (el) {"
    " var h = (host && el.closest(host)) || el, t = norm(h.textContent);"
    " return words.every(function (w) { return t.indexOf(norm(w)) >= 0; }); });"
    " if (hits.length !== 1) return {found: hits.length};"
    " var path = []; for (var e = hits[0]; e !== sec; e = e.parentElement)"
    " path.unshift(':nth-child(' + (Array.prototype.indexOf.call(e.parentElement.children, e) + 1) + ')');"
    " return {found: 1, selector: s + ' > ' + path.join(' > ')}; }")


def _find(deck, tid: str, sel: str, words: list, host: str = "") -> str:
    got = deck.evaluate(_FIND_JS, [_sec(tid), sel, host, [_norm(w) for w in words]])
    assert got["found"] == 1, f"{tid}: {got['found']} of {sel!r} hold {words}"
    return got["selector"]


def _active(deck) -> str:
    return deck.evaluate("() => { var s = document.querySelectorAll('section.slide.active');"
                         " return s.length === 1 ? s[0].dataset.slideId : 'active: ' + s.length; }")


def _has_all(text: str, words: list) -> list:
    """The words of *words* that *text* does not hold."""
    t = _norm(text)
    return [w for w in words if _norm(w) not in t]


# --- test 1: builds, spotlight then settle ----------------------------------------------------------------------------


def test_1_right_steps_every_build_spotlit_then_settles_with_every_step_shown(present_server, context):
    session = _put("a14-builds", copy.deepcopy(MEDIUM))
    page, deck = _present_host(present_server, context, f"?session={session}&builds=on")
    assert deck.evaluate("document.body.getAttribute('data-builds-level')") == "medium"
    page.wait_for_function("() => window.__state.builds === true")
    deck.evaluate("() => window.focus()")
    walk = [_at(deck)]
    for _ in range(80):
        where = walk[-1]
        tid, build = where
        _settle(deck)
        assert _active(deck) == tid, f"the active .slide is the deck's topic at {where}"
        got = deck.evaluate(_STEPS_JS, _sec(tid))
        if tid in STEPPED:
            builds = _builds(_topic(STORY, tid))
            assert sorted({s["b"] for s in got["steps"]}) == list(range(len(builds))), \
                f"{tid}: one build per build part of the story ({len(builds)}): {[s['b'] for s in got['steps']]}"
            if build != "settled":
                assert got["building"] and not got["settled"], f"{where}: the section is .building"
                for s in got["steps"]:
                    want = (["is-spotted"], True) if s["b"] == build else (
                        (["is-receded"], True) if s["b"] < build else (["is-hidden"], False))
                    assert (s["classes"], s["shown"]) == want, f"{where}: step {s['b']} {s}"
                spotted = " ".join(s["text"] for s in got["steps"] if s["b"] == build)
                assert _has_all(spotted, builds[build]) == [], f"{where}: the spotted step shows build {build}'s words"
            else:
                assert got["settled"] and not got["building"], f"{where}: settled, no .building"
                assert all(s["classes"] == [] and s["shown"] for s in got["steps"]), f"{where}: {got['steps']}"
                assert _has_all(got["hero"], [w for b in builds for w in b]) == [], f"{tid} settled shows every build"
        else:
            assert got["steps"] == [], f"{tid} is whole at Medium: no build step"
            assert not got["building"], f"{tid} is whole at Medium"
        if where == (DECK_IDS[-1], "settled"):
            break
        page.keyboard.press("ArrowRight")
        deck.wait_for_function(
            "(b) => { var s = HTMLIT_DECK.getState(); var w = s.settled ? 'settled' : s.build;"
            " return s.slideId !== b[0] || w !== b[1]; }", arg=list(where))
        walk.append(_at(deck))
    assert walk == _expected_walk()


# --- test 2: fit ------------------------------------------------------------------------------------------------------

# Addendum A5: a one-line hero whose row carries a label (``.vrow:has(> .cap)``, outside the 60% rule).
LABELLED_ROW = {
    "id": "desk-day", "eyebrow": "At the desk", "title": "What the desk does each day", "accent": "each day",
    "visual": {"hero": {"part": "row", "label": "Each day", "parts": [
        {"part": "node", "label": "Open", "value": "Unlock the room"},
        {"part": "node", "label": "Lend", "value": "Check out the tools", "emphasis": True},
        {"part": "node", "label": "Close", "value": "Count the shelves"}]}},
    "say": "Each day the desk opens the room, lends the tools and counts the shelves.",
}
# Two tall heroes whose own fit is under the range's top (a two-column group of six nodes, 1.00; a stack of six
# layers, 0.85), so a fit forced high overflows: the overflow half of this test needs a hero that can overflow.
TALL_GROUP = {
    "id": "training-plan", "eyebrow": "Training", "title": "How the desk team trains",
    "visual": {"hero": {"part": "group", "columns": 2, "parts": [
        {"part": "node", "label": f"Week {n}", "value": "Train the next group of desk volunteers",
         "sub": "Two evenings, with a lead volunteer on hand"} for n in range(1, 7)]}},
    "say": "The desk team trains in six short weeks.",
}
TALL_STACK = {
    "id": "shelf-layers", "eyebrow": "The shelves", "title": "How the shelves are laid out",
    "visual": {"hero": {"part": "stack", "parts": [
        {"part": "node", "label": f"Shelf {n}", "value": "A shelf of tools sorted by the job they do",
         "sub": "Labelled by size"} for n in range(1, 7)]}},
    "say": "Six shelves, each sorted by the job its tools do.",
}
LONG_TAIL = ", step by step, as the town council asked us to show it to the whole room today"


def _long(title: str) -> str:
    """*title* lengthened to at most 90 characters (the schema's limit), cut at a word, so it wraps to two lines."""
    words, out = (title + LONG_TAIL).split(), ""
    for w in words:
        if len(out) + len(w) + (1 if out else 0) > 90:
            break
        out = f"{out} {w}" if out else w
    return out


def _fit_story(long_titles: bool) -> dict:
    raw = json.loads(VISUAL_STORY.read_text(encoding="utf-8"))
    at = next(n for n, t in enumerate(raw["topics"]) if t.get("id") == "house-rules")
    for extra in (TALL_STACK, TALL_GROUP, LABELLED_ROW):
        raw["topics"].insert(at, copy.deepcopy(extra))
    if long_titles:
        for t in raw["topics"]:
            if "visual" in t:
                t["title"] = _long(t["title"])
                t.pop("accent", None)
    return GEN.normalize_general(raw)


FIT_IDS = VISUAL_IDS + [LABELLED_ROW["id"], TALL_GROUP["id"], TALL_STACK["id"]]
FIT_CASES = [(tid, headline) for headline in ("own headline", "two-line headline") for tid in FIT_IDS]
_HEADLINE_JS = ("(s) => { var h = document.querySelector(s + ' .hd h1'), c = getComputedStyle(h);"
                " var lh = parseFloat(c.lineHeight) || parseFloat(c.fontSize) * 1.2;"
                " return {h: h.getBoundingClientRect().height, line: lh}; }")
# The hero's gap to each edge of the stage's content box (the stage less its padding), in CSS px. A centred hero taller
# than the stage overflows into the padding at both ends, where neither scrollHeight nor a check against the stage's
# padded box sees it (A14 review).
_CONTENT_BOX_JS = (
    "(s) => { var st = document.querySelector(s + ' > .stage'), h = st.querySelector(':scope > .hero.vis');"
    " var a = st.getBoundingClientRect(), b = h.getBoundingClientRect(), c = getComputedStyle(st);"
    " return {top: b.top - a.top - parseFloat(c.paddingTop), bottom: a.bottom - parseFloat(c.paddingBottom) - b.bottom,"
    " left: b.left - a.left - parseFloat(c.paddingLeft), right: a.right - parseFloat(c.paddingRight) - b.right}; }")
# Text fill (A14 review): a hero stretched to its min-height floor can still hold small words at the top of tall,
# empty cards, the "slide floats small in an empty frame" look the share bar exists to stop. So every leaf card of a
# settled hero must carry its last line of words at least this far down its own height.
TEXT_FILL = 0.40
# The leaf cards each part kind draws in the hero (the renderer's classes): a node is one .node (a .layer in a stack),
# a sides part its two .compare-card and its .change-card when it has a change, a states part its output .node (its
# before nodes are node parts of their own). Containers draw none. Keyed on every kind, so a new kind fails here.
LEAF_CARDS = {"node": lambda p: 1,
              "sides": lambda p: 2 + bool(isinstance(p.get("change"), str) and p["change"].strip()),
              "states": lambda p: 1, "row": lambda p: 0, "group": lambda p: 0, "stack": lambda p: 0,
              "grid": lambda p: 0}
assert set(LEAF_CARDS) == set(GEN.PART_KINDS), "every part kind has a leaf-card rule"
LEAF_SEL = ".node, .layer, .compare-card, .change-card"
# Each shown leaf card of the hero: whether it sits inside another card, and how far down its height (0 top, 1 bottom)
# the bottom of its last line of words lies (the union of its text nodes' client rects, read through a Range).
_TEXT_FILL_JS = (
    "([s, sel]) => { var h = document.querySelector(s + ' > .stage > .hero.vis'); if (!h) return {error: 'no hero'};"
    " var r = document.createRange();"
    " return Array.from(h.querySelectorAll(sel)).filter(function (c) { return !c.closest('[hidden]'); }).map(function (c) {"
    "  var b = c.getBoundingClientRect(), w = document.createTreeWalker(c, NodeFilter.SHOW_TEXT), low = null, n;"
    "  while ((n = w.nextNode())) { if (!n.data.trim()) continue; r.selectNodeContents(n);"
    "   Array.from(r.getClientRects()).forEach(function (q) { if (q.width > 0 && q.height > 0)"
    "    low = low === null ? q.bottom : Math.max(low, q.bottom); }); }"
    "  return {card: c.className + ': ' + c.textContent.replace(/\\s+/g, ' ').trim().slice(0, 40),"
    "   nested: !!c.parentElement.closest(sel), h: b.height, fill: low === null ? null : (low - b.top) / b.height}; }); }")
# The biggest rendered words in the hero and the headline's size, each its computed font size times its CSS zoom (the
# fit is a zoom on the hero), skipping text that is not drawn (A14 re-review: the hero's words stay under the headline).
_TEXT_PX_JS = (
    "(s) => { var sec = document.querySelector(s), h = sec.querySelector(':scope > .stage > .hero.vis');"
    " function px(e) { return parseFloat(getComputedStyle(e).fontSize) * (e.currentCSSZoom || 1); }"
    " var w = document.createTreeWalker(h, NodeFilter.SHOW_TEXT), n, top = {px: 0, text: ''};"
    " while ((n = w.nextNode())) { var e = n.parentElement; if (!n.data.trim() || !e.getClientRects().length) continue;"
    "  if (px(e) > top.px) top = {px: px(e), text: n.data.trim().slice(0, 40)}; }"
    " return {h1: px(sec.querySelector('.hd h1')), top: top, zoom: h.currentCSSZoom,"
    " hz: parseFloat(getComputedStyle(sec).getPropertyValue('--hz'))}; }")


def _leaf_cards(topic: dict) -> int:
    """How many leaf cards *topic*'s hero draws, read from the story's parts."""
    parts = GEN.visual_parts(topic["visual"])
    unknown = sorted({p.get("part") for p in parts} - set(LEAF_CARDS))
    assert not unknown, f"a part kind with no leaf-card rule: {unknown}"
    return sum(LEAF_CARDS[p["part"]](p) for p in parts)


@pytest.mark.parametrize("tid, headline", FIT_CASES, ids=[f"{t}-{h.split()[0]}" for t, h in FIT_CASES])
def test_2_every_visual_topic_settled_fits_the_canvas_and_its_hero_fills_45_percent_of_the_stage(tid, headline,
                                                                                              server, context):
    story = _fit_story(headline == "two-line headline")
    assert htmlit_deck.check_story(copy.deepcopy(story)).errors == [], "the fit stories are valid stories"
    session = _put(f"a14-fit-{tid}-{headline.split()[0]}", story)
    page, deck = _host(server, context, f"?session={session}")
    _goto(page, deck, tid)
    _settle(deck)
    assert _at(deck) == (tid, "settled")
    if tid == LABELLED_ROW["id"]:
        assert deck.evaluate("(s) => !!document.querySelector(s + ' .hero.vis > .vrow > .cap')", _sec(tid)), \
            "fixture drift: the hero is one row with its label"
    lines = deck.evaluate(_HEADLINE_JS, _sec(tid))
    if headline == "two-line headline":
        assert lines["h"] >= 1.8 * lines["line"], f"fixture drift: the headline does not wrap to two lines: {lines}"
    else:
        assert lines["h"] < 1.8 * lines["line"], f"fixture drift: the own headline wraps: {lines}"
    fit = deck.evaluate(_OVERFLOW_JS, [_sec(tid), None])
    assert "error" not in fit, fit
    assert fit["over"] == {}, f"{tid} ({headline}): overflow (CSS px past the box): {fit['over']}"
    got = deck.evaluate(_GEOMETRY_JS, [_sec(tid), PARTS, NODES])
    assert "error" not in got, got
    assert got["share"] >= HERO_SHARE, f"{tid} ({headline}): the hero covers {got['share']:.0%} of the stage"
    assert (got["empty"], got["outside"], got["overlaps"]) == ([], [], []), f"{tid} ({headline}): {got}"
    gap = deck.evaluate(_CONTENT_BOX_JS, _sec(tid))
    assert min(gap.values()) >= -1, f"{tid} ({headline}): the hero rides past the stage's content box (px): {gap}"
    cards = deck.evaluate(_TEXT_FILL_JS, [_sec(tid), LEAF_SEL])
    assert "error" not in cards, cards
    want = _leaf_cards(_topic(story, tid))
    assert len(cards) == want, f"{tid} ({headline}): the story's parts draw {want} leaf cards, the hero shows: {cards}"
    assert not [c for c in cards if c["nested"]], f"{tid} ({headline}): a leaf card inside another card: {cards}"
    assert not [c for c in cards if c["fill"] is None], f"{tid} ({headline}): a leaf card with no words: {cards}"
    worst = min(cards, key=lambda c: c["fill"])
    assert worst["fill"] >= TEXT_FILL, (
        f"{tid} ({headline}): the words of {len(cards)} cards stay small at the top; the worst card's last line ends "
        f"{worst['fill']:.0%} down its {worst['h']:.0f} px ({worst['card']})")
    size = deck.evaluate(_TEXT_PX_JS, _sec(tid))
    assert size["zoom"] == pytest.approx(size["hz"], abs=0.005), f"the size read misses the fit's zoom: {size}"
    assert size["top"]["px"] < size["h1"], f"{tid} ({headline}): a hero word reaches the headline's size: {size}"


# --- test 3: inspect --------------------------------------------------------------------------------------------------


def _details() -> list:
    """(topic, trigger words, host selector, detail) for each part of a visual tree that has a ``detail``."""
    out = []

    def walk(tid, p):
        if p.get("part") == "node" and p.get("detail"):
            out.append((tid, [p["value"]], "", p["detail"]))
        if p.get("part") == "sides":
            for k in ("left", "right"):
                if p[k].get("detail"):
                    out.append((tid, _side_words(p[k]), ".compare-card", p[k]["detail"]))
        for c in (p.get("parts") or []) + (p.get("before") or []) + [x for lane in p.get("lanes") or []
                                                                     for x in lane["parts"]]:
            walk(tid, c)

    for tid in VISUAL_IDS:
        walk(tid, _topic(STORY, tid)["visual"]["hero"])
    return out


DETAILS = _details()

_PANEL_JS = (
    "([s, text]) => { " + _SHOWN_JS + " function norm(t) { return (t || '').replace(/\\s+/g, ' ').trim(); }"
    " var ps = Array.prototype.filter.call(document.querySelectorAll(s + ' .detail-panel'), function (p) {"
    " return norm(p.textContent).indexOf(norm(text)) >= 0; });"
    " if (ps.length !== 1) return {found: ps.length};"
    " return {found: 1, on: ps[0].classList.contains('on'), shown: shown(ps[0]), id: ps[0].dataset.detailPanel}; }")


@pytest.mark.parametrize("tid, words, host, text", DETAILS, ids=[f"{d[0]}-{n}" for n, d in enumerate(DETAILS)])
def test_3_a_click_on_a_detail_trigger_opens_its_own_panel_and_a_second_click_closes_it(tid, words, host, text,
                                                                                        server, context):
    assert len(DETAILS) == 2, f"fixture drift: a node detail and a side detail: {DETAILS}"
    page, deck = _host(server, context, f"?session={_put(f'a14-inspect-{tid}', copy.deepcopy(MEDIUM))}")
    _goto(page, deck, tid)
    _settle(deck)
    trigger = _find(deck, tid, "[data-inspect]", words, host)
    closed = {"found": 1, "on": False, "shown": False}
    before = deck.evaluate(_PANEL_JS, [_sec(tid), text])
    assert {k: before.get(k) for k in closed} == closed, f"the panel is not drawn before the click: {before}"
    assert deck.evaluate("(s) => document.querySelector(s).getAttribute('aria-expanded')", trigger) == "false"
    for close in ("trigger", "close button"):
        _click(page, _hit_point(page, deck, trigger))
        _settle(deck)
        got = deck.evaluate(_PANEL_JS, [_sec(tid), text])
        assert {k: got.get(k) for k in closed} == {"found": 1, "on": True, "shown": True}, \
            f"a click opens the panel holding the detail: {got}"
        assert deck.evaluate("(s) => document.querySelector(s).getAttribute('aria-expanded')", trigger) == "true"
        assert _at(deck) == (tid, "settled"), "the click never moved the deck"
        if close == "trigger":
            _click(page, _hit_point(page, deck, trigger))
        else:
            _click(page, _hit_point(page, deck, f'{_sec(tid)} [data-detail-panel="{got["id"]}"] [data-close-detail]'))
        _settle(deck)
        after = deck.evaluate(_PANEL_JS, [_sec(tid), text])
        assert {k: after.get(k) for k in closed} == closed, f"the {close} closes it: {after}"
        assert deck.evaluate("(s) => document.querySelector(s).getAttribute('aria-expanded')", trigger) == "false"
        assert _at(deck) == (tid, "settled")


# --- test 4: simulate -------------------------------------------------------------------------------------------------

STATES_ID = next(t for t in VISUAL_IDS if _topic(STORY, t)["visual"]["hero"]["part"] == "states")
STATES = _topic(STORY, STATES_ID)["visual"]["hero"]

_SIM_JS = (
    "([s, labels]) => { " + _SHOWN_JS + " var sec = document.querySelector(s);"
    " function norm(t) { return (t || '').replace(/\\s+/g, ' ').trim(); }"
    " var buttons = Array.prototype.filter.call(sec.querySelectorAll('.sim-controls button'), shown);"
    " var pressed = {}; buttons.forEach(function (b) { pressed[norm(b.textContent)] = b.getAttribute('aria-pressed'); });"
    " var fields = {}; sec.querySelectorAll('[data-sim-field]').forEach(function (f) {"
    " if (shown(f)) fields[f.dataset.simField] = norm(f.textContent); });"
    " return {pressed: pressed, fields: fields}; }")


def _sim(deck) -> dict:
    return deck.evaluate(_SIM_JS, [_sec(STATES_ID), [o["label"] for o in STATES["options"]]])


def _want(key: str) -> dict:
    opt = next(o for o in STATES["options"] if o["key"] == key)
    return {"pressed": {o["label"]: ("true" if o["key"] == key else "false") for o in STATES["options"]},
            "fields": {"v": _norm(opt["value"]), "s": _norm(opt.get("sub") or "")}}


def test_4_each_option_presses_alone_and_shows_its_words_and_reset_restores_the_default(server, context):
    assert len(STATES["options"]) == 3 and all(o.get("sub") for o in STATES["options"]), "fixture drift"
    page, deck = _host(server, context, f"?session={_put('a14-simulate', copy.deepcopy(MEDIUM))}")
    _goto(page, deck, STATES_ID)
    _settle(deck)
    default = STATES["default"]
    assert _sim(deck) == _want(default), "the default option, pressed and shown, before any click"
    for opt in STATES["options"]:
        button = _find(deck, STATES_ID, ".sim-controls button", [opt["label"]])
        assert _norm(deck.evaluate("(s) => document.querySelector(s).textContent", button)) == opt["label"]
        _click(page, _hit_point(page, deck, button))
        _settle(deck)
        assert _sim(deck) == _want(opt["key"]), f"after a click on {opt['label']!r}"
        assert _at(deck) == (STATES_ID, "settled"), "a click never moves the deck"
        page.keyboard.press("Escape")
        _settle(deck)
        assert _sim(deck) == _want(default), f"Escape after {opt['label']!r} restores the default"
    other = next(o for o in STATES["options"] if o["key"] != default)
    button = _find(deck, STATES_ID, ".sim-controls button", [other["label"]])
    _click(page, _hit_point(page, deck, button))
    _settle(deck)
    assert _sim(deck) == _want(other["key"])
    _click(page, _hit_point(page, deck, button))
    _settle(deck)
    assert _sim(deck) == _want(default), "a second click on the pressed option restores the default"


# --- test 5: goto -----------------------------------------------------------------------------------------------------


def _gotos() -> list:
    """(topic, trigger words, target) for each node of a visual tree with a ``goto``."""
    out = []

    def walk(tid, p):
        if p.get("part") == "node" and p.get("goto"):
            out.append((tid, [p["value"]], p["goto"]))
        for c in (p.get("parts") or []) + (p.get("before") or []) + [x for lane in p.get("lanes") or []
                                                                     for x in lane["parts"]]:
            walk(tid, c)

    for tid in VISUAL_IDS:
        walk(tid, _topic(STORY, tid)["visual"]["hero"])
    return out


SECTION_IDS = [t["id"] for t in STORY["topics"] if t["kind"] == "section"]


def _wait_active(deck, target: str) -> None:
    deck.wait_for_function("(t) => { var s = document.querySelector('section.slide.active');"
                           " return !!s && s.dataset.slideId === t; }", arg=target)


def test_5_a_goto_node_and_each_map_path_card_make_their_target_the_active_slide(server, context):
    gotos = _gotos()
    assert gotos and SECTION_IDS, f"fixture drift: {gotos}, {SECTION_IDS}"
    page, deck = _host(server, context, f"?session={_put('a14-goto', copy.deepcopy(MEDIUM))}")
    for tid, words, target in gotos:
        _goto(page, deck, tid)
        _settle(deck)
        _click(page, _hit_point(page, deck, _find(deck, tid, "[data-goto]", words)))
        _wait_active(deck, target)
        assert _active(deck) == target, f"the {words} node on {tid} jumps to {target}"
    _goto(page, deck, "map")
    _settle(deck)
    cards = deck.evaluate("(s) => document.querySelectorAll(s + ' .icard.path [data-goto]').length", _sec("map"))
    assert cards == len(SECTION_IDS), f"one path card per section topic: {cards} for {SECTION_IDS}"
    for target in SECTION_IDS:
        _goto(page, deck, "map")
        _settle(deck)
        card = _find(deck, "map", ".icard.path button.iact[data-goto]", [_topic(STORY, target)["title"]])
        shown = deck.evaluate("(s) => document.querySelector(s + ' .in').textContent", card)
        _click(page, _hit_point(page, deck, card))
        _wait_active(deck, target)
        assert _active(deck) == target
        assert shown == str(DECK_IDS.index(target) + 1), f"the card shows the position of {target}"


# --- test 6: print ----------------------------------------------------------------------------------------------------

_PRINT_JS = (
    "([s, parts]) => { " + _SHOWN_JS + " var sec = document.querySelector(s), r = sec.getBoundingClientRect();"
    " var bad = [], hidden = [];"
    " sec.querySelectorAll('.step').forEach(function (el) { if (!shown(el)) hidden.push(el.textContent.trim()); });"
    " sec.querySelectorAll('.hero.vis ' + parts.split(',').join(', .hero.vis ')).forEach(function (el) {"
    " var b = el.getBoundingClientRect(); if (!(b.width > 0 && b.height > 0) || b.left < r.left - 1"
    " || b.top < r.top - 1 || b.right > r.right + 1 || b.bottom > r.bottom + 1)"
    " bad.push(el.className + ' ' + JSON.stringify([b.left - r.left, b.top - r.top, r.right - b.right,"
    " r.bottom - b.bottom])); });"
    " return {shown: shown(sec), w: Math.round(r.width), h: Math.round(r.height), hidden: hidden, outside: bad,"
    " heroText: (sec.querySelector('.hero.vis') || sec).textContent}; }")


def test_6_under_print_every_visual_topic_is_drawn_whole_on_one_page(server, context):
    page = _deck_page(server, context, _put("a14-print", copy.deepcopy(MEDIUM)))
    page.emulate_media(media="print")
    _settle(page)
    assert page.evaluate("document.querySelectorAll('section.slide').length") == len(DECK_IDS)
    for tid in VISUAL_IDS:
        got = page.evaluate(_PRINT_JS, [_sec(tid), PARTS])
        assert got["shown"] and (got["w"], got["h"]) == (1360, 765), f"{tid} is one drawn 1360 by 765 page: {got}"
        assert got["hidden"] == [], f"{tid}: steps not drawn under print: {got['hidden']}"
        assert got["outside"] == [], f"{tid}: hero parts outside the page [left, top, right, bottom]: {got['outside']}"
        words = [w for b in _builds(_topic(STORY, tid)) for w in b]
        assert _has_all(got["heroText"], words) == [], f"{tid} prints every build's words"
        fit = page.evaluate(_OVERFLOW_JS, [_sec(tid), None])
        assert "error" not in fit and fit["over"] == {}, f"{tid} overflows under print: {fit}"
    pdf = page.pdf(prefer_css_page_size=True, print_background=True)
    assert _pdf_pages(pdf) == len(DECK_IDS), f"the PDF has {_pdf_pages(pdf)} pages for {len(DECK_IDS)} sections"


# --- test 7: export ---------------------------------------------------------------------------------------------------

_EXPORT_JS = (
    "(s) => { " + _SHOWN_JS + " var sec = document.querySelector(s);"
    " function drawn(sel) { return Array.prototype.filter.call(sec.querySelectorAll(sel), function (el) {"
    " var r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0 && shown(el); }).length; }"
    " var steps = Array.prototype.map.call(sec.querySelectorAll('.step[data-b]'), function (el) {"
    " return {shown: shown(el), classes: ['is-spotted', 'is-receded', 'is-hidden'].filter(function (c) {"
    " return el.classList.contains(c); })}; });"
    " var sim = {}; sec.querySelectorAll('[data-sim-field]').forEach(function (f) {"
    " sim[f.dataset.simField] = f.textContent.replace(/\\s+/g, ' ').trim(); });"
    " return {capture: document.documentElement.classList.contains('htmlit-capture'),"
    " state: HTMLIT_DECK.getState(), building: sec.classList.contains('building'), steps: steps,"
    " hero: drawn('.hero.vis'), heroText: (sec.querySelector('.hero.vis') || sec).textContent,"
    " panels: drawn('.detail-panel'), details: drawn('.detail-open'), sim: drawn('.sim-controls, [data-simulate]'),"
    " simFields: sim}; }")


def test_7_export_gives_one_document_per_topic_and_a_visual_topic_s_is_its_settled_hero_without_controls(
        non_databricks_install, context, tmp_path):
    documents = htmlit_deck.export_documents(copy.deepcopy(MEDIUM))
    assert len(documents) == len(DECK_IDS), f"{len(documents)} documents for {len(DECK_IDS)} sections"
    for tid in VISUAL_IDS:
        n = DECK_IDS.index(tid)
        path = tmp_path / f"export-{n}.html"
        path.write_text(documents[n]["html"], encoding="utf-8")
        page = context.new_page()
        page.goto(path.resolve().as_uri(), wait_until="domcontentloaded")
        page.wait_for_function("() => !!(window.HTMLIT_DECK && window.HTMLIT_DECK.getState)")
        _wait_active(page, tid)
        _settle(page)
        got = page.evaluate(_EXPORT_JS, _sec(tid))
        assert got["capture"], "the document is under html.htmlit-capture"
        assert got["state"]["slideId"] == tid and got["state"]["settled"] is True, got["state"]
        assert not got["building"] and got["steps"] and all(s["shown"] and s["classes"] == [] for s in got["steps"]), \
            f"{tid}: the settled hero, every step drawn: {got['steps']}"
        assert got["hero"] == 1
        words = [w for b in _builds(_topic(STORY, tid)) for w in b]
        assert _has_all(got["heroText"], words) == [], f"{tid}: the document shows every build's words"
        assert (got["panels"], got["details"], got["sim"]) == (0, 0, 0), \
            f"{tid}: no detail panel, Details button or sim control drawn: {got}"
        if tid == STATES_ID:
            opt = next(o for o in STATES["options"] if o["key"] == STATES["default"])
            assert got["simFields"] == {"v": opt["value"], "s": opt["sub"]}, "the output shows the default"
        fit = page.evaluate(_OVERFLOW_JS, [_sec(tid), None])
        assert "error" not in fit and fit["over"] == {}, f"{tid}'s document overflows: {fit}"
        page.close()


# --- test 8: the presenter --------------------------------------------------------------------------------------------


def _say(presenter) -> str:
    return presenter.evaluate("document.getElementById('say').textContent")


def _paragraphs(presenter) -> list:
    return [_norm(p) for p in re.split(r"\n\s*\n", _say(presenter)) if p.strip()]


def _enter(page, deck, presenter, tid: str) -> None:
    """Land on build 0 of *tid*: jump to the topic before it, settled, then the presenter's Next."""
    prev = DECK_IDS[DECK_IDS.index(tid) - 1]
    page.evaluate("(id) => window.__cmd({cmd: 'goto', id: id})", prev)
    deck.wait_for_function("(id) => { var s = HTMLIT_DECK.getState(); return s.slideId === id && s.settled; }",
                           arg=prev)
    assert _next(presenter, deck) == (tid, 0)


def _other_words(builds: list, n: int) -> list:
    """Longer words of every other build that build *n* does not hold: none may be read at build *n*."""
    own = {_norm(w) for w in builds[n]}
    return [w for m, b in enumerate(builds) if m != n for w in b if len(w) >= 10 and _norm(w) not in own]


def test_8_at_medium_the_presenter_reads_each_build_s_own_line_then_the_settled_say(present_server, context):
    session = _put("a14-presenter-medium", copy.deepcopy(MEDIUM))
    page, deck = _present_host(present_server, context, f"?session={session}")
    presenter = _open_presenter(page, context)
    for tid in VISUAL_IDS:
        t = _topic(STORY, tid)
        builds = _builds(t)
        _enter(page, deck, presenter, tid)
        for n, words in enumerate(builds):
            if n:
                assert _next(presenter, deck) == (tid, n)
            presenter.wait_for_function("(b) => document.getElementById('build').textContent === b",
                                        arg=f"build {n + 1} of {len(builds)}")
            said = _say(presenter)
            assert _has_all(said, words) == [], f"{tid} build {n} reads its words: {said!r}"
            assert [w for w in _other_words(builds, n) if _norm(w) in _norm(said)] == [], \
                f"{tid} build {n} reads only its own line: {said!r}"
            assert _norm(t["say"]) not in _norm(said), f"{tid} build {n} is not the settled script"
        assert _next(presenter, deck) == (tid, "settled")
        presenter.wait_for_function("() => document.getElementById('build').textContent === 'settled'")
        assert _norm(_say(presenter)) == _norm(t["say"]), f"{tid} settled reads its own say"


def test_8_at_off_the_presenter_reads_each_visual_topic_s_whole_slide_script(present_server, context):
    assert htmlit_deck.check_story(copy.deepcopy(OFF)).errors == []
    session = _put("a14-presenter-off", copy.deepcopy(OFF))
    page, deck = _present_host(present_server, context, f"?session={session}")
    presenter = _open_presenter(page, context)
    for tid in VISUAL_IDS:
        t = _topic(STORY, tid)
        builds = _builds(t)
        page.evaluate("(id) => window.__cmd({cmd: 'goto', id: id})", tid)
        presenter.wait_for_function("(t) => document.getElementById('now').textContent === t", arg=t["title"])
        assert deck.evaluate("(s) => document.querySelectorAll(s + ' .step[data-b]').length", _sec(tid)) == 0
        paras = _paragraphs(presenter)
        assert len(paras) == len(builds) + 2, f"{tid}: the headline, one paragraph per build, the say: {paras}"
        assert paras[0] == _norm(_sentence(t["title"])) and paras[-1] == _norm(t["say"]), paras
        for n, words in enumerate(builds):
            assert _has_all(paras[n + 1], words) == [], f"{tid}: paragraph {n + 1} is build {n}'s: {paras[n + 1]!r}"


SAVED = "MK-A14: a person's own line for the second build of the member path."


def test_8_a_saved_build_line_on_a_visual_topic_is_read_at_its_build(present_server, context):
    tid = VISUAL_IDS[0]
    builds = _builds(_topic(STORY, tid))
    assert len(builds) >= 3, "fixture drift"
    story = htmlit_deck.with_line(copy.deepcopy(MEDIUM), f"{tid}/1", SAVED)
    assert any(k.startswith(f"{tid}/@") for k in story["deck"]["lines"]), story["deck"]["lines"]
    session = _put("a14-presenter-saved", story)
    page, deck = _present_host(present_server, context, f"?session={session}")
    presenter = _open_presenter(page, context)
    _enter(page, deck, presenter, tid)
    assert _has_all(_say(presenter), builds[0]) == [], "build 0 keeps its own line"
    assert _next(presenter, deck) == (tid, 1)
    presenter.wait_for_function("(b) => document.getElementById('build').textContent === b",
                                arg=f"build 2 of {len(builds)}")
    assert _norm(_say(presenter)) == SAVED, "build 1 reads the saved line"
    assert _next(presenter, deck) == (tid, 2)
    presenter.wait_for_function("(b) => document.getElementById('build').textContent === b",
                                arg=f"build 3 of {len(builds)}")
    assert _has_all(_say(presenter), builds[2]) == [] and SAVED not in _say(presenter)
