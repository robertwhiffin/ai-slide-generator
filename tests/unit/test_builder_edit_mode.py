# ruff: noqa: F811 — the conftest_graph fixtures are imported, then requested by name.
"""The builder edits the slide as it stands (Ask Tellr, plan Task 3; spec §2 goal 5,
§3 non-goals, §6; PLAN-CORRECTIONS C10-C15, R6-R9; supervisor rulings S1-S5, S7).

An Agent-mode AI ``update`` of an existing slide that carries an ``instruction`` no
longer rebuilds the slide from its plan entry: the builder starts from the slide's
STORED HTML.  The contract this file pins:

* The architect writes the turn-scoped ``edit_instructions`` state key,
  ``{position: instruction}`` with ``int`` keys in the numbering of the turn's
  targets (the persisted position on an identity layout, the new index otherwise),
  and ``build_branch_payload`` copies a position's instruction as
  ``edit_instruction``.  A position without one has no such key.
* ``builder_node`` in edit mode reads ``SlideWriter().get_slide(session_id,
  position)`` when its build runs.  A real row puts ``current_html`` (the row's
  HTML, byte for byte), ``current_scripts`` (``row["scripts"] or ""``) and
  ``edit_instruction`` into the MODEL payload, all three or none (S1); a missing
  or placeholder row builds from the plan exactly as today.  A failed read
  placeholds the position like any builder failure and never falls back to the
  plan (C13/R9).  The slide's HTML never enters the branch payload or the carried
  ``slides[position]`` record; the record does carry ``edit_instruction`` (S2).
* The deck-level re-review (on ``edit`` turns only, R6) gives each failing slide
  ``"Revise this slide so it no longer fails review: " + "; ".join(messages)``,
  except placeheld (R7) and uncovered positions and the edit's own targets, which
  keep exactly what their operation gave them (S3).
* A design-contract change or a ``deck_changes.deck_style`` change rebuilds from the
  plan: ``edit_instructions`` is ``{}``, deck-level instructions included (C12, S4).
* On a turn whose branch payload carries ``gateway_known_images`` (a Gateway or a
  ``generate_image`` turn), an edit may keep the images its stored slide already
  holds: in edit mode the builder reconciles against that list plus the row's own
  references (S7).  The branch payload's list is not widened, a plan-mode build
  still removes a row-only image, and an image neither holds is still removed.

How this file asserts (the repo's "gaming the test must equal solving it" rule):
the REAL ``architect_node`` runs over real SQLite rows (``graph_env``), then the real
``build_branch_payload`` and ``builder_node``, with only the models stubbed at the
runtime.  The assertions are on what the builder MODEL is handed (the payload the
stubbed runtime records for ``"builder"``, compared as an EXACT key set against the
literal ``BUILDER_MODEL_KEYS``) and on the graph's state, never on a helper's
internals.  Every "absent" assertion has a control beside it that flips the one
difference and shows the keys PRESENT, usually as the other half of a parametrize.
"""

from __future__ import annotations

import json
import uuid
from types import SimpleNamespace
from typing import Any, Callable, Dict, Mapping, Optional, Sequence, Tuple

import pytest

from src.api.services.slide_repository import (
    SlideWriter,
    is_placeholder_record,
    placeholder_slide,
)
from src.database.models.session import SessionSlide, SessionSlideDeck, UserSession
from src.domain.deck_spec import DeckSpec, DeckStyle, DeckStyleComponent
from src.domain.skill_io import BuilderOutput
from src.domain.slide_operations import DeckChanges, SlideOperation
from src.services.graph import nodes
from src.services.graph.nodes import build_branch_payload, builder_node
from src.services.graph.state import _EMPTY_FOR, scoped, scoped_vals
from src.utils.slide_hash import compute_slide_hash
from tests.fixtures.model_payload_keys import (
    BUILDER_MODEL_KEYS,
    BUILDER_RETRY_MODEL_KEYS,
)
from tests.unit.conftest_graph import (  # noqa: F401 — graph_env is a fixture
    architect_build,
    builder_out,
    finding,
    graph_env,
    make_spec,
    review_out,
)
from tests.unit.test_architect_edit_operations import (
    NEW_AUDIENCE,
    RESTYLED,
    _content,
    _move,
    _ops_out,
    _seeded,
    _turn,
)
from tests.unit.test_architect_insert_slide import (
    TURN,
    _edit_out,
    _persist,
    _revised,
    _rows,
)

# ---------------------------------------------------------------------------
# The exact values (task brief, verbatim)
# ---------------------------------------------------------------------------

#: The committed slide the brief's first test edits.
OLD_HTML = '<div class="slide"><h1>Old</h1></div>'
OLD_SCRIPTS = "console.log('old slide');"

#: The deck-level re-review's failing message, and the instruction it becomes.
FAILING_MESSAGE = "Title does not match the new audience"
REVIEW_INSTRUCTION = (
    "Revise this slide so it no longer fails review: Title does not match the new audience"
)
REVIEW_PREFIX = "Revise this slide so it no longer fails review: "

#: What an update's ``instruction`` says (any non-blank text; stripped by Task 1).
INSTRUCTION = "Change the title to say New"
OTHER_INSTRUCTION = "Make the second bullet shorter"

#: The three model keys of edit mode, which travel together (S1).
EDIT_KEYS = frozenset({"current_html", "current_scripts", "edit_instruction"})

#: An emitted slide the real safety gate rejects (an external image), as in
#: test_graph_nodes.py, so the gate's one corrective regenerate runs.
UNSAFE_HTML = "<div class='slide'><img src='https://evil.example/x.png'></div>"
CLEAN_HTML = "<div class='slide'>clean</div>"

#: A clean deck style (the sanitiser keeps it whole), as in test_deck_style_edits.
STYLE = DeckStyle(
    css=".dk-note{border-left:4px solid #0a7;padding:8px}",
    components=[
        DeckStyleComponent(
            name="side note",
            class_names=["dk-note"],
            use="an aside beside the main point",
            example_html="<p class='dk-note'>An aside.</p>",
        )
    ],
)

#: Marks a seeded position as a failed build's placeholder row.
PLACEHOLDER = object()

#: The re-review fails position 1, and only it, with the brief's message.
FAILS_ONE = {1: [("brief_not_delivered", FAILING_MESSAGE)]}


# ---------------------------------------------------------------------------
# Decks, operations and answers
# ---------------------------------------------------------------------------


def _seed_deck(
    env, rows: Mapping[int, Any], spec: Optional[DeckSpec] = None
) -> DeckSpec:
    """Committed rows at *rows*' positions, and the persisted spec; returns the spec.

    Each value is an HTML string (its scripts are ``console.log('<position>')``),
    an ``(html, scripts)`` pair (``scripts`` may be ``None``), or ``PLACEHOLDER``
    for a failed build's placeholder (``placeholder_slide``, exactly what
    ``commit_placeholder`` writes).  A real row carries a judged verdict under its
    own content hash, so it is not a placeholder by ``_holds_placeholder``.
    """
    db = env.factory()
    try:
        owner = (
            db.query(UserSession).filter(UserSession.session_id == env.session_id).one()
        )
        if (
            db.query(SessionSlideDeck)
            .filter(SessionSlideDeck.session_id == owner.id)
            .first()
            is None
        ):
            db.add(
                SessionSlideDeck(
                    session_id=owner.id,
                    html_content="",
                    scripts_content=None,
                    slide_count=len(rows),
                    version=1,
                )
            )
        for position, entry in sorted(rows.items()):
            if entry is PLACEHOLDER:
                html, record = placeholder_slide("RuntimeError")
                scripts: Optional[str] = ""
            else:
                html, scripts = (
                    entry if isinstance(entry, tuple) else (entry, f"console.log('{position}');")
                )
                record = {
                    compute_slide_hash(html): {
                        "score": 90,
                        "rating": "good",
                        "explanation": f"judged {position}",
                    }
                }
            db.add(
                SessionSlide(
                    session_id=owner.id,
                    position=position,
                    id=str(uuid.uuid4()),
                    slide_id=f"sid-{position}-{uuid.uuid4().hex[:8]}",
                    html=html,
                    scripts=scripts,
                    verification_record=json.dumps(record),
                )
            )
        db.commit()
    finally:
        db.close()
    spec = spec if spec is not None else make_spec(tuple(sorted(rows)))
    _persist(env, spec)
    return spec


def _slide_html(position: int) -> str:
    return f'<div class="slide"><h1>Slide at {position}</h1><p>its own words</p></div>'


def _update(position: int, instruction: Optional[str] = None) -> SlideOperation:
    """An ``update`` of *position* with a fresh plan entry and, maybe, an instruction."""
    return SlideOperation(
        op="update",
        position=position,
        slides=[_content(f"UPDATED-{position}")],
        instruction=instruction,
    )


def _reviewer(failing: Mapping[int, Sequence[Tuple[str, str]]]) -> Callable:
    """A build reviewer returning, per position, the ``(criterion, message)`` findings."""

    def review(payload):
        position = payload["position"]
        return review_out(
            position,
            [
                finding(criterion, slide_index=position, message=message)
                for criterion, message in failing.get(position, ())
            ],
        )

    return review


def _instructions(state: dict) -> Dict[int, str]:
    """The turn's ``edit_instructions``, read the only sanctioned way (C10)."""
    return scoped_vals(state, "edit_instructions")


# ---------------------------------------------------------------------------
# Building a position, and what its model was handed
# ---------------------------------------------------------------------------


def _build(env, state: dict, position: int, handler: Callable = builder_out):
    """Run the real ``build_branch_payload`` -> ``builder_node`` for *position*.

    Returns the branch payload, the node's updates, and every payload the builder
    MODEL was handed during this build (first call first).
    """
    env.skills.set("builder", handler)
    before = len(env.skills.calls_for("builder"))
    branch = build_branch_payload(state, position)
    updates = builder_node(branch)
    return SimpleNamespace(
        branch=branch,
        updates=updates,
        calls=[call["payload"] for call in env.skills.calls_for("builder")[before:]],
    )


def _assert_edit_mode(
    model: dict,
    *,
    html: str,
    scripts: str,
    instruction: str,
    base: frozenset = BUILDER_MODEL_KEYS,
) -> None:
    """The model was handed today's keys plus exactly the three edit keys."""
    assert set(model) == base | EDIT_KEYS, sorted(set(model) ^ (base | EDIT_KEYS))
    assert model["current_html"] == html
    assert model["current_scripts"] == scripts
    assert model["edit_instruction"] == instruction


def _assert_plan_mode(model: dict, *, base: frozenset = BUILDER_MODEL_KEYS) -> None:
    """The model was handed EXACTLY today's payload: none of the three edit keys."""
    assert set(model) == base, sorted(set(model) ^ base)


# ===========================================================================
# 1. An update with an instruction starts from the stored slide
# ===========================================================================


def test_update_with_instruction_sends_current_html(graph_env):
    """Committed slide 2 holds ``<div class="slide"><h1>Old</h1></div>``; the edit
    updates position 2 with an instruction (identity layout).  The builder's model
    is handed that stored HTML as ``current_html``, the row's scripts as
    ``current_scripts`` and the instruction as ``edit_instruction``, beside its plan
    entry, which is still the update's composed one.

    Sabotage: drop the row read (no ``current_html``), read another position's row
    (``Slide at 1``), or leave the instruction out of the payload -> red."""
    _seed_deck(
        graph_env, {0: _slide_html(0), 1: _slide_html(1), 2: (OLD_HTML, OLD_SCRIPTS)}
    )

    t = _turn(graph_env, _ops_out([_update(2, INSTRUCTION)], message="Retitling slide 3."))

    assert t.updates["architect_intent"] == "edit"
    assert t.updates["error_state"] is None
    assert t.updates["target_positions"] == [2]
    assert _instructions(t.merged) == {2: INSTRUCTION}

    built = _build(graph_env, t.merged, 2)

    assert built.branch["edit_instruction"] == INSTRUCTION
    assert len(built.calls) == 1
    model = built.calls[0]
    _assert_edit_mode(model, html=OLD_HTML, scripts=OLD_SCRIPTS, instruction=INSTRUCTION)
    # The plan entry still briefs the builder: the update's own composed entry.
    assert model["slide_spec"]["content_brief"] == "brief UPDATED-2"
    assert "slides" in built.updates, "the edit built, it did not placehold"


@pytest.mark.parametrize(
    "instruction", [None, "", "   \n\t "], ids=["none", "empty", "blank"]
)
def test_update_without_instruction_has_no_current_html(graph_env, instruction):
    """Review Focus 2: an update without a non-blank instruction (a release whose
    architect prompt predates ``instruction``) rebuilds from the plan exactly as
    today: the model payload is today's key set, none of the three edit keys, the
    branch payload has no ``edit_instruction`` key at all, and the turn neither
    fails nor retries.

    Control, in the same edit: position 2's update carries an instruction and IS
    edited, so the absence at 1 is the missing instruction and nothing else.

    Sabotage: treat a blank instruction as one, or hand the model the stored slide
    on every update -> position 1 gains the keys."""
    _seed_deck(graph_env, {0: _slide_html(0), 1: _slide_html(1), 2: _slide_html(2)})

    t = _turn(
        graph_env,
        _ops_out([_update(1, instruction), _update(2, INSTRUCTION)], message="Two updates."),
    )

    assert t.updates["error_state"] is None
    assert len(graph_env.skills.calls_for("architect")) == 1, "the turn must not retry"
    assert t.updates["target_positions"] == [1, 2]
    assert _instructions(t.merged) == {2: INSTRUCTION}

    plain = _build(graph_env, t.merged, 1)
    assert "edit_instruction" not in plain.branch
    assert len(plain.calls) == 1
    _assert_plan_mode(plain.calls[0])
    assert plain.calls[0]["slide_spec"]["content_brief"] == "brief UPDATED-1"

    edited = _build(graph_env, t.merged, 2)
    _assert_edit_mode(
        edited.calls[0],
        html=_slide_html(2),
        scripts="console.log('2');",
        instruction=INSTRUCTION,
    )


# ===========================================================================
# 2. Which row: the one at the slide's post-layout position (Review Focus 1)
# ===========================================================================


def test_edit_reads_the_moved_row(graph_env):
    """Rows ``[ALPHA, BRAVO, CHARLIE, DELTA]`` at 0..3.  One edit moves DELTA to the
    start and updates BRAVO (persisted 1) with an instruction: a non-identity layout
    ``[DELTA, ALPHA, BRAVO', CHARLIE]``, so ``apply_slide_layout`` really moves the
    rows and BRAVO's row lands at index 2.  The instruction is keyed by that new
    index, and the builder at 2 is handed BRAVO's own HTML and scripts.

    Sabotage-sensitive both ways: after the layout the pre-layout position 1 holds
    ALPHA, so ``get_slide(session_id, <persisted position>)`` hands the model
    ALPHA; and the architect's pre-layout snapshot at index 2 is CHARLIE.  Keying
    the instruction by the persisted position puts it on ALPHA's position 1."""
    _prior, before = _seeded(graph_env, (0, 1, 2, 3))
    bravo = before["MK-BRAVO"]

    t = _turn(
        graph_env,
        _ops_out([_move(3, -1), _update(1, INSTRUCTION)], message="Reordering and retitling."),
    )

    assert t.updates["error_state"] is None
    assert t.updates["target_positions"] == [2]
    # The rows really moved: ALPHA is where BRAVO was, BRAVO where CHARLIE was.
    rows = _rows(graph_env)
    assert [row["slide_id"] for row in rows] == [
        before[marker]["slide_id"] for marker in ("MK-DELTA", "MK-ALPHA", "MK-BRAVO", "MK-CHARLIE")
    ]
    assert rows[1]["html"] == before["MK-ALPHA"]["html"] != bravo["html"]
    assert before["MK-CHARLIE"]["html"] != bravo["html"]

    assert _instructions(t.merged) == {2: INSTRUCTION}
    assert "edit_instruction" not in build_branch_payload(t.merged, 1)

    built = _build(graph_env, t.merged, 2)

    assert len(built.calls) == 1
    _assert_edit_mode(
        built.calls[0],
        html=bravo["html"],
        scripts=bravo["scripts"],
        instruction=INSTRUCTION,
    )


def test_handles_survive_into_current_html(graph_env):
    """The stored row's ``{{image:abc}}``, ``{{ds-asset:logo}}`` and
    ``{{slide:number}}``/``{{slide:count}}`` handles reach ``current_html``
    byte-identical: the builder edits the STORED HTML, never a rendered copy
    (spec §6, Global Constraints).

    Sabotage: render the row (``_substitute_images_for_response``, the slide
    numbers) or re-serialise it before it reaches the model -> red."""
    handles = (
        '<div class="slide"><h1>Revenue</h1>'
        '<img src="{{image:abc}}" alt="Revenue chart">'
        '<div class="logo" style="background-image:url(\'{{ds-asset:logo}}\')"></div>'
        "<p>Slide {{slide:number}} of {{slide:count}} &amp; more</p></div>"
    )
    _seed_deck(graph_env, {0: _slide_html(0), 1: (handles, "")})
    stored = graph_env.rows()[1].html
    assert stored == handles, "fixture"

    t = _turn(graph_env, _ops_out([_update(1, INSTRUCTION)]))
    built = _build(graph_env, t.merged, 1)

    current = built.calls[0]["current_html"]
    assert current.encode("utf-8") == stored.encode("utf-8")
    for handle in ("{{image:abc}}", "{{ds-asset:logo}}", "{{slide:number}}", "{{slide:count}}"):
        assert current.count(handle) == 1, handle
    assert built.calls[0]["current_scripts"] == ""


# ===========================================================================
# 3. Rows edit mode does not start from
# ===========================================================================


def test_placeholder_row_builds_from_plan(graph_env):
    """Position 1 holds a failed build's placeholder row; the edit updates 1 and 2,
    both with instructions.  The branch payload at 1 still carries its
    ``edit_instruction`` (it comes from the plan), but there is no slide there to
    edit, so its model payload is exactly today's: none of the three keys (S1).

    Control, in the same edit: position 2 holds a real slide and is edited.

    Sabotage: skip the ``_holds_placeholder`` check (the model is handed the
    placeholder's HTML), or let the branch payload's ``edit_instruction`` through
    the model allowlist on its own -> red."""
    _seed_deck(graph_env, {0: _slide_html(0), 1: PLACEHOLDER, 2: _slide_html(2)})

    t = _turn(
        graph_env,
        _ops_out([_update(1, INSTRUCTION), _update(2, OTHER_INSTRUCTION)]),
    )
    assert t.updates["target_positions"] == [1, 2]

    placeheld = _build(graph_env, t.merged, 1)
    assert placeheld.branch["edit_instruction"] == INSTRUCTION
    assert len(placeheld.calls) == 1
    _assert_plan_mode(placeheld.calls[0])

    real = _build(graph_env, t.merged, 2)
    _assert_edit_mode(
        real.calls[0],
        html=_slide_html(2),
        scripts="console.log('2');",
        instruction=OTHER_INSTRUCTION,
    )


def test_missing_row_builds_from_plan(graph_env):
    """A described deck with no rows yet (``get_slide`` returns ``None``): an
    instructed update has nothing to edit, so the model payload is exactly today's
    (S1).  Control, same branch payload: once a real row is at the position, the
    very same build is edited, so the absence was the missing row alone."""
    _persist(graph_env, make_spec((0, 1, 2)))

    t = _turn(graph_env, _ops_out([_update(2, INSTRUCTION)]))
    assert t.updates["error_state"] is None
    assert t.updates["target_positions"] == [2]
    assert graph_env.rows() == []

    missing = _build(graph_env, t.merged, 2)
    assert missing.branch["edit_instruction"] == INSTRUCTION
    _assert_plan_mode(missing.calls[0])

    _seed_deck(graph_env, {2: (OLD_HTML, OLD_SCRIPTS)}, spec=make_spec((0, 1, 2)))
    graph_env.skills.calls.clear()
    present = builder_node(missing.branch)
    assert "slides" in present
    _assert_edit_mode(
        graph_env.skills.calls_for("builder")[0]["payload"],
        html=OLD_HTML,
        scripts=OLD_SCRIPTS,
        instruction=INSTRUCTION,
    )


@pytest.mark.parametrize(
    "scripts, expected", [(None, ""), ("console.log('kept');", "console.log('kept');")],
    ids=["null-scripts", "own-scripts"],
)
def test_current_scripts_is_the_rows_own_or_empty(graph_env, scripts, expected):
    """S1: ``current_scripts`` is ``row["scripts"] or ""`` — the row's own scripts,
    or ``""`` for a row whose scripts column is NULL (never ``None``)."""
    _seed_deck(graph_env, {0: _slide_html(0), 1: (OLD_HTML, scripts)})

    t = _turn(graph_env, _ops_out([_update(1, INSTRUCTION)]))
    built = _build(graph_env, t.merged, 1)

    _assert_edit_mode(built.calls[0], html=OLD_HTML, scripts=expected, instruction=INSTRUCTION)


# ===========================================================================
# 4. A failed row read placeholds (C13, R9)
# ===========================================================================


def _get_slide_fails_once(monkeypatch) -> list:
    """``SlideWriter.get_slide`` raises on its FIRST call, then reads as usual.

    Only the first: ``_placehold_failed_position`` reads the row back to confirm
    the placeholder, and that read must work for the position to be placeheld.
    """
    real = SlideWriter.get_slide
    reads: list = []

    def get_slide(self, session_id, position):
        reads.append(position)
        if len(reads) == 1:
            raise RuntimeError("the slide row could not be read")
        return real(self, session_id, position)

    monkeypatch.setattr(SlideWriter, "get_slide", get_slide)
    return reads


@pytest.mark.parametrize("instructed", [True, False], ids=["edit-mode", "plan-mode"])
def test_a_failed_row_read_placeholds_and_never_builds_from_the_plan(
    graph_env, monkeypatch, instructed
):
    """C13/R9: in edit mode the row read sits inside the builder's ``try``, so a
    read that raises placeholds the position exactly as any builder failure does,
    and the builder model is never called: a silent fallback to the plan could
    drop the user's hand edits.

    Control (plan mode): the same failing read, but the update has no instruction,
    so the builder does not need the row and builds from the plan as today.

    Sabotage: catch the read error and build from the plan (the model is called
    with a plan-only payload), or read outside the ``try`` (the node raises)."""
    _seed_deck(graph_env, {0: _slide_html(0), 1: _slide_html(1), 2: (OLD_HTML, OLD_SCRIPTS)})
    t = _turn(graph_env, _ops_out([_update(2, INSTRUCTION if instructed else None)]))
    assert t.updates["target_positions"] == [2]
    _get_slide_fails_once(monkeypatch)

    built = _build(graph_env, t.merged, 2)

    if instructed:
        assert built.calls == [], "the builder model must not run without the slide"
        assert built.updates == {"placeheld_positions": scoped(TURN, {2})}
        row = graph_env.rows()[2]
        assert is_placeholder_record(json.loads(row.verification_record))
    else:
        assert len(built.calls) == 1
        _assert_plan_mode(built.calls[0])
        assert "slides" in built.updates
        assert graph_env.rows()[2].html == OLD_HTML


# ===========================================================================
# 5. The deck-level re-review edits its failing slides (C11, R6, R7, S3)
# ===========================================================================


@pytest.mark.parametrize("path", ["operations", "full_spec"])
def test_deck_level_failing_slide_is_edited(graph_env, path):
    """An edit changes the audience.  The deck-level re-review fails position 1 with
    ``"Title does not match the new audience"`` (``brief_not_delivered``, a failing
    criterion, C11), so position 1 is rebuilt, and it is EDITED: the builder is
    handed the slide as it stands and the instruction
    ``"Revise this slide so it no longer fails review: Title does not match the new
    audience"``.  Both edit shapes run the deck-level path: ``deck_changes`` only
    (operations, whose plan has no instructions) and a full-spec edit (no plan at
    all, so the deck-level step creates the key).  A full-spec edit must target a
    slide, so it also revises slide 1's brief: that requested position 0 is rebuilt
    from the plan, as a full-spec edit's targets are today (S3).

    Sabotage: leave deck-level rebuilds to the plan, word the instruction
    differently, or only write instructions on the operations path -> red."""
    prior, before = _seeded(graph_env, (0, 1, 2))
    graph_env.skills.set("build_reviewer", _reviewer(FAILS_ONE))
    if path == "operations":
        out = _ops_out(deck_changes=DeckChanges(audience=NEW_AUDIENCE), message="CFO.")
        targets = [1]
    else:
        revised = _revised(prior, {0: "brief tightened for the CFO"})
        out = _edit_out(revised.model_copy(update={"audience": NEW_AUDIENCE}), [0])
        targets = [0, 1]

    t = _turn(graph_env, out)

    assert t.updates["architect_intent"] == "edit"
    assert t.updates["error_state"] is None
    assert t.updates["target_positions"] == targets
    assert _instructions(t.merged) == {1: REVIEW_INSTRUCTION}
    if path == "full_spec":
        requested = _build(graph_env, t.merged, 0)
        assert "edit_instruction" not in requested.branch
        _assert_plan_mode(requested.calls[0])

    built = _build(graph_env, t.merged, 1)

    assert built.branch["edit_instruction"] == REVIEW_INSTRUCTION
    _assert_edit_mode(
        built.calls[0],
        html=before["MK-BRAVO"]["html"],
        scripts=before["MK-BRAVO"]["scripts"],
        instruction=REVIEW_INSTRUCTION,
    )


@pytest.mark.parametrize("intent", ["build", "edit"])
def test_deck_level_instructions_only_on_edit_turns(graph_env, intent):
    """R6: a BUILD turn whose spec changes a deck-level field runs the same
    re-review, and its failing slide is rebuilt from the plan: no instruction, no
    edit keys.  Control: the same change and the same failing review on an
    ``edit`` turn gives the instruction.

    Sabotage: drop the intent gate -> the build turn's position 1 is edited."""
    prior, before = _seeded(graph_env, (0, 1, 2))
    graph_env.skills.set("build_reviewer", _reviewer(FAILS_ONE))
    if intent == "build":
        out = architect_build(prior.model_copy(update={"audience": NEW_AUDIENCE}))
    else:
        out = _ops_out(deck_changes=DeckChanges(audience=NEW_AUDIENCE))

    t = _turn(graph_env, out)

    assert t.updates["architect_intent"] == intent
    assert t.updates["error_state"] is None
    assert t.updates["target_positions"] == [1]
    built = _build(graph_env, t.merged, 1)
    if intent == "build":
        assert _instructions(t.merged) == {}
        assert "edit_instruction" not in built.branch
        _assert_plan_mode(built.calls[0])
    else:
        assert _instructions(t.merged) == {1: REVIEW_INSTRUCTION}
        _assert_edit_mode(
            built.calls[0],
            html=before["MK-BRAVO"]["html"],
            scripts=before["MK-BRAVO"]["scripts"],
            instruction=REVIEW_INSTRUCTION,
        )


def test_a_placeheld_failing_position_gets_no_instruction(graph_env):
    """R7: position 1 holds a placeholder, so the re-review fails it by definition
    (no model call) and it is rebuilt, from the plan: no instruction in state or in
    its branch payload, and today's model payload.

    Control, same turn: position 2's real slide fails review and is edited."""
    _seed_deck(graph_env, {0: _slide_html(0), 1: PLACEHOLDER, 2: _slide_html(2)})
    graph_env.skills.set("build_reviewer", _reviewer({2: [("overflow", "Body text overflows")]}))

    t = _turn(graph_env, _ops_out(deck_changes=DeckChanges(audience=NEW_AUDIENCE)))

    assert t.updates["error_state"] is None
    assert t.updates["target_positions"] == [1, 2]
    reviewed = graph_env.skills.calls_for("build_reviewer")
    assert [call["payload"]["position"] for call in reviewed] == [0, 2], "1 is not judged"
    assert _instructions(t.merged) == {2: REVIEW_PREFIX + "Body text overflows"}

    placeheld = _build(graph_env, t.merged, 1)
    assert "edit_instruction" not in placeheld.branch
    _assert_plan_mode(placeheld.calls[0])

    failing = _build(graph_env, t.merged, 2)
    _assert_edit_mode(
        failing.calls[0],
        html=_slide_html(2),
        scripts="console.log('2');",
        instruction=REVIEW_PREFIX + "Body text overflows",
    )


def test_an_uncovered_position_gets_no_instruction(graph_env, monkeypatch):
    """A spec position no committed row covers joins the rebuild set (it cannot be
    "still valid"), but there is no slide there and no review of one: it gets no
    instruction (C11, S3).  On an edit turn the persisted-spec guard and the row
    layout leave no such position, so the re-review's verdict is stubbed at its
    seam (``nodes.rereview_committed_slides``): rows 0 and 1 committed, 1 failing,
    2 uncovered.

    Control, same turn: the failing position 1 is given its instruction.

    Sabotage: give every rebuilt position but the requested ones an instruction ->
    position 2 gets ``"Revise this slide so it no longer fails review: "``."""
    _seed_deck(graph_env, {0: _slide_html(0), 1: _slide_html(1), 2: _slide_html(2)})

    def rereview(*args, **kwargs):
        return {
            "committed": {0, 1},
            "reviewed": {0, 1},
            "failing": {1},
            "unreviewable": set(),
            "placeheld": set(),
            "blank": set(),
            "surfaced": [
                {
                    "position": 1,
                    "criterion": "brief_not_delivered",
                    "message": FAILING_MESSAGE,
                    "objective": False,
                }
            ],
        }

    monkeypatch.setattr(nodes, "rereview_committed_slides", rereview)

    t = _turn(graph_env, _ops_out(deck_changes=DeckChanges(audience=NEW_AUDIENCE)))

    assert t.updates["error_state"] is None
    assert t.updates["target_positions"] == [1, 2]
    assert _instructions(t.merged) == {1: REVIEW_INSTRUCTION}

    uncovered = _build(graph_env, t.merged, 2)
    assert "edit_instruction" not in uncovered.branch
    _assert_plan_mode(uncovered.calls[0])

    failing = _build(graph_env, t.merged, 1)
    _assert_edit_mode(
        failing.calls[0],
        html=_slide_html(1),
        scripts="console.log('1');",
        instruction=REVIEW_INSTRUCTION,
    )


@pytest.mark.parametrize("own", [INSTRUCTION, None], ids=["instructed", "uninstructed"])
def test_a_requested_position_keeps_what_its_operation_gave_it(graph_env, own):
    """S3: the edit updates position 2 AND changes the audience; the re-review fails
    both 1 and 2.  Position 2 is the edit's own target, so it keeps exactly what its
    update gave it: its own instruction (never the review's, never the two joined),
    or, for an update without one, none — an explicit rebuild stays a rebuild.

    Control, same turn: position 1 is not requested and gets the review's
    instruction.

    Sabotage: the plan's "has no instruction yet" rule turns the uninstructed
    update into an edit; overwriting turns the instructed one into a review fix."""
    _prior, before = _seeded(graph_env, (0, 1, 2))
    graph_env.skills.set(
        "build_reviewer",
        _reviewer(
            {
                1: [("brief_not_delivered", FAILING_MESSAGE)],
                2: [("overflow", "Slide two's text overflows")],
            }
        ),
    )

    t = _turn(
        graph_env,
        _ops_out([_update(2, own)], DeckChanges(audience=NEW_AUDIENCE)),
    )

    assert t.updates["error_state"] is None
    assert t.updates["target_positions"] == [1, 2]
    expected = {1: REVIEW_INSTRUCTION, **({2: own} if own else {})}
    assert _instructions(t.merged) == expected

    requested = _build(graph_env, t.merged, 2)
    if own:
        _assert_edit_mode(
            requested.calls[0],
            html=before["MK-CHARLIE"]["html"],
            scripts=before["MK-CHARLIE"]["scripts"],
            instruction=own,
        )
    else:
        assert "edit_instruction" not in requested.branch
        _assert_plan_mode(requested.calls[0])

    reviewed = _build(graph_env, t.merged, 1)
    _assert_edit_mode(
        reviewed.calls[0],
        html=before["MK-BRAVO"]["html"],
        scripts=before["MK-BRAVO"]["scripts"],
        instruction=REVIEW_INSTRUCTION,
    )


def test_a_failing_slides_messages_are_joined_in_order(graph_env):
    """C11/S3: the instruction joins the ``message`` of EVERY surfaced finding of
    that position, in the order the re-review surfaced them, with ``"; "`` — the
    subjective one beside the failing ones included.  Position 0's only finding is
    subjective and not a failing criterion, so 0 is not rebuilt and its message
    reaches nobody.

    Sabotage: keep only the first message, only the failing ones, sort them, join
    with another separator, or mix in another position's -> red.  The messages are
    surfaced in neither sorted nor reverse-sorted order, so a sort cannot pass."""
    _seeded(graph_env, (0, 1, 2))
    graph_env.skills.set(
        "build_reviewer",
        _reviewer(
            {
                0: [("cross_slide_repetition", "Repeats the agenda")],
                1: [
                    ("brief_not_delivered", FAILING_MESSAGE),
                    ("overflow", "Body text overflows the frame"),
                    ("cross_slide_repetition", "Repeats the opener"),
                ],
            }
        ),
    )

    t = _turn(graph_env, _ops_out(deck_changes=DeckChanges(audience=NEW_AUDIENCE)))

    messages = [FAILING_MESSAGE, "Body text overflows the frame", "Repeats the opener"]
    assert messages not in (sorted(messages), sorted(messages, reverse=True)), "fixture"
    joined = (
        REVIEW_PREFIX
        + FAILING_MESSAGE
        + "; Body text overflows the frame; Repeats the opener"
    )
    assert t.updates["target_positions"] == [1]
    assert _instructions(t.merged) == {1: joined}
    assert _build(graph_env, t.merged, 1).calls[0]["edit_instruction"] == joined


# ===========================================================================
# 6. What rebuilds from the plan: restyles and new slides (C12, S4, spec §3)
# ===========================================================================


@pytest.mark.parametrize("restyle", [False, True], ids=["same-contract", "restyle"])
def test_design_contract_change_rebuilds_all(graph_env, restyle):
    """A design-contract change rebuilds every slide from the plan ("effectively a
    new deck", spec §3): ``edit_instructions`` is ``{}`` and no builder call carries
    ``current_html``, the instructed update's included.

    Control: the same instructed update without the restyle is edited.

    Sabotage: keep the operation's instructions through a restyle -> position 2 is
    edited against a stylesheet the deck no longer has."""
    _prior, before = _seeded(graph_env, (0, 1, 2))

    t = _turn(
        graph_env,
        _ops_out(
            [_update(2, INSTRUCTION)],
            DeckChanges(design_contract=RESTYLED) if restyle else None,
        ),
    )

    assert t.updates["error_state"] is None
    if restyle:
        assert t.updates["target_positions"] == [0, 1, 2]
        assert _instructions(t.merged) == {}
        for position in (0, 1, 2):
            built = _build(graph_env, t.merged, position)
            assert "edit_instruction" not in built.branch, position
            assert len(built.calls) == 1, position
            _assert_plan_mode(built.calls[0])
    else:
        assert t.updates["target_positions"] == [2]
        built = _build(graph_env, t.merged, 2)
        _assert_edit_mode(
            built.calls[0],
            html=before["MK-CHARLIE"]["html"],
            scripts=before["MK-CHARLIE"]["scripts"],
            instruction=INSTRUCTION,
        )


@pytest.mark.parametrize("styled", [False, True], ids=["no-deck-style", "deck-style"])
def test_deck_style_change_rebuilds_its_updates(graph_env, styled):
    """C12/R8: an edit whose ``deck_changes.deck_style`` is set rebuilds its updates
    from the plan, exactly as a design-contract change does (spec §3: deck-wide
    style switches keep rebuilding from scratch).  A deck style is not a deck-level
    field, so only the update is rebuilt, and with no edit keys.

    Control: the same instructed update without the deck style is edited."""
    _prior, before = _seeded(graph_env, (0, 1, 2))

    t = _turn(
        graph_env,
        _ops_out(
            [_update(2, INSTRUCTION)], DeckChanges(deck_style=STYLE) if styled else None
        ),
    )

    assert t.updates["error_state"] is None
    assert t.updates["target_positions"] == [2]
    built = _build(graph_env, t.merged, 2)
    if styled:
        assert _instructions(t.merged) == {}
        assert "edit_instruction" not in built.branch
        _assert_plan_mode(built.calls[0], base=BUILDER_MODEL_KEYS | {"deck_style"})
    else:
        assert _instructions(t.merged) == {2: INSTRUCTION}
        _assert_edit_mode(
            built.calls[0],
            html=before["MK-CHARLIE"]["html"],
            scripts=before["MK-CHARLIE"]["scripts"],
            instruction=INSTRUCTION,
        )


@pytest.mark.parametrize("styled", [False, True], ids=["no-deck-style", "deck-style"])
def test_a_deck_style_change_also_clears_the_deck_level_instructions(graph_env, styled):
    """S4: the deck-style rule is applied after the deck-level step, so one edit that
    changes the deck style AND the audience gives neither its update nor the slide
    the re-review fails an instruction.

    Control: without the deck style, the failing slide gets the review's instruction
    and the update keeps its own."""
    _prior, before = _seeded(graph_env, (0, 1, 2))
    graph_env.skills.set("build_reviewer", _reviewer(FAILS_ONE))
    changes = (
        DeckChanges(audience=NEW_AUDIENCE, deck_style=STYLE)
        if styled
        else DeckChanges(audience=NEW_AUDIENCE)
    )

    t = _turn(graph_env, _ops_out([_update(2, INSTRUCTION)], changes))

    assert t.updates["error_state"] is None
    assert t.updates["target_positions"] == [1, 2]
    if styled:
        assert _instructions(t.merged) == {}
        for position in (1, 2):
            built = _build(graph_env, t.merged, position)
            assert "edit_instruction" not in built.branch, position
            _assert_plan_mode(built.calls[0], base=BUILDER_MODEL_KEYS | {"deck_style"})
    else:
        assert _instructions(t.merged) == {1: REVIEW_INSTRUCTION, 2: INSTRUCTION}
        _assert_edit_mode(
            _build(graph_env, t.merged, 1).calls[0],
            html=before["MK-BRAVO"]["html"],
            scripts=before["MK-BRAVO"]["scripts"],
            instruction=REVIEW_INSTRUCTION,
        )
        _assert_edit_mode(
            _build(graph_env, t.merged, 2).calls[0],
            html=before["MK-CHARLIE"]["html"],
            scripts=before["MK-CHARLIE"]["scripts"],
            instruction=INSTRUCTION,
        )


def test_insert_and_replace_build_from_plan(graph_env):
    """Spec §3: inserted and replaced slides keep building from the plan.  Rows
    ``[ALPHA, BRAVO, CHARLIE, DELTA]``; one edit inserts N after slide 1, replaces
    CHARLIE with R and updates DELTA with an instruction.  The insert and the
    replace each carry an ``instruction`` too, which only an update may use.
    Composed ``[ALPHA, N, BRAVO, R, DELTA']``, rebuilt ``[1, 3, 4]``: N's pending row
    and R (which takes over CHARLIE's REAL row) are built from the plan.

    Control, same edit: DELTA's update, at its new index 4, is edited.

    Sabotage: honour an instruction on a non-update, or edit every rebuilt slide
    that has a real row (R would be handed CHARLIE's HTML) -> red."""
    _prior, before = _seeded(graph_env, (0, 1, 2, 3))
    inserted = SlideOperation(
        op="insert", after_position=0, slides=[_content("NEW")], instruction="Ignored on an insert"
    )
    replaced = SlideOperation(
        op="replace", position=2, slides=[_content("R")], instruction="Ignored on a replace"
    )

    t = _turn(graph_env, _ops_out([inserted, replaced, _update(3, INSTRUCTION)]))

    assert t.updates["error_state"] is None
    assert t.updates["target_positions"] == [1, 3, 4]
    assert _rows(graph_env)[3]["slide_id"] == before["MK-CHARLIE"]["slide_id"], (
        "precondition: the replaced slide builds over CHARLIE's real row"
    )
    assert _instructions(t.merged) == {4: INSTRUCTION}

    for position in (1, 3):
        built = _build(graph_env, t.merged, position)
        assert "edit_instruction" not in built.branch, position
        _assert_plan_mode(built.calls[0])

    updated = _build(graph_env, t.merged, 4)
    _assert_edit_mode(
        updated.calls[0],
        html=before["MK-DELTA"]["html"],
        scripts=before["MK-DELTA"]["scripts"],
        instruction=INSTRUCTION,
    )


# ===========================================================================
# 7. Numbering (C10)
# ===========================================================================


def test_a_gapped_identity_edit_keys_the_instruction_by_persisted_position(graph_env):
    """C10: rows and spec at ``(0, 2, 5)``; the edit updates 5 with an instruction.
    The identity layout keeps the persisted positions, so the instruction is keyed
    by 5 (the position the builder runs at), and the builder at 5 is handed the row
    at 5.

    Sabotage: key by the composed index (5 is index 2) -> the builder at 5 gets
    nothing and position 2, a different slide, would get the instruction."""
    _prior, before = _seeded(graph_env, (0, 2, 5))

    t = _turn(graph_env, _ops_out([_update(5, INSTRUCTION)]))

    assert t.updates["error_state"] is None
    assert t.updates["target_positions"] == [5]
    assert _instructions(t.merged) == {5: INSTRUCTION}
    assert "edit_instruction" not in build_branch_payload(t.merged, 2)

    built = _build(graph_env, t.merged, 5)
    _assert_edit_mode(
        built.calls[0],
        html=before["MK-CHARLIE"]["html"],
        scripts=before["MK-CHARLIE"]["scripts"],
        instruction=INSTRUCTION,
    )


# ===========================================================================
# 8. Where the keys live, and every model call of the position (S1, S2)
# ===========================================================================


def test_the_slide_stays_out_of_the_branch_payload_and_the_record(graph_env):
    """S2: ``current_html``/``current_scripts`` go only to the model (tens of KB per
    slide per turn must not reach the checkpoint): neither the branch payload nor
    the carried ``slides[position]`` record has them.  The record does carry
    ``edit_instruction`` — Task 4 reads it back from ``fix_map[p]["payload"]``.
    Control: the same build's model payload has all three."""
    _seed_deck(graph_env, {0: _slide_html(0), 1: (OLD_HTML, OLD_SCRIPTS)})
    t = _turn(graph_env, _ops_out([_update(1, INSTRUCTION)]))

    built = _build(graph_env, t.merged, 1)

    _assert_edit_mode(built.calls[0], html=OLD_HTML, scripts=OLD_SCRIPTS, instruction=INSTRUCTION)
    assert not {"current_html", "current_scripts"} & set(built.branch)
    record = built.updates["slides"]["vals"][1]
    assert record["edit_instruction"] == INSTRUCTION
    assert not {"current_html", "current_scripts"} & set(record)
    # Quote-free, so JSON's escaping cannot hide it.
    assert "<h1>Old</h1>" not in json.dumps(record), "the stored slide must not ride the record"
    assert "console.log('old slide')" not in json.dumps(record)


def test_the_parse_retry_carries_the_edit_keys(graph_env):
    """S1: an unparseable first answer is retried once with the same payload, so the
    retry edits the same slide with the same instruction."""
    from langchain_core.exceptions import OutputParserException

    _seed_deck(graph_env, {0: _slide_html(0), 1: (OLD_HTML, OLD_SCRIPTS)})
    t = _turn(graph_env, _ops_out([_update(1, INSTRUCTION)]))
    answers: list = []

    def unparseable_once(payload):
        answers.append(payload)
        if len(answers) == 1:
            raise OutputParserException("malformed tool call")
        return builder_out(payload)

    built = _build(graph_env, t.merged, 1, handler=unparseable_once)

    assert len(built.calls) == 2, "the one parse retry must run"
    for call in built.calls:
        _assert_edit_mode(call, html=OLD_HTML, scripts=OLD_SCRIPTS, instruction=INSTRUCTION)
    assert "slides" in built.updates


def test_the_safety_regenerate_carries_the_edit_keys(graph_env):
    """S1: the safety gate's corrective regenerate is ``{**skill_payload,
    corrective_instruction}``, so it edits the same slide too: the retry's model
    payload is the retry key set plus the three edit keys, with the same values."""
    _seed_deck(graph_env, {0: _slide_html(0), 1: (OLD_HTML, OLD_SCRIPTS)})
    t = _turn(graph_env, _ops_out([_update(1, INSTRUCTION)]))

    def unsafe_then_clean(payload):
        if payload.get("corrective_instruction") is None:
            return BuilderOutput(position=payload["position"], html=UNSAFE_HTML, scripts="")
        return BuilderOutput(position=payload["position"], html=CLEAN_HTML, scripts="")

    built = _build(graph_env, t.merged, 1, handler=unsafe_then_clean)

    assert len(built.calls) == 2, "the gate's one corrective regenerate must run"
    first, regenerated = built.calls
    _assert_edit_mode(first, html=OLD_HTML, scripts=OLD_SCRIPTS, instruction=INSTRUCTION)
    _assert_edit_mode(
        regenerated,
        html=OLD_HTML,
        scripts=OLD_SCRIPTS,
        instruction=INSTRUCTION,
        base=BUILDER_RETRY_MODEL_KEYS,
    )
    assert regenerated["corrective_instruction"]
    assert built.updates["slides"]["vals"][1]["html"] == CLEAN_HTML


# ===========================================================================
# 9. The state key (C10)
# ===========================================================================


def test_edit_instructions_is_a_registered_turn_scoped_key():
    """C10: registered in the closed ``_EMPTY_FOR`` with ``{}``, so a turn with no
    instructions reads ``{}`` through ``scoped_vals`` (and an unregistered read
    would raise)."""
    assert _EMPTY_FOR["edit_instructions"] == {}
    assert scoped_vals({"turn_id": TURN}, "edit_instructions") == {}
    assert scoped_vals(
        {"turn_id": TURN, "edit_instructions": scoped(TURN, {3: INSTRUCTION})},
        "edit_instructions",
    ) == {3: INSTRUCTION}


def test_a_previous_turns_instruction_is_not_this_turns(graph_env):
    """Turn state accumulates across the thread, so a later turn's state still holds
    turn 1's ``edit_instructions`` wrapper.  ``build_branch_payload`` reads it
    through ``scoped_vals``: on a later turn the position gets no
    ``edit_instruction``.  Control: the same state on turn 1 gives it.

    Sabotage: read ``state["edit_instructions"]["vals"]`` directly -> turn 2 edits
    a slide nobody asked to edit."""
    _seed_deck(graph_env, {0: _slide_html(0), 1: (OLD_HTML, OLD_SCRIPTS)})
    t = _turn(graph_env, _ops_out([_update(1, INSTRUCTION)]))

    assert build_branch_payload(t.merged, 1)["edit_instruction"] == INSTRUCTION
    later = {**t.merged, "turn_id": "turn-2"}
    assert "edit_instruction" not in build_branch_payload(later, 1)


def test_a_position_without_an_instruction_has_no_edit_instruction_key(graph_env):
    """A position the turn gave no instruction has NO ``edit_instruction`` key in its
    branch payload — absent, not ``None`` — so its payload is exactly today's.
    Control: the instructed position of the same turn has the key."""
    _seed_deck(graph_env, {0: _slide_html(0), 1: _slide_html(1), 2: _slide_html(2)})
    t = _turn(graph_env, _ops_out([_update(1, None), _update(2, INSTRUCTION)]))

    assert build_branch_payload(t.merged, 2)["edit_instruction"] == INSTRUCTION
    for position in (0, 1):
        assert "edit_instruction" not in build_branch_payload(t.merged, position), position


# ===========================================================================
# 10. The slide's own images on a tool turn (S7)
# ===========================================================================

#: Image tokens shaped like real ones (43 characters).  Their first 12 characters
#: all differ, so ``reconcile_html`` cannot keep one through its typo fix (a unique
#: 12-character prefix match): a reference that survives was on the allow-list.
ROW_IMAGE = "rowPhoto" + "R" * 35
ROW_BACKDROP = "rowBackdrop" + "B" * 32
TOOL_IMAGE = "toolMade" + "T" * 35
STRAY_IMAGE = "strayRef" + "S" * 35


def _img(token: str, alt: str) -> str:
    return '<img src="{{image:' + token + '}}" alt="' + alt + '">'


ROW_IMG = _img(ROW_IMAGE, "Team photo")
ROW_BACKDROP_DECL = "background-image: url('{{image:" + ROW_BACKDROP + "}}');"
TOOL_IMG = _img(TOOL_IMAGE, "Generated chart")
STRAY_IMG = _img(STRAY_IMAGE, "Borrowed photo")

#: The stored slide 2 (position 1): its own photo (an ``<img>``, so a strip takes the
#: element) and backdrop (a ``background-image`` declaration).  No plan entry,
#: section, style or tool image of the turn names either.
IMAGED_HTML = (
    '<div class="slide"><h1>Quarterly revenue</h1>'
    + ROW_IMG
    + '<div class="hero" style="'
    + ROW_BACKDROP_DECL
    + ' color: #fff">Backdrop</div>'
    + "<p>Revenue grew 12%.</p></div>"
)

#: What the stubbed builder returns: the slide as it stands, its title changed and
#: the turn's tool image added.  Every image it holds is the slide's or the turn's.
EDITED_HTML = (
    '<div class="slide"><h1>Quarterly revenue, for the CFO</h1>'
    + ROW_IMG
    + '<div class="hero" style="'
    + ROW_BACKDROP_DECL
    + ' color: #fff">Backdrop</div>'
    + TOOL_IMG
    + "<p>Revenue grew 12%.</p></div>"
)

#: The same edit plus one image neither the slide nor the allow-list holds.  It is
#: slide 1's (position 0): another slide's image is not this slide's.
WITH_STRAY_HTML = EDITED_HTML.replace(TOOL_IMG, TOOL_IMG + STRAY_IMG)
OPENER_HTML = '<div class="slide"><h1>Opener</h1>' + STRAY_IMG + "</div>"

#: The one notice for slide 2, in the wording of the turn's image source (R10).
NOT_PLACED = {
    "gateway": "An image from a connected tool couldn't be placed on slide 2.",
    "generated": "A generated image couldn't be placed on slide 2.",
}

_TOOL_TURNS = pytest.mark.parametrize("tool", ["gateway", "generated"])


def _tool_turn(state: dict, tool: str) -> dict:
    """*state* as this turn's tool left it: an earlier Gateway pass (its
    ``gateway_usage`` and the image it saved) or a ``generate_image`` call (the ref it
    made).  Either one makes ``build_branch_payload`` carry ``gateway_known_images``.

    Seeded, not driven: this file's runtime is the ``SkillStub``, which runs no tool
    loop, and the tool paths that write these keys are pinned in
    test_graph_gateway_mcp.py and test_graph_image_tool.py.  The builder sees only
    its branch payload, built from this state, so the state is the boundary."""
    if tool == "gateway":
        keys = {
            "gateway_usage": scoped(
                TURN, [{"agent": "architect", "calls": 1, "seconds": 2.0, "notified": []}]
            ),
            "gateway_images": scoped(TURN, [TOOL_IMAGE]),
        }
    else:
        keys = {
            "generated_images": scoped(
                TURN,
                [
                    {
                        "token": TOOL_IMAGE,
                        "kind": "illustration",
                        "option": 1,
                        "prompt": "a revenue chart",
                        "for_slide": 2,
                    }
                ],
            )
        }
    return {**state, **keys}


def _imaged_deck(env) -> None:
    """Slide 1 holds the stray image, slide 2 its own photo and backdrop."""
    _seed_deck(env, {0: OPENER_HTML, 1: (IMAGED_HTML, OLD_SCRIPTS), 2: _slide_html(2)})


def _build_noting(env, state: dict, position: int, html: str) -> SimpleNamespace:
    """:func:`_build` with a builder model that answers *html*; adds the carried
    record's HTML and the ``info`` notices the build surfaced (``_surface_notice``
    rows, the channel the user sees)."""
    before = len(env.messages())
    built = _build(env, state, position, handler=lambda payload: builder_out(payload, html=html))
    added = env.messages()[before:]
    built.notices = [m.get("content") for m in added if m.get("message_type") == "info"]
    built.html = built.updates["slides"]["vals"][position]["html"]
    return built


@_TOOL_TURNS
@pytest.mark.parametrize("stray", [False, True], ids=["alone", "beside-a-stray"])
def test_an_edit_on_a_tool_turn_keeps_the_slides_own_images(graph_env, tool, stray):
    """S7: an instructed update of slide 2 on a tool turn.  The builder edits the
    stored slide and keeps its own photo and backdrop, which no plan entry, section,
    style or tool image names.  The carried record's HTML is the model's answer,
    byte for byte.  No notice is surfaced, or, beside a stray image, exactly one for
    the stray, which alone is removed.

    S2: the branch payload's list is exactly ``build_branch_payload``'s (the turn's
    tool image), still so after ``builder_node`` ran.  The allow-list is widened
    inside the node, not in the payload or the carried record.

    Sabotage (today's code, red): reconcile edit mode against the payload's list
    alone.  The photo's ``<img>`` and the backdrop go, with a notice.  Widening by
    every committed slide's images keeps the stray (``beside-a-stray`` red).
    Widening the payload turns the S2 asserts red."""
    _imaged_deck(graph_env)
    t = _turn(graph_env, _ops_out([_update(1, INSTRUCTION)], message="Retitling slide 2."))
    assert t.updates["error_state"] is None
    assert t.updates["target_positions"] == [1]
    assert _instructions(t.merged) == {1: INSTRUCTION}

    built = _build_noting(
        graph_env, _tool_turn(t.merged, tool), 1, WITH_STRAY_HTML if stray else EDITED_HTML
    )

    _assert_edit_mode(
        built.calls[0], html=IMAGED_HTML, scripts=OLD_SCRIPTS, instruction=INSTRUCTION
    )
    assert built.branch["gateway_known_images"] == [TOOL_IMAGE]
    assert built.updates["slides"]["vals"][1]["gateway_known_images"] == [TOOL_IMAGE]
    assert ROW_IMG in built.html, "the slide's own photo was stripped"
    assert ROW_BACKDROP_DECL in built.html, "the slide's own backdrop was stripped"
    assert built.html == EDITED_HTML
    assert built.notices == ([NOT_PLACED[tool]] if stray else [])


def test_a_review_edit_on_a_tool_turn_keeps_the_slides_own_images(graph_env):
    """S7 on the deck-level path: the audience changes on a ``generate_image`` turn
    and the re-review fails slide 2.  It is edited with the review's instruction and
    keeps its own photo and backdrop, with no notice.

    Sabotage: as above.  The widening must key on edit mode, not on an
    operation's instruction."""
    _imaged_deck(graph_env)
    graph_env.skills.set("build_reviewer", _reviewer(FAILS_ONE))
    t = _turn(graph_env, _ops_out(deck_changes=DeckChanges(audience=NEW_AUDIENCE)))
    assert t.updates["error_state"] is None
    assert t.updates["target_positions"] == [1]
    assert _instructions(t.merged) == {1: REVIEW_INSTRUCTION}

    built = _build_noting(graph_env, _tool_turn(t.merged, "generated"), 1, EDITED_HTML)

    _assert_edit_mode(
        built.calls[0], html=IMAGED_HTML, scripts=OLD_SCRIPTS, instruction=REVIEW_INSTRUCTION
    )
    assert built.branch["gateway_known_images"] == [TOOL_IMAGE]
    assert built.html == EDITED_HTML
    assert built.notices == []


# -- Controls: these pass today, and must still pass after the fix ------------


@_TOOL_TURNS
def test_an_edit_on_a_tool_turn_still_removes_an_image_it_may_not_place(graph_env, tool):
    """Control (S7: "an image neither the row nor the list holds is still
    removed").  In the same edit-mode build, the stray image (slide 1's, on neither
    list) is removed with its ``<img>``, with exactly one notice for slide 2.  The
    turn's tool image, which is on the list, is kept.

    Sabotage: skip reconciling in edit mode, or widen by every committed slide's
    images.  The stray stays and no notice is surfaced."""
    _imaged_deck(graph_env)
    t = _turn(graph_env, _ops_out([_update(1, INSTRUCTION)]))

    built = _build_noting(graph_env, _tool_turn(t.merged, tool), 1, WITH_STRAY_HTML)

    _assert_edit_mode(
        built.calls[0], html=IMAGED_HTML, scripts=OLD_SCRIPTS, instruction=INSTRUCTION
    )
    assert built.branch["gateway_known_images"] == [TOOL_IMAGE]
    assert STRAY_IMAGE not in built.html
    assert 'alt="Borrowed photo"' not in built.html, "the stray's <img> goes whole"
    assert TOOL_IMG in built.html, "an image on the list is kept"
    assert "<h1>Quarterly revenue, for the CFO</h1>" in built.html
    assert built.notices == [NOT_PLACED[tool]]


@_TOOL_TURNS
def test_a_plan_build_on_a_tool_turn_still_removes_a_row_only_image(graph_env, tool):
    """Control (S7: "a plan-mode build ... reconciles against exactly today's
    list").  The same deck, the same tool turn and the same model answer, but the
    update has no instruction.  The builder builds from the plan and the row is not
    an allowed source.  The photo goes with its ``<img>``, the backdrop declaration
    goes (its element stays), and exactly one notice is surfaced.  The tool image,
    on the list, is kept.

    Sabotage: read the row and widen on every build that has the list, not only in
    edit mode.  The photo and the backdrop stay and no notice is surfaced."""
    _imaged_deck(graph_env)
    t = _turn(graph_env, _ops_out([_update(1, None)]))
    assert t.updates["target_positions"] == [1]
    assert _instructions(t.merged) == {}

    built = _build_noting(graph_env, _tool_turn(t.merged, tool), 1, EDITED_HTML)

    assert "edit_instruction" not in built.branch
    _assert_plan_mode(built.calls[0])
    assert built.branch["gateway_known_images"] == [TOOL_IMAGE]
    assert ROW_IMAGE not in built.html and 'alt="Team photo"' not in built.html
    assert ROW_BACKDROP not in built.html and "background-image" not in built.html
    assert "Backdrop</div>" in built.html, "only the declaration goes, not its element"
    assert TOOL_IMG in built.html, "an image on the list is kept"
    assert built.notices == [NOT_PLACED[tool]]


def test_an_edit_on_a_turn_without_tool_images_reconciles_nothing(graph_env):
    """Control (S7: "a turn with no ``gateway_known_images`` reconciles nothing, as
    today").  The same edit on a turn no tool made images in has no list.  The
    model's answer is carried exactly as written, stray image and all, with no
    notice.

    Sabotage: in edit mode, reconcile against the row's images even when the
    payload has no list.  The stray and the tool image go."""
    _imaged_deck(graph_env)
    t = _turn(graph_env, _ops_out([_update(1, INSTRUCTION)]))

    built = _build_noting(graph_env, t.merged, 1, WITH_STRAY_HTML)

    assert "gateway_known_images" not in built.branch
    _assert_edit_mode(
        built.calls[0], html=IMAGED_HTML, scripts=OLD_SCRIPTS, instruction=INSTRUCTION
    )
    assert built.html == WITH_STRAY_HTML
    assert built.notices == []


# ===========================================================================
# 12. An edit never silently drops a chart's scripts (final review I2, fix F2)
# ===========================================================================

#: A chart slide as stored: the canvas in the HTML, the Chart.js call in the scripts.
CHART_HTML = (
    '<div class="slide"><h1>Revenue</h1>'
    '<div class="chart"><canvas id="revChart"></canvas></div></div>'
)
CHART_SCRIPTS = (
    "new Chart(document.getElementById('revChart'), "
    "{type: 'bar', data: {labels: ['Q1', 'Q2'], datasets: [{data: [3, 5]}]}});"
)
#: The builder's edit of the title: the canvas is still there.
RETITLED_CHART_HTML = CHART_HTML.replace("<h1>Revenue</h1>", "<h1>Revenue by quarter</h1>")
#: An edit that replaced the chart with a table: no canvas left.
TABLE_INSTEAD_HTML = (
    '<div class="slide"><h1>Revenue by quarter</h1>'
    "<table><tr><td>Q1</td><td>3</td></tr><tr><td>Q2</td><td>5</td></tr></table></div>"
)
#: The builder's own new chart code (a line chart instead of a bar chart).
NEW_CHART_SCRIPTS = CHART_SCRIPTS.replace("type: 'bar'", "type: 'line'")


def _chart_answer(html: str, scripts: str) -> Callable:
    """A builder model that answers *html* and *scripts* on every call."""
    return lambda payload: BuilderOutput(position=payload["position"], html=html, scripts=scripts)


def _kept_scripts_warnings(caplog) -> list:
    return [
        r for r in caplog.records
        if r.levelname == "WARNING" and "kept the stored scripts" in r.getMessage()
    ]


@pytest.mark.parametrize("blank", ["", "   \n\t "], ids=["empty", "whitespace"])
def test_an_edit_that_answers_no_scripts_keeps_the_charts_stored_scripts(
    graph_env, caplog, blank
):
    """I2: in edit mode the builder must copy a chart's JavaScript back verbatim. An
    answer whose ``scripts`` is blank while its HTML still holds the ``<canvas>`` would
    otherwise store a slide whose chart never draws. The record (what the reviewer
    writes to the row) keeps the stored scripts instead, and one WARNING line names
    the session and the position. The HTML is the builder's edit.

    Sabotage: take ``out.scripts`` as today -> the record holds the blank answer."""
    caplog.set_level("WARNING", logger=nodes.logger.name)
    _seed_deck(graph_env, {0: _slide_html(0), 1: (CHART_HTML, CHART_SCRIPTS)})
    t = _turn(graph_env, _ops_out([_update(1, INSTRUCTION)]))

    built = _build(graph_env, t.merged, 1, handler=_chart_answer(RETITLED_CHART_HTML, blank))

    _assert_edit_mode(
        built.calls[0], html=CHART_HTML, scripts=CHART_SCRIPTS, instruction=INSTRUCTION
    )
    record = built.updates["slides"]["vals"][1]
    assert record["html"] == RETITLED_CHART_HTML, "the builder's edit is what is stored"
    assert record["scripts"] == CHART_SCRIPTS
    warnings = _kept_scripts_warnings(caplog)
    assert len(warnings) == 1, [r.getMessage() for r in caplog.records]
    assert graph_env.session_id in warnings[0].getMessage()
    assert "position 1" in warnings[0].getMessage()


def test_the_kept_scripts_reach_the_stored_row(graph_env):
    """I2 end to end: the real ``slide_pipeline_node`` builds the edit (the answer's
    scripts blank, its canvas kept), the build reviewer finds nothing, and the row is
    written with the chart's stored scripts and the builder's HTML."""
    _seed_deck(graph_env, {0: _slide_html(0), 1: (CHART_HTML, CHART_SCRIPTS)})
    t = _turn(graph_env, _ops_out([_update(1, INSTRUCTION)]))
    graph_env.skills.set("builder", _chart_answer(RETITLED_CHART_HTML, ""))
    graph_env.skills.set("build_reviewer", lambda p: review_out(p["position"]))

    nodes.slide_pipeline_node(build_branch_payload(t.merged, 1))

    row = {r.position: r for r in graph_env.rows()}[1]
    assert row.html == RETITLED_CHART_HTML
    assert row.scripts == CHART_SCRIPTS


@pytest.mark.parametrize(
    "answer_html, answer_scripts, expected",
    [
        pytest.param(TABLE_INSTEAD_HTML, "", "", id="canvas-and-scripts-both-removed"),
        pytest.param(RETITLED_CHART_HTML, NEW_CHART_SCRIPTS, NEW_CHART_SCRIPTS, id="new-scripts"),
    ],
)
def test_an_edit_that_answers_its_own_scripts_is_honoured(
    graph_env, caplog, answer_html, answer_scripts, expected
):
    """Controls for I2: an answer that removes the canvas and the scripts together (the
    chart became a table) stores ``""``, and an answer with non-blank scripts of its
    own stores those. Neither logs the kept-scripts warning.

    Sabotage: keep the stored scripts whenever the answer's are blank (no canvas
    check), or whenever the row has scripts -> red."""
    caplog.set_level("WARNING", logger=nodes.logger.name)
    _seed_deck(graph_env, {0: _slide_html(0), 1: (CHART_HTML, CHART_SCRIPTS)})
    t = _turn(graph_env, _ops_out([_update(1, INSTRUCTION)]))

    built = _build(graph_env, t.merged, 1, handler=_chart_answer(answer_html, answer_scripts))

    assert "current_scripts" in built.calls[0], "precondition: an edit-mode build"
    record = built.updates["slides"]["vals"][1]
    assert record["html"] == answer_html
    assert record["scripts"] == expected
    assert _kept_scripts_warnings(caplog) == []


def test_a_plan_build_with_blank_scripts_stores_blank_scripts(graph_env, caplog):
    """Control for I2: plan mode is unchanged. An update with no instruction rebuilds
    the chart slide from its plan (no row read), and an answer with a canvas and blank
    scripts stores ``""`` even though the row holds scripts.

    Sabotage: apply the rule without the edit-mode condition -> the stored scripts."""
    caplog.set_level("WARNING", logger=nodes.logger.name)
    _seed_deck(graph_env, {0: _slide_html(0), 1: (CHART_HTML, CHART_SCRIPTS)})
    t = _turn(graph_env, _ops_out([_update(1, None)]))

    built = _build(graph_env, t.merged, 1, handler=_chart_answer(RETITLED_CHART_HTML, ""))

    _assert_plan_mode(built.calls[0])
    record = built.updates["slides"]["vals"][1]
    assert record["html"] == RETITLED_CHART_HTML
    assert record["scripts"] == ""
    assert _kept_scripts_warnings(caplog) == []


def test_a_regenerated_answer_that_keeps_the_canvas_keeps_the_stored_scripts(graph_env):
    """I2 on the other answer: the first answer is unsafe, so the gate's regenerate
    wins. Its HTML keeps the canvas and no answer carried scripts: the stored
    scripts are kept for it too."""
    _seed_deck(graph_env, {0: _slide_html(0), 1: (CHART_HTML, CHART_SCRIPTS)})
    t = _turn(graph_env, _ops_out([_update(1, INSTRUCTION)]))

    def unsafe_then_chart(payload):
        if payload.get("corrective_instruction") is None:
            return BuilderOutput(position=payload["position"], html=UNSAFE_HTML, scripts="")
        return BuilderOutput(position=payload["position"], html=RETITLED_CHART_HTML, scripts="")

    built = _build(graph_env, t.merged, 1, handler=unsafe_then_chart)

    assert len(built.calls) == 2, "the gate's one corrective regenerate must run"
    record = built.updates["slides"]["vals"][1]
    assert record["html"] == RETITLED_CHART_HTML
    assert record["scripts"] == CHART_SCRIPTS
