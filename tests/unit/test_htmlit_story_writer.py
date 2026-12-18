# ruff: noqa: F811 — the conftest_graph fixtures are imported, then requested by name.
"""Task 8: the html-it story writer node, its routing and its two progress phases.

Spec: "What the story writer receives", "The story writer", "When the story writer
fails", "The model call" (``docs/superpowers/specs/2026-12-04-htmlit-default-deck-design.md``).

This module's name contains ``htmlit``, so the autouse fixture in ``tests/conftest.py``
(Ruling R1) leaves the real ``htmlit_deck.session_kind`` in place here.

How the tests are built
-----------------------
``writer_env`` runs ``story_writer_node`` on ``graph_env``'s real database, with only
the model faked, and every observation read from what really happened:

* **The runtime is real.** ``src.services.agent_runtime.get_agent_runtime`` returns a
  real ``AgentRuntime`` with a fake loader (the packaged builder definition), a
  :class:`QueueAdapter` that hands back the queued answers, and a recording identity
  sink. So the runtime's own revalidation into ``StoryAnswer`` decides whether an
  answer is a story object (Review Focus 5), and the identity record shows the role,
  the pin and the root and actor sessions the node passed.
* **The turn is real.** Each run binds a request id with a live ``chat_requests`` row,
  installs a fresh ``turn_progress_scope`` and an emitter queue, and says the
  architect's message first through ``nodes._say``. Phases are read from the
  ``TURN_PROGRESS`` events, replies from the ``session_messages`` rows (and their
  ``request_id``), the save from ``session_htmlit_decks`` and the mutation events.
* **The pin is not the active release.** The env adds a second Graph Release and makes
  it the active one, so the sessions this file creates stay pinned to the first. A
  contributor created through the real path is pinned to the active one, so its
  turn's pin differs from its owner's.
* ``htmlit_deck.build_prompt`` is wrapped to record each payload it is given.
  ``SessionManager.rename_session`` and ``create_version`` are wrapped to count calls.

``entry_point_runner`` drives the three entry points end to end on
``graph_env_threadsafe`` (file-backed): ``POST /api/chat/stream``, ``POST
/api/chat/async`` followed by the job queue's ``process_chat_request``, and MCP's
``_create_deck_impl`` followed by the same. Only the architect's model (``SkillStub``)
and the story writer's model (:class:`QueueAdapter`) are faked; the routes, Enter,
``ChatService``, ``invoke_graph`` and the compiled graph are real. It records the node
names the graph visited.
"""

from __future__ import annotations

import ast
import asyncio
import contextlib
import contextvars
import copy
import inspect
import json
import pathlib
import queue
import re
import uuid
from datetime import datetime, timezone
from types import SimpleNamespace
from typing import Any, Dict, List, Optional
from unittest.mock import MagicMock

import pytest
from pydantic import BaseModel, ConfigDict

from src.api.schemas.streaming import StreamEventType
from src.api.services import chat_service as chat_service_module
from src.api.services import job_queue
from src.api.services.session_manager import SessionManager, get_session_manager
from src.database.models import HtmlitDeck
from src.database.models.graph_configuration import GraphRelease
from src.database.models.session import (
    ChatRequest,
    SessionMessage,
    SessionSlide,
    SharedDeckMutationEvent,
    UserSession,
)
from src.services import htmlit_deck, htmlit_general
from src.services.agent_runtime import AgentRuntime, ModelProviderUnavailableError
from src.services.agent_runtime_identity import RecordingAgentInvocationIdentitySink
from src.services.agent_schema_registry import AgentOutputValidationError
from src.services.generation_fence import TurnFencedError
from src.services.graph import nodes
from src.services.graph import story_writer as sw
from src.services.graph.builder import load_collaboration_root
from src.services.graph.event_emitter import (
    chat_request_id_var,
    set_chat_request_id,
    set_event_emitter,
)
from src.services.graph.progress import (
    PHASE_RANK,
    TurnPhase,
    turn_progress_scope,
    turn_progress_var,
)
from src.services.graph.state import scoped, scoped_vals
from src.services.graph_definition_manifest import (
    definition_content_hash,
    load_graph_v1_manifest,
)
from src.services.persisted_graph_release import (
    PinnedInvocationEndpointError,
    ResolvedDefinition,
)
from tests.unit.test_htmlit_architect import architect_harness  # noqa: F401 (a fixture)
from tests.unit.test_htmlit_storage import write_story_row
from tests.unit.conftest_graph import (  # noqa: F401 — graph_env fixtures
    _fake_db,
    architect_build,
    graph_env,
    graph_env_threadsafe,
    make_spec,
    seed_running_request,
)

FIX = pathlib.Path(__file__).parent / "fixtures" / "htmlit_stories"
POV = json.loads((FIX / "pov_example.json").read_text())  # 9 topics, no gaps
DEMO = json.loads((FIX / "demo_example.json").read_text())
NO_WS = json.loads((FIX / "no_whole_say.json").read_text())  # builds, with whole-slide gaps


# Task 17a (contract C1): every story a turn or a Story view save stores carries its effective deck.builds. A story
# with no field builds as Medium, on big-picture and story.
MEDIUM = {"level": "medium", "topics": ["big-picture", "story"]}


def _medium(story: dict) -> dict:
    """*story* as it is stored after a turn or a Story view save: with exactly the Medium default deck.builds."""
    out = copy.deepcopy(story)
    out.setdefault("deck", {})["builds"] = copy.deepcopy(MEDIUM)
    return out


TURN = "turn-sw"
REQUEST = "Make a deck about leakage for a water utility"
ARCH_MSG = "Building your deck."
PREFIX = "html-it's builder reported:"
NOT_A_STORY = "not one JSON story object"
RETRY_LEAD = "did not build"


def _wrote(story) -> str:
    return f"Wrote the story and built the html-it deck: {htmlit_deck.topic_count(story)} topics."


# Task A12 (R-check, R-advice; spec section 3, decision 13): with the visuals toggle off, a figure the request does not
# state is listed under the reply's advice lead on a writer turn. GENERAL_EXAMPLE's "inputs" topic gives the number 3.
EXAMPLE_ADVICE = ("\n\nA few ways to make the slides clearer:\n- Topic inputs gives the number 3, which is not in the "
                  "REQUEST or DATA. Use only stated numbers, or say it without a number.")


def _revised(story) -> str:
    return (
        f"Revised the story and rebuilt the html-it deck: {htmlit_deck.topic_count(story)} topics."
    )


# Task 13: what a revise of the stored (un-normalised) POV fixture adds on its platform topic, slide 6.
POV_LINKS_ADDED = (
    "Changed: slide 6, One platform, built up in layers. "
    "Links added: Lakeflow pipelines, Unity Catalog, AI/BI dashboard, Genie Agent."
)
# Task 15: html-it's default-headline story warning on the demo fixture, as fed back to the model and as listed.
DEMO_HEADLINE_WARNING = (
    "these topics use the default headline: intro, live_demo, one_decision, platform, phases, close. "
    "Set title_lead and title_accent for each, as a conclusion about this demo"
)
DEMO_HEADLINE_BLOCK = (
    "\n\nhtml-it's writing check still flags these on the slides or the talk track:\n"
    "- These slides keep html-it's default headline: intro, live demo, one decision, platform, phases, close. "
    "Give each its own headline."
)
# Every topic of the demo fixture, when the old deck cannot be built: each id is new.
DEMO_ALL_NEW = [
    "Changed: slide 1, From a readmission spike to a plan.",
    "Changed: slide 2, One system, one rising rate.",
    "Changed: slide 3, Today's session, from signal to plan.",
    "Changed: slide 4, One hospital, one morning.",
    "Changed: slide 5, What you will see.",
    "Changed: slide 6, Four reasons for confidence.",
    "Changed: slide 7, One platform, built up in layers. Links added: Delta tables in open formats, "
    "Lakeflow pipeline, Unity Catalog, Genie Ontology, AI/BI dashboard, Genie Agent, Knowledge Assistant, "
    "Supervisor agent, Databricks Apps.",
    "Changed: slide 8, Pick a phase, see where it leads.",
    "Changed: slide 9, Start with one use case.",
    "Changed: slide 10, Databricks.",
]


@pytest.fixture(autouse=True)
def _no_turn_state_leaks():
    """Every test starts and ends with no request id, emitter or progress tracker bound."""
    token = chat_request_id_var.set(None)
    turn_progress_var.set(None)
    set_event_emitter(None)
    try:
        yield
    finally:
        chat_request_id_var.reset(token)
        turn_progress_var.set(None)
        set_event_emitter(None)


# ---------------------------------------------------------------------------
# The fake model behind a real runtime
# ---------------------------------------------------------------------------


class _Answer(BaseModel):
    """What the provider hands back: any keys. The runtime revalidates it into
    ``StoryAnswer``, so a missing or non-object ``story`` fails there, as it would live."""

    model_config = ConfigDict(extra="allow")


class QueueAdapter:
    """A model adapter answering from a queue: an exception is raised, a dict is the answer."""

    def __init__(self) -> None:
        self.answers: List[Any] = []
        self.calls: List[SimpleNamespace] = []

    def invoke(self, *, agent_key, configuration, schema, prompt):
        self.calls.append(SimpleNamespace(agent_key=agent_key, schema=schema, prompt=prompt))
        if not self.answers:
            raise AssertionError("the story writer made a model call this test did not queue")
        answer = self.answers.pop(0)
        if isinstance(answer, BaseException):
            raise answer
        return _Answer(**answer)


class BuilderLoader:
    """Resolves any (release, key) to the packaged builder definition, recording each call."""

    def __init__(self) -> None:
        self.content = next(
            d for d in load_graph_v1_manifest().definitions if d.agent_key == "builder"
        )
        self.resolves: List[tuple] = []

    def resolve(self, graph_release_id, agent_key):
        self.resolves.append((graph_release_id, agent_key))
        return ResolvedDefinition(
            graph_version=1,
            graph_release_id=graph_release_id,
            agent_key=agent_key,
            agent_definition_revision_id=41,
            content_hash=definition_content_hash(self.content),
            content=self.content,
        )


def _install_runtime(monkeypatch) -> SimpleNamespace:
    """A real ``AgentRuntime`` over the fake adapter, wherever the story writer looks it up."""
    adapter, loader, sink = QueueAdapter(), BuilderLoader(), RecordingAgentInvocationIdentitySink()
    runtime = AgentRuntime(
        persisted_release_loader=loader, model_adapter=adapter, identity_sink=sink
    )
    monkeypatch.setattr("src.services.agent_runtime.get_agent_runtime", lambda: runtime)
    if hasattr(sw, "get_agent_runtime"):  # a module-level import of the same function
        monkeypatch.setattr(sw, "get_agent_runtime", lambda: runtime)
    return SimpleNamespace(adapter=adapter, loader=loader, sink=sink, runtime=runtime)


def _add_active_release(factory) -> int:
    """A second Graph Release, made the active one; the first is closed. Returns its id."""
    db = factory()
    try:
        first = db.query(GraphRelease).filter(GraphRelease.effective_to.is_(None)).one()
        switch = datetime(2026, 9, 24, 9, 0, tzinfo=timezone.utc)
        first.effective_to = switch
        second = GraphRelease(
            version_number=first.version_number + 1,
            release_note="story writer fixture: the active release",
            published_by="test",
            published_at=switch,
            effective_from=switch,
            effective_to=None,
        )
        db.add(second)
        db.commit()
        return second.id
    finally:
        db.close()


# ---------------------------------------------------------------------------
# Database reads
# ---------------------------------------------------------------------------


def _pk(factory, sid: str) -> int:
    db = factory()
    try:
        return db.query(UserSession.id).filter(UserSession.session_id == sid).scalar()
    finally:
        db.close()


def _pin(factory, sid: str) -> Optional[int]:
    db = factory()
    try:
        return db.query(UserSession.graph_release_id).filter(UserSession.session_id == sid).scalar()
    finally:
        db.close()


def _messages(factory, sid: str) -> List[SimpleNamespace]:
    db = factory()
    try:
        pk = db.query(UserSession.id).filter(UserSession.session_id == sid).scalar()
        return [
            SimpleNamespace(
                id=m.id,
                role=m.role,
                content=m.content,
                message_type=m.message_type,
                request_id=m.request_id,
            )
            for m in db.query(SessionMessage)
            .filter(SessionMessage.session_id == pk)
            .order_by(SessionMessage.id)
        ]
    finally:
        db.close()


def _story_rows(factory) -> List[SimpleNamespace]:
    db = factory()
    try:
        return [
            SimpleNamespace(
                session_id=r.session_id, version=r.version, story=json.loads(r.story_json)
            )
            for r in db.query(HtmlitDeck).order_by(HtmlitDeck.id)
        ]
    finally:
        db.close()


def _mutation_events(factory) -> List[SimpleNamespace]:
    db = factory()
    try:
        return [
            SimpleNamespace(
                id=e.id,
                root_session_id=e.root_session_id,
                actor_session_id=e.actor_session_id,
                graph_release_id=e.graph_release_id,
                operation=e.operation,
                object_type=e.object_type,
            )
            for e in db.query(SharedDeckMutationEvent).order_by(SharedDeckMutationEvent.id)
        ]
    finally:
        db.close()


def _slide_rows(factory) -> int:
    db = factory()
    try:
        return db.query(SessionSlide).count()
    finally:
        db.close()


def _request_row(factory, rid: str) -> SimpleNamespace:
    db = factory()
    try:
        row = db.query(ChatRequest).filter(ChatRequest.request_id == rid).one()
        return SimpleNamespace(status=row.status, error_message=row.error_message)
    finally:
        db.close()


def _set_request_status(factory, rid: str, status: str) -> None:
    db = factory()
    try:
        db.query(ChatRequest).filter(ChatRequest.request_id == rid).one().status = status
        db.commit()
    finally:
        db.close()


def _drain(q: queue.Queue) -> list:
    out = []
    while not q.empty():
        out.append(q.get_nowait())
    return out


def _dedupe(values) -> list:
    out: list = []
    for v in values:
        if not out or out[-1] != v:
            out.append(v)
    return out


def _sections(story: dict) -> Dict[str, str]:
    """Each topic's ``<section>`` of the built deck, byte for byte, by topic id."""
    out = {}
    for m in htmlit_deck._SECTION.finditer(htmlit_deck.render(story, "deck.html")):
        sid = htmlit_deck._ATTR("data-slide-id").search(m.group(1))
        if sid:
            out[sid.group(1)] = m.group(0)
    return out


# ---------------------------------------------------------------------------
# writer_env
# ---------------------------------------------------------------------------

_DEFAULT_SPEC = object()


class WriterBase:
    """What every session in one ``writer_env`` shares."""

    def __init__(self, env, monkeypatch) -> None:
        self.env = env
        self.factory = env.factory
        self.rt = _install_runtime(monkeypatch)
        self.pinned_release_id = _pin(env.factory, env.session_id)
        self.active_release_id = _add_active_release(env.factory)
        assert self.pinned_release_id != self.active_release_id
        self.prompts: List[SimpleNamespace] = []
        self.counts = {"rename_session": 0, "create_version": 0}

        real_build_prompt = htmlit_deck.build_prompt

        def recording_build_prompt(payload, errors=None):
            prompt = real_build_prompt(payload, errors)
            self.prompts.append(
                SimpleNamespace(payload=copy.deepcopy(payload), errors=errors, prompt=prompt)
            )
            return prompt

        monkeypatch.setattr(htmlit_deck, "build_prompt", recording_build_prompt)

        # A fresh build (and a revise of a general deck) goes through the general prompt, so it records the same way.
        real_build_general_prompt = htmlit_general.build_general_prompt

        def recording_build_general_prompt(payload, errors=None, **kw):
            prompt = real_build_general_prompt(payload, errors, **kw)
            self.prompts.append(
                SimpleNamespace(payload=copy.deepcopy(payload), errors=errors, prompt=prompt)
            )
            return prompt

        monkeypatch.setattr(htmlit_general, "build_general_prompt", recording_build_general_prompt)

        for name in ("rename_session", "create_version"):
            real = getattr(SessionManager, name)

            def spy(manager, *a, _real=real, _name=name, **k):
                self.counts[_name] += 1
                return _real(manager, *a, **k)

            monkeypatch.setattr(SessionManager, name, spy)

    def new_session(self) -> str:
        sid = f"sw-{uuid.uuid4().hex[:10]}"
        db = self.factory()
        try:
            db.add(
                UserSession(
                    session_id=sid,
                    created_by="owner@example.com",
                    graph_release_id=self.pinned_release_id,
                )
            )
            db.commit()
        finally:
            db.close()
        return sid


class WriterEnv:
    def __init__(self, base: WriterBase, session_id: str) -> None:
        self.base = base
        self.session_id = session_id
        self.turn_id = TURN

    @property
    def pinned_release_id(self) -> Optional[int]:
        return _pin(self.base.factory, self.session_id)

    def store(self, story: dict) -> None:
        """A story saved outside any turn (the story row alone: no fence, no deck row)."""
        write_story_row(self.session_id, story)

    def fresh(self) -> "WriterEnv":
        return WriterEnv(self.base, self.base.new_session())

    def contributor(self, created_by: str = "contrib@example.com") -> "WriterEnv":
        sid = get_session_manager().get_or_create_contributor_session(self.session_id, created_by)[
            "session_id"
        ]
        return WriterEnv(self.base, sid)

    def run(
        self,
        answers: List[Any],
        intent: str,
        *,
        user_request: str = REQUEST,
        htmlit_changes: Optional[dict] = None,
        analyst_synthesis=(),
        analyst_figures=(),
        deck_spec: Any = _DEFAULT_SPEC,
        request_status: str = "running",
        raises: Optional[type] = None,
    ) -> SimpleNamespace:
        b, factory, sid = self.base, self.base.factory, self.session_id
        adapter, sink = b.rt.adapter, b.rt.sink
        adapter.answers[:] = list(answers)
        calls0, idents0, prompts0 = len(adapter.calls), len(sink.calls), len(b.prompts)
        counts0 = dict(b.counts)
        events0 = len(_mutation_events(factory))
        pin = self.pinned_release_id
        root = load_collaboration_root(factory, sid)
        rid = seed_running_request(factory, sid, f"req-{uuid.uuid4().hex[:10]}")

        state = b.env.state(
            session_id=sid,
            turn_id=TURN,
            graph_release_id=pin,
            actor_session_id=sid,
            root_session_id=root,
            architect_intent=intent,
            architect_message=ARCH_MSG,
            user_request=scoped(TURN, user_request),
            htmlit_deck=scoped(TURN, True),
            htmlit_saved=scoped(TURN, None),
            htmlit_changes=scoped(TURN, htmlit_changes),
            analyst_synthesis=scoped(TURN, list(analyst_synthesis)),
            analyst_figures=scoped(TURN, list(analyst_figures)),
            describe_only=scoped(TURN, False),
            deck_spec=make_spec() if deck_spec is _DEFAULT_SPEC else deck_spec,
        )

        emitter: queue.Queue = queue.Queue()
        token = chat_request_id_var.set(None)
        set_chat_request_id(rid)
        set_event_emitter(emitter)
        updates, error = None, None
        try:
            # The architect has already said its message in this turn, as it does.
            nodes._say(state, ARCH_MSG)
            if request_status != "running":
                _set_request_status(factory, rid, request_status)
            with turn_progress_scope():
                if raises is None:
                    updates = sw.story_writer_node(state)
                else:
                    with pytest.raises(raises) as info:
                        sw.story_writer_node(state)
                    error = info.value
        finally:
            chat_request_id_var.reset(token)
            set_event_emitter(None)

        events = _drain(emitter)
        rows = _messages(factory, sid)
        arch = [r for r in rows if r.content == ARCH_MSG and r.request_id == rid]
        assert len(arch) == 1, "the architect's message was not seeded"
        replies = [
            SimpleNamespace(
                text=r.content,
                message_type=r.message_type,
                request_id=r.request_id,
                after_architect_message=r.id > arch[0].id,
            )
            for r in rows
            if r.role == "assistant" and r.id != arch[0].id
        ]
        idents = sink.calls[idents0:]
        calls = adapter.calls[calls0:]
        return SimpleNamespace(
            updates=updates,
            error=error,
            session_id=sid,
            root_session_id=root,
            turn_id=TURN,
            request_id=rid,
            user_request=user_request,
            pinned_release_id=pin,
            model_calls=len(calls),
            prompts=[c.prompt for c in calls],
            schemas=[c.schema for c in calls],
            built=b.prompts[prompts0:],
            payloads=[p.payload for p in b.prompts[prompts0:]],
            runtime_calls=[
                SimpleNamespace(
                    agent_key=i.agent_key,
                    graph_release_id=i.graph_release_id,
                    root_session_id=i.root_session_id,
                    actor_session_id=i.actor_session_id,
                    prompt_owner=i.prompt_owner,
                    schema=c.schema,
                )
                for i, c in zip(idents, calls)
            ],
            identities=idents,
            phases=_dedupe(
                TurnPhase(e.turn_progress["phase"])
                for e in events
                if e.type == StreamEventType.TURN_PROGRESS and e.turn_progress.get("phase")
            ),
            assistant_events=[e.content for e in events if e.type == StreamEventType.ASSISTANT],
            replies=replies,
            renamed=b.counts["rename_session"] > counts0["rename_session"],
            save_points_minted=b.counts["create_version"] - counts0["create_version"],
            session_slide_rows=_slide_rows(factory),
            mutation_events=_mutation_events(factory)[events0:],
        )


@pytest.fixture
def writer_env(graph_env, monkeypatch) -> WriterEnv:
    # htmlit_deck opens its sessions through src.core.database.get_db_session (lazily).
    monkeypatch.setattr("src.core.database.get_db_session", _fake_db(graph_env.factory))
    base = WriterBase(graph_env, monkeypatch)
    return WriterEnv(base, graph_env.session_id)


# ---------------------------------------------------------------------------
# Phases
# ---------------------------------------------------------------------------


def test_new_phases_rank_after_the_existing_ones():
    assert TurnPhase.WRITING_STORY.value == "writing_story"
    assert TurnPhase.BUILDING_DECK.value == "building_deck"
    assert PHASE_RANK[TurnPhase.WRITING_STORY] == 3 and PHASE_RANK[TurnPhase.BUILDING_DECK] == 4
    older = [p for p in TurnPhase if p not in (TurnPhase.WRITING_STORY, TurnPhase.BUILDING_DECK)]
    assert max(PHASE_RANK[p] for p in older) < PHASE_RANK[TurnPhase.WRITING_STORY]


# ---------------------------------------------------------------------------
# Write and revise
# ---------------------------------------------------------------------------


def test_write_saves_replies_and_reports_both_phases(writer_env):
    run = writer_env.run(answers=[{"story": POV}], intent="build")
    # The node's whole return: no deck_spec, no slide keys, nothing but the save flag.
    assert run.updates == {"htmlit_saved": scoped(run.turn_id, True)}
    stored = htmlit_deck.load(run.session_id)
    assert stored["version"] == 1 and stored["story"] == _medium(htmlit_deck.with_product_docs(POV))
    assert run.phases == [TurnPhase.WRITING_STORY, TurnPhase.BUILDING_DECK]
    [reply] = run.replies
    assert reply.text == _wrote(POV)  # POV has no gaps, so nothing is listed
    assert reply.message_type == "llm_response"
    assert reply.after_architect_message
    assert reply.request_id == run.request_id, "the reply is invisible to a polling client"
    assert run.assistant_events == [reply.text]
    assert run.renamed is False and run.save_points_minted == 0
    assert run.session_slide_rows == 0
    # One save_deck event, attributed to this session with its pin (save_story's evidence).
    [event] = run.mutation_events
    assert (event.operation, event.object_type) == ("save_deck", "deck")
    assert (
        event.actor_session_id
        == event.root_session_id
        == _pk(writer_env.base.factory, run.session_id)
    )
    assert event.graph_release_id == run.pinned_release_id


def test_revise_says_revised(writer_env):
    writer_env.store(POV)
    revised = dict(POV, title="New")
    run = writer_env.run(answers=[{"story": revised}], intent="edit")
    assert run.payloads[0]["current_story"] == POV
    [reply] = run.replies
    # Task 13: the reply says what changed. The title shows on no slide; the stored story had no docs links, so
    # the saved one adds its products' links on the platform topic.
    assert reply.text == _revised(revised) + "\n" + POV_LINKS_ADDED
    stored = htmlit_deck.load(run.session_id)
    assert stored["version"] == 2 and stored["story"] == _medium(htmlit_deck.with_product_docs(revised))
    assert run.updates == {"htmlit_saved": scoped(run.turn_id, True)}
    assert run.session_slide_rows == 0


# ---------------------------------------------------------------------------
# One retry
# ---------------------------------------------------------------------------


def test_a_schema_error_gets_one_retry_with_the_errors(writer_env):
    # T12c (ruling M4): a fresh build is on the general route, so a malformed first answer is checked as general
    # and must be followed by a general answer. The good answer is htmlit_general.GENERAL_EXAMPLE.
    broken = {"title": "x"}
    good = copy.deepcopy(htmlit_general.GENERAL_EXAMPLE)
    run = writer_env.run(answers=[{"story": broken}, {"story": good}], intent="build")
    assert run.model_calls == 2
    assert RETRY_LEAD not in run.prompts[0]
    assert RETRY_LEAD in run.prompts[1]
    errors = htmlit_deck.check_story(dict(broken, mode="general")).errors
    assert errors
    for err in errors:
        assert err in run.prompts[1]
    # The retry's story is saved exactly as a clean write of it is.
    clean = writer_env.fresh().run(answers=[{"story": copy.deepcopy(good)}], intent="build")
    assert clean.model_calls == 1
    assert htmlit_deck.load(run.session_id)["story"] == htmlit_deck.load(clean.session_id)["story"]
    assert run.replies[0].text == clean.replies[0].text == _wrote(good) + EXAMPLE_ADVICE


def test_gaps_get_one_retry_then_save_and_list(writer_env):
    gaps = htmlit_deck.check_story(NO_WS).gaps
    assert gaps and htmlit_deck.check_story(NO_WS).ok
    run = writer_env.run(answers=[{"story": NO_WS}, {"story": NO_WS}], intent="build")
    assert run.model_calls == 2
    for gap in gaps:
        assert gap in run.prompts[1]
    assert htmlit_deck.load(run.session_id)["story"] == _medium(htmlit_deck.with_product_docs(NO_WS))
    [reply] = run.replies
    assert reply.text.startswith(_wrote(NO_WS))
    assert "whole-slide" in reply.text
    for gap in gaps:
        assert gap in reply.text
    assert run.phases == [TurnPhase.WRITING_STORY, TurnPhase.BUILDING_DECK]


def test_a_stray_whole_say_key_gets_a_retry(writer_env):
    stray = copy.deepcopy(POV)
    stray["deck"]["whole_say"]["ghost"] = "x"
    run = writer_env.run(answers=[{"story": stray}, {"story": POV}], intent="build")
    assert run.model_calls == 2 and "ghost" in run.prompts[1]
    assert htmlit_deck.load(run.session_id)["story"] == _medium(htmlit_deck.with_product_docs(POV))


def test_a_first_story_with_only_gaps_survives_a_broken_retry(writer_env):
    run = writer_env.run(answers=[{"story": NO_WS}, {"story": {"title": "x"}}], intent="build")
    assert run.model_calls == 2
    assert htmlit_deck.load(run.session_id)["story"] == _medium(htmlit_deck.with_product_docs(NO_WS))
    assert "whole-slide" in run.replies[0].text


def _bad_docs(s):
    s["products"][0]["shows"] = "javascript:alert(1)"


def _bad_plain_field(s):
    s["decision"] = "javascript:alert(1)"


def _bad_href_in_markup(s):
    s["decision"] = 'Read <a href="javascript:alert(1)">this</a> first'


def _bad_act_url(s):
    s["acts"][0]["url"] = "javascript:alert(1)"


@pytest.mark.parametrize(
    "base,mutate",
    [(POV, _bad_docs), (POV, _bad_plain_field), (POV, _bad_href_in_markup), (DEMO, _bad_act_url)],
    ids=["products-docs", "plain-field", "href-in-markup", "acts-url"],
)
def test_a_bad_url_after_the_retry_fails_and_keeps_the_stored_deck(writer_env, base, mutate):
    writer_env.store(base)
    bad = copy.deepcopy(base)
    mutate(bad)
    url_errors = htmlit_deck.check_story(bad).errors
    assert url_errors and all("only https: and http: links" in e for e in url_errors)
    run = writer_env.run(
        answers=[{"story": bad}, {"story": bad}],
        intent="edit",
        raises=htmlit_deck.HtmlitStoryNotBuiltError,
    )
    assert run.model_calls == 2
    assert str(run.error).startswith(PREFIX)
    assert run.error.errors == htmlit_deck.HtmlitStoryNotBuiltError(url_errors).errors
    stored = htmlit_deck.load(run.session_id)
    assert stored["version"] == 1 and stored["story"] == base
    # Nothing past the checks ran: no build phase, no save, no reply.
    assert run.phases == [TurnPhase.WRITING_STORY]
    assert run.mutation_events == [] and run.replies == []


# ---------------------------------------------------------------------------
# "Change topic 3", end to end with a fake model
# ---------------------------------------------------------------------------


def test_change_topic_three_end_to_end(writer_env):
    writer_env.store(POV)
    before = htmlit_deck.topics(POV)
    third_id = before[2].id
    changed = copy.deepcopy(POV)
    changed["deck"]["whole_say"][third_id] = "A new whole-slide script for the third topic."
    assert changed["deck"]["whole_say"][third_id] != POV["deck"]["whole_say"][third_id]
    # The architect's html-it branch writes exactly this shape on an edit (Task 5).
    edit = {"target_positions": [2], "operations": [], "deck_changes": None}
    run = writer_env.run(
        answers=[{"story": changed}],
        intent="edit",
        user_request="Change topic 3 to lead with the repair plan",
        htmlit_changes=edit,
    )
    sent = run.payloads[0]
    assert sent["changes"] == edit
    assert sent["current_story"] == POV
    flat = " ".join(run.prompts[0].split())  # the rule's line wrapping does not matter
    assert "CHANGES:" in flat and re.search(r'"target_positions":\s*\[\s*2\s*\]', run.prompts[0])
    assert "topics in deck order, counting from 0" in flat
    stored = htmlit_deck.load(run.session_id)["story"]
    assert stored == _medium(htmlit_deck.with_product_docs(changed))
    after = htmlit_deck.topics(stored)
    assert [t.id for t in after] == [t.id for t in before]
    assert after[2].whole_say == "A new whole-slide script for the third topic."
    assert after[2] != before[2]
    assert [t for i, t in enumerate(after) if i != 2] == [t for i, t in enumerate(before) if i != 2]
    # Byte for byte in the built deck: the third topic's section differs, every other is identical.
    old, new = _sections(htmlit_deck.with_product_docs(POV)), _sections(stored)
    assert list(old) == list(new)
    assert [k for k in old if old[k] != new[k]] == [third_id]


# ---------------------------------------------------------------------------
# A pasted story
# ---------------------------------------------------------------------------


def test_a_pasted_story_makes_no_model_call_and_a_bad_one_saves_nothing(writer_env):
    run = writer_env.run(
        answers=[],
        intent="build",
        user_request="```json\n" + json.dumps(POV) + "\n```",
        deck_spec=None,
    )
    assert run.model_calls == 0
    stored = htmlit_deck.load(run.session_id)
    assert stored["version"] == 1 and stored["story"] == _medium(htmlit_deck.with_product_docs(POV, keep_from=POV))
    assert run.replies[0].text == _wrote(POV)
    assert run.updates == {"htmlit_saved": scoped(run.turn_id, True)}

    other = writer_env.fresh()
    pasted_bad = json.dumps({"title": "x", "story": {}})
    assert htmlit_deck.story_in_message(pasted_bad) == {
        "title": "x",
        "story": {},
    }  # read as a story
    assert not htmlit_deck.check_story({"title": "x", "story": {}}).ok
    bad = other.run(
        answers=[],
        intent="build",
        user_request=pasted_bad,
        deck_spec=None,
        raises=htmlit_deck.HtmlitStoryNotBuiltError,
    )
    assert bad.model_calls == 0, "a pasted story is never retried through the model"
    assert str(bad.error).startswith(PREFIX)
    assert htmlit_deck.load(other.session_id) is None
    assert bad.mutation_events == [] and bad.replies == []


# ---------------------------------------------------------------------------
# What the story writer receives
# ---------------------------------------------------------------------------


def test_the_payload_carries_request_outline_data_and_current(writer_env):
    writer_env.store(POV)
    spec = make_spec((0, 1))
    run = writer_env.run(
        answers=[{"story": POV}],
        intent="edit",
        deck_spec=spec,
        analyst_synthesis=["Genie said churn is 4%", "Genie said leakage is 12%"],
        analyst_figures=[{"key": "Churn", "value": "4%", "source": "Genie"}],
    )
    [p] = run.payloads
    assert set(p) == {"request", "outline", "changes", "data", "architect_message", "current_story"}
    assert p["request"] == run.user_request
    assert p["outline"] == spec.model_dump(mode="json")
    assert p["current_story"] == POV
    assert p["architect_message"] == ARCH_MSG
    assert "Genie said churn is 4%" in p["data"]["synthesis"]
    syn = p["data"]["synthesis"]
    assert syn.index("Genie said churn is 4%") < syn.index("Genie said leakage is 12%")
    assert [(f["key"], f["value"], f["source"]) for f in p["data"]["figures"]] == [
        ("Churn", "4%", "Genie")
    ]
    assert p["data"]["resolved_data"] == spec.model_dump(mode="json")["resolved_data"]
    # The prompt the model got is the one built from this payload.
    assert run.prompts == [run.built[0].prompt]
    assert run.user_request in run.prompts[0]


def test_a_first_build_payload_has_the_outline_and_no_current_story(writer_env):
    run = writer_env.run(answers=[{"story": POV}], intent="build")
    [p] = run.payloads
    assert p["current_story"] is None
    assert p["outline"] == make_spec().model_dump(mode="json")
    assert p["changes"] is None


# The payload tests above pin what reaches build_prompt; these pin that build_prompt
# puts it in front of the model. Without them, a prompt that dropped the DATA, the
# OUTLINE or the architect's message kept every other test green.


def _payload(**over):
    payload = {
        "request": "REQUEST-MARK",
        "outline": {"title": "OUTLINE-MARK", "slides": []},
        "changes": None,
        "data": {
            "figures": [{"key": "Churn", "value": "4%", "source": "Genie"}],
            "synthesis": "SYNTHESIS-MARK",
            "resolved_data": {"Leakage": "12%"},
        },
        "architect_message": "ARCHITECT-MARK",
        "current_story": None,
    }
    payload.update(over)
    return payload


def test_a_first_build_prompt_carries_the_outline_request_message_and_data():
    prompt = htmlit_deck.build_prompt(_payload())
    assert "OUTLINE (the architect's plan" in prompt and "OUTLINE-MARK" in prompt
    assert "REQUEST:\nREQUEST-MARK" in prompt
    assert "WHAT THE ARCHITECT TOLD THE USER:\nARCHITECT-MARK" in prompt
    data = prompt[prompt.index("DATA:\n"):]
    for mark in ("SYNTHESIS-MARK", '"Churn"', '"4%"', '"Leakage"', '"12%"'):
        assert mark in data
    assert "CURRENT STORY:" not in prompt and RETRY_LEAD not in prompt


def test_a_revise_prompt_carries_the_current_story_changes_message_and_data():
    changes = {"target_positions": [2], "operations": [], "deck_changes": None}
    prompt = htmlit_deck.build_prompt(
        _payload(current_story={"title": "CURRENT-MARK"}, changes=changes)
    )
    assert htmlit_deck.REVISE_RULES in prompt
    assert "CURRENT STORY:" in prompt and "CURRENT-MARK" in prompt
    assert "CHANGES:" in prompt
    assert "REQUEST:\nREQUEST-MARK" in prompt
    assert "WHAT THE ARCHITECT TOLD THE USER:\nARCHITECT-MARK" in prompt
    assert "SYNTHESIS-MARK" in prompt[prompt.index("DATA:\n"):]


def test_the_writing_rules_ask_for_whole_say_and_no_invented_figures():
    """The two rules the spec adds from html-it 0.5.3, in the prompt the model gets."""
    flat = " ".join(htmlit_deck.build_prompt({"request": "x"}).split())
    assert (
        'Write "deck.whole_say" for every topic that has builds: two to four short spoken '
        "beats for the slide shown whole, ending on the topic's settled question. "
        "Key each entry by the topic's id."
    ) in flat
    assert "Use only names and figures from DATA and REQUEST. Never invent one." in flat


# ---------------------------------------------------------------------------
# Review Focus 5: an answer that is not a story object
# ---------------------------------------------------------------------------


def _parse_error():
    from langchain_core.exceptions import OutputParserException

    return OutputParserException("the provider's answer was not JSON")


NOT_STORY_ANSWERS = {
    "no-story-key": lambda: {"title": "x"},
    "story-is-a-string": lambda: {"story": json.dumps(POV)},
    "provider-parse-error": _parse_error,
}


@pytest.mark.parametrize("make", list(NOT_STORY_ANSWERS.values()), ids=list(NOT_STORY_ANSWERS))
def test_an_answer_without_a_story_object_gets_the_retry(writer_env, make):
    """Review Focus 5: the runtime's structured output fails to validate (or to parse);
    that counts as a failed check and gets the one retry.

    Final review F1 (ruling M4): a fresh build is on the general route, so the retry must be a general story; a
    preset retry there is no longer saved. The good retry is htmlit_general.GENERAL_EXAMPLE."""
    good = copy.deepcopy(htmlit_general.GENERAL_EXAMPLE)
    run = writer_env.run(answers=[make(), {"story": good}], intent="build")
    assert run.model_calls == 2 and NOT_A_STORY in run.prompts[1]
    stored = htmlit_deck.load(run.session_id)
    # The retry's story is saved exactly as a clean write of it is.
    clean = writer_env.fresh().run(answers=[{"story": copy.deepcopy(good)}], intent="build")
    assert clean.model_calls == 1
    assert stored["version"] == 1 and stored["story"] == htmlit_deck.load(clean.session_id)["story"]
    assert run.replies[0].text == clean.replies[0].text == _wrote(good) + EXAMPLE_ADVICE


@pytest.mark.parametrize("make", list(NOT_STORY_ANSWERS.values()), ids=list(NOT_STORY_ANSWERS))
def test_an_answer_without_a_story_object_on_a_preset_revise_gets_a_preset_retry(writer_env, make):
    """The preset counterpart: a revise of a stored preset story stays on the preset route, so a preset retry
    after an answer that is not one story object is saved as the next version."""
    writer_env.store(POV)
    revised = dict(POV, title="New")
    run = writer_env.run(answers=[make(), {"story": revised}], intent="edit")
    assert run.model_calls == 2 and NOT_A_STORY in run.prompts[1]
    stored = htmlit_deck.load(run.session_id)
    assert stored["version"] == 2 and stored["story"] == _medium(htmlit_deck.with_product_docs(revised))


@pytest.mark.parametrize("make", list(NOT_STORY_ANSWERS.values()), ids=list(NOT_STORY_ANSWERS))
def test_two_answers_without_a_story_object_fail_with_html_it_s_message(writer_env, make):
    run = writer_env.run(
        answers=[make(), make()], intent="build", raises=htmlit_deck.HtmlitStoryNotBuiltError
    )
    assert run.model_calls == 2
    assert str(run.error).startswith(PREFIX)
    assert NOT_A_STORY in str(run.error)
    assert htmlit_deck.load(run.session_id) is None
    assert run.replies == []


def test_the_runtime_really_refuses_a_string_story():
    """The precondition behind ``story-is-a-string``: the real runtime raises
    ``AgentOutputValidationError`` for it, so the node must be the one that retries."""
    adapter, loader, sink = QueueAdapter(), BuilderLoader(), RecordingAgentInvocationIdentitySink()
    adapter.answers = [{"story": json.dumps(POV)}]
    runtime = AgentRuntime(
        persisted_release_loader=loader, model_adapter=adapter, identity_sink=sink
    )
    from src.services.agent_runtime import AgentAssemblyContext

    with pytest.raises(AgentOutputValidationError):
        runtime.run_code_owned_prompt(
            "builder", 1, "P", htmlit_deck.StoryAnswer, AgentAssemblyContext(False)
        )


def test_an_unavailable_model_is_not_a_failed_check(writer_env):
    """The pinned-configuration error reaches the turn as it does from every node: no
    retry, and not turned into html-it's message (spec "The model call")."""
    run = writer_env.run(
        answers=[ModelProviderUnavailableError("endpoint down")],
        intent="build",
        raises=PinnedInvocationEndpointError,
    )
    assert run.model_calls == 1
    assert htmlit_deck.load(run.session_id) is None


# ---------------------------------------------------------------------------
# The model call
# ---------------------------------------------------------------------------


def test_every_runtime_call_in_story_writer_passes_five_arguments_and_the_one_context_helper():
    calls = [
        c
        for c in ast.walk(ast.parse(inspect.getsource(sw)))
        if isinstance(c, ast.Call)
        and isinstance(c.func, ast.Attribute)
        and c.func.attr == "run_code_owned_prompt"
    ]
    assert len(calls) == 1
    [call] = calls
    assert len(call.args) == 5 and [k.arg for k in call.keywords] == ["observation"]
    ctx = call.args[4]
    assert (
        isinstance(ctx, ast.Call)
        and isinstance(ctx.func, ast.Name)
        and ctx.func.id == "_assembly_context"
    )
    assert len(ctx.args) == 3 and ctx.keywords == []


def test_it_calls_the_runtime_with_the_builder_role_and_the_session_pin(writer_env):
    run = writer_env.run(answers=[{"story": POV}], intent="build")
    [call] = run.runtime_calls
    assert call.agent_key == "builder"
    # The session's persisted pin, which is not the active release here.
    assert call.graph_release_id == run.pinned_release_id != writer_env.base.active_release_id
    assert call.schema is htmlit_deck.StoryAnswer
    assert call.prompt_owner == "htmlit"
    assert (call.root_session_id, call.actor_session_id) == (run.session_id, run.session_id)


# ---------------------------------------------------------------------------
# Review Focus 3: a contributor's turn
# ---------------------------------------------------------------------------


def test_a_contributor_turn_revises_the_owners_story_and_is_attributed_to_the_contributor(
    writer_env,
):
    factory = writer_env.base.factory
    writer_env.store(POV)
    contrib = writer_env.contributor()
    assert contrib.pinned_release_id != writer_env.pinned_release_id  # each session's own pin
    theirs = dict(POV, title="Theirs")
    run = contrib.run(answers=[{"story": theirs}], intent="edit")
    # The story read resolves to the owner, so this is a revision.
    assert run.payloads[0]["current_story"] == POV
    assert run.replies[0].text == _revised(theirs) + "\n" + POV_LINKS_ADDED
    # The save lands on the owner, once.
    owner_pk = _pk(factory, writer_env.session_id)
    rows = _story_rows(factory)
    assert [(r.session_id, r.version) for r in rows] == [(owner_pk, 2)]
    assert htmlit_deck.load(writer_env.session_id)["story"] == _medium(htmlit_deck.with_product_docs(theirs))
    # Attributed to the contributor, on the owner's deck, with the contributor's pin.
    [event] = run.mutation_events
    assert (event.actor_session_id, event.root_session_id) == (
        _pk(factory, contrib.session_id),
        owner_pk,
    )
    assert event.graph_release_id == run.pinned_release_id
    # The model call is traced root = owner, actor = contributor, on the contributor's pin.
    [call] = run.runtime_calls
    assert (call.root_session_id, call.actor_session_id) == (
        writer_env.session_id,
        contrib.session_id,
    )
    assert call.graph_release_id == run.pinned_release_id
    # The reply is the contributor's turn's.
    assert run.replies[0].request_id == run.request_id


# ---------------------------------------------------------------------------
# The fence
# ---------------------------------------------------------------------------


def test_a_stopped_turn_saves_nothing(writer_env):
    """``save_story`` runs under the turn's request id, so a stopped turn's save is refused."""
    run = writer_env.run(
        answers=[{"story": POV}], intent="build", request_status="cancelled", raises=TurnFencedError
    )
    assert htmlit_deck.load(run.session_id) is None
    assert run.mutation_events == [] and run.replies == []


# ---------------------------------------------------------------------------
# Final review I3: a stored story the current kit cannot build
# ---------------------------------------------------------------------------


def test_an_edit_on_a_stored_story_the_kit_rejects_revises_it(
    architect_harness, writer_env, monkeypatch
):
    """Spec "Kit upgrades": the next build or edit turn revises a stored story the
    current kit rejects. The architect treats the deck as having no committed topics
    (no ``current_deck_spec``, ``committed_slide_count`` 0) and does not raise; the
    story writer still gets the old story as ``current_story``, and saves the new one."""
    real_build_all = htmlit_deck._build_all

    def rejecting(story):
        if story == POV:  # the stored story; the writer's new story still builds
            raise ValueError("the story is missing or misshapes a field the deck needs")
        return real_build_all(story)

    htmlit_deck.clear_build_cache()
    monkeypatch.setattr(htmlit_deck, "_build_all", rejecting)
    with pytest.raises(ValueError):
        htmlit_deck.topic_count(POV)  # precondition: the kit rejects the stored story

    arch = architect_harness(
        htmlit=True,
        story="pov_example.json",
        message="Change topic 3 to lead with the repair plan",
        answer={"intent": "edit", "target_positions": [2], "operations": []},
    )

    assert arch.story == POV
    assert arch.model_calls == 1
    assert arch.payload["current_deck_spec"] is None
    assert arch.payload["committed_slide_count"] == 0
    assert arch.updates["architect_intent"] == "edit"
    assert arch.updates["error_state"] is None
    assert "deck_spec" not in arch.updates  # no answer spec, and no view of a story that cannot build
    changes = scoped_vals(arch.state_after, "htmlit_changes")
    assert changes == {"target_positions": [2], "operations": [], "deck_changes": None}

    # Task 15: DEMO carries html-it's default-headline story warning, so it gets the one retry, with that warning fed
    # back; the model answers DEMO again, and the reply lists the warning in plain words.
    run = writer_env.run(
        answers=[{"story": DEMO}, {"story": copy.deepcopy(DEMO)}],
        intent="edit",
        user_request="Change topic 3 to lead with the repair plan",
        htmlit_changes=changes,
        deck_spec=arch.updates.get("deck_spec"),
    )

    assert run.model_calls == 2
    assert run.built[1].errors == [DEMO_HEADLINE_WARNING]
    assert run.payloads[0]["current_story"] == POV
    assert run.payloads[0]["changes"] == changes
    stored = htmlit_deck.load(run.session_id)
    assert stored["story"] == _medium(htmlit_deck.with_product_docs(DEMO)) and stored["version"] == 2
    # The architect's own say sits earlier on this session; this turn's reply is the writer's.
    [reply] = [r for r in run.replies if r.request_id == run.request_id]
    # Task 13: the stored story does not build, so the old deck counts as empty and every topic is new.
    assert reply.text == _revised(DEMO) + "\n" + "\n".join(DEMO_ALL_NEW) + DEMO_HEADLINE_BLOCK
    assert run.updates == {"htmlit_saved": scoped(run.turn_id, True)}
    htmlit_deck.clear_build_cache()


# ---------------------------------------------------------------------------
# The three entry points, end to end
# ---------------------------------------------------------------------------


class _RecordingGraph:
    """The compiled graph, run with ``stream`` so every node it visits is recorded."""

    def __init__(self, compiled, visited: List[str]) -> None:
        self.compiled = compiled
        self.visited = visited

    def invoke(self, state, config):
        final = None
        for mode, chunk in self.compiled.stream(state, config, stream_mode=["updates", "values"]):
            if mode == "updates":
                self.visited.extend(chunk.keys())
            else:
                final = chunk
        return final


@pytest.fixture
def entry_point_runner(graph_env_threadsafe, monkeypatch):
    from fastapi.testclient import TestClient

    from src.api.main import app
    from src.core import checkpointer as checkpointer_module
    from src.services.graph import builder as builder_module

    env = graph_env_threadsafe
    factory = env.factory
    # The html-it row is the org default here, as on a Databricks install: the seed
    # makes it the default only with the install marker, and this env has none.
    from sqlalchemy import text as _text

    with env.engine.begin() as _conn:
        _conn.execute(
            _text("update design_system set is_default = (created_by = :c)"),
            {"c": htmlit_deck.CREATED_BY},
        )
    # Every session the turn opens lands on this env's file-backed database.
    monkeypatch.setattr("src.core.database.get_session_local", lambda: factory)
    monkeypatch.setattr(builder_module, "get_session_local", lambda: factory)
    monkeypatch.setattr(checkpointer_module, "get_session_local", lambda: factory)
    monkeypatch.setattr(checkpointer_module, "_checkpointer", None)
    monkeypatch.setattr(chat_service_module, "_chat_service_instance", None)
    # No workspace: settings, the title model and the permission check are stubbed.
    monkeypatch.setattr("src.core.settings_db.get_settings", lambda: MagicMock(profile_id=None))
    monkeypatch.setattr(
        "src.api.services.chat_service.generate_session_title", lambda message, model: None
    )
    monkeypatch.setattr("src.api.services.session_naming.build_session_title_model", MagicMock())
    monkeypatch.setattr("src.api.routes.chat._check_chat_permission", lambda *a, **k: None)
    monkeypatch.setattr("src.api.routes.chat.get_genie_one_default", lambda: False)

    visited: List[str] = []
    monkeypatch.setattr(
        builder_module,
        "get_graph",
        lambda: _RecordingGraph(builder_module.build_graph(checkpointer=False), visited),
    )

    queued: List[tuple] = []

    async def capture_enqueue(request_id, payload):
        payload["_context"] = contextvars.copy_context()  # as enqueue_job does
        queued.append((request_id, payload))

    monkeypatch.setattr("src.api.routes.chat.enqueue_job", capture_enqueue)

    rt = _install_runtime(monkeypatch)
    htmlit_id = htmlit_deck.htmlit_design_system_id()
    assert htmlit_id is not None, "the startup seed did not create the html-it row"

    def make_htmlit(sid: str) -> None:
        db = factory()
        try:
            row = db.query(UserSession).filter(UserSession.session_id == sid).one()
            row.agent_config = {"design_system_id": htmlit_id}
            db.commit()
        finally:
            db.close()

    def run_job(request_id, payload) -> Optional[BaseException]:
        job_queue.jobs[request_id] = {
            "status": "pending",
            "session_id": payload["session_id"],
            "engine_mode": payload.get("engine_mode"),
            "queued_at": datetime.utcnow(),
        }
        try:
            asyncio.run(job_queue.process_chat_request(request_id, payload))
        except Exception as exc:  # noqa: BLE001 — the caller asserts on it
            return exc
        return None

    def run(entry: str, *, story_answers: List[Any], message: str = REQUEST) -> SimpleNamespace:
        env.skills.set("architect", architect_build(make_spec(), message=ARCH_MSG))
        rt.adapter.answers[:] = list(story_answers)
        visited.clear()
        queued.clear()
        client = TestClient(app)
        request_id, raised, sse = None, None, ""
        if entry == "chat_stream":
            sid = env.session_id
            make_htmlit(sid)
            response = client.post("/api/chat/stream", json={"session_id": sid, "message": message})
            assert response.status_code == 200, response.text
            sse = response.text
        elif entry == "job_queue":
            sid = env.session_id
            make_htmlit(sid)
            response = client.post("/api/chat/async", json={"session_id": sid, "message": message})
            assert response.status_code == 200, response.text
            [(request_id, payload)] = queued
            assert request_id == response.json()["request_id"]
            raised = run_job(request_id, payload)
        elif entry == "mcp_create_deck":
            from src.api import mcp_server
            from src.api.mcp_auth import MCPIdentity

            identity = MCPIdentity(
                user_id="user-abc",
                user_name="alice@example.com",
                token="tok",
                source="x-forwarded-access-token",
            )

            @contextlib.contextmanager
            def auth_scope(_request):
                yield identity

            monkeypatch.setattr(mcp_server, "mcp_auth_scope", auth_scope)
            monkeypatch.setattr(mcp_server, "_public_app_url", lambda: "https://t.example")
            fake_request = MagicMock()
            fake_request.headers = {"x-forwarded-access-token": "tok"}
            # No design system named: the org default (the seeded html-it row) applies.
            result = asyncio.run(mcp_server._create_deck_impl(request=fake_request, prompt=message))
            sid = result["session_id"]
            [(request_id, payload)] = queued
            assert request_id == result["request_id"]
            raised = run_job(request_id, payload)
        else:  # pragma: no cover
            raise AssertionError(entry)
        return SimpleNamespace(
            session_id=sid,
            request_id=request_id,
            raised=raised,
            sse=sse,
            nodes_visited=list(visited),
            model_calls=len(rt.adapter.calls),
            session_slide_rows=_slide_rows(factory),
            messages=_messages(factory, sid),
            request_row=_request_row(factory, request_id) if request_id else None,
        )

    job_queue.jobs.clear()
    job_queue.shutdown_chat_executor()
    try:
        yield run
    finally:
        job_queue.shutdown_chat_executor()
        job_queue.jobs.clear()


@pytest.mark.parametrize("entry", ["chat_stream", "job_queue", "mcp_create_deck"])
def test_all_three_entry_points_reach_the_story_writer(entry_point_runner, entry):
    """Hazard: browser chat, the job queue, and MCP all reach send_message_streaming."""
    result = entry_point_runner(entry, story_answers=[{"story": POV}])
    assert result.raised is None, repr(result.raised)
    assert result.nodes_visited == ["architect", "story_writer"]
    assert result.model_calls == 1
    assert result.session_slide_rows == 0
    stored = htmlit_deck.load(result.session_id)
    assert stored["version"] == 1 and stored["story"] == _medium(htmlit_deck.with_product_docs(POV))
    said = [m for m in result.messages if m.role == "assistant"]
    assert [m.content for m in said] == [ARCH_MSG, _wrote(POV)]
    if result.request_id is not None:  # the polling transports: every row is tagged
        assert {m.request_id for m in said} == {result.request_id}
        assert result.request_row.status == "completed"
    else:
        assert _wrote(POV) in result.sse


def test_a_story_that_fails_twice_fails_the_queued_turn_with_html_it_s_message(entry_point_runner):
    """End to end (job queue): the node's HtmlitStoryNotBuiltError reaches run_graph's
    html-it branch, the request ends ``error`` with html-it's message, nothing is saved."""
    bad = copy.deepcopy(POV)
    _bad_docs(bad)
    result = entry_point_runner("job_queue", story_answers=[{"story": bad}, {"story": bad}])
    assert result.nodes_visited == ["architect"], "the failing node records no update"
    assert result.model_calls == 2
    assert isinstance(result.raised, htmlit_deck.HtmlitStoryNotBuiltError)
    assert result.request_row.status == "error"
    assert result.request_row.error_message == str(result.raised)
    assert result.request_row.error_message.startswith(PREFIX)
    assert "only https: and http: links" in result.request_row.error_message
    assert htmlit_deck.load(result.session_id) is None
    assert result.session_slide_rows == 0


# ---------------------------------------------------------------------------
# Task 5: a turn keeps every person edit (htmlit_deck.keep_person_edits)
# ---------------------------------------------------------------------------

_MY_LINES = {"title/settled": "Mine.", "close/notes": "Also mine."}
_MY_TEXT = {"title/t0": "My own words."}


def _with_deck(story: dict, **deck_keys) -> dict:
    out = copy.deepcopy(story)
    out.setdefault("deck", {}).update(copy.deepcopy(deck_keys))
    return out


def test_a_turn_keeps_a_stored_second_person_edit_over_the_model_s(writer_env, monkeypatch):
    """With ``text`` as a person-edit key, a stored ``deck.text`` survives a revise turn whose model writes its
    own: ``keep_lines`` alone would let the model's value through."""
    monkeypatch.setattr(htmlit_deck, "PERSON_EDIT_KEYS", ("lines", "text"))
    writer_env.store(_with_deck(POV, lines=_MY_LINES, text=_MY_TEXT))
    # Task 15: a lower-case marker title, because "MK-REVISED" reads as two unexpanded acronyms and now retries.
    revised = _with_deck(dict(copy.deepcopy(POV), title="Revised title"), text={"title/t0": "The model's words."})
    run = writer_env.run(answers=[{"story": copy.deepcopy(revised)}], intent="edit")
    assert run.model_calls == 1
    assert run.updates == {"htmlit_saved": scoped(run.turn_id, True)}
    stored = htmlit_deck.load(run.session_id)
    expected = _medium(htmlit_deck.with_product_docs(copy.deepcopy(revised)))
    expected["deck"]["text"] = _MY_TEXT
    expected["deck"]["lines"] = _MY_LINES
    assert stored["version"] == 2 and stored["story"] == expected


def test_a_turn_puts_back_a_stored_second_person_edit_the_model_left_out(writer_env, monkeypatch):
    monkeypatch.setattr(htmlit_deck, "PERSON_EDIT_KEYS", ("lines", "text"))
    writer_env.store(_with_deck(POV, text=_MY_TEXT))
    revised = dict(copy.deepcopy(POV), title="Revised title")  # Task 15: "MK-REVISED" now retries (acronyms)
    run = writer_env.run(answers=[{"story": copy.deepcopy(revised)}], intent="edit")
    assert run.model_calls == 1
    stored = htmlit_deck.load(run.session_id)
    expected = _medium(htmlit_deck.with_product_docs(copy.deepcopy(revised)))
    expected["deck"]["text"] = _MY_TEXT
    assert stored["story"] == expected


def test_a_turn_drops_a_second_person_edit_the_model_wrote_itself(writer_env, monkeypatch):
    monkeypatch.setattr(htmlit_deck, "PERSON_EDIT_KEYS", ("lines", "text"))
    writer_env.store(POV)
    # Task 15: "MK-REVISED" now retries (two unexpanded acronyms), so the marker title is lower case.
    revised = _with_deck(dict(copy.deepcopy(POV), title="Revised title"), text={"title/t0": "The model's words."})
    run = writer_env.run(answers=[{"story": copy.deepcopy(revised)}], intent="edit")
    assert run.model_calls == 1
    stored = htmlit_deck.load(run.session_id)
    expected = _medium(htmlit_deck.with_product_docs(copy.deepcopy(revised)))
    del expected["deck"]["text"]
    assert stored["story"] == expected


def test_a_pasted_story_keeps_its_own_second_person_edit_when_none_is_stored(writer_env, monkeypatch):
    monkeypatch.setattr(htmlit_deck, "PERSON_EDIT_KEYS", ("lines", "text"))
    pasted = _with_deck(POV, text={"title/t0": "Pasted words."})
    run = writer_env.run(
        answers=[],
        intent="build",
        user_request="```json\n" + json.dumps(pasted) + "\n```",
        deck_spec=None,
    )
    assert run.model_calls == 0
    assert htmlit_deck.load(run.session_id)["story"] == _medium(htmlit_deck.with_product_docs(pasted, keep_from=pasted))


def test_a_model_story_with_no_deck_keeps_the_stored_lines(writer_env):
    """Correction 13: ``deck`` is optional in the schema, and a model story without one must not drop a person's
    stored ``deck.lines``."""
    writer_env.store(_with_deck(POV, lines=_MY_LINES))
    no_deck = copy.deepcopy(POV)
    no_deck.pop("deck")
    no_deck["title"] = "MK-NO-DECK"
    # The story without a deck has whole-slide gaps, so the node retries once; both answers are the same.
    run = writer_env.run(
        answers=[{"story": copy.deepcopy(no_deck)}, {"story": copy.deepcopy(no_deck)}], intent="edit"
    )
    assert run.updates == {"htmlit_saved": scoped(run.turn_id, True)}
    stored = htmlit_deck.load(run.session_id)
    expected = htmlit_deck.with_product_docs(copy.deepcopy(no_deck))
    expected["deck"] = {"builds": copy.deepcopy(MEDIUM), "lines": _MY_LINES}  # Task 17a (C1): the effective builds
    assert stored["version"] == 2 and stored["story"] == expected


# ---------------------------------------------------------------------------
# Task 13: the reply says what changed, and lists names with no docs page
# ---------------------------------------------------------------------------

GOV = json.loads((FIX / "governance_pov.json").read_text())  # save point 1's shape: four governance products
SLIDE_6 = "One platform, governed in one layer"
SLIDE_6_REQUEST = "update slide 6 to have aws databricks doc links per item"
SLIDE_6_CHANGES = {"target_positions": [5], "operations": [], "deck_changes": None}
UNLISTED = {"name": "Partner identity provider", "layer": "Unified governance", "c": "Control",
            "shows": "People sign in once."}
DOCS_GAPS_LEAD = "These names on the platform slide have no docs page in Tellr's list, so they show without a link:"
ABAC_PAGE = "https://docs.databricks.com/aws/en/data-governance/unity-catalog/abac/"
FILTERS_AND_MASKS_PAGE = "https://docs.databricks.com/aws/en/data-governance/unity-catalog/filters-and-masks/"


def _gov_product(name, shows, **extra):
    return {"name": name, "layer": "Unified governance", "c": "Control", "shows": shows, **extra}


def _save_point_2(story: dict) -> dict:
    """The model's answer on 2026-12-11: five governance products added, ABAC policies on another product's page."""
    out = copy.deepcopy(story)
    uc, binding, masks, audit = out["products"]
    out["products"] = [
        uc,
        _gov_product("Account groups", "Groups of people get access together."),
        _gov_product("Grants and privileges", "Each group gets only the privileges it needs."),
        binding,
        masks,
        _gov_product("ABAC policies", "Tags decide who sees which rows and columns.", docs=FILTERS_AND_MASKS_PAGE),
        _gov_product("Governed tags", "Tags mark sensitive data once."),
        audit,
        _gov_product("System tables", "Access history is queryable."),
    ]
    return out


def _with_unlisted(story: dict) -> dict:
    out = copy.deepcopy(story)
    out["products"].append(dict(UNLISTED))
    return out


def _docs_gaps_block(*names) -> str:
    return "\n\n" + DOCS_GAPS_LEAD + "\n" + "\n".join(f"- {n}" for n in names)


def test_the_docs_gaps_lead_is_exact():
    assert getattr(sw, "DOCS_GAPS_LEAD", None) == DOCS_GAPS_LEAD


def test_topic_sections_is_each_topic_s_section_by_id():
    deck = htmlit_deck.render(POV, "deck.html")
    got = htmlit_deck.topic_sections(deck)
    assert list(got.items()) == list(_sections(POV).items())
    assert list(got) == [t.id for t in htmlit_deck.topics(POV)]


def test_slide_6_answered_unchanged_says_it_did_not_change(writer_env):
    """The reported turn, with the model answering the story as it was: the reply never claims a change."""
    stored = htmlit_deck.with_product_docs(GOV)
    writer_env.store(stored)
    run = writer_env.run(answers=[{"story": copy.deepcopy(stored)}], intent="edit",
                         user_request=SLIDE_6_REQUEST, htmlit_changes=SLIDE_6_CHANGES)
    [reply] = run.replies
    assert reply.text == _revised(GOV) + f"\nSlide 6, {SLIDE_6}, did not change."
    assert "Changed:" not in reply.text


def test_slide_6_with_the_governance_products_added_lists_exactly_the_links_added(writer_env):
    stored = htmlit_deck.with_product_docs(GOV)
    writer_env.store(stored)
    answer = _save_point_2(stored)
    # Task 15: "ABAC" is not spelled out on the deck, so the answer gets the one retry with that finding fed back; the
    # model answers the same story again, and the reply lists the finding after the change lines.
    run = writer_env.run(answers=[{"story": answer}, {"story": copy.deepcopy(answer)}], intent="edit",
                         user_request=SLIDE_6_REQUEST, htmlit_changes=SLIDE_6_CHANGES)
    assert run.model_calls == 2
    assert run.built[1].errors == [
        'deck: unexpanded-acronym "ABAC": spell it out where it first appears, as Full Name (ABAC)']
    [reply] = run.replies
    # The added products also show on the intro, story and four-reasons topics, so those changed too.
    assert reply.text == "\n".join([
        _revised(answer),
        "Changed: slide 3, Today's conversation, from requests to rules.",
        "Changed: slide 4, One catalog, one set of rules.",
        "Changed: slide 5, Four reasons to trust the rules.",
        f"Changed: slide 6, {SLIDE_6}. Links added: Account groups, Grants and privileges, ABAC policies, "
        "Governed tags, System tables.",
    ]) + ("\n\nhtml-it's writing check still flags these on the slides or the talk track:\n"
          '- "ABAC" is not spelled out where it first appears. Write the full name first, then "(ABAC)".')
    saved = htmlit_deck.load(run.session_id)["story"]
    by_name = {p["name"]: p.get("docs") for p in saved["products"]}
    assert by_name["ABAC policies"] == ABAC_PAGE
    assert by_name["Account groups"] == "https://docs.databricks.com/aws/en/admin/users-groups/groups"
    assert by_name["Grants and privileges"] == (
        "https://docs.databricks.com/aws/en/data-governance/unity-catalog/manage-privileges/")
    assert by_name["Governed tags"] == "https://docs.databricks.com/aws/en/admin/governed-tags/"
    assert by_name["System tables"] == "https://docs.databricks.com/aws/en/admin/system-tables/"


def test_a_changed_link_is_listed_as_changed(writer_env):
    """The stored story kept another product's page (the old rule); the saved one carries the name's own page."""
    stored = htmlit_deck.with_product_docs(GOV)
    stored["products"][1]["docs"] = "https://docs.databricks.com/aws/en/data-governance/unity-catalog/"
    writer_env.store(stored)
    run = writer_env.run(answers=[{"story": copy.deepcopy(stored)}], intent="edit",
                         user_request=SLIDE_6_REQUEST, htmlit_changes=SLIDE_6_CHANGES)
    [reply] = run.replies
    assert reply.text == _revised(GOV) + (
        f"\nChanged: slide 6, {SLIDE_6}. Links changed: Catalog to workspace binding.")


def test_nothing_changed_says_so(writer_env):
    stored = htmlit_deck.with_product_docs(POV)
    writer_env.store(stored)
    run = writer_env.run(answers=[{"story": copy.deepcopy(POV)}], intent="edit")
    [reply] = run.replies
    assert reply.text == _revised(POV) + "\nNothing on the slides changed."


def test_a_first_build_keeps_today_s_reply(writer_env):
    run = writer_env.run(answers=[{"story": GOV}], intent="build")
    [reply] = run.replies
    assert reply.text == _wrote(GOV)


def test_a_write_reply_lists_the_names_with_no_docs_page(writer_env):
    story = _with_unlisted(GOV)
    run = writer_env.run(answers=[{"story": story}], intent="build")
    [reply] = run.replies
    assert reply.text == _wrote(story) + _docs_gaps_block("Partner identity provider")
    saved = htmlit_deck.load(run.session_id)["story"]
    assert "docs" not in saved["products"][-1]


def test_the_docs_gaps_block_follows_the_topic_gaps_block(writer_env):
    story = _with_unlisted(NO_WS)
    gaps = htmlit_deck.check_story(htmlit_deck.with_product_docs(story)).gaps
    assert gaps
    run = writer_env.run(answers=[{"story": story}, {"story": copy.deepcopy(story)}], intent="build")
    [reply] = run.replies
    assert reply.text == (
        _wrote(story) + "\n\n" + sw.GAPS_LEAD + "\n" + "\n".join(f"- {g}" for g in gaps)
        + _docs_gaps_block("Partner identity provider")
    )


def test_a_revise_reply_lists_the_names_with_no_docs_page_after_its_change_lines(writer_env):
    stored = htmlit_deck.with_product_docs(_with_unlisted(POV))
    writer_env.store(stored)
    answer = dict(copy.deepcopy(stored), title="Retitled")  # Task 15: "MK-RETITLED" now retries (acronyms)
    run = writer_env.run(answers=[{"story": answer}], intent="edit")
    assert run.model_calls == 1
    [reply] = run.replies
    assert reply.text == (_revised(answer) + "\nNothing on the slides changed."
                          + _docs_gaps_block("Partner identity provider"))


def test_a_pasted_story_lists_the_names_with_no_docs_page(writer_env):
    pasted = _with_unlisted(GOV)
    run = writer_env.run(answers=[], intent="build", user_request="```json\n" + json.dumps(pasted) + "\n```",
                         deck_spec=None)
    assert run.model_calls == 0
    [reply] = run.replies
    assert reply.text == _wrote(pasted) + _docs_gaps_block("Partner identity provider")


def test_a_pasted_story_with_a_docs_cloud_other_than_aws_or_azure_fails_at_once(writer_env):
    """A paste runs the docs checks (links=True): a docs cloud the deck cannot link to fails the turn, no retry."""
    pasted = copy.deepcopy(GOV)
    pasted.setdefault("deck", {})["docs_cloud"] = "gcp"
    assert htmlit_deck.check_story(htmlit_deck.with_product_docs(pasted, keep_from=pasted)).ok, "only links=True"
    run = writer_env.run(answers=[], intent="build", user_request="```json\n" + json.dumps(pasted) + "\n```",
                         deck_spec=None, raises=htmlit_deck.HtmlitStoryNotBuiltError)
    assert run.model_calls == 0
    assert run.error.errors == ['deck/docs_cloud: must be "aws" or "azure"']
    assert htmlit_deck.load(run.session_id) is None
    assert run.replies == []


def test_a_pasted_story_s_links_are_set_by_name_and_its_own_links_on_unlisted_names_kept(writer_env):
    own = "https://example.com/our-idp-runbook"
    pasted = copy.deepcopy(GOV)
    pasted["products"][0]["docs"] = FILTERS_AND_MASKS_PAGE  # another product's page, on a listed name
    pasted["products"].append(dict(UNLISTED, docs=own))
    run = writer_env.run(answers=[], intent="build", user_request="```json\n" + json.dumps(pasted) + "\n```",
                         deck_spec=None)
    assert run.model_calls == 0
    saved = htmlit_deck.load(run.session_id)["story"]
    assert [p.get("docs") for p in saved["products"]] == [
        "https://docs.databricks.com/aws/en/data-governance/unity-catalog/",
        "https://docs.databricks.com/aws/en/data-governance/unity-catalog/access-control/workspace-catalog-binding",
        FILTERS_AND_MASKS_PAGE,
        "https://docs.databricks.com/aws/en/admin/account-settings/audit-logs",
        own,
    ]
    assert saved == _medium(htmlit_deck.with_product_docs(pasted, keep_from=pasted))
    # The unlisted name keeps the paste's own link, so it is no docs gap: the reply has no block.
    [reply] = run.replies
    assert reply.text == _wrote(pasted)


def test_a_model_answer_keeps_a_person_s_link_on_an_unlisted_name_and_cannot_add_one(writer_env):
    own = "https://example.com/our-idp-runbook"
    stored = htmlit_deck.with_product_docs(GOV)
    stored["products"].append(dict(UNLISTED, docs=own))
    stored["products"].append(_gov_product("Our data hub", "One place for shared tables."))
    writer_env.store(stored)
    answer = copy.deepcopy(stored)
    answer["products"][-1]["docs"] = "https://example.com/the-model-s-link"
    run = writer_env.run(answers=[{"story": answer}], intent="edit")
    saved = htmlit_deck.load(run.session_id)["story"]
    assert saved["products"][-2]["docs"] == own
    assert "docs" not in saved["products"][-1]
    # Only the unlisted name that ends with no link is a docs gap; the kept link is not.
    [reply] = run.replies
    assert reply.text == _revised(answer) + "\nNothing on the slides changed." + _docs_gaps_block("Our data hub")


def test_an_azure_deck_keeps_its_docs_cloud_across_a_revise(writer_env):
    azure = copy.deepcopy(GOV)
    azure["deck"]["docs_cloud"] = "azure"
    stored = htmlit_deck.with_product_docs(azure)
    assert all(p["docs"].startswith("https://learn.microsoft.com/en-us/azure/databricks/")
               for p in stored["products"])
    writer_env.store(stored)
    # The model left docs_cloud out. Task 15: a lower-case marker title, because "MK-AZURE-REVISE" now retries.
    answer = dict(copy.deepcopy(GOV), title="Azure revise")
    assert "docs_cloud" not in answer["deck"]
    run = writer_env.run(answers=[{"story": answer}], intent="edit")
    assert run.model_calls == 1
    saved = htmlit_deck.load(run.session_id)["story"]
    assert saved["deck"]["docs_cloud"] == "azure"
    assert [p["docs"] for p in saved["products"]] == [
        htmlit_deck.docs_page(p["name"], "azure") for p in saved["products"]]
    assert saved == _medium(htmlit_deck.with_product_docs(dict(answer, deck=dict(answer["deck"], docs_cloud="azure"))))


def test_an_answer_that_names_the_aws_docs_switches_back(writer_env):
    azure = copy.deepcopy(GOV)
    azure["deck"]["docs_cloud"] = "azure"
    writer_env.store(htmlit_deck.with_product_docs(azure))
    answer = copy.deepcopy(GOV)
    answer["deck"]["docs_cloud"] = "aws"
    run = writer_env.run(answers=[{"story": answer}], intent="edit",
                         user_request="switch back to the AWS docs")
    saved = htmlit_deck.load(run.session_id)["story"]
    assert saved["deck"]["docs_cloud"] == "aws"
    assert [p["docs"] for p in saved["products"]] == [
        htmlit_deck.docs_page(p["name"], "aws") for p in saved["products"]]
    assert all(p["docs"].startswith("https://docs.databricks.com/aws/en/") for p in saved["products"])
