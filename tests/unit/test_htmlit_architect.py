# ruff: noqa: F811 — the conftest_graph fixture is imported, then requested by name.
"""The architect on an html-it deck (Task 5; spec "The architect on an html-it deck").

This module's name contains ``htmlit``, so the autouse fixture in ``tests/conftest.py``
(Ruling R1) leaves the real ``htmlit_deck.session_kind`` in place here. The node does not
read the kind itself: it reads the turn-scoped ``htmlit_deck`` state key (Task 4).

What is pinned:

* ``htmlit_deck.architect_view`` builds the whole ``DeckSpec`` the spec's table names, for
  all four fixture stories and for a minimal story (Review Focus 2).
* In html-it mode the payload describes the deck as it is on screen: the in-memory view as
  ``current_deck_spec``, the topic count as ``committed_slide_count``, positions ``0..n-1``,
  no stage slide, and an empty design-system library.
* ``_plan_answer(htmlit=True)`` never refuses, so the node never asks again.
* The ``generate_image`` tool is not bound.
* Build and edit return through the one early return: ``deck_spec`` (a ``DeckSpec``, with
  the code-owned Genie figures), ``htmlit_changes`` on an edit, one say, and no slide row,
  deck-level write, title or brand write, or build-or-edit say.
* A pasted story makes no model call.
* A read error from ``htmlit_deck.load`` fails the turn (fail closed).
* A slides deck is unchanged, and never sees the html-it row in its library.

The harness (``architect_harness``) is built on ``graph_env``. It patches
``src.core.database.get_db_session`` to the graph_env factory (``htmlit_deck`` imports it
lazily from there), wraps ``nodes._say_architect_message``, ``nodes._ImageToolPass`` and
``nodes.write_deck_level_columns`` with recorders that delegate to the real functions, and
wraps ``htmlit_deck.load``, ``htmlit_deck.htmlit_design_system_id`` and
``htmlit_deck.story_in_message`` with call counters. It never creates a module attribute
that does not already exist.
"""

from __future__ import annotations

import copy
import inspect
import json
import pathlib
import queue
import sys
from types import SimpleNamespace
from typing import Any, Dict, List, Optional

import pytest

from src.api.schemas.streaming import StreamEventType
from src.database.models.design_system import DesignSystem
from src.domain.deck_spec import (
    DeckSpec,
    DesignContractRef,
    ResolvedData,
    ResolvedFigure,
    SlideSpec,
)
from src.domain.skill_io import ArchitectOutput
from src.domain.slide_numbering import architect_slide_payload
from src.services import htmlit_deck
from src.services.graph import nodes
from src.services.graph.event_emitter import set_event_emitter
from src.services.graph.state import scoped, scoped_vals
from tests.unit.test_htmlit_storage import write_story_row
from tests.unit.conftest_graph import (  # noqa: F401 — graph_env is a fixture
    _fake_db,
    architect_build,
    graph_env,
    make_spec,
)

FIX = pathlib.Path(__file__).parent / "fixtures" / "htmlit_stories"
STORIES = ["demo_example.json", "pov_example.json", "prototype_tested.json", "no_whole_say.json"]
TURN = "turn-1"  # graph_env.state()'s turn_id
PASTED_SAY = "Building the deck from the story you gave."
IMAGE_TOOL = "generate_image"
#: The keys every architect return carries (nodes.py, the ``updates`` dict).
BASE_KEYS = {"architect_intent", "architect_message", "target_positions", "fix_target", "error_state"}


def _story(name: str) -> dict:
    return json.loads((FIX / name).read_text())


def _expected_view(story: dict, ds_id: int) -> DeckSpec:
    """The spec's table, field by field, built independently of ``architect_view``."""
    ts = htmlit_deck.topics(story)
    deck = story.get("deck") or {}
    return DeckSpec(
        title=story["title"],
        audience=story["audience"],
        purpose=story["decision"],
        argument=deck.get("headline") or story["title"],
        call_to_action=story["next_step"],
        narrative_arc=[t.label for t in ts],
        design_contract=DesignContractRef(design_system_id=ds_id),
        resolved_data=ResolvedData(
            synthesis="",
            figures=[
                ResolvedFigure(key=k["label"], value=k["value"], source=k.get("source") or "html-it story")
                for k in (story.get("key_numbers") or [])
            ],
            gaps=[],
        ),
        slides=[
            SlideSpec(
                position=i,
                purpose=t.label,
                content_brief=t.whole_say or t.settled_say or "",
                assumes="",
                hands_off="",
                data_references=[],
            )
            for i, t in enumerate(ts)
        ],
    )


# ---------------------------------------------------------------------------
# The harness
# ---------------------------------------------------------------------------


def _build_or_edit_say_lines() -> range:
    """The source lines of the build-or-edit say in ``architect_node`` (spec: ``:5437``).

    Found by its one distinguishing argument, ``_generated_images_reply_metadata(turn_generated,
    spec)``, so line drift does not matter. Exactly one such call must exist."""
    fn = inspect.unwrap(nodes.architect_node)
    lines, start = inspect.getsourcelines(fn)
    marker = "metadata=_generated_images_reply_metadata(turn_generated, spec)"
    hits = [i for i, line in enumerate(lines) if marker in line]
    assert len(hits) == 1, f"expected one build-or-edit say in architect_node, found {len(hits)}"
    i = hits[0]
    first = next(j for j in range(i, -1, -1) if "_say_architect_message(" in lines[j])
    last = next(j for j in range(i, len(lines)) if lines[j].strip() == ")")
    return range(start + first, start + last + 1)


@pytest.fixture
def architect_harness(graph_env, monkeypatch):
    env = graph_env
    monkeypatch.setattr("src.core.database.get_db_session", _fake_db(env.factory))
    say_lines = _build_or_edit_say_lines()
    arch_code = inspect.unwrap(nodes.architect_node).__code__

    def run(
        *,
        htmlit: bool,
        story: Optional[str] = None,
        message: str = "Make me a deck about leakage",
        answer: Any = None,
        image_generation_available: bool = False,
        genie_figures: Optional[List[dict]] = None,
        stage_slide: Optional[dict] = None,
        seed_slides_deck: Optional[int] = None,
        load_raises: Optional[BaseException] = None,
    ) -> SimpleNamespace:
        story_dict = _story(story) if story else None
        if story_dict is not None:
            write_story_row(env.session_id, story_dict)
        if seed_slides_deck is not None:
            from src.api.services.deck_level_writer import write_deck_level_columns

            env.seed_slides([f"<div class='slide'>seeded {p}</div>" for p in range(seed_slides_deck)])
            write_deck_level_columns(
                env.session_id, deck_spec=make_spec(tuple(range(seed_slides_deck))).to_json()
            )

        out = _answer(answer)
        env.skills.set("architect", out)

        rec: Dict[str, Any] = {
            "say": [],
            "build_or_edit_say": 0,
            "deck_writes": [],
            "image_passes": 0,
            "toolsets": [],
            "load": 0,
            "ds_id": 0,
            "story_in_message": 0,
        }

        real_say = nodes._say_architect_message

        def say_spy(state, message, intent, *, metadata=None):
            caller = sys._getframe(1)
            if caller.f_code is arch_code and caller.f_lineno in say_lines:
                rec["build_or_edit_say"] += 1
            rec["say"].append((message, intent))
            return real_say(state, message, intent, metadata=metadata)

        monkeypatch.setattr(nodes, "_say_architect_message", say_spy)

        real_deck_write = nodes.write_deck_level_columns

        def deck_write_spy(*args, **kwargs):
            rec["deck_writes"].append(kwargs)
            return real_deck_write(*args, **kwargs)

        monkeypatch.setattr(nodes, "write_deck_level_columns", deck_write_spy)

        real_pass = nodes._ImageToolPass

        class RecordingImageToolPass(real_pass):
            def __init__(self, *a, **k):
                rec["image_passes"] += 1
                super().__init__(*a, **k)

        monkeypatch.setattr(nodes, "_ImageToolPass", RecordingImageToolPass)
        monkeypatch.setattr(nodes, "_image_generation_available", lambda: image_generation_available)

        real_run = env.skills.run

        def run_spy(name, graph_release_id, payload, assembly_context):
            toolset = getattr(assembly_context, "toolset", None)
            rec["toolsets"].append(
                [getattr(t, "name", None) for t in (toolset.tools if toolset is not None else ())]
            )
            return real_run(name, graph_release_id, payload, assembly_context)

        monkeypatch.setattr(env.skills, "run", run_spy)

        real_load = htmlit_deck.load

        def load_spy(session_id):
            rec["load"] += 1
            if load_raises is not None:
                raise load_raises
            return real_load(session_id)

        monkeypatch.setattr(htmlit_deck, "load", load_spy)

        real_ds_id = htmlit_deck.htmlit_design_system_id

        def ds_id_spy(*a, **k):
            rec["ds_id"] += 1
            return real_ds_id(*a, **k)

        monkeypatch.setattr(htmlit_deck, "htmlit_design_system_id", ds_id_spy)

        real_pasted = htmlit_deck.story_in_message

        def pasted_spy(m):
            rec["story_in_message"] += 1
            return real_pasted(m)

        monkeypatch.setattr(htmlit_deck, "story_in_message", pasted_spy)

        overrides: Dict[str, Any] = {
            "architect_message": message,
            "htmlit_deck": scoped(TURN, htmlit),
            "user_request": scoped(TURN, message),
        }
        if genie_figures is not None:
            overrides["analyst_figures"] = scoped(TURN, genie_figures)
        if stage_slide is not None:
            overrides["stage_slide"] = scoped(TURN, stage_slide)
        state = env.state(**overrides)

        rows_before = {r.id for r in env.rows()}
        messages_before = len(env.messages())
        calls_before = len(env.skills.calls_for("architect"))
        emitter: queue.Queue = queue.Queue()
        set_event_emitter(emitter)
        try:
            updates = nodes.architect_node(state)
        finally:
            set_event_emitter(None)
            # The test's own calls after the run must not count as the node's.
            monkeypatch.setattr(htmlit_deck, "load", real_load)
            monkeypatch.setattr(htmlit_deck, "htmlit_design_system_id", real_ds_id)
            monkeypatch.setattr(htmlit_deck, "story_in_message", real_pasted)
        events = []
        while not emitter.empty():
            events.append(emitter.get_nowait())
        rows_after = env.rows()
        new_messages = env.messages()[messages_before:]
        calls = env.skills.calls_for("architect")[calls_before:]
        assistant = [m for m in new_messages if m["role"] == "assistant"]
        return SimpleNamespace(
            env=env,
            story=story_dict,
            answer=out,
            state=state,
            updates=updates,
            state_after={**state, **updates},
            payload=calls[0]["payload"] if calls else None,
            payloads=[c["payload"] for c in calls],
            model_calls=len(calls),
            image_pass_constructed=rec["image_passes"],
            image_tool_bound=any(IMAGE_TOOL in names for names in rec["toolsets"]),
            said=[m["content"] for m in assistant],
            say_calls=len(assistant),
            architect_says=rec["say"],
            build_or_edit_say_calls=rec["build_or_edit_say"],
            assistant_events=[e.content for e in events if e.type == StreamEventType.ASSISTANT],
            session_slides_written=len([r for r in rows_after if r.id not in rows_before]),
            session_slides_after=len(rows_after),
            write_deck_level_columns_calls=len(rec["deck_writes"]),
            deck_row_after=env.deck_row(),
            htmlit_load_calls=rec["load"],
            htmlit_ds_id_calls=rec["ds_id"],
            story_in_message_calls=rec["story_in_message"],
            went_through_full_build_path=(
                rec["build_or_edit_say"] == 1
                and len(rec["deck_writes"]) == 1
                and "title" in updates
                and isinstance(updates.get("deck_spec"), DeckSpec)
            ),
        )

    return run


def _answer(answer: Any) -> ArchitectOutput:
    """An ``ArchitectOutput`` from the shorthand the tests use.

    No answer is a discussion. A build without a ``deck_spec`` gets ``make_spec()``
    through ``architect_build``, as the existing architect tests build one."""
    if isinstance(answer, ArchitectOutput):
        return answer
    if answer is None:
        return ArchitectOutput(intent="discuss", message="Happy to talk it through.")
    fields = copy.deepcopy(answer)
    intent = fields.pop("intent")
    message = fields.pop("message", f"Stub {intent} answer.")
    if intent == "build" and "deck_spec" not in fields:
        return architect_build(make_spec(), message=message)
    return ArchitectOutput(intent=intent, message=message, **fields)


def _htmlit_row_id(env) -> Optional[int]:
    db = env.factory()
    try:
        row = (
            db.query(DesignSystem.id)
            .filter(DesignSystem.created_by == "system:htmlit", DesignSystem.is_active.is_(True))
            .first()
        )
        return row[0] if row else None
    finally:
        db.close()


# ---------------------------------------------------------------------------
# architect_view
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("name", STORIES)
def test_architect_view_validates_and_mirrors_the_topics(name):
    story = _story(name)
    spec = htmlit_deck.architect_view(story, 7)
    assert isinstance(spec, DeckSpec)
    DeckSpec.model_validate(spec.model_dump())
    topics = htmlit_deck.topics(story)
    assert len(topics) > 0
    assert [s.position for s in spec.slides] == list(range(len(topics)))
    assert [s.purpose for s in spec.slides] == [t.label for t in topics]
    assert [s.content_brief for s in spec.slides] == [t.whole_say or t.settled_say or "" for t in topics]
    assert spec.narrative_arc == [t.label for t in topics]
    assert spec.design_contract.design_system_id == 7
    assert spec.title == story["title"] and spec.call_to_action == story["next_step"]
    # The whole spec, every field, against the spec's table.
    assert spec.model_dump() == _expected_view(story, 7).model_dump()


def test_architect_view_of_a_minimal_story():
    """Review Focus 2: only the schema's required fields, no key numbers and no deck block."""
    story = _story("pov_example.json")
    story.pop("key_numbers", None)
    story.pop("deck", None)
    assert htmlit_deck.check_story(story).ok
    spec = htmlit_deck.architect_view(story, 7)
    DeckSpec.model_validate(spec.model_dump())
    assert spec.resolved_data.figures == []
    assert spec.argument == story["title"]
    assert len(spec.slides) == htmlit_deck.topic_count(story) > 0
    assert spec.model_dump() == _expected_view(story, 7).model_dump()


def test_the_deck_headline_is_the_argument():
    """The spec's table: ``argument`` is ``deck.headline`` when the story has one. No fixture
    story sets it, so without this test only the title fallback is exercised."""
    story = _story("pov_example.json")
    story["deck"]["headline"] = "Stop the leak before it reaches the forecast"
    assert story["deck"]["headline"] != story["title"]
    assert htmlit_deck.check_story(story).ok
    spec = htmlit_deck.architect_view(story, 7)
    assert spec.argument == "Stop the leak before it reaches the forecast"
    assert spec.title == story["title"]


def test_a_key_number_without_a_source_is_attributed_to_the_story():
    story = _story("demo_example.json")
    first = next(k for k in story["key_numbers"] if not k.get("source"))
    spec = htmlit_deck.architect_view(story, 7)
    fig = next(f for f in spec.resolved_data.figures if f.key == first["label"])
    assert fig.value == first["value"] and fig.source == "html-it story"


def test_a_key_number_with_a_source_keeps_it():
    story = _story("pov_example.json")
    sourced = [k for k in story["key_numbers"] if k.get("source")]
    assert sourced
    spec = htmlit_deck.architect_view(story, 7)
    assert [(f.key, f.value, f.source) for f in spec.resolved_data.figures] == [
        (k["label"], k["value"], k["source"]) for k in story["key_numbers"]
    ]


# ---------------------------------------------------------------------------
# What the model sees on an html-it deck
# ---------------------------------------------------------------------------


def test_topic_three_resolves_to_position_two(architect_harness):
    # A stage snapshot with no slide id would resolve by number on a slides deck;
    # the html-it deck has no Tellr stage, so it must still be null.
    run = architect_harness(
        htmlit=True,
        story="pov_example.json",
        message="Change topic 3 to lead with cost",
        stage_slide={"slide_number": 2},
    )
    payload = run.payload
    n = htmlit_deck.topic_count(run.story)
    ds_id = htmlit_deck.htmlit_design_system_id()
    assert ds_id is not None and ds_id == _htmlit_row_id(run.env)
    assert payload["committed_slide_count"] == n
    assert payload["slide_numbering"] == [{"slide_number": i + 1, "position": i} for i in range(n)]
    assert payload["stage_slide"] is None
    assert payload["design_system_library"] == []
    assert payload["current_deck_spec"] == htmlit_deck.architect_view(run.story, ds_id).model_dump()
    # "topic 3" is the third topic: number 3 is position 2, and its headline is there.
    third = htmlit_deck.topics(run.story)[2]
    assert payload["current_deck_spec"]["slides"][2]["position"] == 2
    assert payload["current_deck_spec"]["slides"][2]["purpose"] == third.label
    json.dumps(payload)  # the runtime serialises it


def test_slide_three_is_resolved_to_position_two(architect_harness):
    """The resolver (``slide_numbering.resolve_slide_references``) reads "slide N"; on an
    html-it deck it runs over the topics' positions."""
    run = architect_harness(htmlit=True, story="pov_example.json", message="Change slide 3 to lead with cost")
    assert run.payload["slide_references"] == [
        {"text": "slide 3", "slide_numbers": [3], "positions": [2], "out_of_range": []}
    ]


# ---------------------------------------------------------------------------
# Planning never refuses, so no ask-again
# ---------------------------------------------------------------------------

OUT_OF_RANGE_EDIT = {
    "intent": "edit",
    "target_positions": [99],
    "operations": [{"op": "delete", "position": 99}],
}


def test_plan_answer_never_refuses_in_htmlit_mode(architect_harness):
    run = architect_harness(htmlit=True, story="pov_example.json", answer=OUT_OF_RANGE_EDIT)
    assert run.model_calls == 1  # no ask-again
    assert run.updates["architect_intent"] == "edit"
    assert run.updates["error_state"] is None
    assert run.said == [run.answer.message]
    assert scoped_vals(run.state_after, "htmlit_changes") == {
        "target_positions": [99],
        "operations": [{"op": "delete", "position": 99}],
        "deck_changes": None,
    }


def test_control_a_slides_deck_asks_again_for_the_same_answer(architect_harness):
    """Control: the same answer on a slides deck of the same size is refused as retryable
    and the node asks again, so the html-it test's single call is not vacuous."""
    n = htmlit_deck.topic_count(_story("pov_example.json"))
    run = architect_harness(htmlit=False, seed_slides_deck=n, answer=OUT_OF_RANGE_EDIT)
    assert run.model_calls == 2
    assert "rejected_edit" in run.payloads[1]


def _plan(env, htmlit_kwargs: dict):
    n = 9
    out = _answer(OUT_OF_RANGE_EDIT)
    slide_payload = architect_slide_payload([], "edit", range(n), stage_slide=None, slide_rows=[])
    return nodes._plan_answer(
        env.state(),
        out,
        describe_only=False,
        inbound_contract=None,
        prior_spec=make_spec(tuple(range(n))),
        committed_rows=[],
        committed_positions=set(range(n)),
        brand=nodes._resolve_brand(None),
        slide_payload=slide_payload,
        **htmlit_kwargs,
    ), out


def test_plan_answer_with_htmlit_returns_the_answer_unplanned(graph_env):
    planned, out = _plan(graph_env, {"htmlit": True})
    assert planned.refusal is None
    assert planned.intent == "edit"
    assert planned.message == out.message
    assert planned.plan is None and planned.alignment is None
    assert planned.spec is out.deck_spec
    assert planned.out is out


def test_control_plan_answer_without_htmlit_refuses_the_same_answer(graph_env):
    planned, _ = _plan(graph_env, {})
    assert planned.refusal is not None
    assert planned.refusal["code"] == "edit_operations_rejected"


# ---------------------------------------------------------------------------
# The image tool
# ---------------------------------------------------------------------------


def test_the_image_tool_is_not_bound(architect_harness):
    run = architect_harness(htmlit=True, story="pov_example.json", image_generation_available=True)
    assert run.model_calls == 1
    assert run.image_tool_bound is False
    assert run.image_pass_constructed == 0
    assert "generated_images" not in run.updates and "image_tool_usage" not in run.updates


def test_control_a_slides_deck_binds_the_image_tool(architect_harness):
    run = architect_harness(htmlit=False, image_generation_available=True)
    assert run.image_pass_constructed == 1
    assert run.image_tool_bound is True


# ---------------------------------------------------------------------------
# Edit and build return early
# ---------------------------------------------------------------------------


def test_an_edit_reaches_the_story_writer_with_no_slide_or_deck_writes(architect_harness):
    run = architect_harness(
        htmlit=True,
        story="pov_example.json",
        answer={
            "intent": "edit",
            "target_positions": [2],
            "operations": [{"op": "insert", "position": 1}],
            "deck_changes": {"title": "New"},
        },
    )
    assert run.model_calls == 1
    changes = scoped_vals(run.state_after, "htmlit_changes")
    assert changes == {
        "target_positions": [2],
        "operations": [{"op": "insert", "position": 1}],
        "deck_changes": {"title": "New"},
    }
    assert run.updates["htmlit_changes"]["turn"] == TURN
    assert run.session_slides_written == 0 and run.session_slides_after == 0
    assert run.write_deck_level_columns_calls == 0
    assert run.deck_row_after is None
    assert "title" not in run.updates and "brand" not in run.updates
    # The whole return: no brand, style, title or image key, nothing beyond the early return.
    assert set(run.updates) == BASE_KEYS | {"deck_spec", "htmlit_changes"}
    assert run.updates["architect_intent"] == "edit"
    assert run.updates["target_positions"] is None
    assert run.updates["error_state"] is None
    assert run.build_or_edit_say_calls == 0  # the build-or-edit say (spec: ``:5437``)
    assert run.say_calls == 1  # the one early-return say
    assert run.said == [run.answer.message]
    assert run.assistant_events == [run.answer.message]
    # An edit with no spec of its own carries the in-memory view.
    spec = run.updates["deck_spec"]
    assert isinstance(spec, DeckSpec)
    ds_id = htmlit_deck.htmlit_design_system_id()
    assert spec.model_dump() == htmlit_deck.architect_view(run.story, ds_id).model_dump()


GENIE = {"key": "Churn", "value": "4%", "source": "Genie One"}


def test_a_build_puts_the_answer_spec_with_genie_figures(architect_harness):
    # The model retyped the Genie figure; the code-owned value must win.
    answer_spec = make_spec().model_copy(
        update={
            "resolved_data": ResolvedData(
                synthesis="Stub synthesis",
                figures=[ResolvedFigure(key="Churn", value="5%", source="Genie One")],
                gaps=[],
            )
        }
    )
    answer = architect_build(answer_spec, message="Building your deck.")
    run = architect_harness(htmlit=True, story=None, answer=answer, genie_figures=[GENIE])
    assert run.model_calls == 1
    # No story yet: no current spec and no topics, as on a first slides build.
    assert run.payload["current_deck_spec"] is None
    assert run.payload["committed_slide_count"] == 0
    assert run.payload["design_system_library"] == []
    spec = run.updates["deck_spec"]
    assert isinstance(spec, DeckSpec)  # GraphState.deck_spec is Optional[DeckSpec]
    assert any(f.key == "Churn" for f in spec.resolved_data.figures)
    expected = answer_spec.model_copy(
        update={
            "resolved_data": answer_spec.resolved_data.model_copy(
                update={"figures": [ResolvedFigure(**GENIE)]}
            )
        }
    )
    assert spec.model_dump() == expected.model_dump()
    assert set(run.updates) == BASE_KEYS | {"deck_spec"}
    assert run.updates["architect_intent"] == "build"
    assert run.build_or_edit_say_calls == 0
    assert run.said == ["Building your deck."]
    assert run.write_deck_level_columns_calls == 0
    assert run.session_slides_written == 0


def test_a_build_on_an_existing_story_keeps_the_answer_spec(architect_harness):
    answer = architect_build(make_spec((0, 1)), message="Rebuilding.")
    run = architect_harness(htmlit=True, story="demo_example.json", answer=answer)
    assert run.updates["deck_spec"].model_dump() == make_spec((0, 1)).model_dump()
    assert run.payload["committed_slide_count"] == htmlit_deck.topic_count(run.story)
    assert run.write_deck_level_columns_calls == 0 and run.session_slides_written == 0


def test_a_pasted_story_makes_no_model_call(architect_harness):
    story = _story("pov_example.json")
    run = architect_harness(htmlit=True, story=None, message="```json\n" + json.dumps(story) + "\n```")
    assert run.model_calls == 0
    assert run.updates["architect_intent"] == "build"
    assert run.said == [PASTED_SAY]
    assert run.assistant_events == [PASTED_SAY]
    assert run.updates == {
        "architect_intent": "build",
        "architect_message": PASTED_SAY,
        "target_positions": None,
        "fix_target": None,
        "error_state": None,
    }
    assert run.write_deck_level_columns_calls == 0 and run.session_slides_written == 0


def test_a_read_error_from_load_fails_the_turn(architect_harness):
    """Fail closed: an unreadable story is never treated as "no story"."""
    with pytest.raises(RuntimeError, match="story table unreadable"):
        architect_harness(
            htmlit=True,
            story="pov_example.json",
            load_raises=RuntimeError("story table unreadable"),
        )


# ---------------------------------------------------------------------------
# Slides decks
# ---------------------------------------------------------------------------


def test_slides_decks_are_unchanged_and_never_see_the_htmlit_row(architect_harness, graph_env):
    db = graph_env.factory()
    try:
        acme = DesignSystem(name="Acme", description="Acme brand")
        db.add(acme)
        db.commit()
        acme_id = acme.id
    finally:
        db.close()
    seeded_htmlit = _htmlit_row_id(graph_env)
    assert seeded_htmlit is not None  # the startup seed ran in graph_env

    run = architect_harness(htmlit=False, story=None, answer={"intent": "build"})

    htmlit_id = htmlit_deck.htmlit_design_system_id()
    assert htmlit_id is not None and htmlit_id == seeded_htmlit
    listed = [d["design_system_id"] for d in run.payload["design_system_library"]]
    assert acme_id in listed  # the library is still read on a slides deck
    assert all(d["design_system_id"] != htmlit_id for d in run.payload["design_system_library"])
    assert run.went_through_full_build_path
    assert run.build_or_edit_say_calls == 1
    assert run.updates["deck_spec"].model_dump() == make_spec().model_dump()
    # A slides turn never reads the story and never opens a second session for the row (C8).
    assert run.htmlit_load_calls == 0
    assert run.htmlit_ds_id_calls == 0
    assert run.story_in_message_calls == 0
    assert "htmlit_changes" not in run.updates
