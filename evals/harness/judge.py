"""LLM judge wrapper (mlflow make_judge) and calibration helper."""
import dataclasses
import json
import pathlib
import types
from typing import Literal

from mlflow.genai import make_judge

from evals.harness.case import PACKS_DIR, Case, cases_dirname, load_cases, split_kwargs
from evals.harness.scorers import compose_operations_answer

JUDGE_ENDPOINT = "databricks-claude-sonnet-5"


def judge_prompt(agent_key: str) -> str:
    return (PACKS_DIR / agent_key / "judge_prompt.md").read_text()


def build_judge(agent_key: str, *, model: str = JUDGE_ENDPOINT):
    return make_judge(
        name=f"{agent_key}_equivalence",
        instructions=judge_prompt(agent_key),
        model=f"databricks:/{model}",
        feedback_value_type=Literal["pass", "fail"],
    )


def _brief_or_finding(case: Case):
    p = case.payload
    role = case.agent_key
    if role in ("builder", "build_reviewer"):
        # The judge needs the sourced data to tell real figures from invented / contradicted ones.
        brief = {"slide_spec": p.get("slide_spec"), "resolved_data": p.get("resolved_data")}
        # A slide built on a deck style is judged against the pieces the role was given (C21).
        if p.get("deck_style") is not None:
            brief["deck_style"] = p["deck_style"]
        # A builder editing a stored slide (Ask Tellr, W3) is judged on whether it made the change
        # asked for; the stored slide itself is not shown, so a case without one keeps its brief.
        if role == "builder" and p.get("edit_instruction") is not None:
            brief["edit_instruction"] = p["edit_instruction"]
        return brief
    if role in ("fixer", "fix_reviewer"):
        return p.get("finding")
    if role == "architect":
        brief = {"message": p.get("message"), "current_deck_spec": p.get("current_deck_spec")}
        # A Stage Slide case's right answer depends on the slide on stage ("change the title"
        # means its title); like the builder's deck_style, shown only when there is one, so a
        # case without a stage keeps exactly its old brief.
        if p.get("stage_slide") is not None:
            brief["stage_slide"] = p["stage_slide"]
        # What the user pointed at on the stage slide (Ask Tellr, W3), only when there is any.
        if p.get("pointed_elements") is not None:
            brief["pointed_elements"] = p["pointed_elements"]
        return brief
    if role == "data_analyst":
        return p.get("data_request")
    if role == "deck_reviewer":
        # The spotlighted slides string: the judge must see the deck to rule a finding supported.
        return {"narrative_arc": p.get("narrative_arc"), "call_to_action": p.get("call_to_action"),
                "slides": p.get("slides")}
    return p


def _measures_dict(measures):
    if measures is None:
        return None
    return dataclasses.asdict(measures)


def _judged(case: Case, answer):
    """``answer`` as the judge sees it: an architect edit given as operations is shown in its
    composed full-deck form, so it reads like a deck_spec answer (C2). Anything else is as-is.

    Not on a re-description case (``expect.full_deck_spec``, the sweeper's describe-only turn):
    production composes no operations there, so an operations answer is shown as given rather
    than as a full deck_spec production never persists.
    """
    if case.agent_key != "architect" or (case.expect or {}).get("full_deck_spec"):
        return answer
    return compose_operations_answer(answer, (case.payload or {}).get("current_deck_spec"))


def judge_payload(case: Case, result, measures) -> dict:
    """Everything the judge sees: the candidate, the reference, the brief and the measures.

    The one place both judge paths (``mlflow_run``'s ``judge`` scorer and ``calibrate``) build it,
    through ``_verdict``, so the candidate and the reference are normalised alike on both.
    """
    return {
        "candidate": _judged(case, result.structured),
        "reference": _judged(case, case.reference),
        "brief_or_finding": _brief_or_finding(case),
        "measures": _measures_dict(measures),
    }


def load_calibration(
    agent_key: str, case_id: str, *, split: str = "train", root: pathlib.Path | None = None
) -> dict | None:
    """A case's ``calibration.json``, from ``root`` (a named case set) or the split's tree."""
    base = pathlib.Path(root) if root is not None else PACKS_DIR / agent_key / cases_dirname(split)
    path = base / case_id / "calibration.json"
    if not path.exists():
        return None
    return json.loads(path.read_text())


def _verdict(judge, case: Case, candidate, measures=None) -> tuple[str, str]:
    """Return ("pass"|"fail"|"error", detail). Errors are never pass or fail.

    For pass/fail, ``detail`` is the judge's own rationale; for an error it names the error.
    """
    payload = judge_payload(case, types.SimpleNamespace(structured=candidate), measures)
    outputs = payload.pop("candidate")
    expectations = payload
    try:
        fb = judge(outputs=outputs, expectations=expectations)
    except Exception as e:  # noqa: BLE001 - a judge error is neither pass nor fail
        return "error", f"{type(e).__name__}: {e}"
    if getattr(fb, "error", None) is not None:
        return "error", str(fb.error)
    value = getattr(fb, "value", None)
    v = value.strip().lower() if isinstance(value, str) else None
    if v in ("pass", "fail"):
        return v, str(getattr(fb, "rationale", None) or "")
    return "error", f"unrecognised judge value {value!r}"


def calibrate(agent_key: str, *, model: str = JUDGE_ENDPOINT, render_fn=None,
              split: str = "train", case_filter: list[str] | None = None,
              root: pathlib.Path | None = None) -> list[dict]:
    """Judge each case's reference and its ``should_fail``; ``root`` calibrates a named case
    set (``case.case_set_dir``) instead of the split's cases."""
    kw = split_kwargs(split) if root is None else {"root": root}
    cases = load_cases(agent_key, **kw)
    if case_filter:
        wanted = {str(c) for c in case_filter}
        cases = [c for c in cases if c.case_id in wanted]
    if not cases:
        return []  # empty pack: no judge_prompt.md needed, nothing to calibrate
    judge = build_judge(agent_key, model=model)
    rows = []
    for case in cases:
        cal = load_calibration(agent_key, case.case_id, **kw)
        if not cal or "should_fail" not in cal:
            rows.append({
                "case_id": case.case_id, "reference_passed": False,
                "mutation_failed": False, "trusted": False,
                "reason": "missing calibration.json (no should_fail output)",
            })
            continue
        ref_m = render_fn(case, case.reference) if render_fn else None
        mut_m = render_fn(case, cal["should_fail"]) if render_fn else None
        ref_v, ref_detail = _verdict(judge, case, case.reference, ref_m)
        mut_v, mut_detail = _verdict(judge, case, cal["should_fail"], mut_m)
        ref_ok = ref_v == "pass"
        mut_fail = mut_v == "fail"
        reasons = []
        if ref_v == "error":
            reasons.append(f"judge error on reference ({ref_detail})")
        elif not ref_ok:
            reasons.append("judge failed the reference")
        if mut_v == "error":
            reasons.append(f"judge error on should_fail ({mut_detail})")
        elif not mut_fail:
            reasons.append("judge passed the should_fail output")
        rows.append({
            "case_id": case.case_id, "reference_passed": ref_ok,
            "mutation_failed": mut_fail, "trusted": ref_ok and mut_fail,
            "reason": "; ".join(reasons),
        })
    return rows
