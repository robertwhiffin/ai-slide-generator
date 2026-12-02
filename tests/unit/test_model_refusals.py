"""A model refusal ends the call at once: no nudge, no retry, its own failure kind.

On the newer Claude models a refusal reaches Tellr as a 200 reply that calls no tool, with
``finish_reason: "content_filter"``.  Before this fix that reply was treated as an answer
that did not parse: the tool loop nudged once ("Respond by calling …"), the second refusal
raised ``OutputParserException``, and the builder retried the whole slide once, so one
refused slide cost four refused calls before it was placeheld.  Repeated refusals can put
stricter safeguards on the workspace's shared model profile, so a refusal must cost one call.

Now a reply whose ``finish_reason`` is a refusal raises ``ModelRefusalError`` (code-owned
text, never the provider's):

* in the tool loop, on whichever round it arrives, before any nudge;
* on the single structured-output call, before the parser runs;
* ``call_model`` never retries it, and ``model_fault_kind`` names it ``refused``;
* it is not a parse error, so no node's parse retry fires (the builder placeholds after
  one run);
* a reply that calls no tool for any other reason is nudged exactly as before.

The chat model is the tool-loop suite's scripted double; the binding, the parser, the
loop, ``call_model`` and the limiter are production's.
"""

from __future__ import annotations

import logging

import pytest
from langchain_core.messages import AIMessage, HumanMessage

from src.services.agent_runtime import (
    DatabricksModelAdapter,
    ModelRefusalError,
    is_provider_parse_error,
    is_transient_model_failure,
)
from src.services.graph.nodes import builder_node
from src.services.graph.state import scoped
from src.services.model_calls import RetryPolicy, model_fault_kind
from tests.unit.conftest_graph import builder_out, graph_env  # noqa: F401 — fixture
from tests.unit.test_agent_runtime_tool_loop import (
    CONFIGURATION,
    NUDGE_TEXT,
    OUTPUT,
    PROMPT,
    SCHEMA,
    RecordingTool,
    ScriptedChatModel,
    _ask,
    _final,
    _harness,
    _loop,
    _toolset,
)
from tests.unit.test_builder_fixer_parse_retry import TURN, _branch_payload, _runtime

#: How FMAPI / the AI Gateway reports a declined request on newer Claude models: HTTP 200
#: with ``finish_reason: "content_filter"``.
REFUSAL_FINISH_REASON = "content_filter"
#: Real waits of 0.5-2 ms, so a wrongly retried refusal is seen as a second call.
POLICY = RetryPolicy(base_seconds=0.001, max_wait_seconds=0.002, budget_seconds=1.0)


def _refused() -> AIMessage:
    """A declined request: no tool call, no text, the refusal finish reason."""
    return AIMessage(content="", response_metadata={"finish_reason": REFUSAL_FINISH_REASON})


def _retrying_adapter(chat: ScriptedChatModel) -> DatabricksModelAdapter:
    """Production retries (a fast policy) and no limiter, around the scripted model."""
    return DatabricksModelAdapter(
        model_factory=lambda **_: chat,
        client_factory=object,
        retry_policy=POLICY,
        limiter=None,
    )


# --------------------------------------------------------------------------- the tool loop


def test_a_refusal_on_the_first_round_ends_the_loop_without_a_nudge():
    harness = _harness(_refused(), _final())

    with pytest.raises(ModelRefusalError):
        _loop(harness, _toolset(RecordingTool()))

    assert len(harness.chat.invocations) == 1, "a refused round was nudged and sent again"


def test_a_refusal_on_a_later_round_ends_the_loop_at_once():
    tool = RecordingTool()
    harness = _harness(_ask("how many rows?", "call_1"), _refused(), _final())

    with pytest.raises(ModelRefusalError):
        _loop(harness, _toolset(tool))

    assert len(harness.chat.invocations) == 2
    assert len(tool.runs) == 1


def test_a_refusal_in_the_tool_loop_is_not_retried():
    chat = ScriptedChatModel([_refused(), _final()])

    with pytest.raises(ModelRefusalError):
        _retrying_adapter(chat).invoke_with_tools(
            agent_key="data_analyst",
            configuration=CONFIGURATION,
            schema=SCHEMA,
            prompt=PROMPT,
            toolset=_toolset(RecordingTool()),
        )

    assert len(chat.invocations) == 1


def test_a_reply_that_calls_no_tool_for_another_reason_is_still_nudged():
    """Only a refusal skips the nudge: a prose reply that stopped normally is asked again."""
    prose = AIMessage(
        content="Here is my answer in prose.", response_metadata={"finish_reason": "stop"}
    )
    harness = _harness(prose, _final())

    result = _loop(harness, _toolset(RecordingTool()))

    assert result == SCHEMA.model_validate(OUTPUT)
    second = harness.chat.invocations[1]
    assert isinstance(second[-1], HumanMessage) and second[-1].content == NUDGE_TEXT


# --------------------------------------------------------------------------- the single call


def test_a_refused_single_call_raises_a_refusal_and_is_not_retried():
    chat = ScriptedChatModel([_refused(), _final()])

    with pytest.raises(ModelRefusalError) as raised:
        _retrying_adapter(chat).invoke(
            agent_key="builder", configuration=CONFIGURATION, schema=SCHEMA, prompt=PROMPT
        )

    assert len(chat.invocations) == 1
    assert not is_provider_parse_error(raised.value), "a refusal would fire the parse retries"


# --------------------------------------------------------------------------- classification


def test_a_refusal_is_its_own_fault_kind_and_is_not_transient():
    error = ModelRefusalError(agent_key="builder", finish_reason=REFUSAL_FINISH_REASON)

    assert model_fault_kind(error) == "refused"
    assert not is_transient_model_failure(error)


def test_a_refusal_names_the_role_and_finish_reason_in_code_owned_text():
    error = ModelRefusalError(agent_key="builder", finish_reason=REFUSAL_FINISH_REASON)

    assert error.agent_key == "builder"
    assert error.finish_reason == REFUSAL_FINISH_REASON
    assert (
        str(error)
        == f"the builder model declined the request (finish_reason={REFUSAL_FINISH_REASON})"
    )


def test_a_refusal_is_logged_once_with_its_role_and_finish_reason(caplog):
    harness = _harness(_refused())

    with caplog.at_level(logging.WARNING, logger="src.services.agent_runtime"):
        with pytest.raises(ModelRefusalError):
            _loop(harness, _toolset(RecordingTool()))

    lines = [r.getMessage() for r in caplog.records if r.getMessage().startswith("model_refused")]
    # No chat request is bound in a unit test, so the request id is None.
    assert lines == [
        f"model_refused agent=data_analyst finish_reason={REFUSAL_FINISH_REASON} request_id=None"
    ]


# --------------------------------------------------------------------------- the builder


def test_a_refused_builder_is_placeheld_after_one_run(graph_env, monkeypatch):  # noqa: F811
    refusal = ModelRefusalError(agent_key="builder", finish_reason=REFUSAL_FINISH_REASON)
    runtime = _runtime(monkeypatch, builder=[refusal, builder_out])

    updates = builder_node(_branch_payload(graph_env))

    assert len(runtime.calls) == 1, "a refused slide was built again"
    assert updates == {"placeheld_positions": scoped(TURN, {0})}


# --------------------------------------------------------------------------- the real client


def _refusal_completion() -> dict:
    """A refusal as FMAPI sends it: HTTP 200, no content, no tool call, ``content_filter``."""
    return {
        "id": "mock",
        "object": "chat.completion",
        "created": 0,
        "model": "mock",
        "choices": [
            {
                "index": 0,
                "finish_reason": REFUSAL_FINISH_REASON,
                "message": {"role": "assistant", "content": None},
            }
        ],
        "usage": {"prompt_tokens": 9000, "completion_tokens": 2, "total_tokens": 9002},
    }


@pytest.mark.parametrize("path", ["invoke", "invoke_with_tools"])
def test_the_real_provider_client_carries_the_refusal_and_sends_one_request(monkeypatch, path):
    """The REAL ``ChatDatabricks`` over a mock transport puts the Gateway's
    ``finish_reason`` where the check reads it, so a refusal costs one request."""
    from tests.fixtures.mock_chat_completions import install_mock_gateway_transport
    from tests.unit.test_agent_runtime_tool_loop import _scripted_gateway_workspace

    install_mock_gateway_transport(monkeypatch)
    workspace = _scripted_gateway_workspace([_refusal_completion(), _refusal_completion()])
    adapter = DatabricksModelAdapter(client_factory=lambda: workspace, retry_policy=POLICY)

    with pytest.raises(ModelRefusalError):
        if path == "invoke":
            adapter.invoke(
                agent_key="builder", configuration=CONFIGURATION, schema=SCHEMA, prompt=PROMPT
            )
        else:
            adapter.invoke_with_tools(
                agent_key="builder",
                configuration=CONFIGURATION,
                schema=SCHEMA,
                prompt=PROMPT,
                toolset=_toolset(RecordingTool()),
            )

    assert len(workspace.requests) == 1
