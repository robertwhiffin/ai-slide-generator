"""The story writer: writes or revises the story for a build or edit turn on an html-it deck.

``architect_router`` sends a build or edit on an html-it deck here instead of to
the foreman, and the node's one static edge goes to ``END``. It never writes a
``session_slides`` row, never renames the session, and never makes a save point.

* **A pasted story** (the message itself is a story, for example one Solution
  Builder wrote) is checked and saved as is. It is never sent to the model, so a
  pasted story that fails its checks fails the turn at once.
* **A written or revised story** comes from one code-owned model call
  (``AgentRuntime.run_code_owned_prompt``, the builder role's endpoint and limits
  on the session's pin), with the prompt :func:`htmlit_deck.build_prompt` makes
  from :func:`story_payload`. An answer that is not one JSON story object, or a
  story with any check problem (gaps and stray whole-slide keys included), gets
  ONE retry with the problems fed back. Each answer first goes through
  :func:`htmlit_deck.with_product_docs`, so every product carries a listed docs
  page whatever the model wrote.
* **A person's own edits** (``deck.lines`` and the other ``htmlit_deck.PERSON_EDIT_KEYS``) are put back over the
  final story with :func:`htmlit_deck.keep_person_edits`: the model never replaces, adds or drops one, and a pasted
  story keeps its own lines under the stored ones.
* **After the retry** whole-slide gaps do not block the save: the reply lists
  them. Schema, URL or build errors raise ``HtmlitStoryNotBuiltError``, and
  ``chat_service`` fails the turn with html-it's message.

Progress: ``WRITING_STORY`` when the node starts (the model call, the checks and
the retry all run inside it), ``BUILDING_DECK`` once the final story has passed
its checks, for the save.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, Optional

from src.api.schemas.streaming import StreamEventType
from src.services import htmlit_deck
from src.services.graph import nodes
from src.services.graph.nodes import _assembly_context
from src.services.graph.progress import TurnPhase, report_phase
from src.services.graph.state import scoped, scoped_vals

logger = logging.getLogger(__name__)

#: The check problem an answer that is not one story object counts as.
NOT_A_STORY = "the answer was not one JSON story object"

WROTE = "Wrote the story and built"
REVISED = "Revised the story and rebuilt"
GAPS_LEAD = (
    "These topics read their build lines with Builds off, because they have no "
    "whole-slide script yet:"
)


def story_payload(state: dict, current: Optional[dict]) -> Dict[str, Any]:
    """What the story writer's prompt is built from, read from the turn's state.

    ``outline`` is the architect's ``deck_spec`` (a ``DeckSpec``; a dict only in
    an old checkpoint). ``changes`` is the edit's ``htmlit_changes``, or None.
    ``data`` is this turn's analyst figures and synthesis, plus the outline's
    ``resolved_data``. ``current_story`` is the stored story, or None on a first
    build."""
    spec = state.get("deck_spec")
    if hasattr(spec, "model_dump"):
        outline = spec.model_dump(mode="json")
    else:
        outline = spec if isinstance(spec, dict) else None
    figures = [
        f.model_dump(mode="json") if hasattr(f, "model_dump") else f
        for f in nodes._turn_analyst_figures(state)
    ]
    return {
        "request": scoped_vals(state, "user_request"),
        "outline": outline,
        "changes": scoped_vals(state, "htmlit_changes"),
        "data": {
            "figures": figures,
            "synthesis": "\n\n".join(scoped_vals(state, "analyst_synthesis")),
            "resolved_data": (outline or {}).get("resolved_data"),
        },
        "architect_message": state.get("architect_message") or "",
        "current_story": current,
    }


def _call(state: dict, prompt: str) -> Optional[dict]:
    """One model call; the story, or None when the answer is not one story object.

    An answer the runtime cannot parse or validate into ``StoryAnswer`` is a
    failed check, not a crash: it gets the retry. Every other error (an
    unavailable model is ``PinnedInvocationEndpointError``) reaches the turn as
    it does from every node."""
    from src.services import agent_runtime
    from src.services.agent_schema_registry import AgentOutputValidationError

    try:
        result = agent_runtime.get_agent_runtime().run_code_owned_prompt(
            "builder",
            state["graph_release_id"],
            prompt,
            htmlit_deck.StoryAnswer,
            _assembly_context(False, state.get("root_session_id"), state.get("actor_session_id")),
        )
    except AgentOutputValidationError:
        logger.info("The story writer's answer was not one story object: a failed check")
        return None
    except Exception as exc:
        if agent_runtime.is_provider_parse_error(exc):
            logger.info("The story writer's answer did not parse; it counts as a failed check")
            return None
        raise
    # Every product gets a listed docs page in code, before the checks, so the
    # links never depend on the model.
    return htmlit_deck.with_product_docs(result.output.story)


def _check(story: Optional[dict]) -> htmlit_deck.StoryCheck:
    if story is None:
        return htmlit_deck.StoryCheck([NOT_A_STORY], [])
    return htmlit_deck.check_story(story)


def _persist_reply(state: dict, reply: str) -> None:
    """Say the reply on both surfaces, as ``_say_architect_message`` does."""
    nodes._emit(
        StreamEventType.ASSISTANT,
        content=reply,
        metadata={"node": "story_writer", "intent": state.get("architect_intent")},
    )
    nodes._say(state, reply)


def story_writer_node(state: dict) -> Dict[str, Any]:
    turn_id = state["turn_id"]
    session_id = state.get("actor_session_id") or state["session_id"]
    report_phase(TurnPhase.WRITING_STORY)
    loaded = htmlit_deck.load(session_id)
    current = loaded["story"] if loaded else None

    pasted = htmlit_deck.story_in_message(scoped_vals(state, "user_request"))
    if pasted is not None:
        story, check = pasted, htmlit_deck.check_story(pasted)
        verb = WROTE
    else:
        payload = story_payload(state, current)
        story = _call(state, htmlit_deck.build_prompt(payload))
        check = _check(story)
        if check.errors or check.gaps:
            retry = _call(state, htmlit_deck.build_prompt(payload, check.errors + check.gaps))
            retry_check = _check(retry)
            # Keep the first story when it built with only gaps and the retry broke it.
            if not (check.ok and not retry_check.ok):
                story, check = retry, retry_check
        verb = REVISED if current is not None else WROTE

    if check.errors:
        raise htmlit_deck.HtmlitStoryNotBuiltError(check.errors)
    report_phase(TurnPhase.BUILDING_DECK)
    # A person's own edits (deck.lines and the other PERSON_EDIT_KEYS) survive every turn, in code. save_story reads
    # them when it writes, not from `current`, so an edit saved while the model was thinking is kept.
    htmlit_deck.save_story(
        session_id, story, graph_release_id=state["graph_release_id"], pasted=pasted is not None
    )
    reply = f"{verb} the html-it deck: {htmlit_deck.topic_count(story)} topics."
    if check.gaps:
        reply += "\n\n" + GAPS_LEAD + "\n" + "\n".join(f"- {g}" for g in check.gaps)
    _persist_reply(state, reply)
    return {"htmlit_saved": scoped(turn_id, True)}
