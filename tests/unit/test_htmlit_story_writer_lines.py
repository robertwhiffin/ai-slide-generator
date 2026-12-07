# ruff: noqa: F811 — the story writer's fixtures are imported, then requested by name.
"""The story writer keeps a person's own lines (deck.lines) through every turn (Morgan, 2026-12-07).

PR #395's rule, in code, not just in the prompt: a model never replaces, adds or drops a line a person saved. A
revised story keeps every stored line its deck still has, whatever the model wrote at ``deck.lines``; a pasted
story keeps its own lines under the stored ones. The prompt names ``deck.lines`` as the person's own text.
"""
from __future__ import annotations

import copy
import json

from src.services import htmlit_deck
from tests.unit.test_htmlit_story_writer import (  # noqa: F401 (fixtures and the stories)
    POV,
    architect_harness,
    graph_env,
    graph_env_threadsafe,
    writer_env,
)


def _with_lines(story, found):
    out = copy.deepcopy(story)
    out["deck"]["lines"] = dict(found)
    return out


MINE = {"big-picture/0": "My own opening line.", "close/notes": "Bring the pilot numbers."}


def test_a_revision_keeps_the_person_s_lines_whatever_the_model_writes(writer_env):
    writer_env.store(_with_lines(POV, MINE))
    answer = _with_lines(dict(POV, title="New"), {"big-picture/0": "The model's line.", "close/0": "Another."})
    run = writer_env.run(answers=[{"story": answer}], intent="edit")
    stored = htmlit_deck.load(run.session_id)["story"]
    assert stored["deck"]["lines"] == MINE
    assert stored["title"] == "New"
    assert run.model_calls == 1


def test_the_model_sees_the_lines_and_is_told_to_keep_them(writer_env):
    writer_env.store(_with_lines(POV, MINE))
    run = writer_env.run(answers=[{"story": dict(POV, title="New")}], intent="edit")
    assert run.payloads[0]["current_story"]["deck"]["lines"] == MINE
    assert "deck.lines" in run.prompts[0]
    assert htmlit_deck.load(run.session_id)["story"]["deck"]["lines"] == MINE


def test_a_pasted_story_keeps_the_stored_lines_over_its_own(writer_env):
    writer_env.store(_with_lines(POV, MINE))
    pasted = _with_lines(POV, {"big-picture/0": "Pasted line.", "story/1": "Pasted too."})
    run = writer_env.run(answers=[], intent="edit", user_request="```json\n" + json.dumps(pasted) + "\n```",
                         deck_spec=None)
    assert run.model_calls == 0
    assert htmlit_deck.load(run.session_id)["story"]["deck"]["lines"] == {**{"story/1": "Pasted too."}, **MINE}


def test_a_first_build_never_keeps_lines_the_model_made_up(writer_env):
    run = writer_env.run(answers=[{"story": _with_lines(POV, {"close/notes": "Invented."})}], intent="build")
    assert "lines" not in htmlit_deck.load(run.session_id)["story"]["deck"]
