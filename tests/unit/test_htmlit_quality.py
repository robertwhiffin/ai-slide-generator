# ruff: noqa: F811 — the writer_env and rollback fixtures are imported, then requested by name.
"""Task A12: the deterministic quality check (``src/services/htmlit_quality.py``) and its place in the story writer's
retry lane (``src/services/graph/story_writer.py``).

Behaviour under test (plan rulings R-diagram, R-check, R-advice; corrections 33 to 35):

* ``htmlit_quality.findings`` turns decision 13's three triggers into writer-fixable sentences, in the fixed wording of
  ``FINDING_TEMPLATES``: a deck of five or more content topics with no diagram (the kit's own
  ``general_is_diagram``), a ``points`` topic with no visual that lists steps in order, and (only with the visuals
  toggle on and the turn's sources given) a number in a figure, a node value or a states option that is not in the
  sources.
* ``htmlit_quality.advice`` is the spec's advice: listed in its own reply block under ``story_writer.ADVICE_LEAD``,
  never in ``check.warnings``, never retried. ``htmlit_deck.advice``, ``warnings`` and ``plain_warnings`` stay as
  today.
* In the writer, findings spend the one retry and never fail the turn; after a retry the answer with fewer gaps plus
  findings is kept (a tie keeps the retry), and the findings left are listed under ``WARNINGS_LEAD``.
* ``save_story_edit`` never runs the quality check: a story with all three findings saves.

The model is stubbed behind a real runtime (``writer_env`` and its ``QueueAdapter``, from
``test_htmlit_story_writer``). ``htmlit_quality`` is imported inside each test, after the test has checked its own
fixture, so a missing module fails each test on its own line, never at collection.
"""

from __future__ import annotations

import copy
import importlib
import re

import pytest

from src.services import htmlit_deck
from src.services import htmlit_general as G
from src.services.graph import story_writer as sw
from src.services.graph.state import scoped
from tests.unit.conftest_graph import graph_env  # noqa: F401  (a fixture writer_env requests)
from tests.unit.test_generation_rollback import (  # noqa: F401  (fixtures)
    _no_request_id_in_context,
    env,
)
from tests.unit.test_htmlit_general_writer import PARTS_ADVICE, _four_raw, _twelve_one_section
from tests.unit.test_htmlit_routes import _AppClient
from tests.unit.test_htmlit_story_writer import (  # noqa: F401  (fixtures)
    REQUEST,
    _no_turn_state_leaks,
    writer_env,
)

WARNINGS_LEAD = sw.WARNINGS_LEAD
ADVICE_LEAD_TEXT = "A few ways to make the slides clearer:"

# The fixed wording (brief, "The finding wording is fixed"), verbatim.
NO_DIAGRAM = "No slide shows how its ideas relate. Show the relation itself on at least one content topic."
SEQUENCE = "Topic {id} lists steps in order as separate points. Show the order itself."
UNSOURCED = (
    "Topic {id} gives the number {value}, which is not in the REQUEST or DATA. "
    "Use only stated numbers, or say it without a number."
)
TEMPLATES = {"no-diagram": NO_DIAGRAM, "sequence-as-points": SEQUENCE, "unsourced-figure": UNSOURCED}

# 4c: the words a finding sentence never uses (matched as whole words, on the templates only).
BANNED_TERMS = ("points topic", "compare", "figures", "close", "kind", "slide type", "diagram", "row", "stack",
                "sides", "states", "grid", "flow", "layer")

CONTENT = ("points", "compare", "figures", "close")


def _quality():
    """``src.services.htmlit_quality``, imported at use."""
    return importlib.import_module("src.services.htmlit_quality")


def _kit():
    return htmlit_deck.kit()["deck"]


# ---------------------------------------------------------------------------
# Stories (a neutral topic: a community garden's season). Every one builds with no error, gap or lint finding.
# ---------------------------------------------------------------------------
def _pts(tid, title, items) -> dict:
    return {"kind": "points", "id": tid, "title": title, "points": list(items)}


def _compare(tid="watering") -> dict:
    return {"kind": "compare", "id": tid, "title": "Water by hand or by timer",
            "left": {"label": "Today", "points": ["Volunteers water each evening."]},
            "right": {"label": "Next season", "points": ["A timer waters at dawn."]}}


def _figures(tid, value, title="What the repairs take") -> dict:
    return {"kind": "figures", "id": tid, "title": title, "figures": [{"label": "Repair time", "value": value}]}


def _close(tid="next-step", points=("Buy the seeds", "Fix the stakes", "Start in April")) -> dict:
    return {"kind": "close", "id": tid, "title": "Finish on the first step", "points": list(points)}


def _node(value, **more) -> dict:
    return dict({"part": "node", "value": value}, **more)


def _row(*nodes) -> dict:
    return {"part": "row", "parts": list(nodes)}


def _visual(tid, hero, title="How the water moves") -> dict:
    return {"kind": "points", "id": tid, "title": title, "visual": {"hero": hero}}


def _deck(*topics, subtitle=None) -> dict:
    opening = {"kind": "title", "id": "opening", "title": "The garden's season plan"}
    if subtitle is not None:
        opening["subtitle"] = subtitle
    return {"mode": "general", "title": "The garden's season plan", "topics": [opening, *topics]}


def _beds(tid="beds") -> dict:
    return _pts(tid, "Three beds open this spring", ["Herbs", "Tomatoes", "Beans"])


def _row3(first="Collect") -> dict:
    """A row of three nodes, exactly one emphasised (the first, *first*): a diagram that draws no advice."""
    return _row(_node(first, emphasis=True), _node("Clean"), _node("Publish"))


def _base() -> dict:
    """Three content topics: a plain list, a compare and a visual row with one emphasised node. No finding, no
    advice."""
    return _deck(_beds(), _compare(), _visual("water", _row3()))


def _five_no_diagram() -> dict:
    """Five content topics, none a diagram: plain lists and figures in turn (no two lists in a row)."""
    return _deck(
        _pts("beds", "Three beds open this spring", ["Herbs", "Tomatoes", "Beans"]),
        _figures("hours", "Weekly", title="How often we water"),
        _pts("tools", "The tools we share", ["Two spades", "One hose"]),
        _figures("harvest", "Most", title="How much we give away"),
        _pts("rota", "The rota we keep", ["Saturdays", "Sundays"]),
    )


def _four_no_diagram() -> dict:
    story = _five_no_diagram()
    del story["topics"][-1]
    return story


def _four_lists_and_a_close() -> dict:
    """Five content topics: four plain lists and a close of three points (a close is order, so a diagram)."""
    return _deck(
        _pts("beds", "Three beds open this spring", ["Herbs", "Tomatoes"]),
        _figures("hours", "Weekly", title="How often we water"),
        _pts("tools", "The tools we share", ["Two spades", "One hose"]),
        _figures("harvest", "Most", title="How much we give away"),
        _close(),
    )


def _steps_deck(items, tid="steps", title="How the season runs") -> dict:
    """A points topic of *items* beside a compare: two content topics, so no deck-level finding."""
    return _deck(_pts(tid, title, items), _compare())


def _figure_deck(value="7 days", tid="repair-time") -> dict:
    """A plain list, a compare and a figures topic of *value*: three content topics, no list run, no visual."""
    return _deck(_beds(), _compare(), _figures(tid, value))


def _share_deck() -> dict:
    """Five content topics, one diagram (the compare): share 0.2. No two lists in a row, no number."""
    return _deck(
        _beds(),
        _compare(),
        _pts("tools", "The tools we share", ["Two spades", "One hose"]),
        _figures("hours", "Weekly", title="How often we water"),
        _pts("rota", "The rota we keep", ["Saturdays", "Sundays"]),
    )


def _four_share_deck() -> dict:
    """Four content topics with a share of 0.25 (one compare in four)."""
    story = _share_deck()
    del story["topics"][-1]
    return story


def _three_findings_deck(value="Weekly") -> dict:
    """Five content topics, no diagram, two lists of steps in order: three findings (no-diagram and two
    sequence-as-points), and a fourth (unsourced-figure) when *value* holds a number and the toggle is on."""
    return _deck(
        _pts("steps", "How the season runs", ["1. Collect", "2. Clean", "3. Publish"]),
        _figures("hours", value, title="How often we water"),
        _pts("launch", "How we open the beds", ["First, ask", "Then, build", "Finally, ship"]),
        _figures("harvest", "Most", title="How much we give away"),
        _pts("rota", "The rota we keep", ["Saturdays", "Sundays"]),
    )


def _clean_build(story: dict) -> dict:
    """*story* normalized, after checking it builds with no error, no gap and no html-it finding or advice."""
    normalized = G.normalize_general(story)
    check = htmlit_deck.check_story(normalized, links=True)
    assert (check.errors, check.gaps) == ([], []), "the fixture does not build cleanly"
    assert htmlit_deck.warnings(normalized) == [], "the fixture draws an html-it finding"
    return normalized


def _content(story: dict) -> list:
    return [t for t in story["topics"] if t["kind"] in CONTENT]


def _seq(tid) -> str:
    return SEQUENCE.format(id=tid)


def _unsourced(tid, value) -> str:
    return UNSOURCED.format(id=tid, value=value)


# ---------------------------------------------------------------------------
# 1. No diagram (R-diagram: the kit's test, the content topics only)
# ---------------------------------------------------------------------------
def test_1_five_content_topics_with_no_diagram_give_one_no_diagram_finding():
    story = _clean_build(_five_no_diagram())
    content = _content(story)
    assert len(content) == 5 and not any(_kit().general_is_diagram(t) for t in content)
    q = _quality()
    for visuals in (False, True):
        assert q.findings(story, sources=None, visuals=visuals) == [NO_DIAGRAM]
    assert q.codes(q.findings(story, sources=None)) == ["no-diagram"]


def test_1_four_content_topics_with_no_diagram_give_no_finding():
    story = _clean_build(_four_no_diagram())
    assert len(_content(story)) == 4 and not any(_kit().general_is_diagram(t) for t in _content(story))
    q = _quality()
    assert q.findings(story, sources=None) == []
    assert q.findings(story, sources=None, visuals=True) == []


def test_1_a_close_of_three_points_is_a_diagram_so_five_content_topics_give_no_finding():
    story = _clean_build(_four_lists_and_a_close())
    content = _content(story)
    assert len(content) == 5
    assert [t["kind"] for t in content if _kit().general_is_diagram(t)] == ["close"]
    assert _kit().general_relation(content[-1]) == "order"
    q = _quality()
    assert q.findings(story, sources=None) == []


# ---------------------------------------------------------------------------
# 2. Sequence as points
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("items", [
    ["1. Collect", "2. Clean", "3. Publish"],
    ["First, ask", "Then, build", "Finally, ship"],
    ["Step 1 ask the team", "Step 2 build the beds"],
], ids=["numbered", "first-then-finally", "step-n"])
def test_2_steps_written_as_points_give_one_finding_naming_the_topic(items):
    story = _clean_build(_steps_deck(items))
    q = _quality()
    assert q.findings(story, sources=None) == [_seq("steps")]
    assert q.codes(q.findings(story, sources=None)) == ["sequence-as-points"]


def test_2_a_topic_id_that_holds_a_banned_word_is_filled_in_as_it_is():
    # 4c: the id is not part of the wording, so an id such as "workflow" is filled in, never rejected.
    story = _clean_build(_steps_deck(["1. Collect", "2. Clean", "3. Publish"], tid="workflow"))
    q = _quality()
    assert q.findings(story, sources=None) == [_seq("workflow")]


@pytest.mark.parametrize("items", [
    ["Lower cost", "Faster", "Simpler"],
    ["1. Collect", "Clean", "Publish"],
], ids=["a-real-list", "one-numbered-item-only"])
def test_2_a_real_list_gives_no_finding(items):
    story = _clean_build(_steps_deck(items))
    q = _quality()
    assert q.findings(story, sources=None) == []


def test_2_the_rule_reads_only_points_topics_with_no_visual():
    # A close of ordered steps, and a visual row whose nodes are numbered steps: neither is a list of points.
    story = _clean_build(_deck(
        _close(points=("First, buy the seeds", "Then, fix the stakes", "Finally, start")),
        _visual("water", _row(_node("1. Collect", emphasis=True), _node("2. Clean"), _node("3. Publish"))),
    ))
    q = _quality()
    assert q.findings(story, sources=None) == []


# ---------------------------------------------------------------------------
# 3. Unsourced figure (R-check: a finding only with the toggle on and sources given)
# ---------------------------------------------------------------------------
NO_SEVEN = "Make a deck about leakage for a water utility. Repairs are slow today."


@pytest.mark.parametrize("value,sources", [
    ("42%", "we saw 42 percent"),
    ("1,200", "1200 users"),
], ids=["percent", "commas-removed"])
def test_3_a_stated_number_gives_no_finding(value, sources):
    story = _clean_build(_figure_deck(value))
    q = _quality()
    assert q.findings(story, sources=sources, visuals=True) == []


def test_3_an_unstated_figure_gives_one_finding_naming_the_topic():
    story = _clean_build(_figure_deck("7 days"))
    q = _quality()
    assert q.findings(story, sources=NO_SEVEN, visuals=True) == [_unsourced("repair-time", "7")]
    assert q.codes(q.findings(story, sources=NO_SEVEN, visuals=True)) == ["unsourced-figure"]


def test_3_a_node_value_and_a_states_option_value_are_checked_the_same_way():
    node_story = _clean_build(_deck(_visual(
        "repairs", _row(_node("Report", emphasis=True), _node("Fixed in 7 days")), title="How a repair runs")))
    states = {"part": "states", "id": "pick", "label": "Pick a plan", "default": "slow", "options": [
        {"key": "slow", "label": "Slow", "value": "7 days"}, {"key": "fast", "label": "Fast", "value": "Two days"}]}
    states_story = _clean_build(_deck(_visual("plans", states, title="Pick a repair plan")))
    q = _quality()
    assert q.findings(node_story, sources=NO_SEVEN, visuals=True) == [_unsourced("repairs", "7")]
    assert q.findings(states_story, sources=NO_SEVEN, visuals=True) == [_unsourced("plans", "7")]
    stated = NO_SEVEN + " Most repairs take 7 days."
    assert q.findings(node_story, sources=stated, visuals=True) == []
    assert q.findings(states_story, sources=stated, visuals=True) == []


def test_3_with_no_sources_there_is_no_figure_finding():
    story = _clean_build(_figure_deck("7 days"))
    q = _quality()
    assert q.findings(story, sources=None, visuals=True) == []
    assert q.advice(story, sources=None, visuals=False) == []
    assert q.advice(story) == []


def test_3_with_the_toggle_off_the_unstated_figure_is_advice_not_a_finding():
    story = _clean_build(_figure_deck("7 days"))
    q = _quality()
    line = _unsourced("repair-time", "7")
    assert q.findings(story, sources=NO_SEVEN) == [], "the default is the toggle off"
    assert q.findings(story, sources=NO_SEVEN, visuals=False) == []
    assert q.advice(story, sources=NO_SEVEN, visuals=False) == [line]
    assert q.advice(story, sources=NO_SEVEN) == [line], "the default is the toggle off"
    assert q.advice(story, sources=NO_SEVEN, visuals=True) == []


# ---------------------------------------------------------------------------
# 4. Advice (R-advice)
# ---------------------------------------------------------------------------
def _with_water_hero(hero) -> dict:
    story = _base()
    story["topics"][3] = _visual("water", hero)
    return story


def _advice_variants() -> dict:
    """One story per advice rule, each the base story with one change. The two emphasis stories share a rule."""
    nine = "Our volunteers share the weekly watering, the weeding and the harvest, so every bed in the garden "
    subtitle_121 = (nine + "stays healthy all season long")[:121]
    assert len(subtitle_121) == 121
    two_lists = _base()
    two_lists["topics"].insert(2, _pts("tools", "The tools we share", ["Two spades", "One hose"]))
    return {
        "node-value": _with_water_hero(_row3("Collect every reading")),  # 21 characters
        "node-sub": _with_water_hero(_row(
            _node("Collect", emphasis=True, sub="Read every meter in the garden"[:30] + "s"),  # 31 characters
            _node("Clean"), _node("Publish"))),
        "row-width": _with_water_hero(_row(*([_node("Part one", emphasis=True)]
                                             + [_node(f"Part {w}") for w in ("two", "three", "four", "five", "six")]))),
        "emphasis-none": _with_water_hero(_row(_node("Collect"), _node("Clean"), _node("Publish"))),
        "emphasis-two": _with_water_hero(_row(_node("Collect", emphasis=True), _node("Clean", emphasis=True),
                                              _node("Publish"))),
        "long-string": _deck(*_base()["topics"][1:], subtitle=subtitle_121),
        "two-lists": two_lists,
        "share": _share_deck(),
    }


def _advice_near_misses() -> dict:
    """The same changes one step short of each rule: no advice."""
    nine = "Our volunteers share the weekly watering, the weeding and the harvest, so every bed in the garden "
    subtitle_120 = (nine + "stays healthy all season long")[:120]
    return {
        "node-value-20": _with_water_hero(_row3("Collect each reading")),
        "node-sub-30": _with_water_hero(_row(
            _node("Collect", emphasis=True, sub="Read every meter in the garden"), _node("Clean"), _node("Publish"))),
        "row-of-five": _with_water_hero(_row(*([_node("Part one", emphasis=True)]
                                               + [_node(f"Part {w}") for w in ("two", "three", "four", "five")]))),
        "subtitle-120": _deck(*_base()["topics"][1:], subtitle=subtitle_120),
        "four-topics-share-0.25": _four_share_deck(),
    }


def test_4_the_base_story_draws_no_advice_and_no_finding():
    story = _clean_build(_base())
    q = _quality()
    assert q.advice(story) == []
    assert q.findings(story, sources=None) == []


def test_4_each_advice_rule_gives_exactly_one_line_and_never_a_finding():
    variants = {name: _clean_build(s) for name, s in _advice_variants().items()}
    vis = variants["node-value"]["topics"][3]["visual"]["hero"]["parts"][0]["value"]
    sub = variants["node-sub"]["topics"][3]["visual"]["hero"]["parts"][0]["sub"]
    assert (len(vis), len(sub)) == (21, 31)
    assert len(variants["row-width"]["topics"][3]["visual"]["hero"]["parts"]) == 6
    share = variants["share"]
    assert len(_content(share)) == 5 and sum(_kit().general_is_diagram(t) for t in _content(share)) == 1
    q = _quality()
    lines = {}
    for name, story in variants.items():
        got = q.advice(story)
        assert len(got) == 1, f"{name}: {got}"
        lines[name] = got[0]
        assert q.findings(story, sources=None) == [], f"{name}: advice is never a finding"
        assert q.codes(got) == [], f"{name}: an advice line is not a finding code"
    # Every rule says something of its own (the two emphasis stories may share one sentence).
    rules = {k: v for k, v in lines.items() if k != "emphasis-two"}
    assert len(set(rules.values())) == len(rules), lines
    assert lines["emphasis-two"] not in {v for k, v in rules.items() if k != "emphasis-none"}


def test_4_one_step_short_of_each_rule_gives_no_advice():
    misses = {name: _clean_build(s) for name, s in _advice_near_misses().items()}
    four = misses["four-topics-share-0.25"]
    assert len(_content(four)) == 4 and sum(_kit().general_is_diagram(t) for t in _content(four)) == 1
    q = _quality()
    for name, story in misses.items():
        assert q.advice(story) == [], name


def test_4_a_long_say_or_cue_is_not_on_the_slide_so_draws_no_advice():
    # "say" (read aloud) and "cue" (the presenter's action) show only in the presenter view, never on the slide.
    long_line = "We spoke about this at length last week, and the team agreed the first review should come before " \
                "anything else is changed in the garden plan."
    assert len(long_line) > 120
    story = _base()
    story["topics"][1]["say"] = long_line
    story["topics"][2]["cue"] = long_line
    q = _quality()
    assert q.advice(_clean_build(story)) == []
    story["topics"][1]["eyebrow"] = long_line  # on the slide: the rule still reads it
    assert len(q.advice(G.normalize_general(story))) == 1


def test_4_htmlit_deck_advice_warnings_and_plain_warnings_are_unchanged(monkeypatch):
    stories = [_clean_build(s) for s in list(_advice_variants().values()) + [
        _five_no_diagram(), _three_findings_deck("7 days"), _figure_deck("7 days")]]
    stories.append(G.normalize_general(_twelve_one_section()))
    q = _quality()

    def today(story):
        return (htmlit_deck.advice(story), htmlit_deck.warnings(story), htmlit_deck.plain_warnings(story))

    live = [today(s) for s in stories]
    quality_lines = set()
    for s in stories:
        quality_lines |= set(q.advice(s, sources=NO_SEVEN)) | set(q.findings(s, sources=NO_SEVEN, visuals=True))
    assert quality_lines, "the stories draw quality lines"
    monkeypatch.setattr(q, "findings", lambda *a, **k: [])
    monkeypatch.setattr(q, "advice", lambda *a, **k: [])
    htmlit_deck.clear_build_cache()
    assert [today(s) for s in stories] == live
    for adv, warn, plain in live:
        assert not quality_lines & (set(adv) | set(warn) | set(plain))


# ---------------------------------------------------------------------------
# 4c. Fixed wording (no menu)
# ---------------------------------------------------------------------------
def test_4c_the_templates_are_the_three_fixed_sentences():
    q = _quality()
    assert q.FINDING_TEMPLATES == TEMPLATES


@pytest.mark.parametrize("code", sorted(TEMPLATES))
def test_4c_no_template_uses_a_banned_term_as_a_whole_word(code):
    q = _quality()
    wording = q.FINDING_TEMPLATES[code].replace("{id}", "").replace("{value}", "")
    for term in BANNED_TERMS:
        assert not re.search(r"\b" + re.escape(term) + r"\b", wording.casefold()), (code, term)


def test_4c_the_banned_word_check_matches_whole_words_only():
    # The check itself: "stated" and "shows" pass, "states" and "row" would not.
    def hits(text):
        return [t for t in BANNED_TERMS if re.search(r"\b" + re.escape(t) + r"\b", text.casefold())]

    assert hits("Use only stated numbers. It shows the order.") == []
    assert hits("Show the states in a row.") == ["row", "states"]


def test_4c_codes_recognizes_each_filled_sentence_and_nothing_else():
    q = _quality()
    assert q.codes([NO_DIAGRAM]) == ["no-diagram"]
    assert q.codes([_seq("growth")]) == ["sequence-as-points"]
    assert q.codes([_unsourced("growth", "12")]) == ["unsourced-figure"]
    assert q.codes([PARTS_ADVICE, 'deck: em-dash "—": use a comma or a period, never a long dash']) == []


def test_stats_counts_content_topics_diagrams_and_parts():
    share = _clean_build(_share_deck())
    base = _clean_build(_base())
    q = _quality()
    s = q.stats(share)
    assert (s["content"], s["diagrams"], s["diagram_share"]) == (5, 1, pytest.approx(0.2))
    assert {k: v for k, v in s["parts"].items() if v} == {}
    b = q.stats(base)
    assert (b["content"], b["diagrams"], b["diagram_share"]) == (3, 2, pytest.approx(2 / 3))
    assert {k: v for k, v in b["parts"].items() if v} == {"row": 1, "node": 3}


# ---------------------------------------------------------------------------
# Writer helpers
# ---------------------------------------------------------------------------
def _saved(run) -> dict:
    loaded = htmlit_deck.load(run.session_id)
    assert loaded is not None, "nothing was saved"
    return loaded["story"]


def _the_reply(run) -> str:
    [reply] = run.replies
    return reply.text


def _wrote(story) -> str:
    return f"Wrote the story and built the html-it deck: {htmlit_deck.topic_count(story)} topics."


def _warnings_block(*lines) -> str:
    return "\n\n" + WARNINGS_LEAD + "".join(f"\n- {w}" for w in lines)


def _advice_block(lines) -> str:
    return "\n\n" + ADVICE_LEAD_TEXT + "".join(f"\n- {a}" for a in lines)


def _assert_saved(run, answer: dict) -> None:
    assert run.error is None and run.updates == {"htmlit_saved": scoped(run.turn_id, True)}
    assert _saved(run)["topics"] == G.normalize_general(answer)["topics"]


# ---------------------------------------------------------------------------
# 4b. The reply lists the advice, after the warnings block
# ---------------------------------------------------------------------------
def test_4b_the_advice_lead_is_the_fixed_sentence():
    assert sw.ADVICE_LEAD == ADVICE_LEAD_TEXT


def test_4b_a_clean_answer_that_draws_quality_advice_saves_in_one_call_and_lists_it(writer_env):
    story = _twelve_one_section()
    assert htmlit_deck.advice(story) == [PARTS_ADVICE]
    run = writer_env.run(answers=[{"story": story}, {"story": story}], intent="build")
    assert run.model_calls == 1 and len(run.built) == 1
    _assert_saved(run, story)
    saved = _saved(run)
    q = _quality()
    lines = q.advice(saved, sources=sw.sources_text(run.payloads[0]), visuals=False)
    assert len(lines) >= 2, "the fixture draws quality advice (two lists in a row, the share, its figure)"
    assert _the_reply(run) == _wrote(saved) + _warnings_block(PARTS_ADVICE) + _advice_block(lines)


def test_4b_a_clean_four_topic_answer_has_no_advice_block(writer_env):
    run = writer_env.run(answers=[{"story": _four_raw()}, {"story": _four_raw()}], intent="build")
    assert run.model_calls == 1
    assert _the_reply(run) == "Wrote the story and built the html-it deck: 4 topics."
    assert ADVICE_LEAD_TEXT not in _the_reply(run)


# ---------------------------------------------------------------------------
# 5. The retry lane
# ---------------------------------------------------------------------------
NUMBERED = ["1. Collect", "2. Clean", "3. Publish"]


def test_5_a_sequence_finding_gets_one_retry_carrying_it_and_a_clean_retry_is_saved(writer_env):
    first = _steps_deck(NUMBERED)
    clean = _steps_deck(["Herbs", "Tomatoes", "Beans"])
    _clean_build(first), _clean_build(clean)
    run = writer_env.run(answers=[{"story": first}, {"story": clean}, {"story": clean}], intent="build")
    assert run.model_calls == 2
    assert [b.errors for b in run.built] == [None, [_seq("steps")]], "the retry's feedback is the finding alone"
    assert "- " + _seq("steps") in run.prompts[1]
    _assert_saved(run, clean)
    assert _the_reply(run) == _wrote(_saved(run))


def test_5_a_retry_that_keeps_the_finding_is_saved_and_lists_it_under_the_warnings_lead(writer_env):
    first = _steps_deck(NUMBERED)
    retry = _steps_deck(["First, ask", "Then, build", "Finally, ship"], title="How the beds get planted")
    _clean_build(first), _clean_build(retry)
    run = writer_env.run(answers=[{"story": first}, {"story": retry}, {"story": retry}], intent="build")
    assert run.model_calls == 2, "the stub is called at most twice"
    assert [b.errors for b in run.built] == [None, [_seq("steps")]]
    _assert_saved(run, retry)  # a tie (one finding each) keeps the retry
    reply = _the_reply(run)
    assert reply == _wrote(_saved(run)) + _warnings_block(_seq("steps"))
    assert ADVICE_LEAD_TEXT not in reply


def test_5_toggle_on_an_unstated_figure_spends_the_retry_on_the_node_s_own_path(writer_env, monkeypatch):
    monkeypatch.setattr(sw, "visuals_on", lambda: True)
    first = _figure_deck("7 days")
    clean = _figure_deck("A week")
    _clean_build(first), _clean_build(clean)
    assert "7" not in REQUEST
    run = writer_env.run(answers=[{"story": first}, {"story": clean}, {"story": clean}], intent="build")
    assert "7" not in sw.sources_text(run.payloads[0])
    assert run.model_calls == 2
    assert [b.errors for b in run.built] == [None, [_unsourced("repair-time", "7")]]
    assert "- " + _unsourced("repair-time", "7") in run.prompts[1]
    _assert_saved(run, clean)
    assert _the_reply(run) == _wrote(_saved(run))


def test_5_toggle_on_a_figure_the_request_states_makes_one_call(writer_env, monkeypatch):
    monkeypatch.setattr(sw, "visuals_on", lambda: True)
    first = _figure_deck("7 days")
    run = writer_env.run(answers=[{"story": first}, {"story": first}], intent="build",
                         user_request=REQUEST + ". Most repairs take 7 days.")
    assert run.model_calls == 1 and len(run.built) == 1
    _assert_saved(run, first)
    assert _the_reply(run) == _wrote(_saved(run))


def test_5_toggle_on_the_retry_is_checked_with_the_sources_too(writer_env, monkeypatch):
    # First: one sequence finding. Retry: one unstated figure (toggle on). A tie keeps the retry, and its finding is
    # listed, which it can only be if the retry's own check had the sources.
    monkeypatch.setattr(sw, "visuals_on", lambda: True)
    first = _steps_deck(NUMBERED)
    retry = _figure_deck("7 days")
    _clean_build(first), _clean_build(retry)
    run = writer_env.run(answers=[{"story": first}, {"story": retry}, {"story": retry}], intent="build")
    assert run.model_calls == 2
    _assert_saved(run, retry)
    assert _the_reply(run) == _wrote(_saved(run)) + _warnings_block(_unsourced("repair-time", "7"))


def test_5_toggle_off_an_unstated_figure_is_advice_one_call_never_a_retry(writer_env):
    assert sw.visuals_on() is False
    first = _figure_deck("7 days")
    _clean_build(first)
    run = writer_env.run(answers=[{"story": first}, {"story": first}], intent="build")
    assert run.model_calls == 1
    assert len(run.built) == 1 and run.built[0].errors is None, "the retry prompt was built"
    _assert_saved(run, first)
    reply = _the_reply(run)
    assert reply == _wrote(_saved(run)) + _advice_block([_unsourced("repair-time", "7")])
    assert WARNINGS_LEAD not in reply


def test_5_visuals_on_is_off_in_this_release():
    assert sw.visuals_on() is False


# ---------------------------------------------------------------------------
# 6. The better answer is kept (correction 34: gaps plus non-advice warnings; advice never counts)
# ---------------------------------------------------------------------------
def test_6_a_first_answer_with_fewer_findings_than_its_retry_is_kept(writer_env):
    first = _steps_deck(NUMBERED)
    retry = _three_findings_deck()
    _clean_build(first)
    q = _quality()
    assert sorted(q.codes(q.findings(_clean_build(retry), sources=None))) == [
        "no-diagram", "sequence-as-points", "sequence-as-points"]
    run = writer_env.run(answers=[{"story": first}, {"story": retry}, {"story": retry}], intent="build")
    assert run.model_calls == 2
    _assert_saved(run, first)
    assert _the_reply(run) == _wrote(_saved(run)) + _warnings_block(_seq("steps"))


def test_6_on_a_tie_the_retry_is_kept_and_advice_lines_never_count(writer_env):
    # The retry has one finding, like the first answer, plus html-it's parts advice and quality advice: those never
    # count, so it is a tie, and the retry is kept.
    first = _steps_deck(NUMBERED)
    retry = _twelve_one_section()
    retry["topics"][2] = {"kind": "points", "id": "beds", "title": "The beds we have",
                          "points": ["First, dig", "Then, plant"]}
    _clean_build(first)
    normalized = G.normalize_general(retry)
    assert htmlit_deck.check_story(normalized, links=True).errors == []
    assert htmlit_deck.advice(retry) == [PARTS_ADVICE]
    q = _quality()
    assert q.findings(normalized, sources=None) == [_seq("beds")]
    assert q.advice(normalized), "the retry draws quality advice too"
    run = writer_env.run(answers=[{"story": first}, {"story": retry}, {"story": retry}], intent="build")
    assert run.model_calls == 2
    _assert_saved(run, retry)
    reply = _the_reply(run)
    assert reply.startswith(_wrote(_saved(run)) + _warnings_block(PARTS_ADVICE, _seq("beds")))


# ---------------------------------------------------------------------------
# 7. The quality check never blocks a Story view save
# ---------------------------------------------------------------------------
@pytest.fixture
def app_client(env, monkeypatch):  # noqa: F811
    yield _AppClient(env, monkeypatch)


def test_7_save_story_edit_saves_a_story_with_all_three_findings(app_client):
    app = app_client
    edit = _three_findings_deck("7 days")
    normalized = _clean_build(edit)
    q = _quality()
    assert sorted(set(q.codes(q.findings(normalized, sources="", visuals=True)))) == [
        "no-diagram", "sequence-as-points", "unsourced-figure"]
    v1 = app.store_via_save_story(copy.deepcopy(_base()))
    assert htmlit_deck.save_story_edit(app.sid, copy.deepcopy(edit), expected_version=v1) == {"version": v1 + 1}
    saved = htmlit_deck.load(app.sid)["story"]
    assert saved["topics"] == normalized["topics"]


# ---------------------------------------------------------------------------
# 8. Advice never spends the retry
# ---------------------------------------------------------------------------
def test_8_an_answer_with_quality_advice_only_makes_one_call_and_lists_the_advice(writer_env):
    story = _deck(
        _pts("beds", "Three beds open this spring", ["Herbs", "Tomatoes", "Beans"]),
        _pts("tools", "The tools we share", ["Two spades", "One hose"]),
        _compare(),
        _close(),
        _figures("repair-time", "7 days"),
    )
    normalized = _clean_build(story)
    assert htmlit_deck.advice(story) == []
    assert sum(_kit().general_is_diagram(t) for t in _content(normalized)) == 2 and len(_content(normalized)) == 5
    request = REQUEST + ". Most repairs take 7 days."
    q = _quality()
    assert q.findings(normalized, sources=request, visuals=True) == []
    lines = q.advice(normalized, sources=request)
    assert len(lines) == 2, "two lists in a row and a share of 0.4"
    run = writer_env.run(answers=[{"story": story}, {"story": story}], intent="build", user_request=request)
    assert run.model_calls == 1, "quality advice spent the retry"
    _assert_saved(run, story)
    assert _the_reply(run) == _wrote(_saved(run)) + _advice_block(
        q.advice(_saved(run), sources=sw.sources_text(run.payloads[0])))
