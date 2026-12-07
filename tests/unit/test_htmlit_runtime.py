"""``AgentRuntime.run_code_owned_prompt``: a code-owned prompt on a pinned definition.

The html-it story writer is not a Graph Release role.  It borrows a pinned
definition (its endpoint and limits) and sends its own prompt and schema.  These
tests pin how that path differs from ``run``, and only that: resolution and
definition validation are ``run``'s; the registry's ``compose`` and the
assembler's ``assemble`` are skipped; the answer is validated against the
caller's schema; and the identity record names ``prompt_owner="htmlit"``.
"""

from __future__ import annotations

import dataclasses
from types import SimpleNamespace
from typing import Any

import pytest
from pydantic import BaseModel

from src.services.agent_runtime import (
    AgentAssemblyContext,
    AgentRuntime,
    ModelProviderUnavailableError,
    ProtectedPromptIdentity,
    UnknownAgentKeyError,
    saved_model_configuration,
)
from src.services.agent_runtime_identity import (
    AgentInvocationIdentity,
    RecordingAgentInvocationIdentitySink,
)
from src.services.agent_schema_registry import AgentOutputValidationError
from src.services.agent_schema_types import SchemaOverlay
from src.services.agent_tools.toolset import AgentToolset
from src.services.graph_definition_manifest import (
    ContentIdentity,
    definition_content_hash,
    load_graph_v1_manifest,
    schema_contract_identity,
)
from src.services.persisted_graph_release import (
    PersistedConfigurationUnavailableError,
    PinnedInvocationEndpointError,
    ResolvedDefinition,
)


class StoryAnswer(BaseModel):
    story: dict[str, Any]


class FakeAdapter:
    def __init__(self, answer=None, unavailable=False):
        self.answer, self.unavailable, self.calls = answer, unavailable, []
        self.tool_calls: list[Any] = []

    def invoke(self, *, agent_key, configuration, schema, prompt):
        self.calls.append(
            SimpleNamespace(
                agent_key=agent_key, configuration=configuration, schema=schema, prompt=prompt
            )
        )
        if self.unavailable:
            raise ModelProviderUnavailableError("endpoint down")
        return self.answer

    def invoke_with_tools(self, *, agent_key, configuration, schema, prompt, toolset):
        # Present so a toolset is refused by the code-owned path itself, never by
        # the runtime's "adapter cannot run tools" guard.
        self.tool_calls.append(SimpleNamespace(agent_key=agent_key, prompt=prompt))
        return self.answer


def _builder_content():
    return next(d for d in load_graph_v1_manifest().definitions if d.agent_key == "builder")


def _loader_for(content, resolves: list | None = None):
    def resolve(graph_release_id, agent_key):
        if resolves is not None:
            resolves.append((graph_release_id, agent_key))
        return ResolvedDefinition(
            graph_version=3,
            graph_release_id=graph_release_id,
            agent_key=agent_key,
            agent_definition_revision_id=41,
            content_hash=definition_content_hash(content),
            content=content,
        )

    return SimpleNamespace(resolve=resolve)


def _runtime(adapter):
    content = _builder_content()
    loader = _loader_for(content)
    sink = RecordingAgentInvocationIdentitySink()
    return AgentRuntime(persisted_release_loader=loader, model_adapter=adapter, identity_sink=sink), sink, content


CTX = AgentAssemblyContext(False, root_session_id="owner", actor_session_id="actor")


# --- the brief's five tests -------------------------------------------------


def test_it_uses_the_pinned_builder_config_and_records_prompt_owner():
    adapter = FakeAdapter(answer=StoryAnswer(story={"title": "x"}))
    rt, sink, content = _runtime(adapter)
    result = rt.run_code_owned_prompt("builder", 11, "PROMPT", StoryAnswer, CTX)
    [call] = adapter.calls
    assert call.prompt == "PROMPT" and call.schema is StoryAnswer and call.agent_key == "builder"
    assert call.configuration == saved_model_configuration(content.model)
    [identity] = sink.calls
    assert (identity.agent_key, identity.graph_release_id, identity.agent_definition_revision_id) == ("builder", 11, 41)
    assert identity.prompt_owner == "htmlit"
    assert (identity.root_session_id, identity.actor_session_id) == ("owner", "actor")
    assert isinstance(result.output, StoryAnswer) and result.output.story == {"title": "x"}


def test_every_other_call_records_no_prompt_owner():
    from tests.fixtures.deterministic_model_adapter import DeterministicFakeModelAdapter

    rt, sink, _ = _runtime(DeterministicFakeModelAdapter())
    rt.run("builder", 11, {"message": "m"}, AgentAssemblyContext(False))
    assert sink.calls[-1].prompt_owner is None


def test_an_unknown_key_is_refused_before_resolution():
    rt, sink, _ = _runtime(FakeAdapter())
    with pytest.raises(UnknownAgentKeyError):
        rt.run_code_owned_prompt("story_writer", 11, "P", StoryAnswer, CTX)
    assert sink.calls == []


def test_provider_unavailable_maps_to_pinned_endpoint_error():
    rt, _, _ = _runtime(FakeAdapter(unavailable=True))
    with pytest.raises(PinnedInvocationEndpointError):
        rt.run_code_owned_prompt("builder", 11, "P", StoryAnswer, CTX)


def test_an_answer_that_does_not_validate_raises_the_runtime_s_output_error():
    class NotAStory(BaseModel):
        story: str

    rt, _, _ = _runtime(FakeAdapter(answer=NotAStory(story="not an object")))
    with pytest.raises(AgentOutputValidationError):
        rt.run_code_owned_prompt("builder", 11, "P", StoryAnswer, CTX)


# --- behavioural pins beyond the brief's five ---------------------------------


def test_prompt_owner_is_the_last_identity_field_and_defaults_to_none():
    names = [f.name for f in dataclasses.fields(AgentInvocationIdentity)]
    assert names[-1] == "prompt_owner"
    identity = AgentInvocationIdentity(
        graph_version=1,
        graph_release_id=2,
        agent_key="builder",
        agent_definition_revision_id=3,
        content_hash="h",
    )
    assert identity.prompt_owner is None


def test_a_plain_run_still_records_one_attempt_with_no_prompt_owner():
    from tests.fixtures.deterministic_model_adapter import DeterministicFakeModelAdapter

    adapter = DeterministicFakeModelAdapter()
    rt, sink, _ = _runtime(adapter)
    rt.run("builder", 11, {"message": "m"}, AgentAssemblyContext(False))
    [identity] = sink.calls
    assert identity.prompt_owner is None
    # ``run`` still hands the adapter the registry-composed model, not a caller schema.
    assert adapter.calls[0].schema is not StoryAnswer


def test_the_prompt_goes_to_the_model_byte_for_byte_with_no_assembly_or_composition(
    monkeypatch,
):
    adapter = FakeAdapter(answer=StoryAnswer(story={"a": 1}))
    rt, _, content = _runtime(adapter)
    resolved_bundles: list[Any] = []
    real_resolve_bundle = rt._prompt_assembler.resolve_bundle

    def recording_resolve_bundle(identity):
        resolved_bundles.append(identity)
        return real_resolve_bundle(identity)

    def must_not_compose(*args, **kwargs):
        raise AssertionError("a code-owned prompt must not compose a registry schema")

    def must_not_assemble(*args, **kwargs):
        raise AssertionError("a code-owned prompt must not be assembled")

    monkeypatch.setattr(rt._prompt_assembler, "resolve_bundle", recording_resolve_bundle)
    monkeypatch.setattr(rt._schema_registry, "compose", must_not_compose)
    monkeypatch.setattr(rt._prompt_assembler, "assemble", must_not_assemble)

    prompt = "  Line one\n\n\tLine two with trailing space \n{\"json\": true}\n"
    rt.run_code_owned_prompt("builder", 11, prompt, StoryAnswer, CTX)

    [call] = adapter.calls
    assert call.prompt == prompt
    assert call.schema is StoryAnswer
    assert resolved_bundles == [content.protected_assembly]
    assert adapter.tool_calls == []


def test_the_diagnostics_describe_the_code_owned_call():
    adapter = FakeAdapter(answer=StoryAnswer(story={"title": "x"}))
    rt, sink, content = _runtime(adapter)
    prompt = "THE PROMPT\n"
    result = rt.run_code_owned_prompt("builder", 11, prompt, StoryAnswer, CTX)

    diagnostics = result.diagnostics
    assert diagnostics.agent_key == "builder"
    assert diagnostics.definition_version == 41
    assert diagnostics.assembled_prompt == prompt
    assert diagnostics.assembly_stages == ()
    assert diagnostics.model_configuration == saved_model_configuration(content.model)
    assert diagnostics.schema_contract == schema_contract_identity(
        "builder", content.schema_contract
    )
    assert diagnostics.protected_prompt == ProtectedPromptIdentity(
        version=content.protected_assembly.version,
        digest=content.protected_assembly.digest,
    )
    assert dict(diagnostics.additional_fields) == {}
    assert diagnostics.latency_ms >= 0

    [identity] = sink.calls
    assert identity.graph_version == 3
    assert identity.content_hash == definition_content_hash(content)
    [success] = sink.successes
    assert success.identity is identity
    assert dict(success.additional_fields) == {}
    assert sink.error_classes == []


def test_a_look_alike_answer_is_revalidated_into_the_caller_s_schema():
    class LookAlike(BaseModel):
        story: dict[str, Any]

    rt, _, _ = _runtime(FakeAdapter(answer=LookAlike(story={"title": "x", "n": [1, 2]})))
    result = rt.run_code_owned_prompt("builder", 11, "P", StoryAnswer, CTX)

    assert type(result.output) is StoryAnswer
    assert result.output.story == {"title": "x", "n": [1, 2]}


def test_an_invalid_answer_is_an_output_error_with_the_canonical_field_issue():
    class NotAStory(BaseModel):
        story: str

    rt, sink, _ = _runtime(FakeAdapter(answer=NotAStory(story="not an object")))
    with pytest.raises(AgentOutputValidationError) as raised:
        rt.run_code_owned_prompt("builder", 11, "P", StoryAnswer, CTX)

    assert type(raised.value) is AgentOutputValidationError
    assert [issue.code for issue in raised.value.issues] == ["output_invalid_canonical_field"]
    # Validated inside the recorded call: one attempt, recorded as this error.
    assert len(sink.calls) == 1 and sink.calls[0].prompt_owner == "htmlit"
    assert sink.successes == []
    assert sink.error_classes == ["AgentOutputValidationError"]


def test_a_toolset_is_refused_and_the_model_is_never_called():
    adapter = FakeAdapter(answer=StoryAnswer(story={}))
    rt, _, _ = _runtime(adapter)
    context = AgentAssemblyContext(
        False,
        root_session_id="owner",
        actor_session_id="actor",
        toolset=AgentToolset(tools=()),
    )
    with pytest.raises(TypeError, match="a code-owned prompt runs no tools"):
        rt.run_code_owned_prompt("builder", 11, "P", StoryAnswer, context)

    assert adapter.calls == []
    assert adapter.tool_calls == []


def test_an_unknown_key_never_reaches_the_loader_or_the_model():
    resolves: list[Any] = []
    adapter = FakeAdapter(answer=StoryAnswer(story={}))
    sink = RecordingAgentInvocationIdentitySink()
    rt = AgentRuntime(
        persisted_release_loader=_loader_for(_builder_content(), resolves),
        model_adapter=adapter,
        identity_sink=sink,
    )
    with pytest.raises(UnknownAgentKeyError):
        rt.run_code_owned_prompt("story_writer", 11, "P", StoryAnswer, CTX)

    assert resolves == []
    assert adapter.calls == []
    assert sink.calls == []


def test_the_pinned_release_and_role_are_what_the_loader_resolves():
    resolves: list[Any] = []
    adapter = FakeAdapter(answer=StoryAnswer(story={}))
    rt = AgentRuntime(
        persisted_release_loader=_loader_for(_builder_content(), resolves),
        model_adapter=adapter,
        identity_sink=RecordingAgentInvocationIdentitySink(),
    )
    rt.run_code_owned_prompt("builder", 17, "P", StoryAnswer, CTX)
    assert resolves == [(17, "builder")]


def _sqlalchemy_failing_loader():
    from sqlalchemy.exc import OperationalError

    def _fail(graph_release_id, agent_key):
        raise OperationalError("SELECT 1", {}, Exception("down"))

    return SimpleNamespace(resolve=_fail)


def _mismatched_role_loader():
    # The definition says "builder" but its content is the architect's.
    architect = next(
        d for d in load_graph_v1_manifest().definitions if d.agent_key == "architect"
    )
    return _loader_for(architect)


def _unresolvable_bundle_loader():
    content = _builder_content().model_copy(
        update={"protected_assembly": ContentIdentity(version=999, digest="0" * 64)}
    )
    return _loader_for(content)


def _v1_overlay_loader():
    # The frozen v1 schema contract admits no overlay; the code-owned path keeps
    # that refusal even though it skips the registry's compose.
    content = _builder_content().model_copy(
        update={"schema_overlay": SchemaOverlay(additional_optional_fields=("diagnostic_notes",))}
    )
    return _loader_for(content)


@pytest.mark.parametrize(
    ("make_loader", "expected_code"),
    [
        (_sqlalchemy_failing_loader, "lakebase_unavailable"),
        (_mismatched_role_loader, "invalid_persisted_definition"),
        (_unresolvable_bundle_loader, "protected_bundle_unavailable"),
        (_v1_overlay_loader, "schema_contract_unavailable"),
    ],
    ids=[
        "loader_sqlalchemy_error",
        "content_role_mismatch",
        "protected_bundle_unresolvable",
        "v1_contract_with_an_overlay",
    ],
)
def test_the_definition_is_validated_and_fails_exactly_as_run_fails(make_loader, expected_code):
    def runtime():
        adapter = FakeAdapter(answer=StoryAnswer(story={}))
        sink = RecordingAgentInvocationIdentitySink()
        rt = AgentRuntime(
            persisted_release_loader=make_loader(), model_adapter=adapter, identity_sink=sink
        )
        return rt, adapter, sink

    run_rt, _, _ = runtime()
    with pytest.raises(PersistedConfigurationUnavailableError) as from_run:
        run_rt.run("builder", 11, {"message": "m"}, AgentAssemblyContext(False))

    rt, adapter, sink = runtime()
    with pytest.raises(PersistedConfigurationUnavailableError) as from_code_owned:
        rt.run_code_owned_prompt("builder", 11, "P", StoryAnswer, CTX)

    assert from_code_owned.value.code == from_run.value.code == expected_code
    assert adapter.calls == []
    assert sink.calls == []


# --- final review M1: prompt_owner reaches the production log record --------


def _logging_runtime(adapter, logger):
    from src.services.agent_runtime_identity import LoggingAgentInvocationIdentitySink

    content = _builder_content()
    sink = LoggingAgentInvocationIdentitySink(logger=logger)
    return AgentRuntime(
        persisted_release_loader=_loader_for(content), model_adapter=adapter, identity_sink=sink
    )


def _emitted(record) -> set:
    from tests.fixtures.log_records import STANDARD_LOG_RECORD_ATTRS

    return {name for name in vars(record) if name not in STANDARD_LOG_RECORD_ATTRS}


#: The success and error records of every other call (``test_persisted_agent_runtime.py``
#: pins these exactly); a code-owned call adds ``prompt_owner`` and nothing else.
_IDENTITY_AND_ERROR = {
    "graph_version", "graph_release_id", "agent_key", "agent_definition_revision_id",
    "content_hash", "outcome", "error_class",
}


def test_a_code_owned_call_logs_its_prompt_owner_on_success_and_error(caplog):
    import logging

    logger = logging.getLogger("test.htmlit.runtime.prompt_owner")
    rt = _logging_runtime(FakeAdapter(answer=StoryAnswer(story={"title": "x"})), logger)
    with caplog.at_level(logging.INFO, logger=logger.name):
        rt.run_code_owned_prompt("builder", 11, "PROMPT", StoryAnswer, CTX)
    record = caplog.records[-1]
    assert record.outcome == "success"
    assert record.prompt_owner == "htmlit"
    assert _emitted(record) == _IDENTITY_AND_ERROR | {"additional_field_names", "prompt_owner"}
    assert not hasattr(record, "root_session_id") and not hasattr(record, "actor_session_id")

    rt = _logging_runtime(FakeAdapter(unavailable=True), logger)
    with caplog.at_level(logging.INFO, logger=logger.name):
        with pytest.raises(PinnedInvocationEndpointError):
            rt.run_code_owned_prompt("builder", 11, "PROMPT", StoryAnswer, CTX)
    record = caplog.records[-1]
    assert record.outcome == "error"
    assert record.prompt_owner == "htmlit"
    assert _emitted(record) == _IDENTITY_AND_ERROR | {"prompt_owner"}


def test_every_other_call_logs_no_prompt_owner(caplog):
    import logging

    from tests.fixtures.deterministic_model_adapter import DeterministicFakeModelAdapter

    logger = logging.getLogger("test.htmlit.runtime.no_prompt_owner")
    rt = _logging_runtime(DeterministicFakeModelAdapter(), logger)
    with caplog.at_level(logging.INFO, logger=logger.name):
        rt.run("builder", 11, {"message": "m"}, AgentAssemblyContext(False))
    record = caplog.records[-1]
    assert not hasattr(record, "prompt_owner")
    assert _emitted(record) == _IDENTITY_AND_ERROR | {"additional_field_names"}
