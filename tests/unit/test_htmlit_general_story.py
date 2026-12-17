"""Task 8b: the general branches in ``htmlit_deck``.

A general story (``htmlit_general.is_general``) goes through ``htmlit_general`` at every branch point, with no
Databricks rule on it: the schema and the structure check (``check_story``), the neutral runbook page
(``_build_all``, ``render``), the deck-only lint (``_lint_results``), the parts advice (``_story_warnings``,
``warnings``, ``plain_warnings``, ``advice``), the builds (``with_builds`` with ``general_builds_choice``), the
architect's view (ruling 15), a pasted general story (``story_in_message``, R-route) and the Story view save
(``save_story_edit`` normalizes first, correction 13). A preset story takes every one of these paths exactly as at
``dcde4fcf``.

New symbols are read off ``htmlit_deck`` inside each test, so a missing one fails that test, not the module.
"""
from __future__ import annotations

import copy
import hashlib
import json
import logging
import pathlib
import re

import jsonschema
import pytest

from src.services import htmlit_deck
from src.services import htmlit_general as G
from tests.unit.test_generation_rollback import (  # noqa: F401  (fixtures)
    OWNER,
    _no_request_id_in_context,
    env,
)
from tests.unit.test_htmlit_routes import _AppClient

HERE = pathlib.Path(__file__).parent
EXAMPLE = json.loads((HERE / "fixtures" / "htmlit_general" / "example_story.json").read_text(encoding="utf-8"))
STORIES = HERE / "fixtures" / "htmlit_stories"
DEMO_FIXTURE = json.loads((STORIES / "demo_example.json").read_text(encoding="utf-8"))


def _kit_example(folder, name):
    return json.loads((htmlit_deck.KIT / "examples" / folder / name).read_text(encoding="utf-8"))


POV = _kit_example("pov-package", "pov_story.json")
DEMO = _kit_example("demo-package", "demo_story.json")

# A raw general story as a writer might return it: no ids, no title topic, no end topic, every content kind, an
# object point with sub, one with detail, a link and a compare change.
RAW = {
    "title": "Planning the spring launch",
    "topics": [
        {"kind": "points", "title": "Three goals for the launch", "points": [
            "Ship on time",
            {"text": "Keep quality high", "sub": "Fewer support tickets"},
            {"text": "Train the team", "detail": "Two short sessions each week, led by the team leads."},
        ], "links": [{"label": "Launch plan", "url": "https://example.com/plan"}]},
        {"kind": "section", "title": "How we get there"},
        {"kind": "compare", "title": "Today and next quarter",
         "left": {"label": "Today", "points": ["Checks run by hand"]},
         "right": {"label": "Next quarter", "points": ["Checks run on every change"]},
         "change": "One new step"},
        {"kind": "figures", "title": "The numbers we watch",
         "figures": [{"label": "Teams", "value": "4", "note": "Across two sites"}]},
        {"kind": "close", "title": "What we agree today", "points": ["Pick the owner", "Set the date"]},
    ],
}
NORMALIZED = G.normalize_general(RAW)


@pytest.fixture(autouse=True)
def _fresh_cache():
    htmlit_deck.clear_build_cache()
    yield
    htmlit_deck.clear_build_cache()


def _ids(story):
    return [t["id"] for t in story["topics"]]


def _topics(kinds, **first):
    """A general story of these kinds, each content topic with its own title and one point."""
    out = []
    for n, kind in enumerate(kinds, start=1):
        if kind in ("title", "section"):
            out.append({"kind": kind, "title": f"Part {n} heading"})
        elif kind == "end":
            out.append({"kind": "end"})
        elif kind == "close":
            out.append({"kind": "close", "title": f"Slide {n} close", "points": ["Agree the next step"]})
        else:
            out.append({"kind": "points", "title": f"Slide {n} heading", "points": ["One short point"]})
    return {"mode": "general", "title": "A plain deck", "topics": out, **first}


def _record_renders(monkeypatch):
    """Every ``render`` call's file name, while it still renders for real."""
    calls = []
    real = htmlit_deck.render

    def _render(story, which):
        calls.append(which)
        return real(story, which)

    monkeypatch.setattr(htmlit_deck, "render", _render)
    return calls


# --- 1. check_story, render, topics -----------------------------------------------------------


@pytest.mark.parametrize("story", [NORMALIZED, EXAMPLE], ids=["normalized-raw", "example_story"])
def test_1_a_general_story_passes_check_story_and_renders_with_the_neutral_runbook(story):
    checked = htmlit_deck.check_story(copy.deepcopy(story), links=True)
    assert (checked.errors, checked.gaps) == ([], [])
    assert checked.ok is True

    deck = htmlit_deck.render(story, "deck.html")
    assert [t.id for t in htmlit_deck.topics_from_deck(deck)] == _ids(story)
    assert htmlit_deck.render(story, "runbook.html") == G.NO_RUNBOOK_PAGE

    assert [t.id for t in htmlit_deck.topics(story)] == _ids(story)
    assert htmlit_deck.topic_count(story) == len(story["topics"])
    # The full export path reads the built deck (correction 5): one document per topic, and the single file.
    assert len(htmlit_deck.export_documents(story)) == len(story["topics"])
    assert "<html" in htmlit_deck.single_file_html(story)


@pytest.mark.parametrize("story", [NORMALIZED, EXAMPLE], ids=["normalized-raw", "example_story"])
def test_1_check_and_warnings_never_build_the_runbook_for_a_general_story(story, monkeypatch):
    """Ruling 14: ``check_story`` and ``_lint_results`` skip the runbook for a general story; only the deck is built."""
    calls = _record_renders(monkeypatch)
    assert htmlit_deck.check_story(copy.deepcopy(story), links=True).errors == []
    htmlit_deck.warnings(story)
    htmlit_deck.plain_warnings(story)
    assert "deck.html" in calls
    assert "runbook.html" not in calls


def test_1_the_preset_check_still_builds_the_runbook(monkeypatch):
    calls = _record_renders(monkeypatch)
    assert htmlit_deck.check_story(copy.deepcopy(DEMO)).errors == []
    htmlit_deck.warnings(DEMO)
    assert calls.count("runbook.html") >= 2  # once in the check, once in the lint, as at dcde4fcf


def test_1_a_general_story_is_validated_by_the_general_schema_not_the_demo_schema():
    story = copy.deepcopy(NORMALIZED)
    story["topics"][1]["points"] = [f"Point {n}" for n in range(1, 8)]  # 7 items; the general schema allows 6
    expected = [f"{'/'.join(str(p) for p in e.absolute_path) or '(top level)'}: {e.message[:htmlit_deck.MAX_ERROR_CHARS]}"
                for e in jsonschema.Draft202012Validator(G.GENERAL_SCHEMA).iter_errors(story)]
    assert expected, "the fixture breaks a general schema limit"
    errors = htmlit_deck.check_story(story).errors
    assert set(expected) <= set(errors)
    demo_errors = {f"{'/'.join(str(p) for p in e.absolute_path) or '(top level)'}: {e.message[:htmlit_deck.MAX_ERROR_CHARS]}"
                   for e in jsonschema.Draft202012Validator(htmlit_deck._schema()).iter_errors(story)}
    assert not (demo_errors & set(errors)), "no demo-schema error reaches a general story"


def test_1_schema_follows_the_story():
    demo_schema = json.loads((htmlit_deck.KIT / "demo_story.schema.json").read_text(encoding="utf-8"))
    assert htmlit_deck._schema(NORMALIZED) == G.GENERAL_SCHEMA
    assert htmlit_deck._schema(DEMO) == demo_schema
    assert htmlit_deck._schema() == demo_schema


def test_1_check_story_adds_the_general_structure_errors_and_the_link_errors():
    story = _topics(["title", "points", "title", "end"])
    story["topics"][1]["links"] = [{"label": "Bad", "url": "javascript:alert(1)"}]
    structure = G.check_general_story(story)
    links = htmlit_deck._url_errors(story)
    assert structure and links, "the fixture has a structure error and a link error"
    assert jsonschema.Draft202012Validator(G.GENERAL_SCHEMA).is_valid(story)
    errors = htmlit_deck.check_story(story).errors
    assert set(structure) <= set(errors)
    assert set(links) <= set(errors)


# --- 2. person edits and the saves -----------------------------------------------------------


PERSON = {
    "lines": {"options/settled": "My own settled line."},
    "text": {"options/0.1": {"old": "Change the answer, not the layout", "text": "Change the answer"}},
    "layout": {"options/1": {"translate": "10px 0px"}},
    "added": {"options/h1": {"kind": "text", "text": "A note of mine"}},
    "deleted": {"inputs/1.0.1": {"tag": "div"}},
    "look": {"design_system_id": 5},
    "builds_level": "on",
}


@pytest.mark.parametrize("key", list(PERSON))
def test_2_each_person_edit_key_on_a_general_story_passes_the_check(key):
    story = copy.deepcopy(EXAMPLE)
    story["deck"][key] = copy.deepcopy(PERSON[key])
    for links in (False, True):
        checked = htmlit_deck.check_story(copy.deepcopy(story), links=links)
        assert checked.errors == [], (key, links)


def test_2_every_person_edit_key_together_passes_the_check():
    story = copy.deepcopy(EXAMPLE)
    story["deck"].update(copy.deepcopy(PERSON))
    assert htmlit_deck.check_story(story, links=True).errors == []


@pytest.fixture
def app_client(env, monkeypatch):  # noqa: F811
    yield _AppClient(env, monkeypatch)


def test_2_save_line_save_text_and_save_story_edit_on_a_general_deck(app_client):
    app = app_client
    v1 = app.store_via_save_story(copy.deepcopy(EXAMPLE))
    assert app.env.deck_row(app.sid)["slide_count"] == len(EXAMPLE["topics"])

    out = htmlit_deck.save_line(app.sid, "options/settled", "My own settled line.", expected_version=v1)
    assert out == {"id": "options/settled", "text": "My own settled line.", "version": v1 + 1}
    old = "Change the answer, not the layout"
    out = htmlit_deck.save_text(app.sid, "options/0.1", old, "Change the answer", expected_version=v1 + 1)
    assert out == {"id": "options/0.1", "text": "Change the answer", "version": v1 + 2}
    stored = htmlit_deck.load(app.sid)["story"]
    assert htmlit_deck.lines(stored) == {"options/settled": "My own settled line."}
    assert htmlit_deck.texts(stored) == {"options/0.1": {"old": old, "text": "Change the answer"}}

    # The Story view shows the story without person edits; the person retitles a slide and drops the end topic.
    edit = htmlit_deck.story_for_editing(stored)
    edit["topics"][4]["title"] = "What the first month takes"
    edit["topics"] = [t for t in edit["topics"] if t["kind"] != "end"]
    assert htmlit_deck.save_story_edit(app.sid, copy.deepcopy(edit), expected_version=v1 + 2) == {"version": v1 + 3}

    saved = htmlit_deck.load(app.sid)["story"]
    assert saved["mode"] == "general"
    assert [t["kind"] for t in saved["topics"]] == [t["kind"] for t in EXAMPLE["topics"]]
    assert saved["topics"][-1] == {"kind": "end", "id": "end-1"}  # put back by the normalizer, before the checks
    assert saved["topics"][4]["title"] == "What the first month takes"
    assert saved["deck"]["builds"] == {"level": "medium", "topics": ["options", "first-step"]}
    # The stored person edits are put back over the edit.
    assert htmlit_deck.lines(saved) == {"options/settled": "My own settled line."}
    assert htmlit_deck.texts(saved) == {"options/0.1": {"old": old, "text": "Change the answer"}}
    expected = copy.deepcopy(G.normalize_general(edit))
    expected["deck"]["builds"] = {"level": "medium", "topics": ["options", "first-step"]}  # with_builds' Medium list
    expected["deck"]["lines"] = {"options/settled": "My own settled line."}
    expected["deck"]["text"] = {"options/0.1": {"old": old, "text": "Change the answer"}}
    assert saved == expected
    deck = app.env.deck_row(app.sid)
    assert (deck["title"], deck["slide_count"]) == (EXAMPLE["title"], len(EXAMPLE["topics"]))


def test_2_a_story_edit_with_no_ids_and_no_title_topic_is_saved_normalized(app_client):
    app = app_client
    v1 = app.store_via_save_story(copy.deepcopy(NORMALIZED))
    edit = copy.deepcopy(RAW)
    edit["topics"][0]["title"] = "Four goals for the launch"
    assert htmlit_deck.save_story_edit(app.sid, copy.deepcopy(edit), expected_version=v1) == {"version": v1 + 1}
    saved = htmlit_deck.load(app.sid)["story"]
    normalized = G.normalize_general(edit)
    assert _ids(saved) == _ids(normalized) == _ids(NORMALIZED)
    assert saved["topics"] == normalized["topics"]
    assert app.env.deck_row(app.sid)["slide_count"] == len(normalized["topics"])


# --- 3. architect_view -----------------------------------------------------------------------


def test_3_architect_view_on_the_example_story():
    from src.domain.deck_spec import DeckSpec

    spec = htmlit_deck.architect_view(copy.deepcopy(EXAMPLE), 7)
    assert isinstance(spec, DeckSpec)
    labels = [t.label for t in htmlit_deck.topics(EXAMPLE)]
    assert (spec.title, spec.audience, spec.purpose, spec.argument, spec.call_to_action) == (
        EXAMPLE["title"], "", "Presenter name, and the date", EXAMPLE["title"], "A date to begin")
    assert spec.narrative_arc == labels
    assert [(s.position, s.purpose) for s in spec.slides] == list(enumerate(labels))
    assert [(f.key, f.value) for f in spec.resolved_data.figures] == [
        ("People", "3"), ("Weekly time", "4 hours"), ("First review", "2 weeks")]
    assert spec.design_contract.design_system_id == 7


def test_3_architect_view_on_a_bare_general_story_with_an_audience():
    story = G.normalize_general({"title": "Bare deck", "audience": "The board", "topics": [
        {"kind": "points", "title": "Only points here", "points": ["One"]},
        {"kind": "figures", "title": "First figures", "figures": [{"label": "A", "value": "1"}]},
        {"kind": "close", "title": "Early close", "points": ["Not this one", "Nor this"]},
        {"kind": "figures", "title": "More figures", "figures": [{"label": "B", "value": "2"},
                                                                  {"label": "C", "value": "3"}]},
        {"kind": "close", "title": "Last close", "points": ["First", "The last point"]},
    ]})
    spec = htmlit_deck.architect_view(story, None)
    assert (spec.title, spec.audience, spec.purpose, spec.argument, spec.call_to_action) == (
        "Bare deck", "The board", "", "Bare deck", "The last point")
    # Decision 9: five content topics and no agenda, so the deck opens with the renderer-owned map, one more slide.
    assert len(spec.slides) == len(story["topics"]) + 1 == 8
    assert [(f.key, f.value) for f in spec.resolved_data.figures] == [("A", "1"), ("B", "2"), ("C", "3")]


def test_3_architect_view_with_no_close_and_no_figures():
    story = G.normalize_general({"topics": [{"kind": "points", "title": "Just one slide", "points": ["One"]}]})
    spec = htmlit_deck.architect_view(story, None)
    assert (spec.title, spec.audience, spec.purpose, spec.call_to_action) == (G.NEUTRAL_TITLE["title"], "", "", "")
    assert spec.resolved_data.figures == []
    assert len(spec.slides) == 3


def test_3_architect_view_on_a_raw_story_counts_the_slides_of_its_own_deck():
    """The architect's turn (``nodes.py``) sets the committed positions from ``topic_count(story)`` on the stored
    story as it is, so the view's slides follow the deck that story builds, never its normalized form."""
    assert len(htmlit_deck.topics(RAW)) != len(NORMALIZED["topics"]), "the raw story lacks title and end topics"
    spec = htmlit_deck.architect_view(copy.deepcopy(RAW), None)
    labels = [t.label for t in htmlit_deck.topics(RAW)]
    assert len(spec.slides) == htmlit_deck.topic_count(RAW) == len(labels)
    assert spec.narrative_arc == labels
    assert (spec.title, spec.argument, spec.call_to_action) == (RAW["title"], RAW["title"], "Set the date")


# sha256 of json.dumps(architect_view(story, 7).model_dump(mode="json"), sort_keys=True, ensure_ascii=False), computed
# at 83d76d20, where architect_view, topics() and deck_spec.py are byte-identical to dcde4fcf
# (git diff dcde4fcf 83d76d20 -- src/services/htmlit_deck.py src/domain/deck_spec.py is empty) and T1's goldens pin
# the preset decks it reads.
ARCHITECT_VIEW_SHA256 = {
    "pov": "edbc806cd12bdca6d96826a016e282932c442838b2beb26471a7e69645057fb0",
    "demo": "837bfb668f0ddadd277c516112b770f69a0a8ad3ca2e39c773c3d18477a07ec3",
}


@pytest.mark.parametrize("which", ["pov", "demo"])
def test_3_architect_view_on_a_preset_story_equals_the_dcde4fcf_output(which):
    story = POV if which == "pov" else DEMO
    spec = htmlit_deck.architect_view(copy.deepcopy(story), 7)
    body = json.dumps(spec.model_dump(mode="json"), sort_keys=True, ensure_ascii=False)
    assert hashlib.sha256(body.encode("utf-8")).hexdigest() == ARCHITECT_VIEW_SHA256[which]
    assert (spec.audience, spec.purpose, spec.call_to_action) == (
        story["audience"], story["decision"], story["next_step"])


# --- 4. story_in_message ---------------------------------------------------------------------


PASTED = {"mode": "general", "title": "Pasted deck", "topics": [
    {"kind": "points", "title": "What we found", "points": ["One finding"]},
    {"kind": "close", "title": "What we do next", "points": ["Agree the owner"]},
]}


@pytest.mark.parametrize("message", [
    json.dumps(PASTED),
    "Here is the story:\n```json\n" + json.dumps(PASTED, indent=1) + "\n```\nThanks.",
], ids=["bare-json", "fenced"])
def test_4_a_pasted_general_story_comes_back_normalized(message):
    found = htmlit_deck.story_in_message(message)
    assert found == G.normalize_general(PASTED)
    assert [t["id"] for t in found["topics"]] == ["title-1", "points-1", "close-1", "end-1"]
    assert found["topics"][0] == {"kind": "title", "title": "Pasted deck", "id": "title-1"}


def test_4_a_pasted_general_story_keeps_its_own_ids_and_is_returned_as_normalized():
    assert htmlit_deck.story_in_message(json.dumps(EXAMPLE)) == G.normalize_general(EXAMPLE) == EXAMPLE


@pytest.mark.parametrize("value", [
    {"title": "No mode", "topics": PASTED["topics"]},
    {"topics": PASTED["topics"]},
    {"mode": "general", "title": "Empty", "topics": []},
    {"mode": "general", "title": "Not a list", "topics": "points"},
    {"mode": "general", "title": "No topics"},
], ids=["topics-no-mode", "only-topics", "empty-topics", "topics-not-a-list", "no-topics"])
def test_4_json_that_is_not_a_general_paste_is_a_normal_request(value):
    assert htmlit_deck.story_in_message(json.dumps(value)) is None


@pytest.mark.parametrize("story", [DEMO_FIXTURE, POV, DEMO], ids=["demo-fixture", "pov", "demo"])
def test_4_preset_stories_are_still_taken_as_is(story):
    assert htmlit_deck.story_in_message(json.dumps(story)) == story
    assert htmlit_deck.story_in_message("```json\n" + json.dumps(story) + "\n```") == story


@pytest.mark.parametrize("message", ["Make me a deck about the spring launch.", "", "{not json}"])
def test_4_a_plain_message_is_no_story(message):
    assert htmlit_deck.story_in_message(message) is None


# --- 5. warnings, plain_warnings, advice -----------------------------------------------------


TWELVE = _topics(["title", "section"] + ["points"] * 8 + ["close", "end"])  # 12 topics, one section
FOUR = _topics(["title", "points", "close", "end"])


def test_5_the_twelve_topic_fixture_is_what_it_says():
    assert len(TWELVE["topics"]) == 12 and [t["kind"] for t in TWELVE["topics"]].count("section") == 1
    expected = G.general_warnings(G.normalize_general(TWELVE))
    assert len(expected) == 1 and "only one section divider" in expected[0]


def test_5_the_parts_advice_reaches_warnings_plain_warnings_and_advice():
    expected = G.general_warnings(G.normalize_general(TWELVE))
    assert htmlit_deck.advice(copy.deepcopy(TWELVE)) == expected
    found = htmlit_deck.warnings(copy.deepcopy(TWELVE))
    plain = htmlit_deck.plain_warnings(copy.deepcopy(TWELVE))
    for line in expected:
        assert line in found
        assert line in plain
    assert set(htmlit_deck.advice(TWELVE)) <= set(found)


def test_5_a_four_topic_general_deck_gets_no_advice_and_no_warnings():
    assert G.general_warnings(G.normalize_general(FOUR)) == []
    assert htmlit_deck.advice(FOUR) == []
    assert htmlit_deck.warnings(FOUR) == []
    assert htmlit_deck.plain_warnings(FOUR) == []


# A raw story of 10 topics with no title topic: the normalizer adds one, so the normalized story counts 11 and
# draws advice (no section, and no close last) that the raw story would not.
SHORT_RAW = {"title": "Ten slides", "topics": _topics(["points"] * 9 + ["end"])["topics"]}
# A raw story with no end topic and a trailing appendix: counted raw, the appendix makes 11 topics and the last
# content topic a points (close advice); normalized, the end lands before the appendix and only 9 count.
APPENDIX_RAW = {"title": "With an appendix", "topics": (
    _topics(["title", "section"] + ["points"] * 5 + ["close"])["topics"]
    + [{"kind": "section", "title": "Reference", "eyebrow": "Appendix"},
       {"kind": "points", "title": "Extra detail one", "points": ["More"]},
       {"kind": "points", "title": "Extra detail two", "points": ["More"]}])}


@pytest.mark.parametrize("story", [SHORT_RAW, APPENDIX_RAW], ids=["no-title-topic", "appendix-no-end"])
def test_5_advice_and_warnings_read_the_normalized_story(story):
    raw, normalized = G.general_warnings(story), G.general_warnings(G.normalize_general(story))
    assert raw != normalized, "the fixture tells the raw count from the normalized one"
    assert htmlit_deck.advice(copy.deepcopy(story)) == normalized
    found = htmlit_deck.warnings(copy.deepcopy(story))
    plain = htmlit_deck.plain_warnings(copy.deepcopy(story))
    for line in normalized:
        assert line in found and line in plain
    for line in set(raw) - set(normalized):
        assert line not in found and line not in plain


@pytest.mark.parametrize("story", [POV, DEMO, DEMO_FIXTURE, None, "text", {}, {"topics": "x"}],
                         ids=["pov", "demo", "demo-fixture", "none", "string", "empty", "topics-not-a-list"])
def test_5_advice_is_empty_for_anything_but_a_general_story(story):
    assert htmlit_deck.advice(copy.deepcopy(story)) == []


def test_5_preset_warnings_are_unchanged_and_carry_no_advice():
    # The preset fixtures draw no general advice; their warnings come from the kit's own story_warnings as before.
    for story in (POV, DEMO):
        assert htmlit_deck._story_warnings(copy.deepcopy(story)) == list(htmlit_deck.kit()["deck"].story_warnings(
            copy.deepcopy(story)))


class _Boom:
    def __deepcopy__(self, memo):
        raise RuntimeError("cannot copy")


def test_5_advice_never_raises(caplog):
    story = {"mode": "general", "title": "Broken", "topics": [_Boom()]}
    with caplog.at_level(logging.WARNING, logger=htmlit_deck.logger.name):
        assert htmlit_deck.advice(story) == []
    levels = [r.levelno for r in caplog.records if r.name == htmlit_deck.logger.name]
    assert levels and set(levels) == {logging.WARNING}


@pytest.mark.parametrize("story", [TWELVE, FOUR, NORMALIZED, EXAMPLE, SHORT_RAW],
                         ids=["twelve", "four", "normalized", "example", "short-raw"])
def test_5_story_warnings_log_no_exception_for_a_general_story(story, caplog, monkeypatch):
    kit_calls = []
    real = htmlit_deck.kit()["deck"].story_warnings
    monkeypatch.setattr(htmlit_deck.kit()["deck"], "story_warnings", lambda s: kit_calls.append(s) or real(s))
    with caplog.at_level(logging.DEBUG):
        htmlit_deck._story_warnings(copy.deepcopy(story))
        htmlit_deck.warnings(copy.deepcopy(story))
        htmlit_deck.plain_warnings(copy.deepcopy(story))
        htmlit_deck.advice(copy.deepcopy(story))
    assert [r.getMessage() for r in caplog.records if r.exc_info or r.levelno >= logging.WARNING] == []
    assert kit_calls == [], "the preset story_warnings is never asked about a general story"


# --- 6. with_builds --------------------------------------------------------------------------


def _without_builds(story):
    out = copy.deepcopy(story)
    out.get("deck", {}).pop("builds", None)
    return out


# Decision 10: the Medium list is every diagram topic (the compare and the close), whatever deck.builds.topics names.
@pytest.mark.parametrize("builds,topics,lines", [
    (None, ["options", "first-step"], []),
    ({"level": "medium"}, ["options", "first-step"], []),
    ({"level": "medium", "topics": []}, ["options", "first-step"], []),
    # An explicit entry naming the agenda (a points topic) does not make it build.
    ({"level": "medium", "topics": ["agenda"]}, ["options", "first-step"], []),
    # A section always shows whole, and naming it says nothing.
    ({"level": "medium", "topics": ["how-it-works"]}, ["options", "first-step"], []),
    ({"level": "on"}, ["options", "first-step"], []),
], ids=["no-builds", "level-only", "empty-topics", "explicit-agenda", "never-kind", "on"])
def test_6_with_builds_on_a_general_story_gives_every_diagram_topic(builds, topics, lines):
    story = _without_builds(EXAMPLE)
    if builds is not None:
        story["deck"]["builds"] = copy.deepcopy(builds)
    out, said = htmlit_deck.with_builds(story)
    level = (builds or {}).get("level", "medium")
    assert out["deck"]["builds"] == {"level": level, "topics": topics}
    assert said == lines
    assert {k: v for k, v in out.items() if k != "deck"} == {k: v for k, v in story.items() if k != "deck"}


# An agenda is a points topic whose items jump (``goto``). Item TEXT that only mentions ``data-goto=`` is not one
# (Addendum 7b: the match is ``\sdata-goto="``, a quote required, read by one kit helper shared with the build).
AGENDA_LOOKALIKE = {"mode": "general", "title": "Markup words", "topics": [
    {"kind": "title", "id": "opening", "title": "Markup words"},
    {"kind": "points", "id": "map", "title": "Where we go", "points": [
        {"text": "The words", "goto": "words"}, {"text": "The options", "goto": "sides"}]},
    {"kind": "points", "id": "words", "title": "Attributes we write", "points": [
        'An item may say data-goto="x" in plain text', "Or data-goto= with nothing after it"]},
    {"kind": "compare", "id": "sides", "title": "Two ways to write it",
     "left": {"label": "Plain", "points": ["Text only"]}, "right": {"label": "Marked", "points": ["Text and tags"]}},
    {"kind": "end", "id": "done"},
]}


def test_6_with_builds_skips_a_real_agenda_and_text_that_mentions_data_goto():
    """Decision 10: both points topics (the real agenda and the look-alike) are whole; the compare builds."""
    out, said = htmlit_deck.with_builds(copy.deepcopy(AGENDA_LOOKALIKE))
    assert out["deck"]["builds"] == {"level": "medium", "topics": ["sides"]}
    assert said == []


def _section(deck_html, sid):
    return htmlit_deck.topic_sections(deck_html)[sid]


def test_6_the_built_medium_deck_picks_the_same_topics_as_with_builds():
    """The kit's own Medium picks (``general_levels``) are the same as with_builds': only the compare builds."""
    deck = htmlit_deck.kit()["deck"].build(copy.deepcopy(AGENDA_LOOKALIKE), htmlit_deck.PRESENTER_NAME)
    assert 'data-builds-level="medium"' in deck
    built = {sid for sid, sec in htmlit_deck.topic_sections(deck).items() if re.search(r'\sdata-b="\d+"', sec)}
    assert built == {"sides"}


# --- 7. the T1 contract test (edited in test_htmlit_general_contract.py) ----------------------


def test_7_the_t1_four_topic_story_now_passes_check_story():
    from tests.unit import test_htmlit_general_contract as contract

    assert not hasattr(contract, "test_a_general_four_topic_story_does_not_pass_the_preset_check_yet")
    flipped = contract.test_a_general_four_topic_story_passes_check_story
    assert not [m for m in getattr(flipped, "pytestmark", []) if m.name == "xfail"]
