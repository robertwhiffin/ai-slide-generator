"""General Medium: every diagram topic builds piece by piece (deck-quality plan, Task A6; DECISIONS.md item 10).

On a general deck, Medium (the default level) builds every topic that passes the diagram test and has steps in the On
deck, with every declared step: no step merge, no topic cap. ``points``, ``figures``, title, section and end topics
show whole. ``deck.builds.topics`` no longer chooses topics on a general deck; ``with_builds`` writes the effective
list back, and an entry naming an unknown id still gets the ``unknown`` note. On and Off keep their meaning. The
preset path (``builds_choice``, ``_builds_merged``, ``BUILDS_MAX_TOPICS``, ``BUILDS_MAX_STEPS``) is untouched.

The rules live in the ``builds_level`` kit patch's block (``scripts/html_it_kit_patches/builds_level.py``):
``GENERAL_BUILDS_NEVER_KINDS``, ``general_builds_choice(value, ids, built, kinds, *, diagrams)`` and
``general_levels(story, on, diagrams)``. ``general_diagram_ids(story)`` is A3's diagram test (``topic_kinds.py``).

Every kit name Task A6 adds is looked up inside its test (``_need``), so a missing name fails that test alone.
Decks are read through ``htmlit_deck`` (``on_deck``, ``render``, ``topic_sections``, ``with_builds``), never by a
hand-picked topic: each test compares every topic of the deck.

SABOTAGE (for the supervisor and reviewer):
  - call ``_builds_merged`` for a general Medium pick             -> tests 1, 2 and 3 RED (the five-step row keeps 2).
  - cap the general Medium picks at ``BUILDS_MAX_TOPICS``          -> tests 1, 3 and 6 RED.
  - let a ``points`` topic build at Medium                         -> tests 1 and 2 RED.
  - read ``deck.builds.topics`` as the general choice              -> test 4 RED (and test 6's named case).
  - leave ``"map"`` out of the effective ``GENERAL_BUILDS_NEVER_KINDS`` (TK's copy shadows BL's) -> test 1 RED.
  - keep ``_BUILDS_DOES`` one dict for both deck families           -> test 7 RED.
"""
from __future__ import annotations

import copy
import html
import inspect
import json
import re

import pytest

from src.services import htmlit_deck
from src.services import htmlit_general as GEN
from src.services.graph import story_writer as sw
from tests.unit import test_htmlit_general_contract as contract
from tests.unit import test_htmlit_topic_kinds as kinds_tests
from tests.unit import test_htmlit_topic_kinds_builds as builds_tests

FIXTURES = kinds_tests.FIXTURES
FROZEN = FIXTURES / "frozen"
LEVELS = ("medium", "on", "off")
CONTENT_KINDS = ("points", "compare", "figures", "close")
BRAND_KINDS = ("title", "section", "end")

_BODY_LEVEL = re.compile(r'<body\b[^>]*\sdata-builds-level="([^"]*)"')
_STEP_TAG = re.compile(r'<[a-zA-Z][^>]*\sdata-b="\d+"[^>]*>')

#: A1's frozen typeable paths for the stored no-agenda story (``tests/unit/test_htmlit_frozen_markup.py`` test 3).
NO_AGENDA_PATHS = FROZEN / "stored_no_agenda_story" / "paths.json"


@pytest.fixture(autouse=True)
def _fresh_cache():
    htmlit_deck.clear_build_cache()
    yield
    htmlit_deck.clear_build_cache()


# =====================================================================================================================
# Helpers
# =====================================================================================================================
def _kit():
    return htmlit_deck.kit()["deck"]


def _need(name):
    """A name Task A6 adds to the kit module; a missing one fails this test by name."""
    mod = _kit()
    if not hasattr(mod, name):
        pytest.fail(f"the vendored builder has no {name!r}: Task A6's part of "
                    "scripts/html_it_kit_patches/builds_level.py is not applied")
    return getattr(mod, name)


def _fixture(name):
    """A golden fixture story, normalized (visual_story.json's kind-less topics become points topics, R-kind)."""
    return GEN.normalize_general(json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8")))


def _at(story, level):
    """A copy of *story* whose own ``deck.builds`` asks for *level* (``topics`` kept when it had one)."""
    out = copy.deepcopy(story)
    deck = out.setdefault("deck", {})
    builds = dict(deck.get("builds") or {})
    builds["level"] = level
    deck["builds"] = builds
    return out


def _named(story, level, topics):
    out = _at(story, level)
    out["deck"]["builds"]["topics"] = list(topics)
    return out


def _served(story):
    """Each section of the deck as served (``render(story, "deck.html")``), by id, in deck order."""
    deck = htmlit_deck.render(story, "deck.html")
    return deck, htmlit_deck.topic_sections(deck)


def _opening(section_html):
    return section_html[:section_html.index(">") + 1]


def _attr(tag, name):
    m = re.search(r'\s' + re.escape(name) + r'="([^"]*)"', tag)
    return html.unescape(m.group(1)) if m else None


def _builds(section_html):
    """Every element of the section that carries ``data-b``, in document order, as
    (data-b, data-build-id, data-say, data-caption)."""
    return [(int(_attr(t, "data-b")), _attr(t, "data-build-id"), _attr(t, "data-say"), _attr(t, "data-caption"))
            for t in _STEP_TAG.findall(section_html)]


def _body_level(deck_html):
    found = _BODY_LEVEL.findall(deck_html)
    assert len(found) == 1, f"<body> carries data-builds-level exactly once, found {found!r}"
    return found[0]


def _kind(section_html):
    return _attr(_opening(section_html), "data-topic-kind")


def _assert_medium_rule(story, diagrams):
    """The Medium deck of *story* against its On deck, over EVERY section: a diagram topic keeps all its On builds
    (same data-b values, ids and scripts, in order) and its On settled say; every other section has no data-b, and a
    whole content topic reads its whole-slide script."""
    on = htmlit_deck.topic_sections(htmlit_deck.on_deck(story))
    deck, medium = _served(_at(story, "medium"))
    assert _body_level(deck) == "medium"
    assert list(medium) == list(on), "the same sections in the same order at Medium and On"
    for tid, sec in on.items():
        if tid in diagrams:
            assert _builds(sec), f"fixture drift: diagram topic {tid} has no builds in the On deck"
            assert _builds(medium[tid]) == _builds(sec), (
                f"{tid}: a diagram topic keeps every On build at Medium (no merge), got {_builds(medium[tid])!r}")
            assert _attr(_opening(medium[tid]), "data-settled-say") == _attr(_opening(sec), "data-settled-say"), (
                f"{tid}: a built topic keeps its On settled say (never the whole-slide script)")
        else:
            assert not _builds(medium[tid]), f"{tid} ({_kind(sec)}) is whole at Medium, found {_builds(medium[tid])!r}"
            opening = _opening(medium[tid])
            if _kind(sec) in CONTENT_KINDS and _builds(sec):
                whole = _attr(opening, "data-whole-say")
                assert whole and _attr(opening, "data-settled-say") == whole, (
                    f"{tid}: a whole content topic reads its whole-slide script at Medium")
    return on, medium


# =====================================================================================================================
# 1. visual_story.json at Medium: every diagram topic keeps every build; every other topic is whole
# =====================================================================================================================
def test_1_visual_story_at_medium_builds_every_diagram_topic_with_every_step_and_nothing_else():
    story = _fixture("visual_story")
    diagrams = _kit().general_diagram_ids(story)
    assert diagrams == {"borrow-path", "foundation", "first-weeks", "opening-day", "lending", "shift-size",
                        "next-step"}, "fixture drift: the diagram test's ids for visual_story.json"
    on, medium = _assert_medium_rule(story, diagrams)
    # Not vacuous: a points topic with builds at On is whole at Medium, and the deck has more than two diagram
    # topics with more than two builds each.
    assert _kind(on["house-rules"]) == "points" and len(_builds(on["house-rules"])) == 3
    assert len([t for t in diagrams if len({b for b, *_ in _builds(on[t])}) > 2]) >= 3
    assert {t for t, sec in medium.items() if _builds(sec)} == set(diagrams)


def test_1_general_builds_choice_picks_every_built_diagram_id_in_deck_order_and_never_a_never_kind():
    choose = _need("general_builds_choice")
    assert _need("GENERAL_BUILDS_NEVER_KINDS") == ("title", "section", "end", "map"), (
        "the kit's effective GENERAL_BUILDS_NEVER_KINDS (topic_kinds.py's own copy must not shadow it)")
    assert "diagrams" in inspect.signature(choose).parameters
    assert inspect.signature(choose).parameters["diagrams"].kind is inspect.Parameter.KEYWORD_ONLY
    story = _fixture("visual_story")
    on_html = htmlit_deck.on_deck(story)
    sections = htmlit_deck.topic_sections(on_html)
    ids = list(sections)
    built = {t for t, sec in sections.items() if _builds(sec)}
    kinds, _ = _kit().general_kinds_and_agenda(on_html)
    diagrams = _kit().general_diagram_ids(story)
    want = [t for t in ids if t in diagrams]
    assert len(want) == 7
    for value in (None, {"level": "medium"}, {"level": "medium", "topics": []}):
        assert choose(copy.deepcopy(value), ids, set(built), dict(kinds), diagrams=diagrams) == ("medium", want, [])
    # A diagram id with no builds in the On deck is not a pick.
    assert choose({"level": "medium"}, ids, built - {"lending"}, dict(kinds), diagrams=diagrams)[1] == [
        t for t in want if t != "lending"]
    # A never kind is never a pick, even when it reaches the diagram set and the built set.
    got = choose({"level": "medium"}, ids, built | {"opening", "choices", "thanks"}, dict(kinds),
                 diagrams=frozenset(diagrams) | {"opening", "choices", "thanks"})
    assert got == ("medium", want, [])
    # A map topic (kind "map") never builds either.
    got = choose({"level": "medium"}, ids, set(built), dict(kinds, **{"lending": "map"}), diagrams=diagrams)
    assert got[1] == [t for t in want if t != "lending"]


# =====================================================================================================================
# 2. stored_no_agenda_story.json at Medium: compare and close build with every step; points and figures are whole;
#    every typeable path equals A1's paths.json
# =====================================================================================================================
def test_2_a_stored_deck_builds_its_compare_and_close_at_medium_and_keeps_every_typeable_path():
    story = _fixture("stored_no_agenda_story")
    diagrams = _kit().general_diagram_ids(story)
    assert diagrams == {"choices", "next-step"}
    on, medium = _assert_medium_rule(story, diagrams)
    assert [_kind(on[t]) for t in ("goals", "sizing", "risks")] == ["points", "figures", "points"]
    for tid in ("choices", "next-step"):
        assert [b for b, *_ in _builds(medium[tid])] == [0, 1, 2], f"{tid}: all three steps build at Medium"
    for tid in ("goals", "sizing", "risks"):
        assert _builds(on[tid]) and not _builds(medium[tid]), f"{tid} has builds at On and is whole at Medium"
    golden = json.loads(NO_AGENDA_PATHS.read_text(encoding="utf-8"))
    assert set(golden) <= set(medium)
    for tid, paths in golden.items():
        typed = kinds_tests._typeable(kinds_tests._section_node(medium[tid]))
        assert sorted(typed) == paths, f"{tid}: the Medium deck keeps every typeable path of A1's golden"
        assert typed == kinds_tests._typeable(kinds_tests._section_node(on[tid])), (
            f"{tid}: same path, shape and text at Medium and On")


# =====================================================================================================================
# 3. Eight diagram topics all build at Medium (no cap of two); a five-step topic keeps five (no merge to two)
# =====================================================================================================================
def _node(value):
    return {"part": "node", "value": value}


EIGHT = {
    "mode": "general",
    "title": "Run the tool library",
    "topics": [
        {"kind": "title", "id": "opening", "title": "Run the tool library"},
        {"id": "borrow", "title": "How a loan works",
         "visual": {"hero": {"part": "row", "parts": [_node("Reserve"), _node("Collect"), _node("Use"),
                                                      _node("Return"), _node("Check")]}}},
        {"kind": "compare", "id": "storage", "title": "Two ways to store tools",
         "left": {"label": "Today", "points": ["Each home keeps its own"]}, "change": "One shared shed",
         "right": {"label": "Next", "points": ["Members share one shed"]}},
        {"kind": "points", "id": "rules", "title": "House rules",
         "points": ["Return on time", "Clean before return", "Report damage"]},
        {"id": "layers", "title": "What the library rests on",
         "visual": {"hero": {"part": "stack", "parts": [_node("Volunteers"), _node("Tools"), _node("Members")]}}},
        {"kind": "compare", "id": "hours", "title": "Opening hours",
         "left": {"label": "Weekdays", "points": ["Evenings only"]}, "change": "Add a morning",
         "right": {"label": "Weekends", "points": ["Morning and afternoon"]}},
        {"kind": "figures", "id": "counts", "title": "What we start with",
         "figures": [{"label": "Tools", "value": "40"}, {"label": "Members", "value": "25"}]},
        {"id": "walk", "title": "Walk the shelves",
         "visual": {"hero": {"part": "row", "parts": [_node("Hand tools"), _node("Power tools"),
                                                      _node("Garden tools")]}}},
        {"id": "pickup", "title": "Pick up in three steps",
         "visual": {"hero": {"part": "row", "parts": [_node("Book"), _node("Collect"), _node("Sign")]}}},
        {"kind": "compare", "id": "fees", "title": "Two ways to pay",
         "left": {"label": "Per loan", "points": ["Pay each time"]}, "change": "One yearly fee",
         "right": {"label": "Yearly", "points": ["One fee a year"]}},
        {"kind": "close", "id": "agree", "title": "Agree the next step",
         "points": ["Pick a shed", "Name a lead", "Set a date"]},
        {"kind": "end", "id": "thanks"},
    ],
}
EIGHT_DIAGRAMS = ("borrow", "storage", "layers", "hours", "walk", "pickup", "fees", "agree")


def test_3_eight_diagram_topics_all_build_at_medium_and_a_five_step_topic_keeps_five():
    story = GEN.normalize_general(copy.deepcopy(EIGHT))
    assert htmlit_deck.check_story(story).errors == [], "the eight-diagram fixture is a valid general story"
    diagrams = _kit().general_diagram_ids(story)
    assert diagrams == set(EIGHT_DIAGRAMS) and len(diagrams) == 8, (
        "fixture drift: eight topics pass the diagram test")
    on, medium = _assert_medium_rule(story, diagrams)
    built_at_medium = [t for t, sec in medium.items() if _builds(sec)]
    assert built_at_medium == [t for t in on if t in diagrams] and len(built_at_medium) == 8, (
        "no cap: all eight diagram topics build at Medium")
    assert [b for b, *_ in _builds(on["borrow"])] == [0, 1, 2, 3, 4], "fixture: the row declares five steps"
    assert [b for b, *_ in _builds(medium["borrow"])] == [0, 1, 2, 3, 4], "no merge: five steps stay five"
    for tid in ("rules", "counts"):
        assert _builds(on[tid]) and not _builds(medium[tid]), f"{tid} is whole at Medium"
    # with_builds writes all eight back, in deck order, and says nothing.
    out, lines = htmlit_deck.with_builds(copy.deepcopy(story))
    assert out["deck"]["builds"] == {"level": "medium", "topics": built_at_medium}
    assert lines == []


# =====================================================================================================================
# 4. deck.builds.topics never chooses on a general deck; an unknown id gets the unknown note line
# =====================================================================================================================
UNKNOWN = 'Builds: left out "nope", which is not a slide in this deck.'
UNKNOWN_5 = "Builds: left out 5, which is not a slide in this deck."
BAD_LEVEL = "Builds: the level was not medium, on or off, so the deck builds as Medium."


def test_4_naming_a_non_diagram_topic_never_makes_it_build_and_naming_an_unknown_id_says_so():
    story = _fixture("stored_no_agenda_story")
    diagrams = _kit().general_diagram_ids(story)
    named = _named(story, "medium", ["opening", "goals", "sizing", "nope", 5, "risks"])
    _, sections = _served(named)
    assert [t for t, sec in sections.items() if _builds(sec)] == ["choices", "next-step"], (
        "the named points and figures topics stay whole, and the diagram topics still build")
    _assert_medium_rule(named, diagrams)
    out, lines = htmlit_deck.with_builds(copy.deepcopy(named))
    assert out["deck"]["builds"] == {"level": "medium", "topics": ["choices", "next-step"]}
    assert lines == [UNKNOWN, UNKNOWN_5], "only the unknown entries get a line: no never, no-builds or fallback"
    # Naming only a non-diagram topic: the same deck and the same list, and no line.
    alone = _named(story, "medium", ["sizing"])
    assert [t for t, sec in _served(alone)[1].items() if _builds(sec)] == ["choices", "next-step"]
    assert htmlit_deck.with_builds(copy.deepcopy(alone)) == (
        dict(copy.deepcopy(alone), deck={"builds": {"level": "medium", "topics": ["choices", "next-step"]}}), [])
    # Naming only one of the two diagram topics still builds both.
    one = _named(story, "medium", ["next-step"])
    assert [t for t, sec in _served(one)[1].items() if _builds(sec)] == ["choices", "next-step"]
    # A bad level is still noted.
    bad = copy.deepcopy(story)
    bad["deck"] = {"builds": {"level": "loud"}}
    out, lines = htmlit_deck.with_builds(bad)
    assert out["deck"]["builds"] == {"level": "medium", "topics": ["choices", "next-step"]}
    assert lines == [BAD_LEVEL]


def test_4_general_builds_choice_notes_only_level_and_unknown():
    choose = _need("general_builds_choice")
    story = _fixture("stored_no_agenda_story")
    on_html = htmlit_deck.on_deck(story)
    sections = htmlit_deck.topic_sections(on_html)
    ids = list(sections)
    built = {t for t, sec in sections.items() if _builds(sec)}
    kinds, _ = _kit().general_kinds_and_agenda(on_html)
    diagrams = _kit().general_diagram_ids(story)
    value = {"level": "medium", "topics": ["opening", "goals", "sizing", "nope", 5, "risks", "thanks", "goals"]}
    assert choose(copy.deepcopy(value), ids, set(built), dict(kinds), diagrams=diagrams) == (
        "medium", ["choices", "next-step"], [("unknown", "nope"), ("unknown", 5)])
    assert choose({"level": "loud", "topics": ["nope"]}, ids, set(built), dict(kinds), diagrams=diagrams) == (
        "medium", ["choices", "next-step"], [("level",), ("unknown", "nope")])
    for level in ("on", "off"):
        got = choose({"level": level, "topics": ["opening", "nope"]}, ids, set(built), dict(kinds), diagrams=diagrams)
        assert got == (level, ["choices", "next-step"], []), "notes are Medium only; the list is always Medium's"


# =====================================================================================================================
# 5. On keeps every build; Off strips every data-b and each topic reads its whole-slide script
# =====================================================================================================================
@pytest.mark.parametrize("name", ["visual_story", "stored_no_agenda_story"])
def test_5_on_keeps_every_build_and_off_strips_every_build_and_reads_the_whole_slide_script(name):
    story = _fixture(name)
    on_deck = htmlit_deck.topic_sections(htmlit_deck.on_deck(story))
    deck, on = _served(_at(story, "on"))
    assert _body_level(deck) == "on"
    for tid, sec in on_deck.items():
        assert _builds(on[tid]) == _builds(sec), f"{tid}: On keeps every build"
        if _kind(sec) in CONTENT_KINDS:
            values = [b for b, *_ in _builds(sec)]
            assert values and sorted(set(values)) == list(range(max(values) + 1)), f"{tid}: builds 0..n at On"
        else:
            assert not _builds(sec), f"{tid}: a {_kind(sec)} topic never has builds"
    deck, off = _served(_at(story, "off"))
    assert _body_level(deck) == "off"
    assert not _STEP_TAG.search(deck), "Off strips every data-b"
    for tid, sec in off.items():
        if _kind(sec) in CONTENT_KINDS:
            opening = _opening(sec)
            whole = _attr(opening, "data-whole-say")
            assert whole and _attr(opening, "data-settled-say") == whole, f"{tid} reads its whole-slide script at Off"
            assert htmlit_deck._topic_notes(sec[len(opening):], tid, opening, {}).startswith(whole)


# =====================================================================================================================
# 6. with_builds writes deck.builds.topics equal to the Medium list, and the Medium deck builds exactly that list
# =====================================================================================================================
@pytest.mark.parametrize("name, want", [
    ("visual_story", ["borrow-path", "foundation", "first-weeks", "opening-day", "lending", "shift-size",
                      "next-step"]),
    ("stored_no_agenda_story", ["choices", "next-step"]),
    ("features_story", ["options", "paths", "first-step"]),
    ("example_story", ["options", "first-step"]),
])
def test_6_with_builds_writes_the_medium_list_and_the_medium_deck_builds_exactly_it(name, want):
    story = _fixture(name)
    out, lines = htmlit_deck.with_builds(copy.deepcopy(story))
    assert out["deck"]["builds"] == {"level": "medium", "topics": want}
    assert lines == []
    assert {k: v for k, v in out.items() if k != "deck"} == {k: v for k, v in story.items() if k != "deck"}
    for given in (story, out):
        deck, sections = _served(given)
        assert _body_level(deck) == "medium"
        assert [t for t, sec in sections.items() if _builds(sec)] == want, (
            "the Medium deck and with_builds agree on the topics that build")
    # The kit's own build (no Tellr in between) builds the same list.
    kit_deck = _kit().build(copy.deepcopy(story), htmlit_deck.PRESENTER_NAME)
    assert [t for t, sec in htmlit_deck.topic_sections(kit_deck).items() if _builds(sec)] == want
    # The list is Medium's at every level, and a named list never changes it.
    for level in ("on", "off"):
        assert htmlit_deck.with_builds(_at(story, level))[0]["deck"]["builds"] == {"level": level, "topics": want}
    first_content = next(t["id"] for t in story["topics"] if t["kind"] in CONTENT_KINDS and t["id"] not in want)
    assert htmlit_deck.with_builds(_named(story, "medium", [first_content]))[0]["deck"]["builds"] == {
        "level": "medium", "topics": want}


# =====================================================================================================================
# 7. The reply text: the Builds select line says what Medium does for this deck's family
# =====================================================================================================================
GENERAL_MEDIUM = "builds each diagram slide piece by piece"
PRESET_MEDIUM = "builds the one or two slides that matter"


def _select_line(monkeypatch, saved_story, asked):
    monkeypatch.setattr(htmlit_deck, "load", lambda session_id: {"story": copy.deepcopy(saved_story)})
    return sw._builds_select_line("s-1", asked, None)


@pytest.mark.parametrize("person, asked, preset_does, general_does", [
    ("medium", "on", PRESET_MEDIUM, GENERAL_MEDIUM),
    ("on", "off", "builds every slide", "builds every slide"),
    ("off", "on", "shows every slide whole", "shows every slide whole"),
])
def test_7_the_builds_select_line_says_what_the_level_does_for_a_general_or_a_preset_deck(
        monkeypatch, person, asked, preset_does, general_does):
    label = {"medium": "Medium", "on": "On", "off": "Off"}[person]
    general = htmlit_deck.with_builds_level(_fixture("stored_no_agenda_story"), person)
    preset = htmlit_deck.with_builds_level(contract._example("pov-package", "pov_story.json"), person)
    assert GEN.is_general(general) and not GEN.is_general(preset)
    assert _select_line(monkeypatch, general, asked) == sw.BUILDS_SELECT_LINE.format(label=label, does=general_does)
    assert _select_line(monkeypatch, preset, asked) == sw.BUILDS_SELECT_LINE.format(label=label, does=preset_does)
    assert sw.BUILDS_SELECT_LINE == (
        "Builds: the Builds select in the deck bar is set to {label}, so the deck still {does}. "
        "To change it, pick another level in that select.")


# =====================================================================================================================
# 8. Preset untouched
# =====================================================================================================================
def test_8_the_preset_builds_choice_constants_and_goldens_are_unchanged():
    assert inspect.getsource(_kit().builds_choice).rstrip() == builds_tests._frozen_builds_choice()
    assert _kit().BUILDS_MAX_TOPICS == 2 and _kit().BUILDS_MAX_STEPS == 2
    assert contract._sha(htmlit_deck.render(contract._example("pov-package", "pov_story.json"), "deck.html")) == (
        contract.POV_DECK_SHA256)
    assert contract._sha(htmlit_deck.render(contract._example("demo-package", "demo_story.json"), "deck.html")) == (
        contract.DEMO_DECK_SHA256)
    assert contract._sha(htmlit_deck.build_prompt(dict(contract.PAYLOAD))) == contract.WRITER_PROMPT_SHA256
    # The preset's with_builds still reads builds_choice, merge and cap included.
    pov = contract._example("pov-package", "pov_story.json")
    on = htmlit_deck.topic_sections(htmlit_deck.on_deck(pov))
    built = {t for t, sec in on.items() if _builds(sec)}
    want = _kit().builds_choice(copy.deepcopy((pov.get("deck") or {}).get("builds")), list(on), built)
    out, _ = htmlit_deck.with_builds(copy.deepcopy(pov))
    assert out["deck"]["builds"] == {"level": want[0], "topics": list(want[1])}
