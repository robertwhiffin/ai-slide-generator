# ruff: noqa: F811 — the writer_env fixtures are imported, then requested by name.
"""The opening map (deck-quality plan, Task A7; DECISIONS.md item 9, rulings R-map and R-positions).

A general deck with five or more content topics (``points``, ``compare``, ``figures``, ``close``, counted on the
normalized story) and no agenda (no ``points`` item with ``goto``) opens with a renderer-owned map right after the
title: a goal card, a path card with a jump to each part, and a decide card, in SHELL's intro markup. The map is a
deck topic (``topics()``, ``topic_count()``, ``export_documents()``, the rail and ``architect_view`` all count it), but
not a story topic, so ``story_writer.story_payload`` maps the architect's deck positions to story positions on a deep
copy of the turn's ``htmlit_changes``; ``change_lines`` still reads the state's own deck positions.

Every deck is read through ``htmlit_deck`` (``on_deck``, ``render``, ``topic_sections``) and parsed with lxml, never
matched by substring. Stories are normalized first, as the writer saves them (``visual_story.json`` has kind-less
topics).

SABOTAGE (for the supervisor and reviewer):
  - add the map when an agenda exists                                   -> test 1 (agenda cases) RED, and A1 test 2.
  - count raw kinds instead of the normalized story                      -> test 1 (visual_story) RED.
  - skip the position shift in story_payload                             -> test 5 RED.
  - map the positions in place on the state's object (no deep copy)      -> test 5 RED (identity and value checks).
  - pass the mapped story positions to change_lines                      -> test 5 (writer path) RED.
  - give the map data-b                                                  -> test 3 RED.
  - number a path button by story position instead of deck position     -> test 2 RED.
  - leave the decide card on SHELL's var(--navy) / #fff                  -> test 4 RED.
"""
from __future__ import annotations

import copy
import json
import re

import lxml.html
import pytest

from src.services import htmlit_deck
from src.services import htmlit_general as GEN
from src.services.graph import story_writer as sw
from src.services.graph.state import scoped, scoped_vals
from tests.unit import test_htmlit_topic_kinds as kinds_tests
from tests.unit.conftest_graph import graph_env  # noqa: F401  (a fixture writer_env requests)
from tests.unit.test_htmlit_story_writer import (  # noqa: F401  (fixtures)
    POV,
    _no_turn_state_leaks,
    writer_env,
)

FIXTURES = kinds_tests.FIXTURES
SHELL = kinds_tests.REPO / "src/vendor/html_it/examples/demo-package/DEMO_DECK.html"
CONTENT_KINDS = ("points", "compare", "figures", "close")
LEVELS = ("medium", "on", "off")
DENY_LIST = ("Databricks", "DoorDash", "Novartis", "Lakebase", "Unity Catalog", "NextGen", "BR ", "Integra",
             "EventForge", "Solution Builder", "GMR")


@pytest.fixture(autouse=True)
def _fresh_cache():
    htmlit_deck.clear_build_cache()
    yield
    htmlit_deck.clear_build_cache()


# =====================================================================================================================
# Stories
# =====================================================================================================================
def _fixture(name):
    return GEN.normalize_general(json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8")))


def _raw(name):
    return json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))


def _pts(tid, title, items=("First idea", "Second idea")):
    return {"kind": "points", "id": tid, "title": title, "points": list(items)}


def _sec(tid, title):
    return {"kind": "section", "id": tid, "title": title}


def _story(topics, title="A plan for the town garden"):
    return GEN.normalize_general({"mode": "general", "title": title, "topics": topics})


def _four_content():
    """stored_no_agenda_story.json with one content topic fewer: four content topics, no agenda."""
    raw = _raw("stored_no_agenda_story")
    raw["topics"] = [t for t in raw["topics"] if t.get("id") != "risks"]
    return GEN.normalize_general(raw)


def _with_agenda():
    """stored_no_agenda_story.json with a goto agenda after the title: six content topics, so only the agenda stops
    the map."""
    raw = _raw("stored_no_agenda_story")
    agenda = {"kind": "points", "id": "agenda", "title": "Our plan for the hour",
              "points": [{"text": "Goals", "goto": "goals"}, {"text": "Next step", "goto": "next-step"}]}
    raw["topics"].insert(1, agenda)
    return GEN.normalize_general(raw)


def _sections_story():
    """Sections before the end (two) and one after it (an appendix): the path is the two sections only."""
    return _story([
        {"kind": "title", "id": "opening", "title": "A plan for the town garden", "subtitle": "Plant, water, share"},
        _sec("planting", "Planting starts in spring"),
        _pts("beds", "The beds we open"),
        _pts("seeds", "The seeds we buy"),
        _sec("care", "Care through the summer"),
        _pts("water", "How we water"),
        _pts("weeds", "How we weed"),
        {"kind": "close", "id": "first-step", "title": "Agree the first step", "points": ["Buy seeds", "Pick a day"]},
        {"kind": "end", "id": "thanks", "title": "Thank you"},
        _sec("appendix", "More detail"),
        _pts("reading", "Further reading"),
    ])


def _seven_plain():
    """Seven content topics, no section, no close, no title subtitle; the story title differs from the title topic's,
    so the goal card shows which one it read."""
    return _story([{"kind": "title", "id": "opening", "title": "Garden season"}]
                  + [_pts(f"part-{n}", f"Garden part number {n}") for n in range(1, 8)]
                  + [{"kind": "end", "id": "thanks", "title": "Thank you"}],
                  title="The garden season, start to finish")


def _two_closes():
    return _story([
        {"kind": "title", "id": "opening", "title": "A plan for the town garden"},
        _pts("beds", "The beds we open"),
        {"kind": "close", "id": "early-close", "title": "An early wrap", "points": ["Not this one"]},
        _pts("water", "How we water"),
        _pts("weeds", "How we weed"),
        {"kind": "close", "id": "last-close", "title": "Agree the plan", "points": ["Order seeds", "Name a lead"]},
        {"kind": "end", "id": "thanks", "title": "Thank you"},
    ])


def _clash(*taken):
    """Five content topics, with points topics whose ids are *taken* (for example ``map``)."""
    own = [_pts(tid, f"A topic named {tid}") for tid in taken]
    rest = [_pts(f"extra-{n}", f"Extra topic {n}") for n in range(1, 6 - len(own) + 1)]
    return _story([{"kind": "title", "id": "opening", "title": "A plan for the town garden"}] + own + rest
                  + [{"kind": "end", "id": "thanks", "title": "Thank you"}])


# =====================================================================================================================
# Helpers
# =====================================================================================================================
def _at(story, level):
    out = copy.deepcopy(story)
    deck = out.setdefault("deck", {})
    deck["builds"] = dict(deck.get("builds") or {}, level=level)
    deck.pop("builds_level", None)
    return out


def _deck(story, level="on"):
    return htmlit_deck.on_deck(story) if level == "on" else htmlit_deck.render(_at(story, level), "deck.html")


def _ids(deck_html):
    return list(htmlit_deck.topic_sections(deck_html))


def _node(section_html):
    node = lxml.html.fragment_fromstring(section_html)
    assert node.tag == "section"
    return node


def _cls(name):
    return f"contains(concat(' ', normalize-space(@class), ' '), ' {name} ')"


def _all(node, *classes, tag="*"):
    return node.xpath(f".//{tag}[" + " and ".join(_cls(c) for c in classes) + "]")


def _one(node, *classes, tag="*"):
    found = _all(node, *classes, tag=tag)
    assert len(found) == 1, f"expected one {tag}.{'.'.join(classes)}, found {len(found)}"
    return found[0]


def _text(el):
    return " ".join(el.text_content().split())


def _maps(deck_html):
    """(id, section node) for each section whose data-topic-kind is map, in deck order."""
    out = []
    for sid, sec in htmlit_deck.topic_sections(deck_html).items():
        node = _node(sec)
        if node.get("data-topic-kind") == "map":
            out.append((sid, node))
    return out


def _the_map(deck_html):
    maps = _maps(deck_html)
    assert len(maps) == 1, f"expected one map section, found {[sid for sid, _ in maps]}"
    return maps[0]


def _own_ids(story):
    return list(htmlit_deck.kit()["deck"].general_topic_ids(story["topics"]))


def _content(story):
    return [t for t in story["topics"] if t.get("kind") in CONTENT_KINDS]


def _renderer_owned_ids():
    if not hasattr(htmlit_deck, "renderer_owned_ids"):
        pytest.fail("htmlit_deck has no renderer_owned_ids(deck_html): Task A7's service helper is missing")
    return htmlit_deck.renderer_owned_ids


# =====================================================================================================================
# 0. The fixtures are never client content (R-fixtures)
# =====================================================================================================================
@pytest.mark.parametrize("name", ["stored_no_agenda_story", "visual_story"])
def test_0_the_map_fixtures_hold_no_deny_list_word(name):
    text = (FIXTURES / f"{name}.json").read_text(encoding="utf-8")
    assert [w for w in DENY_LIST if w in text] == []


def test_0_the_stored_no_agenda_fixture_has_five_content_topics_and_no_agenda():
    story = _fixture("stored_no_agenda_story")
    assert len(_content(story)) == 5
    assert not any(isinstance(p, dict) and p.get("goto")
                   for t in story["topics"] if t["kind"] == "points" for p in t["points"])


# =====================================================================================================================
# 1. Which decks open with the map
# =====================================================================================================================
@pytest.mark.parametrize("name", ["visual_story", "stored_no_agenda_story"])
@pytest.mark.parametrize("level", LEVELS)
def test_1_a_no_agenda_deck_of_five_or_more_content_topics_opens_with_title_then_map(name, level):
    story = _fixture(name)
    assert len(_content(story)) >= 5
    deck = _deck(story, level)
    own = _own_ids(story)
    assert _ids(deck) == [own[0], "map"] + own[1:], "the map sits right after the title, every story topic kept"
    sid, node = _the_map(deck)
    assert sid == "map"
    assert node.get("data-slide-id") == "map"
    assert node.get("data-renderer-owned") is not None, "the map is marked renderer-owned"
    assert node.get("aria-label") == "Map"
    assert _renderer_owned_ids()(deck) == ["map"]


@pytest.mark.parametrize("name", ["example_story", "features_story"])
def test_1_a_deck_with_an_agenda_keeps_it_and_has_no_map(name):
    story = _fixture(name)
    deck = _deck(story)
    assert _maps(deck) == []
    assert _ids(deck) == _own_ids(story)


def test_1_a_goto_agenda_stops_the_map_even_with_six_content_topics():
    story = _with_agenda()
    assert len(_content(story)) == 6
    deck = _deck(story)
    assert _maps(deck) == [] and _ids(deck) == _own_ids(story)


def test_1_four_content_topics_have_no_map():
    story = _four_content()
    assert len(_content(story)) == 4
    deck = _deck(story)
    assert _maps(deck) == [] and _ids(deck) == _own_ids(story)


def test_1_sections_do_not_count_as_content_topics():
    story = _story([{"kind": "title", "id": "opening", "title": "A plan"}]
                   + [_sec(f"part-{n}", f"Part {n}") for n in range(1, 4)]
                   + [_pts(f"idea-{n}", f"Idea {n}") for n in range(1, 5)]
                   + [{"kind": "end", "id": "thanks", "title": "Thank you"}])
    assert len(_content(story)) == 4
    assert _maps(_deck(story)) == []


def test_1_renderer_owned_ids_is_empty_on_a_deck_with_no_map():
    owned = _renderer_owned_ids()
    for story in (_fixture("example_story"), _fixture("features_story"), _four_content(), _with_agenda()):
        assert owned(_deck(story)) == []
    assert owned(htmlit_deck.render(POV, "deck.html")) == [], "a preset deck has no renderer-owned section"


def test_1_renderer_owned_ids_reads_the_markup_in_deck_order():
    markup = ('<section class="slide" data-slide-id="opening" aria-label="Title"><h1>A</h1></section>\n'
              '<section class="slide" data-slide-id="map" data-topic-kind="map" data-renderer-owned '
              'aria-label="Map"><p>data-renderer-owned</p></section>\n'
              '<section class="slide" data-slide-id="ideas" aria-label="Ideas"><p>data-renderer-owned</p>'
              '<p>Words with data-renderer-owned in them</p><span class="x" data-renderer-owned></span></section>\n'
              '<section class="slide" data-slide-id="later" data-renderer-owned="" aria-label="Later"></section>')
    assert _renderer_owned_ids()(markup) == ["map", "later"]


# =====================================================================================================================
# 2. What the map holds: the goal, the path (deck numbers) and the decision
# =====================================================================================================================
def _path_buttons(node):
    card = _one(node, "icard", "path")
    out = []
    for b in card.xpath(".//button"):
        assert "iact" in (b.get("class") or "").split(), "every path button is a button.iact"
        assert b.get("type") == "button"
        goto = b.get("data-goto")
        assert goto, "every path button jumps somewhere (data-goto)"
        nums = _all(b, "in", tag="span")
        assert len(nums) == 1, "each path button shows one number chip, span.in"
        assert _text(b) != _text(nums[0]), "each path button names its part beside the number"
        out.append((goto, _text(nums[0])))
    return out


def _numbers(deck, ids):
    order = _ids(deck)
    return [(tid, str(order.index(tid) + 1)) for tid in ids]


def _decisions(node):
    card = _one(node, "icard", "decide")
    rows = []
    for row in _all(card, "idec"):
        for ck in _all(row, "ck"):
            ck.drop_tree()
        rows.append(_text(row))
    return card, rows


def test_2_the_stored_story_s_map_has_its_subtitle_each_content_part_and_its_close_points():
    story = _fixture("stored_no_agenda_story")
    deck = _deck(story)
    _, node = _the_map(deck)
    _one(node, "intro")
    assert len(_all(node, "farrow")) == 2, "two flow arrows: goal to path, path to decide"
    assert "Presenter name, and the date" in _text(_one(node, "icard", "goal"))
    # No section topic, so one button per content topic, numbered by its deck slide (the map is slide 2).
    content = [t["id"] for t in _content(story)]
    assert _path_buttons(node) == _numbers(deck, content)
    assert _path_buttons(node)[0] == ("goals", "3")
    _, rows = _decisions(node)
    assert rows == ["Pick the first book", "Name a host", "Set the first date"]


def test_2_the_visual_story_s_path_is_its_sections_before_the_end():
    story = _fixture("visual_story")
    deck = _deck(story)
    _, node = _the_map(deck)
    sections = [t["id"] for t in story["topics"] if t["kind"] == "section"]
    assert sections == ["how-it-works", "choices"]
    assert _path_buttons(node) == _numbers(deck, sections)
    assert _path_buttons(node) == [("how-it-works", "3"), ("choices", "7")]
    _, rows = _decisions(node)
    assert rows == ["Book the room", "Train the volunteers", "Open sign up"]


def test_2_a_section_after_the_end_is_not_on_the_path():
    story = _sections_story()
    deck = _deck(story)
    _, node = _the_map(deck)
    assert [g for g, _ in _path_buttons(node)] == ["planting", "care"]
    assert _path_buttons(node) == _numbers(deck, ["planting", "care"])
    assert "Plant, water, share" in _text(_one(node, "icard", "goal"))


def test_2_with_no_section_the_path_is_the_first_six_content_topics():
    story = _seven_plain()
    deck = _deck(story)
    _, node = _the_map(deck)
    first_six = [t["id"] for t in _content(story)][:6]
    assert _path_buttons(node) == _numbers(deck, first_six)


def test_2_with_no_subtitle_the_goal_is_the_story_title_and_with_no_close_the_decision_is_the_last_topic_title():
    story = _seven_plain()
    _, node = _the_map(_deck(story))
    goal = _text(_one(node, "icard", "goal"))
    assert "The garden season, start to finish" in goal
    card, rows = _decisions(node)
    assert "Garden part number 7" in _text(card)
    assert all("Garden part number 6" not in r for r in rows)


def test_2_the_decision_reads_the_last_close_topic():
    story = _two_closes()
    _, node = _the_map(_deck(story))
    _, rows = _decisions(node)
    assert rows == ["Order seeds", "Name a lead"]


def test_2_map_words_are_escaped_once():
    raw = _raw("stored_no_agenda_story")
    raw["topics"][0]["subtitle"] = "Goals <b>and</b> plans & more"
    raw["topics"][-2]["points"] = ["Pick <i>the</i> book"]
    story = GEN.normalize_general(raw)
    deck = _deck(story)
    sid, node = _the_map(deck)
    section = htmlit_deck.topic_sections(deck)[sid]
    assert "<b>and</b>" not in section and "<i>the</i>" not in section
    assert "Goals <b>and</b> plans & more" in _text(_one(node, "icard", "goal"))
    assert _decisions(node)[1] == ["Pick <i>the</i> book"]


# =====================================================================================================================
# 3. The map is whole at every level, its jumps land on deck sections, and its id never takes a story topic's
# =====================================================================================================================
@pytest.mark.parametrize("name", ["visual_story", "stored_no_agenda_story"])
@pytest.mark.parametrize("level", LEVELS)
def test_3_the_map_has_no_build_step_at_any_level(name, level):
    deck = _deck(_fixture(name), level)
    sid, node = _the_map(deck)
    assert node.xpath(".//*[@data-b]") == [] and node.get("data-b") is None, "the map shows whole"
    whole = node.get("data-whole-say")
    assert whole and whole.startswith("Here is the plan: ") and "By the end: " in whole


def test_3_the_map_s_whole_say_names_the_goal_and_the_decision():
    story = _fixture("stored_no_agenda_story")
    _, node = _the_map(_deck(story))
    whole = node.get("data-whole-say")
    assert "Presenter name, and the date" in whole
    assert "Pick the first book" in whole


def test_3_the_map_s_whole_say_ends_one_sentence_when_close_points_end_with_a_full_stop():
    story = _two_closes()
    last = next(t for t in story["topics"] if t["id"] == "last-close")
    last["points"] = ["Order seeds.", "Name a lead."]
    _, node = _the_map(_deck(story))
    whole = node.get("data-whole-say")
    assert whole.endswith("By the end: Order seeds, Name a lead.")
    assert ".." not in whole and "., " not in whole


@pytest.mark.parametrize("name", ["visual_story", "stored_no_agenda_story"])
def test_3_every_map_jump_lands_on_a_story_topic_section(name):
    story = _fixture(name)
    deck = _deck(story)
    _, node = _the_map(deck)
    gotos = [b.get("data-goto") for b in node.xpath(".//*[@data-goto]")]
    assert gotos
    assert set(gotos) <= set(_own_ids(story)), "the map jumps only to the story's own topics"


def test_3_a_story_topic_named_map_keeps_its_id_and_the_map_takes_map_2():
    story = _clash("map")
    deck = _deck(story)
    sid, node = _the_map(deck)
    assert sid == "map-2"
    own = _node(htmlit_deck.topic_sections(deck)["map"])
    assert own.get("data-topic-kind") == "points" and own.get("data-renderer-owned") is None
    assert _ids(deck) == ["opening", "map-2"] + _own_ids(story)[1:]
    assert _renderer_owned_ids()(deck) == ["map-2"]


def test_3_map_and_map_2_both_taken_gives_map_3():
    story = _clash("map", "map-2")
    sid, _ = _the_map(_deck(story))
    assert sid == "map-3"


# =====================================================================================================================
# 4. Colours: the map's cards read kit variables, and the decide card sits on the ground
# =====================================================================================================================
_rules = kinds_tests._rules
_compounds = kinds_tests._compounds
_specificity = kinds_tests._specificity
_norm = kinds_tests._norm
_colour_ok = kinds_tests._colour_ok
LITERAL = kinds_tests.LITERAL
MAP_CLASSES = re.compile(r"\.(intro|icard|farrow|idec|iact|iq)(?![\w-])")


def _general_css():
    return htmlit_deck.kit()["deck"].GENERAL_CSS


def _map_rules():
    """[(selector, tail compounds after its data-topic-kind compound, decls)] of GENERAL_CSS rules on map parts."""
    out = []
    for selectors, decls, _ in _rules(_general_css()):
        for sel in selectors:
            comps = _compounds(sel)
            at = [i for i, c in enumerate(comps) if "[data-topic-kind" in c]
            if not at:
                continue
            tail = comps[at[-1] + 1:]
            if any(MAP_CLASSES.search(c) for c in tail) or 'data-topic-kind="map"' in comps[at[-1]]:
                out.append((sel, tail, decls))
    return out


def _shell_map_literals():
    """[(selector, tail compounds, property)] of each SHELL declaration with a colour literal on the decide card."""
    text = SHELL.read_text(encoding="utf-8")
    start = text.index("<style>") + len("<style>")
    css = text[start:text.index("</style>", start)]
    out = []
    for selectors, decls, _ in _rules(css):
        for sel in selectors:
            comps = [c for c in _compounds(sel) if not c.startswith("html")]
            if not any(re.search(r"\.idec(?![\w-])", c) or re.search(r"\.icard\.decide(?![\w-])", c)
                       for c in comps):
                continue
            for prop, value in decls:
                if LITERAL.search(value):
                    out.append((sel, comps, prop))
    return out


def _same(a, b):
    return [x.replace(" ", "") for x in a] == [x.replace(" ", "") for x in b]


def test_4_every_colour_in_a_map_rule_is_a_kit_variable():
    rules = _map_rules()
    assert any(_same(tail, [".icard.decide"]) for _, tail, _ in rules), "GENERAL_CSS styles the map's decide card"
    for sel, _, decls in rules:
        for prop, value in decls:
            if prop in ("color", "background", "background-color", "border-color", "border-top-color") \
                    or (prop.startswith("border") and LITERAL.search(value)):
                assert not LITERAL.search(value), f"{sel} {{{prop}: {value}}} holds a colour literal"
                if prop in ("color", "background", "background-color", "border-color", "border-top-color"):
                    assert _colour_ok(value), f"{sel} {{{prop}: {value}}} is not a kit variable colour"


def test_4_the_decide_card_ground_and_text_follow_the_ground_variables():
    backgrounds, idec_colours = [], []
    for sel, tail, decls in _map_rules():
        for prop, value in decls:
            if _same(tail, [".icard.decide"]) and prop in ("background", "background-color"):
                backgrounds.append(_norm(value))
            if _same(tail, [".icard.decide", ".idec"]) or _same(tail, [".idec"]):
                if prop == "color":
                    idec_colours.append(_norm(value))
    assert backgrounds and backgrounds[-1] == "var(--ground, var(--navy))"
    assert idec_colours and idec_colours[-1] == "var(--on-ground)"


def test_4_general_css_restates_shell_s_hard_coded_decide_card_colours_at_least_as_specifically():
    shell = _shell_map_literals()
    tails = {tuple(t) for _, t, _ in shell}
    assert (".icard.decide", ".cap") in tails and (".idec",) in tails, "SHELL's #9ED6C4 and #fff lines are found"
    missing = []
    for sel, tail, prop in shell:
        props = {prop}
        if prop.startswith("border"):
            props |= {prop + "-color", "border-color"}
        hits = [(s, v) for s, t, d in _map_rules() for p, v in d
                if (_same(t, tail) or _same(t, [".icard.decide"] + tail)) and p in props]
        if not hits:
            missing.append(f"{sel} {{{prop}}}")
            continue
        assert max(_specificity(s) for s, _ in hits) >= _specificity(sel), f"{sel}: GENERAL_CSS is less specific"
        assert all(not LITERAL.search(v) for _, v in hits)
    assert not missing, "GENERAL_CSS does not restate: " + "; ".join(missing)


# =====================================================================================================================
# 5. Revise positions: deck positions to story positions, on a copy (R-positions)
# =====================================================================================================================
TURN = "turn-map"


def _state(changes):
    return {
        "turn_id": TURN,
        "user_request": scoped(TURN, "Change slide 4"),
        "htmlit_changes": scoped(TURN, changes),
        "analyst_figures": scoped(TURN, []),
        "analyst_synthesis": scoped(TURN, []),
    }


def _changes(positions):
    return {"target_positions": list(positions), "operations": [], "deck_changes": None}


def test_5_with_a_map_story_payload_drops_the_map_and_shifts_later_positions_on_a_copy():
    current = _fixture("stored_no_agenda_story")
    assert _ids(htmlit_deck.render(current, "deck.html"))[1] == "map"
    state = _state(_changes([1, 3]))
    own = scoped_vals(state, "htmlit_changes")
    before = copy.deepcopy(own)
    payload = sw.story_payload(state, current)
    # Deck 1 is the map (dropped); deck 3 is choices, story position 2.
    assert payload["changes"]["target_positions"] == [2]
    assert payload["changes"]["operations"] == before["operations"]
    assert payload["changes"]["deck_changes"] is None
    # The state's own object is untouched: same object, same value, its list not shared with the payload.
    assert scoped_vals(state, "htmlit_changes") is own
    assert own == before and own["target_positions"] == [1, 3]
    assert payload["changes"] is not own
    assert payload["changes"]["target_positions"] is not own["target_positions"]


def test_5_the_title_keeps_position_0_and_every_later_position_shifts_down_one():
    current = _fixture("stored_no_agenda_story")
    payload = sw.story_payload(_state(_changes([0, 1, 2, 6, 7])), current)
    # deck: opening 0, map 1, goals 2, choices 3, sizing 4, risks 5, next-step 6, thanks 7
    assert payload["changes"]["target_positions"] == [0, 1, 5, 6]
    story_ids = [t["id"] for t in current["topics"]]
    assert [story_ids[p] for p in payload["changes"]["target_positions"]] == ["opening", "goals", "next-step",
                                                                              "thanks"]


@pytest.mark.parametrize("which", ["agenda", "four", "preset", "first-build"])
def test_5_with_no_map_the_positions_are_unchanged(which):
    current = {"agenda": lambda: _fixture("features_story"), "four": _four_content, "preset": lambda: POV,
               "first-build": lambda: None}[which]()
    state = _state(_changes([1, 3]))
    payload = sw.story_payload(state, current)
    assert payload["changes"]["target_positions"] == [1, 3]
    assert scoped_vals(state, "htmlit_changes")["target_positions"] == [1, 3]


def test_5_no_changes_stays_none():
    payload = sw.story_payload(_state(None), _fixture("stored_no_agenda_story"))
    assert payload["changes"] is None


def test_5_a_revise_with_a_map_sends_story_positions_to_the_prompt_and_deck_positions_to_change_lines(
        writer_env, monkeypatch):
    stored = _fixture("stored_no_agenda_story")
    writer_env.store(stored)
    calls = []
    real = sw.change_lines

    def recorder(current, saved, target_positions):
        calls.append(copy.deepcopy(target_positions))
        return real(current, saved, target_positions)

    monkeypatch.setattr(sw, "change_lines", recorder)
    revised = copy.deepcopy(stored)
    sizing = next(t for t in revised["topics"] if t["id"] == "sizing")
    sizing["figures"][1]["value"] = "4 days"  # a figure's value, which the map does not show
    run = writer_env.run(answers=[{"story": revised}] * 2, intent="edit", htmlit_changes=_changes([1, 3]))
    # The prompt's CHANGES block counts story topics: deck 3 (choices) is story position 2, and the map is dropped.
    assert run.payloads[0]["changes"]["target_positions"] == [2]
    # change_lines reads the stored deck's positions, as the architect counted them.
    assert calls == [[1, 3]]
    [reply] = run.replies
    saved_deck = htmlit_deck.render(htmlit_deck.load(run.session_id)["story"], "deck.html")
    labels = {t.id: t.label for t in htmlit_deck.topics_from_deck(saved_deck)}
    lines = reply.text.split("\n")[1:]
    assert f"Slide 2, {labels['map']}, did not change." in lines
    assert "Slide 4, How members meet today and next, did not change." in lines
    assert "Changed: slide 5, What the first season takes." in lines
    named = [ln for ln in lines if ln.startswith(("Changed:", "Slide "))]
    assert len(named) == 3, f"only the map, the targeted choices and the changed sizing are named: {named}"


# =====================================================================================================================
# 6. The map is a deck topic everywhere the deck is counted
# =====================================================================================================================
def test_6_topics_and_topic_count_include_the_map():
    story = _fixture("stored_no_agenda_story")
    own = _own_ids(story)
    assert [t.id for t in htmlit_deck.topics(story)] == [own[0], "map"] + own[1:]
    assert htmlit_deck.topic_count(story) == len(story["topics"]) + 1 == 8


def test_6_export_documents_has_one_document_per_deck_topic_the_map_second():
    story = _fixture("stored_no_agenda_story")
    docs = htmlit_deck.export_documents(story)
    assert len(docs) == len(story["topics"]) + 1
    opened = re.search(r'<section\b[^>]*\sdata-slide-id="map"[^>]*>', docs[1]["html"])
    assert opened, "the second exported document is the map's"


def test_6_the_rail_has_one_button_per_deck_section_and_the_map_is_second():
    story = _fixture("stored_no_agenda_story")
    deck = htmlit_deck.render(story, "deck.html")
    doc = lxml.html.document_fromstring(deck)
    [rail] = doc.xpath('//nav[@id="rail"]')
    buttons = rail.xpath(".//button[@data-topic]")
    assert len(buttons) == len(_ids(deck)) == len(story["topics"]) + 1
    second = buttons[1]
    assert second.get("data-topic") == "1"
    assert "Map" in _text(second)


def test_6_architect_view_gives_one_slide_per_deck_topic():
    story = _fixture("stored_no_agenda_story")
    spec = htmlit_deck.architect_view(story, None)
    assert len(spec.slides) == len(story["topics"]) + 1 == 8
    assert [s.position for s in spec.slides] == list(range(8))
    labels = [t.label for t in htmlit_deck.topics(story)]
    assert [s.purpose for s in spec.slides] == labels
