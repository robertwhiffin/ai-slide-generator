# ruff: noqa: F811 — the story writer's fixtures are imported, then requested by name.
"""Task 15: html-it's story warnings and hard prose-lint findings join the story writer's one retry.

Brief: ``TASK-15-story-warnings-retry.md``. Contract W1-W7:
``task-15-constraints.md``.

* A first answer with hard findings (a hard lint result in the built deck or runbook, or one of html-it's
  ``story_warnings``) gets the existing single retry, the model-facing lines of ``htmlit_deck.warnings`` fed back
  under the existing retry lead. A clean answer makes exactly one model call and today's reply, byte for byte.
* Findings left after the retry never fail the turn: the deck is saved and the reply lists them in plain words
  (``htmlit_deck.plain_warnings``) under ``story_writer.WARNINGS_LEAD``. A pasted story is listed, never retried.
* Soft lint results (context-section banned words, one-capital-and-digits acronyms) are never fed back or shown.
* ``check_story`` itself computes no findings; ``StoryCheck`` keeps ``(errors, gaps)`` positional.

Every turn runs ``story_writer_node`` through ``writer_env`` (the real runtime over a fake model queue, the real
database): model calls are counted, prompts and the replies and stored stories read from what really happened.
Not-yet-existing names are looked up with ``getattr`` so each test fails on its own.

The finding stories are the clean POV fixture with one thing changed, each checked here against the real kit:
html-it rewrites a story's long dashes to commas before it builds (``clean_story``) and expands the acronyms it
knows (KPI), so the dash rules are exercised through a faked lint, and the acronym is ``DMA`` (district metered
area), which html-it does not expand.
"""
from __future__ import annotations

import copy
import json
from typing import List

import pytest

from src.services import htmlit_deck
from src.services import htmlit_general
from src.services.graph import story_writer as sw
from src.services.graph.state import scoped
from tests.unit.test_htmlit_story_writer import (  # noqa: F401 (fixtures, stories and reply helpers)
    DEMO,
    NO_WS,
    POV,
    architect_harness,
    graph_env,
    graph_env_threadsafe,
    writer_env,
    _revised,
    _wrote,
    EXAMPLE_ADVICE,
)

WARNINGS_LEAD = "html-it's writing check still flags these on the slides or the talk track:"
FEEDBACK_LEAD = "Your last answer did not build. Fix every one of these and return the whole story again:"
GAPS_LEAD = (
    "These topics read their build lines with Builds off, because they have no whole-slide script yet:"
)
DOCS_GAPS_LEAD = "These names on the platform slide have no docs page in Tellr's list, so they show without a link:"
UNLISTED = {"name": "Partner identity provider", "layer": "Unified governance", "c": "Control",
            "shows": "People sign in once."}


# ---------------------------------------------------------------------------
# The finding stories (each is POV with one change; POV itself has no hard finding)
# ---------------------------------------------------------------------------


def _dma(story: dict) -> dict:
    """An unexpanded two-capital acronym in the story topic's headline: on the deck only."""
    out = copy.deepcopy(story)
    out.setdefault("deck", {}).setdefault("story", {})["title_lead"] = "One network,"
    out["deck"]["story"]["title_accent"] = "one ranked repair list per DMA"
    return out


def _spine(story: dict) -> dict:
    """A hard banned word in the resolution: in the runbook only."""
    out = copy.deepcopy(story)
    out["story"]["resolution"] += " It is the spine of the plan."
    return out


def _plus(story: dict) -> dict:
    """A "+" for "and" in the decision: on the deck and in the runbook."""
    out = copy.deepcopy(story)
    out["decision"] = "Which mains + districts should crews repair next to cut leakage fastest?"
    return out


def _company(story: dict) -> dict:
    """The company's first word matches html-it's worked example (Meridian Regional Health), in another vertical."""
    out = copy.deepcopy(story)
    out["story"]["company"] = "Meridian Water, a regional water utility (fictional)"
    return out


def _soft(story: dict) -> dict:
    """Only soft lint results: a context-section banned word ("legacy") and a one-capital acronym ("S3")."""
    out = copy.deepcopy(story)
    out["next_step"] += " Map the legacy S3 data first."
    return out


def _unlisted(story: dict) -> dict:
    out = copy.deepcopy(story)
    out["products"].append(dict(UNLISTED))
    return out


def _bad_link(story: dict) -> dict:
    out = copy.deepcopy(story)
    out["products"][0]["shows"] = "javascript:alert(1)"
    return out


DMA = _dma(POV)
SPINE = _spine(POV)
PLUS = _plus(POV)
COMPANY = _company(POV)
SOFT = _soft(POV)
BROKEN = {"title": "x"}

# The model-facing lines (W2).
DMA_LINE = 'deck: unexpanded-acronym "DMA": spell it out where it first appears, as Full Name (DMA)'
SPINE_LINE = 'runbook: banned-word "spine": rephrase without this word'
PLUS_DECK = 'deck: plus-for-and "+": write "and", never "+"'
PLUS_RUNBOOK = 'runbook: plus-for-and "+": write "and", never "+"'
COMPANY_LINE = (
    "the company name matches html-it's worked example (Meridian Regional Health); use the demo's own name, "
    "or describe the company plainly if its README names none"
)
DEMO_LINE = (
    "these topics use the default headline: intro, live_demo, one_decision, platform, phases, close. "
    "Set title_lead and title_accent for each, as a conclusion about this demo"
)

# The person-facing lines (W2).
DMA_PLAIN = '"DMA" is not spelled out where it first appears. Write the full name first, then "(DMA)".'
SPINE_PLAIN = "The word \"spine\", which html-it's house style leaves out."
PLUS_PLAIN = 'A "+" used for "and". Write "and" instead.'
COMPANY_PLAIN = "The company name is the one in html-it's worked example. Use the company's own name."
DEMO_PLAIN = (
    "These slides keep html-it's default headline: intro, live demo, one decision, platform, phases, close. "
    "Give each its own headline."
)

FINDING_CASES = [
    pytest.param(DMA, [DMA_LINE], [DMA_PLAIN], id="acronym-on-the-deck"),
    pytest.param(SPINE, [SPINE_LINE], [SPINE_PLAIN], id="banned-word-in-the-runbook"),
    pytest.param(PLUS, [PLUS_DECK, PLUS_RUNBOOK], [PLUS_PLAIN], id="plus-on-both"),
    pytest.param(COMPANY, [COMPANY_LINE], [COMPANY_PLAIN], id="company-story-warning"),
    pytest.param(DEMO, [DEMO_LINE], [DEMO_PLAIN], id="default-headline-story-warning"),
]


def _docs(story: dict) -> dict:
    return htmlit_deck.with_product_docs(story)


# Task 17a (contract C1): every story a turn or a Story view save stores carries its effective deck.builds. A story
# with no field builds as Medium, on big-picture and story.
MEDIUM = {"level": "medium", "topics": ["big-picture", "story"]}


def _medium(story: dict) -> dict:
    """*story* as it is stored after a turn or a Story view save: with exactly the Medium default deck.builds."""
    out = copy.deepcopy(story)
    out.setdefault("deck", {})["builds"] = copy.deepcopy(MEDIUM)
    return out


def _warnings_block(*plain: str) -> str:
    return "\n\n" + WARNINGS_LEAD + "\n" + "\n".join(f"- {line}" for line in plain)


def _feedback_block(lines: List[str]) -> str:
    return FEEDBACK_LEAD + "\n" + "\n".join(f"- {line}" for line in lines)


def _paste(story: dict) -> str:
    return "```json\n" + json.dumps(story) + "\n```"


def _plain_warnings(story: dict) -> list:
    fn = getattr(htmlit_deck, "plain_warnings", None)
    assert fn is not None, "htmlit_deck.plain_warnings does not exist"
    return fn(story)


def _check_warnings(check) -> list:
    assert hasattr(check, "warnings"), "StoryCheck has no warnings field"
    return check.warnings


def _kit_deck():
    return htmlit_deck.kit()["deck"]


def _kit_lint():
    return htmlit_deck.kit()["lint"]


@pytest.fixture(autouse=True)
def _fresh_build_cache():
    htmlit_deck.clear_build_cache()
    yield
    htmlit_deck.clear_build_cache()


# ---------------------------------------------------------------------------
# Preconditions: the stories are what this file says they are, on the real kit
# ---------------------------------------------------------------------------


def _hard_and_soft(story: dict):
    lint = _kit_lint()
    out = {}
    for which in ("deck.html", "runbook.html"):
        out[which] = [(f["rule"], f["match"], f["severity"])
                      for f in lint.lint_text(lint._strip_html(htmlit_deck.render(_docs(story), which)))]
    return out


@pytest.mark.parametrize("story", [POV, DMA, SPINE, PLUS, COMPANY, SOFT, DEMO])
def test_every_finding_story_builds_with_no_errors_and_no_gaps(story):
    check = htmlit_deck.check_story(_docs(story), links=True)
    assert check.errors == [] and check.gaps == []


def test_the_clean_and_soft_stories_carry_only_soft_lint_results_on_the_real_kit():
    for story in (POV, SOFT):
        for which, found in _hard_and_soft(story).items():
            assert found and all(sev != "hard" for _, _, sev in found), (which, found)
        assert _kit_deck().story_warnings(_docs(story)) == []
    soft = _hard_and_soft(SOFT)["runbook.html"]
    assert ("banned-word", "legacy", "context") in soft
    assert ("unexpanded-acronym", "S3", "context") in soft


# ---------------------------------------------------------------------------
# StoryCheck and check_story (W3, item l)
# ---------------------------------------------------------------------------


def test_story_check_gains_a_warnings_field_with_an_empty_default():
    a = htmlit_deck.StoryCheck(["e"], ["g"])
    b = htmlit_deck.StoryCheck([], [])
    assert (a.errors, a.gaps) == (["e"], ["g"])
    assert _check_warnings(a) == [] and _check_warnings(b) == []
    assert a.warnings is not b.warnings, "the default must be a fresh list (field(default_factory=list))"
    c = htmlit_deck.StoryCheck([], ["g"], ["w"])
    assert (c.errors, c.gaps, c.warnings) == ([], ["g"], ["w"])
    assert c.ok and b.ok and not a.ok
    with pytest.raises(Exception):
        c.warnings = []  # still frozen


@pytest.mark.parametrize("story", [DMA, PLUS, DEMO, COMPANY])
@pytest.mark.parametrize("links", [False, True])
def test_check_story_itself_computes_no_findings(story, links, monkeypatch):
    calls = {"story_warnings": 0, "lint_text": 0}
    real_sw, real_lint = _kit_deck().story_warnings, _kit_lint().lint_text

    def counting_sw(s):
        calls["story_warnings"] += 1
        return real_sw(s)

    def counting_lint(*a, **k):
        calls["lint_text"] += 1
        return real_lint(*a, **k)

    monkeypatch.setattr(_kit_deck(), "story_warnings", counting_sw)
    monkeypatch.setattr(_kit_lint(), "lint_text", counting_lint)
    check = htmlit_deck.check_story(_docs(story), links=links)
    assert (check.errors, check.gaps) == ([], [])
    assert _check_warnings(check) == []
    assert calls == {"story_warnings": 0, "lint_text": 0}


# ---------------------------------------------------------------------------
# htmlit_deck.warnings and plain_warnings, on the real kit (W1, W2, item j)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("story, lines, plain", FINDING_CASES)
def test_warnings_and_plain_warnings_for_each_finding_story(story, lines, plain):
    assert htmlit_deck.warnings(_docs(story)) == lines
    assert _plain_warnings(_docs(story)) == plain


@pytest.mark.parametrize("story", [POV, SOFT])
def test_a_clean_or_soft_story_has_no_findings(story):
    assert htmlit_deck.warnings(_docs(story)) == []
    assert _plain_warnings(_docs(story)) == []


def test_findings_run_deck_then_runbook_then_story_warnings_with_duplicates_removed():
    story = _docs(_company(_plus(_spine(_dma(POV)))))
    assert htmlit_deck.warnings(story) == [PLUS_DECK, DMA_LINE, PLUS_RUNBOOK, SPINE_LINE, COMPANY_LINE]
    # The "+" on both files is one plain line, where the deck found it first.
    assert _plain_warnings(story) == [PLUS_PLAIN, DMA_PLAIN, SPINE_PLAIN, COMPANY_PLAIN]


def test_the_smooth_scroll_check_is_not_run(monkeypatch):
    calls = []
    monkeypatch.setattr(_kit_lint(), "lint_html_behavior", lambda html: calls.append(1) or [])
    htmlit_deck.warnings(_docs(DMA))
    _plain_warnings(_docs(DMA))
    assert calls == []


def test_a_person_s_own_edits_are_never_linted():
    """deck.lines and deck.text are written as JSON script blocks, which the lint strips."""
    story = _docs(POV)
    story["deck"]["lines"] = {"big-picture/0": "The spine + the DMA plan.", "close/notes": "Mind the QQZ."}
    first = htmlit_deck.topics(POV)[0].id
    story["deck"]["text"] = {f"{first}/0": {"old": "x", "text": "Our spine + DMA words."}}
    assert htmlit_deck.check_story(story).ok
    assert htmlit_deck.warnings(story) == []
    assert _plain_warnings(story) == []


# The same faked lint results for each file, so the format of every hard rule is pinned, the dashes included.
_FAKE_LINT = [
    {"rule": "em-dash", "match": "—", "severity": "hard"},
    {"rule": "en-dash", "match": "–", "severity": "hard"},
    {"rule": "plus-for-and", "match": "+", "severity": "hard"},
    {"rule": "banned-word", "match": "spine", "severity": "hard"},
    {"rule": "banned-word", "match": "legacy", "severity": "context"},
    {"rule": "unexpanded-acronym", "match": "DMA", "severity": "hard"},
    {"rule": "unexpanded-acronym", "match": "S3", "severity": "context"},
    {"rule": "future-rule", "match": "zzz", "severity": "hard"},
    {"rule": "em-dash", "match": "—", "severity": "hard"},  # a repeat in the same file
]
_FAKE_LINES = [
    '"—": use a comma or a period, never a long dash',
    '"–": use a comma, a period or "to", never a short dash',
    '"+": write "and", never "+"',
    '"spine": rephrase without this word',
    '"DMA": spell it out where it first appears, as Full Name (DMA)',
    '"zzz"',
]
_FAKE_RULES = ["em-dash", "en-dash", "plus-for-and", "banned-word", "unexpanded-acronym", "future-rule"]
HEADLINE_FAKE = ("these topics use the default headline: intro, live_demo, one_decision. "
                 "Set title_lead and title_accent for each, as a conclusion about this demo")
OTHER_FAKE = "a warning html-it adds later, shown as written"


def _fake_kit(monkeypatch, story_ws):
    monkeypatch.setattr(_kit_lint(), "lint_text", lambda text, path="": copy.deepcopy(_FAKE_LINT))
    monkeypatch.setattr(_kit_deck(), "story_warnings", lambda story: list(story_ws))


def test_warnings_model_lines_for_every_hard_rule_exactly(monkeypatch):
    _fake_kit(monkeypatch, [COMPANY_LINE, HEADLINE_FAKE, OTHER_FAKE, COMPANY_LINE])
    expected = (
        [f"deck: {rule} {tail}" for rule, tail in zip(_FAKE_RULES, _FAKE_LINES)]
        + [f"runbook: {rule} {tail}" for rule, tail in zip(_FAKE_RULES, _FAKE_LINES)]
        + [COMPANY_LINE, HEADLINE_FAKE, OTHER_FAKE]
    )
    assert htmlit_deck.warnings(_docs(POV)) == expected


def test_plain_warnings_for_every_hard_rule_and_story_warning_exactly(monkeypatch):
    _fake_kit(monkeypatch, [COMPANY_LINE, HEADLINE_FAKE, OTHER_FAKE])
    assert _plain_warnings(_docs(POV)) == [
        "A long dash (—). Use a comma or a period instead.",
        'A short dash (–). Use a comma, a period or "to" instead.',
        'A "+" used for "and". Write "and" instead.',
        "The word \"spine\", which html-it's house style leaves out.",
        '"DMA" is not spelled out where it first appears. Write the full name first, then "(DMA)".',
        "html-it's writing check flags \"zzz\" (future-rule).",
        COMPANY_PLAIN,
        "These slides keep html-it's default headline: intro, live demo, one decision. Give each its own headline.",
        OTHER_FAKE,
    ]


# ---------------------------------------------------------------------------
# The retry (W3, items a, b, e, f, h, i)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("story, lines, plain", FINDING_CASES)
def test_a_hard_finding_gets_the_one_retry_with_its_model_facing_lines(writer_env, story, lines, plain):
    run = writer_env.run(answers=[{"story": story}, {"story": POV}, {"story": POV}], intent="build")
    assert run.model_calls == 2
    assert run.built[0].errors is None and FEEDBACK_LEAD not in run.prompts[0]
    assert run.built[1].errors == lines
    assert _feedback_block(lines) in run.prompts[1]
    stored = htmlit_deck.load(run.session_id)
    assert stored["version"] == 1 and stored["story"] == _medium(_docs(POV))
    [reply] = run.replies
    assert reply.text == _wrote(POV)  # the retry is clean, so nothing is listed
    assert run.updates == {"htmlit_saved": scoped(run.turn_id, True)}


def test_a_clean_write_makes_one_model_call_and_today_s_reply(writer_env):
    run = writer_env.run(answers=[{"story": POV}, {"story": POV}], intent="build")
    assert run.model_calls == 1
    assert [b.errors for b in run.built] == [None]
    [reply] = run.replies
    assert reply.text == _wrote(POV)
    assert htmlit_deck.load(run.session_id)["story"] == _medium(_docs(POV))


def test_a_clean_revise_makes_one_model_call_and_today_s_reply(writer_env):
    writer_env.store(_docs(POV))
    run = writer_env.run(answers=[{"story": copy.deepcopy(POV)}, {"story": POV}], intent="edit")
    assert run.model_calls == 1
    [reply] = run.replies
    assert reply.text == _revised(POV) + "\nNothing on the slides changed."


def test_soft_findings_are_neither_fed_back_nor_shown(writer_env):
    run = writer_env.run(answers=[{"story": SOFT}, {"story": POV}], intent="build")
    assert run.model_calls == 1
    assert htmlit_deck.load(run.session_id)["story"] == _medium(_docs(SOFT))
    [reply] = run.replies
    assert reply.text == _wrote(SOFT)
    assert "legacy" not in reply.text and "S3" not in reply.text


def test_an_unlisted_docs_name_alone_causes_no_retry(writer_env):
    """Task 13's ruling stands: an unlisted name is listed under DOCS_GAPS_LEAD only, never fed back."""
    story = _unlisted(POV)
    run = writer_env.run(answers=[{"story": story}, {"story": POV}], intent="build")
    assert run.model_calls == 1
    [reply] = run.replies
    assert reply.text == _wrote(story) + "\n\n" + DOCS_GAPS_LEAD + "\n- Partner identity provider"


def test_an_unlisted_docs_name_never_enters_a_warning_retry_s_feedback(writer_env):
    story = _unlisted(DMA)
    run = writer_env.run(answers=[{"story": story}, {"story": copy.deepcopy(story)}, {"story": POV}],
                         intent="build")
    assert run.model_calls == 2
    assert run.built[1].errors == [DMA_LINE]
    [reply] = run.replies
    assert reply.text == (_wrote(story) + "\n\n" + DOCS_GAPS_LEAD + "\n- Partner identity provider"
                          + _warnings_block(DMA_PLAIN))


# T12c (ruling M4): a fresh build is on the general route, so a malformed first answer is checked as general and
# must be followed by a general answer. The good answers are htmlit_general.GENERAL_EXAMPLE, clean, and the same
# story with one hard finding (the unexpanded DMA on a compare point, the same DMA_LINE as on the POV deck).
GENERAL = htmlit_general.GENERAL_EXAMPLE


def _general_dma() -> dict:
    out = copy.deepcopy(GENERAL)
    out["topics"][3]["left"]["points"][0] = "Each DMA has a familiar way of working."
    return out


GENERAL_DMA = _general_dma()


def _stored(story: dict) -> dict:
    """*story* as a fresh build's turn stores it: a general story normalized, with its docs and its builds."""
    if htmlit_general.is_general(story):
        return htmlit_deck.with_builds(htmlit_deck.with_product_docs(htmlit_general.normalize_general(story)))[0]
    return _medium(_docs(story))


def test_a_story_with_errors_retries_on_its_errors_alone(writer_env):
    """Findings are computed only on a story that built: a first answer with errors feeds back its errors only."""
    bad = _bad_link(DMA)
    errors = htmlit_deck.check_story(dict(_docs(bad), mode="general"), links=True).errors
    assert errors and all("DMA" not in e for e in errors)
    run = writer_env.run(answers=[{"story": bad}, {"story": GENERAL}, {"story": GENERAL}], intent="build")
    assert run.model_calls == 2
    assert run.built[1].errors == errors
    assert DMA_LINE not in run.built[1].errors
    assert htmlit_deck.load(run.session_id)["story"] == _stored(GENERAL)
    assert run.replies[0].text == _wrote(GENERAL) + EXAMPLE_ADVICE


def _gaps(story: dict) -> list:
    return htmlit_deck.check_story(_docs(story), links=True).gaps


_NO_WS_DMA = _dma(NO_WS)


@pytest.mark.parametrize(
    "answers, feedback, saved, reply_tail",
    [
        # T12c (ruling M4): after a malformed first answer the retry must be general.
        pytest.param([BROKEN, GENERAL_DMA], "errors", GENERAL_DMA, _warnings_block(DMA_PLAIN) + EXAMPLE_ADVICE,
                     id="errors-then-warnings"),
        pytest.param([_NO_WS_DMA, _NO_WS_DMA], "gaps+warnings", _NO_WS_DMA, "gaps+warnings", id="gaps-plus-warnings"),
        pytest.param([DMA, BROKEN], [DMA_LINE], DMA, _warnings_block(DMA_PLAIN), id="warnings-then-errors"),
        pytest.param([DMA, DMA], [DMA_LINE], DMA, _warnings_block(DMA_PLAIN), id="warnings-twice"),
        pytest.param([DMA, SPINE], [DMA_LINE], SPINE, _warnings_block(SPINE_PLAIN), id="warnings-then-other-warnings"),
        # Task A12 (R-check): the better answer is kept. DMA has one finding, NO_WS more gaps than that, so DMA stays.
        pytest.param([DMA, NO_WS], [DMA_LINE], DMA, _warnings_block(DMA_PLAIN), id="warnings-then-gaps"),
    ],
)
def test_the_retry_is_never_more_than_one(writer_env, answers, feedback, saved, reply_tail):
    # A third and a fourth answer are queued: a second retry would be counted, not crash.
    run = writer_env.run(answers=[{"story": copy.deepcopy(a)} for a in answers] + [{"story": POV}] * 2,
                         intent="build")
    assert run.model_calls == 2
    if feedback == "errors":
        feedback = htmlit_deck.check_story(dict(BROKEN, mode="general"), links=True).errors
    elif feedback == "gaps+warnings":
        feedback = _gaps(_NO_WS_DMA) + [DMA_LINE]
    assert run.built[1].errors == feedback
    stored = htmlit_deck.load(run.session_id)
    assert stored["version"] == 1 and stored["story"] == _stored(saved)
    gaps_block = "\n\n" + GAPS_LEAD + "\n" + "\n".join(f"- {g}" for g in _gaps(saved))
    if reply_tail == "gaps+warnings":
        reply_tail = gaps_block + _warnings_block(DMA_PLAIN)
    [reply] = run.replies
    assert reply.text == _wrote(saved) + reply_tail


def test_a_first_story_with_only_warnings_survives_a_broken_retry(writer_env):
    """The kept-story rule, unchanged: the first story built, the retry did not, so the first and its findings stay."""
    run = writer_env.run(answers=[{"story": DMA}, {"story": BROKEN}, {"story": POV}], intent="build")
    assert run.model_calls == 2
    stored = htmlit_deck.load(run.session_id)
    assert stored["version"] == 1 and stored["story"] == _medium(_docs(DMA))
    [reply] = run.replies
    assert reply.text == _wrote(DMA) + _warnings_block(DMA_PLAIN)
    assert run.updates == {"htmlit_saved": scoped(run.turn_id, True)} and run.error is None


# ---------------------------------------------------------------------------
# The reply (W4, item c)
# ---------------------------------------------------------------------------


def test_the_warnings_lead_is_exact():
    assert getattr(sw, "WARNINGS_LEAD", None) == WARNINGS_LEAD


@pytest.mark.parametrize("story, lines, plain", FINDING_CASES)
def test_findings_left_after_the_retry_are_listed_and_the_deck_is_saved(writer_env, story, lines, plain):
    run = writer_env.run(answers=[{"story": story}, {"story": copy.deepcopy(story)}, {"story": POV}],
                         intent="build")
    assert run.model_calls == 2
    assert run.built[1].errors == lines
    stored = htmlit_deck.load(run.session_id)
    assert stored["version"] == 1 and stored["story"] == _medium(_docs(story))
    [reply] = run.replies
    assert reply.text == _wrote(story) + _warnings_block(*plain)
    assert run.assistant_events == [reply.text]
    assert run.error is None and run.updates == {"htmlit_saved": scoped(run.turn_id, True)}


def test_a_revise_lists_its_findings_after_its_change_lines(writer_env):
    writer_env.store(_docs(POV))
    run = writer_env.run(answers=[{"story": DMA}, {"story": copy.deepcopy(DMA)}, {"story": POV}], intent="edit")
    assert run.model_calls == 2
    assert htmlit_deck.load(run.session_id)["version"] == 2
    [reply] = run.replies
    assert reply.text == (_revised(DMA) + "\nChanged: slide 4, One network, one ranked repair list per DMA."
                          + _warnings_block(DMA_PLAIN))


def test_the_warnings_block_follows_the_gaps_and_docs_gaps_blocks(writer_env):
    story = _unlisted(_NO_WS_DMA)
    gaps = _gaps(story)
    assert gaps
    run = writer_env.run(answers=[{"story": story}, {"story": copy.deepcopy(story)}, {"story": POV}],
                         intent="build")
    assert run.model_calls == 2
    assert run.built[1].errors == gaps + [DMA_LINE]
    [reply] = run.replies
    assert reply.text == (
        _wrote(story)
        + "\n\n" + GAPS_LEAD + "\n" + "\n".join(f"- {g}" for g in gaps)
        + "\n\n" + DOCS_GAPS_LEAD + "\n- Partner identity provider"
        + _warnings_block(DMA_PLAIN)
    )


# ---------------------------------------------------------------------------
# Pasted stories (W5, item d)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("story, lines, plain", FINDING_CASES)
def test_a_pasted_story_with_a_finding_is_saved_listed_and_never_sent_to_the_model(writer_env, story, lines, plain):
    run = writer_env.run(answers=[{"story": POV}], intent="build", user_request=_paste(story), deck_spec=None)
    assert run.model_calls == 0
    stored = htmlit_deck.load(run.session_id)
    assert stored["version"] == 1
    assert stored["story"] == _medium(htmlit_deck.with_product_docs(story, keep_from=story))
    [reply] = run.replies
    assert reply.text == _wrote(story) + _warnings_block(*plain)


def test_a_clean_pasted_story_keeps_today_s_reply(writer_env):
    run = writer_env.run(answers=[{"story": POV}], intent="build", user_request=_paste(SOFT), deck_spec=None)
    assert run.model_calls == 0
    [reply] = run.replies
    assert reply.text == _wrote(SOFT)


# ---------------------------------------------------------------------------
# Person edits (W6, item g)
# ---------------------------------------------------------------------------

MINE = {"big-picture/0": "My own opening line.", "close/notes": "Bring the pilot numbers."}


def test_a_person_s_edits_survive_a_warning_triggered_retry(writer_env):
    first = htmlit_deck.topics(POV)[0].id
    text = {f"{first}/0": {"old": "The slide's words.", "text": "My own words."}}
    stored = _docs(POV)
    stored["deck"]["lines"] = dict(MINE)
    stored["deck"]["text"] = copy.deepcopy(text)
    writer_env.store(stored)
    answer = copy.deepcopy(DMA)
    answer["deck"]["lines"] = {"big-picture/0": "The model's line."}
    answer["deck"]["text"] = {f"{first}/0": {"old": "x", "text": "The model's words."}}
    run = writer_env.run(answers=[{"story": copy.deepcopy(answer)}, {"story": copy.deepcopy(answer)},
                                  {"story": POV}], intent="edit")
    assert run.model_calls == 2
    assert run.built[1].errors == [DMA_LINE]
    saved = htmlit_deck.load(run.session_id)
    expected = _medium(_docs(answer))
    expected["deck"]["lines"] = MINE
    expected["deck"]["text"] = text
    assert saved["version"] == 2 and saved["story"] == expected


def test_a_person_s_own_words_with_a_finding_never_cause_a_retry(writer_env):
    stored = _docs(POV)
    stored["deck"]["lines"] = {"big-picture/0": "The spine + the DMA plan.", "close/notes": "Mind the QQZ."}
    writer_env.store(stored)
    run = writer_env.run(answers=[{"story": copy.deepcopy(POV)}, {"story": POV}], intent="edit")
    assert run.model_calls == 1
    assert htmlit_deck.load(run.session_id)["story"]["deck"]["lines"] == stored["deck"]["lines"]
    [reply] = run.replies
    assert reply.text == _revised(POV) + "\nNothing on the slides changed."


# ---------------------------------------------------------------------------
# Computing findings never fails a turn (W1, item k)
# ---------------------------------------------------------------------------


def _boom(*a, **k):
    raise RuntimeError("the kit failed while finding warnings")


def test_story_warnings_raising_never_fails_the_turn(writer_env, monkeypatch):
    monkeypatch.setattr(_kit_deck(), "story_warnings", _boom)
    run = writer_env.run(answers=[{"story": DEMO}, {"story": POV}], intent="build")
    assert run.model_calls == 1, "a failed story_warnings is no findings, so DEMO's headline warning is not fed back"
    assert htmlit_deck.load(run.session_id)["story"] == _medium(_docs(DEMO))
    [reply] = run.replies
    assert reply.text == _wrote(DEMO)


def test_story_warnings_raising_still_feeds_back_the_lint_findings(writer_env, monkeypatch):
    monkeypatch.setattr(_kit_deck(), "story_warnings", _boom)
    run = writer_env.run(answers=[{"story": DMA}, {"story": copy.deepcopy(DMA)}, {"story": POV}], intent="build")
    assert run.model_calls == 2
    assert run.built[1].errors == [DMA_LINE]
    [reply] = run.replies
    assert reply.text == _wrote(DMA) + _warnings_block(DMA_PLAIN)


def test_the_lint_raising_never_fails_the_turn(writer_env, monkeypatch):
    monkeypatch.setattr(_kit_lint(), "lint_text", _boom)
    run = writer_env.run(answers=[{"story": DMA}, {"story": POV}], intent="build")
    assert run.model_calls == 1
    assert htmlit_deck.load(run.session_id)["story"] == _medium(_docs(DMA))
    [reply] = run.replies
    assert reply.text == _wrote(DMA)


def test_the_lint_raising_still_feeds_back_the_story_warnings(writer_env, monkeypatch):
    monkeypatch.setattr(_kit_lint(), "lint_text", _boom)
    run = writer_env.run(answers=[{"story": DEMO}, {"story": copy.deepcopy(DEMO)}, {"story": POV}],
                         intent="build")
    assert run.model_calls == 2
    assert run.built[1].errors == [DEMO_LINE]
    [reply] = run.replies
    assert reply.text == _wrote(DEMO) + _warnings_block(DEMO_PLAIN)


def test_a_pasted_story_saves_when_both_finders_raise(writer_env, monkeypatch):
    monkeypatch.setattr(_kit_deck(), "story_warnings", _boom)
    monkeypatch.setattr(_kit_lint(), "lint_text", _boom)
    story = _company(DMA)
    run = writer_env.run(answers=[{"story": POV}], intent="build", user_request=_paste(story), deck_spec=None)
    assert run.model_calls == 0
    assert htmlit_deck.load(run.session_id)["story"] == _medium(htmlit_deck.with_product_docs(story, keep_from=story))
    [reply] = run.replies
    assert reply.text == _wrote(story)
