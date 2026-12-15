"""The general story's schema, check, normalizer, warnings and runbook page (plan Task 8a).

``src.services.htmlit_general`` (``GEN``) holds, for a general story: ``GENERAL_SCHEMA`` (Draft 2020-12, the source of
truth for shape and limits, rulings 1, 11 and 17, R-shape), ``is_general`` (ruling 9, agreeing with the kit's),
``normalize_general`` (rulings 4 and 5), ``check_general_story`` (ruling 1's checks a schema cannot state: unique ids,
title first, one ``end``, the appendix part, ``goto`` targets, ``accent``, no ``goto`` with ``detail``, the topic count
after normalization), ``general_warnings`` (R-warnings as plan correction C-main-1 rewrites it: advice only,
``PART_MAX_CONTENT = 13``) and ``NO_RUNBOOK_PAGE`` (ruling 14).

Every name is looked up inside its test (``_need``), so a missing name fails that test alone with its own reason.
No test here renders a general story or calls ``htmlit_deck.check_story`` on one (plan correction 5).
"""
from __future__ import annotations

import ast
import copy
import json
import pathlib

import jsonschema
import pytest

from src.services import htmlit_deck
from src.services import htmlit_general as GEN
from tests.unit.test_htmlit_general import SAMPLE

REPO = pathlib.Path(__file__).resolve().parents[2]
EXAMPLE_STORY = REPO / "tests/unit/fixtures/htmlit_general/example_story.json"


def _need(name):
    if not hasattr(GEN, name):
        pytest.fail(f"src.services.htmlit_general has no {name!r} yet (Task 8a)")
    return getattr(GEN, name)


def _kit():
    return htmlit_deck.kit()["deck"]


def _example():
    return json.loads(EXAMPLE_STORY.read_text(encoding="utf-8"))


def _preset(name):
    return json.loads((htmlit_deck.KIT / "examples" / name).read_text(encoding="utf-8"))


# ---------------------------------------------------------------------------------------------------------------------
# Topic builders. No ids unless a test gives one (ruling 1: a topic's id is optional before normalization).
def T(title="Deck title", **kw):
    return {"kind": "title", "title": title, **kw}


def S(title="Part", **kw):
    return {"kind": "section", "title": title, **kw}


def APP(title="Reference", eyebrow="Appendix", **kw):
    return {"kind": "section", "title": title, "eyebrow": eyebrow, **kw}


def P(title="Points", points=None, **kw):
    return {"kind": "points", "title": title, "points": list(points or ["One", "Two"]), **kw}


def CMP(title="Compare", **kw):
    return {"kind": "compare", "title": title,
            "left": {"label": "Now", "points": ["x"]},
            "right": {"label": "Next", "points": ["y"]}, **kw}


def FIG(title="Figures", figures=None, **kw):
    return {"kind": "figures", "title": title, "figures": list(figures or [{"label": "Users", "value": "12"}]), **kw}


def CL(title="Close", points=None, **kw):
    return {"kind": "close", "title": title, "points": list(points or ["Go"]), **kw}


def E(**kw):
    return {"kind": "end", **kw}


def _story(topics, **kw):
    return {"topics": copy.deepcopy(topics), **kw}


def _names(errors, i):
    """True when some plain check error names topic index *i* (T2's ``topics[i]`` form)."""
    return any(f"topics[{i}]" in e for e in errors)


def _validator():
    schema = _need("GENERAL_SCHEMA")
    jsonschema.Draft202012Validator.check_schema(schema)
    return jsonschema.Draft202012Validator(schema)


def _schema_errors(story):
    return list(_validator().iter_errors(story))


def _schema_names(errors, i):
    """True when some schema error sits at or under ``topics[i]``."""
    return any(list(e.absolute_path)[:2] == ["topics", i] for e in errors)


# ---------------------------------------------------------------------------------------------------------------------
# Test 1. is_general agrees between GEN and the kit (ruling 9, correction 11).
IS_GENERAL_TABLE = [
    ("preset POV", lambda: _preset("pov-package/pov_story.json"), False),
    ("preset demo", lambda: _preset("demo-package/demo_story.json"), False),
    ("mode general", lambda: {"mode": "general", "title": "X", "topics": [T()]}, True),
    ("mode general without topics", lambda: {"mode": "general"}, True),
    ("mode general with a story object", lambda: {"mode": "general", "topics": [T()], "story": {}}, True),
    ("topics without mode", lambda: {"topics": [T(), E()]}, True),
    ("empty topics list without mode", lambda: {"topics": []}, True),
    ("topics plus story", lambda: {"topics": [T()], "story": {"company": "X"}}, False),
    ("topics not a list", lambda: {"topics": "x"}, False),
    ("mode pov with topics and story", lambda: {"mode": "pov", "topics": [T()], "story": {}}, False),
    ("empty dict", lambda: {}, False),
    ("None", lambda: None, False),
    ("a list", lambda: [T()], False),
    ("a string", lambda: "topics", False),
]


@pytest.mark.parametrize("label,make,expected", IS_GENERAL_TABLE, ids=[r[0] for r in IS_GENERAL_TABLE])
def test_1_is_general_agrees_with_the_kit(label, make, expected):
    is_general = _need("is_general")
    story = make()
    assert is_general(copy.deepcopy(story)) is expected
    assert bool(_kit().is_general(copy.deepcopy(story))) is expected


def test_1_title_needs_only_its_title():
    """Kind table, "Optional parts": subtitle on title is optional."""
    assert GEN.KINDS["title"] == ("title",)
    assert GEN.check_general_story(_story([T(), P(), CL(), E()])) == []


# ---------------------------------------------------------------------------------------------------------------------
# Test 2. Schema limits (ruling 17, R-shape, addendum 7a, correction 10).
LIMITS_BASE = [T(), P(), CMP(), FIG(), CL(), E()]  # indices: title 0, points 1, compare 2, figures 3, close 4, end 5


def _limits(mutate):
    story = _story(LIMITS_BASE, mode="general", title="Deck title")
    mutate(story["topics"])
    return story


def _set(i, key, value):
    def mutate(topics):
        topics[i][key] = value
    return mutate


def _set_side(side, key, value):
    def mutate(topics):
        topics[2][side][key] = value
    return mutate


def _set_figure(key, value):
    def mutate(topics):
        topics[3]["figures"][0][key] = value
    return mutate


LIMIT_FAILS = [
    ("7 points", 1, _set(1, "points", [f"Point {n}" for n in range(7)])),
    ("4 close points", 4, _set(4, "points", ["One", "Two", "Three", "Four"])),
    ("5 figures", 3, _set(3, "figures", [{"label": f"L{n}", "value": str(n)} for n in range(5)])),
    ("91-character content title", 1, _set(1, "title", "x" * 91)),
    ("91-character title-topic title", 0, _set(0, "title", "x" * 91)),
    ("401-character points detail", 1, _set(1, "points", [{"text": "One", "detail": "d" * 401}])),
    ("401-character figure detail", 3, _set_figure("detail", "d" * 401)),
    ("401-character compare-side detail", 2, _set_side("right", "detail", "d" * 401)),
    ("unknown kind", 2, _set(2, "kind", "bogus")),
    ("121-character point", 1, _set(1, "points", ["x" * 121])),
    ("figure value not a string", 3, _set_figure("value", 12)),
    ("link without url", 1, _set(1, "links", [{"label": "Docs"}])),
    ("link without label", 1, _set(1, "links", [{"url": "https://example.com"}])),
    ("close point as an object", 4, _set(4, "points", [{"text": "Go"}])),
    ("points item object without text", 1, _set(1, "points", [{"sub": "No text"}])),
]

LIMIT_PASSES = [
    ("6 points", _set(1, "points", [f"Point {n}" for n in range(6)])),
    ("3 close points", _set(4, "points", ["One", "Two", "Three"])),
    ("4 figures", _set(3, "figures", [{"label": f"L{n}", "value": str(n)} for n in range(4)])),
    ("90-character title", _set(1, "title", "x" * 90)),
    ("400-character points detail", _set(1, "points", [{"text": "One", "detail": "d" * 400}])),
    ("400-character figure detail", _set_figure("detail", "d" * 400)),
    ("400-character compare-side detail", _set_side("right", "detail", "d" * 400)),
    ("120-character point", _set(1, "points", ["x" * 120])),
    ("points item objects mixed with strings",
     _set(1, "points", [{"text": "One", "sub": "Why", "goto": "points-1"}, "Two", {"text": "Three", "detail": "More"}])),
    ("a full link", _set(1, "links", [{"label": "Docs", "url": "https://example.com"}])),
    ("accent on title and content kinds", lambda t: (t[0].update(accent="title"), t[1].update(accent="Points"))),
]


@pytest.mark.parametrize("label,index,mutate", LIMIT_FAILS, ids=[r[0] for r in LIMIT_FAILS])
def test_2_schema_limit_fails_naming_the_topic(label, index, mutate):
    assert _schema_errors(_limits(lambda t: None)) == [], "the base story must pass, or this case proves nothing"
    errors = _schema_errors(_limits(mutate))
    assert errors, f"{label} must fail GENERAL_SCHEMA"
    assert _schema_names(errors, index), [(list(e.absolute_path), e.message[:80]) for e in errors]


@pytest.mark.parametrize("label,mutate", LIMIT_PASSES, ids=[r[0] for r in LIMIT_PASSES])
def test_2_schema_limit_boundary_passes(label, mutate):
    errors = _schema_errors(_limits(mutate))
    assert errors == [], [(list(e.absolute_path), e.message[:80]) for e in errors]


def test_2_t2_sample_and_example_story_pass_the_schema():
    assert _schema_errors(copy.deepcopy(SAMPLE)) == []
    errors = _schema_errors(_example())
    assert errors == [], [(list(e.absolute_path), e.message[:80]) for e in errors]


def test_2_schema_requires_only_topics():
    """Ruling 1: mode, title and every id are optional; topics is required and holds 1 to 40 items."""
    assert _schema_errors({"topics": [P()]}) == []
    assert _schema_errors({"title": "No topics"})
    assert _schema_errors({"topics": []})


def test_2_deck_takes_known_keys_and_person_edit_keys():
    """Ruling 11: deck's known keys are typed and additionalProperties stays open for person edits."""
    deck = {
        "builds": {"level": "medium", "topics": ["points-1"]},
        "whole_say": {"points-1": "The whole slide."},
        "lines": {"points-1-0": "A person's own line."},
        "text": {"x": {"old": "a", "text": "b"}},
        "layout": {"x": {"left": "1px"}},
        "look": {"design_system_id": 3},
        "added": {"a1": {"html": "<p>x</p>"}},
        "deleted": {"d1": {"path": "0/1"}},
        "builds_level": "on",
        "something_new": [1, 2, 3],
    }
    errors = _schema_errors(_story([T(), P(), E()], deck=deck))
    assert errors == [], [(list(e.absolute_path), e.message[:80]) for e in errors]


def test_2_unknown_kind_is_also_a_check_error_naming_the_topic():
    errors = GEN.check_general_story(_story([T(), P(), {"kind": "bogus", "title": "B"}, E()]))
    assert _names(errors, 2), errors


# ---------------------------------------------------------------------------------------------------------------------
# Test 3. Structure (ruling 5, ruling 1's unique ids). Every error names the topic index.
STRUCTURE_FAILS = [
    ("second title", [T(), P(), T("Again"), E()], 2),
    ("title not first", [P(), T(), E()], 1),
    ("second end", [T(), P(), CL(), E(), E()], 4),
    ("second end inside the appendix", [T(), P(), CL(), E(), APP(), P(), E()], 6),
    ("content after end", [T(), P(), CL(), E(), P()], 4),
    ("section after end not eyebrowed Appendix", [T(), P(), CL(), E(), S("More", eyebrow="Part 3"), P()], 4),
    ("section after end with no eyebrow", [T(), P(), CL(), E(), S("Appendix"), P()], 4),
    ("appendix holds a section after its divider", [T(), P(), CL(), E(), APP(), P(), S("More"), P()], 6),
    ("appendix holds a second appendix divider", [T(), P(), CL(), E(), APP(), P(), APP("Again"), P()], 6),
]

STRUCTURE_PASSES = [
    ("close, end, appendix, points", [T(), P(), CL(), E(), APP(), P()]),
    ("appendix eyebrow stripped and case-folded", [T(), P(), CL(), E(), APP(eyebrow="  APPENDIX "), P()]),
    ("appendix of every content kind", [T(), P(), CL(), E(), APP(), P(), CMP(), FIG(), CL()]),
    ("appendix divider alone", [T(), P(), CL(), E(), APP()]),
    ("no ids anywhere", copy.deepcopy(SAMPLE["topics"])),
    ("some ids, some not", [T(id="opening"), P(), P(id="mine"), CL(), E(id="thanks")]),
    ("no title and no end yet", [P(), CL()]),
]


@pytest.mark.parametrize("label,topics,index", STRUCTURE_FAILS, ids=[r[0] for r in STRUCTURE_FAILS])
def test_3_structure_error_names_the_topic(label, topics, index):
    errors = GEN.check_general_story(_story(topics))
    assert errors, f"{label} must fail check_general_story"
    assert _names(errors, index), errors


@pytest.mark.parametrize("label,topics", STRUCTURE_PASSES, ids=[r[0] for r in STRUCTURE_PASSES])
def test_3_structure_passes(label, topics):
    assert GEN.check_general_story(_story(topics)) == []


def test_3_duplicate_ids_fail_naming_a_duplicate():
    errors = GEN.check_general_story(_story([T(id="opening"), P(id="dup"), P(id="dup"), E()]))
    assert errors
    assert _names(errors, 1) or _names(errors, 2), errors


def test_3_example_story_passes_the_check():
    assert GEN.check_general_story(_example()) == []


# ---------------------------------------------------------------------------------------------------------------------
# Test 4. Cross-references: goto (R-agenda), accent (R-accent), goto with detail (R-detail); correction 10's split.
def _agenda(*items):
    return [T(id="opening"), P("Agenda", id="agenda", points=list(items)), CL("Wrap up", id="wrap"), E(id="thanks")]


CROSS_FAILS = [
    ("goto naming no topic", _agenda({"text": "Go", "goto": "nowhere"}, "Plain"), 1),
    ("accent not a suffix of title", [T(), P("Our plan today", accent="the plan"), E()], 1),
    ("accent on a section", [T(), S("Part one", accent="one"), P(), E()], 1),
    ("accent on end", [T(), P(), CL(), E(title="Thank you", accent="you")], 3),
    ("item with goto and detail", _agenda({"text": "Go", "goto": "wrap", "detail": "More about it"}), 1),
    ("close point as an object", [T(), P(), CL(points=[{"text": "Go"}]), E()], 2),
    ("goto naming an end id the normalizer does not add", [P("Agenda", points=[{"text": "Go", "goto": "end-2"}]), CL()], 0),
]

CROSS_PASSES = [
    ("goto naming a topic", _agenda({"text": "Go", "goto": "wrap"}, {"text": "Back", "sub": "Start", "goto": "opening"})),
    ("detail without goto", _agenda({"text": "Go", "detail": "More about it"})),
    ("accent a suffix of title", [T(), P("Our plan today", accent="plan today"), E()]),
    ("accent a suffix after stripping", [T(), P("Our plan today ", accent=" plan today"), E()]),
    ("accent on title and every content kind",
     [T("Deck title", accent="title"), P(accent="Points"), CMP(accent="Compare"), FIG(accent="Figures"),
      CL(accent="Close"), E()]),
    ("points object item", [T(), P(points=[{"text": "A", "sub": "b"}, "plain"]), CL(), E()]),
    # R-agenda: the ids of the normalized story, so a goto may name the title and end topics the normalizer adds.
    ("goto naming the title and end the normalizer adds",
     [P("Agenda", points=[{"text": "Start", "goto": "title-1"}, {"text": "Finish", "goto": "end-1"}]), CL()]),
]


@pytest.mark.parametrize("label,topics,index", CROSS_FAILS, ids=[r[0] for r in CROSS_FAILS])
def test_4_cross_reference_error_names_the_topic(label, topics, index):
    errors = GEN.check_general_story(_story(topics))
    assert errors, f"{label} must fail check_general_story"
    assert _names(errors, index), errors


@pytest.mark.parametrize("label,topics", CROSS_PASSES, ids=[r[0] for r in CROSS_PASSES])
def test_4_cross_reference_passes(label, topics):
    assert GEN.check_general_story(_story(topics)) == []


# ---------------------------------------------------------------------------------------------------------------------
# Test 5. The normalizer (rulings 4 and 5).
def _ids(story):
    return [t.get("id") for t in story["topics"]]


def _kinds(story):
    return [t["kind"] for t in story["topics"]]


REWRITE_STORY = {
    "title": "Plan",
    "topics": [
        T("Plan", id="opening"),
        P("Agenda", id="agenda", points=[{"text": "Wrap up", "goto": "close"}, "Plain"]),
        CL("Wrap up", id="close"),
        E(id="thanks"),
    ],
    "deck": {"builds": {"level": "medium", "topics": ["close", "agenda"]},
             "whole_say": {"close": "We close.", "agenda": "The plan."}},
}

NORMALIZE_STORIES = {
    "sample": copy.deepcopy(SAMPLE),
    "no title or end": {"title": "Quarterly review", "topics": [P("Highlights"), FIG()]},
    "no story title": {"topics": [P("Highlights"), CL()]},
    "trailing appendix": {"title": "Deck", "topics": [T(), P(), CL(), APP(), P()]},
    "rewrite": copy.deepcopy(REWRITE_STORY),
    "example": _example(),
    "valid ids beside missing ones": {"topics": [T(id="opening"), S(id="section-7"), S(), P(id="points-2"), P(),
                                                 CL(), E()]},
}


def test_5_gains_title_and_end_with_the_story_title():
    normalize = _need("normalize_general")
    out = normalize({"title": "Quarterly review", "topics": [P("Highlights"), FIG()]})
    assert out["mode"] == "general"
    assert out["title"] == "Quarterly review"
    assert _kinds(out) == ["title", "points", "figures", "end"]
    assert out["topics"][0]["title"] == "Quarterly review"
    assert not out["topics"][0].get("subtitle"), "the added title topic carries no placeholder subtitle"
    assert _ids(out) == ["title-1", "points-1", "figures-1", "end-1"]


def test_5_title_comes_from_the_title_topic_else_neutral():
    normalize = _need("normalize_general")
    neutral = GEN.NEUTRAL_TITLE["title"]
    out = normalize({"topics": [P("Highlights"), CL()]})
    assert out["title"] == neutral
    assert out["topics"][0]["kind"] == "title" and out["topics"][0]["title"] == neutral
    out = normalize({"topics": [T("From the topic"), P(), E()]})
    assert out["title"] == "From the topic"
    out = normalize({"title": "Story title", "topics": [T("Topic title"), P(), E()]})
    assert out["title"] == "Story title"
    assert out["topics"][0]["title"] == "Topic title"


def test_5_end_lands_before_a_trailing_appendix():
    normalize = _need("normalize_general")
    out = normalize({"title": "Deck", "topics": [T(), P(), CL(), APP(), P()]})
    assert _kinds(out) == ["title", "points", "close", "end", "section", "points"]
    assert out["topics"][4]["eyebrow"] == "Appendix"
    out = normalize({"title": "Deck", "topics": [T(), P(), CL(), APP(eyebrow=" appendix "), P(), CMP()]})
    assert _kinds(out) == ["title", "points", "close", "end", "section", "points", "compare"]


def test_5_end_is_appended_when_another_section_follows_the_appendix_divider():
    normalize = _need("normalize_general")
    out = normalize({"title": "Deck", "topics": [T(), APP(), P(), S("Later"), P()]})
    assert _kinds(out) == ["title", "section", "points", "section", "points", "end"]


def test_5_ids_are_filled_by_the_kit_rule():
    normalize = _need("normalize_general")
    out = normalize(copy.deepcopy(SAMPLE))
    expected = ["title-1", "section-1", "points-1", "compare-1", "figures-1", "close-1", "end-1"]
    assert _ids(out) == expected
    assert _kit().general_topic_ids(SAMPLE["topics"]) == expected


def test_5_valid_ids_survive_unchanged():
    normalize = _need("normalize_general")
    example = _example()
    assert _ids(normalize(example)) == _ids(example)
    out = normalize({"topics": [T(id="opening"), S(id="section-7"), S(), P(id="points-2"), P(), CL(), E()]})
    assert _ids(out) == ["opening", "section-7", "section-1", "points-2", "points-1", "close-1", "end-1"]


def test_5_a_replaced_writer_id_is_rewritten_in_goto_builds_and_whole_say():
    normalize = _need("normalize_general")
    out = normalize(copy.deepcopy(REWRITE_STORY))
    assert _ids(out) == ["opening", "agenda", "close-1", "thanks"]
    assert out["topics"][1]["points"] == [{"text": "Wrap up", "goto": "close-1"}, "Plain"]
    assert out["deck"]["builds"] == {"level": "medium", "topics": ["close-1", "agenda"]}
    assert out["deck"]["whole_say"] == {"close-1": "We close.", "agenda": "The plan."}


def test_5_an_id_of_the_wrong_form_is_rewritten_too():
    normalize = _need("normalize_general")
    story = {"title": "Deck", "topics": [
        T(id="opening"),
        P("Agenda", id="agenda", points=[{"text": "Idea", "goto": "Big Idea"}, {"text": "Intro", "goto": "intro"}]),
        P("The big idea", id="Big Idea"),
        P("Intro", id="intro"),
        E(id="thanks"),
    ], "deck": {"whole_say": {"Big Idea": "Idea.", "intro": "Intro."}}}
    out = normalize(story)
    assert _ids(out) == ["opening", "agenda", "points-1", "points-2", "thanks"]
    assert [p["goto"] for p in out["topics"][1]["points"]] == ["points-1", "points-2"]
    assert out["deck"]["whole_say"] == {"points-1": "Idea.", "points-2": "Intro."}


def test_5_an_id_that_appeared_twice_is_not_rewritten():
    normalize = _need("normalize_general")
    story = {"title": "Deck", "topics": [
        T(id="opening"),
        P("Agenda", id="dup", points=[{"text": "Self", "goto": "dup"}]),
        P("Copy", id="dup"),
        E(id="thanks"),
    ], "deck": {"builds": {"topics": ["dup"]}}}
    out = normalize(story)
    assert _ids(out) == ["opening", "dup", "points-1", "thanks"]
    assert out["topics"][1]["points"][0]["goto"] == "dup"
    assert out["deck"]["builds"]["topics"] == ["dup"]


@pytest.mark.parametrize("name", list(NORMALIZE_STORIES))
def test_5_normalize_is_idempotent_and_never_changes_its_argument(name):
    normalize = _need("normalize_general")
    story = copy.deepcopy(NORMALIZE_STORIES[name])
    before = copy.deepcopy(story)
    once = normalize(story)
    assert story == before, "normalize_general changed its argument"
    snapshot = copy.deepcopy(once)
    assert normalize(once) == snapshot, "a second normalize must be a no-op"
    assert once == snapshot, "normalize_general changed its argument on the second call"


@pytest.mark.parametrize("name", list(NORMALIZE_STORIES))
def test_5_a_normalized_story_passes_the_check_and_the_schema(name):
    normalize = _need("normalize_general")
    out = normalize(copy.deepcopy(NORMALIZE_STORIES[name]))
    assert out["mode"] == "general"
    assert out["topics"][0]["kind"] == "title"
    assert [t["kind"] for t in out["topics"]].count("end") == 1
    assert all(isinstance(t.get("id"), str) and t["id"] for t in out["topics"])
    assert GEN.check_general_story(out) == []
    errors = _schema_errors(out)
    assert errors == [], [(list(e.absolute_path), e.message[:80]) for e in errors]


# ---------------------------------------------------------------------------------------------------------------------
# Test 6. The count after normalization (N6, ruling 1).
def _sections(n):
    return [S(f"Part {k}") for k in range(1, n + 1)]


def test_6_check_counts_the_topics_the_normalizer_adds():
    check = GEN.check_general_story
    assert check(_story(_sections(38))) == []
    assert any("40" in e for e in check(_story(_sections(39))))
    assert check(_story([T()] + _sections(38) + [E()])) == []
    assert any("40" in e for e in check(_story([T()] + _sections(39)))), "40 raw topics, 41 once an end is added"
    assert any("40" in e for e in check(_story(_sections(39) + [E()]))), "40 raw topics, 41 once a title is added"
    assert any("40" in e for e in check(_story(_sections(41))))


def _normalized_sections(n):
    return {"mode": "general", "title": "Deck",
            "topics": ([{"kind": "title", "id": "title-1", "title": "Deck"}]
                       + [{"kind": "section", "id": f"section-{k}", "title": f"Part {k}"} for k in range(1, n + 1)]
                       + [{"kind": "end", "id": "end-1"}])}


def test_6_schema_takes_a_normalized_40_topic_story_and_refuses_41():
    assert len(_normalized_sections(38)["topics"]) == 40
    assert _schema_errors(_normalized_sections(38)) == []
    assert _schema_errors(_normalized_sections(39))


def test_6_normalized_38_sections_pass_the_schema_and_39_do_not():
    normalize = _need("normalize_general")
    assert _schema_errors(normalize(_story(_sections(38)))) == []
    assert _schema_errors(normalize(_story(_sections(39))))


# ---------------------------------------------------------------------------------------------------------------------
# Test 7. Warnings, advice only (R-warnings as C-main-1 rewrites it).
def _warn(topics):
    general_warnings = _need("general_warnings")
    out = general_warnings({"mode": "general", "title": "Deck", "topics": copy.deepcopy(topics)})
    assert isinstance(out, list)
    for line in out:
        assert isinstance(line, str) and line.strip().endswith("."), f"not a plain sentence: {line!r}"
    return out


def _run_line(line, run):
    return str(GEN.PART_MAX_CONTENT) in line or str(run) in line


# Single-rule decks: each breaks exactly one rule, and FIXED holds the same deck with that one defect repaired.
PARTS_DECK = [T(), S()] + [P() for _ in range(8)] + [CL(), E()]                              # 12 topics, 1 section
PARTS_FIXED = [T(), S()] + [P() for _ in range(4)] + [S()] + [P() for _ in range(4)] + [CL(), E()]
RUN_14 = [T(), S(), P(), S()] + [P() for _ in range(10)] + [CMP(), FIG(), P(), CL(), E()]     # run of 14 content
RUN_13 = [T(), S(), P(), S()] + [P() for _ in range(9)] + [CMP(), FIG(), P(), CL(), E()]      # run of exactly 13
RUN_14_FIRST = [T()] + [P() for _ in range(13)] + [CL(), S(), P(), S(), P(), CL(), E()]      # the run opens the deck
CLOSE_DECK = [T(), S()] + [P() for _ in range(4)] + [S()] + [P() for _ in range(4)] + [E()]  # 12, last content points
CLOSE_FIXED = [T(), S()] + [P() for _ in range(4)] + [S()] + [P() for _ in range(3)] + [CL(), E()]
ANDREW_SHAPED = ([T(), P("Agenda"), P(), CMP(), S()] + [P(), P(), CMP(), FIG(), P(), P()] + [S(), P(), FIG()]
                 + [CL(), E(), APP(), P(), P()])
ANDREW_REAL = ([T(), P("Agenda"), P(), CMP(), S()] + [P() for _ in range(11)] + [CMP(), FIG()] + [S(), P()]
               + [CL(), E(), APP(), P(), P()])


def test_7_part_max_content_is_13():
    assert _need("PART_MAX_CONTENT") == 13


def test_7_one_section_in_12_topics_warns_about_parts():
    assert len(PARTS_DECK) == 12
    out = _warn(PARTS_DECK)
    assert len(out) == 1, out
    assert "section" in out[0].lower(), out
    assert _warn(PARTS_FIXED) == [], "a second section clears the parts line"


@pytest.mark.parametrize("deck", [RUN_14, RUN_14_FIRST], ids=["run in the middle", "run right after the title"])
def test_7_a_run_of_14_content_topics_warns_about_the_run(deck):
    _need("PART_MAX_CONTENT")
    out = _warn(deck)
    assert len(out) == 1, out
    assert _run_line(out[0], 14), out


def test_7_a_run_of_exactly_13_gives_no_run_line():
    assert _warn(RUN_13) == []


def test_7_last_content_points_warns_about_the_close():
    assert len(CLOSE_DECK) == 12
    out = _warn(CLOSE_DECK)
    assert len(out) == 1, out
    assert "close" in out[0].lower(), out
    assert _warn(CLOSE_FIXED) == [], "a close as the last content topic clears the close line"


def test_7_the_three_rules_give_three_different_lines():
    lines = [_warn(PARTS_DECK), _warn(RUN_14), _warn(CLOSE_DECK)]
    assert all(len(x) == 1 for x in lines), lines
    assert len({x[0] for x in lines}) == 3, lines


def test_7_andrew_shaped_decks_give_no_warning():
    assert _warn(ANDREW_SHAPED) == []
    run = [t["kind"] for t in ANDREW_REAL[5:18]]
    assert len(run) == 13 and "section" not in run
    assert _warn(ANDREW_REAL) == []


def test_7_small_decks_give_none():
    assert _warn([T(), P(), P(), E()]) == []
    assert _warn([T()] + [P() for _ in range(8)] + [E()]) == [], "10 topics is not past 10"
    out = _warn([T()] + [P() for _ in range(9)] + [E()])
    assert len(out) == 2, "11 topics, no section and no close: the parts line and the close line"


def test_7_the_appendix_part_is_left_out():
    # Up to end: 13 topics and one section, so the appendix divider does not count as the second section.
    out = _warn([T(), S()] + [P() for _ in range(9)] + [CL(), E(), APP(), P(), P()])
    assert len(out) == 1 and "section" in out[0].lower(), out
    # Up to end: 6 topics, so no line, though the whole deck holds 13.
    assert _warn([T(), P(), P(), P(), P(), E(), APP()] + [P() for _ in range(6)]) == []
    # The appendix's own close does not stand in for the last content topic before end.
    out = _warn([T(), S()] + [P() for _ in range(4)] + [S()] + [P() for _ in range(4)] + [E(), APP(), CL()])
    assert len(out) == 1 and "close" in out[0].lower(), out


def test_7_warnings_are_advice_never_check_errors():
    _need("general_warnings")
    for deck in (PARTS_DECK, RUN_14, CLOSE_DECK):
        assert GEN.check_general_story(_story(deck)) == []


# ---------------------------------------------------------------------------------------------------------------------
# Ruling 14 and R-imports.
def test_no_runbook_page_holds_ruling_14s_sentence():
    page = _need("NO_RUNBOOK_PAGE")
    assert isinstance(page, str)
    assert "This deck has no talk track page. Its script is in the presenter view and the speaker notes." in page
    assert "<html" in page.lower() and "</html>" in page.lower()
    assert "Databricks" not in page
    assert "http://" not in page and "https://" not in page, "a self-contained page loads nothing"


def test_htmlit_general_never_imports_htmlit_deck_at_module_level():
    tree = ast.parse((REPO / "src/services/htmlit_general.py").read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.Import):
            names = [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            names = [node.module or ""] + [a.name for a in node.names]
        else:
            continue
        assert not any("htmlit_deck" in n or "vendor" in n for n in names), ast.dump(node)
