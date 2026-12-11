"""CLI: sweep an agent config through the eval harness, or calibrate the judge."""
from __future__ import annotations

import argparse
import pathlib
import sys
import warnings

import src.core.database  # noqa: F401 - break import cycle before src.* imports
from evals.harness import auth, judge, mlflow_run
from evals.harness import render as render_mod
from evals.harness.case import case_set_dir, split_kwargs
from evals.harness.config import AgentEvalConfig, load_config, prices, v1_baseline
from src.services.graph_definition_manifest import GRAPH_V1_AGENT_KEYS
from src.services.model_endpoint_catalog import gateway_endpoint_name

HTML_ROLES = ("builder", "fixer")


def apply_profile(profile: str) -> str:
    return auth.apply_profile(profile)


def _endpoint_reachable(endpoint_name: str) -> bool:
    """Probe the serving endpoint behind *endpoint_name*; True if it resolves.

    A ``system.ai.<m>`` gateway model name is not a serving-endpoint name, so the probe
    looks up ``gateway_endpoint_name(name)`` (``databricks-<m>``); the agent call keeps
    the configured name.
    """
    try:
        from databricks.sdk import WorkspaceClient

        WorkspaceClient().serving_endpoints.get(gateway_endpoint_name(endpoint_name))
        return True
    except Exception:  # noqa: BLE001 - any failure means not reachable
        return False


def validate_endpoint(config: AgentEvalConfig) -> None:
    name = config.content.model.endpoint_name
    if name not in prices():
        warnings.warn(
            f"endpoint_name {name!r} has no entry in prices.yaml; cost will be unestimated",
                      UserWarning, stacklevel=2)
    if not _endpoint_reachable(name):
        raise SystemExit(
            f"endpoint_name {name!r} is not reachable "
            f"(probed serving endpoint {gateway_endpoint_name(name)!r}; agent {config.agent_key})"
        )


def _load(agent_key: str, config_arg: str) -> AgentEvalConfig:
    if config_arg == "v1-baseline":
        return v1_baseline(agent_key)
    cfg = load_config(config_arg)
    if cfg.agent_key != agent_key:
        raise SystemExit(f"--config is for agent {cfg.agent_key!r} but --agent is {agent_key!r}")
    return cfg


def _calibration_render_fn(case, candidate):
    """Render a calibration output as a sweep renders the candidate: Meridian, then the case's
    deck style."""
    return render_mod.render_slide(
        candidate.get("html", ""), candidate.get("scripts") or "",
        section_css=mlflow_run.render_section_css(case))


def _print_trust_table(agent_key: str, rows: list[dict]) -> None:
    print(f"\n== judge calibration: {agent_key} ==")
    if not rows:
        print("(no cases in this pack yet; nothing to calibrate)")
        return
    print(f"{'case_id':<20}{'ref_passed':<12}{'mut_failed':<12}{'trusted':<9}reason")
    for r in rows:
        print(f"{r['case_id']:<20}{str(r['reference_passed']):<12}{str(r['mutation_failed']):<12}"
              f"{str(r['trusted']):<9}{r.get('reason', '')}")


#: The scorer pass rates a summary line prints when the run logged them, in this order: the
#: builder's ``edit_scope``, then the hand-edit scorers (movable boxes).
SCORER_RATE_METRICS = (
    mlflow_run.EDIT_SCOPE_METRIC,
    mlflow_run.HAND_EDITS_KEPT_METRIC,
    mlflow_run.HAND_EDIT_ATTRIBUTION_METRIC,
)


def _scorer_rates(metrics: dict) -> str:
    """`` <metric>=<rate>`` for each of ``SCORER_RATE_METRICS`` the run logged, in order (the
    aggregate rates only: never a per-case one)."""
    return "".join(f" {name}={metrics[name]:.3f}" for name in SCORER_RATE_METRICS
                   if metrics.get(name) is not None)


def _heldout_summary(agent_key: str, run_id: str) -> str:
    """One aggregate line read back from the MLflow run: no case ids, rationales, payloads or
    references. Each scorer rate of ``SCORER_RATE_METRICS`` is appended when the run logged
    it."""
    from mlflow.tracking import MlflowClient

    client = MlflowClient(tracking_uri=mlflow_run.default_tracking_uri())
    metrics = client.get_run(run_id).data.metrics
    pr = metrics.get("pass_rate")
    pr_s = f"{pr:.3f}" if pr is not None else "n/a"
    line = (f"{agent_key}: run_id={run_id} pass_rate={pr_s} "
            f"infra_error_count={int(metrics.get('infra_error_count', 0))} "
            f"judge_error_count={int(metrics.get('judge_error_count', 0))}")
    return line + _scorer_rates(metrics)


def _logged_metrics(run_id: str) -> dict:
    """The metrics logged on ``run_id``, read back from the tracking store; empty when the store
    holds no such run. A local sqlite store that does not exist holds no run, and looking must not
    create it (MLflow creates and migrates a missing database on first use)."""
    from mlflow.exceptions import MlflowException
    from mlflow.tracking import MlflowClient

    uri = mlflow_run.default_tracking_uri()
    prefix = "sqlite:///"
    if uri.startswith(prefix) and not pathlib.Path(uri[len(prefix):]).exists():
        return {}
    try:
        return dict(MlflowClient(tracking_uri=uri).get_run(run_id).data.metrics)
    except MlflowException:
        return {}


def _train_summary(agent_key: str, run_id: str) -> str:
    """The train line: the run id, and for a run that logged a scorer rate of
    ``SCORER_RATE_METRICS`` (the builder swept an edit case, or a role swept a hand-edit case),
    its pass rate and each such rate, read back from the MLflow run."""
    line = f"{agent_key}: run_id={run_id}"
    metrics = _logged_metrics(run_id)
    rates = _scorer_rates(metrics)
    if not rates:
        return line
    pr = metrics.get("pass_rate")
    pr_s = f"{pr:.3f}" if pr is not None else "n/a"
    return f"{line} pass_rate={pr_s}{rates}"


def _image_tool_summary(agent_key: str, run_id: str) -> str:
    """The train line of an image-tool sweep: the run's pass rate and its ``image_tool`` scorer's,
    read back from the MLflow run."""
    from mlflow.tracking import MlflowClient

    client = MlflowClient(tracking_uri=mlflow_run.default_tracking_uri())
    metrics = client.get_run(run_id).data.metrics

    def rate(key: str) -> str:
        value = metrics.get(key)
        return f"{value:.3f}" if value is not None else "n/a"

    metric = (mlflow_run.DATA_TOOL_METRIC if agent_key == "data_analyst"
              else mlflow_run.IMAGE_TOOL_METRIC)
    return f"{agent_key}: run_id={run_id} pass_rate={rate('pass_rate')} {metric}={rate(metric)}"


def main(argv: list[str] | None = None):
    argv = sys.argv[1:] if argv is None else list(argv)
    if argv and argv[0] == "story_writer":
        from evals.story_writer import run as story_writer_run

        return story_writer_run.main(argv[1:])
    ap = argparse.ArgumentParser(prog="run_eval")
    ap.add_argument("--agent", default="all", help="'all' or an agent key")
    ap.add_argument("--config", default="v1-baseline",
                    help="path to a YAML config or 'v1-baseline'")
    ap.add_argument("--repeats", type=int, default=3)
    ap.add_argument("--max-workers", type=int, default=8)
    ap.add_argument("--judge-endpoint", default=judge.JUDGE_ENDPOINT)
    ap.add_argument("--cases", default=None, help="comma-separated case ids, e.g. 2,4")
    ap.add_argument("--split", choices=("train", "heldout"), default="train",
                    help="case set to evaluate (heldout runs print only aggregate counts)")
    ap.add_argument("--case-set", default=None,
                    help="sweep or calibrate a named case set (evals/packs/<agent>/cases_<NAME>/, "
                         "e.g. image_tool) instead of the split's cases; train only")
    ap.add_argument("--calibrate", action="store_true")
    ap.add_argument("--no-render", action="store_true")
    ap.add_argument("--profile", default=auth.DEFAULT_PROFILE,
                    help="Databricks CLI profile every live call uses (overrides .env / shell "
                         "DATABRICKS_HOST); pass '' to keep the ambient env")
    args = ap.parse_args(argv)

    agents = list(GRAPH_V1_AGENT_KEYS) if args.agent == "all" else [args.agent]
    for a in agents:
        if a not in GRAPH_V1_AGENT_KEYS:
            raise SystemExit(f"unknown agent {a!r}; valid: {list(GRAPH_V1_AGENT_KEYS)}")

    if args.case_set is not None:
        if args.split != "train":
            raise SystemExit(f"--case-set {args.case_set!r} has no {args.split!r} split")
        try:
            case_set_dir(agents[0], args.case_set)
        except ValueError as e:
            raise SystemExit(f"--case-set: {e}") from e

    if args.profile:
        # Before any model call: pin host/credentials so the .env's DATABRICKS_* cannot win.
        apply_profile(args.profile)

    case_filter = [c.strip() for c in args.cases.split(",") if c.strip()] if args.cases else None

    if args.calibrate:
        calibrated: set[str] = set()
        for a in agents:
            where = (split_kwargs(args.split) if args.case_set is None
                     else {"root": case_set_dir(a, args.case_set)})
            rows = judge.calibrate(
                a, model=args.judge_endpoint,
                render_fn=_calibration_render_fn if a in HTML_ROLES else None,
                case_filter=case_filter,
                **where)
            calibrated.update(r["case_id"] for r in rows)
            if case_filter and not rows:
                print(f"{a}: skipped - no case matches --cases {case_filter}")
                continue
            _print_trust_table(a, rows)
        unknown = [c for c in case_filter or [] if c not in calibrated]
        if unknown:
            # A typo must not silently calibrate nothing (or fewer cases than named).
            raise SystemExit(
                f"--cases names no case to calibrate for {agents}: unknown id(s) {unknown}")
        return

    if args.agent == "all" and args.config != "v1-baseline":
        raise SystemExit(
            "--agent all requires --config v1-baseline (a YAML config targets one agent)")
    ran = 0
    for a in agents:
        cfg = _load(a, args.config)
        validate_endpoint(cfg)
        try:
            run_id = mlflow_run.run_sweep(
                cfg, agent_key=a, repeats=args.repeats, max_workers=args.max_workers,
                judge_endpoint=args.judge_endpoint, case_filter=case_filter,
                render_enabled=not args.no_render,
                tracking_uri=mlflow_run.default_tracking_uri(), case_set=args.case_set,
                **split_kwargs(args.split))
        except mlflow_run.NoCasesError as e:
            print(f"{a}: skipped - {e}")
            continue
        ran += 1
        if args.split == "train" and (cfg.image_tool or cfg.data_tools or args.case_set is not None):
            print(_image_tool_summary(a, run_id))
        elif args.split == "train":
            print(_train_summary(a, run_id))
        else:
            print(_heldout_summary(a, run_id))
    if not ran:
        raise SystemExit(
            f"no cases to evaluate for {agents} "
            "(packs have no cases yet or --cases matched none)")


if __name__ == "__main__":
    main()
