"""Frozen markup for stored general decks and today's general prompt (deck-quality plan, Task A1).

Written at chain base ``c3cf2bbc``, before any production change of the deck-quality build. Every later task that
moves a stored general deck's section markup, its typeable paths, today's general writer prompt or today's schema
turns one of these tests red, so a change there is a deliberate decision and never a side effect.

What is pinned:

1. Each of a golden story's own topic sections in ``htmlit_deck.on_deck(story)``, byte for byte:
   ``frozen/<story>/<tid>.html``. The ids come from the story (``general_topic_ids`` of
   ``normalize_general(story)["topics"]``), never from the deck's sections, so a renderer-owned section a later task
   adds (the map) is not a golden.
2. The whole ``<body>...</body>`` of ``on_deck`` for the two stories that carry an agenda: ``frozen/<story>/body.html``.
3. The typeable child-index paths of each of the story's own topics, the same at Medium, On and Off, and equal to
   ``frozen/<story>/paths.json`` (``{tid: sorted paths}``).
4. The SHA-256 of ``build_general_prompt`` for T2's ``PAYLOAD`` (write) and for the revise payload
   ``dict(PAYLOAD, current_story=<example_story.json as loaded>)`` (``PROMPT_GOLDENS``), and the schema the prompt
   dumps: ``frozen/general_schema.json``.
5. T1's three preset goldens, re-asserted through ``test_htmlit_general_contract``'s own helpers.
6. ``stored_no_agenda_story.json`` holds no deny-list word.
7. The only section a deck may add beyond the story's own topics is one renderer-owned map.

Goldens are bytes of the built On deck (never Medium, never ``branded()`` output). Write them once with
``HTMLIT_REGEN_GOLDENS=1`` (the run writes every file and then fails on purpose, so a regeneration can never pass
silently), read and approve them, then run again without the variable. Never regenerate them in a later task; a later
task that needs a new golden adds a new file.
"""
from __future__ import annotations

import hashlib
import json
import re

import pytest

from src.services import htmlit_deck
from src.services import htmlit_general as GEN
from tests.unit import test_htmlit_general_contract as contract
from tests.unit import test_htmlit_topic_kinds as kinds_tests
from tests.unit import test_htmlit_topic_kinds_builds as builds_tests
from tests.unit.test_htmlit_general import PAYLOAD

REPO = kinds_tests.REPO
FIXTURES = kinds_tests.FIXTURES
FROZEN = FIXTURES / "frozen"
REGEN = kinds_tests.REGEN

_section_node = kinds_tests._section_node
_typeable = kinds_tests._typeable

GOLDEN_STORIES = ("example_story", "features_story", "stored_no_agenda_story")
# The two golden stories that carry an agenda (a points topic whose items carry goto), so no map is ever added.
AGENDA_STORIES = ("example_story", "features_story")

# SHA-256 (hex) of build_general_prompt at c3cf2bbc, computed as
#   hashlib.sha256(GEN.build_general_prompt(payload).encode("utf-8")).hexdigest()
# for "write": T2's PAYLOAD (tests/unit/test_htmlit_general.py) as is, and
# for "revise": dict(PAYLOAD, current_story=json.loads(example_story.json)), with changes None (no CHANGES block).
PROMPT_GOLDENS = {
    "write": "e2044dc68b8df3d0180873bd67049f651bac18a42a33a73cc94ff0dab4d8989d",
    "revise": "1070c79cb2a272b46ac1a6bc645aadecd5114da733b12b5596a5441d91f53cb5",
}

DENY_LIST = ("Databricks", "DoorDash", "Novartis", "Lakebase", "Unity Catalog", "NextGen", "BR ", "Integra",
             "EventForge", "Solution Builder", "GMR")

_BODY = re.compile(r"<body\b[^>]*>.*</body>", re.S)


@pytest.fixture(autouse=True)
def _fresh_cache():
    htmlit_deck.clear_build_cache()
    yield
    htmlit_deck.clear_build_cache()


# ---------------------------------------------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------------------------------------------
def _story(name):
    return json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))


def _own_ids(story):
    """The story's own topic ids, in story order, as the kit names them."""
    return list(htmlit_deck.kit()["deck"].general_topic_ids(GEN.normalize_general(story)["topics"]))


def _check_goldens(want):
    """*want* is {path: text}. With REGEN, write every file and fail on purpose. Otherwise a missing file fails by
    name, and every file must equal its text byte for byte."""
    if REGEN:
        for path, text in want.items():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(text.encode("utf-8"))
        pytest.fail("wrote " + ", ".join(str(p.relative_to(REPO)) for p in want)
                    + "; read and approve them, then run again without HTMLIT_REGEN_GOLDENS")
    absent = [str(p.relative_to(REPO)) for p in want if not p.is_file()]
    assert not absent, ("missing golden(s): " + ", ".join(absent) + ". Write them once with HTMLIT_REGEN_GOLDENS=1, "
                        "read and approve them, then run again without the variable")
    differ = [str(p.relative_to(REPO)) for p, text in want.items() if p.read_bytes() != text.encode("utf-8")]
    assert not differ, "differs from its frozen golden: " + ", ".join(differ)


def _body(deck_html):
    m = _BODY.search(deck_html)
    assert m, "the deck has a <body> element"
    assert m.start() > deck_html.index("</head>"), "the first <body tag is the real one, after </head>"
    return m.group(0)


def _paths_json(paths_by_tid):
    return json.dumps(paths_by_tid, indent=1) + "\n"


# ---------------------------------------------------------------------------------------------------------------
# 1. Each of the story's own topic sections in the On deck equals frozen/<story>/<tid>.html
# ---------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("name", GOLDEN_STORIES)
def test_1_each_own_topic_section_equals_its_frozen_golden(name):
    story = _story(name)
    sections = htmlit_deck.topic_sections(htmlit_deck.on_deck(story))
    ids = _own_ids(story)
    absent = [tid for tid in ids if tid not in sections]
    assert not absent, f"{name}: the On deck has no section for the story's own topic(s) {absent}"
    _check_goldens({FROZEN / name / f"{tid}.html": sections[tid] for tid in ids})


# ---------------------------------------------------------------------------------------------------------------
# 2. The whole <body> of the On deck, for the two stories with an agenda
# ---------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("name", AGENDA_STORIES)
def test_2_the_whole_body_of_an_agenda_story_equals_its_frozen_golden(name):
    _check_goldens({FROZEN / name / "body.html": _body(htmlit_deck.on_deck(_story(name)))})


# ---------------------------------------------------------------------------------------------------------------
# 3. Typeable paths per own topic: the same at Medium, On and Off, and equal to frozen/<story>/paths.json
# ---------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("name", GOLDEN_STORIES)
def test_3_typeable_paths_are_the_same_at_every_level_and_equal_the_golden(name):
    story = _story(name)
    keep = (story.get("deck") or {}).get("builds", {}).get("topics")
    decks = {level: builds_tests._build(builds_tests._with_builds(story, level, keep))
             for level in builds_tests.LEVELS}
    for level, deck in decks.items():
        assert builds_tests._body_level(deck) == level
    by_level = {level: builds_tests._sections(deck) for level, deck in decks.items()}
    ids = _own_ids(story)
    typed = {}
    for level in builds_tests.LEVELS:
        absent = [tid for tid in ids if tid not in by_level[level]]
        assert not absent, f"{name}: the {level} deck has no section for {absent}"
        typed[level] = {tid: _typeable(_section_node("<section{}>{}</section>".format(*by_level[level][tid])))
                        for tid in ids}
    # Compare the whole typeable map ({path: ((tag, classes), text)}), as test_7 does, not only the path keys: two
    # siblings swapped at Medium or Off keep the same key set, but put different text at each path.
    for tid in ids:
        assert typed["medium"][tid] == typed["on"][tid] == typed["off"][tid], (
            f"{name}/{tid}: every typeable unit keeps its path, shape and text at every level")
    _check_goldens({FROZEN / name / "paths.json": _paths_json({tid: sorted(typed["on"][tid]) for tid in ids})})


# ---------------------------------------------------------------------------------------------------------------
# 4. Today's general prompt (write and revise) and the schema it dumps
# ---------------------------------------------------------------------------------------------------------------
def test_4_todays_general_prompt_is_frozen():
    revise = dict(PAYLOAD, current_story=_story("example_story"))
    got = {"write": hashlib.sha256(GEN.build_general_prompt(PAYLOAD).encode("utf-8")).hexdigest(),
           "revise": hashlib.sha256(GEN.build_general_prompt(revise).encode("utf-8")).hexdigest()}
    assert got == PROMPT_GOLDENS


def test_4_the_schema_the_prompt_dumps_is_frozen():
    schema = GEN.prompt_schema(visuals=False) if hasattr(GEN, "prompt_schema") else GEN.GENERAL_SCHEMA
    _check_goldens({FROZEN / "general_schema.json": json.dumps(schema, separators=(",", ":"))})


# ---------------------------------------------------------------------------------------------------------------
# 5. T1's three preset goldens, re-asserted through the contract module's own helpers
# ---------------------------------------------------------------------------------------------------------------
def test_5_t1_preset_goldens_still_hold():
    pov = contract._example("pov-package", "pov_story.json")
    demo = contract._example("demo-package", "demo_story.json")
    assert contract._sha(htmlit_deck.render(pov, "deck.html")) == contract.POV_DECK_SHA256
    assert contract._sha(htmlit_deck.render(demo, "deck.html")) == contract.DEMO_DECK_SHA256
    assert contract._sha(htmlit_deck.build_prompt(dict(contract.PAYLOAD))) == contract.WRITER_PROMPT_SHA256


# ---------------------------------------------------------------------------------------------------------------
# 6. The new fixture is never client content
# ---------------------------------------------------------------------------------------------------------------
def test_6_stored_no_agenda_story_holds_no_deny_list_word():
    text = (FIXTURES / "stored_no_agenda_story.json").read_text(encoding="utf-8")
    assert [w for w in DENY_LIST if w in text] == []


# ---------------------------------------------------------------------------------------------------------------
# 7. The only extra section: at most one, and it is the renderer-owned map
# ---------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("name", GOLDEN_STORIES)
def test_7_the_only_section_beyond_the_story_s_own_topics_is_a_renderer_owned_map(name):
    story = _story(name)
    sections = htmlit_deck.topic_sections(htmlit_deck.on_deck(story))
    extra = [sid for sid in sections if sid not in set(_own_ids(story))]
    assert len(extra) <= 1, f"{name}: more than one section beyond the story's own topics: {extra}"
    for sid in extra:
        opening = sections[sid][:sections[sid].index(">") + 1]
        assert re.search(r"\sdata-renderer-owned(?=[\s>=])", opening), f"{name}: {sid} is not renderer-owned"
        assert 'data-topic-kind="map"' in opening, f"{name}: {sid} is not a map"
    if name in AGENDA_STORIES:
        assert extra == [], f"{name} carries an agenda, so no map is added"
