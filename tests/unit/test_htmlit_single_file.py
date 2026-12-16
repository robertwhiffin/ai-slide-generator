"""Save as HTML is ONE file with the presenter inside (Morgan's Requirement 1, 2026-12-09; plan Task 1).

Today's download is ``deck.html``; its Present opens a sibling ``deck_presenter.html`` that is not there. The single
file is the Tellr deck with three changes, and nothing else:

* a person's own lines (``deck.lines``) are written into the HTML (:func:`htmlit_deck.bake_lines`), the way the kit's
  ``applyLine`` would set them at boot, because on ``file://`` no host applies the ``tellr-lines`` block;
* its ``data-notes-url="deck_presenter.html"`` is gone, so the deck's Present opens this same file;
* the one ``'__TELLR_PRESENTER_B64__'`` is the base64 of the presenter build, which the head script swaps in.

What is pinned here:

* The Tellr deck (``render(story, "deck.html")``) holds the placeholder exactly once, in its head, and keeps
  ``data-notes-url="deck_presenter.html"``, so Tellr's Present path is unchanged.
* ``single_file_html``: no ``data-notes-url``, no placeholder; the one base64 run decodes to exactly the presenter
  build; every topic is still there; the file is otherwise exactly the baked deck.
* ``bake_lines`` sets exactly the element the kit's ``lineTarget`` picks, inserting a missing attribute, escapes every
  value, replaces every ``<p>`` inside ``aside.notes`` (nested ones too) and keeps the aside's other children; a blank
  value, an id the deck lacks, and a build above the topic's last are skipped; no value lands in another topic.
* ``single_file_html`` raises ``ValueError`` when the placeholder or the attribute is missing or doubled.
* ``render(story, SINGLE_FILE_NAME)`` builds once per story, in the same cache as the other files, and never recurses
  (the plan's Addendum 2, PLAN-CORRECTIONS 1).
* ``GET /api/sessions/{id}/htmlit/deck_single_file.html``: 200, the page policy, ``no-store``; ``CAN_VIEW``; no story is
  a 404; a story the kit rejects gets the fallback page.

New names are read inside each test, so each test reports its own reason while they do not exist yet.

SABOTAGE (for the reviewer):
  - build the single file inside ``_build_all``                    -> the cache test RED (RecursionError).
  - drop ``bake_lines`` from ``single_file_html``                    -> the baked single-file test RED.
  - leave ``data-notes-url`` in, or base64 the deck not the presenter -> the single-file shape test RED.
  - set ``data-say`` on the first ``.step[data-b=n]`` ignoring ``[data-say]`` -> the real-deck bake test RED (intro/1).
  - remove only direct ``<p>`` children of the notes                 -> the nested-notes bake test RED.
  - skip a target that lacks the attribute                          -> the insert bake test RED.
  - write the value without escaping                                 -> the escape test RED.
  - search the whole deck, not the topic's section                   -> the other-topic bake test RED.
"""
from __future__ import annotations

import base64
import copy
import html
import json
import pathlib
import re
from html.parser import HTMLParser

import pytest
from fastapi import HTTPException

from src.database.models.profile_contributor import PermissionLevel
from src.services import htmlit_deck
from tests.unit.test_generation_rollback import (  # noqa: F401  (fixtures)
    OWNER,
    _no_request_id_in_context,
    env,
)
from tests.unit.test_htmlit_routes import (
    FALLBACK,
    PAGE_CSP,
    _AppClient,
    _assert_a_safe_404,
    _assert_no_marker,
)

FIX = pathlib.Path(__file__).parent / "fixtures" / "htmlit_stories"
DEMO = json.loads((FIX / "demo_example.json").read_text())  # 10 topics
POV = json.loads((FIX / "pov_example.json").read_text())  # 9 topics
STORIES = [pytest.param(DEMO, id="demo"), pytest.param(POV, id="pov")]
# Task 17a: the bake tests read lines on intro's builds, which builds level Medium (the default) shows whole, so they
# pin their stories to level On, html-it's own builds. Medium's own line rules are in test_htmlit_builds_medium.py.
_ON = {"level": "on"}
DEMO_ON = dict(DEMO, deck=dict(DEMO["deck"], builds=_ON))
POV_ON = dict(POV, deck=dict(POV["deck"], builds=_ON))
ON_STORIES = [pytest.param(DEMO_ON, id="demo"), pytest.param(POV_ON, id="pov")]

NAME = "deck_single_file.html"
PLACEHOLDER = "__TELLR_PRESENTER_B64__"
NOTES_URL = 'data-notes-url="deck_presenter.html"'
B64_RUN = re.compile(r"TELLR_PRESENTER_B64\s*=\s*'([^']*)'")
NASTY = '<b>x</b> & "q"'


@pytest.fixture(autouse=True)
def _fresh_cache():
    htmlit_deck.clear_build_cache()
    yield
    htmlit_deck.clear_build_cache()


def _deck(story) -> str:
    return htmlit_deck.render(story, "deck.html")


def _presenter() -> str:
    return htmlit_deck.render({}, htmlit_deck.PRESENTER_NAME)


def _b64(text: str) -> str:
    return base64.b64encode(text.encode("utf-8")).decode("ascii")


def _with_lines(story, found: dict) -> dict:
    out = copy.deepcopy(story)
    out.setdefault("deck", {})["lines"] = dict(found)
    return out


# ---------------------------------------------------------------------------
# A page as a list of parse events, so a check never depends on how the HTML is spelled
# ---------------------------------------------------------------------------
class _Events(HTMLParser):
    """Start tags (with their attributes, entities decoded), end tags, comments and text, with adjacent text joined
    and whitespace-only text dropped."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out: list = []

    def handle_starttag(self, tag, attrs):
        self.out.append(["start", tag, dict(attrs)])

    def handle_startendtag(self, tag, attrs):
        self.out.append(["start", tag, dict(attrs)])
        self.out.append(["end", tag])

    def handle_endtag(self, tag):
        self.out.append(["end", tag])

    def handle_data(self, data):
        if self.out and self.out[-1][0] == "data":
            self.out[-1][1] += data
        else:
            self.out.append(["data", data])

    def handle_comment(self, data):
        self.out.append(["comment", data])

    def handle_decl(self, decl):
        self.out.append(["decl", decl])


def _events(page: str) -> list:
    p = _Events()
    p.feed(page)
    p.close()
    return [e for e in p.out if not (e[0] == "data" and not e[1].strip())]


def _span(events: list, start: int) -> int:
    """The index of the end event that closes the element opened at *start*."""
    tag, depth = events[start][1], 0
    for i in range(start, len(events)):
        if events[i][0] == "start" and events[i][1] == tag:
            depth += 1
        elif events[i][0] == "end" and events[i][1] == tag:
            depth -= 1
            if depth == 0:
                return i
    raise AssertionError(f"<{tag}> at event {start} never closes")


def _section(events: list, tid: str) -> tuple:
    for i, e in enumerate(events):
        if e[0] == "start" and e[1] == "section" and e[2].get("data-slide-id") == tid:
            return i, _span(events, i)
    raise AssertionError(f"no topic {tid!r}")


def _classes(attrs: dict) -> list:
    return (attrs.get("class") or "").split()


def _expect_line(events: list, line_id: str, value: str) -> list:
    """*events* with one line set where the kit's ``lineTarget`` and ``applyLine`` would set it (read in
    DEMO_DECK.html's host block). A target the kit would not find leaves the events as they are."""
    out = copy.deepcopy(events)
    tid, part = line_id.rsplit("/", 1)
    if not value.strip():
        return out
    try:
        a, z = _section(out, tid)
    except AssertionError:
        return out
    if part in ("settled", "whole"):
        out[a][2][f"data-{part}-say"] = value
        return out
    if part == "notes":
        aside = next((i for i in range(a, z) if out[i][0] == "start" and "notes" in _classes(out[i][2])), None)
        if aside is None:
            return out
        end = _span(out, aside)
        kept, i = [], aside + 1
        while i < end:
            if out[i][0] == "start" and out[i][1] == "p":
                i = _span(out, i) + 1
                continue
            kept.append(out[i])
            i += 1
        paras = [p.strip() for p in re.split(r"\n\s*\n", value) if p.strip()]
        added = [x for p in paras for x in (["start", "p", {}], ["data", p], ["end", "p"])]
        return out[: aside + 1] + kept + added + out[end:]
    steps = [i for i in range(a, z) if out[i][0] == "start" and out[i][2].get("data-b") == part
             and "step" in _classes(out[i][2])]
    said = [i for i in steps if "data-say" in out[i][2]]
    target = (said or steps or [None])[0]
    if target is not None:
        out[target][2]["data-say"] = value
    return out


def _expect(events: list, found: dict) -> list:
    for line_id, value in found.items():
        events = _expect_line(events, line_id, value)
    return events


def _as_single_file(events: list, presenter_b64: str) -> list:
    """What the single file's events are for a deck's events: no ``data-notes-url``, the placeholder filled."""
    out = copy.deepcopy(events)
    for e in out:
        if e[0] == "start" and e[2].get("data-notes-url") == "deck_presenter.html":
            del e[2]["data-notes-url"]
        elif e[0] == "data":
            e[1] = e[1].replace(f"'{PLACEHOLDER}'", f"'{presenter_b64}'")
    return out


# ---------------------------------------------------------------------------
# The names
# ---------------------------------------------------------------------------
def test_the_single_file_has_its_name_and_placeholder_and_is_one_of_the_files():
    assert htmlit_deck.SINGLE_FILE_NAME == NAME
    assert htmlit_deck.PRESENTER_B64_PLACEHOLDER == PLACEHOLDER
    assert NAME in htmlit_deck.FILES


# ---------------------------------------------------------------------------
# The Tellr deck keeps its Present path
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("story", STORIES)
def test_the_tellr_deck_holds_the_placeholder_once_in_its_head_and_keeps_its_presenter_file(story):
    deck = _deck(story)
    assert deck.count(PLACEHOLDER) == 1, "the single_file_presenter patch writes the placeholder exactly once"
    assert deck.count(f"'{PLACEHOLDER}'") == 1
    assert [m.group(1) for m in B64_RUN.finditer(deck)] == [PLACEHOLDER]
    # The swap must run before the deck's body parses: the placeholder sits in a head script.
    head_end = deck.index("</head>")
    assert deck.index(PLACEHOLDER) < head_end
    assert deck.index(PLACEHOLDER) < deck.index("document.documentElement.classList.add('js');")
    assert deck.count(NOTES_URL) == 1, "Tellr's Present opens the sibling presenter file, as before"


# ---------------------------------------------------------------------------
# The single file
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("story", STORIES)
def test_the_single_file_carries_the_presenter_and_no_presenter_file(story):
    single = htmlit_deck.single_file_html(story)
    presenter = _presenter()
    # no element carries the attribute (the deck's own script still names it, to read it)
    assert NOTES_URL not in single
    assert not [e for e in _events(single) if e[0] == "start" and "data-notes-url" in e[2]]
    assert PLACEHOLDER not in single
    runs = [m.group(1) for m in B64_RUN.finditer(single)]
    assert len(runs) == 1, f"one base64 run is assigned to TELLR_PRESENTER_B64, found {len(runs)}"
    assert re.fullmatch(r"[A-Za-z0-9+/=]+", runs[0]), "the swap only runs on a base64 value"
    assert base64.b64decode(runs[0], validate=True).decode("utf-8") == presenter
    # every topic is still in the file, in order
    assert [t.id for t in htmlit_deck.topics_from_deck(single)] == [t.id for t in htmlit_deck.topics(story)]


@pytest.mark.parametrize("story", STORIES)
def test_the_single_file_is_the_tellr_deck_with_only_the_three_changes(story):
    found = {
        "intro/1": "MK-INTRO-ONE: a person's own line for the second build.",
        "intro/settled": "MK-INTRO-SETTLED: the settled line.",
    }
    story = _with_lines(story, found)
    single = htmlit_deck.single_file_html(story)
    # Task 17b S10: Medium shows intro whole, so its one line (settled, as there is no whole line) is both.
    baked = {**found, "intro/whole": found["intro/settled"]}
    expected = _as_single_file(_expect(_events(_deck(story)), baked), _b64(_presenter()))
    assert _events(single) == expected


def test_render_serves_the_single_file():
    assert htmlit_deck.render(DEMO, htmlit_deck.SINGLE_FILE_NAME) == htmlit_deck.single_file_html(DEMO)


# ---------------------------------------------------------------------------
# A person's lines, baked in
# ---------------------------------------------------------------------------
REAL_LINES = {
    # intro's build 1 has two steps: the first has no data-say, the second has one. The kit picks the second.
    "intro/1": "MK-INTRO-ONE: the second build, read aloud.",
    "intro/settled": "MK-INTRO-SETTLED: the settled view.\nWith a second line.",
    "intro/whole": "MK-INTRO-WHOLE: the slide shown whole.",
    "intro/notes": "MK-NOTE one.\n\n  MK-NOTE two, trimmed.  \n\n\n",
    # the title topic has no data-whole-say yet: the attribute is inserted
    "title/whole": "MK-TITLE-WHOLE: inserted.",
    "big-picture/0": "MK-BIG-ZERO: the first build.",
}


def test_the_real_deck_has_the_shapes_these_bake_tests_need():
    """Fixture drift guard for the next test: intro/1's first step has no data-say and a later one does, and the
    title topic has no data-whole-say."""
    ev = _events(_deck(DEMO_ON))
    a, z = _section(ev, "intro")
    ones = [ev[i][2] for i in range(a, z) if ev[i][0] == "start" and ev[i][2].get("data-b") == "1"
            and "step" in _classes(ev[i][2])]
    assert len(ones) >= 2 and "data-say" not in ones[0] and any("data-say" in s for s in ones[1:])
    a, _ = _section(ev, "title")
    assert "data-whole-say" not in ev[a][2]
    assert set(REAL_LINES) <= htmlit_deck.line_ids(_deck(DEMO_ON))


def test_bake_lines_sets_each_line_where_the_kit_would_and_nothing_else():
    deck = _deck(DEMO_ON)
    baked = htmlit_deck.bake_lines(deck, REAL_LINES)
    assert _events(baked) == _expect(_events(deck), REAL_LINES)
    # read back the way Tellr reads a built deck
    by_id = {t.id: t for t in htmlit_deck.topics_from_deck(baked)}
    assert by_id["intro"].settled_say == REAL_LINES["intro/settled"]
    assert by_id["intro"].whole_say == REAL_LINES["intro/whole"]
    assert by_id["title"].whole_say == REAL_LINES["title/whole"]


@pytest.mark.parametrize("story", ON_STORIES)
def test_the_single_file_shows_a_person_s_lines(story):
    story = _with_lines(story, REAL_LINES)
    single = htmlit_deck.single_file_html(story)
    ev = _events(single)
    a, z = _section(ev, "intro")
    assert ev[a][2]["data-settled-say"] == REAL_LINES["intro/settled"]
    assert ev[a][2]["data-whole-say"] == REAL_LINES["intro/whole"]
    ones = [i for i in range(a, z) if ev[i][0] == "start" and ev[i][2].get("data-b") == "1"
            and "step" in _classes(ev[i][2])]
    first_with_say = next(i for i in ones if "data-say" in ev[i][2])
    assert ev[first_with_say][2]["data-say"] == REAL_LINES["intro/1"]
    aside = next(i for i in range(a, z) if ev[i][0] == "start" and "notes" in _classes(ev[i][2]))
    end = _span(ev, aside)
    paras = [ev[i + 1][1] for i in range(aside, end) if ev[i][0] == "start" and ev[i][1] == "p"]
    assert paras == ["MK-NOTE one.", "MK-NOTE two, trimmed."]
    t, _ = _section(ev, "title")
    assert ev[t][2]["data-whole-say"] == REAL_LINES["title/whole"]
    # Task 17b S10: the title topic is whole at every level, so its whole line is its settled line too.
    assert ev[t][2]["data-settled-say"] == REAL_LINES["title/whole"]
    baked = {**REAL_LINES, "title/settled": REAL_LINES["title/whole"]}
    assert _events(single) == _as_single_file(_expect(_events(_deck(story)), baked), _b64(_presenter()))


def test_a_line_with_markup_is_escaped_and_never_becomes_markup():
    deck = _deck(DEMO_ON)
    found = {"intro/settled": NASTY, "intro/0": NASTY, "intro/notes": NASTY + "\n\n" + NASTY}
    baked = htmlit_deck.bake_lines(deck, found)
    escaped = html.escape(NASTY, quote=True)
    assert f'data-settled-say="{escaped}"' in baked
    assert f'data-say="{escaped}"' in baked
    assert baked.count("<b>x</b>") == deck.count("<b>x</b>"), "a line's markup reached the page unescaped"
    ev = _events(baked)
    assert ev == _expect(_events(deck), found)
    a, z = _section(ev, "intro")
    aside = next(i for i in range(a, z) if ev[i][0] == "start" and "notes" in _classes(ev[i][2]))
    end = _span(ev, aside)
    inside = ev[aside:end]
    assert not [e for e in inside if e[0] == "start" and e[1] == "b"], "a line's markup became an element"
    assert [ev[i + 1][1] for i in range(aside, end) if ev[i][0] == "start" and ev[i][1] == "p"] == [NASTY, NASTY]
    assert ev[a][2]["data-settled-say"] == NASTY


@pytest.mark.parametrize("found", [
    {"nope/settled": "MK-NO-SUCH-TOPIC"},
    {"title/0": "MK-TITLE-HAS-NO-BUILDS"},
    {"intro/9": "MK-ABOVE-THE-LAST-BUILD"},
    {"intro/bogus": "MK-NOT-A-LINE-ID"},
    {"intro/settled": "   \n\t  "},
    {"intro/notes": "  \n\n  "},
], ids=["no-topic", "no-builds", "above-last-build", "not-an-id", "blank-attribute", "blank-notes"])
def test_a_line_the_deck_lacks_or_a_blank_one_changes_nothing(found):
    deck = _deck(DEMO)
    assert htmlit_deck.bake_lines(deck, found) == deck


def test_no_lines_return_the_deck_unchanged():
    deck = _deck(DEMO)
    assert htmlit_deck.bake_lines(deck, {}) == deck


# A small deck with the edge shapes the real one does not have.
SMALL = """<!doctype html><html><head><title>t</title></head><body>
<div class="deck" id="deck" data-notes-url="deck_presenter.html">
<section class="slide" data-slide-id="one" aria-label="One">
  <h1>One</h1>
  <div class="chip" data-b="0" data-say="MK-CHIP: not a step">chip</div>
  <div class="step" data-b="0">first build, no line yet</div>
  <div class="step fade" data-b="1" data-say="kit line one">second</div>
  <span class="tag" data-b="4">not a step</span>
  <aside class="notes"><h2>Notes head</h2><div class="box"><p>nested para</p><span>kept span</span></div><p class="x">top para</p></aside>
</section>
<section class="slide" data-slide-id="two" aria-label="Two" data-settled-say="two settled">
  <h1>Two</h1>
  <div class="step" data-b="0" data-say="two zero">x</div>
  <div class="step" data-b="1" data-say="two one">y</div>
  <aside class="notes"><p>two notes</p></aside>
</section>
</div></body></html>
"""


def test_a_target_without_its_attribute_gets_it_inserted():
    found = {"one/0": "MK-ONE-ZERO", "one/settled": "MK-ONE-SETTLED", "one/whole": "MK-ONE-WHOLE"}
    baked = htmlit_deck.bake_lines(SMALL, found)
    ev = _events(baked)
    assert ev == _expect(_events(SMALL), found)
    a, z = _section(ev, "one")
    assert ev[a][2]["data-settled-say"] == "MK-ONE-SETTLED" and ev[a][2]["data-whole-say"] == "MK-ONE-WHOLE"
    step0 = next(ev[i][2] for i in range(a, z) if ev[i][0] == "start" and ev[i][2].get("class") == "step"
                 and ev[i][2].get("data-b") == "0")
    assert step0["data-say"] == "MK-ONE-ZERO"
    chip = next(ev[i][2] for i in range(a, z) if ev[i][0] == "start" and ev[i][2].get("class") == "chip")
    assert chip["data-say"] == "MK-CHIP: not a step", "an element that is not a .step is never a build"


def test_notes_replace_every_paragraph_inside_the_aside_and_keep_its_other_children():
    baked = htmlit_deck.bake_lines(SMALL, {"one/notes": "MK-N1\n\nMK-N2"})
    ev = _events(baked)
    assert ev == _expect(_events(SMALL), {"one/notes": "MK-N1\n\nMK-N2"})
    a, z = _section(ev, "one")
    aside = next(i for i in range(a, z) if ev[i][0] == "start" and ev[i][1] == "aside")
    inside = ev[aside:_span(ev, aside) + 1]
    texts = [e[1] for e in inside if e[0] == "data"]
    assert "nested para" not in texts and "top para" not in texts
    assert texts == ["Notes head", "kept span", "MK-N1", "MK-N2"]
    assert [e[1] for e in inside if e[0] == "start"] == ["aside", "h2", "div", "span", "p", "p"]
    # the other topic's notes are untouched
    b, y = _section(ev, "two")
    assert [e[1] for e in ev[b:y] if e[0] == "data"] == ["Two", "x", "y", "two notes"]


def test_a_value_never_lands_in_another_topic():
    found = {"one/1": "MK-ONE-ONE", "two/settled": "MK-TWO-SETTLED", "two/0": "MK-TWO-ZERO"}
    baked = htmlit_deck.bake_lines(SMALL, found)
    ev = _events(baked)
    assert ev == _expect(_events(SMALL), found)
    a, z = _section(ev, "one")
    b, y = _section(ev, "two")
    one = json.dumps(ev[a:z + 1])
    two = json.dumps(ev[b:y + 1])
    assert "MK-TWO" not in one and "MK-ONE" not in two
    # one's builds 0 and 1 kept the first .step of build 0 and changed only build 1
    assert "first build, no line yet" in one and "kit line one" not in one


def test_a_build_above_the_topic_s_last_or_on_a_non_step_is_skipped():
    for found in ({"one/2": "MK-ABOVE"}, {"one/4": "MK-ON-A-TAG"}):
        assert htmlit_deck.bake_lines(SMALL, found) == SMALL, found


# ---------------------------------------------------------------------------
# A doctored deck: the placeholder or the attribute missing or doubled
# ---------------------------------------------------------------------------
def _doctored(deck: str, case: str) -> str:
    quoted = f"'{PLACEHOLDER}'"
    if case == "placeholder-missing":
        return deck.replace(quoted, "''")
    if case == "placeholder-doubled":
        return deck.replace("</head>", f"<script>var TELLR_SECOND = {quoted};</script></head>", 1)
    if case == "attribute-missing":
        return deck.replace(" " + NOTES_URL, "")
    if case == "attribute-doubled":
        return deck.replace("</body>", f"<div {NOTES_URL}></div></body>", 1)
    raise AssertionError(case)


@pytest.mark.parametrize("case", ["placeholder-missing", "placeholder-doubled", "attribute-missing",
                                  "attribute-doubled"])
def test_the_single_file_refuses_a_deck_without_exactly_one_placeholder_and_attribute(case, monkeypatch):
    deck = _deck(DEMO)
    assert deck.count(f"'{PLACEHOLDER}'") == 1 and deck.count(NOTES_URL) == 1, "the Tellr deck is not patched yet"
    bad = _doctored(deck, case)
    assert bad != deck
    real = htmlit_deck.render
    served: list = []

    def fake(story, which):
        served.append(which)
        return bad if which == "deck.html" else real(story, which)

    monkeypatch.setattr(htmlit_deck, "render", fake)
    with pytest.raises(ValueError):
        htmlit_deck.single_file_html(DEMO)
    assert "deck.html" in served, "single_file_html starts from render(story, 'deck.html')"


def test_the_same_path_builds_from_an_undoctored_deck(monkeypatch):
    """Positive control for the refusals above: the same monkeypatched path succeeds on the real deck."""
    deck = _deck(DEMO)
    real = htmlit_deck.render
    monkeypatch.setattr(htmlit_deck, "render", lambda s, w: deck if w == "deck.html" else real(s, w))
    single = htmlit_deck.single_file_html(DEMO)
    assert not [e for e in _events(single) if e[0] == "start" and "data-notes-url" in e[2]]
    assert PLACEHOLDER not in single


# ---------------------------------------------------------------------------
# The cache: once per story, never recursing (Addendum 2, PLAN-CORRECTIONS 1)
# ---------------------------------------------------------------------------
def test_the_single_file_builds_once_per_story_and_never_recurses(monkeypatch):
    name = htmlit_deck.SINGLE_FILE_NAME
    real_single = htmlit_deck.single_file_html
    real_build = htmlit_deck._build_all
    calls = {"single": 0, "build": 0, "depth": 0, "deepest": 0, "inner_single_render": 0}
    real_render = htmlit_deck.render

    def single(story):
        calls["single"] += 1
        calls["depth"] += 1
        calls["deepest"] = max(calls["deepest"], calls["depth"])
        try:
            return real_single(story)
        finally:
            calls["depth"] -= 1

    def build(story):
        calls["build"] += 1
        return real_build(story)

    def render(story, which):
        if which == name and calls["depth"]:
            calls["inner_single_render"] += 1
        return real_render(story, which)

    monkeypatch.setattr(htmlit_deck, "single_file_html", single)
    monkeypatch.setattr(htmlit_deck, "_build_all", build)
    monkeypatch.setattr(htmlit_deck, "render", render)

    first = htmlit_deck.render(DEMO, name)
    assert calls["single"] == 1 and calls["deepest"] == 1
    assert calls["inner_single_render"] == 0, "single_file_html asked render for the single file"
    assert calls["build"] == 1, "the deck and runbook are built once, the single file reuses the cached deck"
    second = htmlit_deck.render(DEMO, name)
    assert second == first
    assert calls["single"] == 1 and calls["build"] == 1, "the second request built again"
    # the same cache entry as the deck and runbook, under the single file's name
    with htmlit_deck._cache_lock:
        entry = htmlit_deck._cache[htmlit_deck._key(DEMO)]
    assert entry[name] == first and "deck.html" in entry and "runbook.html" in entry
    # the deck and runbook still come from the cache
    htmlit_deck.render(DEMO, "deck.html")
    htmlit_deck.render(DEMO, "runbook.html")
    assert calls["build"] == 1
    # a different story is its own entry; clearing the cache builds again
    htmlit_deck.render(POV, name)
    assert calls["single"] == 2
    htmlit_deck.clear_build_cache()
    assert htmlit_deck.render(DEMO, name) == first
    assert calls["single"] == 3


def test_the_single_file_follows_a_person_s_new_line():
    """A saved line is a new story, so the single file is a new build that shows it."""
    before = htmlit_deck.render(DEMO, htmlit_deck.SINGLE_FILE_NAME)
    story = _with_lines(DEMO, {"intro/whole": "MK-NEW-WHOLE"})
    after = htmlit_deck.render(story, htmlit_deck.SINGLE_FILE_NAME)
    assert after != before
    assert {t.id: t for t in htmlit_deck.topics_from_deck(after)}["intro"].whole_say == "MK-NEW-WHOLE"


def test_a_story_the_kit_rejects_raises_value_error_for_the_single_file():
    with pytest.raises(ValueError):
        htmlit_deck.render({"title": "MK-OLD-STORY", "mode": "demo"}, htmlit_deck.SINGLE_FILE_NAME)


# ---------------------------------------------------------------------------
# The route
# ---------------------------------------------------------------------------
@pytest.fixture
def app_client(env, monkeypatch):  # noqa: F811
    htmlit_deck.clear_build_cache()
    yield _AppClient(env, monkeypatch)
    htmlit_deck.clear_build_cache()


def test_the_route_serves_the_single_file_under_the_page_policy(app_client):
    app_client.store(POV)
    r = app_client.get_file(NAME)
    assert r.status_code == 200, r.text[:200]
    assert r.headers["content-type"].startswith("text/html")
    assert r.headers["Content-Security-Policy"] == PAGE_CSP
    assert r.headers["X-Frame-Options"] == "SAMEORIGIN"
    assert r.headers["Referrer-Policy"] == "no-referrer"
    assert r.headers["Cache-Control"] == "no-store"
    assert r.headers["X-Content-Type-Options"] == "nosniff"
    _assert_no_marker(r)
    assert r.text == htmlit_deck.render(POV, htmlit_deck.SINGLE_FILE_NAME)
    run = B64_RUN.search(r.text).group(1)
    assert base64.b64decode(run).decode("utf-8") == _presenter()
    assert app_client.permission_calls == [(app_client.sid, PermissionLevel.CAN_VIEW)]


def test_the_route_serves_a_person_s_lines_in_the_single_file(app_client):
    story = _with_lines(POV, {"intro/settled": "MK-ROUTE-SETTLED"})
    app_client.store(story)
    r = app_client.get_file(NAME)
    assert r.status_code == 200
    assert {t.id: t for t in htmlit_deck.topics_from_deck(r.text)}["intro"].settled_say == "MK-ROUTE-SETTLED"


def test_a_contributor_session_downloads_the_owner_s_single_file(app_client):
    app_client.store(POV)
    contrib = app_client.env.contributor(app_client.sid)
    r = app_client.get_file(NAME, sid=contrib)
    assert r.status_code == 200
    assert r.text == htmlit_deck.render(POV, htmlit_deck.SINGLE_FILE_NAME)


def test_the_single_file_needs_view_permission_and_never_reaches_the_story_without_it(app_client, monkeypatch):
    app_client.store(POV)
    loads: list = []
    real_load = htmlit_deck.load
    monkeypatch.setattr(htmlit_deck, "load", lambda s: loads.append(s) or real_load(s))

    def deny(session_id, min_permission):
        raise HTTPException(status_code=403, detail="no")

    monkeypatch.setattr("src.api.routes.sessions._check_deck_permission_for_session", deny)
    r = app_client.get_file(NAME)
    assert r.status_code == 403
    assert loads == []
    assert POV["title"] not in r.text
    _assert_no_marker(r)


def test_no_story_is_a_safe_404_for_the_single_file(app_client):
    _assert_a_safe_404(app_client.get_file(NAME))
    # positive control: the same session serves it once a story is stored
    app_client.store(POV)
    assert app_client.get_file(NAME).status_code == 200


def test_a_story_the_kit_rejects_gets_the_fallback_page_as_the_single_file(app_client):
    app_client.store({"title": "MK-OLD-STORY", "mode": "demo"})
    r = app_client.get_file(NAME)
    assert r.status_code == 200
    assert FALLBACK in r.text
    assert r.headers["Content-Security-Policy"] == PAGE_CSP
    assert r.headers["Cache-Control"] == "no-store"
    _assert_no_marker(r)


# ---------------------------------------------------------------------------
# Task 2b (Morgan, 2026-12-10): the presenter inside the single file has the Builds on/off toggle
# ---------------------------------------------------------------------------
def _task_2b_patch(name):
    from tests.unit.test_htmlit_kit_patches import _patch_module

    return _patch_module(name)


@pytest.mark.parametrize("story", STORIES)
def test_the_single_file_s_presenter_has_the_builds_toggle_and_its_deck_keeps_the_kit_s_own(story):
    """Save as HTML is unchanged (brief item 7): the file keeps the kit's own Builds button, and its embedded presenter
    is the patched template, so it carries presenter_builds' block (the #buildsBtn toggle); the deck half
    (builds_toggle) is in the file too, since the single file starts from deck.html."""
    presenter_builds = _task_2b_patch("presenter_builds")
    builds_toggle = _task_2b_patch("builds_toggle")
    single = htmlit_deck.single_file_html(story)
    runs = [m.group(1) for m in B64_RUN.finditer(single)]
    assert len(runs) == 1
    embedded = base64.b64decode(runs[0], validate=True).decode("utf-8")
    assert embedded.count(presenter_builds.MARKER) == 1
    assert embedded.count(presenter_builds.NEW) == 1
    assert "buildsBtn" in presenter_builds.NEW
    # the deck half, once, and the kit's own Builds button, unchanged
    assert single.count(builds_toggle.MARKER) == 1
    assert [e for e in _events(single) if e[0] == "start" and e[2].get("id") == "btnBuilds"], "the kit's own Builds"
