"""CLI: five pointed builder edits of one real slide in a row, each scored by ``edit_scope``.

Ask Tellr (Task 5, W9). A slide edited again and again must not drift outside the parts the user
points at. This runs ``STEPS`` on the train Meridian gold slide at ``POSITION`` through the
harness's own ``Runner`` (no MLflow run, no judge, no render). Each step's input is the previous
step's output HTML, its marks stripped (``strip_pointer_marks``, C25) and re-marked at the step's
own pointer (``mark_pointed_elements``), with the previous output's scripts; each step is scored
with ``edit_scope_score`` against that input. A pointer that no longer resolves on the evolving
slide fails its step, and the slide goes on unchanged to the next one.

    python -m evals.edit_sequence [--config v1-baseline|PATH] [--profile tellr-dev]

It prints one line per step, then ``edit_sequence: k/5`` and the summed tokens for the spend
ledger, and exits 0 only when every step passes.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass

import src.core.database  # noqa: F401 - break import cycle before src.* imports
from evals.harness import auth, case
from evals.harness.config import AgentEvalConfig, load_config, v1_baseline
from evals.harness.runner import Runner
from evals.harness.scorers import edit_scope_score
from evals.packs.builder import mutations as builder_pack
from src.domain.stage_pointers import StagePointer, mark_pointed_elements, strip_pointer_marks

AGENT = "builder"


@dataclass(frozen=True)
class EditStep:
    """One edit: the elements pointed at, on the slide as the earlier steps left it, and the
    instruction the architect would write."""

    pointers: tuple[StagePointer, ...]
    instruction: str


#: The train gold slide the steps edit: the problem slide (eyebrow, title, subtitle, a list of
#: four bullets and a callout).
POSITION = 1

#: Five edits in a row. Each points at an element that no earlier step restructures, so every
#: pointer still resolves on a correct previous output: the list gains a bullet inside itself,
#: and nothing before the callout gains or loses an element.
STEPS = (
    EditStep((StagePointer("0.1", "h2"),),
             'Reword this title to "PowerPoint\'s 30-year-old format holds our decisions back".'),
    EditStep((StagePointer("0.2", "p"),),
             "Shorten this subtitle to one short line of at most eight words."),
    EditStep((StagePointer("0.3.0", "ul"),),
             "Add a fifth bullet to this list on accessibility: retrofitting it to a finished deck "
             "is slow, manual work."),
    EditStep((StagePointer("0.3.1", "div"),),
             "Give this callout a 4px left border in violet, var(--brand-accents-violet)."),
    EditStep((StagePointer("0.0", "p"),),
             'Change this eyebrow to "Why change".'),
)


def base_payload() -> dict:
    """The gold slide's builder payload, without the three edit keys: the builder pack's shape."""
    deck = case.gold_deck_spec()
    return builder_pack._payload(deck["slides"][POSITION], deck["resolved_data"])


def _paths(step: EditStep) -> str:
    return ", ".join(f"{p.path} ({p.tag})" for p in step.pointers)


def run_sequence(
    config: AgentEvalConfig,
    runner: Runner,
    *,
    base_payload: dict,
    html: str,
    scripts: str,
    steps,
) -> int:
    """Run ``steps`` from ``html``/``scripts``, print one line per step and the totals, and
    return how many steps passed."""
    passed = 0
    input_tokens = output_tokens = 0
    for number, step in enumerate(steps, 1):
        marked = mark_pointed_elements(html, list(step.pointers))
        if marked is None:
            print(f"step {number}: FAIL - stale pointer {_paths(step)}: the slide no longer has "
                  "that element there")
            continue
        payload = {
            **base_payload,
            "current_html": marked,
            "current_scripts": scripts,
            "edit_instruction": step.instruction,
        }
        result = runner.run(
            config, payload,
            design_system_active=bool(base_payload.get("design_system_active")))
        input_tokens += result.input_tokens or 0
        output_tokens += result.output_tokens or 0
        output = result.structured
        if result.infra_error or not isinstance(output, dict):
            print(f"step {number}: FAIL - no output ({result.status}: {result.error_detail})")
            continue
        ok, why = edit_scope_score(payload, output)
        passed += ok
        print(f"step {number}: {'pass' if ok else 'FAIL'} - {_paths(step)}: {why}")
        # The slide as this step left it, without the marks, is what the next step edits.
        html = strip_pointer_marks(output.get("html") or "")
        scripts = output.get("scripts") or ""
    print(f"edit_sequence: {passed}/{len(steps)}")
    print(f"input_tokens={input_tokens} output_tokens={output_tokens}")
    return passed


def main(argv: list[str] | None = None, *, runner: Runner | None = None) -> None:
    ap = argparse.ArgumentParser(prog="edit_sequence")
    ap.add_argument("--config", default="v1-baseline",
                    help="path to a builder YAML config or 'v1-baseline'")
    ap.add_argument("--profile", default=auth.DEFAULT_PROFILE,
                    help="Databricks CLI profile every live call uses; pass '' to keep the "
                         "ambient env")
    args = ap.parse_args(argv)
    if args.profile:
        auth.apply_profile(args.profile)
    config = v1_baseline(AGENT) if args.config == "v1-baseline" else load_config(args.config)
    if config.agent_key != AGENT:
        raise SystemExit(
            f"--config is for agent {config.agent_key!r}; edit_sequence runs the builder")
    passed = run_sequence(
        config, runner if runner is not None else Runner(),
        base_payload=base_payload(), html=case.gold_slide(POSITION),
        scripts=case.gold_scripts(POSITION), steps=STEPS)
    if passed != len(STEPS):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
