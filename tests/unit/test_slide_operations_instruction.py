"""An optional ``instruction`` on update operations (Ask Tellr, plan Task 1;
PLAN-CORRECTIONS C1-C3).

- ``SlideOperation.instruction: Optional[str] = Field(default=None, max_length=2000)``.
- ``OperationsResult.edits: tuple[tuple[int, str], ...] = ()``: one
  ``(new index, stripped instruction)`` per ``update`` whose instruction is non-blank
  after ``.strip()``, ascending by new index. The new index is where the updated slide
  lands in the composed deck, and it stays in ``rebuild``: ``edits`` is a subset of
  ``rebuild``.
- A blank or absent instruction adds nothing, and the update rebuilds from the plan
  exactly as before the field existed (Review Focus 2: a release whose architect prompt
  predates ``instruction``). An ``instruction`` on any other op is ignored. The field
  never adds, removes or changes an operation problem.
- Adding the field re-pins the architect's schema contract (C1). The superseded pair
  stays resolvable, so a release naming it composes against the current
  ``ArchitectOutput`` and its updates may carry an instruction; no other role's digest
  moves.

Deck notation is ``tests/unit/test_slide_operations.py``'s (C3): ``deck(n)`` is slides at
positions ``0..n-1`` with purpose ``s{p}``; any other token names a new
``SlideContent`` whose purpose is the token.
"""

from __future__ import annotations

import dataclasses

import pytest
from pydantic import ValidationError

from src.domain.skill_io import ArchitectOutput
from src.domain.slide_operations import (
    OperationProblems,
    OperationsResult,
    SlideOperation,
    apply_operations,
)
from tests.unit.test_slide_operations import (
    _expected_slides,
    _new_fields,
    assert_composed,
    deck,
    delete,
    insert,
    move,
    problems_of,
    replace,
    update,
)

# ---------------------------------------------------------------------------
# Builders and the whole-result assertion
# ---------------------------------------------------------------------------


def with_instruction(raw: dict, instruction) -> SlideOperation:
    """An operation as the architect's JSON carries it, with an ``instruction`` key.

    The guard makes sure the instruction reached the operation: without the field,
    pydantic drops the unknown key and every test below would run on a plain op.
    """
    op = SlideOperation.model_validate({**raw, "instruction": instruction})
    assert op.instruction == instruction
    return op


def instructed(position: int, name: str, instruction) -> SlideOperation:
    """An update of ``position`` to the new content ``name``, with an instruction."""
    return with_instruction(
        {"op": "update", "position": position, "slides": [_new_fields(name)]},
        instruction,
    )


def assert_result(result, tokens, *, layout, rebuild, deleted=(), moved=(), edits=()):
    """The whole result, problems-free: every slide, the four tuples, and ``edits``."""
    assert_composed(result, tokens, layout=layout, rebuild=rebuild, deleted=deleted, moved=moved)
    assert result.edits == edits
    # Every edit is a rebuilt slide that kept its persisted row, carrying a stripped,
    # non-blank instruction, ascending by new index.
    indices = [index for index, _ in result.edits]
    assert indices == sorted(set(indices))
    assert set(indices) <= set(result.rebuild)
    for index, text in result.edits:
        assert result.layout[index] is not None
        assert text and text == text.strip()


# ---------------------------------------------------------------------------
# An update with an instruction is an edit
# ---------------------------------------------------------------------------


def test_update_with_instruction_is_an_edit():
    result = apply_operations(deck(3), [instructed(1, "X", "  Shorten the title  ")])

    assert_result(
        result,
        ["s0", "X", "s2"],
        layout=(0, 1, 2),
        rebuild=(1,),
        edits=((1, "Shorten the title"),),
    )
    assert 1 in result.rebuild
    # The edit names the updated slide: its new content, on the row it came from.
    assert result.slides[1] == _expected_slides(["s0", "X"])[1]
    assert result.layout[1] == 1

    # The instruction adds the edit and changes nothing else.
    plain = apply_operations(deck(3), [update(1, "X")])
    assert dataclasses.replace(result, edits=()) == plain


def test_update_without_instruction_rebuilds():
    # The same update three ways: built in code, as JSON from a release whose
    # architect prompt predates the field (no key), and with an explicit null.
    raw = {"op": "update", "position": 1, "slides": [_new_fields("X")]}
    forms = [
        update(1, "X"),
        SlideOperation.model_validate(raw),
        SlideOperation.model_validate({**raw, "instruction": None}),
    ]
    for op in forms:
        assert op.instruction is None
        assert_result(
            apply_operations(deck(4), [op]),
            ["s0", "X", "s2", "s3"],
            layout=(0, 1, 2, 3),
            rebuild=(1,),
            edits=(),
        )

    # A mixed edit without instructions rebuilds and lays out as it always has.
    assert_result(
        apply_operations(deck(4), [insert(-1, "A"), delete(0), update(2, "X")]),
        ["A", "s1", "X", "s3"],
        layout=(None, 1, 2, 3),
        rebuild=(0, 2),
        deleted=(0,),
        edits=(),
    )

    # The identity has no edits either.
    assert_result(
        apply_operations(deck(3), []),
        ["s0", "s1", "s2"],
        layout=(0, 1, 2),
        rebuild=(),
        edits=(),
    )


@pytest.mark.parametrize(
    "blank",
    [
        pytest.param("   ", id="spaces"),
        pytest.param("", id="empty"),
        pytest.param("\t\n  \r\n", id="whitespace-mix"),
    ],
)
def test_blank_instruction_is_no_edit(blank):
    result = apply_operations(deck(3), [instructed(1, "X", blank)])

    # A blank instruction is an ordinary update: rebuilt from the plan, no edit.
    assert_result(result, ["s0", "X", "s2"], layout=(0, 1, 2), rebuild=(1,), edits=())
    assert result == apply_operations(deck(3), [update(1, "X")])


# ---------------------------------------------------------------------------
# An instruction on any other op is ignored
# ---------------------------------------------------------------------------


def test_instruction_on_insert_is_ignored():
    op = with_instruction(
        {"op": "insert", "after_position": 0, "slides": [_new_fields("A")]},
        "Make the new slide a chart",
    )
    result = apply_operations(deck(3), [op])

    # The inserted slide is rebuilt (index 1), but it is not an edit, and no problem.
    assert_result(result, ["s0", "A", "s1", "s2"], layout=(0, None, 1, 2), rebuild=(1,), edits=())
    assert result == apply_operations(deck(3), [insert(0, "A")])


@pytest.mark.parametrize(
    "raw, plain, expected",
    [
        pytest.param(
            {"op": "delete", "position": 1},
            delete(1),
            dict(tokens=["s0", "s2"], layout=(0, 2), rebuild=(), deleted=(1,)),
            id="delete",
        ),
        pytest.param(
            {
                "op": "replace",
                "position": 1,
                "slides": [_new_fields("P"), _new_fields("Q")],
            },
            replace(1, "P", "Q"),
            dict(
                tokens=["s0", "P", "Q", "s2"],
                layout=(0, 1, None, 2),
                rebuild=(1, 2),
            ),
            id="replace",
        ),
        pytest.param(
            {"op": "move", "position": 0, "after_position": 2},
            move(0, 2),
            dict(tokens=["s1", "s2", "s0"], layout=(1, 2, 0), rebuild=(), moved=(0,)),
            id="move",
        ),
    ],
)
def test_instruction_on_other_ops_is_ignored(raw, plain, expected):
    result = apply_operations(deck(3), [with_instruction(raw, "Tighten the wording")])

    tuples = {name: value for name, value in expected.items() if name != "tokens"}
    assert_result(result, expected["tokens"], **tuples, edits=())
    assert result == apply_operations(deck(3), [plain])


def test_instruction_never_changes_problems():
    # Faulty operations report exactly the problems they report without an instruction.
    two_slides = with_instruction(
        {
            "op": "update",
            "position": 1,
            "slides": [_new_fields("X"), _new_fields("Y")],
        },
        "Shorten the title",
    )
    unknown = instructed(9, "Z", "Make it blue")
    without = [
        SlideOperation.model_validate(op.model_dump(exclude={"instruction"}))
        for op in (two_slides, unknown)
    ]

    result = apply_operations(deck(3), [two_slides, unknown])
    assert isinstance(result, OperationProblems)
    assert problems_of(result) == [
        ("update_needs_one_slide", (1,)),
        ("unknown_slide", (9,)),
    ]
    assert result == apply_operations(deck(3), without)


# ---------------------------------------------------------------------------
# The edit's index is its place in the composed deck
# ---------------------------------------------------------------------------


def test_edit_index_follows_layout():
    result = apply_operations(deck(3), [delete(0), instructed(2, "X", "Make it blue")])

    assert_result(
        result,
        ["s1", "X"],
        layout=(1, 2),
        rebuild=(1,),
        deleted=(0,),
        edits=((1, "Make it blue"),),
    )
    # The new index (1), not the persisted position (2): that is where X now is.
    assert result.slides[1] == _expected_slides(["s1", "X"])[1]
    assert result.layout[1] == 2


def test_edits_ascend_by_new_index():
    # Inserts, a replace, a delete and a move shift both edited slides; the two
    # instructed updates are listed in reverse order, and a plain update is rebuilt
    # but is not an edit.
    operations = [
        insert(-1, "A"),
        replace(1, "P", "Q"),
        delete(2),
        move(5, 0),
        instructed(4, "Y", "  second  "),
        instructed(0, "X", "first"),
        update(3, "Z"),
    ]
    result = apply_operations(deck(6), operations)

    assert_result(
        result,
        ["A", "X", "s5", "P", "Q", "Z", "Y"],
        layout=(None, 0, 5, 1, None, 3, 4),
        rebuild=(0, 1, 3, 4, 5, 6),
        deleted=(2,),
        moved=(5,),
        edits=((1, "first"), (6, "second")),
    )
    # Each edit lands on its own updated slide and the row it was persisted at.
    expected = _expected_slides(["A", "X", "s5", "P", "Q", "Z", "Y"])
    assert [(result.slides[i], result.layout[i]) for i, _ in result.edits] == [
        (expected[1], 0),
        (expected[6], 4),
    ]


# ---------------------------------------------------------------------------
# The field itself
# ---------------------------------------------------------------------------


def test_instruction_max_length():
    raw = {"op": "update", "position": 1, "slides": [_new_fields("X")]}

    # 2000 characters is accepted, kept, and is an edit.
    longest = "x" * 2000
    op = SlideOperation.model_validate({**raw, "instruction": longest})
    assert op.instruction == longest
    assert apply_operations(deck(3), [op]).edits == ((1, longest),)

    # 2001 characters is a pydantic error on the instruction, built either way.
    too_long = "x" * 2001
    for build in (
        lambda: SlideOperation.model_validate({**raw, "instruction": too_long}),
        lambda: SlideOperation(op="update", position=1, instruction=too_long),
    ):
        with pytest.raises(ValidationError) as excinfo:
            build()
        errors = excinfo.value.errors()
        assert [(e["loc"], e["type"]) for e in errors] == [(("instruction",), "string_too_long")]


def test_instruction_round_trips():
    op = instructed(1, "X", "Shorten the title")
    dumped = op.model_dump(mode="json")
    assert dumped["instruction"] == "Shorten the title"
    assert SlideOperation.model_validate(dumped) == op

    # Every operation dumps the field, null when unset.
    assert delete(1).model_dump(mode="json") == {
        "op": "delete",
        "position": 1,
        "after_position": None,
        "slides": None,
        "instruction": None,
    }

    # A result built without edits has none.
    assert OperationsResult(slides=(), layout=(), rebuild=(), deleted=(), moved=()).edits == ()


# ---------------------------------------------------------------------------
# The architect schema contract (C1)
# ---------------------------------------------------------------------------

# The architect digests live before this change. Written as literals, never imported.
SUPERSEDED_ARCHITECT_V1 = "ba70181315fea46e5eed33f7afefbce3d60ea6ce2e98c7cf655a7c5a4a2ad7ab"
SUPERSEDED_ARCHITECT_V2 = "0db6fdaf0cec0c6dd2d1b0442c76eb3e41ff54834dd9975e7553a33d37480725"
# The architect digests already historical before this change; they must stay.
EARLIER_HISTORICAL_ARCHITECT = (
    (1, "a03440e5a8578cf3ced4fd1e83219466ccb0abb5f3d7b04f7836fefd4423fafd"),
    (2, "a03aefb1735275226fe58c2edd04605e7f4126710c7023caf0e676126fbf4122"),
    (1, "9704af4e9213f942104f449f09b66e41461cc774c7bfdd47e8c86a25b53b6285"),
    (2, "39ed9e91b3640ded4f2859c074db3d6a8f24c14dff49f7011e590b7473956da9"),
    (1, "9f090efe370a30b17779dcae11125b3645cb16153f2ef5c2dd234bf7c5f6970e"),
    (2, "9d83be8d41cae5550012e7a32c83f126ce38fb70965c46f749f53c8032102132"),
)

# Every other role's live digests, copied verbatim from the registry before this change.
OTHER_ROLES_V1 = {
    "data_analyst": "610545fe1d094f2544a5c602c2ebb45f542b813bf47e347e96ba7e22a6bfc281",
    "builder": "fc4bd6a9020b228a79cc0d933066478225947605916e05bd6f44ba7eccc82387",
    "build_reviewer": "50963d37738f8c97b12caa7688d282d3174a1e0c5e3606c8ec7a73c5ae50c70d",
    "fixer": "7a4e984c602d16ea73c2f5f3f26ac385c440527001fa14b1cfb5c1245de12297",
    "fix_reviewer": "31ff0a6d02cefb7db4cd2c499b4e7905fdadcda789c658e1c7605cdde01020df",
    "deck_reviewer": "56c7ce141e07a70fc2c57f614e915ebb9e3914d24b3c11057401c4cc1c637467",
}
OTHER_ROLES_V2 = {
    "data_analyst": "0543006dd98d1d84dc72c1f9b918a97daa93a3020d31e3557b2af8a91715b6c5",
    "builder": "65f29cb9774f96f131dba7dfe48ff04b8775dc0960f95a3c6efc19f326ba6aad",
    "build_reviewer": "20f69d5e65e0b94d4401b0645d16f8b238acd8b4571f9ce184b9d7d9956fc6b1",
    "fixer": "a77a9896705534109179e75a542eec212dbb25fd78582dff256d6b6c976a6143",
    "fix_reviewer": "bbe6bf025d5c2e5dcbe1c23db029caff425890602f7e3819c6472c46e7fdfd99",
    "deck_reviewer": "c466043b24678ceef8c80d3707f7e80672275415a8b1c0e4385f94bfea7104d3",
}


def test_superseded_architect_digests_resolve():
    # Imported here, not at the top: the registry checks its pins at import, so a
    # missing re-pin fails this test alone rather than every test in the file.
    from src.services.agent_schema_registry import (
        HISTORICAL_SCHEMA_CONTRACT_BUNDLES,
        SCHEMA_CONTRACT_BUNDLES,
        V1_SCHEMA_IDENTITIES,
        V2_SCHEMA_IDENTITIES,
        AgentSchemaRegistry,
    )
    from src.services.agent_schema_types import SchemaContractIdentity, SchemaOverlay

    live = {
        1: V1_SCHEMA_IDENTITIES["architect"].digest,
        2: V2_SCHEMA_IDENTITIES["architect"].digest,
    }
    # The contract really was re-pinned: the live digests are new ones.
    assert live[1] != SUPERSEDED_ARCHITECT_V1
    assert live[2] != SUPERSEDED_ARCHITECT_V2

    registry = AgentSchemaRegistry()  # raises unless the live pins are the calculated material

    # A model answer from an edit: one update with an instruction, one without the key.
    edit_output = {
        "intent": "edit",
        "message": "m",
        "operations": [
            {
                "op": "update",
                "position": 1,
                "slides": [_new_fields("X")],
                "instruction": "Shorten the title",
            },
            {"op": "update", "position": 2, "slides": [_new_fields("Y")]},
        ],
    }

    retained = ((1, SUPERSEDED_ARCHITECT_V1), (2, SUPERSEDED_ARCHITECT_V2))
    for version, digest in retained + EARLIER_HISTORICAL_ARCHITECT:
        assert digest not in live.values()
        key = ("architect", version, digest)
        assert key in HISTORICAL_SCHEMA_CONTRACT_BUNDLES, (
            f"architect v{version} digest {digest} is not retained"
        )
        bundle = HISTORICAL_SCHEMA_CONTRACT_BUNDLES[key]
        identity = SchemaContractIdentity("architect", version, digest)
        assert bundle.identity == identity
        assert bundle.canonical_model is ArchitectOutput
        live_bundle = SCHEMA_CONTRACT_BUNDLES[("architect", version)]
        assert bundle.optional_fields == live_bundle.optional_fields

        # A release naming the superseded digest still composes against the current
        # model, so its updates may carry an instruction, and may leave it out.
        assert registry.identity_for("architect", version) != identity
        composed = registry.compose("architect", identity, SchemaOverlay())
        assert composed.canonical_model is ArchitectOutput
        output = registry.validate_output(composed, edit_output).canonical_output
        assert [op.instruction for op in output.operations] == ["Shorten the title", None]
        result = apply_operations(deck(3), output.operations)
        assert_result(
            result,
            ["s0", "X", "Y"],
            layout=(0, 1, 2),
            rebuild=(1, 2),
            edits=((1, "Shorten the title"),),
        )

    # No other role's live digest moved, and none of theirs was superseded.
    assert set(V1_SCHEMA_IDENTITIES) == {"architect", *OTHER_ROLES_V1}
    assert set(V2_SCHEMA_IDENTITIES) == {"architect", *OTHER_ROLES_V2}
    assert {role: V1_SCHEMA_IDENTITIES[role].digest for role in OTHER_ROLES_V1} == OTHER_ROLES_V1
    assert {role: V2_SCHEMA_IDENTITIES[role].digest for role in OTHER_ROLES_V2} == OTHER_ROLES_V2
    assert {role for role, _, _ in HISTORICAL_SCHEMA_CONTRACT_BUNDLES} == {"architect"}
