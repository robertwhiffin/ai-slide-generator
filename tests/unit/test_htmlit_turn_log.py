# ruff: noqa: F811 — the writer_env fixtures are imported, then requested by name.
"""Task A13: one content-free log line per story-writer turn.

Behaviour under test (plan A13; supervisor rulings R13-route, R13-codes, R13-stats, R13-calls, R13-once,
R13-no-content; correction 36):

* ``story_writer_node`` logs exactly one ``html-it turn:`` record per turn at INFO on the module's logger: after the
  answer is chosen and before it returns, and also before ``HtmlitStoryNotBuiltError`` leaves the node. Never one per
  model call.
* The line is ``story_writer.turn_log_line``: fixed field names in a fixed order, then codes, counts and numbers. No
  title, topic text, request, id, path or error sentence.
* ``story_writer.problem_code(line, *, where)`` maps each check line to a code (rules 1 to 9, first match wins).
* ``AgentRuntime.run_code_owned_prompt`` takes an optional keyword ``observation``. Without one it behaves exactly as
  before; with one it fills ``model_latency_ms`` and ``output_tokens``.

The model is stubbed behind a real runtime (``writer_env`` and its ``QueueAdapter``, from
``test_htmlit_story_writer``; correction G5). The adapter instance is wrapped only to move a fake
``time.perf_counter`` clock and to report token usage through the runtime's own seam,
``agent_runtime.report_model_token_usage``, which records only while an observation is in flight. So
``out_tokens`` holds a number only when the story writer really passes ``observation=``.

The fake clock moves 40 s (then 38.5 s) inside each model call and 0.25 s inside ``with_product_docs`` (which
``_call`` runs after the model returns). The observation's latency is the model call alone, so ``latency_ms`` reads
40000 and 38500; a ``_call``-wide fallback would read 40250 and 38750.

``sw.turn_log_line`` and ``sw.problem_code`` are read at use, so a missing name fails each test on its own line.
"""

from __future__ import annotations

import copy
import inspect
import json
import logging
import time
from typing import Dict, List, Optional

import pytest

from src.services import agent_runtime, htmlit_deck
from src.services import htmlit_general as G
from src.services import htmlit_quality as Q
from src.services.agent_runtime import AgentAssemblyContext, AgentRuntime, RunObservation
from src.services.agent_runtime_identity import RecordingAgentInvocationIdentitySink
from src.services.graph import story_writer as sw
from tests.unit.conftest_graph import graph_env  # noqa: F401  (a fixture writer_env requests)
from tests.unit.test_htmlit_story_writer import (  # noqa: F401  (fixtures)
    NO_WS,
    POV,
    TURN,
    BuilderLoader,
    QueueAdapter,
    _no_turn_state_leaks,
    _parse_error,
    writer_env,
)

SW_LOGGER = sw.logger.name
LEAD = "html-it turn: "
FIELDS = ["route", "visuals", "retry", "codes", "content", "diagrams", "share", "parts", "calls", "out_tokens",
          "out_chars", "latency_ms"]

# The brief's example line, field for field.
EXAMPLE_LINE = ("html-it turn: route=general visuals=off retry=yes codes=schema,no-diagram content=8 diagrams=5 "
                "share=0.62 parts=node:12,row:3 calls=2 out_tokens=5120,na out_chars=18011,17402 "
                "latency_ms=40120,38807")


# ---------------------------------------------------------------------------
# Stories (a neutral topic: a community garden's season)
# ---------------------------------------------------------------------------
def _node(value, **more) -> dict:
    return dict({"part": "node", "value": value}, **more)


def _garden() -> dict:
    """Three content topics (a plain list, a compare, a visual row of three nodes), normalized: no error, gap,
    finding or advice. ``htmlit_quality.stats`` gives content 3, diagrams 2, parts ``{"row": 1, "node": 3}``."""
    return G.normalize_general({"mode": "general", "title": "The garden's season plan", "topics": [
        {"kind": "title", "id": "opening", "title": "The garden's season plan"},
        {"kind": "points", "id": "beds", "title": "Three beds open this spring", "points": ["Herbs", "Tomatoes",
                                                                                           "Beans"]},
        {"kind": "compare", "id": "watering", "title": "Water by hand or by timer",
         "left": {"label": "Today", "points": ["Volunteers water each evening."]},
         "right": {"label": "Next season", "points": ["A timer waters at dawn."]}},
        {"kind": "points", "id": "water", "title": "How the water moves",
         "visual": {"hero": {"part": "row", "parts": [_node("Collect", emphasis=True), _node("Clean"),
                                                      _node("Publish")]}}},
    ]})


def _broken_garden() -> dict:
    """The garden with an integer list point and a ``javascript:`` link: a jsonschema error, a general-structure
    error and a URL error, in that order."""
    story = _garden()
    story["topics"][1]["points"][1] = 3
    story["topics"][1]["links"] = [{"label": "Docs", "url": "javascript:alert(1)"}]
    return story


def _chars(story: dict) -> str:
    return str(len(json.dumps(story, ensure_ascii=False)))


def _assert_fixed(story: dict) -> None:
    """*story* comes back from normalization and the docs links unchanged, so ``out_chars`` reads the same whether
    it is measured on the answer as validated or on the story ``_call`` returns."""
    assert G.normalize_general(copy.deepcopy(story)) == story
    for databricks in (False, True):
        assert htmlit_deck.with_product_docs(copy.deepcopy(story), databricks=databricks) == story


# ---------------------------------------------------------------------------
# Harness: the turn's records, the fake clock and the token seam
# ---------------------------------------------------------------------------
def _turn_records(caplog) -> List[logging.LogRecord]:
    return [r for r in caplog.records if r.name == SW_LOGGER and r.getMessage().startswith(LEAD.strip())]


def _fields(record: logging.LogRecord) -> Dict[str, str]:
    """The record's ``name=value`` fields, after checking the lead and the exact field order."""
    message = record.getMessage()
    assert message.startswith(LEAD), message
    pairs = [p.split("=", 1) for p in message[len(LEAD):].split(" ")]
    assert all(len(p) == 2 for p in pairs), message
    assert [k for k, _ in pairs] == FIELDS, message
    return dict(pairs)


def _one_turn_line(caplog) -> Dict[str, str]:
    records = _turn_records(caplog)
    assert len(records) == 1, f"expected exactly one html-it turn record, got {[r.getMessage() for r in records]}"
    assert records[0].levelno == logging.INFO
    return _fields(records[0])


def _instrument(writer_env, monkeypatch, *, latencies=(), tokens=()) -> None:
    """A fake ``time.perf_counter`` that moves only inside each model call (by ``latencies[i]`` seconds) and inside
    ``with_product_docs`` (0.25 s); the adapter reports ``tokens[i]`` output tokens through the runtime's seam."""
    clock = [1000.0]
    monkeypatch.setattr(time, "perf_counter", lambda: clock[0])
    adapter = writer_env.base.rt.adapter
    real_invoke = adapter.invoke
    seen = [0]

    def invoke(**kwargs):
        i = seen[0]
        seen[0] += 1
        clock[0] += latencies[i] if i < len(latencies) else 0.0
        out = tokens[i] if i < len(tokens) else None
        agent_runtime.report_model_token_usage(input_tokens=11, output_tokens=out)
        return real_invoke(**kwargs)

    monkeypatch.setattr(adapter, "invoke", invoke)
    real_docs = htmlit_deck.with_product_docs

    def docs(*args, **kwargs):
        clock[0] += 0.25
        return real_docs(*args, **kwargs)

    monkeypatch.setattr(htmlit_deck, "with_product_docs", docs)


@pytest.fixture
def turn_log(caplog):
    caplog.set_level(logging.INFO, logger=SW_LOGGER)
    caplog.clear()
    return caplog


# ---------------------------------------------------------------------------
# 1. A turn with a retry logs exactly one line, with both calls
# ---------------------------------------------------------------------------
def test_1_a_turn_with_a_retry_logs_exactly_one_line_with_both_calls(writer_env, turn_log, monkeypatch):
    first, good = _broken_garden(), _garden()
    _assert_fixed(first)
    _assert_fixed(good)
    errors = htmlit_deck.check_story(first, links=True).errors
    assert len(errors) == 3 and errors[0].startswith("topics/1/points/1: ")
    assert errors[1].startswith("topics[1] (points) ") and "javascript" in errors[2]
    _instrument(writer_env, monkeypatch, latencies=(40.0, 38.5), tokens=(5120, None))

    run = writer_env.run(answers=[{"story": first}, {"story": good}], intent="build")

    assert run.model_calls == 2 and run.updates is not None
    line = _one_turn_line(turn_log)
    assert line == {
        "route": "general", "visuals": "off", "retry": "yes", "codes": "schema,structure,url",
        "content": "3", "diagrams": "2", "share": "0.67", "parts": "node:3,row:1",
        "calls": "2", "out_tokens": "5120,na", "out_chars": f"{_chars(first)},{_chars(good)}",
        "latency_ms": "40000,38500",
    }


# ---------------------------------------------------------------------------
# 2. A clean turn
# ---------------------------------------------------------------------------
def test_2_a_clean_turn_logs_retry_no_and_one_call(writer_env, turn_log, monkeypatch):
    good = _garden()
    _assert_fixed(good)
    _instrument(writer_env, monkeypatch, latencies=(12.5,), tokens=(777,))

    run = writer_env.run(answers=[{"story": good}], intent="build")

    assert run.model_calls == 1
    assert _one_turn_line(turn_log) == {
        "route": "general", "visuals": "off", "retry": "no", "codes": "none",
        "content": "3", "diagrams": "2", "share": "0.67", "parts": "node:3,row:1",
        "calls": "1", "out_tokens": "777", "out_chars": _chars(good), "latency_ms": "12500",
    }


def test_2_the_route_is_preset_for_a_preset_revise_and_general_for_a_general_revise(writer_env, turn_log,
                                                                                   monkeypatch):
    _instrument(writer_env, monkeypatch, latencies=(1.0,))
    writer_env.store(POV)
    run = writer_env.run(answers=[{"story": dict(POV, title="New")}], intent="edit")
    assert run.model_calls == 1
    line = _one_turn_line(turn_log)
    assert (line["route"], line["retry"], line["calls"]) == ("preset", "no", "1")
    # A preset story has no general topics.
    assert (line["content"], line["diagrams"], line["share"], line["parts"]) == ("0", "0", "0.00", "none")

    turn_log.clear()
    general = writer_env.fresh()
    general.store(_garden())
    run = general.run(answers=[{"story": _garden()}], intent="edit")
    assert run.model_calls == 1
    line = _one_turn_line(turn_log)
    assert (line["route"], line["retry"], line["calls"]) == ("general", "no", "1")


def test_2_a_pasted_story_logs_route_paste_and_no_calls(writer_env, turn_log, monkeypatch):
    _instrument(writer_env, monkeypatch)
    run = writer_env.run(answers=[], intent="build", user_request=json.dumps(_garden()), deck_spec=None)
    assert run.model_calls == 0 and run.updates is not None
    assert _one_turn_line(turn_log) == {
        "route": "paste", "visuals": "off", "retry": "no", "codes": "none",
        "content": "3", "diagrams": "2", "share": "0.67", "parts": "node:3,row:1",
        "calls": "0", "out_tokens": "none", "out_chars": "none", "latency_ms": "none",
    }


# ---------------------------------------------------------------------------
# 3. A failing turn logs its line before the error leaves the node
# ---------------------------------------------------------------------------
def test_3_a_failing_turn_logs_the_line_before_raising(writer_env, turn_log, monkeypatch):
    first = _broken_garden()
    _assert_fixed(first)
    _instrument(writer_env, monkeypatch, latencies=(40.0, 38.5), tokens=(900, 901))
    # The retry is not one story object: the turn fails, and the last answer that is a dict is the first one.
    run = writer_env.run(answers=[{"story": first}, _parse_error()], intent="build",
                         raises=htmlit_deck.HtmlitStoryNotBuiltError)

    assert run.model_calls == 2 and run.replies == []
    assert _one_turn_line(turn_log) == {
        "route": "general", "visuals": "off", "retry": "yes", "codes": "schema,structure,url,not-a-story",
        "content": "3", "diagrams": "2", "share": "0.67", "parts": "node:3,row:1",
        "calls": "2", "out_tokens": "900,901", "out_chars": f"{_chars(first)},na", "latency_ms": "40000,38500",
    }


def test_3_two_answers_that_are_not_stories_log_empty_stats_and_no_chars(writer_env, turn_log, monkeypatch):
    _instrument(writer_env, monkeypatch, latencies=(40.0, 38.5))
    run = writer_env.run(answers=[_parse_error(), _parse_error()], intent="build",
                         raises=htmlit_deck.HtmlitStoryNotBuiltError)

    assert run.model_calls == 2
    assert _one_turn_line(turn_log) == {
        "route": "general", "visuals": "off", "retry": "yes", "codes": "not-a-story",
        "content": "0", "diagrams": "0", "share": "0.00", "parts": "none",
        "calls": "2", "out_tokens": "na,na", "out_chars": "na,na", "latency_ms": "40000,38500",
    }


# ---------------------------------------------------------------------------
# 4. No content in any record the turn emits
# ---------------------------------------------------------------------------
_MARKS = iter(f"zq{i:02d}mark" for i in range(1, 99))


def _m() -> str:
    return next(_MARKS)


REQUEST_MARK = "zq99req"
BAD_KIND_MARK = "zq99kind"


def _marker_story() -> dict:
    """A general story whose every free string (title, ids, eyebrows, points, labels, node values, say, notes) is a
    unique marker. Normalized, it builds with no error, gap or finding."""
    return {"mode": "general", "title": _m(), "topics": [
        {"kind": "title", "id": _m(), "title": _m(), "eyebrow": _m(), "subtitle": _m(), "say": _m(), "notes": _m()},
        {"kind": "points", "id": _m(), "title": _m(), "eyebrow": _m(), "points": [_m(), _m(), _m()], "say": _m(),
         "notes": _m()},
        {"kind": "compare", "id": _m(), "title": _m(), "left": {"label": _m(), "points": [_m()]},
         "right": {"label": _m(), "points": [_m()]}, "say": _m()},
        {"kind": "points", "id": _m(), "title": _m(), "say": _m(),
         "visual": {"hero": {"part": "row", "parts": [_node(_m(), emphasis=True), _node(_m()), _node(_m())]}}},
    ]}


def _markers(value) -> List[str]:
    if isinstance(value, str):
        return [value] if value.startswith("zq") else []
    if isinstance(value, dict):
        return [m for v in value.values() for m in _markers(v)]
    if isinstance(value, list):
        return [m for v in value for m in _markers(v)]
    return []


def test_4_no_record_of_the_turn_holds_story_text_request_ids_or_error_sentences(writer_env, turn_log,
                                                                                monkeypatch):
    good = _marker_story()
    bad = copy.deepcopy(good)
    bad["topics"][2]["kind"] = BAD_KIND_MARK
    marks = _markers(good) + [REQUEST_MARK, BAD_KIND_MARK]
    assert len(marks) == len(set(marks)) >= 25
    check = htmlit_deck.check_story(G.normalize_general(copy.deepcopy(good)), links=True)
    assert (check.errors, check.gaps) == ([], [])
    bad_errors = htmlit_deck.check_story(G.normalize_general(copy.deepcopy(bad)), links=True).errors
    assert bad_errors and all(BAD_KIND_MARK in e for e in bad_errors), "the first answer's errors quote its text"
    _instrument(writer_env, monkeypatch, latencies=(2.0, 3.0), tokens=(10, 20))

    run = writer_env.run(answers=[{"story": bad}, {"story": good}], intent="build",
                         user_request=f"Make a deck about {REQUEST_MARK} for the garden")

    assert run.model_calls == 2 and run.updates is not None
    line = _one_turn_line(turn_log)
    assert line["retry"] == "yes" and line["codes"] == "schema,structure"
    forbidden = marks + [run.session_id, run.request_id, run.root_session_id or run.session_id, TURN, "topics/",
                         "topics[", "not one of", "unknown kind"]
    messages = [r.getMessage() for r in turn_log.records if r.name == SW_LOGGER]
    assert messages, "the turn logged nothing under the story writer's logger"
    for message in messages:
        leaked = [f for f in forbidden if f in message]
        assert not leaked, f"{leaked} leaked into the log record {message!r}"


# ---------------------------------------------------------------------------
# 5. No output tokens from the provider
# ---------------------------------------------------------------------------
def test_5_out_tokens_reads_na_when_the_provider_reports_none(writer_env, turn_log, monkeypatch):
    _instrument(writer_env, monkeypatch, latencies=(3.0,), tokens=(None,))
    run = writer_env.run(answers=[{"story": _garden()}], intent="build")
    assert run.model_calls == 1
    line = _one_turn_line(turn_log)
    assert (line["calls"], line["out_tokens"], line["latency_ms"]) == ("1", "na", "3000")


def test_5_a_call_that_never_reaches_the_model_logs_its_own_duration(writer_env, turn_log, monkeypatch):
    """The pinned definition cannot be read, so the model is never called and the observation holds no latency:
    ``latency_ms`` is the ``time.perf_counter()`` duration of the ``_call`` (0.5 s on the fake clock), and the line
    is logged as the error leaves the node."""
    from sqlalchemy.exc import SQLAlchemyError

    from src.services.persisted_graph_release import PersistedConfigurationUnavailableError

    clock = [1000.0]
    monkeypatch.setattr(time, "perf_counter", lambda: clock[0])

    def resolve(graph_release_id, agent_key):
        clock[0] += 0.5
        raise SQLAlchemyError("lakebase down")

    monkeypatch.setattr(writer_env.base.rt.loader, "resolve", resolve)

    run = writer_env.run(answers=[], intent="build", raises=PersistedConfigurationUnavailableError)

    assert run.model_calls == 0
    line = _one_turn_line(turn_log)
    assert (line["route"], line["retry"], line["codes"], line["calls"]) == ("general", "no", "none", "1")
    assert (line["out_tokens"], line["out_chars"], line["latency_ms"]) == ("na", "na", "500")


# ---------------------------------------------------------------------------
# 6b. problem_code: one case per code, each from a real line
# ---------------------------------------------------------------------------
def _integer_value_story() -> dict:
    story = copy.deepcopy(G.GENERAL_EXAMPLE)
    figures = next(t for t in story["topics"] if t["kind"] == "figures")
    figures["figures"][0]["value"] = 3
    return story


def _schema_line() -> str:
    [line] = [e for e in htmlit_deck.check_story(_integer_value_story(), links=True).errors
              if "is not of type" in e]
    assert line.startswith("topics/") and line.endswith("3 is not of type 'string'")
    return line


def _top_level_line() -> str:
    errors = htmlit_deck.check_story({"title": "x", "mode": "general"}, links=True).errors
    [line] = [e for e in errors if e.startswith("(top level): ")]
    return line


def _plain_field_url_line() -> str:
    story = copy.deepcopy(POV)
    story["decision"] = "javascript:alert(1)"
    [line] = htmlit_deck.check_story(story).errors
    assert line == "decision: only https: and http: links are allowed, not javascript:"
    return line


def _source_url_line(url: str) -> str:
    story = _garden()
    story["topics"][3]["visual"]["hero"]["parts"][1]["source"] = {"label": "Docs", "url": url}
    [line] = htmlit_deck.check_story(story, links=True).errors
    assert line.startswith("topics/3/visual/hero/parts/1/source/url: ")
    return line


def _gap_lines() -> List[str]:
    gaps = htmlit_deck.check_story(NO_WS).gaps
    stray = copy.deepcopy(POV)
    stray["deck"]["whole_say"]["ghost"] = "x"
    gaps += htmlit_deck.check_story(stray).gaps
    assert any(g.endswith(": no whole-slide script (deck.whole_say)") for g in gaps)
    assert "whole_say.ghost: names no topic in the deck" in gaps
    return gaps


def _long_deck_advice() -> List[str]:
    story = {"mode": "general", "title": "T", "topics": [{"kind": "title", "id": "opening", "title": "T"}] + [
        {"kind": "points", "id": f"p{i}", "title": f"Point {i}", "points": ["a", "b"]} for i in range(11)]}
    lines = G.general_warnings(G.normalize_general(story))
    assert len(lines) == 2
    return lines


def _general_structure_lines() -> List[str]:
    errors = htmlit_deck.check_story(_broken_garden(), links=True).errors
    return [G.check_general_story({"title": "x"})[0], next(e for e in errors if e.startswith("topics[1] "))]


def _cases():
    cases = [
        ("schema-jsonschema", _schema_line(), "error", "schema"),
        ("schema-top-level", _top_level_line(), "error", "schema"),
        ("url-plain-field", _plain_field_url_line(), "error", "url"),
        ("url-source-under-a-schema-path", _source_url_line("javascript:alert(1)"), "error", "url"),
        ("url-not-absolute", _source_url_line("https:relative"), "error", "url"),
        ("build", "build: x", "error", "build"),
        ("not-a-story", sw.NOT_A_STORY, "error", "not-a-story"),
        ("not-general", sw.NOT_GENERAL, "error", "not-general"),
        ("stray-story-key", sw.STRAY_STORY_KEY, "error", "stray-story-key"),
        ("quality-no-diagram", Q.FINDING_TEMPLATES["no-diagram"], "warning", "no-diagram"),
        ("quality-sequence", Q.FINDING_TEMPLATES["sequence-as-points"].format(id="steps"), "warning",
         "sequence-as-points"),
        ("quality-unsourced", Q.FINDING_TEMPLATES["unsourced-figure"].format(id="repair-time", value="7"), "warning",
         "unsourced-figure"),
        ("lint-em-dash", 'deck: em-dash "—": use a comma or a period, never a long dash', "warning",
         "lint:em-dash"),
    ]
    cases += [(f"gap-{i}", g, "gap", "gap") for i, g in enumerate(_gap_lines())]
    cases += [(f"advice-{i}", a, "warning", "advice") for i, a in enumerate(_long_deck_advice())]
    cases += [(f"structure-{i}", s, "error", "structure") for i, s in enumerate(_general_structure_lines())]
    return cases


_CASES = _cases()


@pytest.mark.parametrize("line, where, code", [c[1:] for c in _CASES], ids=[c[0] for c in _CASES])
def test_6b_problem_code_maps_each_real_line_to_its_code(line, where, code):
    assert sw.problem_code(line, where=where) == code


def test_6b_every_code_has_a_case():
    assert {c[3] for c in _CASES} == {"gap", "not-a-story", "not-general", "stray-story-key", "url", "build",
                                      "no-diagram", "sequence-as-points", "unsourced-figure", "lint:em-dash",
                                      "advice", "schema", "structure"}


def test_6b_a_gap_line_is_a_gap_whatever_it_reads_like():
    # Rule 1 is first: a gap is never read as a schema, URL or lint line.
    for line in ("whole_say.ghost: names no topic in the deck", "decision: a link must be an absolute https: or "
                 "http: URL", 'deck: em-dash "—"'):
        assert sw.problem_code(line, where="gap") == "gap"


def test_6b_real_hard_lint_lines_give_their_rule(monkeypatch):
    """The lines come from ``htmlit_deck.warnings`` itself, with the kit's lint faked to report hard results (as
    ``test_htmlit_story_warnings`` does). Both files, and the rule name is the only text the code copies."""
    lint = htmlit_deck.kit()["lint"]
    found = [{"rule": "em-dash", "match": "—", "severity": "hard"},
             {"rule": "banned-word", "match": "spine", "severity": "hard"},
             {"rule": "plus-for-and", "match": "+", "severity": "hard"}]
    monkeypatch.setattr(lint, "lint_text", lambda text, path="": copy.deepcopy(found))
    monkeypatch.setattr(htmlit_deck.kit()["deck"], "story_warnings", lambda story: [])
    lines = htmlit_deck.warnings(POV)
    assert 'deck: em-dash "—": use a comma or a period, never a long dash' in lines
    assert len(lines) == 6 and {ln.split(":")[0] for ln in lines} == {"deck", "runbook"}
    assert [sw.problem_code(ln, where="warning") for ln in lines] == [
        "lint:em-dash", "lint:banned-word", "lint:plus-for-and"] * 2


def test_6b_a_preset_story_warning_is_advice():
    # html-it's own story warning on the demo fixture: no finding sentence, no lint shape, so rule 7.
    demo_lines = [ln for ln in htmlit_deck.warnings(_demo()) if ln.startswith("these topics use the default")]
    assert demo_lines, "the demo fixture lost its default-headline warning"
    assert sw.problem_code(demo_lines[0], where="warning") == "advice"


def _demo() -> dict:
    from tests.unit.test_htmlit_story_writer import DEMO

    return copy.deepcopy(DEMO)


# ---------------------------------------------------------------------------
# turn_log_line's format on a fixed input
# ---------------------------------------------------------------------------
def test_turn_log_line_matches_the_brief_s_example_exactly():
    line = sw.turn_log_line(
        route="general", visuals=False, retried=True, codes=["schema", "no-diagram"],
        stats={"content": 8, "diagrams": 5, "diagram_share": 0.625, "parts": {"row": 3, "node": 12}},
        calls=[{"out_tokens": 5120, "out_chars": 18011, "latency_ms": 40120},
               {"out_tokens": None, "out_chars": 17402, "latency_ms": 38807}],
    )
    assert line == EXAMPLE_LINE


def test_turn_log_line_with_no_calls_no_codes_and_no_parts():
    line = sw.turn_log_line(
        route="paste", visuals=True, retried=False, codes=[],
        stats={"content": 0, "diagrams": 0, "diagram_share": 0.0, "parts": {}}, calls=[],
    )
    assert line == ("html-it turn: route=paste visuals=on retry=no codes=none content=0 diagrams=0 share=0.00 "
                    "parts=none calls=0 out_tokens=none out_chars=none latency_ms=none")


def test_turn_log_line_reads_na_for_a_call_with_no_tokens_or_chars():
    line = sw.turn_log_line(
        route="preset", visuals=False, retried=False, codes=["not-a-story"],
        stats={"content": 0, "diagrams": 0, "diagram_share": 0.0, "parts": {}},
        calls=[{"out_tokens": None, "out_chars": None, "latency_ms": 7}],
    )
    assert line.endswith(" codes=not-a-story content=0 diagrams=0 share=0.00 parts=none calls=1 out_tokens=na "
                         "out_chars=na latency_ms=7")


# ---------------------------------------------------------------------------
# 6. run_code_owned_prompt and its optional observation
# ---------------------------------------------------------------------------
class _ReportingAdapter(QueueAdapter):
    """Reports 7 output tokens through the runtime's seam, moves a fake clock 2.5 s, and records whether an
    observation was in flight during the call."""

    def __init__(self, clock: List[float]) -> None:
        super().__init__()
        self.clock = clock
        self.observed: List[Optional[RunObservation]] = []

    def invoke(self, **kwargs):
        self.observed.append(agent_runtime._OBSERVED_TEST_RUN.get())
        self.clock[0] += 2.5
        agent_runtime.report_model_token_usage(input_tokens=11, output_tokens=7)
        return super().invoke(**kwargs)


def _code_owned_runtime(monkeypatch):
    clock = [500.0]
    monkeypatch.setattr(time, "perf_counter", lambda: clock[0])
    adapter = _ReportingAdapter(clock)
    sink = RecordingAgentInvocationIdentitySink()
    runtime = AgentRuntime(persisted_release_loader=BuilderLoader(), model_adapter=adapter, identity_sink=sink)
    return runtime, adapter, sink


def test_6_the_observation_is_an_optional_keyword_only_parameter():
    params = inspect.signature(AgentRuntime.run_code_owned_prompt).parameters
    assert list(params)[:6] == ["self", "agent_key", "graph_release_id", "prompt", "schema", "assembly_context"]
    observation = params["observation"]
    assert observation.kind is inspect.Parameter.KEYWORD_ONLY and observation.default is None


def test_6_without_an_observation_the_call_is_unchanged(monkeypatch):
    runtime, adapter, sink = _code_owned_runtime(monkeypatch)
    adapter.answers = [{"story": copy.deepcopy(POV)}]
    result = runtime.run_code_owned_prompt("builder", 1, "P", htmlit_deck.StoryAnswer, AgentAssemblyContext(False))
    assert result.output.story == POV
    assert adapter.observed == [None], "no observation is in flight on a call that passes none"
    assert [c.prompt for c in adapter.calls] == ["P"]
    assert [i.prompt_owner for i in sink.calls] == ["htmlit"]


def test_6_with_an_observation_the_call_fills_latency_and_output_tokens(monkeypatch):
    runtime, adapter, sink = _code_owned_runtime(monkeypatch)
    adapter.answers = [{"story": copy.deepcopy(POV)}, {"story": copy.deepcopy(POV)}]
    plain = runtime.run_code_owned_prompt("builder", 1, "P", htmlit_deck.StoryAnswer, AgentAssemblyContext(False))
    observation = RunObservation()
    observed = runtime.run_code_owned_prompt("builder", 1, "P", htmlit_deck.StoryAnswer, AgentAssemblyContext(False),
                                             observation=observation)
    assert observed.output == plain.output
    assert adapter.observed[0] is None and adapter.observed[1] is observation
    assert observation.output_tokens == 7 and observation.input_tokens == 11
    assert observation.model_latency_ms == 2500.0
    assert observation.prompt == "P"
    assert [i.prompt_owner for i in sink.calls] == ["htmlit", "htmlit"]


def test_6_an_observed_call_that_does_not_validate_still_records_its_latency(monkeypatch):
    from src.services.agent_schema_registry import AgentOutputValidationError

    runtime, adapter, _ = _code_owned_runtime(monkeypatch)
    adapter.answers = [{"title": "x"}]
    observation = RunObservation()
    with pytest.raises(AgentOutputValidationError):
        runtime.run_code_owned_prompt("builder", 1, "P", htmlit_deck.StoryAnswer, AgentAssemblyContext(False),
                                      observation=observation)
    assert observation.model_latency_ms == 2500.0 and observation.output_tokens == 7
