# ruff: noqa: F811 — the writer_env fixtures are imported, then requested by name.
"""Task 10b: the story writer routes every new html-it deck to the general prompt (R-route).

Behaviour under test (``src/services/graph/story_writer.py``, ``story_writer_node``):

* A turn with no stored story, or a revise of a stored general story, is written by
  ``htmlit_general.build_general_prompt``, the first call and the one retry alike. A revise of a
  stored preset story uses ``htmlit_deck.build_prompt``. A paste makes no model call. The route never
  reads the install marker or the org's default design system.
* Every general answer (written or pasted) is normalized (``normalize_general``) before its checks
  and its save, so the stored story carries ``mode``, a title and an end topic, and an id on every topic.
* General structure advice (``htmlit_deck.advice``) never spends the retry and is never fed back, but
  is listed in the reply under ``WARNINGS_LEAD`` (C-main-1).

The model is stubbed behind a real runtime (``writer_env`` from ``test_htmlit_story_writer``). Which
prompt a call used is read two ways: which builder function the turn called (a recorder over the
harness's own, see ``routes``), and the prompt text the model received (``_prompt_kind``). The saved
story is read back from the store with ``htmlit_deck.load``.
"""

from __future__ import annotations

import copy
import hashlib
import json
import re
from typing import List

import pytest

from src.services import htmlit_deck
from src.services import htmlit_general as G
from src.services.graph import story_writer as sw
from src.services.graph.state import scoped
from tests.unit.conftest_graph import graph_env  # noqa: F401  (a fixture writer_env requests)
from tests.unit.test_htmlit_general_contract import PAYLOAD as T1_PAYLOAD
from tests.unit.test_htmlit_general_contract import WRITER_PROMPT_SHA256
from tests.unit.test_htmlit_story_writer import (  # noqa: F401  (fixtures)
    NOT_STORY_ANSWERS,
    POV,
    _medium,
    _no_turn_state_leaks,
    _wrote,
    writer_env,
)

# The real preset builder, captured before any fixture wraps it.
REAL_BUILD_PROMPT = htmlit_deck.build_prompt

FEEDBACK_LEAD = "Your last answer did not build. Fix every one of these and return the whole story again:"
WARNINGS_LEAD = sw.WARNINGS_LEAD
PARTS_ADVICE = (
    "This deck has 12 slides and only one section divider. "
    "Group the slides into at least two parts, each opened by a section slide."
)


# ---------------------------------------------------------------------------
# Stories (a neutral topic: a community garden's season)
# ---------------------------------------------------------------------------
def _four_raw() -> dict:
    """A raw general answer, as a model writes it: no ``mode``, no ids, no end topic. Normalized, it is
    ``title-1, points-1, compare-1, end-1``: 4 topics (3 before normalization)."""
    return {
        "title": "A season plan for the community garden",
        "topics": [
            {"kind": "title", "title": "A season plan for the community garden",
             "accent": "community garden", "subtitle": "Volunteer meeting, spring"},
            {"kind": "points", "title": "Three beds open this spring", "accent": "this spring",
             "points": ["The herb bed by the gate", {"text": "The tomato bed", "sub": "Needs new stakes"},
                        "The bean bed by the fence"]},
            {"kind": "compare", "title": "Water by hand or by timer", "accent": "by timer",
             "left": {"label": "Today", "title": "By hand", "points": ["Volunteers water each evening."]},
             "right": {"label": "Next season", "title": "By timer", "points": ["A timer waters at dawn."]}},
        ],
    }


FOUR_IDS = ["title-1", "points-1", "compare-1", "end-1"]


def _pts(title, items, accent=None) -> dict:
    out = {"kind": "points", "title": title, "points": items}
    if accent:
        out["accent"] = accent
    return out


def _twelve_one_section() -> dict:
    """A clean general answer of 12 topics (title to end) with ONE section: it builds with no error and no
    lint finding, and draws exactly the parts advice (``PARTS_ADVICE``). No ids."""
    return {
        "mode": "general",
        "title": "The garden's season plan",
        "topics": [
            {"kind": "title", "title": "The garden's season plan", "accent": "season plan"},
            _pts("Our plan for today", ["The beds", "The tools", "The rota"], accent="today"),
            _pts("The beds we have", ["Herbs", "Tomatoes"]),
            {"kind": "section", "title": "What we do this spring"},
            _pts("Seeds go in first", ["Herbs in April", "Beans in May"]),
            {"kind": "compare", "title": "Water by hand or by timer",
             "left": {"label": "Today", "points": ["By hand each evening."]},
             "right": {"label": "Next season", "points": ["A timer at dawn."]}},
            {"kind": "figures", "title": "The hours each week",
             "figures": [{"label": "Watering", "value": "3 hours", "note": "Illustrative"}]},
            _pts("The tools we share", ["Two spades", "One hose"]),
            _pts("The rota we keep", ["Saturdays", "Sundays"]),
            _pts("The harvest we share", ["The food bank", "The school"]),
            {"kind": "close", "title": "Finish on the first step", "points": ["Buy the seeds", "Start in April"]},
            {"kind": "end"},
        ],
    }


# The one schema error _twelve_with_error carries (topic 6 is the figures topic, before and after
# normalization: the story already starts with a title and holds an end).
TWELVE_ERROR = "topics/6/figures/0/value: 3 is not of type 'string'"


def _twelve_with_error() -> dict:
    story = _twelve_one_section()
    story["topics"][6]["figures"][0]["value"] = 3
    return story


def _four_with_error() -> dict:
    story = _four_raw()
    story["topics"][1]["points"][0] = 3
    return story


def _fourteen() -> dict:
    """T14a's 14-topic shape: ``title`` with accent; a ``points`` agenda with ``goto`` items; ``section``;
    three content topics; ``section``; three content topics; ``close``; ``end``; an "Appendix" ``section``;
    one content topic. Every kind, one link, one cue, one detail; every figure illustrative. Clean: no
    error, no lint finding and no advice."""
    return {
        "mode": "general",
        "title": "The garden's season, from seed to harvest",
        "topics": [
            {"kind": "title", "id": "opening", "title": "The garden's season, from seed to harvest",
             "accent": "from seed to harvest", "subtitle": "Volunteer meeting, spring"},
            {"kind": "points", "id": "agenda", "title": "Our plan for the season", "accent": "the season",
             "points": [{"text": "Planting", "sub": "Beds and seeds", "goto": "planting"},
                        {"text": "Care", "sub": "Water and weeds", "goto": "care"}]},
            {"kind": "section", "id": "planting", "title": "Planting starts in April"},
            {"kind": "points", "id": "beds", "title": "Three beds open this spring", "accent": "this spring",
             "points": ["The herb bed by the gate",
                        {"text": "The tomato bed", "sub": "Needs new stakes",
                         "detail": "The old stakes broke in the winter storms, so we buy twelve new ones."},
                        "The bean bed by the fence"]},
            {"kind": "figures", "id": "seeds", "title": "What the seeds cost", "figures": [
                {"label": "Packets", "value": "24", "note": "Illustrative, one per row"},
                {"label": "Cost", "value": "60 dollars", "note": "Illustrative, at last year's prices"}]},
            {"kind": "compare", "id": "watering", "title": "Water by hand or by timer", "accent": "by timer",
             "left": {"label": "Today", "title": "By hand", "points": ["Volunteers water each evening."]},
             "change": "One timer",
             "right": {"label": "Next season", "title": "By timer", "points": ["A timer waters at dawn."]}},
            {"kind": "section", "id": "care", "title": "Care keeps the beds growing"},
            {"kind": "points", "id": "weeding", "title": "Weeding happens on Saturdays",
             "points": ["Two volunteers each week", "Tools stay in the shed"],
             "links": [{"label": "Garden rota", "url": "https://example.org/garden/rota"}]},
            {"kind": "figures", "id": "hours", "title": "The hours each week", "figures": [
                {"label": "Watering", "value": "3 hours", "note": "Illustrative, with the timer"},
                {"label": "Weeding", "value": "4 hours", "note": "Illustrative, two people"}]},
            {"kind": "points", "id": "harvest", "title": "Harvest is shared with the food bank",
             "points": ["Every Sunday in August", "Weighed at the gate"], "cue": "Ask who can drive on Sundays."},
            {"kind": "close", "id": "next-step", "title": "Finish on the first step", "accent": "first step",
             "points": ["Buy the seeds", "Fix the stakes", "Start in April"]},
            {"kind": "end", "id": "thanks"},
            {"kind": "section", "id": "appendix", "eyebrow": "Appendix", "title": "More on the beds"},
            {"kind": "points", "id": "soil", "title": "The soil test results",
             "points": ["The herb bed needs compost", "The bean bed is ready"]},
        ],
    }


STORED_IDS = ["opening", "beds", "watering", "thanks"]
PERSON_LINES = {"beds/notes": "My own note on the beds."}
PERSON_TEXT = {"beds/0.0": {"old": "old", "text": "new"}}
PERSON_LAYOUT = {"beds/1": {"translate": "10px 20px"}}


def _stored_general() -> dict:
    """A stored general deck as a turn saves it (normalized, with deck.builds), with its own topic ids and
    a person's deck.lines, deck.text and deck.layout."""
    story = G.normalize_general(_four_raw())
    for topic, tid in zip(story["topics"], STORED_IDS):
        topic["id"] = tid
    story, _ = htmlit_deck.with_builds(story)
    story = htmlit_deck.with_line(story, "beds/notes", PERSON_LINES["beds/notes"])
    story = htmlit_deck.with_text(story, "beds/0.0", "old", "new")
    story = htmlit_deck.with_layout(story, "beds/1", {"translate": "10px 20px"})
    return story


def _revise_answer(stored: dict) -> dict:
    """The model's revise of *stored*: the person edits gone (the model never sees or keeps them), no
    ``mode``, slide 2's headline changed, and a new topic with no id before the end."""
    out = htmlit_deck.story_for_editing(copy.deepcopy(stored))
    out.pop("mode", None)
    out["topics"][1]["title"] = "Four beds open this spring"
    out["topics"].insert(3, _pts("Who looks after each bed", ["Two volunteers per bed", "A rota on the shed door"]))
    return out


# ---------------------------------------------------------------------------
# Observing the route
# ---------------------------------------------------------------------------
@pytest.fixture
def routes(writer_env, monkeypatch) -> List[str]:
    """Which builder each prompt came from, in call order: "preset" (``htmlit_deck.build_prompt``) or
    "general" (``htmlit_general.build_general_prompt``). Wraps the harness's recorders, so it records only
    when the story writer calls the module attribute."""
    seen: List[str] = []
    preset, general = htmlit_deck.build_prompt, G.build_general_prompt

    def _preset(payload, errors=None):
        seen.append("preset")
        return preset(payload, errors)

    def _general(payload, errors=None):
        seen.append("general")
        return general(payload, errors)

    monkeypatch.setattr(htmlit_deck, "build_prompt", _preset)
    monkeypatch.setattr(G, "build_general_prompt", _general)
    return seen


def _prompt_kind(prompt: str) -> str:
    """The prompt's kind by its content: the general prompt opens with ``GENERAL_RULES``' first line and holds
    no preset vocabulary; the preset prompt holds the VERTICALS block and Databricks names."""
    first = G.GENERAL_RULES.splitlines()[0]
    if prompt.startswith(first) and "VERTICALS" not in prompt and "Databricks" not in prompt:
        return "general"
    if "VERTICALS" in prompt and "Databricks" in prompt and first not in prompt:
        return "preset"
    return "unknown"


def _assert_route(run, routes, expected: List[str]) -> None:
    """Every model call used the *expected* builder, the turn called that builder once per call, and the
    prompt the model got is the one that builder made."""
    assert run.model_calls == len(expected)
    assert routes == expected, f"builders called: {routes}"
    assert [_prompt_kind(p) for p in run.prompts] == expected
    assert [b.prompt for b in run.built] == run.prompts, "the harness recorded every prompt the model got"


def _saved(run) -> dict:
    loaded = htmlit_deck.load(run.session_id)
    assert loaded is not None, "nothing was saved"
    return loaded["story"]


def _assert_normalized(story: dict) -> None:
    assert story.get("mode") == "general"
    assert all(isinstance(t.get("id"), str) and t["id"] for t in story["topics"]), [
        t.get("id") for t in story["topics"]
    ]
    assert story["topics"][0]["kind"] == "title" and any(t["kind"] == "end" for t in story["topics"])
    assert G.normalize_general(story) == story, "the saved story is not in its normalized form"


def _the_reply(run) -> str:
    [reply] = run.replies
    return reply.text


# ---------------------------------------------------------------------------
# Database setup for test 1: html-it as the org default, on an unmarked and a marked install
# ---------------------------------------------------------------------------
def _make_htmlit_the_default(factory) -> int:
    from src.database.models.design_system import DesignSystem

    db = factory()
    try:
        row = db.query(DesignSystem).filter(DesignSystem.created_by == htmlit_deck.CREATED_BY).first()
        if row is None:
            row = DesignSystem(
                name="html-it",
                description="html-it decks",
                manifest_json={"name": "html-it", htmlit_deck.DECK_KIND_KEY: htmlit_deck.DECK_KIND},
                published=True,
                is_default=True,
                is_active=True,
                version=1,
                created_by=htmlit_deck.CREATED_BY,
                updated_by=htmlit_deck.CREATED_BY,
            )
            db.add(row)
        else:
            row.is_default, row.is_active = True, True
        for other in db.query(DesignSystem).filter(DesignSystem.created_by != htmlit_deck.CREATED_BY):
            other.is_default = False
        db.commit()
        ds_id = row.id
        assert htmlit_deck._default_look_id(db) == ds_id == htmlit_deck.htmlit_design_system_id(db)
        return ds_id
    finally:
        db.close()


def _mark_install(factory) -> None:
    from src.database.models.workspace_setting import WorkspaceSetting
    from src.services import workspace_settings as ws

    db = factory()
    try:
        db.add(WorkspaceSetting(key=ws.DATABRICKS_INSTALL_KEY, value=True, updated_by="deploy"))
        db.commit()
    finally:
        db.close()


# ---------------------------------------------------------------------------
# 1. A first build is general on every install
# ---------------------------------------------------------------------------
def test_1_a_first_build_is_one_general_call_on_an_unmarked_and_a_marked_install_alike(writer_env, routes):
    factory = writer_env.base.factory
    _make_htmlit_the_default(factory)

    # Unmarked install, html-it the org default.
    assert htmlit_deck.databricks_install() is False
    assert htmlit_deck.load(writer_env.session_id) is None
    unmarked = writer_env.run(answers=[{"story": _four_raw()}, {"story": _four_raw()}], intent="build")
    _assert_route(unmarked, routes, ["general"])
    assert unmarked.built[0].errors is None and FEEDBACK_LEAD not in unmarked.prompts[0]
    assert unmarked.payloads[0]["current_story"] is None
    saved_unmarked = _saved(unmarked)
    _assert_normalized(saved_unmarked)
    assert [t["id"] for t in saved_unmarked["topics"]] == FOUR_IDS
    assert _the_reply(unmarked) == "Wrote the story and built the html-it deck: 4 topics."

    # The same turn on a marked install, html-it still the org default: the same route and the same prompt.
    _mark_install(factory)
    assert htmlit_deck.databricks_install() is True
    routes.clear()
    other = writer_env.fresh()
    marked = other.run(answers=[{"story": _four_raw()}, {"story": _four_raw()}], intent="build")
    _assert_route(marked, routes, ["general"])
    assert marked.prompts == unmarked.prompts, "the prompt route never reads the install marker"
    saved_marked = _saved(marked)
    _assert_normalized(saved_marked)
    assert saved_marked == saved_unmarked
    assert _the_reply(marked) == "Wrote the story and built the html-it deck: 4 topics."


# ---------------------------------------------------------------------------
# 2. The one retry is general and carries the errors; a clean answer makes one call
# ---------------------------------------------------------------------------
def test_2_a_schema_error_gets_exactly_one_general_retry_carrying_the_errors(writer_env, routes):
    first = _four_with_error()
    errors = htmlit_deck.check_story(G.normalize_general(first), links=True).errors
    assert errors, "the fixture's first answer has a schema error"
    run = writer_env.run(
        answers=[{"story": first}, {"story": _four_raw()}, {"story": _four_raw()}], intent="build"
    )
    _assert_route(run, routes, ["general", "general"])
    assert run.built[0].errors is None
    assert run.built[1].errors == errors
    assert FEEDBACK_LEAD + "\n" + "\n".join(f"- {e}" for e in errors) in run.prompts[1]
    saved = _saved(run)
    _assert_normalized(saved)
    assert [t["id"] for t in saved["topics"]] == FOUR_IDS
    assert _the_reply(run) == "Wrote the story and built the html-it deck: 4 topics."


def test_2_a_clean_first_answer_gets_no_retry(writer_env, routes):
    run = writer_env.run(answers=[{"story": _four_raw()}, {"story": _four_raw()}], intent="build")
    _assert_route(run, routes, ["general"])
    assert [b.errors for b in run.built] == [None]


def test_2_and_iii_a_clean_fourteen_topic_answer_gets_no_retry_and_no_warnings(writer_env, routes):
    story = _fourteen()
    assert len(story["topics"]) == 14
    assert {t["kind"] for t in story["topics"]} == set(G.KINDS)
    assert htmlit_deck.advice(story) == [] and htmlit_deck.warnings(G.normalize_general(story)) == []
    run = writer_env.run(answers=[{"story": story}, {"story": story}], intent="build")
    _assert_route(run, routes, ["general"])
    reply = _the_reply(run)
    assert WARNINGS_LEAD not in reply
    assert reply.startswith("Wrote the story and built the html-it deck: 14 topics.")
    saved = _saved(run)
    _assert_normalized(saved)
    assert [t["id"] for t in saved["topics"]] == [t["id"] for t in story["topics"]]


# ---------------------------------------------------------------------------
# C-main-1: general structure advice is listed, never retried, never fed back
# ---------------------------------------------------------------------------
def test_i_a_clean_answer_that_draws_advice_makes_one_call_and_lists_the_advice(writer_env, routes):
    story = _twelve_one_section()
    assert htmlit_deck.advice(story) == [PARTS_ADVICE]
    assert htmlit_deck.check_story(G.normalize_general(story), links=True).errors == []
    # A second answer is queued so a wrong retry shows as a count, not a crash.
    run = writer_env.run(answers=[{"story": story}, {"story": story}], intent="build")
    assert run.model_calls == 1, "general structure advice spent the retry"
    _assert_route(run, routes, ["general"])
    reply = _the_reply(run)
    # Decision 9: nine content topics and no goto agenda, so the deck counts the renderer-owned map too.
    assert reply.startswith("Wrote the story and built the html-it deck: 13 topics.")
    assert "\n\n" + WARNINGS_LEAD + "\n- " + PARTS_ADVICE in reply
    _assert_normalized(_saved(run))


def test_ii_a_schema_error_with_advice_retries_once_and_feeds_back_only_the_error(writer_env, routes):
    first = _twelve_with_error()
    assert htmlit_deck.advice(first) == [PARTS_ADVICE], "the first answer also draws advice"
    assert htmlit_deck.check_story(G.normalize_general(first), links=True).errors == [TWELVE_ERROR]
    run = writer_env.run(
        answers=[{"story": first}, {"story": _twelve_one_section()}, {"story": _twelve_one_section()}],
        intent="build",
    )
    assert run.model_calls == 2
    _assert_route(run, routes, ["general", "general"])
    assert run.built[1].errors == [TWELVE_ERROR]
    assert PARTS_ADVICE not in run.prompts[1].split(FEEDBACK_LEAD, 1)[1], "advice was fed back"
    reply = _the_reply(run)
    assert "\n\n" + WARNINGS_LEAD + "\n- " + PARTS_ADVICE in reply
    _assert_normalized(_saved(run))


# ---------------------------------------------------------------------------
# 3. A revise of a stored general deck
# ---------------------------------------------------------------------------
def test_3_a_revise_of_a_general_deck_is_general_and_keeps_ids_and_person_edits(writer_env, routes):
    stored = _stored_general()
    writer_env.store(stored)
    current = htmlit_deck.load(writer_env.session_id)["story"]
    assert current == stored
    run = writer_env.run(
        answers=[{"story": _revise_answer(stored)}, {"story": _revise_answer(stored)}], intent="edit"
    )
    _assert_route(run, routes, ["general"])
    assert run.payloads[0]["current_story"] == current
    prompt = run.prompts[0]
    assert G.GENERAL_REVISE_RULES in prompt
    assert "CURRENT STORY:\n" + json.dumps(current, indent=1) in prompt

    saved = _saved(run)
    _assert_normalized(saved)
    ids = [t["id"] for t in saved["topics"]]
    assert [ids[0], ids[1], ids[2], ids[4]] == STORED_IDS, "the stored topic ids are kept"
    assert ids[3] not in STORED_IDS, "the new topic got an id of its own"
    assert saved["topics"][1]["title"] == "Four beds open this spring"
    deck = saved["deck"]
    assert deck["lines"] == PERSON_LINES
    assert deck["text"] == PERSON_TEXT
    assert deck["layout"] == PERSON_LAYOUT
    assert _the_reply(run) == (
        "Revised the story and rebuilt the html-it deck: 5 topics.\n"
        "Changed: slide 2, Four beds open this spring.\n"
        "Changed: slide 4, Who looks after each bed."
    )


# ---------------------------------------------------------------------------
# 4. A revise of a stored preset story stays preset
# ---------------------------------------------------------------------------
def test_4_a_revise_of_a_preset_story_uses_build_prompt_and_t1_s_golden_holds(writer_env, routes):
    writer_env.store(POV)
    run = writer_env.run(answers=[{"story": POV}, {"story": POV}], intent="edit")
    _assert_route(run, routes, ["preset"])
    assert run.payloads[0]["current_story"] == POV
    assert run.prompts[0] == REAL_BUILD_PROMPT(run.payloads[0]), "the preset prompt, byte for byte"
    assert G.GENERAL_REVISE_RULES not in run.prompts[0]
    assert hashlib.sha256(REAL_BUILD_PROMPT(dict(T1_PAYLOAD)).encode("utf-8")).hexdigest() == WRITER_PROMPT_SHA256
    saved = _saved(run)
    assert saved["mode"] == POV["mode"] and not G.is_general(saved), "a preset story is never normalized as general"
    assert "topics" not in saved and saved["story"] == POV["story"]


# ---------------------------------------------------------------------------
# 5. Pastes make no model call
# ---------------------------------------------------------------------------
def _paste(story: dict) -> str:
    return "```json\n" + json.dumps(story) + "\n```"


def test_5_a_pasted_preset_story_makes_no_call_and_builds_as_today(writer_env, routes):
    run = writer_env.run(answers=[], intent="build", user_request=_paste(POV), deck_spec=None)
    assert run.model_calls == 0 and routes == [] and run.built == []
    stored = htmlit_deck.load(run.session_id)
    assert stored["version"] == 1
    assert stored["story"] == _medium(htmlit_deck.with_product_docs(POV, keep_from=POV))
    assert _the_reply(run) == _wrote(POV)
    assert run.updates == {"htmlit_saved": scoped(run.turn_id, True)}


def test_5_a_pasted_general_story_makes_no_call_is_normalized_and_builds(writer_env, routes):
    pasted = dict(_four_raw(), mode="general")
    run = writer_env.run(answers=[], intent="build", user_request=_paste(pasted), deck_spec=None)
    assert run.model_calls == 0 and routes == [] and run.built == []
    saved = _saved(run)
    _assert_normalized(saved)
    assert [t["id"] for t in saved["topics"]] == FOUR_IDS
    assert htmlit_deck.topic_count(saved) == 4
    assert _the_reply(run) == "Wrote the story and built the html-it deck: 4 topics."


def test_5_a_message_with_topics_and_no_general_mode_is_a_request_written_by_the_general_prompt(
    writer_env, routes
):
    # R-route: only "mode": "general" with a non-empty topics list is a paste.
    message = _paste(_four_raw())
    assert htmlit_deck.story_in_message(message) is None
    run = writer_env.run(answers=[{"story": _four_raw()}, {"story": _four_raw()}], intent="build",
                         user_request=message)
    _assert_route(run, routes, ["general"])
    _assert_normalized(_saved(run))


# ---------------------------------------------------------------------------
# T12c (ruling M4, review B1): on the general route a malformed first answer gets a general retry
# ---------------------------------------------------------------------------
# The good answer in these tests is ``_four_raw()``, the neutral community-garden story above.
PRESET_SCHEMA_WORDS = ("vertical", "acts", "products", "company", "protagonist")
TOPICS_REQUIRED = "'topics' is a required property"


def _not_general() -> str:
    """``story_writer.NOT_GENERAL``, read at use, so its absence fails only the tests that need it."""
    value = getattr(sw, "NOT_GENERAL", None)
    assert isinstance(value, str) and value, "story_writer.NOT_GENERAL, a plain sentence beside NOT_A_STORY"
    return value


def _title_only() -> dict:
    return {"title": "x"}


def _double_wrapped() -> dict:
    """A valid general story wrapped once more: the answer's story is ``{"story": {...}}``."""
    inner = _four_raw()
    assert htmlit_deck.check_story(G.normalize_general(inner), links=True).errors == []
    return {"story": inner}


MALFORMED = [pytest.param(_title_only, id="title-only"), pytest.param(_double_wrapped, id="double-wrapped")]


def _whole_words(text: str, word: str) -> int:
    return len(re.findall(rf"\b{re.escape(word)}\b", text))


def _feedback(prompt: str) -> str:
    """The retry's error block: from the feedback lead up to the next part of the prompt."""
    assert FEEDBACK_LEAD in prompt
    return prompt.split(FEEDBACK_LEAD, 1)[1].split("\n\n", 1)[0]


def _assert_a_general_retry_saved_a_general_deck(run, routes) -> None:
    assert run.model_calls == 2
    _assert_route(run, routes, ["general", "general"])
    assert run.built[0].errors is None
    errors = run.built[1].errors
    assert errors and any(TOPICS_REQUIRED in e for e in errors), f"the retry got preset errors: {errors}"
    retry, first = run.prompts[1], run.prompts[0]
    assert TOPICS_REQUIRED in _feedback(retry)
    for word in PRESET_SCHEMA_WORDS:
        assert not any(_whole_words(e, word) for e in errors), f"{word!r} fed back: {errors}"
        assert _whole_words(_feedback(retry), word) == 0, f"{word!r} in the retry's errors"
        assert _whole_words(retry, word) == _whole_words(first, word), f"the retry added {word!r} to the prompt"
    saved = _saved(run)
    assert G.is_general(saved) and saved.get("mode") == "general"
    _assert_normalized(saved)
    assert [t["id"] for t in saved["topics"]] == FOUR_IDS
    assert _the_reply(run) == "Wrote the story and built the html-it deck: 4 topics."


@pytest.mark.parametrize("malformed", MALFORMED)
def test_t12c_1_a_malformed_first_answer_gets_one_general_retry_and_saves_a_general_deck(
    writer_env, routes, malformed
):
    factory = writer_env.base.factory
    _make_htmlit_the_default(factory)
    assert htmlit_deck.databricks_install() is False
    assert htmlit_deck.load(writer_env.session_id) is None
    # A third answer is queued, so a second retry shows as a count, not a crash.
    answers = [{"story": malformed()}, {"story": _four_raw()}, {"story": _four_raw()}]
    unmarked = writer_env.run(answers=answers, intent="build")
    _assert_a_general_retry_saved_a_general_deck(unmarked, routes)

    _mark_install(factory)
    assert htmlit_deck.databricks_install() is True
    routes.clear()
    other = writer_env.fresh()
    answers = [{"story": malformed()}, {"story": _four_raw()}, {"story": _four_raw()}]
    marked = other.run(answers=answers, intent="build")
    _assert_a_general_retry_saved_a_general_deck(marked, routes)
    assert marked.prompts == unmarked.prompts, "the retry never reads the install marker"


@pytest.mark.parametrize("malformed", MALFORMED)
@pytest.mark.parametrize("stored", ["fresh build", "revise of a general deck"])
def test_t12c_2_a_preset_shaped_retry_after_a_malformed_answer_saves_no_deck(writer_env, routes, malformed, stored):
    if stored == "revise of a general deck":
        writer_env.store(_stored_general())
        before = htmlit_deck.load(writer_env.session_id)
        assert before is not None and G.is_general(before["story"])
    else:
        before = None
        assert htmlit_deck.load(writer_env.session_id) is None
    run = writer_env.run(
        answers=[{"story": malformed()}, {"story": POV}, {"story": POV}],
        intent="build" if before is None else "edit",
        raises=htmlit_deck.HtmlitStoryNotBuiltError,
    )
    assert run.model_calls == 2
    assert routes == ["general", "general"]
    assert _not_general() in run.error.errors
    after = htmlit_deck.load(run.session_id)
    if before is None:
        assert after is None, "a preset-shaped retry was saved as a new deck"
    else:
        assert after["version"] == before["version"] and after["story"] == before["story"]
    assert run.mutation_events == [] and run.replies == []
    assert run.updates is None


def test_t12c_3_a_valid_preset_first_answer_on_the_general_route_is_saved_as_preset_in_one_call(writer_env, routes):
    """M4's allowance (T15's known item): a preset-shaped first answer that builds is accepted as preset."""
    assert htmlit_deck.check_story(htmlit_deck.with_product_docs(POV), links=True).ok
    run = writer_env.run(answers=[{"story": POV}, {"story": POV}], intent="build")
    assert run.model_calls == 1
    _assert_route(run, routes, ["general"])
    saved = _saved(run)
    assert not G.is_general(saved) and saved["mode"] == POV["mode"]
    assert saved == _medium(htmlit_deck.with_product_docs(POV))
    assert _the_reply(run) == _wrote(POV)


def test_t12c_4_a_revise_of_a_preset_story_keeps_preset_errors_in_its_retry(writer_env, routes):
    """The general retry rule is general-route only: a stored preset story's revise is untouched."""
    writer_env.store(POV)
    broken = _title_only()
    preset_errors = htmlit_deck.check_story(htmlit_deck.with_product_docs(broken, keep_from=POV), links=True).errors
    assert any("'vertical' is a required property" in e for e in preset_errors)
    run = writer_env.run(answers=[{"story": broken}, {"story": POV}, {"story": POV}], intent="edit")
    assert run.model_calls == 2
    _assert_route(run, routes, ["preset", "preset"])
    assert run.built[1].errors == preset_errors
    assert not any(TOPICS_REQUIRED in e for e in run.built[1].errors)
    stored = htmlit_deck.load(run.session_id)
    assert stored["version"] == 2 and not G.is_general(stored["story"])
    assert stored["story"]["story"] == POV["story"]


def _stray_story_key() -> dict:
    """A valid general topics list beside a stray preset ``story`` key, and no ``mode``: not general (T10b addendum).
    Its preset check fails, and its general re-check passes, so the re-check alone would save it unnormalized."""
    out = _four_raw()
    out["story"] = copy.deepcopy(POV["story"])
    assert not G.is_general(out)
    assert htmlit_deck.check_story(htmlit_deck.with_product_docs(out), links=True).errors
    assert htmlit_deck.check_story(dict(out, mode="general"), links=True).errors == []
    return out


@pytest.mark.parametrize("retry", ["general", "preset"])
def test_t12c_review_a_stray_story_key_first_answer_gets_a_general_retry_never_a_save_as_is(writer_env, routes, retry):
    """T12c review: a first answer that passes only the general re-check is still not general, so it is retried."""
    good = _four_raw() if retry == "general" else POV
    answers = [{"story": _stray_story_key()}, {"story": good}, {"story": good}]
    if retry == "preset":
        run = writer_env.run(answers=answers, intent="build", raises=htmlit_deck.HtmlitStoryNotBuiltError)
        assert run.model_calls == 2 and routes == ["general", "general"]
        assert _not_general() in run.error.errors
        assert htmlit_deck.load(run.session_id) is None
        return
    run = writer_env.run(answers=answers, intent="build")
    assert run.model_calls == 2
    _assert_route(run, routes, ["general", "general"])
    assert run.built[1].errors == [sw.STRAY_STORY_KEY]
    saved = _saved(run)
    assert G.is_general(saved) and "story" not in saved
    _assert_normalized(saved)
    assert [t["id"] for t in saved["topics"]] == FOUR_IDS


# ---------------------------------------------------------------------------
# F1 (final review): every general-route retry must be general, but for M4's allowance
# ---------------------------------------------------------------------------
def _general_with_long_title() -> dict:
    """A general-shaped answer with one schema error: a 200-character title on slide 2 (over its 90 limit)."""
    story = _four_raw()
    story["topics"][1]["title"] = "x" * 200
    assert G.is_general(story)
    assert htmlit_deck.check_story(G.normalize_general(story), links=True).errors
    return story


def _assert_no_preset_save(run, before) -> None:
    assert run.model_calls == 2, "one call plus the single retry"
    assert _prompt_kinds(run) == ["general", "general"]
    assert _not_general() in run.error.errors
    after = htmlit_deck.load(run.session_id)
    if before is None:
        assert after is None, "a preset-shaped retry was saved as a new deck"
    else:
        assert after["version"] == before["version"] and after["story"] == before["story"]
    assert run.mutation_events == [] and run.replies == []


def _prompt_kinds(run) -> List[str]:
    return [_prompt_kind(p) for p in run.prompts]


@pytest.mark.parametrize("stored", ["fresh build", "revise of a general deck"])
def test_f1_a_preset_retry_after_a_general_answer_with_an_error_saves_no_deck(writer_env, routes, stored):
    """F1 (a): the first answer is general-shaped with one error, and the retry is a valid preset story."""
    if stored == "revise of a general deck":
        writer_env.store(_stored_general())
        before = htmlit_deck.load(writer_env.session_id)
        assert before is not None and G.is_general(before["story"])
    else:
        before = None
    assert htmlit_deck.check_story(htmlit_deck.with_product_docs(POV), links=True).ok
    run = writer_env.run(
        answers=[{"story": _general_with_long_title()}, {"story": POV}, {"story": POV}],
        intent="build" if before is None else "edit",
        raises=htmlit_deck.HtmlitStoryNotBuiltError,
    )
    assert routes == ["general", "general"]
    _assert_no_preset_save(run, before)


@pytest.mark.parametrize("make", list(NOT_STORY_ANSWERS.values()), ids=list(NOT_STORY_ANSWERS))
def test_f1_a_preset_retry_after_an_answer_that_is_not_a_story_saves_no_deck(writer_env, routes, make):
    """F1 (b), ledger 511: the first answer is not one story object, and the retry is a valid preset story."""
    run = writer_env.run(
        answers=[make(), {"story": POV}, {"story": POV}],
        intent="build",
        raises=htmlit_deck.HtmlitStoryNotBuiltError,
    )
    assert routes == ["general", "general"]
    _assert_no_preset_save(run, None)


def test_f1_a_general_retry_after_a_general_answer_with_an_error_still_saves(writer_env, routes):
    """The rule blocks only a preset retry: a general retry after a general error builds and is saved."""
    run = writer_env.run(answers=[{"story": _general_with_long_title()}, {"story": _four_raw()}], intent="build")
    _assert_route(run, routes, ["general", "general"])
    saved = _saved(run)
    assert G.is_general(saved)
    assert [t["id"] for t in saved["topics"]] == FOUR_IDS


def test_m_e_a_stray_story_key_first_answer_s_feedback_names_the_story_key(writer_env, routes):
    """Final review M-e: the first answer had a topics list, so the retry's feedback names the stray "story" key
    instead of saying the answer had no topics list."""
    answers = [{"story": _stray_story_key()}, {"story": _four_raw()}]
    run = writer_env.run(answers=answers, intent="build")
    assert run.model_calls == 2
    feedback = _feedback(run.prompts[1])
    assert '"story" key' in feedback
    assert _not_general() not in feedback


# ---------------------------------------------------------------------------
# Final fix wave 2, item 1: a general-route answer with mode "general" and a stray preset "story" key
# ---------------------------------------------------------------------------
def _general_mode_with_stray_story() -> dict:
    """A valid general topics list with ``mode: "general"`` and a stray ``story`` key holding a whole POV preset story
    (its Databricks vertical, products and docs links). ``mode`` makes it general, so the F1 retry gate alone lets it
    through, and the general checks pass it."""
    out = G.normalize_general(_four_raw())
    out["story"] = htmlit_deck.with_product_docs(copy.deepcopy(POV))
    assert G.is_general(out) and out["story"]["products"] and out["story"]["vertical"]
    assert htmlit_deck.check_story(out, links=True).errors == []
    return out


def _preset_words() -> List[str]:
    """Words only the stray POV story carries: Databricks, its vertical, its company and its product names."""
    words = ["Databricks", POV["vertical"], "Brookfell"] + [p["name"] for p in POV["products"]]
    assert all(isinstance(w, str) and w for w in words)
    return words


@pytest.mark.parametrize("stored", ["fresh build", "revise of a general deck"])
@pytest.mark.parametrize("where", ["retry", "first answer"])
def test_fix2_a_general_answer_with_a_stray_story_key_is_never_saved_with_it(writer_env, routes, stored, where):
    """A general-mode answer beside a stray preset ``story`` key is not saved as is, on a first answer or a retry."""
    if stored == "revise of a general deck":
        writer_env.store(_stored_general())
        before = htmlit_deck.load(writer_env.session_id)
        assert before is not None and G.is_general(before["story"])
    else:
        before = None
    intent = "build" if before is None else "edit"
    stray = _general_mode_with_stray_story()
    if where == "retry":
        # The first answer does not build, so the stray answer is the retry and the turn's last chance.
        run = writer_env.run(answers=[{"story": _title_only()}, {"story": stray}, {"story": stray}], intent=intent,
                             raises=htmlit_deck.HtmlitStoryNotBuiltError)
        assert run.model_calls == 2 and routes == ["general", "general"]
        assert sw.STRAY_STORY_KEY in run.error.errors
        after = htmlit_deck.load(run.session_id)
        if before is None:
            assert after is None, "a story with a stray preset story key was saved"
        else:
            assert after["version"] == before["version"] and after["story"] == before["story"]
        assert run.mutation_events == [] and run.replies == []
        return
    # A first answer with the stray key gets the general retry, which names the key; the clean retry is saved.
    run = writer_env.run(answers=[{"story": stray}, {"story": _four_raw()}, {"story": _four_raw()}], intent=intent)
    assert run.model_calls == 2
    _assert_route(run, routes, ["general", "general"])
    assert run.built[1].errors == [sw.STRAY_STORY_KEY]
    saved = _saved(run)
    assert G.is_general(saved) and "story" not in saved
    _assert_normalized(saved)
    for word in _preset_words():
        assert word not in json.dumps(saved), f"{word!r} from the stray story reached the saved story"
    # The kit's own style comments name Databricks on every deck, so the deck is compared with a clean build's.
    deck = htmlit_deck.render(saved, "deck.html")
    clean = htmlit_deck.render(G.normalize_general(_four_raw()), "deck.html")
    for word in _preset_words():
        assert deck.count(word) == clean.count(word), f"{word!r} from the stray story reached the deck"
