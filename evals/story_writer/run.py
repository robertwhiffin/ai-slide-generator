"""Score the story writer's output with deterministic checks, one JSON line per case.

No judge and no MLflow. ``unsourced_figures`` is for a person to read, never a pass or fail.
"""
from __future__ import annotations

import argparse
import json
import pathlib
import re
from typing import Any

import src.core.database  # noqa: F401 - break import cycle before src.* imports
from evals.harness import auth
from evals.harness.config import v1_baseline
from src.services import htmlit_deck
from src.services.agent_runtime import DatabricksModelAdapter, saved_model_configuration

CASES_DIR = pathlib.Path(__file__).parent / "cases"
_FIGURE = re.compile(r"\d[\d.,]*\s?(?:%|x|k|M|B)?")


def _walk_strings(node: Any):
    """Every string value in *node*, depth first. Dict keys are not yielded."""
    if isinstance(node, str):
        yield node
    elif isinstance(node, dict):
        for v in node.values():
            yield from _walk_strings(v)
    elif isinstance(node, (list, tuple)):
        for v in node:
            yield from _walk_strings(v)


def _walk_texts(node: Any):
    """Like ``_walk_strings`` but numbers count too (used for the current story)."""
    if isinstance(node, bool):
        return
    if isinstance(node, (int, float)):
        yield str(node)
    elif isinstance(node, str):
        yield node
    elif isinstance(node, dict):
        for v in node.values():
            yield from _walk_texts(v)
    elif isinstance(node, (list, tuple)):
        for v in node:
            yield from _walk_texts(v)


def _sources(case: dict) -> list[str]:
    texts: list[str] = []
    for key in ("source", "request", "analyst_synthesis"):
        if isinstance(case.get(key), str):
            texts.append(case[key])
    figures = case.get("analyst_figures")
    if isinstance(figures, list):
        texts.extend(str(f) for f in figures if f is not None)
    texts.extend(_walk_texts(case.get("current_story")))
    return texts


def _candidates(story: dict):
    key_numbers = story.get("key_numbers")
    if isinstance(key_numbers, list):
        for item in key_numbers:
            if isinstance(item, dict) and item.get("value") is not None:
                yield str(item["value"]).strip()
    for text in _walk_strings(story):
        for m in _FIGURE.finditer(text):
            yield m.group(0).strip().rstrip(".,").strip()


def score(story: Any, case: dict) -> dict:
    size = len(json.dumps(story).encode())
    if not isinstance(story, dict):
        return {"builds": False, "gaps": 0, "unsourced_figures": [], "size_bytes": size}
    check = htmlit_deck.check_story(story)
    sources = _sources(case)
    unsourced: list[str] = []
    for cand in _candidates(story):
        if cand and cand not in unsourced and not any(cand in s for s in sources):
            unsourced.append(cand)
    return {"builds": check.ok, "gaps": len(check.gaps),
            "unsourced_figures": unsourced, "size_bytes": size}


def _payload(case: dict) -> dict:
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


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="run_eval story_writer")
    ap.add_argument("--profile", default=auth.DEFAULT_PROFILE,
                    help="Databricks CLI profile (token-less OAuth)")
    ap.add_argument("--case", default=None, help="a case file stem; default all cases")
    args = ap.parse_args(argv)

    stems = sorted(p.stem for p in CASES_DIR.glob("*.json"))
    if args.case is not None and args.case not in stems:
        raise SystemExit(f"unknown case {args.case!r}; known: {stems}")
    chosen = stems if args.case is None else [args.case]

    auth.apply_profile(args.profile)
    configuration = saved_model_configuration(v1_baseline("builder").content.model)
    adapter = DatabricksModelAdapter()

    failed = False
    for stem in chosen:
        case = json.loads((CASES_DIR / f"{stem}.json").read_text())
        try:
            answer = adapter.invoke(
                agent_key="builder", configuration=configuration,
                schema=htmlit_deck.StoryAnswer,
                prompt=htmlit_deck.build_prompt(_payload(case)))
            story = answer.story
            if not isinstance(story, dict):
                raise TypeError(f"story is {type(story).__name__}, not an object")
        except Exception as e:  # noqa: BLE001 - one bad case must not stop the run
            failed = True
            print(json.dumps({"case": stem, "builds": False,
                              "error": f"{type(e).__name__}: {str(e)[:300]}"}))
            continue
        scores = score(story, case)
        topics = len(htmlit_deck.topics(story)) if scores["builds"] else 0
        failed = failed or not scores["builds"]
        print(json.dumps({"case": stem, **scores, "topics": topics}))
    if failed:
        raise SystemExit(1)
