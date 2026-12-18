"""Turn time for the story writer: prompt size, answer size and call time on five requests, in two modes.

Mode ``a`` is the visuals toggle off, mode ``b`` the toggle on. ``--offline`` prints one JSON line per case and mode
(``case``, ``mode``, ``prompt_chars``, ``example_chars``) and builds no client. ``--live --profile <name>
--i-signed-in`` makes the real model calls and adds ``retry``, ``out_chars``, ``out_tokens``, ``latency_ms`` (one
entry per call, first then retry), ``findings`` and ``codes``. Mode ``a`` lines also carry ``unsourced_advice``.
The retry is decided as ``story_writer._write_story`` decides it.
"""
from __future__ import annotations

import argparse
import json
import pathlib
import time

import src.core.database  # noqa: F401 - break import cycle before src.* imports
from evals.harness import auth
from evals.harness.config import v1_baseline
from evals.story_writer.run import _payload
from src.services import agent_runtime, htmlit_deck, htmlit_general, htmlit_quality
from src.services.agent_runtime import DatabricksModelAdapter, saved_model_configuration
from src.services.graph import story_writer

CASES_DIR = pathlib.Path(__file__).parent / "turn_cases"
MODES = ("a", "b")


def _example_chars(prompt: str) -> int:
    """Length of the worked examples the prompt embeds, read at call time: the toggle-off ``GENERAL_EXAMPLE`` (mode
    a), else the toggle-on ``visual_examples_text()`` (mode b). 0 when the prompt embeds neither."""
    example = json.dumps(htmlit_general.GENERAL_EXAMPLE, separators=(",", ":"))
    if example in prompt:
        return len(example)
    visual = htmlit_general.visual_examples_text()
    return len(visual) if visual in prompt else 0


def _offline_line(stem: str, mode: str, prompt: str) -> dict:
    return {"case": stem, "mode": mode, "prompt_chars": len(prompt), "example_chars": _example_chars(prompt)}


def _invoke(adapter, configuration, prompt: str) -> tuple:
    """One model call with its own RunObservation. Returns (answer, out_tokens, latency_ms)."""
    obs = agent_runtime.RunObservation()
    scope = agent_runtime._OBSERVED_TEST_RUN.set(obs)
    started = time.perf_counter()
    try:
        answer = adapter.invoke(agent_key="builder", configuration=configuration,
                                schema=htmlit_deck.StoryAnswer, prompt=prompt)
    finally:
        latency = int(round((time.perf_counter() - started) * 1000))
        agent_runtime._OBSERVED_TEST_RUN.reset(scope)
    return answer, obs.output_tokens, latency


def _normalized(story):
    return htmlit_general.normalize_general(story) if htmlit_general.is_general(story) else story


def _codes(check) -> list:
    out: list = []
    for lines, where in ((check.errors, "error"), (check.gaps, "gap"), (check.warnings, "warning")):
        for line in lines:
            code = story_writer.problem_code(line, where=where)
            if code not in out:
                out.append(code)
    return out


def _live_line(adapter, configuration, case: dict, stem: str, mode: str) -> dict:
    visuals = mode == "b"
    payload = _payload(case)
    sources = story_writer.sources_text(payload)
    prompt = htmlit_general.build_general_prompt(payload, visuals=visuals)
    line = _offline_line(stem, mode, prompt)
    out_chars, out_tokens, latency = [], [], []

    answer, tokens, ms = _invoke(adapter, configuration, prompt)
    out_chars.append(len(json.dumps(answer.story, ensure_ascii=False, default=str)))
    out_tokens.append(tokens)
    latency.append(ms)
    story = _normalized(answer.story)
    check = story_writer._check(story, sources=sources, visuals=visuals)
    advice = set(htmlit_deck.advice(story)) if isinstance(story, dict) else set()
    spent = check.errors + check.gaps + [w for w in check.warnings if w not in advice]
    codes = _codes(check)
    if mode == "a" and isinstance(story, dict):
        lines = htmlit_quality.advice(story, sources=sources, visuals=False)
        line["unsourced_advice"] = sum(1 for x in lines if htmlit_quality.codes([x]) == ["unsourced-figure"])
    if spent:
        retry_prompt = htmlit_general.build_general_prompt(payload, spent, visuals=visuals)
        answer, tokens, ms = _invoke(adapter, configuration, retry_prompt)
        out_chars.append(len(json.dumps(answer.story, ensure_ascii=False, default=str)))
        out_tokens.append(tokens)
        latency.append(ms)
        for code in _codes(story_writer._check(_normalized(answer.story), sources=sources, visuals=visuals)):
            if code not in codes:
                codes.append(code)
    line.update(retry=bool(spent), out_chars=out_chars, out_tokens=out_tokens, latency_ms=latency,
                findings=spent, codes=codes)
    return line


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="turn_time")
    group = ap.add_mutually_exclusive_group(required=True)
    group.add_argument("--offline", action="store_true", help="prompt sizes only; no client, no model call")
    group.add_argument("--live", action="store_true", help="real model calls; needs --profile and --i-signed-in")
    ap.add_argument("--profile", default=None, help="Databricks CLI profile for --live")
    ap.add_argument("--i-signed-in", action="store_true", dest="signed_in",
                    help="confirms you have just signed in to the profile")
    args = ap.parse_args(argv)
    if args.live and not (args.signed_in and args.profile):
        ap.error("--live needs --profile <name> and --i-signed-in (sign in to that profile first)")

    cases = {p.stem: json.loads(p.read_text()) for p in sorted(CASES_DIR.glob("*.json"))}
    if args.offline:
        for stem, case in cases.items():
            for mode in MODES:
                prompt = htmlit_general.build_general_prompt(_payload(case), visuals=(mode == "b"))
                print(json.dumps(_offline_line(stem, mode, prompt)), flush=True)
        return

    auth.apply_profile(args.profile)
    configuration = saved_model_configuration(v1_baseline("builder").content.model)
    adapter = DatabricksModelAdapter()
    for stem, case in cases.items():
        for mode in MODES:
            print(json.dumps(_live_line(adapter, configuration, case, stem, mode)), flush=True)


if __name__ == "__main__":
    main()
