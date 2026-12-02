"""The tool loop never sends the model's reasoning back as visible assistant text.

On the newer Claude models the AI Gateway can return a reply's ``content`` as a list of
blocks that starts with a ``reasoning`` block (an empty summary and a signature).  The
REAL ``ChatDatabricks`` turns any non-string content into a JSON string, so the loop used
to append that string and send it on the next round as the assistant's visible text: the
model's own reasoning, signature and all, replayed as output.  Anthropic asks for
reasoning to stay in thinking blocks, never in the visible turn; a request that carries
it can be refused.

Now each reply is appended with its visible text only: the text blocks, or nothing.

Driven through the REAL ``ChatDatabricks`` over a mock transport, so the assertions are
on the request body the Gateway would receive.
"""

from __future__ import annotations

import json
from typing import Any

import pytest

from src.services.agent_runtime import DatabricksModelAdapter
from tests.unit.test_agent_runtime_tool_loop import (
    CONFIGURATION,
    OUTPUT,
    PROMPT,
    SCHEMA,
    SCHEMA_NAME,
    RecordingTool,
    _completion,
    _raw_call,
    _scripted_gateway_workspace,
    _toolset,
)

SIGNATURE = "EqQBCkYIBxgCKkBrZWVwLXJlYXNvbmluZy1pbi10aGlua2luZy1ibG9ja3M="
#: What ``DatabricksOpenAI`` sends for an empty assistant turn that has tool calls (Claude
#: on Databricks rejects an empty text block): ``_fix_empty_assistant_content_in_messages``.
EMPTY_WITH_TOOL_CALLS = " "
REASONING = {
    "type": "reasoning",
    "summary": [{"type": "summary_text", "text": "", "signature": SIGNATURE}],
}


def _completion_with_content(content: Any, tool_calls: list[dict[str, Any]]) -> dict[str, Any]:
    """A Gateway reply whose ``content`` is a block list, as the newer Claude models send."""
    return {
        "id": "mock",
        "object": "chat.completion",
        "created": 0,
        "model": "mock",
        "choices": [
            {
                "index": 0,
                "finish_reason": "tool_calls" if tool_calls else "stop",
                "message": {
                    "role": "assistant",
                    "content": content,
                    "tool_calls": tool_calls or None,
                },
            }
        ],
    }


def _run(monkeypatch, first_reply: dict[str, Any]) -> list[dict[str, Any]]:
    """Run the loop over the real client; return every request body the Gateway got."""
    from tests.fixtures.mock_chat_completions import install_mock_gateway_transport

    install_mock_gateway_transport(monkeypatch)
    workspace = _scripted_gateway_workspace(
        [first_reply, _completion(SCHEMA_NAME, OUTPUT, "call_final")]
    )
    adapter = DatabricksModelAdapter(client_factory=lambda: workspace, retry_policy=None)

    result = adapter.invoke_with_tools(
        agent_key="builder",
        configuration=CONFIGURATION,
        schema=SCHEMA,
        prompt=PROMPT,
        toolset=_toolset(RecordingTool(results=("3 icons",))),
    )

    assert result == SCHEMA.model_validate(OUTPUT)
    return [json.loads(request.content) for request in workspace.requests]


def _assistant_turn(body: dict[str, Any]) -> dict[str, Any]:
    (turn,) = [m for m in body["messages"] if m["role"] == "assistant"]
    return turn


def test_a_reasoning_block_before_a_tool_call_is_not_sent_back_as_text(monkeypatch):
    first = _completion_with_content(
        [REASONING], [_raw_call("lookup", json.dumps({"question": "icons"}), "call_1")]
    )

    _, second = _run(monkeypatch, first)

    turn = _assistant_turn(second)
    assert SIGNATURE not in json.dumps(turn), "the model's reasoning was replayed as text"
    # Empty: the Databricks client sends its own " " placeholder beside tool calls.
    assert turn["content"] == EMPTY_WITH_TOOL_CALLS
    assert turn["tool_calls"][0]["id"] == "call_1"


def test_visible_text_beside_a_reasoning_block_is_kept_on_its_own(monkeypatch):
    first = _completion_with_content(
        [REASONING, {"type": "text", "text": "Searching for icons."}],
        [_raw_call("lookup", json.dumps({"question": "icons"}), "call_1")],
    )

    _, second = _run(monkeypatch, first)

    turn = _assistant_turn(second)
    assert turn["content"] == "Searching for icons."


@pytest.mark.parametrize(
    ("content", "sent"),
    [(None, EMPTY_WITH_TOOL_CALLS), ("Searching for icons.", "Searching for icons.")],
    ids=["none", "plain_text"],
)
def test_a_plain_reply_is_sent_back_as_before(monkeypatch, content, sent):
    first = _completion_with_content(
        content, [_raw_call("lookup", json.dumps({"question": "icons"}), "call_1")]
    )

    _, second = _run(monkeypatch, first)

    assert _assistant_turn(second)["content"] == sent


def test_a_nudged_reply_that_was_only_reasoning_adds_no_assistant_turn(monkeypatch):
    """A reply with no tool call is nudged; reasoning alone is not visible text, so the
    nudge follows the prompt directly (an empty assistant turn is rejected by some
    providers, and the reasoning must not be replayed)."""
    first = _completion_with_content([REASONING], [])

    _, second = _run(monkeypatch, first)

    assert SIGNATURE not in json.dumps(second)
    assert [m["role"] for m in second["messages"]] == ["user", "user"]
