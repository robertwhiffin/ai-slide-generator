"""Failing tests for Task 17: the deterministic story-writer eval (``evals/story_writer``).

Pins the brief's four tests plus the supervisor's rulings S1 to S6 (task-17-binding.md):

* ``score(story, case)`` returns exactly ``builds``, ``gaps``, ``unsourced_figures``, ``size_bytes`` (S3).
* ``run_eval.main`` hands ``story_writer`` to ``evals.story_writer.run.main``, also when called with
  ``argv=None`` (S1); every other argv reaches the existing parser.
* ``main`` pins the profile through ``evals.harness.auth.apply_profile`` and calls the model through
  ``evals.story_writer.run.DatabricksModelAdapter`` (S2), with the Task 8 payload (S4), and prints one
  JSON line per case (S5).
* The two case files and the READMEs (S6).

No test reaches a real workspace: every test that runs ``main`` patches ``apply_profile`` and the
adapter, and an autouse guard makes the real adapter and the real profile resolution fail loudly.
"""
from __future__ import annotations

import copy
import json
import pathlib
import sys

import pytest

import src.core.database  # noqa: F401 - break the import cycle before src.* imports

from evals.harness import auth
from evals.harness.config import v1_baseline
from evals.story_writer import run as sw_eval
from src.services import agent_runtime, htmlit_deck
from src.services.agent_runtime import saved_model_configuration

FIX = pathlib.Path(__file__).parent / "fixtures" / "htmlit_stories"
REPO = pathlib.Path(__file__).resolve().parents[2]
CASES_DIR = pathlib.Path(sw_eval.__file__).parent / "cases"
VENDORED_POV = REPO / "src" / "vendor" / "html_it" / "examples" / "pov-package" / "pov_story.json"
STEMS = ["revise_stored", "source_with_figures"]
SCORE_KEYS = {"builds", "gaps", "unsourced_figures", "size_bytes"}
LINE_KEYS = {"case", *SCORE_KEYS, "topics"}
ERROR_KEYS = {"case", "builds", "error"}


def _pov() -> dict:
    return json.loads((FIX / "pov_example.json").read_text())


def _case(stem: str) -> dict:
    return json.loads((CASES_DIR / f"{stem}.json").read_text())


def _payload(case: dict) -> dict:
    """The Task 8 payload for one case (S4)."""
    return {
        "request": case["request"],
        "outline": None,
        "changes": case.get("changes"),
        "data": {"figures": case.get("analyst_figures") or [],
                 "synthesis": case.get("analyst_synthesis") or "",
                 "resolved_data": None},
        "architect_message": "",
        "current_story": case.get("current_story"),
    }


# ---------------------------------------------------------------------------
# Guards: nothing here may reach a real workspace or model
# ---------------------------------------------------------------------------
@pytest.fixture(autouse=True)
def _no_real_workspace(monkeypatch):
    def _config(*a, **k):
        raise AssertionError("a test reached databricks.sdk Config (real profile resolution)")

    def _invoke(self, **kwargs):
        raise AssertionError("a test reached the real DatabricksModelAdapter.invoke")

    def _client():
        raise AssertionError("a test reached the real Databricks client factory")

    monkeypatch.setattr(auth, "Config", _config)
    monkeypatch.setattr(agent_runtime.DatabricksModelAdapter, "invoke", _invoke)
    monkeypatch.setattr(agent_runtime.DatabricksModelAdapter, "_default_client_factory",
                        staticmethod(_client))
    yield


class _Harness:
    """Records ``apply_profile`` and adapter calls in one ordered event log."""

    def __init__(self):
        self.events: list[tuple] = []
        self.profiles: list[str] = []
        self.calls: list[dict] = []
        self.inits: list[tuple] = []
        #: answers handed out in call order; an exception instance is raised. Empty: the POV story.
        self.answers: list = []


@pytest.fixture
def harness(monkeypatch):
    h = _Harness()

    def fake_apply_profile(profile):
        h.events.append(("apply_profile", profile))
        h.profiles.append(profile)
        return "https://example.invalid"

    class FakeAdapter:
        def __init__(self, *args, **kwargs):
            h.inits.append((args, kwargs))

        def invoke(self, *, agent_key, configuration, schema, prompt):
            h.events.append(("invoke", agent_key))
            h.calls.append({"agent_key": agent_key, "configuration": configuration,
                            "schema": schema, "prompt": prompt})
            answer = h.answers.pop(0) if h.answers else htmlit_deck.StoryAnswer(story=_pov())
            if isinstance(answer, BaseException):
                raise answer
            return answer

    monkeypatch.setattr(auth, "apply_profile", fake_apply_profile)
    monkeypatch.setattr(sw_eval, "DatabricksModelAdapter", FakeAdapter)
    return h


def _lines(capsys) -> list[dict]:
    out = capsys.readouterr().out
    return [json.loads(line) for line in out.splitlines()]


# ---------------------------------------------------------------------------
# The brief's four tests
# ---------------------------------------------------------------------------
def test_scores_a_good_story():
    story = _pov()
    figures = [str(k["value"]) for k in story.get("key_numbers", [])]
    s = sw_eval.score(story, {"source": json.dumps(story), "analyst_figures": figures})
    assert s["builds"] and s["gaps"] == 0 and s["unsourced_figures"] == [] and s["size_bytes"] > 0


def test_flags_an_invented_figure():
    story = _pov()
    story.setdefault("key_numbers", []).append({"label": "Made up", "value": "97%"})
    s = sw_eval.score(story, {"source": "no numbers here", "analyst_figures": []})
    assert "97%" in s["unsourced_figures"]


def test_run_eval_dispatches_story_writer(monkeypatch):
    seen = {}
    monkeypatch.setattr(sw_eval, "main", lambda argv: seen.setdefault("argv", argv))
    from evals import run_eval
    run_eval.main(["story_writer", "--case", "revise_stored"])
    assert seen["argv"] == ["--case", "revise_stored"]


def test_both_cases_exist_and_load():
    cases = sorted(p.stem for p in CASES_DIR.glob("*.json"))
    assert cases == STEMS
    for stem in cases:
        assert isinstance(_case(stem), dict)


# ---------------------------------------------------------------------------
# score (S3)
# ---------------------------------------------------------------------------
def test_score_returns_exactly_the_four_keys():
    s = sw_eval.score(_pov(), {"source": json.dumps(_pov())})
    assert set(s) == SCORE_KEYS
    assert isinstance(s["builds"], bool)
    assert isinstance(s["gaps"], int)
    assert isinstance(s["unsourced_figures"], list)
    assert isinstance(s["size_bytes"], int)


def test_good_story_builds_with_no_gaps_and_no_unsourced_figures():
    story = _pov()
    s = sw_eval.score(story, {"source": json.dumps(story)})
    assert s == {"builds": True, "gaps": 0, "unsourced_figures": [],
                 "size_bytes": len(json.dumps(story).encode())}


def test_an_invented_key_number_value_is_flagged():
    story = _pov()
    story["key_numbers"].append({"label": "Invented", "value": "73%", "illustrative": True})
    s = sw_eval.score(story, {"source": json.dumps(_pov())})
    assert s["unsourced_figures"] == ["73%"]


def test_a_non_string_key_number_value_is_flagged_as_its_str():
    s = sw_eval.score({"key_numbers": [{"label": "Count", "value": 4321}]}, {})
    assert s["unsourced_figures"] == ["4321"]
    s = sw_eval.score({"key_numbers": [{"label": "Count", "value": 4321}]},
                      {"request": "we have 4321 mains"})
    assert s["unsourced_figures"] == []


@pytest.mark.parametrize("added, figure", [
    (" It saves 4.5M litres a year", "4.5M"),
    (" Repairs run 3x faster", "3x"),
    (" Crews close 870 jobs a week", "870"),
    (" Losses fall 12% first", "12%"),
])
def test_an_invented_figure_in_a_nested_story_string_is_flagged(added, figure):
    story = _pov()
    story["story"]["journey"][1] = story["story"]["journey"][1] + added
    s = sw_eval.score(story, {"source": json.dumps(_pov())})
    assert s["unsourced_figures"] == [figure]


def test_a_bare_number_without_a_unit_is_flagged_whole():
    # A ``re.findall`` with the unit group would return "" here, not the number.
    s = sw_eval.score({"title": "Crews fixed 4242 leaks"}, {})
    assert s["unsourced_figures"] == ["4242"]


BASE = {"title": "Cut losses by 4242 units", "key_numbers": [{"label": "L", "value": "37%"}]}


def test_the_base_story_flags_both_figures_with_no_source():
    s = sw_eval.score(copy.deepcopy(BASE), {})
    assert sorted(s["unsourced_figures"]) == ["37%", "4242"]


@pytest.mark.parametrize("case", [
    {"source": "the plan: 4242 units, 37% less"},
    {"request": "Make a deck: we cut 4242 units, that is 37% of the total."},
    {"analyst_synthesis": "Genie says 4242 units and 37% of mains."},
    {"analyst_figures": ["4242", "37%"]},
    {"current_story": {"title": "Old deck", "story": {"journey": ["We cut 4242 units", "37% fewer"]}}},
], ids=["source", "request", "analyst_synthesis", "analyst_figures", "current_story"])
def test_a_figure_from_each_source_text_is_not_flagged(case):
    s = sw_eval.score(copy.deepcopy(BASE), case)
    assert s["unsourced_figures"] == []


def test_a_number_inside_current_story_counts_as_a_source():
    s = sw_eval.score({"title": "Cut 5150 pipes"},
                      {"current_story": {"deck": {"counts": [{"n": 5150}]}}})
    assert s["unsourced_figures"] == []


def test_a_figure_only_in_a_non_source_case_key_is_still_flagged():
    case = {"changes": {"target_positions": [4242]}, "notes": "4242 and 37%",
            "request": "nothing numeric", "analyst_figures": [], "current_story": None}
    s = sw_eval.score(copy.deepcopy(BASE), case)
    assert sorted(s["unsourced_figures"]) == ["37%", "4242"]


@pytest.mark.parametrize("case", [
    {"source": None, "request": None, "analyst_synthesis": None, "analyst_figures": None,
     "current_story": None},
    {},
])
def test_missing_or_none_sources_never_raise(case):
    s = sw_eval.score(copy.deepcopy(BASE), case)
    assert sorted(s["unsourced_figures"]) == ["37%", "4242"]


@pytest.mark.parametrize("text", ["The target lands in 2031.", "By 2031, the mains are renewed",
                                  "Year: 2031 ."])
def test_trailing_punctuation_and_space_are_stripped_before_comparing(text):
    s = sw_eval.score({"story": {"impact": text}}, {"request": "the plan ends in 2031 for sure"})
    assert s["unsourced_figures"] == []


def test_a_stripped_figure_is_reported_without_its_punctuation():
    s = sw_eval.score({"story": {"impact": "It ends in 2031."}}, {})
    assert s["unsourced_figures"] == ["2031"]


def test_each_unsourced_figure_is_listed_once_in_first_seen_order():
    story = {"title": "1111 crews", "story": {"challenge": "2222 mains and 1111 again"},
             "deck": {"notes": ["3333 sensors", "2222 once more"]}}
    s = sw_eval.score(story, {})
    assert s["unsourced_figures"] == ["1111", "2222", "3333"]


def test_dict_keys_are_not_candidates():
    s = sw_eval.score({"9999": "plain words", "deck": {"8888": "still plain"}}, {})
    assert s["unsourced_figures"] == []


def test_numbers_outside_strings_and_key_numbers_are_not_candidates():
    s = sw_eval.score({"deck": {"count": 31337, "ratio": 0.75}}, {})
    assert s["unsourced_figures"] == []


def test_a_story_that_fails_the_schema_does_not_build_and_still_scores():
    story = _pov()
    story["mode"] = "not-a-mode"
    story["story"]["impact"] = "It saves 61% of the water"
    s = sw_eval.score(story, {"source": json.dumps(_pov())})
    assert set(s) == SCORE_KEYS
    assert s["builds"] is False
    assert s["gaps"] == 0
    assert s["unsourced_figures"] == ["61%"]
    assert s["size_bytes"] == len(json.dumps(story).encode())


def test_malformed_key_numbers_still_score():
    story = {"key_numbers": [{"label": "no value"}, "junk 88%", 7]}
    s = sw_eval.score(story, {})
    assert s["builds"] is False
    assert "88%" in s["unsourced_figures"]
    s = sw_eval.score({"key_numbers": "a string 55%"}, {})
    assert s["builds"] is False and s["unsourced_figures"] == ["55%"]


def test_whole_slide_script_gaps_are_counted():
    story = json.loads((FIX / "no_whole_say.json").read_text())
    check = htmlit_deck.check_story(story)
    assert check.ok and check.gaps  # the fixture builds and has gaps
    s = sw_eval.score(story, {"source": json.dumps(story)})
    assert s["builds"] is True
    assert s["gaps"] == len(check.gaps)


def test_a_stray_whole_say_key_counts_as_a_gap():
    story = _pov()
    story["deck"].setdefault("whole_say", {})["no-such-topic"] = "A script for nothing."
    check = htmlit_deck.check_story(story)
    s = sw_eval.score(story, {"source": json.dumps(story)})
    assert s["gaps"] == len(check.gaps) and s["gaps"] >= 1


def test_size_bytes_is_the_default_json_dump_in_bytes():
    story = _pov()
    story["title"] = "Fuite d'eau: réparer d'abord"  # non-ASCII: default dumps escapes it
    s = sw_eval.score(story, {"source": json.dumps(story)})
    assert s["size_bytes"] == len(json.dumps(story).encode())
    assert s["size_bytes"] != len(json.dumps(story, ensure_ascii=False).encode())


@pytest.mark.parametrize("story", [None, [1, "97%"], "97% of mains", 42, 3.5, True])
def test_a_non_dict_story_never_raises(story):
    s = sw_eval.score(story, {"request": "x"})
    assert s == {"builds": False, "gaps": 0, "unsourced_figures": [],
                 "size_bytes": len(json.dumps(story).encode())}


# ---------------------------------------------------------------------------
# run_eval.main dispatch (S1)
# ---------------------------------------------------------------------------
def test_run_eval_dispatch_returns_the_story_writer_result(monkeypatch):
    sentinel = object()
    monkeypatch.setattr(sw_eval, "main", lambda argv: sentinel)
    from evals import run_eval
    assert run_eval.main(["story_writer"]) is sentinel


def test_run_eval_dispatches_story_writer_from_sys_argv(monkeypatch):
    seen = {}
    monkeypatch.setattr(sw_eval, "main", lambda argv: seen.setdefault("argv", argv))
    monkeypatch.setattr(sys, "argv", ["run_eval", "story_writer", "--profile", "p", "--case", "x"])
    from evals import run_eval
    run_eval.main()
    assert seen["argv"] == ["--profile", "p", "--case", "x"]


def test_run_eval_dispatches_story_writer_with_argv_none(monkeypatch):
    seen = {}
    monkeypatch.setattr(sw_eval, "main", lambda argv: seen.setdefault("argv", argv))
    monkeypatch.setattr(sys, "argv", ["run_eval", "story_writer"])
    from evals import run_eval
    run_eval.main(None)
    assert seen["argv"] == []


@pytest.mark.parametrize("use_sys_argv", [False, True])
def test_other_argv_reaches_the_existing_parser(monkeypatch, capsys, use_sys_argv):
    called = []
    monkeypatch.setattr(sw_eval, "main", lambda argv: called.append(argv))
    from evals import run_eval
    monkeypatch.setattr(run_eval, "apply_profile",
                        lambda p: (_ for _ in ()).throw(AssertionError("profile applied")))
    with pytest.raises(SystemExit) as e:
        if use_sys_argv:
            monkeypatch.setattr(sys, "argv", ["run_eval", "--help"])
            run_eval.main()
        else:
            run_eval.main(["--help"])
    assert e.value.code == 0
    assert "--agent" in capsys.readouterr().out
    assert called == []


def test_story_writer_not_first_still_reaches_the_existing_parser(monkeypatch):
    called = []
    monkeypatch.setattr(sw_eval, "main", lambda argv: called.append(argv))
    from evals import run_eval
    monkeypatch.setattr(run_eval, "apply_profile",
                        lambda p: (_ for _ in ()).throw(AssertionError("profile applied")))
    with pytest.raises(SystemExit) as e:
        run_eval.main(["--agent", "story_writer"])
    assert "unknown agent" in str(e.value.code)
    assert called == []


# ---------------------------------------------------------------------------
# main (S2, S4, S5)
# ---------------------------------------------------------------------------
def test_default_profile_is_tellr_dev():
    assert auth.DEFAULT_PROFILE == "tellr-dev"


def test_main_applies_the_default_profile_once_before_any_model_call(harness, capsys):
    assert sw_eval.main([]) is None
    assert harness.profiles == ["tellr-dev"]
    assert harness.events[0] == ("apply_profile", "tellr-dev")
    assert [e for e in harness.events if e[0] == "invoke"]
    assert sum(1 for e in harness.events if e[0] == "apply_profile") == 1


def test_main_applies_a_named_profile(harness, capsys):
    sw_eval.main(["--profile", "x"])
    assert harness.profiles == ["x"]
    assert harness.events[0] == ("apply_profile", "x")


def test_main_calls_the_builder_model_with_the_v1_settings_and_the_task8_prompt(harness, capsys):
    sw_eval.main([])
    expected_config = saved_model_configuration(v1_baseline("builder").content.model)
    assert len(harness.calls) == 2
    for stem, call in zip(STEMS, harness.calls):
        assert call["agent_key"] == "builder"
        assert call["schema"] is htmlit_deck.StoryAnswer
        assert call["configuration"] == expected_config
        assert call["prompt"] == htmlit_deck.build_prompt(_payload(_case(stem)))
    assert all(init == ((), {}) for init in harness.inits)


def test_main_prints_one_line_per_case_with_the_scores_and_topics(harness, capsys):
    assert sw_eval.main([]) is None
    lines = _lines(capsys)
    assert [line["case"] for line in lines] == STEMS
    story = _pov()
    n_topics = len(htmlit_deck.topics(story))
    for stem, line in zip(STEMS, lines):
        assert set(line) == LINE_KEYS
        assert line == {"case": stem, **sw_eval.score(story, _case(stem)), "topics": n_topics}
        assert line["builds"] is True and line["topics"] == n_topics


def test_revise_stored_scores_the_unchanged_story_as_fully_sourced(harness, capsys):
    sw_eval.main(["--case", "revise_stored"])
    (line,) = _lines(capsys)
    assert line["unsourced_figures"] == []


def test_case_flag_runs_only_that_case(harness, capsys):
    assert sw_eval.main(["--case", "revise_stored"]) is None
    lines = _lines(capsys)
    assert [line["case"] for line in lines] == ["revise_stored"]
    assert len(harness.calls) == 1
    assert harness.calls[0]["prompt"] == htmlit_deck.build_prompt(_payload(_case("revise_stored")))


def test_case_flag_runs_source_with_figures_alone(harness, capsys):
    sw_eval.main(["--case", "source_with_figures"])
    assert [line["case"] for line in _lines(capsys)] == ["source_with_figures"]
    assert harness.calls[0]["prompt"] == htmlit_deck.build_prompt(
        _payload(_case("source_with_figures")))


def test_an_unknown_case_exits_before_the_profile_naming_the_known_stems(harness, capsys):
    with pytest.raises(SystemExit) as e:
        sw_eval.main(["--case", "no_such_case"])
    message = str(e.value.code)
    assert e.value.code not in (0, None)
    assert "revise_stored" in message and "source_with_figures" in message
    assert harness.profiles == [] and harness.calls == []
    assert capsys.readouterr().out == ""


def test_a_non_building_answer_scores_and_carries_on_then_exits_1(harness, capsys):
    bad = _pov()
    bad["mode"] = "not-a-mode"
    harness.answers = [htmlit_deck.StoryAnswer(story=bad)]
    with pytest.raises(SystemExit) as e:
        sw_eval.main([])
    assert e.value.code == 1
    first, second = _lines(capsys)
    assert set(first) == LINE_KEYS
    assert first == {"case": "revise_stored", **sw_eval.score(bad, _case("revise_stored")),
                     "topics": 0}
    assert first["builds"] is False
    assert second["case"] == "source_with_figures" and second["builds"] is True
    assert len(harness.calls) == 2


def test_an_adapter_that_raises_prints_an_error_line_and_carries_on(harness, capsys):
    harness.answers = [RuntimeError("boom " + "x" * 1000)]
    with pytest.raises(SystemExit) as e:
        sw_eval.main([])
    assert e.value.code == 1
    first, second = _lines(capsys)
    assert set(first) == ERROR_KEYS
    assert first["case"] == "revise_stored" and first["builds"] is False
    assert first["error"] == "RuntimeError: " + ("boom " + "x" * 1000)[:300]
    assert second["case"] == "source_with_figures" and second["builds"] is True


def test_an_answer_whose_story_is_not_a_dict_prints_an_error_line(harness, capsys):
    harness.answers = [htmlit_deck.StoryAnswer.model_construct(story=["not", "a", "dict"])]
    with pytest.raises(SystemExit) as e:
        sw_eval.main([])
    assert e.value.code == 1
    first, second = _lines(capsys)
    assert set(first) == ERROR_KEYS
    assert first["case"] == "revise_stored" and first["builds"] is False
    assert isinstance(first["error"], str) and first["error"]
    assert second["case"] == "source_with_figures" and second["builds"] is True


def test_only_the_last_case_failing_still_exits_1(harness, capsys):
    harness.answers = [htmlit_deck.StoryAnswer(story=_pov()), ValueError("late")]
    with pytest.raises(SystemExit) as e:
        sw_eval.main([])
    assert e.value.code == 1
    first, second = _lines(capsys)
    assert first["builds"] is True
    assert second == {"case": "source_with_figures", "builds": False, "error": "ValueError: late"}


def test_all_building_cases_return_none(harness, capsys):
    assert sw_eval.main([]) is None
    assert all(line["builds"] for line in _lines(capsys))


# ---------------------------------------------------------------------------
# Cases and READMEs (S6)
# ---------------------------------------------------------------------------
def test_source_with_figures_case_shape():
    case = _case("source_with_figures")
    assert set(case) == {"request", "analyst_synthesis", "analyst_figures", "current_story"}
    assert case["current_story"] is None
    figures = case["analyst_figures"]
    assert isinstance(figures, list) and len(figures) == 3
    assert all(isinstance(f, str) and f for f in figures)
    for f in figures:
        assert f in case["analyst_synthesis"]
    assert "illustrative" in case["request"].lower()
    assert "illustrative" in case["analyst_synthesis"].lower()
    paragraphs = [p for p in case["request"].split("\n\n") if p.strip()]
    assert len(paragraphs) == 2
    assert "leakage" in case["request"].lower()


def test_source_with_figures_sources_its_own_figures():
    case = _case("source_with_figures")
    story = {"story": {"impact": " and ".join(case["analyst_figures"])}}
    assert sw_eval.score(story, case)["unsourced_figures"] == []


def test_revise_stored_case_shape():
    case = _case("revise_stored")
    assert case["request"] == "Change topic 3 to lead with the cost of waiting"
    assert case["changes"] == {"target_positions": [2], "operations": [], "deck_changes": None}
    current = case["current_story"]
    assert current == json.loads(VENDORED_POV.read_text())
    check = htmlit_deck.check_story(current)
    assert check.ok, check.errors
    assert len(htmlit_deck.topics(current)) >= 3
    assert current["key_numbers"]
    assert all(k.get("illustrative") is True for k in current["key_numbers"])


def test_story_writer_readme():
    text = (REPO / "evals" / "story_writer" / "README.md").read_text()
    assert "python -m evals.run_eval story_writer" in text
    assert "--case" in text and "--profile" in text
    assert "oauth" in text.lower() or "token-less" in text.lower()
    assert "unsourced_figures" in text
    assert "CI" in text


def test_evals_readme_points_to_the_story_writer_eval():
    assert "evals/story_writer" in (REPO / "evals" / "README.md").read_text()
