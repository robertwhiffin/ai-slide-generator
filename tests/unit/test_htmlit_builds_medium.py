# ruff: noqa: F811 — fixtures are imported, then requested by name.
"""Task 17a: builds Medium, On and Off in the story, the builder and the checks (Morgan, 2026-12-14).

The brief is ``TASK-17-builds-medium.md`` (section "Task 17a", Behaviour 1 to 10, Morgan's answers); the binding
mechanics are the supervisor's ``task-17a-constraints.md`` (C1 to C7). What is pinned here:

* **The kit patch** ``builds_level.py`` on ``build_demo_deck.py`` (C2, C3): ``builds_choice`` one case per rule; the
  built deck per level on the POV and demo worked examples. On is html-it's own deck (``_html_it_build``) with
  ``data-builds-level="on"`` on ``<body>``. Off lands every topic whole. Medium lands every topic not in
  ``deck.builds.topics`` whole and merges each listed topic to exactly builds 0 and 1 by C3's split, one said step per
  build carrying the joined script. A whole topic has no ``data-b`` and its ``data-settled-say`` is its
  ``data-whole-say``. Nothing else in the deck changes, so every child-index path id stays put (Behaviour 10).
* **Tellr** (C1, C4, C6): ``builds_level``, ``on_deck``, ``with_builds`` and its exact reply lines; line ids checked
  against the On deck (Behaviour 7); one line on a whole topic (Behaviour 8); whole-slide gaps from the On deck; the
  Story view round trip (Behaviour 9).
* **The story writer and the prompt** (C5): the six ``WRITE_RULES`` lines and the ``REVISE_RULES`` sentence; the reply
  lists the corrections last and the model call count is unchanged; a revise that drops the field keeps the stored one.

The browser half is ``test_htmlit_builds_medium_browser.py``. The kit patch's own source tests (idempotent, refuses a
moved anchor, in the sync and the README) are in ``test_htmlit_kit_patches.py``.

New symbols are read off ``htmlit_deck`` and the kit inside each test, so a missing one fails that test, not the
module. Build steps are 0-based: ``data-b="0"`` is "build 1".
"""
from __future__ import annotations

import copy
import json
import pathlib
import re

import pytest

from src.services import htmlit_deck
from src.services.graph.state import scoped
from tests.unit.test_generation_rollback import (  # noqa: F401  (fixtures)
    OWNER,
    _no_request_id_in_context,
    env,
)
from tests.unit.test_htmlit_story_edit import app_client  # noqa: F401  (fixture)
from tests.unit.test_htmlit_story_writer import (  # noqa: F401  (fixtures and reply helpers)
    _revised,
    _wrote,
    architect_harness,
    graph_env,
    graph_env_threadsafe,
    writer_env,
)

FIX = pathlib.Path(__file__).parent / "fixtures" / "htmlit_stories"
POV = json.loads((FIX / "pov_example.json").read_text())        # 9 topics, a whole-slide script on every built one
DEMO = json.loads((FIX / "demo_example.json").read_text())      # 10 topics, story cards and five acts
NO_WS = json.loads((FIX / "no_whole_say.json").read_text())     # POV with no deck.whole_say at all
STORY_URL = "/api/slides/htmlit/story"

# The topics that have builds in the On deck (html-it 0.5.3's own sequence), in deck order.
POV_ON_BUILT = ["big-picture", "intro", "story", "one-decision", "platform", "phases", "close"]
DEMO_ON_BUILT = ["big-picture", "intro", "story", "live-demo", "one-decision", "platform", "phases", "close"]
DEFAULT_PICK = ["big-picture", "story"]
MEDIUM_DEFAULT = {"level": "medium", "topics": DEFAULT_PICK}

# C3's merge on the worked examples: each step's merged build (by data-build-id), and each merged build made of more
# than one On build, with its steps in On build order (also DOM order here). The first step listed carries the joined
# script; the others lose data-say, data-caption and data-cue. A merged build of a single On build is left as it was.
_MERGED_COMMON = {
    "big-picture": ({"bp-system": 0, "bp-signal": 0, "bp-stakes": 1},
                    {0: ["bp-system", "bp-signal"]}),
    "one-decision": ({"decision": 0, "context": 1, "control": 1, "cost": 1, "choice": 1},
                     {1: ["context", "control", "cost", "choice"]}),
    "platform": ({"foundation": 0, "governance": 1, "context-layer": 1, "work": 1},
                 {1: ["governance", "context-layer", "work"]}),
}
POV_MERGED = dict(_MERGED_COMMON, story=(
    {"challenge": 0, "journey": 0, "resolution": 1, "evidence": 1},
    {0: ["challenge", "journey"], 1: ["resolution", "evidence"]}))
DEMO_MERGED = dict(_MERGED_COMMON, **{
    "story": ({"detail-1": 0, "detail-2": 0, "detail-3": 0, "detail-4": 1},
              {0: ["detail-1", "detail-2", "detail-3"]}),
    "live-demo": ({"act-1": 0, "act-2": 0, "act-3": 0, "act-4": 0, "act-5": 1},
                  {0: ["act-1", "act-2", "act-3", "act-4"]}),
})
SAID = ("data-say", "data-caption", "data-cue")

_TAG = re.compile(r"<[a-zA-Z][^>]*>")
_DATA_B = re.compile(r'\sdata-b="\d+"')


@pytest.fixture(autouse=True)
def _fresh_cache():
    htmlit_deck.clear_build_cache()
    yield
    htmlit_deck.clear_build_cache()


# --- helpers ---------------------------------------------------------------------------------------------------------


def _at(story: dict, builds) -> dict:
    """A copy of *story* with ``deck.builds`` set to *builds* (any value), or removed when *builds* is ``...``."""
    out = copy.deepcopy(story)
    deck = out.setdefault("deck", {})
    if builds is ...:
        deck.pop("builds", None)
    else:
        deck["builds"] = copy.deepcopy(builds)
    return out


def _with_builds_field(story: dict, value: dict) -> dict:
    """What a stored story is: *story* with exactly this effective ``deck.builds``."""
    return _at(story, value)


def _deck(story: dict) -> str:
    return htmlit_deck.render(story, "deck.html")


def _sections(deck_html: str) -> dict:
    return htmlit_deck.topic_sections(deck_html)


def _open_tag(section: str) -> str:
    return section[:section.index(">") + 1]


def _attr(tag: str, name: str):
    m = re.search(rf'\s{re.escape(name)}="([^"]*)"', tag)
    return m.group(1) if m else None


def _built(deck_html: str) -> list:
    """The topic ids whose section has any ``data-b``, in deck order."""
    return [sid for sid, sec in _sections(deck_html).items() if _DATA_B.search(sec)]


def _steps(section: str) -> dict:
    """Each tag of a section that carries a data-build-id, by that id (every build step has one)."""
    out = {}
    for tag in _TAG.findall(section):
        bid = _attr(tag, "data-build-id")
        if bid is not None:
            assert bid not in out, f"two tags carry data-build-id {bid!r}"
            out[bid] = tag
    return out


def _set(tag: str, name: str, value: str) -> str:
    assert _attr(tag, name) is not None, (tag, name)
    return re.sub(rf'(\s{re.escape(name)}=)"[^"]*"', lambda m: f'{m.group(1)}"{value}"', tag, count=1)


def _drop(tag: str, name: str) -> str:
    return re.sub(rf'\s{re.escape(name)}="[^"]*"', "", tag, count=1)


def _whole_section(on_section: str) -> str:
    """Behaviour 3 and C3 "Whole": the On section with every data-b removed and, when the section has a whole-slide
    script, its settled script set to exactly that attribute text. data-whole-say stays."""
    opening = _open_tag(on_section)
    rest = on_section[len(opening):]
    whole = _attr(opening, "data-whole-say")
    if whole is not None:
        opening = _set(opening, "data-settled-say", whole)
    return _DATA_B.sub("", opening + rest)


def _merged_section(on_section: str, merged) -> str:
    """C3 "Merge" with the worked examples' explicit plan: the On section with each step's data-b set to its merged
    build, and each multi-build merge's first step carrying the joined script (distinct values, On build order, one
    space) while the merge's other steps lose data-say, data-caption and data-cue."""
    new_b, joins = merged
    steps = _steps(on_section)
    on_b = {bid: int(_attr(tag, "data-b")) for bid, tag in steps.items() if _attr(tag, "data-b") is not None}
    assert set(on_b) == set(new_b), f"the plan names exactly the On steps: {sorted(on_b)}"
    want = {bid: _set(steps[bid], "data-b", str(b)) for bid, b in new_b.items()}
    for b, members in joins.items():
        assert len({on_b[m] for m in members}) > 1 and all(new_b[m] == b for m in members)
        assert sorted(members, key=lambda m: on_b[m]) == members
        for name in SAID:
            values = list(dict.fromkeys(v for v in (_attr(steps[m], name) for m in members) if v is not None))
            carriers = [m for m in members if _attr(steps[m], name) is not None]
            for i, m in enumerate(carriers):
                want[m] = _set(want[m], name, " ".join(values)) if i == 0 else _drop(want[m], name)
    out = on_section
    for bid in new_b:
        assert out.count(steps[bid]) == 1
        out = out.replace(steps[bid], want[bid], 1)
    return out


def _with_level_attr(deck_html: str, level: str) -> str:
    """*deck_html* with the level right after its first ``<body`` (the template's own tag; a later ``<body>`` sits in
    a script string)."""
    at = deck_html.index("<body")
    assert deck_html[at:at + 6] == "<body>"
    return deck_html[:at] + f'<body data-builds-level="{level}">' + deck_html[at + 6:]


def _expected_deck(story: dict, level: str, topics, merged) -> str:
    """The whole deck C3 asks for, made from the On deck topic by topic."""
    on = htmlit_deck.on_deck(story)
    out = on
    for sid, sec in _sections(on).items():
        if not _DATA_B.search(sec) or level == "on":
            continue
        if level == "medium" and sid in topics:
            new = _merged_section(sec, merged[sid])
        else:
            new = _whole_section(sec)
        assert out.count(sec) == 1
        out = out.replace(sec, new, 1)
    on_body = '<body data-builds-level="on">'
    assert out.count(on_body) == 1
    return out.replace(on_body, f'<body data-builds-level="{level}">', 1)


_BUILD_ATTRS = re.compile(r'\s(?:data-b|data-say|data-caption|data-cue|data-settled-say|data-builds-level)="[^"]*"')


def _structure(deck_html: str) -> str:
    """The deck with every attribute a builds level may touch removed: the same text at every level means the same
    elements in the same order with the same other attributes (Behaviour 10)."""
    return _BUILD_ATTRS.sub("", deck_html)


def _kit():
    return htmlit_deck.kit()["deck"]


def _notes(notes) -> list:
    """Notes as tuples of plain values (a list or tuple of ids compares as a list)."""
    return [tuple(list(x) if isinstance(x, (list, tuple)) else x for x in n) for n in notes]


# --- the built deck per level ------------------------------------------------------------------------------------------


@pytest.mark.parametrize("story, built", [(POV, POV_ON_BUILT), (DEMO, DEMO_ON_BUILT)], ids=["pov", "demo"])
def test_the_on_deck_builds_every_topic_html_it_builds_and_is_html_it_s_own_deck_but_for_the_body(story, built):
    on_story = _at(story, {"level": "on"})
    deck = _deck(on_story)
    assert _built(deck) == built
    own = _kit()._html_it_build(copy.deepcopy(on_story), htmlit_deck.PRESENTER_NAME)
    assert "data-builds-level" not in own
    assert deck == _with_level_attr(own, "on"), "On is html-it 0.5.3's deck with only the body attribute added"
    assert htmlit_deck.on_deck(story) == deck, "on_deck builds the story's deck.html at level On"
    assert htmlit_deck.on_deck(_at(story, {"level": "off", "topics": ["story"]})) == deck


@pytest.mark.parametrize("story, value, merged", [
    pytest.param(POV, ..., POV_MERGED, id="pov-no-field"),
    pytest.param(POV, {"level": "medium"}, POV_MERGED, id="pov-no-topics"),
    pytest.param(POV, {"level": "medium", "topics": ["story"]}, POV_MERGED, id="pov-story"),
    pytest.param(POV, {"level": "medium", "topics": ["one-decision", "platform"]}, POV_MERGED, id="pov-two-reveals"),
    pytest.param(POV, {"level": "medium", "topics": ["platform", "big-picture"]}, POV_MERGED, id="pov-listed-order"),
    pytest.param(DEMO, ..., DEMO_MERGED, id="demo-no-field"),
    pytest.param(DEMO, {"level": "medium", "topics": ["live-demo", "one-decision"]}, DEMO_MERGED, id="demo-acts"),
    pytest.param(DEMO, {"level": "medium", "topics": ["platform"]}, DEMO_MERGED, id="demo-platform"),
])
def test_medium_builds_only_the_chosen_topics_two_builds_each_and_lands_the_rest_whole(story, value, merged):
    stored = _at(story, value)
    chosen = DEFAULT_PICK if value is ... or "topics" not in value else value["topics"]
    deck = _deck(stored)
    assert re.search(r"<body[^>]*>", deck).group(0) == '<body data-builds-level="medium">'
    assert set(_built(deck)) == set(chosen), "builds only on the chosen topics"
    on_sections = _sections(htmlit_deck.on_deck(stored))
    for sid, sec in _sections(deck).items():
        values = {int(v) for v in re.findall(r'\sdata-b="(\d+)"', sec)}
        if sid in chosen:
            assert values == {0, 1}, f"{sid}: exactly builds 0 and 1"
            new_b, joins = merged[sid]
            steps = _steps(sec)
            assert {bid: int(_attr(steps[bid], "data-b")) for bid in new_b} == new_b, sid
            on_steps = _steps(on_sections[sid])
            for b, members in joins.items():
                for name in ("data-say", "data-caption"):
                    joined = " ".join(dict.fromkeys(_attr(on_steps[m], name) for m in members))
                    assert _attr(steps[members[0]], name) == joined, (sid, b, name)
                    for m in members[1:]:
                        assert _attr(steps[m], name) is None, (sid, m, name)
            for b in (0, 1):
                said = [bid for bid, b2 in new_b.items() if b2 == b and _attr(steps[bid], "data-say") is not None]
                assert len(said) == 1, f"{sid} build {b}: one said step, so the presenter reads one script"
        else:
            assert values == set(), f"{sid}: whole, no data-b"
            opening = _open_tag(sec)
            whole = _attr(opening, "data-whole-say")
            if sid in on_sections and _DATA_B.search(on_sections[sid]):
                assert whole is not None, f"{sid}: the fixture has a whole-slide script for every built topic"
                assert _attr(opening, "data-settled-say") == whole, f"{sid}: the settled script is the whole one"
            else:
                assert sec == on_sections[sid], f"{sid}: a topic with no builds in the On deck is unchanged"
    assert deck == _expected_deck(stored, "medium", chosen, merged)
    assert _structure(deck) == _structure(htmlit_deck.on_deck(stored)), "the same elements, in the same order"


def test_the_demo_acts_merge_their_cues_and_the_last_act_keeps_its_own():
    deck = _deck(_at(DEMO, {"level": "medium", "topics": ["live-demo"]}))
    on = _steps(_sections(htmlit_deck.on_deck(DEMO))["live-demo"])
    steps = _steps(_sections(deck)["live-demo"])
    cues = [_attr(on[f"act-{i}"], "data-cue") for i in range(1, 5)]
    assert all(cues), "every act carries a cue in the On deck"
    assert _attr(steps["act-1"], "data-cue") == " ".join(dict.fromkeys(cues))
    assert [_attr(steps[f"act-{i}"], "data-cue") for i in range(2, 5)] == [None, None, None]
    assert steps["act-5"] == _set(on["act-5"], "data-b", "1"), "a merged build of one On build is left as it was"


@pytest.mark.parametrize("story", [POV, DEMO], ids=["pov", "demo"])
def test_off_lands_every_topic_whole_and_the_deck_reports_no_builds(story):
    stored = _at(story, {"level": "off", "topics": ["story", "one-decision"]})
    deck = _deck(stored)
    assert re.search(r"<body[^>]*>", deck).group(0) == '<body data-builds-level="off">'
    assert _built(deck) == [] and not _DATA_B.search(deck)
    for sid, sec in _sections(deck).items():
        opening = _open_tag(sec)
        if _attr(opening, "data-whole-say") is not None:
            assert _attr(opening, "data-settled-say") == _attr(opening, "data-whole-say"), sid
    assert deck == _expected_deck(stored, "off", [], {})
    assert _structure(deck) == _structure(htmlit_deck.on_deck(stored))


def test_a_whole_topic_without_a_whole_slide_script_keeps_its_settled_script():
    stored = _at(NO_WS, {"level": "off"})
    deck, on = _deck(stored), htmlit_deck.on_deck(stored)
    for sid, sec in _sections(deck).items():
        opening, on_opening = _open_tag(sec), _open_tag(_sections(on)[sid])
        assert _attr(opening, "data-whole-say") is None
        assert _attr(opening, "data-settled-say") == _attr(on_opening, "data-settled-say"), sid
    assert deck == _expected_deck(stored, "off", [], {})


@pytest.mark.parametrize("value", [None, "on", ["story"], 5, {"level": "ON"}, {"level": None}, {"topics": "story"}],
                         ids=["null", "a-string", "a-list", "a-number", "capitals", "no-level", "topics-a-string"])
def test_a_story_whose_builds_field_is_not_a_valid_level_builds_as_medium(value):
    stored = _at(POV, value)
    deck = _deck(stored)
    assert '<body data-builds-level="medium">' in deck
    assert _built(deck) == DEFAULT_PICK
    assert deck == _expected_deck(stored, "medium", DEFAULT_PICK, POV_MERGED)


# --- builds_choice (C2), one case per rule ------------------------------------------------------------------------------


POV_IDS = ["title", "big-picture", "intro", "story", "one-decision", "platform", "phases", "close", "end"]


def test_the_builds_constants_are_the_contract_s():
    k = _kit()
    assert k.BUILDS_LEVELS == ("medium", "on", "off")
    assert k.BUILDS_NEVER == ("title", "intro", "phases", "close", "end")
    assert k.BUILDS_FALLBACK == ("big-picture", "story")
    assert k.BUILDS_MAX_TOPICS == 2 and k.BUILDS_MAX_STEPS == 2
    assert k.BUILDS_TURN_TOPICS == ("big-picture", "story", "live-demo")
    assert tuple(htmlit_deck.BUILDS_LEVELS) == ("medium", "on", "off")


@pytest.mark.parametrize("value, level, topics, notes", [
    # the level
    (None, "medium", DEFAULT_PICK, []),
    ({"level": "medium"}, "medium", DEFAULT_PICK, []),
    ({"level": "on"}, "on", DEFAULT_PICK, []),
    ({"level": "off"}, "off", DEFAULT_PICK, []),
    ({}, "medium", DEFAULT_PICK, [("level",)]),
    ("medium", "medium", DEFAULT_PICK, [("level",)]),
    ({"level": "MEDIUM"}, "medium", DEFAULT_PICK, [("level",)]),
    ({"level": 1, "topics": ["story"]}, "medium", ["story"], [("level",)]),
    # topics: missing, not a list, empty: a silent fallback
    ({"level": "medium", "topics": "story"}, "medium", DEFAULT_PICK, []),
    ({"level": "medium", "topics": None}, "medium", DEFAULT_PICK, []),
    ({"level": "medium", "topics": []}, "medium", DEFAULT_PICK, []),
    # a clean pick, in the listed order
    ({"level": "medium", "topics": ["story"]}, "medium", ["story"], []),
    ({"level": "medium", "topics": ["platform", "big-picture"]}, "medium", ["platform", "big-picture"], []),
    # duplicates are dropped silently
    ({"level": "medium", "topics": ["story", "story", "platform"]}, "medium", ["story", "platform"], []),
    # an entry that is not a topic of this deck, or not a string
    ({"level": "medium", "topics": ["live-demo", "story"]}, "medium", ["story"], [("unknown", "live-demo")]),
    ({"level": "medium", "topics": [3, "story"]}, "medium", ["story"], [("unknown", 3)]),
    ({"level": "medium", "topics": [{"id": "story"}, "story"]}, "medium", ["story"], [("unknown", {"id": "story"})]),
    # a never-build topic
    ({"level": "medium", "topics": ["intro", "story"]}, "medium", ["story"], [("never", "intro")]),
    ({"level": "medium", "topics": ["story", "close", "end"]}, "medium", ["story"], [("never", "close"),
                                                                                    ("never", "end")]),
    # more than two valid: the first two are kept
    ({"level": "medium", "topics": ["story", "one-decision", "platform"]}, "medium", ["story", "one-decision"],
     [("cap", ["story", "one-decision"], 3)]),
    ({"level": "medium", "topics": ["x", "story", "intro", "one-decision", "platform", "big-picture"]}, "medium",
     ["story", "one-decision"], [("unknown", "x"), ("never", "intro"), ("cap", ["story", "one-decision"], 4)]),
    # listed, but nothing valid: the fallback
    ({"level": "medium", "topics": ["x", "intro"]}, "medium", DEFAULT_PICK,
     [("unknown", "x"), ("never", "intro"), ("fallback", DEFAULT_PICK)]),
    ({"level": "max", "topics": ["title"]}, "medium", DEFAULT_PICK,
     [("level",), ("never", "title"), ("fallback", DEFAULT_PICK)]),
    # On and Off: no notes, and topics is still the list Medium would build
    ({"level": "on", "topics": ["x", "story", "one-decision", "platform"]}, "on", ["story", "one-decision"], []),
    ({"level": "off", "topics": ["intro"]}, "off", DEFAULT_PICK, []),
], ids=lambda v: json.dumps(v) if not isinstance(v, str) else v)
def test_builds_choice_follows_each_rule(value, level, topics, notes):
    built = set(POV_ON_BUILT)
    got = _kit().builds_choice(copy.deepcopy(value), list(POV_IDS), set(built))
    assert len(got) == 3
    assert (got[0], list(got[1]), _notes(got[2])) == (level, topics, _notes(notes))


def test_builds_choice_drops_a_topic_without_builds_and_falls_back_only_to_topics_with_builds():
    k = _kit()
    no_platform = set(POV_ON_BUILT) - {"platform"}
    got = k.builds_choice({"level": "medium", "topics": ["platform", "story"]}, POV_IDS, no_platform)
    assert (got[0], list(got[1]), _notes(got[2])) == ("medium", ["story"], [("no-builds", "platform")])
    only_story = {"story", "platform"}
    got = k.builds_choice({"level": "medium", "topics": ["platform"]}, POV_IDS, {"story"})
    assert (got[0], list(got[1]), _notes(got[2])) == ("medium", ["story"],
                                                     [("no-builds", "platform"), ("fallback", ["story"])])
    got = k.builds_choice(None, POV_IDS, only_story)
    assert (got[0], list(got[1]), _notes(got[2])) == ("medium", ["story"], [])
    got = k.builds_choice({"level": "medium", "topics": ["x"]}, POV_IDS, {"platform"})
    assert (got[0], list(got[1]), _notes(got[2])) == ("medium", [], [("unknown", "x"), ("fallback", [])])
    got = k.builds_choice(None, POV_IDS, set())
    assert (got[0], list(got[1]), _notes(got[2])) == ("medium", [], [])


@pytest.mark.parametrize("value, level", [
    (..., "medium"), ({"level": "on"}, "on"), ({"level": "off", "topics": ["x"]}, "off"),
    ({"level": "medium"}, "medium"), ({"level": "all"}, "medium"), ("on", "medium"),
])
def test_builds_level_reads_the_story_s_own_level(value, level):
    assert htmlit_deck.builds_level(_at(POV, value)) == level


def test_builds_level_of_a_story_with_no_deck_or_a_deck_that_is_not_an_object_is_medium():
    no_deck = copy.deepcopy(POV)
    no_deck.pop("deck")
    assert htmlit_deck.builds_level(no_deck) == "medium"
    assert htmlit_deck.builds_level(dict(no_deck, deck=["on"])) == "medium"


# --- with_builds (C1, C4) and the reply lines (C6) ----------------------------------------------------------------------


def test_with_builds_writes_the_effective_field_and_leaves_its_input_unchanged():
    story = copy.deepcopy(POV)
    out, lines = htmlit_deck.with_builds(story)
    assert story == POV, "the input is not changed"
    assert out == _with_builds_field(POV, MEDIUM_DEFAULT)
    assert lines == []


def test_with_builds_gives_a_deck_less_story_a_deck():
    story = copy.deepcopy(POV)
    story.pop("deck")
    out, lines = htmlit_deck.with_builds(story)
    assert out == dict(story, deck={"builds": MEDIUM_DEFAULT}) and lines == []


@pytest.mark.parametrize("value, stored", [
    ({"level": "on"}, {"level": "on", "topics": DEFAULT_PICK}),
    ({"level": "off", "topics": ["one-decision"]}, {"level": "off", "topics": ["one-decision"]}),
    ({"level": "on", "topics": ["x", "intro"]}, {"level": "on", "topics": DEFAULT_PICK}),
    ({"level": "medium", "topics": ["story"]}, {"level": "medium", "topics": ["story"]}),
    ({"level": "medium", "topics": ["story"], "why": "the turn"}, {"level": "medium", "topics": ["story"]}),
], ids=["on", "off", "on-bad-topics", "clean-pick", "extra-key"])
def test_with_builds_gives_no_line_for_a_clean_pick_or_on_or_off_and_stores_only_level_and_topics(value, stored):
    out, lines = htmlit_deck.with_builds(_at(POV, value))
    assert out == _with_builds_field(POV, stored)
    assert lines == []


@pytest.mark.parametrize("value, stored, lines", [
    ({"level": "max"}, MEDIUM_DEFAULT,
     ["Builds: the level was not medium, on or off, so the deck builds as Medium."]),
    (5, MEDIUM_DEFAULT,
     ["Builds: the level was not medium, on or off, so the deck builds as Medium."]),
    ({"level": "medium", "topics": ["x", "intro", "story", "one-decision", "platform"]},
     {"level": "medium", "topics": ["story", "one-decision"]},
     ['Builds: left out "x", which is not a slide in this deck.',
      "Builds: left out intro, which always shows whole.",
      "Builds: kept 2 of the 3 slides chosen (story, one-decision)."]),
    ({"level": "medium", "topics": ["café", 3, {"a": 1}]}, MEDIUM_DEFAULT,
     ['Builds: left out "café", which is not a slide in this deck.',
      "Builds: left out 3, which is not a slide in this deck.",
      'Builds: left out {"a": 1}, which is not a slide in this deck.',
      "Builds: no slide chosen can build, so these build: big-picture, story."]),
    ({"topics": ["phases"]}, MEDIUM_DEFAULT,
     ["Builds: the level was not medium, on or off, so the deck builds as Medium.",
      "Builds: left out phases, which always shows whole.",
      "Builds: no slide chosen can build, so these build: big-picture, story."]),
], ids=["bad-level", "not-an-object", "unknown-never-cap", "unknown-kinds-and-fallback", "no-level-and-fallback"])
def test_with_builds_lists_each_correction_in_one_plain_line(value, stored, lines):
    out, got = htmlit_deck.with_builds(_at(POV, value))
    assert out == _with_builds_field(POV, stored)
    assert got == lines


def test_with_builds_words_the_no_builds_and_the_empty_fallback_notes(monkeypatch):
    """No worked example reaches these two notes (every deck builds big-picture and story), so the kit's
    builds_choice is made to return them; the words are Tellr's (C6)."""
    k = _kit()
    monkeypatch.setattr(k, "builds_choice", lambda value, ids, built: (
        "medium", [], [("no-builds", "platform"), ("fallback", [])]))
    out, lines = htmlit_deck.with_builds(_at(POV, {"level": "medium", "topics": ["platform"]}))
    assert lines == ["Builds: left out platform, which has no builds.",
                     "Builds: no slide chosen can build, so every slide shows whole."]
    assert out["deck"]["builds"] == {"level": "medium", "topics": []}


def test_with_builds_returns_a_story_the_kit_cannot_build_unchanged():
    broken = {"title": "x", "deck": {"builds": {"level": "on", "topics": ["nope"]}}}
    out, lines = htmlit_deck.with_builds(copy.deepcopy(broken))
    assert out == broken and lines == []


# --- the prompt (C5) ----------------------------------------------------------------------------------------------------


SIX_LINES = [
    '- Write "deck.builds". Use "level": "medium" unless the REQUEST asks for builds on every slide ("on") or for '
    'no builds ("off").',
    '- With "medium", list in "topics" at most two topic ids whose builds carry the message. Every other topic shows '
    "whole, and the presenter reads its whole_say.",
    "- Choose only from big-picture, story, live-demo, one-decision and platform. Never list title, intro, phases, "
    "close or end.",
    "- Choose a topic only when it is a story turn (a later card changes how the earlier ones read, such as the signal "
    "and then the stakes) or when it reveals something new to this audience.",
    "- Prefer the topic that carries the story's main turn. one-decision and platform reveal items of equal weight, so "
    "choose them only when one of their parts is new to this audience.",
    "- Still write deck.whole_say for every topic that has builds in the full deck. It is the script for every topic "
    "that shows whole.",
]
WHOLE_SAY_BULLET = ('- Write "deck.whole_say" for every topic that has builds: two to four short spoken beats for the '
                    "slide shown whole, ending on the topic's settled question. Key each entry by the topic's id.")
REVISE_SENTENCE = ('Keep "deck.builds" exactly as it is unless the REQUEST asks to change which slides build, or to '
                   "build every slide or none.")


def _flat(text: str) -> str:
    return " ".join(text.split())


def test_write_rules_carry_the_six_builds_lines_right_after_the_whole_say_bullet():
    rules = _flat(htmlit_deck.WRITE_RULES)
    assert _flat(WHOLE_SAY_BULLET + " " + " ".join(SIX_LINES)) in rules
    for line in SIX_LINES:
        assert rules.count(_flat(line)) == 1


def test_revise_rules_keep_deck_builds_unless_the_request_changes_the_builds():
    rules = _flat(htmlit_deck.REVISE_RULES)
    assert rules.count(REVISE_SENTENCE) == 1
    assert rules.index(REVISE_SENTENCE) > rules.index("so write the rest around it."), "after the deck.lines sentences"


def test_the_prompt_carries_the_lines_on_a_write_and_the_sentence_only_on_a_revise():
    payload = {"request": "A deck", "outline": None, "changes": None, "data": {}, "architect_message": "",
               "current_story": None}
    write = _flat(htmlit_deck.build_prompt(payload))
    assert all(_flat(line) in write for line in SIX_LINES)
    assert REVISE_SENTENCE not in write
    revise = _flat(htmlit_deck.build_prompt(dict(payload, current_story=_at(POV, MEDIUM_DEFAULT))))
    assert all(_flat(line) in revise for line in SIX_LINES) and REVISE_SENTENCE in revise


# --- the story writer (C5, C6) -----------------------------------------------------------------------------------------


def _saved(story: dict, builds: dict) -> dict:
    """What a turn stores for a model answer *story*: its docs links set by name, then its effective deck.builds."""
    return _with_builds_field(htmlit_deck.with_product_docs(story), builds)


BAD_PICK = {"level": "medium", "topics": ["x", "intro", "story", "one-decision", "platform"]}
BAD_PICK_LINES = ['Builds: left out "x", which is not a slide in this deck.',
                  "Builds: left out intro, which always shows whole.",
                  "Builds: kept 2 of the 3 slides chosen (story, one-decision)."]


def test_a_written_story_is_stored_with_medium_and_its_reply_is_unchanged(writer_env):
    run = writer_env.run(answers=[{"story": POV}], intent="build")
    assert run.model_calls == 1
    assert htmlit_deck.load(run.session_id)["story"] == _saved(POV, MEDIUM_DEFAULT)
    [reply] = run.replies
    assert reply.text == _wrote(POV), "a missing field is no correction, so no line"


def test_a_bad_pick_is_corrected_listed_last_in_the_reply_and_never_retried(writer_env):
    answer = _at(POV, BAD_PICK)
    run = writer_env.run(answers=[{"story": answer}], intent="build")
    assert run.model_calls == 1, "a builds correction never triggers the retry"
    assert htmlit_deck.load(run.session_id)["story"] == _saved(POV, {"level": "medium",
                                                                     "topics": ["story", "one-decision"]})
    [reply] = run.replies
    assert reply.text == _wrote(answer) + "\n\n" + "\n".join(BAD_PICK_LINES)
    assert run.updates == {"htmlit_saved": scoped(run.turn_id, True)}


def test_a_level_on_answer_is_stored_on_with_its_topics_and_builds_every_topic(writer_env):
    answer = _at(POV, {"level": "on", "topics": ["x"]})
    run = writer_env.run(answers=[{"story": answer}], intent="build")
    assert run.model_calls == 1
    stored = htmlit_deck.load(run.session_id)["story"]
    assert stored == _saved(POV, {"level": "on", "topics": DEFAULT_PICK})
    assert _built(_deck(stored)) == POV_ON_BUILT
    assert run.replies[0].text == _wrote(answer), "On gives no line"


def test_a_retry_for_gaps_feeds_back_no_builds_note_and_the_reply_lists_the_corrections_after_the_gaps(writer_env):
    answer = _at(NO_WS, BAD_PICK)
    gaps = [f"{sid}: no whole-slide script (deck.whole_say)" for sid in POV_ON_BUILT]
    run = writer_env.run(answers=[{"story": answer}, {"story": answer}], intent="build")
    assert run.model_calls == 2, "the gaps take the one retry, as before; the builds notes add no call"
    assert run.built[1].errors == gaps, "the retry's feedback is the gaps alone"
    for prompt in run.prompts:
        assert "Builds: " not in prompt
    gaps_block = ("\n\nThese topics read their build lines with Builds off, because they have no whole-slide script "
                  "yet:\n" + "\n".join(f"- {g}" for g in gaps))
    [reply] = run.replies
    assert reply.text == _wrote(answer) + gaps_block + "\n\n" + "\n".join(BAD_PICK_LINES)
    assert htmlit_deck.load(run.session_id)["story"] == _saved(NO_WS, {"level": "medium",
                                                                       "topics": ["story", "one-decision"]})


def test_the_builds_lines_come_after_the_warnings_block(writer_env):
    answer = _at(DEMO, {"level": "medium", "topics": ["phases"]})
    run = writer_env.run(answers=[{"story": answer}, {"story": answer}], intent="build")
    assert run.model_calls == 2, "DEMO's default headlines take the one warning retry, as before"
    warnings_block = (
        "\n\nhtml-it's writing check still flags these on the slides or the talk track:\n"
        "- These slides keep html-it's default headline: intro, live demo, one decision, platform, phases, close. "
        "Give each its own headline.")
    lines = ["Builds: left out phases, which always shows whole.",
             "Builds: no slide chosen can build, so these build: big-picture, story."]
    [reply] = run.replies
    assert reply.text.endswith(warnings_block + "\n\n" + "\n".join(lines))
    assert reply.text.startswith(_wrote(answer))


def test_a_pasted_story_s_corrections_are_listed_with_no_model_call(writer_env):
    pasted = _at(POV, {"level": "medium", "topics": ["end"]})
    run = writer_env.run(answers=[], intent="build", user_request="```json\n" + json.dumps(pasted) + "\n```",
                         deck_spec=None)
    assert run.model_calls == 0
    stored = htmlit_deck.load(run.session_id)["story"]
    assert stored == _with_builds_field(htmlit_deck.with_product_docs(POV, keep_from=POV), MEDIUM_DEFAULT)
    assert run.replies[0].text == _wrote(pasted) + "\n\n" + "\n".join([
        "Builds: left out end, which always shows whole.",
        "Builds: no slide chosen can build, so these build: big-picture, story."])


def test_a_revise_answer_that_drops_the_field_keeps_the_stored_one(writer_env):
    stored = _saved(POV, {"level": "on", "topics": ["story", "platform"]})
    writer_env.store(stored)
    answer = copy.deepcopy(stored)
    answer["deck"].pop("builds")
    answer["title"] = "Retitled"
    run = writer_env.run(answers=[{"story": answer}], intent="edit")
    assert run.model_calls == 1
    assert htmlit_deck.load(run.session_id)["story"] == dict(stored, title="Retitled")
    assert run.replies[0].text == _revised(answer) + "\nNothing on the slides changed."


def test_a_revise_answer_that_writes_the_field_keeps_its_own(writer_env):
    stored = _saved(POV, {"level": "on", "topics": ["story", "platform"]})
    writer_env.store(stored)
    answer = _at(stored, {"level": "medium", "topics": ["platform"]})
    run = writer_env.run(answers=[{"story": answer}], intent="edit")
    assert run.model_calls == 1
    assert htmlit_deck.load(run.session_id)["story"] == _at(stored, {"level": "medium", "topics": ["platform"]})
    assert "Builds: " not in run.replies[0].text


# --- lines across a level change (Behaviour 7) and one line on a whole topic (Behaviour 8) ----------------------------


def test_with_line_accepts_an_id_of_the_on_deck_that_the_medium_deck_folds_or_shows_whole():
    stored = _at(POV, MEDIUM_DEFAULT)
    as_built = htmlit_deck.line_ids(_deck(stored))
    assert "story/3" not in as_built and "one-decision/4" not in as_built, "Medium folds these builds away"
    out = htmlit_deck.with_line(stored, "story/3", "MK the numbers, my way.")
    out = htmlit_deck.with_line(out, "one-decision/4", "MK choice, my way.")
    assert htmlit_deck.lines(out) == {"story/3": "MK the numbers, my way.", "one-decision/4": "MK choice, my way."}


@pytest.mark.parametrize("bad", ["story/4", "one-decision/5", "title/0", "end/0", "intro/3"])
def test_with_line_still_refuses_an_id_the_on_deck_lacks(bad):
    with pytest.raises(ValueError):
        htmlit_deck.with_line(_at(POV, MEDIUM_DEFAULT), bad, "Hello.")


def test_a_person_s_lines_survive_on_to_medium_to_on():
    mine = {"story/3": "MK numbers.", "one-decision/2": "MK control.", "platform/whole": "MK platform.",
            "story/1": "MK journey."}
    on_story = _at(htmlit_deck.with_product_docs(POV), {"level": "on", "topics": DEFAULT_PICK})
    stored_on = copy.deepcopy(on_story)
    stored_on["deck"]["lines"] = dict(mine)
    to_medium = _at(on_story, MEDIUM_DEFAULT)
    kept = htmlit_deck.keep_person_edits(to_medium, stored_on, pasted=False)
    assert htmlit_deck.lines(kept) == mine, "every line is kept under Medium"
    back = htmlit_deck.keep_person_edits(on_story, kept, pasted=False)
    assert htmlit_deck.lines(back) == mine, "and is still there when the level returns to On"
    assert htmlit_deck.lines(htmlit_deck.keep_lines(to_medium, stored_on, pasted=False)) == mine


def test_a_line_for_a_folded_build_changes_nothing_in_the_baked_medium_deck():
    stored = _at(POV, MEDIUM_DEFAULT)
    deck = _deck(stored)
    assert htmlit_deck.bake_lines(deck, {"story/3": "MK folded.", "one-decision/4": "MK whole."}) == deck


@pytest.mark.parametrize("level, topic", [("medium", "one-decision"), ("off", "story"), ("medium", "title"),
                                          ("on", "title"), ("on", "end"), ("off", "end")])
@pytest.mark.parametrize("part", ["settled", "whole"])
def test_on_a_topic_with_no_builds_as_built_the_whole_and_settled_lines_are_one_line(level, topic, part):
    stored = _at(POV, {"level": level})
    out = htmlit_deck.with_line(stored, f"{topic}/{part}", "MK one line.")
    assert htmlit_deck.lines(out) == {f"{topic}/settled": "MK one line.", f"{topic}/whole": "MK one line."}
    other = "whole" if part == "settled" else "settled"
    again = htmlit_deck.with_line(out, f"{topic}/{other}", "MK changed.")
    assert htmlit_deck.lines(again) == {f"{topic}/settled": "MK changed.", f"{topic}/whole": "MK changed."}
    cleared = htmlit_deck.with_line(again, f"{topic}/{part}", "  ")
    assert "lines" not in cleared["deck"], "a blank deletes both"


@pytest.mark.parametrize("level, topic", [("medium", "story"), ("on", "one-decision"), ("on", "story")])
def test_on_a_topic_with_builds_as_built_the_settled_and_whole_lines_stay_two(level, topic):
    stored = _at(POV, {"level": level})
    out = htmlit_deck.with_line(stored, f"{topic}/settled", "MK settled.")
    out = htmlit_deck.with_line(out, f"{topic}/whole", "MK whole.")
    assert htmlit_deck.lines(out) == {f"{topic}/settled": "MK settled.", f"{topic}/whole": "MK whole."}


def test_one_line_on_a_whole_topic_keeps_other_lines(app_client):
    app = app_client
    v1 = app.store_via_save_story(htmlit_deck.with_line(_at(DEMO, MEDIUM_DEFAULT), "story/0", "MK story."))
    r = app.client.patch("/api/slides/htmlit/lines", json={"session_id": app.sid, "id": "platform/whole",
                                                            "text": "MK platform.", "expected_version": v1})
    assert r.status_code == 200, r.text
    assert htmlit_deck.lines(htmlit_deck.load(app.sid)["story"]) == {
        "story/0": "MK story.", "platform/settled": "MK platform.", "platform/whole": "MK platform."}


# --- whole-slide gaps against the On deck (C4) ------------------------------------------------------------------------


@pytest.mark.parametrize("value", [..., MEDIUM_DEFAULT, {"level": "off"}, {"level": "on"}],
                         ids=["no-field", "medium", "off", "on"])
def test_whole_slide_gaps_are_every_topic_with_builds_in_the_on_deck_at_every_level(value):
    check = htmlit_deck.check_story(_at(NO_WS, value))
    assert check.errors == []
    assert check.gaps == [f"{sid}: no whole-slide script (deck.whole_say)" for sid in POV_ON_BUILT]
    assert _kit().whole_say_gaps(htmlit_deck.on_deck(_at(NO_WS, value))) == POV_ON_BUILT


def test_a_whole_say_on_a_topic_medium_shows_whole_is_no_stray_key_and_a_real_stray_still_is():
    assert htmlit_deck.check_story(_at(POV, {"level": "off"})).gaps == []
    stray = _at(POV, {"level": "off"})
    stray["deck"]["whole_say"]["nope"] = "MK."
    assert htmlit_deck.check_story(stray).gaps == ["whole_say.nope: names no topic in the deck"]


# --- the Story view (Behaviour 9) ---------------------------------------------------------------------------------------


def _put(app, story, version):
    return app.client.put(STORY_URL, json={"session_id": app.sid, "story": story, "expected_version": version})


def test_the_story_view_shows_deck_builds(app_client):
    app = app_client
    story = _at(DEMO, {"level": "on", "topics": ["story"]})
    v1 = app.store_via_save_story(story)
    r = app.client.get(STORY_URL, params={"session_id": app.sid})
    assert r.status_code == 200, r.text
    assert r.json() == {"story": story, "version": v1}
    assert htmlit_deck.story_for_editing(story)["deck"]["builds"] == {"level": "on", "topics": ["story"]}


def test_a_story_view_save_with_level_on_builds_every_topic(app_client):
    app = app_client
    v1 = app.store_via_save_story(DEMO)
    edit = _at(DEMO, {"level": "on"})
    r = _put(app, edit, v1)
    assert r.status_code == 200, r.text
    stored = htmlit_deck.load(app.sid)["story"]
    assert stored == _with_builds_field(htmlit_deck.with_product_docs(edit, keep_from=edit),
                                        {"level": "on", "topics": DEFAULT_PICK})
    assert _built(_deck(stored)) == DEMO_ON_BUILT
    got = app.client.get(STORY_URL, params={"session_id": app.sid}).json()
    assert got["story"]["deck"]["builds"] == {"level": "on", "topics": DEFAULT_PICK}


@pytest.mark.parametrize("value, stored", [
    ({"level": "medium", "topics": ["nope", "platform"]}, {"level": "medium", "topics": ["platform"]}),
    ({"level": "max", "topics": ["intro"]}, MEDIUM_DEFAULT),
    ("off", MEDIUM_DEFAULT),
], ids=["unknown-id", "bad-level-never-id", "not-an-object"])
def test_a_story_view_save_with_a_bad_builds_field_is_normalised_never_refused(app_client, value, stored):
    app = app_client
    v1 = app.store_via_save_story(DEMO)
    edit = _at(DEMO, value)
    r = _put(app, edit, v1)
    assert r.status_code == 200, r.text
    assert r.json() == {"version": v1 + 1}
    assert htmlit_deck.load(app.sid)["story"] == _with_builds_field(
        htmlit_deck.with_product_docs(edit, keep_from=edit), stored)


def test_a_story_view_save_with_no_field_stores_medium(app_client):
    app = app_client
    v1 = app.store_via_save_story(DEMO)
    assert htmlit_deck.save_story_edit(app.sid, copy.deepcopy(DEMO), expected_version=v1) == {"version": v1 + 1}
    assert htmlit_deck.load(app.sid)["story"] == _with_builds_field(
        htmlit_deck.with_product_docs(DEMO, keep_from=DEMO), MEDIUM_DEFAULT)


# --- hand edits across a level change (Behaviour 10) ------------------------------------------------------------------


HAND = {
    "layout": {"one-decision/1.0.1.2": {"translate": "40px 24px"}},
    "text": {"one-decision/0.1": {"old": "Four reasons", "text": "MK typed"}},
    "added": {"one-decision/h1": {"kind": "box", "text": "MK box"}},
    "deleted": {"one-decision/1.0.1.3": {"tag": "button"}},
}
_HAND_BLOCK = re.compile(r'<script type="application/json" id="tellr-(?:layout|text|added|deleted)">.*?</script>', re.S)


@pytest.mark.parametrize("story", [POV, DEMO], ids=["pov", "demo"])
def test_a_level_change_moves_no_element_and_keeps_every_hand_edit_block(story):
    decks = {}
    for level in ("on", "medium", "off"):
        stored = _at(story, {"level": level})
        stored["deck"].update(copy.deepcopy(HAND))
        decks[level] = _deck(stored)
    blocks = {level: _HAND_BLOCK.findall(deck) for level, deck in decks.items()}
    assert len(blocks["on"]) == 4
    assert blocks["medium"] == blocks["on"] == blocks["off"]
    assert _structure(decks["medium"]) == _structure(decks["on"]) == _structure(decks["off"])
