"""Failing tests for Task B2: the turn-time script ``evals/story_writer/turn_time.py`` and its five cases.

The CLI entry the tests call, in process: ``evals.story_writer.turn_time.main(argv: list[str] | None = None)``. It
prints one JSON object per line on stdout and returns normally (``None`` or ``SystemExit(0)``) when every call ran.
``python -m evals.story_writer.turn_time --offline`` runs the same ``main`` (one subprocess test checks that).

What the tests pin, from the brief's Interfaces line:

* **Cases.** ``evals/story_writer/turn_cases/`` holds exactly five ``*.json`` files. The ``case`` field of every line
  is a file stem. Each case has a non-empty ``request`` string; exactly two carry a non-empty ``analyst_figures``
  list; each says it is representative in a field of its own (not in ``request``); none names Databricks.
* **Modes.** ``a`` is the toggle off, ``b`` the toggle on. One line per case and mode: ten lines.
* **Offline** (``--offline``): builds no Databricks client and resolves no profile. ``prompt_chars`` is
  ``len(htmlit_general.build_general_prompt(run._payload(case), visuals=<mode is b>))``. ``example_chars`` is the
  length of the worked example the prompt embeds: in mode ``a`` it is
  ``len(json.dumps(htmlit_general.GENERAL_EXAMPLE, separators=(",", ":")))``, read at call time (a test swaps the
  example and expects both numbers to follow). In mode ``b`` it is the same while the mode-``b`` prompt still embeds
  that example; once B3 gives mode ``b`` its own examples it is any positive int below ``prompt_chars``.
* **Live guard.** ``--live`` without ``--i-signed-in`` exits with code 2 and a message naming ``--i-signed-in``
  (stdout or stderr), before any profile is applied or any adapter is built.
* **Live** (``--live --profile <name> --i-signed-in``): ``auth.apply_profile(<name>)`` runs once, before the adapter
  is built; ``saved_model_configuration(v1_baseline("builder").content.model)`` is the configuration handed to
  ``adapter.invoke(agent_key="builder", configuration=..., schema=htmlit_deck.StoryAnswer, prompt=...)``, where the
  adapter is ``turn_time.DatabricksModelAdapter``. Per case and mode:

  - the first prompt is the offline prompt; the answer is checked with
    ``story_writer._check(story, sources=story_writer.sources_text(payload), visuals=<mode is b>)``;
  - as in ``story_writer._write_story``, the lines that spend the retry are ``errors + gaps + warnings`` minus
    ``htmlit_deck.advice(story)``. When any is left there is ONE retry, whose prompt is
    ``build_general_prompt(payload, <those lines>, visuals=<mode is b>)``; otherwise one call;
  - a fresh ``agent_runtime.RunObservation`` is set on ``agent_runtime._OBSERVED_TEST_RUN`` around each
    ``adapter.invoke`` and reset after it; the call's ``out_tokens`` is that observation's ``output_tokens``;
  - each line is printed after its own calls and before the next line's calls.

  Each live line holds the offline keys plus: ``retry`` (bool); ``out_chars``, ``out_tokens`` and ``latency_ms``,
  each a list with one entry per call in call order (first, then retry), the same numbers as the ``html-it turn:``
  log line: ``out_chars`` is ``len(json.dumps(answer.story, ensure_ascii=False, default=str))``, ``out_tokens`` an int
  or ``None``, ``latency_ms`` the call's wall time as an int; ``findings`` (list of str: the first answer's lines that
  spent the retry, empty when it did not); ``codes`` (list of str: the turn's distinct ``story_writer.problem_code``
  codes, in order). Mode ``a`` lines also carry ``unsourced_advice`` (int): how many of the first answer's
  ``htmlit_quality.advice(..., sources=..., visuals=False)`` lines are ``unsourced-figure`` sentences.

No test reaches a real workspace or model: the adapter, profile resolution and the client factory are guarded, and
every run sets ``DATABRICKS_CONFIG_FILE=/dev/null`` and ``BROWSER=true``.
"""
from __future__ import annotations

import copy
import importlib
import json
import os
import pathlib
import subprocess
import sys
import time

import pytest

import src.core.database  # noqa: F401 - break the import cycle before src.* imports

from evals.harness import auth
from evals.harness.config import v1_baseline
from evals.story_writer import run as sw_run
from src.services import agent_runtime, htmlit_deck, htmlit_general, htmlit_quality
from src.services.graph import story_writer

REPO = pathlib.Path(__file__).resolve().parents[2]
TURN_CASES = pathlib.Path(sw_run.__file__).parent / "turn_cases"
OFFLINE_KEYS = {"case", "mode", "prompt_chars", "example_chars"}
LIVE_KEYS = {"retry", "out_chars", "out_tokens", "latency_ms", "findings", "codes"}
FEEDBACK_MARK = "Your last answer did not build."
SLEEP_S = 0.02


def _example_json(example=None) -> str:
    return json.dumps(htmlit_general.GENERAL_EXAMPLE if example is None else example, separators=(",", ":"))


def _stems() -> list[str]:
    return sorted(p.stem for p in TURN_CASES.glob("*.json"))


def _case(stem: str) -> dict:
    return json.loads((TURN_CASES / f"{stem}.json").read_text())


def _prompt(case: dict, mode: str, errors=None) -> str:
    return htmlit_general.build_general_prompt(sw_run._payload(case), errors, visuals=(mode == "b"))


def _lines(text: str) -> list[dict]:
    return [json.loads(line) for line in text.splitlines() if line.strip()]


def _run_main(tt, argv: list[str]) -> None:
    try:
        tt.main(argv)
    except SystemExit as e:  # a clean run may end with SystemExit(0)
        assert e.code in (0, None), f"main({argv}) exited with {e.code!r}"


# ---------------------------------------------------------------------------
# The stories the fake model answers with. Each is a normalized general story, so normalizing it again, or setting
# its docs links, leaves it as it is, and the expectations hold whichever of those the script does.
# ---------------------------------------------------------------------------
def _story_clean() -> dict:
    """GENERAL_EXAMPLE without its figures topic: no number at all, clean in both modes."""
    s = copy.deepcopy(htmlit_general.GENERAL_EXAMPLE)
    s["topics"] = [t for t in s["topics"] if t.get("id") != "inputs"]
    s["topics"][1]["points"] = [p for p in s["topics"][1]["points"] if p.get("goto") != "inputs"]
    return htmlit_general.normalize_general(s)


def _story_figure() -> dict:
    """GENERAL_EXAMPLE with figures no case states: clean in mode a (advice only), an unsourced-figure finding in b."""
    s = copy.deepcopy(htmlit_general.GENERAL_EXAMPLE)
    inputs = next(t for t in s["topics"] if t.get("id") == "inputs")
    for fig, value in zip(inputs["figures"], ["7391", "8462 hours", "9573 weeks"]):
        fig["value"] = value
    return htmlit_general.normalize_general(s)


def _story_sequence() -> dict:
    """A clean story plus steps written as separate points: a sequence-as-points finding in both modes."""
    s = copy.deepcopy(_story_clean())
    s["topics"].insert(3, {"kind": "points", "id": "steps", "eyebrow": "Plan · steps", "title": "How we get there",
                           "points": ["First, gather the inputs", "Then, review them together",
                                      "Finally, decide the first step"],
                           "say": "Here is how we get there.", "notes": "Walk the steps in order."})
    return htmlit_general.normalize_general(s)


def _spent(story: dict, case: dict, mode: str) -> list[str]:
    """The lines that spend the retry, as story_writer._write_story decides it."""
    check = story_writer._check(story, sources=story_writer.sources_text(sw_run._payload(case)),
                                visuals=(mode == "b"))
    advice = set(htmlit_deck.advice(story))
    return check.errors + check.gaps + [w for w in check.warnings if w not in advice]


def _codes(story: dict, case: dict, mode: str) -> list[str]:
    check = story_writer._check(story, sources=story_writer.sources_text(sw_run._payload(case)),
                                visuals=(mode == "b"))
    out: list[str] = []
    for lines, where in ((check.errors, "error"), (check.gaps, "gap"), (check.warnings, "warning")):
        for line in lines:
            code = story_writer.problem_code(line, where=where)
            if code not in out:
                out.append(code)
    return out


def _unsourced_advice(story: dict, case: dict) -> int:
    lines = htmlit_quality.advice(story, sources=story_writer.sources_text(sw_run._payload(case)), visuals=False)
    return sum(1 for line in lines if htmlit_quality.codes([line]) == ["unsourced-figure"])


# ---------------------------------------------------------------------------
# Guards: nothing here may reach a real workspace or model
# ---------------------------------------------------------------------------
@pytest.fixture(autouse=True)
def _no_real_workspace(monkeypatch):
    monkeypatch.setenv("DATABRICKS_CONFIG_FILE", "/dev/null")
    monkeypatch.setenv("BROWSER", "true")

    def _config(*a, **k):
        raise AssertionError("a test reached databricks.sdk Config (real profile resolution)")

    def _init(self, *a, **k):
        raise AssertionError("a test built the real DatabricksModelAdapter")

    def _invoke(self, **kwargs):
        raise AssertionError("a test reached the real DatabricksModelAdapter.invoke")

    def _client():
        raise AssertionError("a test reached the real Databricks client factory")

    monkeypatch.setattr(auth, "Config", _config)
    monkeypatch.setattr(agent_runtime.DatabricksModelAdapter, "__init__", _init)
    monkeypatch.setattr(agent_runtime.DatabricksModelAdapter, "invoke", _invoke)
    monkeypatch.setattr(agent_runtime.DatabricksModelAdapter, "_default_client_factory", staticmethod(_client))
    yield


@pytest.fixture
def tt():
    """The module under test, imported per test so a missing module fails each test, not collection."""
    return importlib.import_module("evals.story_writer.turn_time")


def _patch_name(monkeypatch, name: str, value, *modules) -> None:
    """Set *name* on every module in *modules* that has it, so a stub holds however the script imported it."""
    for module in modules:
        if hasattr(module, name):
            monkeypatch.setattr(module, name, value)


@pytest.fixture
def no_client(monkeypatch, tt):
    """The adapter and profile resolution raise if the script reaches them."""
    assert hasattr(tt, "DatabricksModelAdapter"), "turn_time must import DatabricksModelAdapter into its namespace"

    class Raising:
        def __init__(self, *a, **k):
            raise AssertionError("turn_time built a DatabricksModelAdapter")

    def raising_apply_profile(*a, **k):
        raise AssertionError("turn_time called auth.apply_profile")

    _patch_name(monkeypatch, "DatabricksModelAdapter", Raising, tt, sw_run, agent_runtime)
    monkeypatch.setattr(auth, "apply_profile", raising_apply_profile)
    _patch_name(monkeypatch, "apply_profile", raising_apply_profile, tt)
    return tt


class _Fake:
    """A fake model: answers by prompt, reports tokens through the observation, and records every call."""

    def __init__(self, first: dict, retry: dict):
        self.first, self.retry = first, retry
        self.events: list[tuple] = []
        self.calls: list[dict] = []
        self.profiles: list[str] = []
        self.models: list = []
        self.config = object()

    def adapter_class(self):
        fake = self

        class FakeAdapter:
            def __init__(self, *args, **kwargs):
                fake.events.append(("adapter",))

            def invoke(self, *, agent_key, configuration, schema, prompt):
                obs = agent_runtime._OBSERVED_TEST_RUN.get()
                is_retry = FEEDBACK_MARK in prompt
                tokens = None if is_retry else 1000 + len(fake.calls)
                # The retry reports no usage: a reused observation would show the first call's tokens instead.
                if tokens is not None:
                    agent_runtime.report_model_token_usage(input_tokens=7, output_tokens=tokens)
                time.sleep(SLEEP_S)
                story = copy.deepcopy(fake.retry if is_retry else fake.first)
                fake.events.append(("invoke",))
                fake.calls.append({"agent_key": agent_key, "configuration": configuration, "schema": schema,
                                   "prompt": prompt, "observation": obs, "tokens": tokens, "story": story})
                return htmlit_deck.StoryAnswer(story=story)

        return FakeAdapter


@pytest.fixture
def live(monkeypatch, tt):
    """Install a fake model; returns a function that runs ``--live`` with given first and retry answers."""
    assert hasattr(tt, "DatabricksModelAdapter"), "turn_time must import DatabricksModelAdapter into its namespace"

    def go(first: dict, retry: dict):
        fake = _Fake(first, retry)

        def fake_apply_profile(profile):
            fake.events.append(("apply_profile", profile))
            fake.profiles.append(profile)
            return "https://example.invalid"

        def fake_saved_model_configuration(model):
            fake.models.append(model)
            return fake.config

        cls = fake.adapter_class()
        _patch_name(monkeypatch, "DatabricksModelAdapter", cls, tt, sw_run)
        monkeypatch.setattr(auth, "apply_profile", fake_apply_profile)
        _patch_name(monkeypatch, "apply_profile", fake_apply_profile, tt)
        _patch_name(monkeypatch, "saved_model_configuration", fake_saved_model_configuration,
                    tt, sw_run, agent_runtime)
        _run_main(tt, ["--live", "--profile", "fake-profile", "--i-signed-in"])
        return fake

    return go


def _check_live(fake: _Fake, lines: list[dict], *, expect_retry) -> None:
    """Every live line against the calls it made, consumed in print order. *expect_retry(mode)* is the planned
    outcome for this design; it is also re-derived from story_writer._check, so the two must agree."""
    stems = _stems()
    assert len(stems) == 5
    assert len(lines) == 10
    assert {(ln["case"], ln["mode"]) for ln in lines} == {(s, m) for s in stems for m in "ab"}

    # Profile first, then the adapter, then the calls.
    assert fake.profiles == ["fake-profile"]
    assert fake.events[0] == ("apply_profile", "fake-profile")
    assert ("adapter",) in fake.events
    assert fake.events.index(("adapter",)) < fake.events.index(("invoke",))
    assert fake.models and all(m == v1_baseline("builder").content.model for m in fake.models)
    assert agent_runtime._OBSERVED_TEST_RUN.get() is None, "the observation was not reset after the calls"

    calls = list(fake.calls)
    pos = 0
    for ln in lines:
        assert OFFLINE_KEYS | LIVE_KEYS <= set(ln), f"missing keys: {OFFLINE_KEYS | LIVE_KEYS - set(ln)}"
        case, mode = _case(ln["case"]), ln["mode"]
        payload = sw_run._payload(case)
        first = calls[pos]
        assert first["prompt"] == _prompt(case, mode), f"{ln['case']}/{mode}: first prompt is not the offline one"
        assert ln["prompt_chars"] == len(first["prompt"])

        spent = _spent(first["story"], case, mode)
        assert bool(spent) is expect_retry(mode), f"test design: {ln['case']}/{mode} spent {spent}"
        n = 2 if spent else 1
        mine = calls[pos:pos + n]
        pos += n

        assert ln["retry"] is bool(spent)
        assert ln["findings"] == spent
        # The turn's codes, as story_writer._log_turn counts them: the first answer's, then the retry's new ones.
        turn_codes: list[str] = []
        for c in mine:
            turn_codes += [code for code in _codes(c["story"], case, mode) if code not in turn_codes]
        assert ln["codes"] == turn_codes
        if spent:
            assert mine[1]["prompt"] == htmlit_general.build_general_prompt(payload, spent, visuals=(mode == "b"))
        for c in mine:
            assert c["agent_key"] == "builder"
            assert c["schema"] is htmlit_deck.StoryAnswer
            assert c["configuration"] is fake.config
            assert isinstance(c["observation"], agent_runtime.RunObservation), "no RunObservation around invoke"
        assert len({id(c["observation"]) for c in mine}) == n, "each call needs its own RunObservation"

        assert ln["out_tokens"] == [c["tokens"] for c in mine]
        assert ln["out_chars"] == [len(json.dumps(c["story"], ensure_ascii=False, default=str)) for c in mine]
        assert len(ln["latency_ms"]) == n
        for ms in ln["latency_ms"]:
            assert isinstance(ms, int) and not isinstance(ms, bool)
            assert ms >= int(SLEEP_S * 1000 * 0.75), f"latency_ms {ms} does not time the call"

        if mode == "a":
            assert ln["unsourced_advice"] == _unsourced_advice(first["story"], case)
        else:
            assert ln.get("unsourced_advice", 0) == 0
    assert pos == len(calls), f"{len(calls) - pos} calls were made that no line reports"


# ---------------------------------------------------------------------------
# The five cases (Step 1)
# ---------------------------------------------------------------------------
def test_turn_cases_are_five_representative_neutral_requests():
    assert TURN_CASES.is_dir(), f"missing {TURN_CASES}"
    stems = _stems()
    assert len(stems) == 5, stems
    with_figures = 0
    for stem in stems:
        text = (TURN_CASES / f"{stem}.json").read_text()
        case = json.loads(text)
        assert isinstance(case, dict)
        assert isinstance(case.get("request"), str) and case["request"].strip(), stem
        figures = case.get("analyst_figures")
        assert figures is None or isinstance(figures, list), stem
        with_figures += bool(figures)
        labels = [v for k, v in case.items()
                  if k not in {"request", "analyst_figures", "analyst_synthesis", "current_story", "changes"}
                  and isinstance(v, str)]
        assert any("representative" in v.lower() for v in labels), f"{stem} is not labelled as representative"
        assert "databricks" not in text.lower(), stem
        assert "/Users/" not in text and "@" not in text, stem
    assert with_figures == 2
    assert any("air traffic" in _case(s)["request"].lower() for s in stems), "no geodistance case"


# ---------------------------------------------------------------------------
# Brief test 1: --offline builds no client and prints ten lines
# ---------------------------------------------------------------------------
def test_offline_prints_ten_lines_and_builds_no_client(no_client, capsys):
    tt = no_client
    _run_main(tt, ["--offline"])
    lines = _lines(capsys.readouterr().out)
    stems = _stems()
    assert len(stems) == 5
    assert len(lines) == 10
    assert sorted((ln["case"], ln["mode"]) for ln in lines) == sorted((s, m) for s in stems for m in "ab")

    example = _example_json()
    for ln in lines:
        assert OFFLINE_KEYS <= set(ln)
        assert not ({"out_chars", "out_tokens", "latency_ms", "retry"} & set(ln)), "offline makes no call"
        for key in ("prompt_chars", "example_chars"):
            assert isinstance(ln[key], int) and not isinstance(ln[key], bool), key
        prompt = _prompt(_case(ln["case"]), ln["mode"])
        assert ln["prompt_chars"] == len(prompt)
        if ln["mode"] == "a" or example in prompt:
            assert example in prompt
            assert ln["example_chars"] == len(example)
        else:  # B3 gave mode b its own examples
            assert 0 < ln["example_chars"] < ln["prompt_chars"]


def test_offline_numbers_follow_the_prompt_and_the_example(no_client, capsys, monkeypatch):
    """A constant cannot pass: swap in a longer example (read at call time), and both numbers grow by its length."""
    tt = no_client
    delta = 777 + len(',"zz_pad":""')
    padded = dict(htmlit_general.GENERAL_EXAMPLE, zz_pad="x" * 777)
    before = {s: len(_prompt(_case(s), "a")) for s in _stems()}
    monkeypatch.setattr(htmlit_general, "GENERAL_EXAMPLE", padded)
    _run_main(tt, ["--offline"])
    lines = _lines(capsys.readouterr().out)
    assert len(lines) == 10
    example = _example_json(padded)
    for ln in lines:
        prompt = _prompt(_case(ln["case"]), ln["mode"])
        assert ln["prompt_chars"] == len(prompt)
        if ln["mode"] == "a":
            assert ln["prompt_chars"] == before[ln["case"]] + delta
        if ln["mode"] == "a" or example in prompt:
            assert ln["example_chars"] == len(example)


def test_offline_runs_as_a_module():
    """``python -m evals.story_writer.turn_time --offline`` with no Databricks config prints ten JSON lines."""
    home = "/tmp/htmlit-quality-home"
    os.makedirs(home, exist_ok=True)
    env = {k: v for k, v in os.environ.items() if k != "CI" and not k.startswith("DATABRICKS_")}
    env.update(DATABRICKS_CONFIG_FILE="/dev/null", BROWSER="true", HOME=home, PYTHONPATH=str(REPO))
    proc = subprocess.run([sys.executable, "-m", "evals.story_writer.turn_time", "--offline"], cwd=REPO, env=env,
                          capture_output=True, text=True, stdin=subprocess.DEVNULL)
    assert proc.returncode == 0, proc.stderr[-2000:]
    lines = _lines(proc.stdout)
    assert len(lines) == 10
    assert all(OFFLINE_KEYS <= set(ln) for ln in lines)


# ---------------------------------------------------------------------------
# Brief test 2: --live without --i-signed-in exits 2 before any client
# ---------------------------------------------------------------------------
def test_live_without_signed_in_flag_exits_2_before_any_client(no_client, capsys):
    tt = no_client
    with pytest.raises(SystemExit) as excinfo:
        tt.main(["--live", "--profile", "fake-profile"])
    assert excinfo.value.code == 2
    out = capsys.readouterr()
    assert "--i-signed-in" in out.out + out.err


# ---------------------------------------------------------------------------
# Brief test 3: the live path, adapter stubbed
# ---------------------------------------------------------------------------
def test_live_retries_on_an_unsourced_figure_in_mode_b_only(live, capsys):
    """Clean in mode a (the figure is advice only), a finding in mode b: one call in a, two in b."""
    fake = live(_story_figure(), _story_clean())
    lines = _lines(capsys.readouterr().out)
    _check_live(fake, lines, expect_retry=lambda mode: mode == "b")
    assert len(fake.calls) == 15
    for ln in lines:
        if ln["mode"] == "a":
            assert ln["retry"] is False and ln["findings"] == [] and ln["codes"] == []
            assert ln["unsourced_advice"] == 1
            assert len(ln["out_tokens"]) == 1
        else:
            assert ln["retry"] is True and ln["codes"] == ["unsourced-figure"]
            assert len(ln["findings"]) == 1 and "7391" in ln["findings"][0]
            assert len(ln["out_tokens"]) == 2 and ln["out_tokens"][1] is None


def test_live_makes_one_call_when_the_answer_is_clean(live, capsys):
    fake = live(_story_clean(), _story_clean())
    lines = _lines(capsys.readouterr().out)
    _check_live(fake, lines, expect_retry=lambda mode: False)
    assert len(fake.calls) == 10
    for ln in lines:
        assert ln["retry"] is False and ln["findings"] == [] and ln["codes"] == []
        assert ln.get("unsourced_advice", 0) == 0


def test_live_retries_in_both_modes_on_a_sequence_written_as_points(live, capsys):
    """sequence-as-points spends the retry with the toggle off too."""
    fake = live(_story_sequence(), _story_clean())
    lines = _lines(capsys.readouterr().out)
    _check_live(fake, lines, expect_retry=lambda mode: True)
    assert len(fake.calls) == 20
    for ln in lines:
        assert ln["retry"] is True and ln["codes"] == ["sequence-as-points"]


def test_live_codes_hold_the_retry_answers_codes_too(live, capsys):
    """``codes`` is the turn's codes, as ``story_writer._log_turn`` counts them: a retry answer's new code is listed."""
    fake = live(_story_sequence(), _story_figure())
    lines = _lines(capsys.readouterr().out)
    _check_live(fake, lines, expect_retry=lambda mode: True)
    assert len(fake.calls) == 20
    for ln in lines:
        if ln["mode"] == "a":  # the retry's figure is advice only with the toggle off
            assert ln["codes"] == ["sequence-as-points"]
        else:
            assert ln["codes"] == ["sequence-as-points", "unsourced-figure"]
