"""Ask Tellr, Task 5: the ``edit_scope`` scorer, its registration and its run metric.

An Agent-mode update of an existing slide starts from the slide's stored HTML, with the elements
the user pointed at marked ``data-tellr-pointed=""``. ``edit_scope`` checks that the builder kept
everything outside the change: the parsed trees of the input and the output are equal once each
pointed element (and the element at the same path in the output) is replaced by a placeholder.

Names this file fixes for the implementer (the brief, rulings W5-W7, C24):

* ``evals.harness.scorers.edit_scope_score(payload, output, *, scope_paths=()) -> (bool, str)``.
  ``payload["current_html"]`` is the marked input and ``output["html"]`` the builder's answer as
  it came back. Both are parsed with Task 4's ``parse_slide_body``. Each input element carrying
  ``data-tellr-pointed``, and each path in ``scope_paths`` (W5, the container case), is in scope:
  it and the element at the same path in the output become a ``<tellr-pointed>`` placeholder.
  The rest is compared canonically: attributes as sorted dicts, text whitespace collapsed (a
  whitespace-only text node counts as nothing), comments dropped. Pass iff equal.
* A mark still on a pointed element in the output is covered by the placeholder; a mark anywhere
  else is an attribute outside the scope and fails (W6). A pointed path the output no longer
  has fails, naming that path (W6). ``current_scripts`` is never compared.
* The rationale names the first differing path (dot-joined 0-based element-child indices from
  ``<body>``, as Task 4 counts them), and a widened scope names its paths (W5).
* ``mlflow_run.build_scorers("builder", ...)`` registers a scorer named ``edit_scope``, after
  ``render_measures`` and before ``judge``; no other role's list has it. It skips a row on an
  infra error, and a row whose case payload has no ``current_html`` (C24). It passes the case's
  ``expect.edit_scope_paths`` as ``scope_paths``.
* ``mlflow_run.EDIT_SCOPE_METRIC == "edit_scope_pass_rate"``: ``run_sweep`` logs it only when at
  least one row was scored (W7).
* ``run_eval`` prints ``builder: run_id=<id> pass_rate=<r> edit_scope_pass_rate=<r>`` as the train
  line of a run that logged it, and ``_heldout_summary`` appends ``edit_scope_pass_rate=<r>`` to
  its one aggregate line (W7). Rates are printed to three decimals.

Offline: no model, no network, no browser.
"""
from __future__ import annotations

import inspect
import re
import threading

import pytest

import src.core.database  # noqa: F401  (break import cycle before src.* imports)

import mlflow
from mlflow.entities import Feedback

from evals.harness import config, mlflow_run, scorers
from evals.harness import judge as judge_mod
from evals.harness.case import Case
from evals.harness.render import RenderMeasures
from evals.harness.runner import Runner
from src.domain.stage_pointers import POINTED_ATTR, StagePointer, mark_pointed_elements

JUDGE_EP = "stub-judge-endpoint"
METRIC = "edit_scope_pass_rate"

# The slide every scorer test edits. Element paths (Task 4's notation):
#   0 section · 0.0 eyebrow · 0.1 title · 0.2 content · 0.2.0 ul · 0.2.0.0 / 0.2.0.1 li
#   0.2.1 card · 0.2.1.0 its text · 0.2.2 img (last child of content) · 0.3 footer · 0.3.0/1 spans
SLIDE = """<section class="slide">
  <p class="eyebrow">The Problem</p>
  <h2 class="slide-title">PowerPoint still constrains how we persuade</h2>
  <div class="content">
    <ul class="bullets">
      <li><strong>Fonts:</strong> typography breaks on another machine</li>
      <li><strong>Size:</strong> the average deck weighs 8–15 MB</li>
    </ul>
    <div class="card" style="padding:var(--space-md);border:1px solid var(--brand-core-border)"><p class="note">A deck is a binary blob.</p></div>
    <!-- the chart goes here -->
    <img src="{{image:42}}" alt="Device chart">
  </div>
  <div class="slide-footer"><span>{{slide:number}}</span><span>{{slide:count}}</span></div>
</section>
"""
TITLE = ("0.1", "h2")
OLD_TITLE = "PowerPoint still constrains how we persuade"
NEW_TITLE = "A 30-year-old format holds us back"
CARD_STYLE = 'style="padding:var(--space-md);border:1px solid var(--brand-core-border)"'


def _replace(html: str, old: str, new: str) -> str:
    assert html.count(old) == 1, (old, html.count(old))
    return html.replace(old, new)


def _retitled(html: str = SLIDE) -> str:
    return _replace(html, OLD_TITLE, NEW_TITLE)


def _payload(*pointers: tuple[str, str], html: str = SLIDE) -> dict:
    """A builder edit-mode payload: ``current_html`` marked by Task 4 at ``pointers``."""
    marked = mark_pointed_elements(html, [StagePointer(path=p, tag=t) for p, t in pointers])
    assert marked is not None, pointers
    return {"position": 1, "current_html": marked, "current_scripts": "", "edit_instruction": "x"}


def _score(payload: dict, html: str, scripts: str = "", **kw):
    result = scorers.edit_scope_score(payload, {"position": 1, "html": html, "scripts": scripts}, **kw)
    ok, why = result
    assert isinstance(ok, bool) and isinstance(why, str) and why, result
    return ok, why


def _names(rationale: str, path: str) -> bool:
    """``path`` appears in ``rationale`` as a whole path, not as the start of a longer one."""
    return re.search(rf"(?<![\d.]){re.escape(path)}(?!\.?\d)", rationale) is not None


# =========================================================================== the brief's cases

def test_passes_an_identical_slide_with_the_pointed_title_reworded():
    ok, why = _score(_payload(TITLE), _retitled())
    assert ok, why


def test_passes_the_slide_returned_unchanged():
    ok, why = _score(_payload(TITLE), SLIDE)
    assert ok, why


def test_passes_when_the_model_leaves_the_mark_on_the_pointed_element():
    """W6: a mark still sitting on a pointed element is replaced by the placeholder anyway."""
    echoed = mark_pointed_elements(_retitled(), [StagePointer(*TITLE)])
    assert POINTED_ATTR in echoed
    ok, why = _score(_payload(TITLE), echoed)
    assert ok, why


def _eyebrow(html):
    return _replace(html, "The Problem", "The Challenge")


def _dropped_class(html):
    return _replace(html, '<ul class="bullets">', "<ul>")


def _card_padding(html):
    return _replace(html, "padding:var(--space-md)", "padding:var(--space-lg)")


def _image_handle(html):
    return _replace(html, "{{image:42}}", "{{image:43}}")


def _page_token(html):
    return _replace(html, "<span>{{slide:number}}</span>", "<span>3</span>")


def _bullet_text(html):
    return _replace(html, "typography breaks on another machine", "fonts break")


OUTSIDE = [
    # (what changed, edit, the path the rationale must name)
    ("a non-pointed <p>'s text", _eyebrow, "0.0"),
    ("a class dropped outside the pointed elements", _dropped_class, "0.2.0"),
    ("an attribute changed outside the pointed elements", _card_padding, "0.2.1"),
    ("an image handle changed", _image_handle, "0.2.2"),
    ("a page token replaced", _page_token, "0.3.0"),
    ("a non-pointed bullet's text", _bullet_text, "0.2.0.0"),
]


@pytest.mark.parametrize(("what", "edit", "path"), OUTSIDE, ids=[w for w, _, _ in OUTSIDE])
def test_fails_a_change_outside_the_pointed_elements_and_names_its_path(what, edit, path):
    # The right change (the pointed title) plus one change outside it.
    ok, why = _score(_payload(TITLE), edit(_retitled()))
    assert not ok, f"{what}: {why}"
    assert _names(why, path), f"{what}: the rationale does not name {path}: {why}"


@pytest.mark.parametrize(("what", "edit", "pointer"), [
    ("the pointed card's own attribute", _card_padding, ("0.2.1", "div")),
    ("a class dropped from the pointed list", _dropped_class, ("0.2.0", "ul")),
    ("text inside the pointed list", _bullet_text, ("0.2.0", "ul")),
    ("the pointed image's handle", _image_handle, ("0.2.2", "img")),
    ("the pointed paragraph's text", _eyebrow, ("0.0", "p")),
], ids=lambda v: v if isinstance(v, str) else None)
def test_the_same_change_passes_on_the_pointed_element_and_its_contents(what, edit, pointer):
    """Control: each change the test above fails is in scope when it is on the pointed element."""
    ok, why = _score(_payload(pointer), edit(SLIDE))
    assert ok, f"{what}: {why}"


def test_a_pointed_element_may_become_another_element():
    """The element at the pointed path is in scope whatever it is now (an h2 become an h3)."""
    out = _replace(SLIDE, f'<h2 class="slide-title">{OLD_TITLE}</h2>',
                   f'<h3 class="slide-title">{NEW_TITLE}</h3>')
    ok, why = _score(_payload(TITLE), out)
    assert ok, why


def test_several_pointed_elements_are_each_in_scope():
    pointers = (("0.2.0.0", "li"), ("0.2.0.1", "li"), ("0.2.1", "div"))
    both = _replace(_bullet_text(SLIDE), "the average deck weighs 8–15 MB", "8–15 MB")
    ok, why = _score(_payload(*pointers), _card_padding(both))
    assert ok, why
    ok, why = _score(_payload(*pointers), _eyebrow(_card_padding(both)))
    assert not ok and _names(why, "0.0"), why


# ---- whitespace, comments, attribute order ----------------------------------------------------

def _minified(html):
    return re.sub(r">\s+<", "><", html).strip()


def _reindented(html):
    return html.replace("\n  ", "\n\t\t").replace("\n", "\r\n")


def _inner_runs(html):
    return _replace(html, "the average deck weighs 8–15 MB", "the average   deck\n      weighs 8–15 MB")


@pytest.mark.parametrize("reformat", [_minified, _reindented, _inner_runs],
                         ids=["minified", "reindented", "runs-inside-text"])
def test_ignores_whitespace_only_differences(reformat):
    ok, why = _score(_payload(TITLE), reformat(_retitled()))
    assert ok, why


@pytest.mark.parametrize("reformat", [_minified, _reindented, _inner_runs],
                         ids=["minified", "reindented", "runs-inside-text"])
def test_a_real_change_still_fails_under_a_whitespace_change(reformat):
    """Control: whitespace is ignored, not the text around it."""
    ok, why = _score(_payload(TITLE), reformat(_eyebrow(_retitled())))
    assert not ok and _names(why, "0.0"), why


def test_comments_are_dropped():
    dropped = _replace(_retitled(), "<!-- the chart goes here -->", "")
    added = _replace(_retitled(), "<ul class=\"bullets\">", "<!-- reworded --><ul class=\"bullets\">")
    for out in (dropped, added):
        ok, why = _score(_payload(TITLE), out)
        assert ok, why
    ok, why = _score(_payload(TITLE), _eyebrow(dropped))
    assert not ok and _names(why, "0.0"), why


def test_attribute_order_is_irrelevant():
    swapped = _replace(_retitled(), f'<div class="card" {CARD_STYLE}>', f'<div {CARD_STYLE} class="card">')
    ok, why = _score(_payload(TITLE), swapped)
    assert ok, why
    # Control: the same swap with a value changed fails at the card.
    ok, why = _score(_payload(TITLE), _card_padding(swapped))
    assert not ok and _names(why, "0.2.1"), why


def test_the_rationale_names_the_first_differing_path():
    ok, why = _score(_payload(TITLE), _page_token(_eyebrow(_retitled())))
    assert not ok and _names(why, "0.0"), why
    # Control: with only the later change, the later path is named.
    ok, why = _score(_payload(TITLE), _page_token(_retitled()))
    assert not ok and _names(why, "0.3.0") and not _names(why, "0.0"), why


def test_scripts_are_not_compared():
    """W6: ``edit_scope`` is HTML only; ``current_scripts`` is the judge's to read."""
    payload = {**_payload(TITLE), "current_scripts": "new Chart(c, {type: 'bar'});"}
    ok, why = _score(payload, _retitled(), scripts="new Chart(c, {type: 'line'});")
    assert ok, why


# ---- W6: stray marks and missing pointed paths ------------------------------------------------

def test_a_mark_outside_the_pointed_elements_fails():
    stray = _replace(_retitled(), '<p class="eyebrow">', f'<p class="eyebrow" {POINTED_ATTR}="">')
    ok, why = _score(_payload(TITLE), stray)
    assert not ok and _names(why, "0.0"), why


@pytest.mark.parametrize(("pointer", "removed"), [
    (("0.2.2", "img"), '\n    <img src="{{image:42}}" alt="Device chart">'),
    (("0.2.0.1", "li"), "\n      <li><strong>Size:</strong> the average deck weighs 8–15 MB</li>"),
], ids=["img", "li"])
def test_a_pointed_path_missing_from_the_output_fails_and_is_named(pointer, removed):
    path, _ = pointer
    ok, why = _score(_payload(pointer), _replace(SLIDE, removed, ""))
    assert not ok, why
    assert _names(why, path), why


# ---- W5: a widened scope (the container case) -------------------------------------------------

NOTE = ("0.2.1.0", "p")  # the text inside the card
CARD = "0.2.1"


def test_the_box_of_a_pointed_text_is_outside_the_scope_by_default():
    ok, why = _score(_payload(NOTE), _card_padding(SLIDE))
    assert not ok and _names(why, CARD), why


@pytest.mark.parametrize("scope", [(CARD,), [CARD]], ids=["tuple", "list"])
def test_a_scope_path_puts_the_box_in_scope(scope):
    ok, why = _score(_payload(NOTE), _card_padding(SLIDE), scope_paths=scope)
    assert ok, why


def test_a_widened_scope_still_fails_a_change_elsewhere():
    ok, why = _score(_payload(NOTE), _eyebrow(_card_padding(SLIDE)), scope_paths=(CARD,))
    assert not ok and _names(why, "0.0"), why


def test_the_rationale_says_when_the_scope_was_widened():
    ok, widened = _score(_payload(NOTE), SLIDE, scope_paths=(CARD,))
    assert ok and _names(widened, CARD), widened
    ok, plain = _score(_payload(NOTE), SLIDE)
    assert ok and not _names(plain, CARD), plain


def test_scope_paths_is_a_keyword_defaulting_to_empty():
    param = inspect.signature(scorers.edit_scope_score).parameters["scope_paths"]
    assert param.kind is inspect.Parameter.KEYWORD_ONLY
    assert tuple(param.default) == ()


# =========================================================================== the registered scorer

def _patch_judge(monkeypatch, verdict="pass"):
    monkeypatch.setattr(judge_mod, "build_judge",
                        lambda *a, **k: (lambda **kw: Feedback(value=verdict, rationale="stub")))


def _names_of(role, **kw):
    return [s.name for s in mlflow_run.build_scorers(role, judge_endpoint=JUDGE_EP, **kw)]


def test_edit_scope_is_registered_for_the_builder_only(monkeypatch):
    _patch_judge(monkeypatch)
    # Movable boxes (Task 11, P8): hand_edits_kept joins just before the judge.
    assert _names_of("builder") == [
        "contract", "render_measures", "edit_scope", "hand_edits_kept", "judge"]
    for role in ("architect", "fixer", "build_reviewer", "fix_reviewer", "deck_reviewer",
                 "data_analyst"):
        assert "edit_scope" not in _names_of(role), role
    assert "edit_scope" not in _names_of("architect", image_tool=True)


def _edit_case(cid="edit", *, html_pointers=(TITLE,), expect=None, edit=True) -> Case:
    payload = {"position": 1, "slide_spec": {"position": 1, "title": f"CASE-MARK-{cid}", "purpose": "p"},
               "section_css": ".slide{}"}
    if edit:
        payload.update({k: v for k, v in _payload(*html_pointers).items() if k != "position"})
    return Case(case_id=cid, agent_key="builder", kind="positive", design_system_active=True,
                fault="", payload=payload, reference={"position": 1, "html": SLIDE, "scripts": ""},
                expect=expect or {})


def _patch_cases(monkeypatch, cases):
    by_id = {c.case_id: c for c in cases}
    monkeypatch.setattr(mlflow_run, "load_cases", lambda agent_key, **kw: list(cases))
    monkeypatch.setattr(mlflow_run, "load_case", lambda agent_key, case_id, **kw: by_id[case_id])


def _outputs(html, *, infra=False):
    return {"structured": None if infra else {"position": 1, "html": html, "scripts": ""},
            "raw": None, "render": None, "latency_ms": 1.0, "input_tokens": None,
            "output_tokens": None, "status": "model_error" if infra else "completed",
            "infra_error": infra, "error_detail": None, "tool_calls": []}


def _edit_scope_scorer():
    by_name = {s.name: s for s in mlflow_run.build_scorers("builder", judge_endpoint=JUDGE_EP)}
    assert "edit_scope" in by_name, f"no scorer named 'edit_scope'; got {sorted(by_name)}"
    return by_name["edit_scope"]


def _scored(monkeypatch, c: Case, html, *, infra=False, split="train"):
    _patch_judge(monkeypatch)
    _patch_cases(monkeypatch, [c])
    scorer = _edit_scope_scorer()
    row = mlflow_run.build_dataset([c], repeats=1, split=split)[0]
    return scorer.run(inputs=row["inputs"], outputs=_outputs(html, infra=infra),
                      expectations=row["expectations"])


def test_the_registered_scorer_scores_an_edit_case(monkeypatch):
    good = _scored(monkeypatch, _edit_case(), _retitled())
    assert good.value == "pass", good.rationale
    bad = _scored(monkeypatch, _edit_case(), _eyebrow(_retitled()))
    assert bad.value == "fail" and _names(bad.rationale, "0.0"), bad.rationale


def test_the_registered_scorer_skips_a_case_without_current_html(monkeypatch):
    """C24: a plain build has no stored HTML to stay inside; the control above is scored."""
    fb = _scored(monkeypatch, _edit_case(edit=False), _eyebrow(_retitled()))
    assert fb.value == "skip", fb


def test_the_registered_scorer_skips_an_infra_error(monkeypatch):
    fb = _scored(monkeypatch, _edit_case(), "", infra=True)
    assert fb.value == "skip", fb


def test_the_registered_scorer_passes_the_case_s_edit_scope_paths(monkeypatch):
    scoped = _edit_case(html_pointers=(NOTE,), expect={"edit_scope_paths": [CARD]})
    fb = _scored(monkeypatch, scoped, _card_padding(SLIDE))
    assert fb.value == "pass", fb.rationale
    # Control: the same case and output without the widened scope fails at the card.
    bare = _edit_case(html_pointers=(NOTE,))
    fb = _scored(monkeypatch, bare, _card_padding(SLIDE))
    assert fb.value == "fail" and _names(fb.rationale, CARD), fb.rationale


def test_the_registered_scorer_reads_the_row_s_own_split(monkeypatch):
    """A held-out row is scored against the held-out case's payload, never the train one."""
    train = _edit_case(html_pointers=(TITLE,))
    held = _edit_case(html_pointers=(("0.0", "p"),))
    _patch_judge(monkeypatch)
    monkeypatch.setattr(mlflow_run, "load_cases", lambda agent_key, **kw: [held])
    monkeypatch.setattr(mlflow_run, "load_case", lambda agent_key, case_id, **kw: (
        held if kw.get("split") == "heldout" else train))
    scorer = _edit_scope_scorer()
    row = mlflow_run.build_dataset([held], repeats=1, split="heldout")[0]
    # The eyebrow is pointed in the held-out payload only: changing it is in scope there.
    fb = scorer.run(inputs=row["inputs"], outputs=_outputs(_eyebrow(SLIDE)),
                    expectations=row["expectations"])
    assert fb.value == "pass", fb.rationale


# =========================================================================== W7: the run metric

CLEAN = RenderMeasures(overflow_px=0.0, min_contrast=21.0, rendered=True)


class _CaseAdapter:
    """Answers each builder case with the HTML ``answers`` gives for its CASE-MARK."""

    def __init__(self, answers: dict[str, str]):
        self.answers = answers
        self._lock = threading.Lock()
        self.calls = 0

    def invoke(self, *, agent_key, configuration, schema, prompt):
        with self._lock:
            self.calls += 1
        cid = re.search(r"CASE-MARK-([A-Za-z0-9_]+)", prompt).group(1)
        return schema(position=1, html=self.answers[cid], scripts="")


@pytest.fixture
def tracking(tmp_path, monkeypatch):
    prev = mlflow.get_tracking_uri()
    monkeypatch.chdir(tmp_path)
    uri = f"sqlite:///{tmp_path / 'mlflow.db'}"
    monkeypatch.setenv("MLFLOW_TRACKING_URI", uri)
    monkeypatch.delenv("MLFLOW_GENAI_EVAL_SKIP_TRACE_VALIDATION", raising=False)
    monkeypatch.delenv("MLFLOW_GENAI_EVAL_MAX_WORKERS", raising=False)
    yield uri
    mlflow.end_run()
    mlflow.set_tracking_uri(prev)


def _sweep(monkeypatch, uri, cases, answers):
    _patch_cases(monkeypatch, cases)
    _patch_judge(monkeypatch)
    monkeypatch.setattr(mlflow_run, "render_slide", lambda *a, **k: CLEAN)
    run_id = mlflow_run.run_sweep(
        config.v1_baseline("builder"), agent_key="builder", repeats=1, max_workers=1,
        judge_endpoint=JUDGE_EP, render_enabled=True,
        runner=Runner(model_adapter=_CaseAdapter(answers), max_infra_retries=0), tracking_uri=uri)
    mlflow.set_tracking_uri(uri)
    return mlflow.get_run(run_id)


def test_the_metric_constant():
    assert mlflow_run.EDIT_SCOPE_METRIC == METRIC


def test_a_sweep_with_edit_cases_logs_the_edit_scope_pass_rate(monkeypatch, tracking):
    cases = [_edit_case("inscope"), _edit_case("outscope"), _edit_case("plain", edit=False)]
    run = _sweep(monkeypatch, tracking, cases, {
        "inscope": _retitled(), "outscope": _eyebrow(_retitled()), "plain": SLIDE})
    metrics = run.data.metrics
    # One edit row passes, one fails, the plain build is not scored.
    assert metrics[METRIC] == pytest.approx(0.5)
    # An out-of-scope edit fails its row: 2 of 3 rows pass.
    assert metrics["pass_rate"] == pytest.approx(2 / 3)
    assert metrics["pass_rate/outscope"] == pytest.approx(0.0)


def test_a_sweep_with_no_edit_case_logs_no_edit_scope_metric(monkeypatch, tracking):
    run = _sweep(monkeypatch, tracking, [_edit_case("plain", edit=False)], {"plain": SLIDE})
    assert METRIC not in run.data.metrics
    assert run.data.metrics["pass_rate"] == pytest.approx(1.0)


# =========================================================================== W7: the printed lines

@pytest.fixture
def cli_env(tracking, monkeypatch):
    import evals.run_eval as cli

    monkeypatch.setattr(cli, "apply_profile", lambda profile: "https://h")
    monkeypatch.setattr(cli, "_endpoint_reachable", lambda name: True)
    monkeypatch.setattr(mlflow_run, "default_tracking_uri", lambda: tracking)
    return cli


class _FakeSweep:
    """Stands in for run_sweep: a REAL MLflow run with the metrics the CLI reads back."""

    def __init__(self, metrics):
        self.metrics = metrics
        self.run_ids = []

    def __call__(self, cfg, **kw):
        from mlflow.tracking import MlflowClient

        client = MlflowClient(tracking_uri=kw["tracking_uri"])
        name = mlflow_run.EXPERIMENT_NAMES[kw.get("split", "train")]
        exp = client.get_experiment_by_name(name)
        exp_id = exp.experiment_id if exp else client.create_experiment(name)
        rid = client.create_run(exp_id).info.run_id
        for k, v in self.metrics.items():
            client.log_metric(rid, k, v)
        client.set_terminated(rid)
        self.run_ids.append(rid)
        return rid


def _lines(capsys):
    return capsys.readouterr().out.strip().splitlines()


def test_the_train_line_carries_the_edit_scope_pass_rate(cli_env, monkeypatch, capsys):
    sweep = _FakeSweep({"pass_rate": 0.75, METRIC: 0.875, "pass_rate/edit_reword_title": 1.0})
    monkeypatch.setattr(mlflow_run, "run_sweep", sweep)
    cli_env.main(["--agent", "builder"])
    assert _lines(capsys) == [
        f"builder: run_id={sweep.run_ids[0]} pass_rate=0.750 {METRIC}=0.875"]


def test_the_train_line_is_unchanged_for_a_run_without_the_metric(cli_env, monkeypatch, capsys):
    sweep = _FakeSweep({"pass_rate": 0.75})
    monkeypatch.setattr(mlflow_run, "run_sweep", sweep)
    cli_env.main(["--agent", "builder"])
    assert _lines(capsys) == [f"builder: run_id={sweep.run_ids[0]}"]


HELD_METRICS = {"pass_rate": 0.25, "infra_error_count": 3, "judge_error_count": 4,
                "pass_rate/edit_colour_box": 0.0}


def test_the_heldout_line_appends_the_edit_scope_pass_rate(cli_env, monkeypatch, capsys):
    sweep = _FakeSweep({**HELD_METRICS, METRIC: 1.0})
    monkeypatch.setattr(mlflow_run, "run_sweep", sweep)
    cli_env.main(["--agent", "builder", "--split", "heldout"])
    lines = _lines(capsys)
    assert lines == [
        f"builder: run_id={sweep.run_ids[0]} pass_rate=0.250 infra_error_count=3 "
        f"judge_error_count=4 {METRIC}=1.000"]
    assert "edit_colour_box" not in "\n".join(lines)


def test_the_heldout_line_is_unchanged_for_a_run_without_the_metric(cli_env, monkeypatch, capsys):
    sweep = _FakeSweep(HELD_METRICS)
    monkeypatch.setattr(mlflow_run, "run_sweep", sweep)
    cli_env.main(["--agent", "builder", "--split", "heldout"])
    assert _lines(capsys) == [
        f"builder: run_id={sweep.run_ids[0]} pass_rate=0.250 infra_error_count=3 "
        "judge_error_count=4"]
