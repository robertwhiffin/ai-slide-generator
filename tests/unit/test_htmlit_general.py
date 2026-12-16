"""General (non-Databricks) html-it story: kinds, validator, writer prompt."""
import copy

import pytest

from src.services import htmlit_general as g

SAMPLE = {
    "topics": [
        {"kind": "title", "title": "T", "subtitle": "S"},
        {"kind": "section", "title": "Part one"},
        {"kind": "points", "title": "P", "points": ["a", "b"]},
        {"kind": "compare", "title": "C",
         "left": {"label": "Now", "points": ["x"]},
         "right": {"label": "Next", "points": ["y"]}},
        {"kind": "figures", "title": "F", "figures": [{"label": "Users", "value": "12"}]},
        {"kind": "close", "title": "Close", "points": ["go"]},
        {"kind": "end"},
    ]
}


def _with(index, **changes):
    story = copy.deepcopy(SAMPLE)
    story["topics"][index].update(changes)
    return story


def test_kinds_cover_the_seven_kinds():
    assert set(g.KINDS) == {"title", "section", "points", "compare", "figures", "close", "end"}
    assert g.KINDS["title"] == ("title",)
    assert g.KINDS["end"] == ()


def test_neutral_copy_has_no_databricks_text():
    for text in (str(g.NEUTRAL_TITLE), str(g.NEUTRAL_END)):
        for banned in ("Databricks", "FY27", "4 C"):
            assert banned not in text


def test_valid_sample_uses_every_kind():
    assert {t["kind"] for t in SAMPLE["topics"]} == set(g.KINDS)
    assert g.check_general_story(SAMPLE) == []


@pytest.mark.parametrize("story", [{}, {"topics": "x"}, {"topics": {}}, None, []])
def test_missing_or_non_list_topics(story):
    errors = g.check_general_story(story)
    assert errors == ["story needs a 'topics' list"]


def test_empty_topics():
    assert g.check_general_story({"topics": []})


def test_too_many_topics():
    story = {"topics": [{"kind": "section", "title": "x"}] * 41}
    assert any("40" in e for e in g.check_general_story(story))
    assert g.check_general_story({"topics": [{"kind": "section", "title": "x"}] * 38}) == []
    assert any("40" in e for e in g.check_general_story({"topics": [{"kind": "section", "title": "x"}] * 39}))


def test_unknown_kind():
    errors = g.check_general_story(_with(1, kind="bogus"))
    assert any("bogus" in e for e in errors)


def test_topic_not_an_object():
    story = copy.deepcopy(SAMPLE)
    story["topics"][1] = "nope"
    assert g.check_general_story(story)


@pytest.mark.parametrize("index,field", [(1, "title"), (2, "title"), (2, "points"),
                                         (3, "left"), (3, "right"), (4, "figures"), (5, "points")])
def test_missing_required_field(index, field):
    story = copy.deepcopy(SAMPLE)
    del story["topics"][index][field]
    errors = g.check_general_story(story)
    assert any(field in e for e in errors)


@pytest.mark.parametrize("index,field", [(2, "points"), (4, "figures"), (5, "points")])
def test_empty_list_rejected(index, field):
    assert g.check_general_story(_with(index, **{field: []}))


def test_points_must_be_strings():
    assert g.check_general_story(_with(2, points=["ok", 3]))


def test_compare_sides_need_label_and_points():
    assert g.check_general_story(_with(3, left={"label": "Now"}))
    assert g.check_general_story(_with(3, right={"points": ["y"]}))
    assert g.check_general_story(_with(3, right={"label": "N", "points": []}))


def test_figures_need_label_and_value():
    assert g.check_general_story(_with(4, figures=[{"label": "Users"}]))
    assert g.check_general_story(_with(4, figures=[{"value": "1"}]))


PAYLOAD = {"request": "REQ-TEXT", "outline": None, "data": {"k": "DATA-TEXT"},
           "architect_message": "ARCH", "changes": None, "current_story": None}


def test_prompt_required_sentences():
    p = g.build_general_prompt(PAYLOAD)
    for s in ("Write one topic per slide you need. Choose the number of topics that fits the content.",
              "Each topic is one slide kind: title, section, points, compare, figures, close or end.",
              "Use only names and figures from the REQUEST and DATA. Never invent one."):
        assert s in p
    assert "REQ-TEXT" in p and "DATA-TEXT" in p and "ARCH" in p


def test_prompt_has_no_databricks_deck_vocabulary():
    p = g.build_general_prompt(PAYLOAD)
    for banned in ("VERTICALS", "LAYERS", "PRODUCT DOCS", "DEMO_PACKAGE", "pov_story", "demo_story", "Databricks"):
        assert banned not in p


def test_prompt_errors_feedback():
    assert "did not build" not in g.build_general_prompt(PAYLOAD)
    p = g.build_general_prompt(PAYLOAD, errors=["bad one", "bad two"])
    assert ("Your last answer did not build. Fix every one of these and return the whole story again:\n"
            "- bad one\n- bad two") in p
