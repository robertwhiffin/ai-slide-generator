# ruff: noqa: F811 — the conftest_graph fixtures are imported, then requested by name.
"""The builder sees what the user pointed at; stale pointers and checker fixes are
reported (Ask Tellr, plan Task 4; spec §6; PLAN-CORRECTIONS C17, C18, C20; supervisor
rulings U1, U2, U4, U6, U7).

The user pointed at parts of the slide on the stage (``stage_elements``, each
``{path, tag, label, text}``, on a stage slide that carries a ``slide_id``), and the
architect gave that slide an instructed ``update``.  The contract this file pins:

* ``build_branch_payload`` copies ``stage_elements`` and ``stage_slide_id`` (the stage
  slide's ``slide_id``) into the branch payload of a position that has an
  ``edit_instruction``, only when this turn's elements are non-empty and the stage
  carries a ``slide_id``; otherwise neither key, and it never raises (C17, U7).  They
  are metadata: no model payload ever carries them (U7).
* In edit mode, when the row's ``slide_id`` is the stage's, the builder model is
  handed ``current_html`` with ``data-tellr-pointed=""`` on exactly the pointed
  elements (html5lib's serialisation, compared as a tree, C20).  A pointer that no
  longer matches the stored slide (a missing path or another tag) is stale: the
  model is handed the row's HTML byte for byte, still with ``edit_instruction``, and
  exactly one ``info`` row says so in the exact stale-pointer copy for
  ``slide_number(position)``.  Pointers about another slide, or a slide with no
  stored HTML to edit (missing or placeholder row), mark nothing and say nothing.
  The parse retry and the safety regenerate see the same ``current_html`` (U2).
* Every builder answer, the first and the safety regenerate's, is stored without any
  mark, in both modes; its ``scripts`` are untouched (C18, U4).
* A pointed edit on a tool-image turn keeps the slide's own images and writes no
  "not placed" notice for them (U6, S7).
* When the fix reviewer lets the fixer's candidate win on a slide whose record
  carries a truthy ``edit_instruction`` and the fixer's ``change_summary`` is not
  blank, exactly one ``info`` row says ``While making your change to slide N, I also
  fixed this: <summary>``, after the row is written (U1).

How this file asserts: the REAL ``architect_node`` runs an ``intent="edit"`` turn over
real SQLite rows (``graph_env``) with the stage state in it, then the real
``build_branch_payload``, ``builder_node``, ``slide_pipeline_node`` and
``fix_reviewer_node``, with only the models stubbed at the runtime.  Assertions are
on what each MODEL was handed (exact key sets) and what the user is shown (the exact
``info`` rows), never on a helper's internals.  Marked HTML is compared with the
tree comparator of ``test_stage_pointers.py``, the test's own html5lib parse.  Every
"nothing happens" case carries, in the same test, the control that shows it does
happen when the condition is met, so each test is red until the behaviour exists.
"""

from __future__ import annotations

import json
import uuid
from types import SimpleNamespace
from typing import Any, Callable, Dict, List, Optional, Sequence

import pytest
from langchain_core.exceptions import OutputParserException

from src.database.models.session import SessionSlide, UserSession
from src.domain.skill_io import BuilderOutput, FixerOutput
from src.services.graph import nodes
from src.services.graph.nodes import (
    build_branch_payload,
    fix_reviewer_node,
    slide_pipeline_node,
)
from src.services.graph.state import scoped
from src.utils.slide_hash import compute_slide_hash
from tests.fixtures.model_payload_keys import (
    BUILDER_MODEL_KEYS,
    BUILDER_RETRY_MODEL_KEYS,
    FIXER_MODEL_KEYS,
    SLIDE_REVIEW_MODEL_KEYS,
)
from tests.unit.conftest_graph import (  # noqa: F401 — graph_env is a fixture
    builder_out,
    finding,
    graph_env,
    make_spec,
    review_out,
)
from tests.unit.test_architect_edit_operations import _ops_out, _turn
from tests.unit.test_architect_insert_slide import _persist
from tests.unit.test_builder_edit_mode import (
    CLEAN_HTML,
    EDIT_KEYS,
    EDITED_HTML,
    IMAGED_HTML,
    INSTRUCTION,
    NOT_PLACED,
    OTHER_INSTRUCTION,
    PLACEHOLDER,
    REVIEW_INSTRUCTION,
    ROW_BACKDROP,
    ROW_BACKDROP_DECL,
    ROW_IMAGE,
    ROW_IMG,
    STRAY_IMAGE,
    TOOL_IMAGE,
    TOOL_IMG,
    UNSAFE_HTML,
    WITH_STRAY_HTML,
    _assert_edit_mode,
    _assert_plan_mode,
    _build,
    _imaged_deck,
    _seed_deck,
    _slide_html,
    _tool_turn,
    _update,
)
from tests.unit.test_stage_pointers import (
    HANDLES,
    HANDLES_HTML,
    KPI,
    POINTED,
    _marked,
    _tree,
)

TURN = "turn-1"

# ---------------------------------------------------------------------------
# The exact copy (plan Global Constraints, "Exact copy"; the apostrophe is ASCII)
# ---------------------------------------------------------------------------

#: The stale-pointer notice for slide 3 (position 2), written out in full.
STALE_SLIDE_3 = (
    "I couldn't find what you pointed at on slide 3 because the slide had changed, "
    "so I treated your request as being about the whole slide."
)
#: The fixer's summary and the checker-fix notice for slide 2 (position 1), verbatim
#: from the brief.
SUMMARY = "Shortened the footer so it fits"
CHECKER_FIX_SLIDE_2 = (
    "While making your change to slide 2, I also fixed this: Shortened the footer so it fits"
)

#: The metadata keys of this task: branch payload only, never a model's.
STAGE_KEYS = ("stage_elements", "stage_slide_id")

# ---------------------------------------------------------------------------
# The stage slide and what the user pointed at
# ---------------------------------------------------------------------------

#: The stage slide is the real KPI card-grid slide (test_stage_pointers.KPI):
#: ``div.slide`` > [p (0), h2.dk-title (1), div.dk-grid3 (2), p (3), div.dk-footer (4)].
KPI_SCRIPTS = "console.log('kpi');"

#: Stage elements as ``invoke_graph`` writes them (Task 2): ``{path, tag, label, text}``.
TITLE = {
    "path": "0.1",
    "tag": "h2",
    "label": "Title",
    "text": "Profitable, cash-generative, de-levering growth",
}
CARD_VALUE = {"path": "0.2.3.1", "tag": "div", "label": "Text", "text": "$82.6M"}
#: Pointers the stored slide no longer matches: a path that is gone, another tag.
GONE = {"path": "0.9", "tag": "h2", "label": "Title", "text": "Old heading"}
WRONG_TAG = {"path": "0.1", "tag": "table", "label": "Table", "text": ""}

#: Another slide with the stage slide's shape (the title path resolves there too).
KPI_LOOKALIKE = KPI.replace(
    "Profitable, cash-generative, de-levering growth", "Another slide's own title"
)
#: Another slide where the title path does not resolve.
PLAIN = '<div class="slide"><p>Only a paragraph</p></div>'

#: What the builder model answers in the pipeline: the stage slide retitled, with the
#: mark it was handed left on (C18), and the fixer's shorter footer.
EDITED_KPI = KPI.replace(
    "Profitable, cash-generative, de-levering growth", "Profitable, cash-generative growth"
)
MARKED_ANSWER = EDITED_KPI.replace(
    '<h2 class="dk-title">', '<h2 class="dk-title" data-tellr-pointed="">'
)
FIXED_KPI = EDITED_KPI.replace("Meridian Components · FY2024 review", "FY2024 review")


def _kpi_deck(env, *, at: int = 2, others: Optional[Dict[int, Any]] = None) -> Dict[int, str]:
    """Rows 0..2 with the KPI slide at *at*; returns each position's ``slide_id``."""
    rows: Dict[int, Any] = {p: _slide_html(p) for p in (0, 1, 2)}
    rows[at] = (KPI, KPI_SCRIPTS)
    rows.update(others or {})
    _seed_deck(env, rows)
    return {row.position: row.slide_id for row in env.rows()}


def _pointing(
    slide_id: Optional[str],
    elements: Sequence[Dict[str, str]],
    *,
    number: int = 3,
    turn: str = TURN,
) -> Dict[str, Any]:
    """The turn's stage state: the stage slide snapshot and the pointed elements."""
    return {
        "stage_slide": scoped(turn, {"slide_number": number, "slide_id": slide_id}),
        "stage_elements": scoped(turn, [dict(e) for e in elements]),
    }


def _infos(env, before: int) -> List[str]:
    """The ``info`` chat rows written since *before* (the channel the user sees)."""
    return [m.get("content") for m in env.messages()[before:] if m.get("message_type") == "info"]


def _build_watching(
    env, state: dict, position: int, handler: Callable = builder_out
) -> SimpleNamespace:
    """Task 3's ``_build``, plus each model call's ``current_html`` AS HANDED (copied
    at call time), the ``info`` rows the build wrote and the carried record."""
    before = len(env.messages())
    seen: List[Optional[str]] = []

    def recording(payload):
        seen.append(payload.get("current_html"))
        return handler(payload)

    built = _build(env, state, position, handler=recording)
    built.current_html = seen
    built.notices = _infos(env, before)
    built.record = ((built.updates.get("slides") or {}).get("vals") or {}).get(position)
    return built


def _assert_marked(html: str, source: str, paths: Sequence[str], tags: Sequence[str]) -> None:
    """*html* is *source* with ``data-tellr-pointed=""`` on exactly *paths*."""
    assert POINTED in html, "current_html carries no mark"
    assert _marked(html) == [(p, t, "") for p, t in zip(paths, tags)]
    assert _tree(html) == _tree(source, mark=list(paths))


def _set_row(env, position: int, html: str, scripts: str, slide_id: str) -> None:
    """A real, judged row at *position* with *slide_id*, replacing what is there."""
    db = env.factory()
    try:
        owner = db.query(UserSession).filter(UserSession.session_id == env.session_id).one()
        row = (
            db.query(SessionSlide)
            .filter(SessionSlide.session_id == owner.id, SessionSlide.position == position)
            .first()
        )
        record = json.dumps(
            {compute_slide_hash(html): {"score": 90, "rating": "good", "explanation": "judged"}}
        )
        if row is None:
            db.add(
                SessionSlide(
                    session_id=owner.id,
                    position=position,
                    id=str(uuid.uuid4()),
                    slide_id=slide_id,
                    html=html,
                    scripts=scripts,
                    verification_record=record,
                )
            )
        else:
            row.html, row.scripts, row.slide_id = html, scripts, slide_id
            row.verification_record = record
        db.commit()
    finally:
        db.close()


# ===========================================================================
# 1. A pointed edit marks exactly what was pointed at (C17 for real; U2, U7)
# ===========================================================================


def test_a_pointed_edit_on_the_stage_slide_marks_the_title_and_nothing_else(graph_env):
    """The brief's builder case, end to end: a real ``intent="edit"`` turn through
    ``architect_node`` with an instructed update of the stage slide (slide 3) and the
    title pointed at, then the real ``build_branch_payload`` and ``builder_node``.

    The branch payload carries the two metadata keys; the builder MODEL is handed
    today's keys plus the three edit keys and nothing else; its ``current_html`` is
    the stored slide with exactly one ``data-tellr-pointed`` on the title; and no
    notice is written.

    Sabotage: never mark (no mark), mark by text or the wrong index (a different
    element), copy the metadata keys into the model payload (key set), or write the
    stale notice on a fresh pointer -> red."""
    sids = _kpi_deck(graph_env)
    t = _turn(
        graph_env,
        _ops_out([_update(2, INSTRUCTION)], message="Retitling slide 3."),
        **_pointing(sids[2], [TITLE]),
    )
    assert t.updates["architect_intent"] == "edit"
    assert t.updates["error_state"] is None
    assert t.updates["target_positions"] == [2]

    built = _build_watching(graph_env, t.merged, 2)

    assert built.branch["edit_instruction"] == INSTRUCTION
    assert built.branch["stage_elements"] == [TITLE]
    assert built.branch["stage_slide_id"] == sids[2]
    assert len(built.calls) == 1
    model = built.calls[0]
    assert set(model) == BUILDER_MODEL_KEYS | EDIT_KEYS, sorted(
        set(model) ^ (BUILDER_MODEL_KEYS | EDIT_KEYS)
    )
    current = model["current_html"]
    assert current.count(POINTED) == 1, "exactly one mark"
    _assert_marked(current, KPI, ["0.1"], ["h2"])
    assert model["current_scripts"] == KPI_SCRIPTS
    assert model["edit_instruction"] == INSTRUCTION
    assert built.notices == []
    assert built.record is not None, "the edit built, it did not placehold"


def test_several_pointed_elements_are_all_marked(graph_env):
    """Two pointers (the title and the Free cash flow value) mark exactly those two."""
    sids = _kpi_deck(graph_env)
    t = _turn(
        graph_env, _ops_out([_update(2, INSTRUCTION)]), **_pointing(sids[2], [CARD_VALUE, TITLE])
    )

    built = _build_watching(graph_env, t.merged, 2)

    assert built.branch["stage_elements"] == [CARD_VALUE, TITLE]
    _assert_marked(built.calls[0]["current_html"], KPI, ["0.1", "0.2.3.1"], ["h2", "div"])
    assert built.notices == []


@pytest.mark.parametrize(
    "other_html", [KPI_LOOKALIKE, PLAIN], ids=["path-resolves-there", "path-is-stale-there"]
)
def test_pointers_about_another_slide_mark_nothing_and_say_nothing(graph_env, other_html):
    """U2: the edit updates slide 2 and the stage slide 3, and the pointers are about
    slide 3.  Slide 2's row has another ``slide_id``: its model is handed its own HTML
    byte for byte and no notice is written, whether or not the path happens to
    resolve there.  Control, same turn: slide 3 itself is marked.

    Sabotage: skip the ``slide_id`` check -> slide 2 is marked (path-resolves-there)
    or gets a stale notice (path-is-stale-there)."""
    sids = _kpi_deck(graph_env, others={1: (other_html, "console.log('1');")})
    t = _turn(
        graph_env,
        _ops_out([_update(1, OTHER_INSTRUCTION), _update(2, INSTRUCTION)]),
        **_pointing(sids[2], [TITLE]),
    )
    assert t.updates["target_positions"] == [1, 2]

    other = _build_watching(graph_env, t.merged, 1)
    assert other.branch["stage_slide_id"] == sids[2], "the payload carries the pointers"
    assert other.calls[0]["current_html"].encode("utf-8") == other_html.encode("utf-8")
    _assert_edit_mode(
        other.calls[0], html=other_html, scripts="console.log('1');", instruction=OTHER_INSTRUCTION
    )
    assert other.notices == []

    staged = _build_watching(graph_env, t.merged, 2)
    _assert_marked(staged.calls[0]["current_html"], KPI, ["0.1"], ["h2"])
    assert staged.notices == []


# ===========================================================================
# 2. A stale pointer edits the whole slide and says so, once (U2)
# ===========================================================================


@pytest.mark.parametrize(
    "elements, stage_number, stale",
    [
        pytest.param([TITLE], 3, False, id="fresh-control"),
        pytest.param([GONE], 3, True, id="missing-path"),
        pytest.param([WRONG_TAG], 3, True, id="tag-differs"),
        pytest.param([TITLE, GONE], 3, True, id="one-stale-among-fresh"),
        pytest.param([GONE, WRONG_TAG], 3, True, id="two-stale-one-notice"),
        pytest.param([GONE], 5, True, id="numbered-by-position-not-the-snapshot"),
    ],
)
def test_a_stale_pointer_edits_the_whole_slide_and_says_so_once(
    graph_env, elements, stage_number, stale
):
    """Slide 3 (position 2) changed since the user pointed: a path is gone or names
    another tag.  The model is handed the row's HTML byte for byte, still with
    ``current_scripts`` and ``edit_instruction`` (the builder still edits), and
    exactly one ``info`` row is written for the slide in the exact copy, numbered by
    ``slide_number(position)`` (not the stage snapshot's number).  Control: a fresh
    pointer marks and writes nothing.

    Sabotage: mark what does resolve (one-stale-among-fresh), drop
    ``edit_instruction`` on a stale pointer, write one notice per pointer, or number
    the notice from the snapshot -> red."""
    sids = _kpi_deck(graph_env)
    t = _turn(
        graph_env,
        _ops_out([_update(2, INSTRUCTION)]),
        **_pointing(sids[2], elements, number=stage_number),
    )
    assert t.updates["error_state"] is None
    assert t.updates["target_positions"] == [2]

    built = _build_watching(graph_env, t.merged, 2)

    assert built.branch["stage_elements"] == list(elements)
    assert len(built.calls) == 1
    if stale:
        assert built.calls[0]["current_html"].encode("utf-8") == KPI.encode("utf-8")
        _assert_edit_mode(built.calls[0], html=KPI, scripts=KPI_SCRIPTS, instruction=INSTRUCTION)
        assert built.notices == [STALE_SLIDE_3]
    else:
        _assert_marked(built.calls[0]["current_html"], KPI, ["0.1"], ["h2"])
        assert built.notices == []
    assert built.record is not None, "the slide is still edited"


@pytest.mark.parametrize("stale", [False, True], ids=["fresh", "stale"])
def test_the_parse_retry_and_the_safety_regenerate_see_the_same_current_html(graph_env, stale):
    """U2/S1: the first answer does not parse, the retry's is unsafe and the gate's
    corrective regenerate is clean.  All three model calls are handed the same
    ``current_html``, copied at call time: the marked slide (fresh) or the row's HTML
    byte for byte (stale).  A stale pointer is reported once for the slide, not once
    per call.

    Sabotage: mark or check inside ``_attempt``, or rebuild the payload for the
    regenerate -> calls differ or notices repeat."""
    sids = _kpi_deck(graph_env)
    t = _turn(
        graph_env,
        _ops_out([_update(2, INSTRUCTION)]),
        **_pointing(sids[2], [GONE if stale else TITLE]),
    )
    count = {"n": 0}

    def flaky(payload):
        count["n"] += 1
        if count["n"] == 1:
            raise OutputParserException("malformed tool call")
        if payload.get("corrective_instruction") is None:
            return BuilderOutput(position=payload["position"], html=UNSAFE_HTML, scripts="")
        return BuilderOutput(position=payload["position"], html=CLEAN_HTML, scripts="")

    built = _build_watching(graph_env, t.merged, 2, handler=flaky)

    assert len(built.calls) == 3, "first call, parse retry, safety regenerate"
    assert built.calls[2]["corrective_instruction"]
    assert set(built.calls[2]) == BUILDER_RETRY_MODEL_KEYS | EDIT_KEYS
    assert len(set(built.current_html)) == 1, "every call is handed the same current_html"
    if stale:
        assert built.current_html[0].encode("utf-8") == KPI.encode("utf-8")
        assert built.notices == [STALE_SLIDE_3]
    else:
        _assert_marked(built.current_html[0], KPI, ["0.1"], ["h2"])
        assert built.notices == []
    assert built.record["html"] == CLEAN_HTML


# ===========================================================================
# 3. No stored slide to edit: nothing is marked, nothing is said (U2)
# ===========================================================================


@pytest.mark.parametrize("row", ["placeholder", "missing"])
def test_pointers_on_a_slide_with_no_stored_html_mark_nothing_and_say_nothing(graph_env, row):
    """The stage slide's row is a failed build's placeholder, or the deck has no rows
    yet.  The pointers (one of them stale against any slide) mean nothing there: the
    builder builds from the plan exactly as today (no edit keys) and writes no
    notice.  Control, same turn: once a real row with the stage's ``slide_id`` is at
    the position, the very same build edits it and reports the stale pointer.

    Sabotage: run the stale check or the marking before the row is found to be a
    real slide -> a notice on a plan build."""
    if row == "placeholder":
        _seed_deck(graph_env, {0: _slide_html(0), 1: _slide_html(1), 2: PLACEHOLDER})
        sid = {r.position: r.slide_id for r in graph_env.rows()}[2]
    else:
        _persist(graph_env, make_spec((0, 1, 2)))
        sid = "sid-stage-not-yet-built"
    t = _turn(graph_env, _ops_out([_update(2, INSTRUCTION)]), **_pointing(sid, [TITLE, GONE]))
    assert t.updates["target_positions"] == [2]

    built = _build_watching(graph_env, t.merged, 2)
    assert built.branch["stage_slide_id"] == sid
    assert len(built.calls) == 1
    _assert_plan_mode(built.calls[0])
    assert built.notices == []

    _set_row(graph_env, 2, KPI, KPI_SCRIPTS, sid)
    control = _build_watching(graph_env, t.merged, 2)
    _assert_edit_mode(control.calls[0], html=KPI, scripts=KPI_SCRIPTS, instruction=INSTRUCTION)
    assert control.notices == [STALE_SLIDE_3], "control: the same pointers on a real row"


# ===========================================================================
# 4. The branch payload: when the two metadata keys ride it (C17, U7)
# ===========================================================================


def test_only_an_instructed_position_carries_the_pointers(graph_env):
    """Positions the turn gave no instruction (one an update without one, one not a
    target) carry neither key.  Control: the instructed position carries both, with
    exactly the turn's elements and the stage slide's id."""
    sids = _kpi_deck(graph_env)
    t = _turn(
        graph_env,
        _ops_out([_update(1, None), _update(2, INSTRUCTION)]),
        **_pointing(sids[2], [TITLE, CARD_VALUE]),
    )
    assert t.updates["target_positions"] == [1, 2]

    instructed = build_branch_payload(t.merged, 2)
    assert instructed["stage_elements"] == [TITLE, CARD_VALUE]
    assert instructed["stage_slide_id"] == sids[2]
    for position in (0, 1):
        payload = build_branch_payload(t.merged, position)
        assert "edit_instruction" not in payload, position
        for key in STAGE_KEYS:
            assert key not in payload, (position, key)


def _elements_absent(sid: str) -> Dict[str, Any]:
    return {"stage_slide": scoped(TURN, {"slide_number": 3, "slide_id": sid})}


@pytest.mark.parametrize(
    "stage_state",
    [
        pytest.param(_elements_absent, id="no-elements-key"),
        pytest.param(
            lambda sid: {**_elements_absent(sid), "stage_elements": scoped(TURN, None)},
            id="elements-none",
        ),
        pytest.param(
            lambda sid: {**_elements_absent(sid), "stage_elements": scoped(TURN, [])},
            id="elements-empty",
        ),
        pytest.param(
            lambda sid: {
                **_elements_absent(sid),
                "stage_elements": scoped("turn-0", [dict(TITLE)]),
            },
            id="an-earlier-turns-elements",
        ),
        pytest.param(
            lambda sid: {**_elements_absent(sid), "stage_elements": [dict(TITLE)]},
            id="raw-unscoped-elements",
        ),
        pytest.param(
            lambda sid: {
                "stage_slide": scoped(TURN, {"slide_number": 3}),
                "stage_elements": scoped(TURN, [dict(TITLE)]),
            },
            id="number-only-stage",
        ),
        pytest.param(lambda sid: _pointing(None, [TITLE]), id="null-slide-id"),
        pytest.param(
            lambda sid: {
                "stage_slide": scoped(TURN, None),
                "stage_elements": scoped(TURN, [dict(TITLE)]),
            },
            id="no-stage",
        ),
        pytest.param(
            lambda sid: {"stage_elements": scoped(TURN, [dict(TITLE)])}, id="no-stage-key"
        ),
    ],
)
def test_no_elements_or_no_stage_id_means_neither_key_and_nothing_marked(graph_env, stage_state):
    """An instructed position gets neither key when this turn has no elements, or the
    stage carries no ``slide_id`` (a stage-less turn, a number-only snapshot), and
    ``build_branch_payload`` does not raise (C17: the id is read with ``.get``).  The
    builder then edits the row unmarked and writes nothing.

    Control, in the same test: the same turn's state with the elements and the stage
    id carries both keys.

    Sabotage: ``scoped_vals(state, "stage_slide")["slide_id"]`` -> KeyError/TypeError;
    a raw ``state["stage_elements"]`` read -> an earlier or unscoped turn's elements
    ride."""
    sids = _kpi_deck(graph_env)
    t = _turn(graph_env, _ops_out([_update(2, INSTRUCTION)]), **stage_state(sids[2]))
    assert t.updates["target_positions"] == [2]

    control = build_branch_payload({**t.merged, **_pointing(sids[2], [TITLE])}, 2)
    assert control["stage_elements"] == [TITLE]
    assert control["stage_slide_id"] == sids[2]

    payload = build_branch_payload(t.merged, 2)
    assert payload["edit_instruction"] == INSTRUCTION
    for key in STAGE_KEYS:
        assert key not in payload, key

    built = _build_watching(graph_env, t.merged, 2)
    assert built.calls[0]["current_html"].encode("utf-8") == KPI.encode("utf-8")
    assert built.notices == []


# ===========================================================================
# 5. No mark is ever stored (C18, U4)
# ===========================================================================

#: The model's answer with a mark left on, in three of the attribute's forms.
MARK_FORMS = ["data-tellr-pointed", 'data-tellr-pointed=""', 'DATA-TELLR-POINTED="x"']
ANSWER_TEMPLATE = (
    '<div class="slide"><h2 class="dk-title" {mark}>Profitable growth</h2>'
    '<p class="dk-source">Source: Illustrative</p></div>'
)
STORED = (
    '<div class="slide"><h2 class="dk-title">Profitable growth</h2>'
    '<p class="dk-source">Source: Illustrative</p></div>'
)
#: Scripts that happen to hold the attribute's text: never stripped (U4).
MARKED_SCRIPTS = "document.title = '<h2 data-tellr-pointed=\"\">';"


def _edit_turn(env, mode: str):
    """A pointed edit of slide 3, or a plan build of it (an update with no instruction)."""
    sids = _kpi_deck(env)
    if mode == "pointed-edit":
        return _turn(env, _ops_out([_update(2, INSTRUCTION)]), **_pointing(sids[2], [TITLE]))
    return _turn(env, _ops_out([_update(2, None)]))


@pytest.mark.parametrize("mode", ["pointed-edit", "plan-build"])
@pytest.mark.parametrize("mark", MARK_FORMS, ids=["bare", "empty", "valued-uppercase"])
def test_a_mark_in_the_builders_answer_is_never_stored(graph_env, mode, mark):
    """The builder's first answer keeps a mark on the title.  The carried record (what
    the reviewer then writes) holds the answer without it, every other byte as
    answered, in edit mode and in a plan build alike; the answer's scripts are
    untouched.

    Sabotage: strip only in edit mode, only one value form, or the scripts too ->
    red."""
    t = _edit_turn(graph_env, mode)
    answer = ANSWER_TEMPLATE.format(mark=mark)

    built = _build_watching(
        graph_env,
        t.merged,
        2,
        handler=lambda p: builder_out(p, html=answer, scripts=MARKED_SCRIPTS),
    )

    assert built.record["html"] == STORED
    assert built.record["scripts"] == MARKED_SCRIPTS
    if mode == "pointed-edit":
        _assert_marked(built.calls[0]["current_html"], KPI, ["0.1"], ["h2"])
    else:
        _assert_plan_mode(built.calls[0])


@pytest.mark.parametrize("mode", ["pointed-edit", "plan-build"])
def test_a_mark_in_the_regenerated_answer_is_never_stored(graph_env, mode):
    """C18: the first answer is unsafe (no mark), so the gate's corrective regenerate
    answers, with a mark.  The record holds the regenerated answer without it.

    Sabotage: strip ``out.html`` only, not ``_regenerate()``'s answer -> red."""
    t = _edit_turn(graph_env, mode)

    def unsafe_then_marked(payload):
        if payload.get("corrective_instruction") is None:
            return BuilderOutput(position=payload["position"], html=UNSAFE_HTML, scripts="")
        return BuilderOutput(
            position=payload["position"],
            html=ANSWER_TEMPLATE.format(mark='data-tellr-pointed=""'),
            scripts="",
        )

    built = _build_watching(graph_env, t.merged, 2, handler=unsafe_then_marked)

    assert len(built.calls) == 2, "the gate's one corrective regenerate must run"
    assert built.record["html"] == STORED


# ===========================================================================
# 6. Handles and the slide's own images survive marking (U6)
# ===========================================================================


def test_the_marked_current_html_keeps_every_stored_handle(graph_env):
    """The stored ``{{image:…}}``, ``{{ds-asset:…}}`` and ``{{slide:number}}`` /
    ``{{slide:count}}`` handles reach the model verbatim in the MARKED
    ``current_html``, the image itself pointed at."""
    _seed_deck(graph_env, {0: _slide_html(0), 1: _slide_html(1), 2: (HANDLES_HTML, "")})
    sid = {r.position: r.slide_id for r in graph_env.rows()}[2]
    img = {"path": "0.1", "tag": "img", "label": "Image", "text": ""}
    title = {"path": "0.0", "tag": "h1", "label": "Title", "text": "Revenue"}
    t = _turn(graph_env, _ops_out([_update(2, INSTRUCTION)]), **_pointing(sid, [title, img]))

    built = _build_watching(graph_env, t.merged, 2)

    current = built.calls[0]["current_html"]
    _assert_marked(current, HANDLES_HTML, ["0.0", "0.1"], ["h1", "img"])
    for handle in HANDLES:
        assert current.count(handle) == 1, handle
    assert built.notices == []


@pytest.mark.parametrize("tool", ["gateway", "generated"])
@pytest.mark.parametrize("stray", [False, True], ids=["alone", "beside-a-stray"])
def test_a_pointed_edit_on_a_tool_turn_keeps_the_slides_own_images(graph_env, tool, stray):
    """U6/S7 under marking: slide 2's title and its backdrop box are pointed at on a
    tool-image turn.  The model is handed the marked slide with its own photo and
    backdrop handles intact; the slide keeps both, and no "not placed" notice is
    written for them.  Control: beside a stray image (on neither list) exactly one
    notice is written and only the stray goes.

    Sabotage: reconcile against the payload's list alone, or against the row's HTML
    re-read after marking dropped a handle -> the photo and backdrop go, with a
    notice."""
    _imaged_deck(graph_env)
    sid = {r.position: r.slide_id for r in graph_env.rows()}[1]
    title = {"path": "0.0", "tag": "h1", "label": "Title", "text": "Quarterly revenue"}
    hero = {"path": "0.2", "tag": "div", "label": "Box", "text": "Backdrop"}
    t = _turn(
        graph_env,
        _ops_out([_update(1, INSTRUCTION)], message="Retitling slide 2."),
        **_pointing(sid, [title, hero], number=2),
    )
    assert t.updates["target_positions"] == [1]

    built = _build_watching(
        graph_env,
        _tool_turn(t.merged, tool),
        1,
        handler=lambda p: builder_out(p, html=WITH_STRAY_HTML if stray else EDITED_HTML),
    )

    current = built.calls[0]["current_html"]
    _assert_marked(current, IMAGED_HTML, ["0.0", "0.2"], ["h1", "div"])
    assert current.count("{{image:" + ROW_IMAGE + "}}") == 1
    assert current.count("{{image:" + ROW_BACKDROP + "}}") == 1
    assert built.branch["gateway_known_images"] == [TOOL_IMAGE]
    html = built.record["html"]
    assert ROW_IMG in html, "the slide's own photo was stripped"
    assert ROW_BACKDROP_DECL in html, "the slide's own backdrop was stripped"
    assert TOOL_IMG in html
    if stray:
        assert STRAY_IMAGE not in html
        assert built.notices == [NOT_PLACED[tool]]
    else:
        assert html == EDITED_HTML
        assert built.notices == []


# ===========================================================================
# 7. Through the whole slide pipeline: no model sees the metadata (U7), no mark
#    passes the builder (C18), and the checker's fix is reported (U1)
# ===========================================================================


def _only_call(env, role: str) -> Dict[str, Any]:
    calls = env.skills.calls_for(role)
    assert len(calls) == 1, f"expected one {role} call, got {len(calls)}"
    return calls[0]["payload"]


def test_the_pointers_reach_no_model_and_the_checker_fix_is_reported(graph_env):
    """A pointed edit of slide 2 runs the real ``slide_pipeline_node``: the builder
    answers with the mark still on, the build reviewer opens an overflow fix, the
    fixer shortens the footer and the fix reviewer clears it.

    * U7: none of the four model payloads carries ``stage_elements``,
      ``stage_slide_id`` or the stage slide's id; each is exactly its role's key set.
    * C18: only the builder was handed a mark; the reviewer, fixer and fix reviewer
      see the answer without it, and the shipped row holds none.
    * U1: the fix won on an instructed slide, so exactly one ``info`` row reads
      ``While making your change to slide 2, I also fixed this: Shortened the footer
      so it fits``."""
    sids = _kpi_deck(graph_env, at=1)
    t = _turn(
        graph_env,
        _ops_out([_update(1, INSTRUCTION)], message="Retitling slide 2."),
        **_pointing(sids[1], [TITLE], number=2),
    )
    assert t.updates["target_positions"] == [1]
    graph_env.skills.set("builder", lambda p: builder_out(p, html=MARKED_ANSWER))
    graph_env.skills.set(
        "build_reviewer",
        lambda p: review_out(p["position"], [finding("overflow", slide_index=p["position"])]),
    )
    graph_env.skills.set(
        "fixer",
        lambda p: FixerOutput(
            position=p["position"], html=FIXED_KPI, scripts="", changed=True, change_summary=SUMMARY
        ),
    )
    graph_env.skills.set("fix_reviewer", lambda p: review_out(p["position"]))
    branch = build_branch_payload(t.merged, 1)
    assert branch["stage_slide_id"] == sids[1] and branch["stage_elements"] == [TITLE]
    before = len(graph_env.messages())

    slide_pipeline_node(branch)

    payloads = {
        role: _only_call(graph_env, role)
        for role in ("builder", "build_reviewer", "fixer", "fix_reviewer")
    }
    for role, payload in payloads.items():
        for key in STAGE_KEYS:
            assert key not in payload, (role, key)
        assert sids[1] not in json.dumps(payload, default=str), f"the slide id reached {role}"
    assert set(payloads["builder"]) == BUILDER_MODEL_KEYS | EDIT_KEYS
    assert set(payloads["build_reviewer"]) == SLIDE_REVIEW_MODEL_KEYS
    assert set(payloads["fixer"]) == FIXER_MODEL_KEYS | {"resolved_data"}
    assert set(payloads["fix_reviewer"]) == FIXER_MODEL_KEYS | {
        "change_summary",
        "original_html",
        "original_scripts",
    }

    _assert_marked(payloads["builder"]["current_html"], KPI, ["0.1"], ["h2"])
    assert payloads["build_reviewer"]["html"] == EDITED_KPI
    assert payloads["fixer"]["html"] == EDITED_KPI
    assert payloads["fix_reviewer"]["original_html"] == EDITED_KPI
    for role in ("build_reviewer", "fixer", "fix_reviewer"):
        assert POINTED not in json.dumps(payloads[role]).lower(), f"a mark reached {role}"

    row = {r.position: r for r in graph_env.rows()}[1]
    assert row.html == FIXED_KPI
    assert _infos(graph_env, before) == [CHECKER_FIX_SLIDE_2]


# ===========================================================================
# 8. The checker-fix notice: which fixes are reported (U1)
# ===========================================================================

ORIGINAL = (
    '<div class="slide"><h2>Title</h2>'
    '<div class="dk-footer">A footer far too long to fit</div></div>'
)
FIXED = '<div class="slide"><h2>Title</h2><div class="dk-footer">A short footer</div></div>'
_ABSENT = object()


def _fix_round(
    env,
    *,
    position: int = 1,
    instruction: Any = INSTRUCTION,
    summary: Any = SUMMARY,
    changed: bool = True,
) -> dict:
    """The fix reviewer's state for one fix of *position*: the builder's record
    (``fix_map[position]["payload"]``) with *instruction* as its ``edit_instruction``
    (``_ABSENT``: no key, a rebuild), and the fixer's candidate with *summary*."""
    record: Dict[str, Any] = {"slide_spec": make_spec((position,)).slide_at(position).model_dump()}
    if instruction is not _ABSENT:
        record["edit_instruction"] = instruction
    opened = finding("overflow", slide_index=position).model_dump()
    entry = {
        "original_html": ORIGINAL,
        "original_scripts": "",
        "finding": opened,
        "findings": [opened],
        "payload": record,
        "in_flight": True,
    }
    candidate: Dict[str, Any] = {"html": FIXED, "scripts": "", "changed": changed}
    if summary is not _ABSENT:
        candidate["change_summary"] = summary
    return env.state(
        turn_id=TURN,
        fix_target=position,
        fix_map=scoped(TURN, {position: entry}),
        fixed=scoped(TURN, {position: candidate}),
    )


def _clean(payload):
    return review_out(payload["position"])


def _still_failing(payload):
    return review_out(payload["position"], [finding("overflow", slide_index=payload["position"])])


def _review_raises(payload):
    raise RuntimeError("reviewer exploded")


def _review_fix(env, state: dict, reviewer: Callable):
    env.skills.set("fix_reviewer", reviewer)
    before = len(env.messages())
    updates = fix_reviewer_node(state)
    return updates, _infos(env, before)


def _fix_deck(env) -> None:
    _seed_deck(env, {p: _slide_html(p) for p in (0, 1, 2, 3)})


@pytest.mark.parametrize(
    "kwargs, expected",
    [
        pytest.param({}, CHECKER_FIX_SLIDE_2, id="an-operations-instruction"),
        pytest.param(
            {"instruction": REVIEW_INSTRUCTION}, CHECKER_FIX_SLIDE_2, id="a-deck-review-instruction"
        ),
        pytest.param(
            {"summary": "  Shortened the footer so it fits \n"},
            CHECKER_FIX_SLIDE_2,
            id="the-summary-is-stripped",
        ),
        pytest.param(
            {"changed": False}, CHECKER_FIX_SLIDE_2, id="the-changed-flag-is-not-consulted"
        ),
        pytest.param(
            {"position": 3},
            "While making your change to slide 4, I also fixed this: "
            "Shortened the footer so it fits",
            id="numbered-by-position",
        ),
    ],
)
def test_a_winning_fix_on_an_instructed_slide_is_reported_once(graph_env, kwargs, expected):
    """U1: the candidate wins (the re-review no longer reports the criterion), the
    builder's record carries a truthy ``edit_instruction`` (an operation's, or the
    deck-level review's) and the fixer's summary is not blank: the fix ships and
    exactly one ``info`` row says so, with the stripped summary and
    ``slide_number(position)``."""
    _fix_deck(graph_env)
    position = kwargs.get("position", 1)

    updates, infos = _review_fix(graph_env, _fix_round(graph_env, **kwargs), _clean)

    assert {r.position: r.html for r in graph_env.rows()}[position] == FIXED, "the candidate won"
    assert updates["landed_positions"] == scoped(TURN, {position})
    assert infos == [expected]


@pytest.mark.parametrize(
    "kwargs, reviewer",
    [
        pytest.param({"instruction": _ABSENT}, _clean, id="a-rebuild-slide"),
        pytest.param({"instruction": ""}, _clean, id="an-empty-instruction"),
        pytest.param({"instruction": None}, _clean, id="a-null-instruction"),
        pytest.param({"summary": ""}, _clean, id="a-blank-summary"),
        pytest.param({"summary": " \n\t "}, _clean, id="a-whitespace-summary"),
        pytest.param({"summary": _ABSENT}, _clean, id="no-summary"),
        pytest.param({}, _still_failing, id="the-candidate-loses"),
        pytest.param({}, _review_raises, id="the-re-review-fails"),
    ],
)
def test_no_checker_fix_notice_unless_the_fix_won_on_an_instructed_slide(
    graph_env, kwargs, reviewer
):
    """U1: no row for the same candidate on a rebuild slide (no truthy
    ``edit_instruction``), for a blank or missing summary, or when the original ships
    (the candidate lost, or the re-review failed).  Control, in the same test: the
    winning fix on an instructed slide is reported."""
    _fix_deck(graph_env)
    _, control = _review_fix(graph_env, _fix_round(graph_env), _clean)
    assert control == [CHECKER_FIX_SLIDE_2], "control: a winning instructed fix is reported"

    _, infos = _review_fix(graph_env, _fix_round(graph_env, **kwargs), reviewer)

    assert infos == []


def test_a_fix_whose_row_cannot_be_written_is_not_reported(graph_env, monkeypatch):
    """U1: a delivery failure that placeholds the slide writes no checker-fix notice
    (the placeholder's own failure notice is still written).  Control first: the same
    fix, delivered, is reported."""
    _fix_deck(graph_env)
    _, control = _review_fix(graph_env, _fix_round(graph_env), _clean)
    assert control == [CHECKER_FIX_SLIDE_2], "control: the delivered fix is reported"
    monkeypatch.setattr(
        nodes,
        "_write_reviewed_row",
        lambda **kwargs: (_ for _ in ()).throw(RuntimeError("db exploded")),
    )

    updates, infos = _review_fix(graph_env, _fix_round(graph_env), _clean)

    assert updates["placeheld_positions"] == scoped(TURN, {1})
    assert infos, "the placeholder's failure notice is written"
    assert [m for m in infos if m.startswith("While making your change")] == []


def test_the_checker_fix_notice_is_written_after_the_row(graph_env, monkeypatch):
    """U1: the notice follows ``_write_reviewed_row``'s return, so a user never reads
    about a fix that is not in the deck."""
    _fix_deck(graph_env)
    real = nodes._write_reviewed_row
    at_write: List[List[str]] = []

    def spy(**kwargs):
        at_write.append(_infos(graph_env, 0))
        return real(**kwargs)

    monkeypatch.setattr(nodes, "_write_reviewed_row", spy)
    before = len(graph_env.messages())

    _, infos = _review_fix(graph_env, _fix_round(graph_env), _clean)

    assert len(at_write) == 1
    assert CHECKER_FIX_SLIDE_2 not in at_write[0], "written before the row"
    assert infos == [CHECKER_FIX_SLIDE_2]
    assert _infos(graph_env, before) == [CHECKER_FIX_SLIDE_2]


# ===========================================================================
# 9. Both notices are the turn's, and never the architect's history (review m11)
# ===========================================================================

#: The turn's request id, bound as ``invoke_graph`` binds it for a polled turn.
NOTICE_REQUEST_ID = "req-ask-tellr-notices"
#: Ordinary transcript rows the architect does replay (the control).
EARLIER_ASK = "Make slide 3's title shorter"
EARLIER_REPLY = "I'll shorten the title on slide 3."


def _with_history(env) -> None:
    """One earlier user row and one earlier reply, written before the turn binds its id."""
    from src.api.services.session_manager import get_session_manager

    manager = get_session_manager()
    manager.add_message(env.session_id, role="user", content=EARLIER_ASK, message_type="user_input")
    manager.add_message(
        env.session_id, role="assistant", content=EARLIER_REPLY, message_type="llm_response"
    )


def _under_request(env, run: Callable[[], Any]) -> Any:
    """Runs *run* with the turn's request id bound (its ``chat_requests`` row seeded)."""
    from src.services.graph.event_emitter import set_chat_request_id

    env.seed_running_request(NOTICE_REQUEST_ID)
    set_chat_request_id(NOTICE_REQUEST_ID)
    try:
        return run()
    finally:
        set_chat_request_id(None)


def _assert_the_turns_and_not_the_architects(env, notice: str) -> None:
    """*notice* is one ``info`` row of the turn's request (what the poll reads, and what a
    rollback deletes), and ``nodes._conversation`` (the architect's history) leaves it out
    while it keeps the ordinary rows around it."""
    from src.api.services.session_manager import get_session_manager

    polled = get_session_manager().get_messages_for_request(NOTICE_REQUEST_ID)
    rows = [m for m in polled if m["content"] == notice]
    assert len(rows) == 1, [m["content"] for m in polled]
    assert rows[0]["message_type"] == "info"

    history = [turn["content"] for turn in nodes._conversation(env.session_id)]
    assert EARLIER_ASK in history and EARLIER_REPLY in history, "control: the history replays"
    assert notice not in history
    assert not any(notice in content for content in history)


def test_the_stale_pointer_notice_is_the_turns_and_stays_out_of_the_architects_history(
    graph_env,
):
    """m11: the stale-pointer notice carries the turn's request id, so the poll delivers it
    and a stopped or failed turn's rollback deletes it, and the architect's next turn never
    reads it back as its own prose.

    Sabotage: ``_surface_notice`` stamps ``request_id=None``, or ``_AI_TYPES`` gains
    ``"info"`` -> red."""
    sids = _kpi_deck(graph_env)
    _with_history(graph_env)
    t = _turn(
        graph_env,
        _ops_out([_update(2, INSTRUCTION)]),
        **_pointing(sids[2], [GONE]),
    )

    built = _under_request(graph_env, lambda: _build_watching(graph_env, t.merged, 2))

    assert built.notices == [STALE_SLIDE_3]
    _assert_the_turns_and_not_the_architects(graph_env, STALE_SLIDE_3)


def test_the_checker_fix_notice_is_the_turns_and_stays_out_of_the_architects_history(
    graph_env,
):
    """m11: the same for the checker-fix notice of a winning fix on an instructed slide.

    Sabotage: as above."""
    _fix_deck(graph_env)
    _with_history(graph_env)

    _, infos = _under_request(
        graph_env, lambda: _review_fix(graph_env, _fix_round(graph_env), _clean)
    )

    assert infos == [CHECKER_FIX_SLIDE_2]
    _assert_the_turns_and_not_the_architects(graph_env, CHECKER_FIX_SLIDE_2)
