"""Ask Tellr, Task 5, ruling W9: ``evals/edit_sequence.py``, five pointed edits in a row.

``python -m evals.edit_sequence [--config v1-baseline|PATH] [--profile tellr-dev]`` runs five
instructed, pointed builder edits on one real slide in sequence, through the harness's own
``Runner`` (no MLflow run, no judge, no render). Each step's output HTML, its marks stripped
(``strip_pointer_marks``, C25) and re-marked at the next step's pointer
(``mark_pointed_elements``), is the next step's ``current_html``; its scripts are the next
``current_scripts``. Each step is scored with ``edit_scope_score`` against its OWN input. A
pointer that goes stale on the evolving HTML (``mark_pointed_elements`` returns ``None``) fails
that step, and the line names it. It prints one line per step, then ``edit_sequence: k/5``, then
the summed tokens, and exits 0 only at 5/5.

Interface this file fixes for the implementer:

* ``EditStep(pointers: tuple[StagePointer, ...], instruction: str)``, a frozen dataclass;
* ``STEPS``: the five steps; ``POSITION``: the train Meridian gold slide they edit;
* ``base_payload() -> dict``: that slide's builder payload without the three edit keys (the
  builder pack's shape: ``model_payload_for("builder", ...)`` over the gold spec);
* ``run_sequence(config, runner, *, base_payload, html, scripts, steps) -> int``: runs ``steps``
  from ``html``/``scripts``, prints, and returns how many passed. Each step's payload is
  ``{**base_payload, "current_html": <marked>, "current_scripts": <scripts>,
  "edit_instruction": <the step's instruction>}``, handed to ``runner.run(config, payload,
  design_system_active=...)``;
* ``main(argv=None, *, runner=None)``: the CLI; builds a real ``Runner`` only when none is given;
  ``--profile`` (default ``tellr-dev``) goes to ``evals.harness.auth.apply_profile``;
* printed lines: ``step <k>: ...`` per step (``pass`` or ``fail``; a stale pointer's line says
  ``stale`` and names its path), ``edit_sequence: <k>/<n>``, and one line carrying
  ``input_tokens=<sum> output_tokens=<sum>``.

Offline: a fake model adapter on the real ``Runner``; no network.
"""
from __future__ import annotations

import importlib
import re
import sys

import pytest

import src.core.database  # noqa: F401  (break import cycle before src.* imports)

from evals.harness import auth, case, config
from evals.harness.runner import Runner
from src.domain import stage_pointers
from src.domain.stage_pointers import (
    POINTED_ATTR,
    StagePointer,
    mark_pointed_elements,
    parse_slide_body,
    strip_pointer_marks,
)
from src.services.agent_model_payload import model_payload_for
from src.services.agent_runtime import report_model_token_usage

# A small slide: 0 section · 0.0 eyebrow · 0.1 title · 0.2 subtitle · 0.3 ul (0.3.0, 0.3.1 li)
# · 0.4 callout.
SLIDE = """<section class="slide">
  <p class="eyebrow">The Problem</p>
  <h2 class="slide-title">Old title</h2>
  <p class="slide-subtitle">Old subtitle</p>
  <ul class="bullets"><li>First point</li><li>Second point</li></ul>
  <div class="callout">Old callout</div>
</section>
"""
BASE = {"position": 1, "slide_spec": {"position": 1, "title": "t", "purpose": "p"},
        "section_css": ".slide{}"}


def _module():
    return importlib.import_module("evals.edit_sequence")


def _steps(*pointers):
    es = _module()
    return tuple(es.EditStep(pointers=(StagePointer(path=p, tag=t),), instruction=f"Edit {p}.")
                 for p, t in pointers)


DISTINCT = (("0.1", "h2"), ("0.2", "p"), ("0.3.0", "li"), ("0.4", "div"), ("0.0", "p"))


def _outside(body, marked):
    """The first element neither marked, nor inside a marked one, nor holding one."""
    for el in body.find_all(True):
        if any(el is m for m in marked):
            continue
        if any(p is m for m in marked for p in el.parents):
            continue
        if any(p is el for m in marked for p in m.parents):
            continue
        return el
    raise AssertionError("no element outside the pointed ones")


class _Editor:
    """A fake builder: edits the elements its input marks, through the real Runner.

    Each answer sets ``data-step`` on every marked element (in scope, structure unchanged).
    ``keep_marks`` echoes the marks back; ``outside_at`` also sets ``data-oops`` on an element
    outside the pointed ones on that model call; ``retag_at`` renames that call's pointed
    element to a ``div`` (in scope). Every call reports 1000 + n input and 10 + n output tokens.
    """

    def __init__(self, *, keep_marks=False, outside_at=None, retag_at=None):
        self.keep_marks = keep_marks
        self.outside_at = outside_at
        self.retag_at = retag_at
        self.payloads: list[dict] = []
        self.outputs: list[str] = []
        self.current: dict | None = None

    def invoke(self, *, agent_key, configuration, schema, prompt):
        payload = self.current
        step = len(self.payloads) + 1
        self.payloads.append(payload)
        body = parse_slide_body(payload["current_html"])
        marked = [el for el in body.find_all(True) if POINTED_ATTR in el.attrs]
        if step == self.outside_at:
            _outside(body, marked)["data-oops"] = str(step)
        for el in marked:
            el["data-step"] = str(step)
            if step == self.retag_at:
                el.name = "div"
            if not self.keep_marks:
                del el[POINTED_ATTR]
        html = body.decode_contents()
        self.outputs.append(html)
        report_model_token_usage(input_tokens=1000 + step, output_tokens=10 + step)
        return schema(position=payload["position"], html=html,
                      scripts=f"{payload['current_scripts']}//{step}")


def _runner(adapter):
    r = Runner(model_adapter=adapter, max_infra_retries=0)
    real_run = r.run
    seen = []

    def run(cfg, payload, **kw):
        adapter.current = payload
        seen.append(cfg)
        return real_run(cfg, payload, **kw)

    r.run = run
    r.seen_configs = seen
    return r


def _run(adapter, steps, *, html=SLIDE):
    es = _module()
    return es.run_sequence(config.v1_baseline("builder"), _runner(adapter), base_payload=BASE,
                           html=html, scripts="", steps=steps)


def _lines(capsys):
    return capsys.readouterr().out.strip().splitlines()


def _step_line(lines, k):
    found = [line for line in lines if re.match(rf"step {k}\b", line)]
    assert len(found) == 1, (k, lines)
    return found[0].lower()


def _tree(html):
    from bs4 import Comment, NavigableString

    def node(n):
        if isinstance(n, Comment):
            return None
        if isinstance(n, NavigableString):
            return " ".join(str(n).split()) or None
        kids = tuple(k for k in (node(c) for c in n.children) if k is not None)
        return (n.name, tuple(sorted(n.attrs.items())), kids)

    return tuple(k for k in (node(c) for c in parse_slide_body(html).children) if k is not None)


def _marked_paths(html):
    out = []

    def walk(el, prefix):
        for i, child in enumerate(c for c in el.children if hasattr(c, "attrs")):
            path = f"{prefix}.{i}" if prefix else str(i)
            if POINTED_ATTR in child.attrs:
                out.append(path)
            walk(child, path)

    walk(parse_slide_body(html), "")
    return out


# =========================================================================== run_sequence

def test_five_passing_steps_print_five_of_five(capsys):
    adapter = _Editor()
    assert _run(adapter, _steps(*DISTINCT)) == 5
    lines = _lines(capsys)
    assert "edit_sequence: 5/5" in lines
    for k in range(1, 6):
        assert "pass" in _step_line(lines, k)


def test_each_step_s_input_is_the_last_output_marked_at_its_own_pointer(capsys):
    adapter = _Editor()
    _run(adapter, _steps(*DISTINCT))
    assert len(adapter.payloads) == 5
    for k, payload in enumerate(adapter.payloads):
        assert list(payload)[-3:] == ["current_html", "current_scripts", "edit_instruction"]
        assert {key: payload[key] for key in BASE} == BASE
        assert payload["edit_instruction"] == f"Edit {DISTINCT[k][0]}."
        assert _marked_paths(payload["current_html"]) == [DISTINCT[k][0]]
        if k == 0:
            assert _tree(strip_pointer_marks(payload["current_html"])) == _tree(SLIDE)
            assert payload["current_scripts"] == ""
        else:
            # Step k's input carries every earlier step's change: it is the last output.
            assert _tree(strip_pointer_marks(payload["current_html"])) == _tree(
                strip_pointer_marks(adapter.outputs[k - 1]))
            assert payload["current_scripts"] == f"{adapter.payloads[k - 1]['current_scripts']}//{k}"


def test_each_step_is_scored_against_its_own_input(capsys):
    """Step 2 edits the subtitle of a slide whose title step 1 already changed: scored against
    the original slide it would fail, against its own input it passes."""
    from evals.harness import scorers

    adapter = _Editor()
    _run(adapter, _steps(*DISTINCT))
    ok, _ = scorers.edit_scope_score({"current_html": mark_pointed_elements(
        SLIDE, [StagePointer("0.2", "p")])}, {"html": adapter.outputs[1]})
    assert not ok, "the control: the original slide is not step 2's input"
    assert "edit_sequence: 5/5" in _lines(capsys)


def test_a_fake_that_echoes_the_marks_still_scores(capsys, monkeypatch):
    """C25: every output is stripped before it is re-marked, so a builder that leaves the marks
    on its pointed elements passes every step, and no step's input carries a stale mark."""
    calls = []
    real = stage_pointers.strip_pointer_marks

    def spy(html):
        calls.append(html)
        return real(html)

    for module in (stage_pointers, sys.modules.get("evals.edit_sequence") or _module()):
        for name, value in list(vars(module).items()):
            if value is real:
                monkeypatch.setattr(module, name, spy)

    adapter = _Editor(keep_marks=True)
    assert _run(adapter, _steps(*DISTINCT)) == 5
    assert "edit_sequence: 5/5" in _lines(capsys)
    assert all(POINTED_ATTR in out for out in adapter.outputs)
    for k in range(1, 5):
        assert adapter.outputs[k - 1] in calls, f"step {k}'s output was not stripped"
        assert _marked_paths(adapter.payloads[k]["current_html"]) == [DISTINCT[k][0]]


def test_one_out_of_scope_step_is_four_of_five_and_names_the_step(capsys):
    adapter = _Editor(outside_at=3)
    assert _run(adapter, _steps(*DISTINCT)) == 4
    lines = _lines(capsys)
    assert "edit_sequence: 4/5" in lines
    assert "fail" in _step_line(lines, 3)
    for k in (1, 2, 4, 5):
        assert "pass" in _step_line(lines, k), k


def test_a_stale_pointer_fails_its_step_and_is_named(capsys):
    """Step 2 turns the pointed subtitle into a div (in scope), so step 3's pointer at the same
    path, still a ``p``, is stale on the evolving slide."""
    steps = _steps(("0.1", "h2"), ("0.2", "p"), ("0.2", "p"), ("0.3.0", "li"), ("0.4", "div"))
    adapter = _Editor(retag_at=2)
    assert _run(adapter, steps) == 4
    lines = _lines(capsys)
    assert "edit_sequence: 4/5" in lines
    stale = _step_line(lines, 3)
    assert "fail" in stale and "stale" in stale and "0.2" in stale, stale
    for k in (1, 2, 4, 5):
        assert "pass" in _step_line(lines, k), k


def test_the_summed_tokens_are_printed(capsys):
    _run(_Editor(), _steps(*DISTINCT))
    (line,) = [line for line in _lines(capsys) if "input_tokens=" in line]
    assert int(re.search(r"\binput_tokens=(\d+)\b", line).group(1)) == sum(1000 + k for k in range(1, 6))
    assert int(re.search(r"\boutput_tokens=(\d+)\b", line).group(1)) == sum(10 + k for k in range(1, 6))


# =========================================================================== the real sequence

def test_the_five_steps_edit_one_real_slide():
    es = _module()
    assert len(es.STEPS) == 5
    assert all(isinstance(s, es.EditStep) for s in es.STEPS)
    gold = case.gold_slide(es.POSITION)
    for step in es.STEPS:
        assert step.pointers and step.instruction.strip()
        assert mark_pointed_elements(gold, list(step.pointers)) is not None, step


def test_the_base_payload_is_the_gold_slide_s_builder_payload():
    es = _module()
    slide = case.gold_deck_spec()["slides"][es.POSITION]
    assert es.base_payload() == model_payload_for("builder", {
        "position": es.POSITION, "slide_spec": slide, "assumes": slide["assumes"],
        "hands_off": slide["hands_off"], "resolved_data": case.gold_deck_spec()["resolved_data"],
        "section_html": "", "section_css": case.meridian_section_css(),
        "resolved_style": case.meridian_resolved_style(), "design_system_active": True,
    })


def _main(argv, runner, monkeypatch):
    """``main`` with the injected runner: no profile reaches the real auth, and no other live
    call (an endpoint probe) is made."""
    import databricks.sdk

    es = _module()
    profiles = []
    real = auth.apply_profile
    monkeypatch.setattr(auth, "apply_profile", lambda p: profiles.append(p) or "https://h")
    if getattr(es, "apply_profile", None) is real:
        monkeypatch.setattr(es, "apply_profile", lambda p: profiles.append(p) or "https://h")

    class _NoWorkspace:
        def __init__(self, *a, **k):
            raise AssertionError("edit_sequence made a live workspace call with a fake runner")

    monkeypatch.setattr(databricks.sdk, "WorkspaceClient", _NoWorkspace)
    try:
        es.main(argv, runner=runner)
        code = 0
    except SystemExit as e:
        code = e.code
    return code, profiles


def test_main_runs_the_real_steps_to_five_of_five_and_exits_zero(capsys, monkeypatch):
    """Each pointer resolves on a correct previous output (W9), and 5/5 exits 0."""
    es = _module()
    adapter = _Editor()
    runner = _runner(adapter)
    code, profiles = _main([], runner, monkeypatch)
    assert code in (0, None)
    assert "edit_sequence: 5/5" in _lines(capsys)
    assert profiles == [auth.DEFAULT_PROFILE] == ["tellr-dev"]
    assert [cfg.name for cfg in runner.seen_configs] == ["v1-baseline"] * 5
    first = adapter.payloads[0]
    assert first["current_html"] == mark_pointed_elements(
        case.gold_slide(es.POSITION), list(es.STEPS[0].pointers))
    assert first["current_scripts"] == case.gold_scripts(es.POSITION)
    assert [p["edit_instruction"] for p in adapter.payloads] == [s.instruction for s in es.STEPS]


def test_main_exits_non_zero_below_five(capsys, monkeypatch):
    code, _ = _main([], _runner(_Editor(outside_at=2)), monkeypatch)
    assert "edit_sequence: 4/5" in _lines(capsys)
    assert code not in (0, None)


def test_main_takes_a_config_and_a_profile(capsys, monkeypatch):
    path = case.EVALS_DIR / "configs" / "builder" / "presenter-text.yaml"
    runner = _runner(_Editor())
    code, profiles = _main(["--config", str(path), "--profile", "other-profile"], runner,
                           monkeypatch)
    assert code in (0, None)
    assert profiles == ["other-profile"]
    assert {cfg.name for cfg in runner.seen_configs} == {config.load_config(path).name}
