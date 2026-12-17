# ruff: noqa: F811 — fixtures are imported, then requested by name.
"""A general deck's whole-slide scripts, the Story-view accent save and the builder docstring (plan Task 12d).

Source: ruling M5 on ``REVIEW-midbuild-T11.md`` B3, I2 and I5.

1. At a level where it does not build, a content topic reads one whole-slide script: its
   headline as one sentence, then each item as its own paragraph, then the topic's own ``say`` as the last paragraph.
   The section's ``data-whole-say`` and ``data-settled-say``, ``_topic_says``, the single file and the
   ``export_documents`` notes all carry it. Acronyms in the own ``say`` are spelled out by the kit's own pass, so the
   expected text is built with the kit's ``expand_acronyms``, not by hand.
2. A topic whose own ``say`` equals the default text gets no second copy; a ``deck.whole_say[id]`` is read alone.
3. At On, a building topic's ``data-settled-say`` is still its own ``say`` (a guard, so the fix stays scoped).
4. ``save_story_edit`` of a general story whose accented topic's title was edited saves: the stale ``accent`` is
   dropped, the served ``h1``'s ``span.g`` holds ``split_title``'s last words, and every other accent is kept. The
   writer's ``check_story`` still refuses the stale accent (a guard: the writer keeps the error).
5. The vendored builder's docstring says "For a demo or POV story, the", never "For either kind".

The fixture is ``tests/unit/fixtures/htmlit_general/features_story.json`` (Task 12a), whose Medium picks are its
diagram topics ``options``, ``paths`` and ``first-step`` (decision 10). Its ``agenda`` (a points topic of path cards)
has its own ``say``; this file gives the ``first-step`` close topic one too, with an acronym in it. The agenda is whole
at Medium and Off; ``first-step`` builds at Medium (decision 10), so it is whole at Off only.

Guards that pass before the change: test 2's "equals the default" and ``deck.whole_say`` cases, test 3, and test 4's
``check_story`` half.

SABOTAGE (for the supervisor and reviewer):
  - drop the append of the own ``say`` in ``GeneralDeck._content``      -> the test 1 tests RED.
  - append the own ``say`` even when it equals the default text         -> test 2 "no second copy" RED.
  - let the own ``say`` win over ``deck.whole_say[id]``                  -> test 2 "whole_say alone" RED.
  - change the settled say of a building topic to the whole-say          -> test 3 RED.
  - drop the stale-accent strip in ``save_story_edit``                   -> the test 4 save tests RED (ValueError).
  - strip every accent, stale or not                                     -> test 4 "other accents kept" RED.
  - revert ``general_docstring.NEW`` and re-sync                         -> test 5 RED.
"""
from __future__ import annotations

import ast
import html
import re
from typing import List

import pytest

from src.services import htmlit_deck
from tests.unit.test_generation_rollback import (  # noqa: F401  (fixtures)
    _no_request_id_in_context,
    env,
)
from tests.unit.test_htmlit_general_features import (
    MEDIUM_TOPICS,
    built_topics,
    features_story,
    topic_by_id,
)
from tests.unit.test_htmlit_routes import app_client  # noqa: F401  (a fixture)

#: The agenda's own say (in the fixture) and the one this file gives the close topic (an acronym, first used here).
AGENDA_SAY = "That is the plan for the hour."
CLOSE_SAY = "Check the ROI with the owner before we start."
#: The default whole-slide script of each (R-whole): the headline as one sentence, then one paragraph per item.
AGENDA_DEFAULT = ["Our plan for the hour.", "Why we move. The reasons, in order.", "The two paths.",
                  "First step. Owner and date."]
CLOSE_DEFAULT = ["Agree the first step.", "Pick the path.", "Name an owner.", "Start with version 1.5 of the plan."]
INPUTS_DEFAULT = ["What the move takes.", "People: 40.", "Time: 2.5 weeks.", "Budget: Small."]
AGENDA_NOTES = "Name the parts in one breath."


def _kit():
    return htmlit_deck.kit()["deck"]


def _spoken(text: str) -> str:
    """*text* as the kit's acronym pass writes it at its first use (the full term, then the acronym)."""
    return _kit().expand_acronyms(text, _kit().GENERAL_GLOSSARY)[0]


def scripts_story() -> dict:
    """The features story with an own ``say`` (holding an acronym) on its close topic too."""
    story = features_story()
    topic_by_id(story, "first-step")["say"] = CLOSE_SAY
    return story


def at_level(story: dict, level: str) -> dict:
    return story if level == "medium" else htmlit_deck.with_builds_level(story, level)


def _tag(deck_html: str, tid: str) -> str:
    return re.match(r"<section\b[^>]*>", htmlit_deck.topic_sections(deck_html)[tid]).group(0)


def _says(deck_html: str, tid: str) -> str:
    """What the presenter and the exports read for *tid* (``_topic_says`` over its section, no saved lines)."""
    section = htmlit_deck.topic_sections(deck_html)[tid]
    return htmlit_deck._topic_says(section, tid, _tag(deck_html, tid), {})


def _notes(story: dict) -> dict:
    out = {}
    for doc in htmlit_deck.export_documents(story):
        tid = re.findall(r"history\.replaceState\(null,'',\"#([^\"/]+)/settled\"\)", doc["html"])
        assert len(tid) == 1
        out[tid[0]] = doc["notes"]
    return out


def _expected() -> dict:
    """The whole-slide script of each topic with its own say: the default paragraphs, then the say, spelled out."""
    return {
        "agenda": "\n\n".join(AGENDA_DEFAULT + [_spoken(AGENDA_SAY)]),
        "first-step": "\n\n".join(CLOSE_DEFAULT + [_spoken(CLOSE_SAY)]),
    }


# ---------------------------------------------------------------------------------------------------------------
# The fixture
# ---------------------------------------------------------------------------------------------------------------
def test_the_two_topics_with_their_own_say_are_content_topics_and_only_the_close_builds_at_medium():
    story = scripts_story()
    assert topic_by_id(story, "agenda")["say"] == AGENDA_SAY
    deck = htmlit_deck.render(story, "deck.html")
    assert built_topics(deck) == set(MEDIUM_TOPICS)
    assert "agenda" not in MEDIUM_TOPICS
    assert "first-step" in MEDIUM_TOPICS and "first-step" in built_topics(deck), (
        "decision 10: the close topic passes the diagram test and builds at Medium")
    for tid in ("agenda", "first-step"):
        assert htmlit_deck._attr_of(_tag(deck, tid), "data-topic-kind") in ("points", "close")
    assert _spoken(CLOSE_SAY) != CLOSE_SAY, "the close topic's say holds an acronym the kit spells out"
    assert "ROI" not in htmlit_deck.render(features_story(), "deck.html"), "its first use is in that say"


# ---------------------------------------------------------------------------------------------------------------
# 1. A whole content topic's script keeps every item and its own say, at Medium and Off
# ---------------------------------------------------------------------------------------------------------------
#: (level, tid) where the topic is whole: the agenda at Medium and Off, the close at Off only (decision 10).
WHOLE_CASES = [("medium", "agenda"), ("off", "agenda"), ("off", "first-step")]


@pytest.mark.parametrize("level, tid", WHOLE_CASES)
def test_1_the_whole_say_and_settled_say_are_the_headline_each_item_then_the_own_say(level, tid):
    deck = htmlit_deck.render(at_level(scripts_story(), level), "deck.html")
    assert tid not in built_topics(deck)
    tag = _tag(deck, tid)
    want = _expected()[tid]
    assert htmlit_deck._attr_of(tag, "data-whole-say") == want
    assert htmlit_deck._attr_of(tag, "data-settled-say") == want
    assert want.split("\n\n")[-1] == _spoken(topic_by_id(scripts_story(), tid)["say"]), "the own say is last"


@pytest.mark.parametrize("level, tid", WHOLE_CASES)
def test_1_topic_says_and_the_single_file_read_the_items_and_the_own_say(level, tid):
    story = at_level(scripts_story(), level)
    want = _expected()[tid]
    assert _says(htmlit_deck.render(story, "deck.html"), tid) == want
    single = htmlit_deck.single_file_html(story)
    assert htmlit_deck._attr_of(_tag(single, tid), "data-settled-say") == want
    assert _says(single, tid) == want


@pytest.mark.parametrize("level", ["medium", "off"])
def test_1_export_notes_carry_each_item_and_the_own_say(env, level):
    notes = _notes(at_level(scripts_story(), level))
    want = _expected()
    assert notes["agenda"].startswith(want["agenda"] + "\n\n") and notes["agenda"].endswith(AGENDA_NOTES)
    if level == "off":
        assert notes["first-step"].startswith(want["first-step"])
    cases = (("agenda", AGENDA_DEFAULT), ("first-step", CLOSE_DEFAULT))
    for tid, items in (c for c in cases if (level, c[0]) in WHOLE_CASES):
        at = 0
        for part in items + [_spoken(topic_by_id(scripts_story(), tid)["say"])]:
            found = notes[tid].find(part, at)
            assert found >= 0, f"{tid}: {part!r} is missing from the notes, or out of order"
            at = found + len(part)


@pytest.mark.parametrize("level", ["medium", "off"])
def test_1_a_whole_topic_with_no_own_say_keeps_the_default_alone(level):
    deck = htmlit_deck.render(at_level(scripts_story(), level), "deck.html")
    tag = _tag(deck, "inputs")
    assert htmlit_deck._attr_of(tag, "data-whole-say") == "\n\n".join(INPUTS_DEFAULT)
    assert htmlit_deck._attr_of(tag, "data-settled-say") == "\n\n".join(INPUTS_DEFAULT)


# ---------------------------------------------------------------------------------------------------------------
# 2. No second copy of a say that equals the default; deck.whole_say is read alone
# ---------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("level", ["medium", "off", "on"])
def test_2_an_own_say_that_equals_the_default_text_gets_no_second_copy(level):
    story = scripts_story()
    topic_by_id(story, "inputs")["say"] = "\n\n".join(INPUTS_DEFAULT)
    deck = htmlit_deck.render(at_level(story, level), "deck.html")
    whole = htmlit_deck._attr_of(_tag(deck, "inputs"), "data-whole-say")
    assert whole == "\n\n".join(INPUTS_DEFAULT)
    assert htmlit_deck._attr_of(_tag(deck, "inputs"), "data-settled-say") == whole


@pytest.mark.parametrize("level", ["medium", "off", "on"])
def test_2_a_deck_whole_say_entry_is_read_alone_over_the_own_say_and_the_items(level):
    own = "Our own whole script for the agenda."
    story = scripts_story()
    story["deck"] = {"whole_say": {"agenda": own}}
    deck = htmlit_deck.render(at_level(story, level), "deck.html")
    assert htmlit_deck._attr_of(_tag(deck, "agenda"), "data-whole-say") == own
    if level != "on":
        assert htmlit_deck._attr_of(_tag(deck, "agenda"), "data-settled-say") == own
        assert _says(deck, "agenda") == own


# ---------------------------------------------------------------------------------------------------------------
# 3. At On, a building topic's settled say is still its own say (pinned, so the fix stays scoped)
# ---------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("tid", ["agenda", "first-step"])
def test_3_at_on_a_building_topic_settled_say_is_its_own_say(tid):
    deck = htmlit_deck.render(at_level(scripts_story(), "on"), "deck.html")
    assert tid in built_topics(deck)
    want = _spoken(topic_by_id(scripts_story(), tid)["say"])
    assert htmlit_deck._attr_of(_tag(deck, tid), "data-settled-say") == want
    assert _says(deck, tid) == want


# ---------------------------------------------------------------------------------------------------------------
# 4. A Story-view title edit on an accented topic saves; the writer's check keeps the error
# ---------------------------------------------------------------------------------------------------------------
NEW_TITLE = "Our plan for this afternoon"
STALE = "'accent' must be the last words of its 'title'"


def _edited() -> dict:
    """The stored story with the agenda's title edited in the Story view, its accent ("the hour") left as it was."""
    story = features_story()
    agenda = topic_by_id(story, "agenda")
    assert agenda["accent"] == "the hour" and agenda["title"].endswith("the hour")
    agenda["title"] = NEW_TITLE
    return story


def test_4_check_story_still_refuses_the_stale_accent():
    errors = htmlit_deck.check_story(_edited(), links=True).errors
    assert any(STALE in err for err in errors), errors
    assert errors and all(STALE in err for err in errors), "the stale accent is the edit's only error"


def test_4_a_story_view_title_edit_on_an_accented_topic_saves_with_no_value_error(app_client):
    app = app_client
    v1 = app.store_via_save_story(features_story())
    assert htmlit_deck.save_story_edit(app.sid, _edited(), expected_version=v1) == {"version": v1 + 1}
    loaded = htmlit_deck.load(app.sid)["story"]
    agenda = topic_by_id(loaded, "agenda")
    assert agenda["title"] == NEW_TITLE
    assert "accent" not in agenda, "the stale accent is dropped from the stored topic"


def test_4_the_saved_deck_headline_wears_split_title_last_words(app_client):
    app = app_client
    v1 = app.store_via_save_story(features_story())
    htmlit_deck.save_story_edit(app.sid, _edited(), expected_version=v1)
    r = app.get_file("deck.html")
    assert r.status_code == 200, r.text
    lead, accent = _kit().split_title(NEW_TITLE)
    h1 = re.search(r"<h1>(.*?)</h1>", htmlit_deck.topic_sections(r.text)["agenda"], re.S).group(1)
    g = re.findall(r'<span class="g">(.*?)</span>', h1, re.S)
    assert [html.unescape(x) for x in g] == [accent]
    assert html.unescape(re.sub(r"<[^>]+>", "", h1)).split() == NEW_TITLE.split()
    assert lead and accent != "the hour"


def test_4_the_save_keeps_every_accent_that_still_ends_its_title(app_client):
    app = app_client
    v1 = app.store_via_save_story(features_story())
    htmlit_deck.save_story_edit(app.sid, _edited(), expected_version=v1)
    loaded = htmlit_deck.load(app.sid)["story"]
    kept = {t["id"]: t.get("accent") for t in loaded["topics"] if t["id"] != "agenda"}
    want = {t["id"]: t.get("accent") for t in features_story()["topics"] if t["id"] != "agenda"}
    assert kept == want and kept["opening"] == "move together"
    h1 = re.search(r"<h1>(.*?)</h1>", htmlit_deck.topic_sections(app.get_file("deck.html").text)["opening"], re.S)
    assert re.findall(r'<span class="g">(.*?)</span>', h1.group(1)) == ["move together"]


def test_4_an_accent_that_ends_its_title_after_stripping_is_kept(app_client):
    """The strip compares stripped text, as the check does: a title or accent edited with stray outer spaces still
    ends with its accent, so the accent stays (T12d review).

    SABOTAGE: compare ``title.endswith(accent)`` unstripped in ``_drop_stale_accents`` -> RED (the accent is dropped).
    """
    app = app_client
    v1 = app.store_via_save_story(features_story())
    edit = features_story()
    agenda = topic_by_id(edit, "agenda")
    agenda["title"], agenda["accent"] = agenda["title"] + "  ", " " + agenda["accent"]
    assert not htmlit_deck.check_story(edit, links=True).errors, "the check accepts the spaced accent"
    assert htmlit_deck.save_story_edit(app.sid, edit, expected_version=v1) == {"version": v1 + 1}
    assert topic_by_id(htmlit_deck.load(app.sid)["story"], "agenda").get("accent") == " the hour"


# ---------------------------------------------------------------------------------------------------------------
# 5. The vendored builder's docstring is true of a general story
# ---------------------------------------------------------------------------------------------------------------
def _docstrings() -> List[str]:
    path = htmlit_deck.KIT / "build_demo_deck.py"
    return [ast.get_docstring(ast.parse(path.read_text(encoding="utf-8")), clean=False) or "",
            _kit().__doc__ or ""]


def test_5_the_vendored_builder_docstring_names_a_demo_or_pov_story_not_either_kind():
    for doc in _docstrings():
        flat = " ".join(doc.split())
        assert "For a demo or POV story, the" in flat
        assert "For either kind" not in flat
        assert "a general story" in flat, "the docstring still says what a general story builds"


def test_5_the_patch_writes_that_wording():
    from scripts.html_it_kit_patches import general_docstring

    assert "For a demo or POV story, the" in general_docstring.NEW
    assert "For either kind" not in general_docstring.NEW
