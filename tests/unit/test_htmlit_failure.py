"""A story html-it cannot build fails the turn with html-it's own errors (Task 9).

``run_graph`` gives the client a code-owned message for every failure, never
``str(e)``, because exception text can carry model output
(``test_graph_turn_error_text.py``).  ``HtmlitStoryNotBuiltError`` is the one
exception: its text is built by Tellr's code from html-it's schema and build
errors (at most eight, each cut to 300 characters).  So the ERROR event carries
``str(e)``, and the error itself (not a ``GraphTurnFailedError``) is re-raised,
which is what the job queue writes as the request's ``error_message``.

Every other failure keeps the code-owned message, and ``SessionNotFoundError``
keeps its own path (code-owned text on the event, the error itself re-raised).
"""

from __future__ import annotations

import threading
from unittest.mock import MagicMock, patch

import pytest

from src.api.schemas.streaming import StreamEventType
from src.api.services.chat_service import (
    GRAPH_TURN_FAILED_MESSAGE,
    ChatService,
    GraphTurnFailedError,
)
from src.api.services.session_manager import SessionNotFoundError
from src.services import htmlit_deck

PREFIX = "html-it's builder reported:"
ERR = htmlit_deck.HtmlitStoryNotBuiltError(["build: the story is missing topics"])
PROVIDER_SECRET = "SECRET"


def _service() -> ChatService:
    service = ChatService.__new__(ChatService)
    service._deck_cache = {}
    service._cache_lock = threading.Lock()
    service._get_or_load_deck = MagicMock(return_value=None)
    service.get_slides = MagicMock(return_value=None)
    return service


def _run_failing_turn(error: BaseException, expected: type) -> tuple:
    """Drive ``_send_message_streaming_graph`` with an ``invoke_graph`` that raises
    *error*; return the events it yielded and what it re-raised."""

    def failing_invoke_graph(session_id, state, *, emitter, request_id=None, **kwargs):
        raise error

    events = []
    with patch("src.services.graph.builder.invoke_graph", failing_invoke_graph):
        stream = _service()._send_message_streaming_graph(
            session_id="s-1", message="m", is_first_message=False
        )
        with pytest.raises(expected) as raised:
            for event in stream:
                events.append(event)
    return events, raised.value


def _errors(events) -> list:
    return [event for event in events if event.type == StreamEventType.ERROR]


def test_precondition_the_error_text_is_html_it_s():
    assert str(ERR) == f"{PREFIX} build: the story is missing topics"
    assert str(ERR) != GRAPH_TURN_FAILED_MESSAGE


@patch("src.api.services.chat_service.get_session_manager")
def test_the_error_event_and_the_re_raise_carry_html_it_s_message(_sm):
    events, raised = _run_failing_turn(ERR, Exception)

    error_events = _errors(events)
    assert len(error_events) == 1, "one ERROR event per failed turn"
    [error] = error_events
    assert error.error == str(ERR)
    assert error.error.startswith(PREFIX)
    assert error.error != GRAPH_TURN_FAILED_MESSAGE
    # The SSE wire form carries the same text.
    assert str(ERR) in error.to_sse()
    # The job queue writes ``str(raised)`` as the request's error: the html-it
    # error itself, never wrapped in the code-owned GraphTurnFailedError.
    assert not isinstance(raised, GraphTurnFailedError)
    assert raised is ERR


@patch("src.api.services.chat_service.get_session_manager")
def test_any_other_failure_still_gets_the_code_owned_message(_sm):
    crash = RuntimeError(f"model said {PROVIDER_SECRET}")

    events, raised = _run_failing_turn(crash, GraphTurnFailedError)

    error_events = _errors(events)
    assert len(error_events) == 1
    assert error_events[0].error == GRAPH_TURN_FAILED_MESSAGE
    for event in events:
        assert PROVIDER_SECRET not in event.to_sse()
    assert str(raised) == GRAPH_TURN_FAILED_MESSAGE
    assert PROVIDER_SECRET not in str(raised)
    assert raised.__cause__ is crash


@patch("src.api.services.chat_service.get_session_manager")
def test_a_missing_session_keeps_its_own_path(_sm):
    missing = SessionNotFoundError(f"session s-1 {PROVIDER_SECRET}")

    events, raised = _run_failing_turn(missing, SessionNotFoundError)

    error_events = _errors(events)
    assert len(error_events) == 1
    assert error_events[0].error == GRAPH_TURN_FAILED_MESSAGE
    for event in events:
        assert PROVIDER_SECRET not in event.to_sse()
    # The routes map this type to their own code-owned text, so it is re-raised as is.
    assert raised is missing
