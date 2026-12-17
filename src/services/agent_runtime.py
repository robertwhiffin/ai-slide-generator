"""One invocation seam for Tellr's seven model-driven Graph Nodes.

Agent Definitions are resolved only from persisted Graph Releases in Lakebase,
through a :class:`~src.services.persisted_graph_release.ResolvedDefinitionLoader`
(``PersistedGraphReleaseLoader`` in production).  There is no code-owned
definition source: prompt assembly, schema resolution, model construction,
invocation, and diagnostics all live behind :class:`AgentRuntime` and act only on
the resolved, persisted content.

Foreman is deliberately absent.  It is deterministic routing code, not an Agent
Definition, and an attempt to resolve it fails as an unknown model-driven role.
"""

from __future__ import annotations

import json
import logging
import time
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from functools import lru_cache, partial
from typing import TYPE_CHECKING, Any, Callable, Literal, Protocol

import httpx
import openai
import requests
from databricks.sdk.errors import (
    Aborted,
    DeadlineExceeded,
    InternalError,
    NotFound,
    OperationFailed,
    PermissionDenied,
    ResourceDoesNotExist,
    Unauthenticated,
)
from pydantic import BaseModel, ValidationError
from pydantic_core import to_jsonable_python
from sqlalchemy.exc import SQLAlchemyError

from src.core.databricks_client import DatabricksClientError

# ``RecordingAgentInvocationIdentitySink`` is an explicit re-export: tests import
# it from this module (C14).
from src.services.agent_runtime_identity import (
    AgentInvocationIdentity,
    AgentInvocationIdentitySink,
    LoggingAgentInvocationIdentitySink,
)
from src.services.agent_runtime_identity import (
    RecordingAgentInvocationIdentitySink as RecordingAgentInvocationIdentitySink,
)
from src.services.agent_schema_registry import (
    V1_SCHEMA_IDENTITIES,
    AgentOutputValidationError,
    AgentSchemaRegistry,
    SchemaOverlayValidationError,
)
from src.services.agent_schema_types import (
    JsonValue,
    SchemaContractIdentity,
    SchemaValidationIssue,
    ValidatedAgentOutput,
    freeze_json_containers,
)
from src.services.graph_configuration_content import GraphConfigurationIntegrityError
from src.services.graph_definition_manifest import (
    DefinitionContent,
    ModelConfiguration,
    definition_content_hash,
    schema_contract_identity,
)
from src.services.model_calls import (
    DEFAULT_RETRY_POLICY,
    TRANSIENT_FAULT_KINDS,
    FairCallLimiter,
    ModelRefusalError,
    RetryPolicy,
    call_model,
    current_call_group,
    get_model_call_limiter,
    model_fault_kind,
)
from src.services.persisted_graph_release import (
    PersistedConfigurationUnavailableError,
    PersistedGraphReleaseLoader,
    PersistedRuntimeError,
    PinnedInvocationEndpointError,
    ResolvedDefinition,
    ResolvedDefinitionLoader,
)
from src.services.prompt_assembler import (
    PromptAssembler,
    PromptAssemblyRejected,
    ProtectedAssemblyBundleUnavailable,
    ResolvedPromptStage,
)

if TYPE_CHECKING:
    # Type-only: the tool loop imports ``ToolAccessError`` lazily, so this
    # module never imports the tools package at load time (no cycle).
    from src.services.agent_tools.toolset import AgentTool, AgentToolset

MODEL_DRIVEN_AGENT_KEYS = (
    "architect",
    "data_analyst",
    "builder",
    "build_reviewer",
    "fixer",
    "fix_reviewer",
    "deck_reviewer",
)
_MODEL_DRIVEN_AGENT_KEY_SET = frozenset(MODEL_DRIVEN_AGENT_KEYS)
logger = logging.getLogger(__name__)


class AgentRuntimeError(RuntimeError):
    """Base class for failures at the AgentRuntime interface."""


class UnknownAgentKeyError(AgentRuntimeError):
    """The requested key is not one of the seven model-driven roles."""


class IncompatibleSchemaContractError(AgentRuntimeError):
    """A definition names a schema contract that is not valid for its role."""


class ModelProviderUnavailableError(AgentRuntimeError):
    """A pinned serving endpoint or its transport is unavailable."""


@dataclass(frozen=True)
class ProtectedPromptIdentity:
    version: int
    digest: str


@dataclass(frozen=True)
class AgentModelConfiguration:
    """One role's saved model configuration.

    ``temperature`` and ``top_p`` are stored, hashed and published as saved, but
    they are NOT sent to the model (ws2a follow-up A): newer Claude models on
    Unity AI Gateway reject sampling parameters with a 400.  Only
    ``endpoint_name`` and ``max_tokens`` reach the provider.
    """

    endpoint_name: str
    temperature: float
    max_tokens: int
    top_p: float


@dataclass(frozen=True)
class AgentAssemblyContext:
    """The fourth and last argument every production ``run(...)`` call passes.

    ``design_system_active`` steers prompt assembly.  The two session IDs do
    not: ``PromptAssembler`` reads only ``design_system_active`` off this object,
    so they reach the identity sink and nothing else — never the prompt, never
    the model.  They ride here rather than on a fifth parameter because
    ``AgentRuntime.run``'s arity is pinned at four positional arguments and zero
    keywords across all ten call sites by #265's
    ``test_every_production_runtime_call_passes_all_four_pinned_arguments``.

    ``toolset`` rides here for the same reason.  When set, ``_run_resolved``
    runs the adapter's tool-calling loop instead of its single structured-output
    call; it never reaches the prompt.  It is ``compare=False``: a toolset is
    mutable per-invocation state (calls made, access errors), not part of the
    context's value, and it is unhashable.  Two node families set it: the data
    analyst (Genie One) and, for a deck with a deck style on an active design
    system, the builder and the fixer (the brand-asset search, deck style
    addendum A).  Every other caller leaves ``None`` and gets the single call.
    """

    design_system_active: bool
    # See AgentInvocationIdentity for why these default rather than being required.
    root_session_id: str = ""
    actor_session_id: str = ""
    toolset: AgentToolset | None = field(default=None, compare=False)


@dataclass(frozen=True)
class AgentInvocationDiagnostics:
    agent_key: str
    definition_version: int
    assembled_prompt: str
    model_configuration: AgentModelConfiguration
    protected_prompt: ProtectedPromptIdentity
    schema_contract: SchemaContractIdentity
    assembly_stages: tuple[ResolvedPromptStage, ...]
    latency_ms: float
    additional_fields: Mapping[str, JsonValue] = field(default_factory=dict)

    def __post_init__(self) -> None:
        """Freeze the optional projection recursively (#260's standing rule).

        The runtime copies the registry's already-frozen mapping in, so this is
        normally a re-freeze of frozen values.  It is unconditional so that any
        other construction site cannot hand diagnostics a mutable container.
        """
        object.__setattr__(
            self,
            "additional_fields",
            freeze_json_containers(dict(self.additional_fields)),
        )


@dataclass(frozen=True)
class AgentInvocationResult:
    output: BaseModel
    diagnostics: AgentInvocationDiagnostics


class AgentModelAdapter(Protocol):
    def invoke(
        self,
        *,
        agent_key: str,
        configuration: AgentModelConfiguration,
        schema: type[BaseModel],
        prompt: str,
    ) -> BaseModel: ...


def saved_model_configuration(model: ModelConfiguration) -> AgentModelConfiguration:
    """Convert one saved model record to the configuration a model is built with.

    The runtime and the #266 saved-candidate probe both use this, so a probe
    exercises exactly the sampling values a persisted invocation would.
    """
    return AgentModelConfiguration(
        endpoint_name=model.endpoint_name,
        temperature=float(model.temperature),
        max_tokens=int(model.max_tokens),
        top_p=float(model.top_p),
    )


def bind_structured_output_model(
    *,
    model_factory: Callable[..., Any],
    workspace_client: Any,
    configuration: AgentModelConfiguration,
    schema: type[BaseModel],
    transport_options: Mapping[str, Any] | None = None,
    extra_tools: Sequence[Mapping[str, Any]] = (),
    agent_key: str = "model",
) -> Any:
    """The one structured-output binding seam; it returns the bound model.

    Both ``DatabricksModelAdapter.invoke`` and the #266 saved-candidate probe
    construct their model here, with the exact configured endpoint and the
    caller's runtime-identity ``workspace_client``, then bind ``schema``.  It
    catches nothing: each caller owns its own failure classification, so the
    probe can still tell a permission denial from a transport failure while the
    runtime keeps collapsing both.  ``transport_options`` is a request bound
    for the two admin-request callers only: the #266 probe, and the #267
    test-run adapter built by ``get_agent_test_runtime``.  The production
    runtime adapter passes ``{"max_retries": 0}``: Tellr's own retries
    (``call_model``) replace the SDK's.

    What is sent (ws2a follow-up A): the model is constructed with the endpoint
    and ``max_tokens`` only.  The saved ``temperature`` / ``top_p`` are never
    sent — newer Claude models reject them ("does not support the temperature
    parameter").  ``schema`` is bound as the one tool with
    ``tool_choice="auto"``: this is ``ChatDatabricks.with_structured_output``'s
    function-calling branch, whose forced tool choice (``type "tool"``) newer
    models also reject.  Under ``auto`` a model may reply without calling the
    tool; the parser then yields ``None`` and :func:`_require_structured_output`
    raises ``OutputParserException``, the same parse-error class a malformed
    tool call raises (see ``is_provider_parse_error``).

    Only while a #267 test run's model call is in flight (its ``RunObservation``
    is the observed run) is the bound model given a callback that records the
    provider's reported token usage onto that observation.  The binding itself
    is unchanged — no ``include_raw`` — so parsing and its errors are
    production's; production ``run`` observes nothing and gets exactly
    the plain structured-output binding of ``schema``.

    ``extra_tools`` is the tool loop's (``DatabricksModelAdapter.invoke_with_tools``):
    provider tool dicts bound beside ``schema`` in the same one binding, still
    ``tool_choice="auto"``.  When any are given, the bound model is returned
    raw, without the parser chain: a reply may call a tool rather than the
    schema, and the loop reads the schema call itself.  A test run's context
    never carries a toolset, but the offline eval harness drives this same loop
    under an observation (``evals/harness/runner.py``), so an observed raw model
    gets the token callback too; it sums every round's reported usage.
    """
    # Imported lazily, like the chat model itself: the module stays import-light.
    from langchain_core.output_parsers.openai_tools import PydanticToolsParser
    from langchain_core.runnables import RunnableLambda

    model = model_factory(
        model=configuration.endpoint_name,
        max_tokens=configuration.max_tokens,
        workspace_client=workspace_client,
        **(transport_options or {}),
    )
    bound_model = model.bind_tools([schema, *extra_tools], tool_choice="auto")
    structured_model = (
        bound_model
        if extra_tools
        else (
            bound_model
            | RunnableLambda(partial(raise_if_refused, agent_key=agent_key))
            | RunnableLambda(_default_omitted_finding_objectives)
            | PydanticToolsParser(tools=[schema], first_tool_only=True)
            | RunnableLambda(_require_structured_output)
        )
    )
    observation = _OBSERVED_TEST_RUN.get()
    if observation is None:
        return structured_model
    return structured_model.with_config(callbacks=[_token_usage_callback(observation)])


def _default_omitted_finding_objectives(message: Any) -> Any:
    """Fill a finding's omitted ``objective`` from ``CRITERIA`` before parsing.

    Measured on Opus 5 (2026-10-12): the build reviewer sometimes emits a
    finding without ``objective``, ``Finding`` requires it, and the whole review
    fails validation — the slide is then placeheld although it was built and
    reviewed.  ``objective`` is a predicate about the CRITERION, not a judgement
    the model makes: ``_stamp_findings`` re-derives it from ``CRITERIA`` for
    every finding anyway, so the registry value is the one that would win.

    Defaulted HERE rather than on ``Finding`` because the output schemas are
    frozen by digest (``AgentSchemaRegistry``) and published releases pin those
    digests; a schema default would change the contract.  Only an ABSENT key on
    a finding naming a KNOWN criterion is filled — a present value, an unknown
    criterion or a non-dict entry is left for validation to judge as before.
    Returns a copy; the provider's message is never mutated.
    """
    from langchain_core.messages import AIMessage

    from src.domain.finding import CRITERIA

    if not isinstance(message, AIMessage) or not message.tool_calls:
        return message
    changed = False
    tool_calls = []
    for call in message.tool_calls:
        args = call.get("args")
        findings = args.get("findings") if isinstance(args, dict) else None
        if isinstance(findings, list):
            filled = []
            for finding in findings:
                if (
                    isinstance(finding, dict)
                    and "objective" not in finding
                    and finding.get("criterion") in CRITERIA
                ):
                    finding = {
                        **finding,
                        "objective": CRITERIA[finding["criterion"]].objective,
                    }
                    changed = True
                filled.append(finding)
            call = {**call, "args": {**args, "findings": filled}}
        tool_calls.append(call)
    if not changed:
        return message
    return message.model_copy(update={"tool_calls": tool_calls})


#: How FMAPI / the AI Gateway reports a declined request on the newer Claude models
#: (Opus 5 and 5.5, Sonnet 5.5, Haiku 5.5): HTTP 200, no tool call, 0-5 output tokens and
#: ``finish_reason: "content_filter"`` (Anthropic's ``stop_reason: "refusal"``, converted).
#: An HTTP 400 "Output blocked by content filtering policy" is a different, output-side
#: filter and stays a provider error.
_REFUSAL_FINISH_REASONS: frozenset[str] = frozenset({"content_filter"})


def raise_if_refused(message: Any, *, agent_key: str) -> Any:
    """Return *message*, or raise ``ModelRefusalError`` when the model declined.

    Checked before anything reads the reply: a refusal must end the call, never be
    nudged, parsed or retried (each repeat counts against the workspace's shared model
    profile).  Logged once here, as ``model_refused``, with the chat request id.
    """
    metadata = getattr(message, "response_metadata", None) or {}
    finish_reason = metadata.get("finish_reason")
    if finish_reason in _REFUSAL_FINISH_REASONS:
        logger.warning(
            "model_refused agent=%s finish_reason=%s request_id=%s",
            agent_key,
            finish_reason,
            current_call_group(),
        )
        raise ModelRefusalError(agent_key=agent_key, finish_reason=finish_reason)
    return message


def _content_blocks(content: Any) -> list[Mapping[str, Any]] | None:
    """*content* as a list of typed blocks, or ``None`` when it is plain text.

    The newer Claude models can send ``content`` as a block list that starts with a
    ``reasoning`` block, and ``ChatDatabricks`` serialises any non-string content to a JSON
    string, so a string that parses to a list of typed blocks is read as that list.
    """
    blocks = content
    if isinstance(content, str):
        if not content.lstrip().startswith("["):
            return None
        try:
            blocks = json.loads(content)
        except ValueError:
            return None
    if (
        isinstance(blocks, list)
        and blocks
        and all(isinstance(block, Mapping) and "type" in block for block in blocks)
    ):
        return blocks
    return None


def _visible_turn(message: Any) -> Any:
    """*message* with only its visible text, to be sent back as an assistant turn.

    A reasoning block (and anything else that is not a ``text`` block) is dropped: the
    model's reasoning must stay out of the visible turn, never be replayed as output.
    Plain-text content is returned unchanged.
    """
    blocks = _content_blocks(getattr(message, "content", None))
    if blocks is None:
        return message
    text = "".join(
        block["text"]
        for block in blocks
        if block.get("type") == "text" and isinstance(block.get("text"), str)
    )
    return message.model_copy(update={"content": text})


def _require_structured_output(parsed: Any) -> Any:
    """Refuse a reply that called no tool (``tool_choice="auto"`` permits one).

    The message is code-owned: provider text never reaches it.
    """
    if parsed is None:
        from langchain_core.exceptions import OutputParserException

        raise OutputParserException(
            "the model replied without calling the structured-output tool"
        )
    return parsed


def _token_count(value: Any) -> int | None:
    """A provider-reported count, or ``None``: only a non-negative ``int`` is a count."""
    if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
        return value
    return None


def _reported_token_usage(message: Any) -> tuple[int | None, int | None]:
    """The (input, output) token counts one provider message reports, if any.

    ``ChatDatabricks`` (databricks-langchain 0.9.0) leaves LangChain's standard
    ``usage_metadata`` unset and reports the completion's ``usage`` in
    ``response_metadata["usage"]`` (measured over a mock transport, #267 I-1);
    the standard field is still read first, then the OpenAI-style mappings.
    """
    usage_metadata = getattr(message, "usage_metadata", None)
    if isinstance(usage_metadata, Mapping):
        return (
            _token_count(usage_metadata.get("input_tokens")),
            _token_count(usage_metadata.get("output_tokens")),
        )
    response_metadata = getattr(message, "response_metadata", None)
    if isinstance(response_metadata, Mapping):
        for key in ("usage", "token_usage"):
            usage = response_metadata.get(key)
            if isinstance(usage, Mapping):
                return (
                    _token_count(usage.get("prompt_tokens")),
                    _token_count(usage.get("completion_tokens")),
                )
    return None, None


def _summed_count(total: int | None, count: int | None) -> int | None:
    """``total`` plus one more reported ``count``; ``None`` only while neither reported."""
    if count is None:
        return total
    return count if total is None else total + count


def _token_usage_callback(observation: RunObservation) -> Any:
    """A LangChain callback that copies the provider's reported usage onto ``observation``.

    One callback serves one binding, so one adapter call.  It records the sum
    over every provider call it sees: the tool loop
    (``DatabricksModelAdapter.invoke_with_tools``) makes one per round, and eval
    cost must count them all.  A run without tools makes exactly one, which is
    recorded as reported.

    ``langchain_core`` is imported lazily, like the chat model that fires it.
    """
    from langchain_core.callbacks import BaseCallbackHandler

    class _TokenUsageCallback(BaseCallbackHandler):
        def __init__(self) -> None:
            super().__init__()
            self.input_tokens: int | None = None
            self.output_tokens: int | None = None

        def on_llm_end(self, response: Any, **kwargs: Any) -> None:
            del kwargs
            for generations in response.generations:
                for generation in generations:
                    input_tokens, output_tokens = _reported_token_usage(
                        getattr(generation, "message", None)
                    )
                    if input_tokens is not None or output_tokens is not None:
                        self.input_tokens = _summed_count(self.input_tokens, input_tokens)
                        self.output_tokens = _summed_count(self.output_tokens, output_tokens)
                        _record_token_usage(
                            observation, self.input_tokens, self.output_tokens
                        )
                        return

    return _TokenUsageCallback()


#: A MODEL call's provider and transport failures.  Each is collapsed into
#: ``ModelProviderUnavailableError`` (and then ``PinnedInvocationEndpointError``
#: by the runtime).  Only the model call is wrapped: a tool's own failure, even
#: one of these types, is answered to the model in-band and never maps here.
_MODEL_PROVIDER_ERRORS: tuple[type[BaseException], ...] = (
    openai.APIConnectionError,
    openai.APITimeoutError,
    openai.APIStatusError,
    DatabricksClientError,
    NotFound,
    PermissionDenied,
    Unauthenticated,
    ResourceDoesNotExist,
    InternalError,
    Aborted,
    DeadlineExceeded,
    OperationFailed,
    requests.exceptions.RequestException,
    httpx.HTTPError,
    ConnectionError,
    TimeoutError,
    OSError,
)


@contextmanager
def _model_provider_errors_collapsed() -> Iterator[None]:
    """Collapse a model call's provider failure, keeping the original as the cause."""
    try:
        yield
    except _MODEL_PROVIDER_ERRORS as original_error:
        raise ModelProviderUnavailableError(
            "pinned model provider unavailable"
        ) from original_error


#: The answer to every tool call after the first in one model reply.
_NOT_RUN_TEXT = (
    "Not run: call one tool at a time. Read the previous result first, "
    "then call again if you still need this."
)


def _tool_definition(tool: AgentTool) -> dict[str, Any]:
    """One toolset tool as the provider tool dict the model is bound to.

    The parameters are the tool's own raw JSON schema when it has one (a Gateway
    MCP tool), else LangChain's conversion of its ``args_schema`` (the same
    treatment the output schema gets when it is bound); the name and description
    are the tool's own.
    """
    from langchain_core.utils.function_calling import convert_to_openai_tool

    parameters = getattr(tool, "parameters_json_schema", None)
    if parameters is None:
        parameters = convert_to_openai_tool(tool.args_schema)["function"]["parameters"]
    return {
        "type": "function",
        "function": {
            "name": tool.name,
            "description": tool.description,
            "parameters": parameters,
        },
    }


# Marks "use the production default" for ``retry_policy`` / ``limiter``; a
# ``None`` is an explicit "no retries" / "no slot" and must win.
_MANAGED: Any = object()


class DatabricksModelAdapter:
    """Invoke one structured Databricks model.

    ``invoke`` binds the output schema as the only tool.  ``invoke_with_tools``
    (an invocation that carries a toolset) binds the schema beside the toolset's
    tools and runs the bounded tool-calling loop.
    """

    def __init__(
        self,
        *,
        model_factory: Callable[..., Any] | None = None,
        client_factory: Callable[[], Any] | None = None,
        transport_options: Mapping[str, Any] | None = None,
        retry_policy: RetryPolicy | None = _MANAGED,
        limiter: FairCallLimiter | None = _MANAGED,
    ) -> None:
        self._model_factory = model_factory or self._default_model_factory
        self._client_factory = client_factory or self._default_client_factory
        # ``None`` (production): the SDK's own retries are off and Tellr's
        # ``call_model`` retries under the process limiter.  An adapter given
        # transport options (``get_agent_test_runtime``, #267 C33, and the eval
        # harness) bounds the call itself, so it gets no retries and no slot
        # unless asked.
        if transport_options is None:
            self._transport_options: dict[str, Any] = {"max_retries": 0}
            self._retry_policy = DEFAULT_RETRY_POLICY if retry_policy is _MANAGED else retry_policy
            self._limiter = get_model_call_limiter() if limiter is _MANAGED else limiter
        else:
            self._transport_options = dict(transport_options)
            self._retry_policy = None if retry_policy is _MANAGED else retry_policy
            self._limiter = None if limiter is _MANAGED else limiter

    @staticmethod
    def _default_model_factory(**kwargs: Any) -> Any:
        from src.services.gateway_clients import gateway_chat_model

        # Workstream 2a: every graph model call goes through Unity AI Gateway
        # ({host}/ai-gateway/mlflow/v1), tagged source=tellr.  There is no
        # /serving-endpoints fallback.
        return gateway_chat_model(component="generation", **kwargs)

    @staticmethod
    def _default_client_factory() -> Any:
        from src.core.databricks_client import get_system_client

        return get_system_client()

    def invoke(
        self,
        *,
        agent_key: str,
        configuration: AgentModelConfiguration,
        schema: type[BaseModel],
        prompt: str,
    ) -> BaseModel:
        # ``agent_key`` is deliberately a separate selection seam.  In particular,
        # Build Reviewer and Fix Reviewer have the same output schema.  It also
        # names the ``model_call_retry`` / ``model_call_gave_up`` log lines.
        with _model_provider_errors_collapsed():
            structured_model = bind_structured_output_model(
                model_factory=self._model_factory,
                workspace_client=self._client_factory(),
                configuration=configuration,
                schema=schema,
                transport_options=self._transport_options,
                agent_key=agent_key,
            )
            return call_model(
                lambda: structured_model.invoke(prompt),
                agent_key=agent_key,
                policy=self._retry_policy,
                limiter=self._limiter,
            )

    def invoke_with_tools(
        self,
        *,
        agent_key: str,
        configuration: AgentModelConfiguration,
        schema: type[BaseModel],
        prompt: str,
        toolset: AgentToolset,
    ) -> BaseModel:
        """Run the bounded tool-calling loop; return the model's validated schema call.

        The model is built and bound ONCE (the output schema plus every toolset
        tool, ``tool_choice="auto"``) on the system client, exactly as
        ``invoke`` builds it.  From ``[HumanMessage(prompt)]`` each round
        invokes it with the whole history:

        * a reply in which any tool call names the schema ends the loop: that
          call's args are validated against ``schema`` and returned (a
          ``ValidationError`` is the same parse failure ``invoke`` raises);
        * a reply with no tool calls (valid or malformed) is nudged once to call
          the schema; a second one raises ``OutputParserException``;
        * otherwise the reply and one ``ToolMessage`` per call (same id) are
          appended.  Only the FIRST call runs (see :meth:`_answer_tool_call`):
          each later one is answered as not run, uncounted, so the model asks
          one question per round.  A malformed call (arguments
          that are not JSON) is answered too: the provider client sends it back
          in the assistant turn, and an unanswered call is a rejected history.
          After the round that spends the budget, one ``HumanMessage`` tells the
          model to call the schema now; it is never repeated.

        After ``max_calls + 3`` rounds without a schema call it raises
        ``OutputParserException``.  Only the model's own calls (construction,
        binding, each round) collapse provider failures into
        ``ModelProviderUnavailableError``; a tool's failure never does.  Each
        round's model call goes through ``call_model`` on its own (its own
        retries, holding one limiter slot); tools run outside it, holding none.

        Every round after the first starts with ``raise_if_turn_ended``: a
        read-only tool writes nothing, so no fence would stop a turn stopped
        during its call, and the loop would pay for another round.  The check
        issues no SQL without a turn's request id (the sweeper, the evals, the
        previews).
        """
        from langchain_core.exceptions import OutputParserException
        from langchain_core.messages import HumanMessage, ToolMessage
        from langchain_core.utils.function_calling import convert_to_openai_tool

        # Lazy, as in ``_answer_tool_call``: this module imports the database layer
        # only inside functions.
        from src.services.generation_fence import raise_if_turn_ended

        if not toolset.tools:
            raise ValueError("a toolset needs at least one tool")
        # The name the model sees for the schema (the parser matches it the same way).
        schema_name = convert_to_openai_tool(schema)["function"]["name"]
        budget_text = f"Tool budget exhausted. Call {schema_name} now with what you have."
        tools_by_name = {tool.name: tool for tool in toolset.tools}
        with _model_provider_errors_collapsed():
            bound_model = bind_structured_output_model(
                model_factory=self._model_factory,
                workspace_client=self._client_factory(),
                configuration=configuration,
                schema=schema,
                transport_options=self._transport_options,
                extra_tools=[_tool_definition(tool) for tool in toolset.tools],
            )
        messages: list[Any] = [HumanMessage(content=prompt)]
        toolset.start()
        nudged = False
        budget_noticed = False
        for round_index in range(toolset.max_calls + 3):
            if round_index:
                raise_if_turn_ended()
            with _model_provider_errors_collapsed():
                reply = call_model(
                    lambda: bound_model.invoke(messages),
                    agent_key=agent_key,
                    policy=self._retry_policy,
                    limiter=self._limiter,
                )
            # A refusal ends the loop: never nudged, never sent again.
            raise_if_refused(reply, agent_key=agent_key)
            tool_calls = list(reply.tool_calls)
            malformed_calls = list(reply.invalid_tool_calls)
            for call in tool_calls:
                if call["name"] == schema_name:
                    return schema.model_validate(call["args"])
            # The history keeps only what the model said aloud: its reasoning is never
            # sent back as visible assistant text.
            turn = _visible_turn(reply)
            if not tool_calls and not malformed_calls:
                if nudged:
                    raise OutputParserException(
                        "the model replied twice without calling the structured-output tool"
                    )
                nudged = True
                # An empty assistant turn is rejected by some providers; prose is kept.
                if turn.content:
                    messages.append(turn)
                messages.append(HumanMessage(content=f"Respond by calling {schema_name}."))
                continue
            messages.append(turn)
            # One question per round: only the first call runs.  Each other call
            # is still answered (an unanswered call is a rejected history) and is
            # not counted, so the model reads one answer before it asks again.
            for index, call in enumerate(tool_calls):
                messages.append(
                    ToolMessage(
                        content=(
                            self._answer_tool_call(
                                call, tools_by_name, toolset, budget_text=budget_text
                            )
                            if index == 0
                            else _NOT_RUN_TEXT
                        ),
                        tool_call_id=call["id"],
                    )
                )
            # Answered after the valid calls: the order the client sends them in.
            for call in malformed_calls:
                messages.append(
                    ToolMessage(
                        content="Tool error: the arguments were not valid JSON.",
                        tool_call_id=call["id"],
                    )
                )
            if not budget_noticed and toolset.exhausted():
                budget_noticed = True
                messages.append(HumanMessage(content=budget_text))
        raise OutputParserException(
            "the model did not call the structured-output tool within the round limit"
        )

    @staticmethod
    def _answer_tool_call(
        call: Mapping[str, Any],
        tools_by_name: Mapping[str, AgentTool],
        toolset: AgentToolset,
        *,
        budget_text: str,
    ) -> str:
        """The ``ToolMessage`` content for one tool call.

        A spent budget (calls or clock) refuses the call; an unknown name is
        answered as such.  Otherwise the args are parsed with the tool's
        ``args_schema``, the call is counted, and the tool runs with the budget's
        remaining seconds.  A ``ToolAccessError`` is recorded on the toolset;
        any other failure (bad args included) is answered as a tool error.

        The one exception it raises is ``TurnFencedError``: a tool's write was
        refused because the turn was stopped, so the loop ends instead of
        answering the model in-band and starting another round.

        An error's text is untrusted (it can carry a service's or a payload's
        words), so it reaches the model only inside ``spotlight``.  The tool's
        own return value is the tool's to spotlight.
        """
        from src.services.agent_tools.toolset import ToolAccessError
        from src.services.generation_fence import TurnFencedError
        from src.utils.spotlight import spotlight

        if toolset.exhausted():
            return budget_text
        tool = tools_by_name.get(call["name"])
        if tool is None:
            return f"Unknown tool: {call['name']}"
        try:
            args = tool.args_schema.model_validate(call["args"])
            toolset.calls_made += 1
            return tool.run(args, remaining_seconds=toolset.remaining_seconds())
        except ToolAccessError as error:
            toolset.access_errors.append(error)
            return "Access denied: " + spotlight("tool_error", error.message)
        except TurnFencedError:
            raise
        except Exception as error:  # noqa: BLE001 - a tool failure is answered in-band
            return f"Tool error: {type(error).__name__}: " + spotlight(
                "tool_error", str(error)[:300]
            )


def is_transient_model_failure(error: BaseException) -> bool:
    """True when *error* was caused by a provider fault that may clear by itself.

    Every provider fault is collapsed into ``ModelProviderUnavailableError`` and
    then ``PinnedInvocationEndpointError``, which deliberately fails the turn
    and names the pin — the right outcome for a removed or forbidden endpoint.
    A rate limit, a 5xx, a timeout or a dropped connection is a different
    animal: it says nothing about the pin, and with up to ``CAP`` slides in
    flight one of them on one slide used to kill the whole deck.  So the
    original cause is read back off the ``raise ... from`` chain.

    An error with no recognisable transient cause (including one raised with no
    cause at all) is NOT transient, so the pinned-failure contract is unchanged
    wherever the provider's own error is not a transient one.
    """
    return model_fault_kind(error) in TRANSIENT_FAULT_KINDS


def _supplied_output_keys(provider_output: BaseModel) -> Mapping[str, Any]:
    """Convert one provider result into the raw top-level keys it actually supplied.

    ``exclude_unset`` is load-bearing and not a tidiness choice: the registry tells
    an *absent* optional key from an explicitly supplied ``null`` by raw key
    presence, so a field left at its declared ``None`` default must not arrive as
    an explicit null.  ``mode="python"`` keeps native leaves for the re-validation
    that follows rather than stringifying them for a JSON boundary this value never
    crosses.
    """
    return provider_output.model_dump(mode="python", exclude_unset=True)


def _validated(schema: type[BaseModel], provider_output: BaseModel) -> BaseModel:
    """Revalidate a code-owned answer into the caller's ``schema``.

    The registry composes only the model-driven roles' schemas, so a code-owned
    schema is validated here; a failure raises the same ``AgentOutputValidationError``
    ``run`` raises for an invalid answer.  The issue is built from the public
    ``SchemaValidationIssue`` (what the registry's private ``_runtime_issue``
    builds), since no module may import a private name from the registry.
    """
    try:
        return schema.model_validate(provider_output.model_dump(mode="python"))
    except ValidationError as exc:
        raise AgentOutputValidationError(
            (
                SchemaValidationIssue(
                    code="output_invalid_canonical_field",
                    message="Output contains an invalid canonical field.",
                ),
            )
        ) from exc


#: The identity of a #267 candidate run: a saved DRAFT is no Graph Release and
#: no Agent Definition Revision, so none is claimed.  ``-1`` can never be a real
#: SERIAL id, so a log record or a ``PinnedInvocationEndpointError`` carrying it
#: is unmistakably a candidate run (Correction 27).  These are runtime identity,
#: not loader state, and ``run(-1, ...)`` still fails as an absent release.
CANDIDATE_RUN_GRAPH_VERSION = -1
CANDIDATE_RUN_GRAPH_RELEASE_ID = -1
CANDIDATE_RUN_REVISION_ID = -1

CandidateRunStatus = Literal["completed", "assembly_error", "model_error", "incomplete"]


@dataclass(frozen=True)
class CandidateRunOutcome:
    """What one candidate run produced, with every failure classified.

    ``run_candidate`` raises only for a caller contract violation (an unknown
    role, content for another role, a hash that does not match, a session
    identity).  Everything that happens once the run starts is returned here, so
    a failed run is still evidence rather than an unhandled 500 (#267 C15/C16).

    * ``result`` is set only when ``status == "completed"``.
    * ``raw_output`` is the JSON-safe top-level keys the provider actually
      supplied, observed before ``validate_output``; ``None`` when the provider
      returned nothing (an assembly, provider or parse failure).
    * ``error_detail`` is a code or ``<code>:<endpoint>`` / ``<code>:<Class>``,
      never exception text or provider payload.
    """

    status: CandidateRunStatus
    result: AgentInvocationResult | None
    raw_output: Mapping[str, Any] | None
    error: Exception | None
    error_detail: str | None


class RunObservation:
    """What one #267 test run handed the model, and what came back.

    A public recorder: ``run_candidate`` and ``run_published_baseline`` fill it
    when given one, and so does ``run_code_owned_prompt``, which the story
    writer calls with one in production to log each turn's output tokens and
    latency.  ``prompt`` is the exact
    assembled prompt passed to the model adapter (``None`` when assembly failed
    before the call); ``raw_output`` is the JSON-safe top-level keys the provider
    supplied, observed before validation; ``model_latency_ms`` is the adapter
    call's duration, recorded whether it returned or raised.
    ``input_tokens``/``output_tokens`` are the provider's reported usage for
    the call, each ``None`` when the provider reported none (#267 I-1, P9).
    ``run`` never takes one.
    """

    def __init__(self) -> None:
        self.prompt: str | None = None
        self.raw_output: dict[str, Any] | None = None
        self.model_latency_ms: float | None = None
        self.input_tokens: int | None = None
        self.output_tokens: int | None = None


#: The observation of the call in flight, a #267 test run or the story writer's
#: code-owned call, set only around that one adapter call by ``_run_resolved``;
#: ``None`` everywhere else, including every ``run`` and every code-owned call
#: that passes no observation.
_OBSERVED_TEST_RUN: ContextVar[RunObservation | None] = ContextVar(
    "observed_test_run", default=None
)


def _record_token_usage(
    observation: RunObservation, input_tokens: Any, output_tokens: Any
) -> None:
    observation.input_tokens = _token_count(input_tokens)
    observation.output_tokens = _token_count(output_tokens)


def report_model_token_usage(*, input_tokens: Any, output_tokens: Any) -> None:
    """Record token usage for the test run whose model call is in flight.

    The seam for a model adapter other than the Databricks one (a test double)
    to report usage exactly as the binding helper's callback does.  Outside an
    observed test-run call it does nothing, so production is unaffected.
    """
    observation = _OBSERVED_TEST_RUN.get()
    if observation is not None:
        _record_token_usage(observation, input_tokens, output_tokens)


def is_provider_parse_error(error: Exception) -> bool:
    """A structured-output parser rejected the provider's response.

    ``langchain_core`` is imported lazily: the runtime module stays import-light,
    and the chat model that raises this type is itself imported lazily.
    """
    if isinstance(error, ValidationError):
        return True
    try:
        from langchain_core.exceptions import OutputParserException
    except ImportError:  # pragma: no cover - the provider stack is always installed
        return False
    return isinstance(error, OutputParserException)


def classify_test_run_failure(
    error: Exception, *, endpoint_name: str
) -> tuple[CandidateRunStatus, str]:
    """Map one failure out of ``_run_resolved`` to (status, detail) — #267 C16/C33.

    Pre-invocation failures reach here already converted by ``_run_resolved``
    into ``PersistedConfigurationUnavailableError``, so a bare ``ValidationError``
    can only have come from the provider call.
    """
    if isinstance(error, PersistedConfigurationUnavailableError):
        return "assembly_error", error.code
    if isinstance(error, PinnedInvocationEndpointError):
        return "model_error", f"endpoint_unavailable:{endpoint_name}"
    if isinstance(error, NotImplementedError):
        return "model_error", f"structured_output_unsupported:{endpoint_name}"
    if isinstance(error, AgentOutputValidationError) or is_provider_parse_error(error):
        return "incomplete", f"invalid_output:{type(error).__name__}"
    return "model_error", f"unexpected_error:{type(error).__name__}"


class _PassThroughIdentitySink:
    """Run the callback and record nothing: the sink for a candidate run."""

    def invoke(
        self,
        identity: AgentInvocationIdentity,
        callback: Callable[[], ValidatedAgentOutput],
    ) -> ValidatedAgentOutput:
        del identity
        return callback()


_PASS_THROUGH_IDENTITY_SINK = _PassThroughIdentitySink()

#: The one log record a candidate run writes, and its EXACT fields: the role,
#: the outcome status, the code part of ``error_detail`` and the exception class
#: name.  No release/revision id (a draft has none), no endpoint, payload, prompt,
#: output or exception text — the #266 probe's standard.
CANDIDATE_RUN_LOG_MESSAGE = "agent_candidate_run"


def _log_candidate_run(agent_key: str, outcome: CandidateRunOutcome) -> None:
    logger.info(
        CANDIDATE_RUN_LOG_MESSAGE,
        extra={
            "agent_key": agent_key,
            "status": outcome.status,
            "error_code": (
                outcome.error_detail.split(":", 1)[0] if outcome.error_detail else None
            ),
            "error_class": (
                type(outcome.error).__name__ if outcome.error is not None else None
            ),
        },
    )


class AgentRuntime:
    """Resolve and execute one model-driven Agent Definition."""

    def __init__(
        self,
        *,
        persisted_release_loader: ResolvedDefinitionLoader,
        model_adapter: AgentModelAdapter,
        identity_sink: AgentInvocationIdentitySink,
    ) -> None:
        self._persisted_release_loader = persisted_release_loader
        self._model_adapter = model_adapter
        self._identity_sink = identity_sink
        self._prompt_assembler = PromptAssembler()
        self._schema_registry = AgentSchemaRegistry()

    def run(
        self,
        agent_key: str,
        graph_release_id: int,
        payload: dict[str, Any],
        assembly_context: AgentAssemblyContext,
    ) -> AgentInvocationResult:
        # The role-key contract is the runtime's, not a loader's: checked before
        # resolution so every loader (the production one did a bare dict lookup)
        # raises the typed error, no session is opened, and it cannot be mapped
        # into a persisted-configuration failure by the handlers below.
        if agent_key not in _MODEL_DRIVEN_AGENT_KEY_SET:
            raise UnknownAgentKeyError(
                f"Unknown model-driven agent key {agent_key!r}; "
                f"expected one of {list(MODEL_DRIVEN_AGENT_KEYS)!r}"
            )
        try:
            definition = self._persisted_release_loader.resolve(graph_release_id, agent_key)
        except PersistedRuntimeError:
            raise
        except SQLAlchemyError as exc:
            raise PersistedConfigurationUnavailableError(code="lakebase_unavailable") from exc
        except (GraphConfigurationIntegrityError, ValidationError, TypeError) as exc:
            raise PersistedConfigurationUnavailableError(
                code="invalid_persisted_definition"
            ) from exc
        return self._run_resolved(definition, payload, assembly_context)

    def run_code_owned_prompt(
        self,
        agent_key: str,
        graph_release_id: int,
        prompt: str,
        schema: type[BaseModel],
        assembly_context: AgentAssemblyContext,
        *,
        observation: RunObservation | None = None,
    ) -> AgentInvocationResult:
        """Send a code-owned prompt and schema through a pinned definition's model.

        Resolution mirrors ``run`` exactly (the role check, the loader and its
        error mapping, pinned equal to ``run``'s by an AST test), and the
        definition is validated as ``_run_resolved`` validates it.  Only the
        definition's endpoint and limits are used: the registry's schema
        composition and the prompt assembly are skipped, the prompt goes to the
        model as given, the answer is validated against ``schema``, and the
        identity record carries ``prompt_owner="htmlit"``.  No tools run.  An
        optional ``observation`` is filled as for a test run (prompt, token usage,
        model latency).
        """
        if agent_key not in _MODEL_DRIVEN_AGENT_KEY_SET:
            raise UnknownAgentKeyError(
                f"Unknown model-driven agent key {agent_key!r}; "
                f"expected one of {list(MODEL_DRIVEN_AGENT_KEYS)!r}"
            )
        try:
            definition = self._persisted_release_loader.resolve(graph_release_id, agent_key)
        except PersistedRuntimeError:
            raise
        except SQLAlchemyError as exc:
            raise PersistedConfigurationUnavailableError(code="lakebase_unavailable") from exc
        except (GraphConfigurationIntegrityError, ValidationError, TypeError) as exc:
            raise PersistedConfigurationUnavailableError(
                code="invalid_persisted_definition"
            ) from exc
        return self._run_resolved(
            definition, {}, assembly_context, _code_owned=(prompt, schema), _observation=observation
        )

    def run_candidate(
        self,
        agent_key: str,
        candidate_content: DefinitionContent,
        candidate_hash: str,
        payload: dict[str, Any],
        assembly_context: AgentAssemblyContext,
        *,
        observation: RunObservation | None = None,
    ) -> CandidateRunOutcome:
        """Run one saved DRAFT candidate through ``run``'s own private path.

        This is not ``run``: a draft is no release, so nothing is resolved and
        the loader is never touched.  After the caller-contract checks (role,
        then the content's role, then the hash) the candidate is wrapped in the
        sentinel identity and handed to the same ``_run_resolved`` production
        uses — the same revalidation, assembly, schema composition and adapter
        — so its prompt bytes equal production's for the same content.  The
        production identity log is bypassed: the run writes one
        ``agent_candidate_run`` record of its own, carrying the role, status,
        error code and error class only.  Only the #267 test workbench and the
        offline eval harness (``evals/harness/runner.py``) may call this
        (spec §7.1).
        """
        if agent_key not in _MODEL_DRIVEN_AGENT_KEY_SET:
            raise UnknownAgentKeyError(
                f"Unknown model-driven agent key {agent_key!r}; "
                f"expected one of {list(MODEL_DRIVEN_AGENT_KEYS)!r}"
            )
        if candidate_content.agent_key != agent_key:
            raise ValueError("candidate_content.agent_key does not match agent_key")
        if definition_content_hash(candidate_content) != candidate_hash:
            raise ValueError("candidate_hash does not match candidate_content")
        if assembly_context.root_session_id or assembly_context.actor_session_id:
            # A test run belongs to no conversation: the identity sink must not
            # be handed a session it could attribute the run to.
            raise ValueError("candidate runs carry no session identity")

        resolved = ResolvedDefinition(
            graph_version=CANDIDATE_RUN_GRAPH_VERSION,
            graph_release_id=CANDIDATE_RUN_GRAPH_RELEASE_ID,
            agent_key=agent_key,
            agent_definition_revision_id=CANDIDATE_RUN_REVISION_ID,
            content_hash=candidate_hash,
            content=candidate_content,
        )
        outcome = self._run_observed(
            resolved,
            payload,
            assembly_context,
            observation=observation,
            # A draft has no release or revision identity, so the runtime's
            # identity sink (the production invocation log) never sees a
            # candidate run (Task 3 ruling R1).  The pass-through sink keeps
            # nothing, so the lru_cached test runtime cannot grow.
            identity_sink=_PASS_THROUGH_IDENTITY_SINK,
        )
        _log_candidate_run(agent_key, outcome)
        return outcome

    def run_published_baseline(
        self,
        agent_key: str,
        graph_release_id: int,
        payload: dict[str, Any],
        assembly_context: AgentAssemblyContext,
        *,
        observation: RunObservation | None = None,
    ) -> CandidateRunOutcome:
        """Rerun a published definition for a #267 baseline: ``run``, observed.

        Resolution mirrors ``run`` exactly (the role check, the loader and its
        error mapping, pinned equal to ``run``'s by an AST test), so a loader
        failure raises just as it does from ``run``.  From there it is the same
        ``_run_resolved`` with the production identity sink — a baseline is a
        genuine invocation of published content — and every run failure is
        classified into the outcome instead of raised.  Only the #267 test
        workbench may call this.
        """
        if agent_key not in _MODEL_DRIVEN_AGENT_KEY_SET:
            raise UnknownAgentKeyError(
                f"Unknown model-driven agent key {agent_key!r}; "
                f"expected one of {list(MODEL_DRIVEN_AGENT_KEYS)!r}"
            )
        try:
            definition = self._persisted_release_loader.resolve(graph_release_id, agent_key)
        except PersistedRuntimeError:
            raise
        except SQLAlchemyError as exc:
            raise PersistedConfigurationUnavailableError(code="lakebase_unavailable") from exc
        except (GraphConfigurationIntegrityError, ValidationError, TypeError) as exc:
            raise PersistedConfigurationUnavailableError(
                code="invalid_persisted_definition"
            ) from exc
        return self._run_observed(
            definition,
            payload,
            assembly_context,
            observation=observation,
            identity_sink=None,
        )

    def _run_observed(
        self,
        definition: ResolvedDefinition,
        payload: dict[str, Any],
        assembly_context: AgentAssemblyContext,
        *,
        observation: RunObservation | None,
        identity_sink: AgentInvocationIdentitySink | None,
    ) -> CandidateRunOutcome:
        """``_run_resolved`` with the raw output observed and failures classified."""
        if assembly_context.toolset is not None:
            # Test runs (candidate and baseline) get no live tools: a refused
            # contract, raised rather than classified into the outcome.
            raise ValueError("test runs carry no toolset")
        record = observation if observation is not None else RunObservation()

        def observe(raw: Mapping[str, Any]) -> None:
            record.raw_output = to_jsonable_python(dict(raw), fallback=str)

        try:
            result = self._run_resolved(
                definition,
                payload,
                assembly_context,
                _raw_output_observer=observe,
                _identity_sink=identity_sink,
                _observation=record,
            )
        except Exception as error:  # noqa: BLE001 - every run failure is evidence
            status, detail = classify_test_run_failure(
                error, endpoint_name=definition.content.model.endpoint_name
            )
            return CandidateRunOutcome(
                status=status,
                result=None,
                raw_output=record.raw_output,
                error=error,
                error_detail=detail,
            )
        return CandidateRunOutcome(
            status="completed",
            result=result,
            raw_output=record.raw_output,
            error=None,
            error_detail=None,
        )

    def _run_resolved(
        self,
        definition: ResolvedDefinition,
        payload: dict[str, Any],
        assembly_context: AgentAssemblyContext,
        *,
        _raw_output_observer: Callable[[Mapping[str, Any]], None] | None = None,
        _identity_sink: AgentInvocationIdentitySink | None = None,
        _observation: RunObservation | None = None,
        _code_owned: tuple[str, type[BaseModel]] | None = None,
    ) -> AgentInvocationResult:
        try:
            content = DefinitionContent.model_validate(definition.content.model_dump(mode="python"))
            if content.agent_key != definition.agent_key:
                raise ValueError("resolved definition role does not match its content")
            schema_identity = schema_contract_identity(
                definition.agent_key, content.schema_contract
            )
            # The registry's frozen v1 contract admits no schema overlay.
            v1_version = V1_SCHEMA_IDENTITIES[definition.agent_key].version
            if schema_identity.version == v1_version and (
                content.schema_overlay.field_overrides
                or content.schema_overlay.additional_optional_fields
            ):
                raise IncompatibleSchemaContractError(
                    "Schema contract version 1 requires an empty schema overlay"
                )
            self._prompt_assembler.resolve_bundle(content.protected_assembly)
            protected_prompt = ProtectedPromptIdentity(
                version=content.protected_assembly.version,
                digest=content.protected_assembly.digest,
            )
            # A code-owned prompt (``run_code_owned_prompt``) brings its own
            # prompt and schema: only the definition's model is borrowed.
            if _code_owned is None:
                composed = self._schema_registry.compose(
                    definition.agent_key, schema_identity, content.schema_overlay
                )
                assembled = self._prompt_assembler.assemble(
                    definition=content,
                    payload=payload,
                    context=assembly_context,
                )
        except ProtectedAssemblyBundleUnavailable as exc:
            raise PersistedConfigurationUnavailableError(
                code="protected_bundle_unavailable"
            ) from exc
        except PromptAssemblyRejected as exc:
            raise PersistedConfigurationUnavailableError(
                code="invalid_persisted_definition"
            ) from exc
        except IncompatibleSchemaContractError as exc:
            raise PersistedConfigurationUnavailableError(
                code="schema_contract_unavailable"
            ) from exc
        except SchemaOverlayValidationError as exc:
            if any(
                issue.code == "overlay_schema_contract_unavailable" for issue in exc.issues
            ):
                raise PersistedConfigurationUnavailableError(
                    code="schema_contract_unavailable"
                ) from exc
            raise PersistedConfigurationUnavailableError(
                code="invalid_persisted_definition"
            ) from exc
        except (ValidationError, ValueError, TypeError) as exc:
            raise PersistedConfigurationUnavailableError(
                code="invalid_persisted_definition"
            ) from exc

        configuration = saved_model_configuration(content.model)
        if _code_owned is None:
            prompt = assembled.prompt
            output_schema = composed.model
            assembly_stages = assembled.stages
        else:
            prompt, output_schema = _code_owned
            assembly_stages = ()
        identity = AgentInvocationIdentity(
            graph_version=definition.graph_version,
            graph_release_id=definition.graph_release_id,
            agent_key=definition.agent_key,
            agent_definition_revision_id=definition.agent_definition_revision_id,
            content_hash=definition.content_hash,
            # From the context, never from the payload: the release above came
            # from the resolved definition, so the trace records the release the
            # caller pinned and the root/actor pair that caller is acting for.
            root_session_id=assembly_context.root_session_id,
            actor_session_id=assembly_context.actor_session_id,
            prompt_owner=None if _code_owned is None else "htmlit",
        )
        toolset = assembly_context.toolset
        if toolset is not None and _code_owned is not None:
            raise TypeError("a code-owned prompt runs no tools")
        # The tool loop is optional on an adapter; one without it must never
        # silently drop a toolset by falling back to the single call.
        invoke_with_tools = getattr(self._model_adapter, "invoke_with_tools", None)
        if toolset is not None and invoke_with_tools is None:
            raise TypeError("model adapter cannot run tools")

        def callback() -> ValidatedAgentOutput:
            # Private and keyword-only, like the raw observer: ``run`` passes
            # none.  A test run records the exact prompt sent and the call's
            # duration, whether the adapter returns or raises (#267 Task 4).
            if _observation is not None:
                _observation.prompt = prompt
            # Only a test run's own call is observed for token usage (I-1).
            usage_scope = (
                _OBSERVED_TEST_RUN.set(_observation) if _observation is not None else None
            )
            invoke_started = time.perf_counter()
            try:
                if toolset is None:
                    provider_output = self._model_adapter.invoke(
                        agent_key=definition.agent_key,
                        configuration=configuration,
                        schema=output_schema,
                        prompt=prompt,
                    )
                else:
                    provider_output = invoke_with_tools(
                        agent_key=definition.agent_key,
                        configuration=configuration,
                        schema=output_schema,
                        prompt=prompt,
                        toolset=toolset,
                    )
            except ModelProviderUnavailableError as exc:
                raise PinnedInvocationEndpointError(
                    endpoint_name=content.model.endpoint_name,
                    graph_release_id=definition.graph_release_id,
                    agent_definition_revision_id=definition.agent_definition_revision_id,
                ) from exc
            finally:
                if usage_scope is not None:
                    _OBSERVED_TEST_RUN.reset(usage_scope)
                if _observation is not None:
                    _observation.model_latency_ms = (
                        time.perf_counter() - invoke_started
                    ) * 1000
            if _code_owned is not None:
                return ValidatedAgentOutput(
                    canonical_output=_validated(output_schema, provider_output),
                    additional_fields={},
                )
            supplied = _supplied_output_keys(provider_output)
            # Private and keyword-only: ``run`` passes none, so production
            # behaviour and error types are unchanged.  A candidate run records
            # the raw keys here, before validation can reject them (#267 C15).
            if _raw_output_observer is not None:
                _raw_output_observer(supplied)
            return self._schema_registry.validate_output(composed, supplied)

        started = time.perf_counter()
        sink = _identity_sink if _identity_sink is not None else self._identity_sink
        validated = sink.invoke(identity, callback)
        latency_ms = (time.perf_counter() - started) * 1000

        return AgentInvocationResult(
            output=validated.canonical_output,
            diagnostics=AgentInvocationDiagnostics(
                agent_key=definition.agent_key,
                definition_version=definition.agent_definition_revision_id,
                assembled_prompt=prompt,
                model_configuration=configuration,
                protected_prompt=protected_prompt,
                schema_contract=schema_identity,
                assembly_stages=assembly_stages,
                latency_ms=latency_ms,
                additional_fields=validated.additional_fields,
            ),
        )


@lru_cache(maxsize=1)
def get_agent_runtime() -> AgentRuntime:
    """Return the process-wide immutable persisted-release runtime."""
    from src.core.database import get_session_local

    return AgentRuntime(
        persisted_release_loader=PersistedGraphReleaseLoader(session_factory=get_session_local()),
        model_adapter=DatabricksModelAdapter(),
        identity_sink=LoggingAgentInvocationIdentitySink(logger=logging.getLogger(__name__)),
    )


TEST_RUN_TIMEOUT_SECONDS = 120.0
TEST_RUN_MAX_RETRIES = 0


@lru_cache(maxsize=1)
def get_agent_test_runtime() -> AgentRuntime:
    """Return the runtime for #267 test runs: production's, with a bounded call.

    A test run's model call happens inside one admin HTTP request, so it must
    not inherit the provider client's default window of minutes per attempt
    with retries (the defect #266 closed for its probe).  Only the transport is
    bounded; loader, sink, sampling values, prompt and schema are production's.
    It is referenced only by the test workbench and its route (#267 C33).
    """
    from src.core.database import get_session_local

    return AgentRuntime(
        persisted_release_loader=PersistedGraphReleaseLoader(session_factory=get_session_local()),
        model_adapter=DatabricksModelAdapter(
            transport_options={
                "timeout": TEST_RUN_TIMEOUT_SECONDS,
                "max_retries": TEST_RUN_MAX_RETRIES,
            }
        ),
        identity_sink=LoggingAgentInvocationIdentitySink(logger=logging.getLogger(__name__)),
    )
