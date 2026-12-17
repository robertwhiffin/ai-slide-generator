"""The renderer core and the diagram test (deck-quality plan, Task A3).

The ``topic_kinds`` kit patch (``scripts/html_it_kit_patches/topic_kinds.py``, TK) gains, inside its ``_BLOCK``:

* ``general_visual_ok(visual)``: the tree is structurally readable at every level (parts known, required fields typed,
  list counts inside the contract's bounds, depth 4 or less, 30 parts or fewer, one ``states`` at most, no step inside
  a stepped part). The kit never imports Tellr, so this is a restatement, and string lengths, ``goto`` targets, id
  uniqueness and URLs stay ``check_story`` errors only.
* ``general_relation(topic)``, ``general_is_diagram(topic)`` and ``general_diagram_ids(story)`` (R-diagram).
* ``render_visual(t, tid) -> (body, paragraphs, panels)``, ``body`` being the ``div.hero.vis`` element (correction 9).
* ``GENERAL_PARTS`` (equal to ``GEN.PART_KINDS``), ``GeneralDeck.visual_topic`` and new ``GENERAL_CSS`` rules.

Supervisor ruling R-A3-guard: in A3 a topic goes to ``visual_topic`` only when ``general_visual_ok`` holds, every part
is one A3 draws (node, row, group, stack, grid), no node carries ``detail``, ``goto`` or ``source``, and the visual has
no ``chips`` and no ``callout``. A4 deletes that guard, so nothing here pins how those A4-feature trees fall back. In
``visual_story.json`` only ``foundation`` (a stack) and ``first-weeks`` (a grid) render visually at A3; test 1 skips
``borrow-path``, ``opening-day``, ``lending`` and ``shift-size`` by id. Every other A3 case is a small synthetic
general story in this file, normalized with ``normalize_general`` and built through ``htmlit_deck``.

Steps and build ids are read from ``htmlit_deck.on_deck`` (every build kept), so A6's Medium rules never move them.
Every kit name is looked up inside its test (``_k``), so a missing name fails that test alone. Test 9 (frozen goldens
stay green) is the existing guard set: ``tests/unit/test_htmlit_frozen_markup.py`` and the per-kind goldens in
``tests/unit/test_htmlit_topic_kinds.py``.
"""
from __future__ import annotations

import copy
import html
import json
import pathlib
import re

import lxml.html
import pytest

from src.services import htmlit_deck
from src.services import htmlit_general as GEN
from tests.unit import test_htmlit_topic_kinds as kinds_tests

REPO = pathlib.Path(__file__).resolve().parents[2]
VISUAL_STORY = REPO / "tests/unit/fixtures/htmlit_general/visual_story.json"

# Fixture topics whose trees use A4 features (sides, states, a node's detail/goto/source, chips, callout): R-A3-guard.
A4_FEATURE_IDS = {"borrow-path", "opening-day", "lending", "shift-size"}
# Fixture topics A3 draws from their tree, with the relation R-diagram gives each.
A3_FIXTURE_VISUALS = {"foundation": "layers", "first-weeks": "axis"}

DENY_LIST = ("Databricks", "DoorDash", "Novartis", "Lakebase", "Unity Catalog", "NextGen", "BR ", "Integra",
             "EventForge", "Solution Builder", "GMR")


@pytest.fixture(autouse=True)
def _fresh_cache():
    htmlit_deck.clear_build_cache()
    yield
    htmlit_deck.clear_build_cache()


# =====================================================================================================================
# Helpers
# =====================================================================================================================
def _k(name):
    """A name Task A3 adds to the kit module; a missing one fails this test by name."""
    mod = htmlit_deck.kit()["deck"]
    if not hasattr(mod, name):
        pytest.fail(f"the vendored builder has no {name!r} yet (Task A3: scripts/html_it_kit_patches/topic_kinds.py)")
    return getattr(mod, name)


def _kit_fn(name):
    """A name the kit already has (vx, e)."""
    return getattr(htmlit_deck.kit()["deck"], name)


def N(value, **kw):
    return {"part": "node", "value": value, **kw}


def ROW(*parts, **kw):
    return {"part": "row", "parts": list(parts), **kw}


def GROUP(*parts, **kw):
    return {"part": "group", "parts": list(parts), **kw}


def STACK(*parts, **kw):
    return {"part": "stack", "parts": list(parts), **kw}


def GRID(axis, *lanes, **kw):
    return {"part": "grid", "axis": list(axis), "lanes": list(lanes), **kw}


def SIDES(**kw):
    return {"part": "sides", "left": {"label": "Today", "points": ["Each home buys a drill"]},
            "right": {"label": "Next", "points": ["Members share one drill"]}, **kw}


def STATES(n=2, **kw):
    keys = ["small", "medium", "large", "huge", "extra"][:n]
    return {"part": "states", "label": "Shift size", "default": keys[0],
            "options": [{"key": k, "label": k.title(), "value": f"{k.title()} shift"} for k in keys], **kw}


def VT(tid, hero, title=None, **kw):
    """A kind-less visual topic (normalize_general makes it a points topic, R-kind)."""
    return {"id": tid, "title": title or f"About {tid.replace('-', ' ')}", "visual": {"hero": hero}, **kw}


def _story(*topics, title="Plan the tool library"):
    """A normalized general story: a title topic, *topics*, an end topic."""
    raw = {"mode": "general", "title": title,
           "topics": [{"kind": "title", "id": "opening", "title": title}, *copy.deepcopy(list(topics)),
                      {"kind": "end", "id": "thanks"}]}
    return GEN.normalize_general(raw)


def _topic(story, tid):
    return next(t for t in story["topics"] if t.get("id") == tid)


def _on(story):
    """Each topic's section of the On deck (every build kept), by id."""
    return htmlit_deck.topic_sections(htmlit_deck.on_deck(story))


def _deck_sections(story):
    """Each topic's section of the deck as served (``render(story, "deck.html")``), by id."""
    return htmlit_deck.topic_sections(htmlit_deck.render(story, "deck.html"))


def _el(section_html):
    root = lxml.html.fragment_fromstring(section_html)
    assert root.tag == "section"
    return root


def _cls(el):
    return set((el.get("class") or "").split())


def _kids(el):
    return [c for c in el if isinstance(c.tag, str)]


def _desc(el):
    """*el* and every element below it, in document order."""
    return [d for d in el.iter() if isinstance(d.tag, str)]


def _with(el, cls):
    return [d for d in _desc(el) if cls in _cls(d)]


def _text(el):
    """Visible text with no-break spaces as plain spaces and runs of white space collapsed."""
    return " ".join(el.text_content().replace(" ", " ").split())


def _style(el):
    return re.sub(r"\s+", "", el.get("style") or "").rstrip(";")


def _opening(section_html):
    return section_html[:section_html.index(">") + 1]


def _attr(section_html, name):
    """An attribute of the section's opening tag, unescaped once; None when absent (read by regex so a newline in a
    whole-slide script is kept exactly)."""
    m = re.search(r'\s' + re.escape(name) + r'="([^"]*)"', _opening(section_html))
    return html.unescape(m.group(1)) if m else None


def _hero_vis(section_html):
    """The section's ``.stage > .hero.vis`` element (asserted to exist)."""
    sec = _el(section_html)
    stages = [c for c in _kids(sec) if "stage" in _cls(c)]
    assert len(stages) == 1, "one .stage directly under the section"
    heroes = [c for c in _kids(stages[0]) if {"hero", "vis"} <= _cls(c)]
    assert len(heroes) == 1, "one .hero.vis directly under .stage"
    return heroes[0]


def _hero_part(section_html):
    """The one element inside ``.hero.vis``: the hero part."""
    kids = _kids(_hero_vis(section_html))
    assert len(kids) == 1, f".hero.vis holds exactly the hero part, found {[sorted(_cls(k)) for k in kids]}"
    return kids[0]


def _steps(root):
    return _with(root, "step")


def _vx_text(value):
    """The text a ``.v`` span shows for *value*: vx() with its <wbr> removed, unescaped once (so the no-break space
    between the last two words stays)."""
    return html.unescape(_kit_fn("vx")(value).replace("<wbr>", ""))


def _assert_node(el, part, *, step):
    """*el* is node()'s markup for *part*: div.node (+ step, + outcome on emphasis, + source on tone "start"), one span
    holding span.k, span.v and span.s, and span.s.m with the tags joined by " · " when the node has tags."""
    want = {"node"} | ({"step"} if step else set()) | ({"outcome"} if part.get("emphasis") else set()) \
        | ({"source"} if part.get("tone") == "start" else set())
    assert el.tag == "div" and _cls(el) == want, f"{part['value']!r}: {el.tag} {sorted(_cls(el))} != div {sorted(want)}"
    inner = _kids(el)
    assert len(inner) == 1 and inner[0].tag == "span" and not _cls(inner[0])
    spans = _kids(inner[0])
    shapes = [(s.tag, _cls(s)) for s in spans]
    expect = [("span", {"k"}), ("span", {"v"}), ("span", {"s"})] + ([("span", {"s", "m"})] if part.get("tags") else [])
    assert shapes == expect, f"{part['value']!r}: {shapes}"
    assert spans[0].text_content() == (part.get("label") or "")
    assert spans[1].text_content() == _vx_text(part["value"])
    assert spans[2].text_content() == (part.get("sub") or "")
    if part.get("tags"):
        assert spans[3].text_content() == " · ".join(part["tags"])


def _visual_story():
    return json.loads(VISUAL_STORY.read_text(encoding="utf-8"))


def _strings(value):
    if isinstance(value, dict):
        return [s for v in value.values() for s in _strings(v)]
    if isinstance(value, list):
        return [s for v in value for s in _strings(v)]
    return [value] if isinstance(value, str) else []


# =====================================================================================================================
# Synthetic stories (neutral words; every tree uses only what A3 draws)
# =====================================================================================================================
FLOW_ROW = ROW(N("Sign up at the desk", label="First", sub="Once a year", tags=["Free", "Quick"]),
               N("Pick a tool", label="Then", emphasis=True),
               N("Bring it back clean", label="Last", tone="start"))
PLAIN_ROW = ROW(N("Drills"), N("Saws"), N("Ladders"), flow=False)
CARDS = GROUP(N("Garden tools"), N("Kitchen tools"), N("Paint tools"), label="Tool shelves", columns=3)
LAYERS = STACK(N("A dry room", label="Base"), ROW(N("Shelves"), N("Labels")), N("A desk run by volunteers", label="Top"))
WEEKS = GRID(["Week one", "Week two", "Week three"],
             {"id": "crew", "label": "Volunteers", "parts": [N("Train the team", span=2),
                                                             N("Run the desk", span=1, emphasis=True)]},
             {"label": "Members", "parts": [N("Sign up and borrow", span=3)]})
ONE_NODE = N("Open in spring", label="Goal")

PARTS_STORY_TOPICS = (
    VT("flow-row", FLOW_ROW, title="How a member borrows a tool", say="A member signs up, picks and returns."),
    VT("plain-row", PLAIN_ROW, title="What the shelves hold"),
    VT("cards", CARDS, title="Three kinds of shelf"),
    VT("layers", LAYERS, title="What the library stands on"),
    VT("weeks", WEEKS, title="The first three weeks"),
    VT("one-node", ONE_NODE, title="The goal for spring"),
    {"kind": "figures", "id": "figures-vis", "title": "What the first month needs",
     "figures": [{"label": "Members", "value": "Forty"}, {"label": "Tools", "value": "A full shelf"}],
     "visual": {"hero": ROW(N("Forty members", label="Members"), N("A full shelf", label="Tools"))}},
    {"kind": "points", "id": "house-rules", "title": "The house rules", "points": ["Borrow up to three tools"]},
)
# Each synthetic visual topic and the relation R-diagram gives its tree ("none" when the walk finds none).
PARTS_RELATIONS = {"flow-row": "order", "plain-row": "none", "cards": "none", "layers": "layers", "weeks": "axis",
                   "one-node": "none", "figures-vis": "order"}
PARTS_KINDS = {"flow-row": "points", "plain-row": "points", "cards": "points", "layers": "points", "weeks": "points",
               "one-node": "points", "figures-vis": "figures"}

STEPS_STORY_TOPICS = (
    VT("declared", GROUP(N("One", step=2), N("Two", step=2), N("Three", step=5)), title="Built in two clicks"),
    VT("partial", ROW(N("Ask", step=0), N("Wait"), N("Borrow", step=1)), title="Only some parts build"),
    VT("nested", GROUP(ROW(N("Greet"), N("Check out"), step=0), N("Answer", step=1)), title="A row builds as one"),
    VT("lanes", WEEKS, title="Lanes build in order"),
    VT("stacked", LAYERS, title="Layers build bottom first"),
    VT("lone", ONE_NODE, title="One node, one build"),
)


def _parts_story():
    return _story(*PARTS_STORY_TOPICS)


def _steps_story():
    return _story(*STEPS_STORY_TOPICS)


# =====================================================================================================================
# 0. Guards: the stories behind this file are what they claim (pass today, except the data-visual guard)
# =====================================================================================================================
def test_0_synthetic_stories_pass_check_story_and_hold_no_deny_list_word():
    for story in (_parts_story(), _steps_story()):
        assert htmlit_deck.check_story(story).errors == []
        for s in _strings(story):
            for word in DENY_LIST:
                assert word not in s, f"{word!r} in {s!r}"


def test_0_the_fixture_has_the_a3_topics_and_the_a4_ones_this_file_skips():
    topics = {t["id"]: t for t in GEN.normalize_general(_visual_story())["topics"]}
    assert set(A3_FIXTURE_VISUALS) | A4_FEATURE_IDS <= set(topics)
    assert topics["foundation"]["visual"]["hero"]["part"] == "stack"
    assert topics["first-weeks"]["visual"]["hero"]["part"] == "grid"
    sections = _on(GEN.normalize_general(_visual_story()))
    assert set(A3_FIXTURE_VISUALS) <= set(sections)


def test_0_the_synthetic_stories_render_visual_sections_so_no_test_here_passes_vacuously():
    secs = _deck_sections(_parts_story())
    marked = [tid for tid, s in secs.items() if _attr(s, "data-visual") is not None]
    assert marked == list(PARTS_RELATIONS), marked
    secs = _deck_sections(_steps_story())
    assert [tid for tid, s in secs.items() if _attr(s, "data-visual") is not None] == [t["id"]
                                                                                       for t in STEPS_STORY_TOPICS]


# =====================================================================================================================
# 1. data-visual on a visual topic, equal to general_relation; none on a topic without a visual
# =====================================================================================================================
def test_1_fixture_visual_topics_carry_data_visual_equal_to_general_relation():
    relation = _k("general_relation")
    story = GEN.normalize_general(_visual_story())
    secs = _deck_sections(story)
    for t in story["topics"]:
        tid = t["id"]
        if tid in A4_FEATURE_IDS:
            continue  # R-A3-guard: A4 draws these; their A3 fallback is not pinned
        if "visual" in t:
            assert relation(t) == A3_FIXTURE_VISUALS[tid]
            assert _attr(secs[tid], "data-visual") == relation(t), tid
            assert _attr(secs[tid], "data-topic-kind") == "points", tid
        else:
            assert _attr(secs[tid], "data-visual") is None, tid


def test_1_synthetic_visual_topics_carry_their_kind_and_relation_or_none():
    relation = _k("general_relation")
    story = _parts_story()
    secs = _deck_sections(story)
    for tid, want in PARTS_RELATIONS.items():
        got = relation(_topic(story, tid))
        assert (got or "none") == want, tid
        assert _attr(secs[tid], "data-visual") == want, tid
        assert _attr(secs[tid], "data-topic-kind") == PARTS_KINDS[tid], tid
    for tid in ("opening", "house-rules", "thanks"):
        assert _attr(secs[tid], "data-visual") is None, tid


def test_1_data_visual_sits_right_after_data_topic_kind_and_the_rest_of_the_chrome_is_today_s():
    """Section contract: the opening tag is the plain kind's with data-visual inserted right after data-topic-kind
    (whole-slide script aside); .hd, div.links, the caption bar, the notes aside and .pnum are byte-equal to the same
    topic rendered without its visual."""
    topic = VT("flow-row", FLOW_ROW, title="How a member borrows a tool", say="A member signs up, picks and returns.",
               eyebrow="The member path", notes="Point at each step.",
               links=[{"label": "Library rules", "url": "https://example.org/rules"}])
    story = _story(topic)
    plain = copy.deepcopy(story)
    del _topic(plain, "flow-row")["visual"]
    vis_html, plain_html = _on(story)["flow-row"], _on(plain)["flow-row"]

    def no_whole(tag):
        return re.sub(r'\sdata-whole-say="[^"]*"', "", tag)

    want = no_whole(_opening(plain_html)).replace('data-topic-kind="points"',
                                                  'data-topic-kind="points" data-visual="order"', 1)
    assert no_whole(_opening(vis_html)) == want
    vis, pl = _el(vis_html), _el(plain_html)
    shape = [(c.tag, sorted(_cls(c))) for c in _kids(vis)]
    assert shape == [("header", ["hd"]), ("div", ["stage"]), ("div", ["links"]), ("div", ["captionbar"]),
                     ("aside", ["notes"]), ("span", ["pnum"])]
    for i in (0, 2, 3, 4, 5):
        assert lxml.html.tostring(_kids(vis)[i], with_tail=False) == lxml.html.tostring(_kids(pl)[i], with_tail=False), \
            shape[i]
    stage = _kids(vis)[1]
    assert [sorted(_cls(c)) for c in _kids(stage)] == [["hero", "vis"]], "no panel for an A3 tree"


def test_1_render_visual_returns_the_hero_vis_element_its_paragraphs_and_no_panels():
    render_visual = _k("render_visual")
    story = _parts_story()
    t = _topic(story, "flow-row")
    out = render_visual(copy.deepcopy(t), "flow-row")
    assert isinstance(out, tuple) and len(out) == 3
    body, paragraphs, panels = out
    root = lxml.html.fragment_fromstring(body.strip())
    assert root.tag == "div" and _cls(root) == {"hero", "vis"}
    assert len(_kids(root)) == 1 and {"vrow", "flow"} <= _cls(_kids(root)[0])
    assert isinstance(paragraphs, list) and len(paragraphs) == 3 and all(isinstance(p, str) and p for p in paragraphs)
    assert list(panels) == []


# =====================================================================================================================
# 2. Parts to markup
# =====================================================================================================================
def test_2_a_flowing_row_is_div_vrow_flow_of_node_markup_and_draws_no_arrow_glyph():
    sec = _on(_parts_story())["flow-row"]
    row = _hero_part(sec)
    assert row.tag == "div" and _cls(row) == {"vrow", "flow"}
    kids = _kids(row)
    assert len(kids) == 3
    for el, part in zip(kids, FLOW_ROW["parts"]):
        _assert_node(el, part, step=True)
    for part in FLOW_ROW["parts"]:
        assert f'<span class="v" style="text-wrap:balance">{_kit_fn("vx")(part["value"])}</span>' in sec
    assert "→" not in _hero_vis(sec).text_content() and "&rarr;" not in sec and "&#8594;" not in sec, \
        "the arrow is drawn by CSS only"


def test_2_a_row_with_flow_false_is_div_vrow_without_flow():
    row = _hero_part(_on(_parts_story())["plain-row"])
    assert row.tag == "div" and _cls(row) == {"vrow"}
    assert [_text(c) for c in _kids(row)] == ["Drills", "Saws", "Ladders"]
    for el, part in zip(_kids(row), PLAIN_ROW["parts"]):
        _assert_node(el, part, step=True)


def test_2_a_group_is_div_icard_vgroup_with_its_cap_and_columns():
    group = _hero_part(_on(_parts_story())["cards"])
    assert group.tag == "div" and _cls(group) == {"icard", "vgroup"}
    assert _style(group) == "--cols:3"
    kids = _kids(group)
    assert kids[0].tag == "div" and _cls(kids[0]) == {"cap"} and kids[0].text_content() == "Tool shelves"
    assert len(kids) == 4
    for el, part in zip(kids[1:], CARDS["parts"]):
        _assert_node(el, part, step=True)


def test_2_a_stack_is_the_kit_stack_with_a_layer_per_node_and_a_vgroup_per_container():
    stack = _hero_part(_on(_parts_story())["layers"])
    assert stack.tag == "div" and "stack" in _cls(stack)
    kids = _kids(stack)
    assert len(kids) == 3, "one child per part, bottom first"
    for el, part in ((kids[0], LAYERS["parts"][0]), (kids[2], LAYERS["parts"][2])):
        assert "layer" in _cls(el)
        spans = _kids(el)
        assert [(s.tag, _cls(s)) for s in spans] == [("span", {"ln"}), ("span", {"lp"})]
        assert spans[0].text_content() == part["label"]
        assert _text(spans[1]) == part["value"]
    assert kids[1].tag == "div" and "vgroup" in _cls(kids[1]) and "layer" not in _cls(kids[1])
    assert [_text(n) for n in _with(kids[1], "node")] == ["Shelves", "Labels"]


def test_2_the_fixture_stack_has_one_layer_per_node_in_order():
    story = GEN.normalize_general(_visual_story())
    stack = _hero_part(_on(story)["foundation"])
    assert "stack" in _cls(stack)
    values = [p["value"] for p in _topic(story, "foundation")["visual"]["hero"]["parts"]]
    layers = _kids(stack)
    assert all("layer" in _cls(x) for x in layers)
    assert [_text(_kids(x)[1]) for x in layers] == values
    assert [_kids(x)[0].text_content() for x in layers] == ["", "", ""]


def _assert_grid(section_html, hero):
    grid = _hero_part(section_html)
    assert grid.tag == "div" and _cls(grid) == {"vgrid"}
    assert _style(grid) == f"--cols:{len(hero['axis'])}"
    ticks = _with(grid, "vtick")
    assert [(t.tag, _cls(t), t.text_content()) for t in ticks] == [("div", {"vtick"}, a) for a in hero["axis"]]
    order = _desc(grid)
    lanes = _with(grid, "vlane")
    assert len(lanes) == len(hero["lanes"])
    assert order.index(ticks[-1]) < order.index(lanes[0]), "the axis header comes before the lanes"
    nodes = _with(grid, "node")
    expected = []
    for lane_el, lane in zip(lanes, hero["lanes"]):
        assert lane_el.tag == "div" and _cls(lane_el) == {"vlane"} and lane_el.text_content() == lane["label"]
        expected.append(lane_el)
        for part in lane["parts"]:
            el = next(n for n in nodes if _text(n) == part["value"])
            assert _style(el) == f"--span:{part['span']}", part["value"]
            _assert_node(el, part, step=False)
            expected.append(el)
    got = [d for d in order if d in expected]
    assert got == expected, "per lane: its .vlane label, then its parts, lane after lane"
    assert len(nodes) == sum(len(lane["parts"]) for lane in hero["lanes"])


def test_2_a_grid_is_div_vgrid_with_ticks_then_each_lane_label_and_its_spanned_parts():
    story = _parts_story()
    _assert_grid(_on(story)["weeks"], _topic(story, "weeks")["visual"]["hero"])


def test_2_the_fixture_grid_renders_the_same_shape():
    story = GEN.normalize_general(_visual_story())
    _assert_grid(_on(story)["first-weeks"], _topic(story, "first-weeks")["visual"]["hero"])


def test_2_a_lone_node_hero_is_one_node_and_one_build():
    story = _parts_story()
    sec = _on(story)["one-node"]
    node = _hero_part(sec)
    _assert_node(node, ONE_NODE, step=True)
    assert node.get("data-b") == "0" and node.get("data-build-id") == _topic(story, "one-node")["visual"]["hero"]["id"]


def test_2_a_visual_on_a_figures_topic_draws_the_tree_not_the_figures():
    sec = _on(_parts_story())["figures-vis"]
    row = _hero_part(sec)
    assert _cls(row) == {"vrow", "flow"}
    parts = _topic(_parts_story(), "figures-vis")["visual"]["hero"]["parts"]
    assert len(_kids(row)) == len(parts)
    for el, part in zip(_kids(row), parts):
        _assert_node(el, part, step=True)


# =====================================================================================================================
# 3. Steps
# =====================================================================================================================
def _step_table(section_html):
    hero = _hero_vis(section_html)
    return [(s.get("data-b"), s.get("data-build-id")) for s in _steps(hero)]


def _assert_step_rules(section_html):
    hero = _hero_vis(section_html)
    steps = _steps(hero)
    for s in steps:
        anc = s.getparent()
        while anc is not None:
            assert "step" not in _cls(anc), f"{s.get('data-build-id')} sits inside another .step"
            anc = anc.getparent()
        assert (s.get("data-say") or "").strip(), f"{s.get('data-build-id')} has no data-say"
        assert (s.get("data-caption") or "").strip(), f"{s.get('data-build-id')} has no data-caption"
    marked = [d for d in _desc(hero) if d.get("data-b") is not None]
    assert marked == steps, "every element with data-b is a .step and every .step has data-b"


def test_3_with_no_step_each_build_child_of_the_hero_is_one_step_in_order():
    story = _steps_story()
    secs = _on(story)
    for tid in ("lanes", "stacked", "lone"):
        hero = _topic(story, tid)["visual"]["hero"]
        if hero["part"] == "grid":
            ids = [lane["id"] for lane in hero["lanes"]]
        elif hero["part"] == "node":
            ids = [hero["id"]]
        else:
            ids = [p["id"] for p in hero["parts"]]
        assert _step_table(secs[tid]) == [(str(n), bid) for n, bid in enumerate(ids)], tid
        _assert_step_rules(secs[tid])
    lanes = _topic(story, "lanes")["visual"]["hero"]["lanes"]
    assert [lane["id"] for lane in lanes][0] == "crew", "a lane keeps its own id as its build id"


def test_3_the_parts_story_rows_groups_and_stacks_step_their_direct_parts():
    story = _parts_story()
    secs = _on(story)
    for tid in ("flow-row", "plain-row", "cards", "layers", "figures-vis"):
        ids = [p["id"] for p in _topic(story, tid)["visual"]["hero"]["parts"]]
        assert _step_table(secs[tid]) == [(str(n), bid) for n, bid in enumerate(ids)], tid
        _assert_step_rules(secs[tid])


def test_3_fixture_steps_are_the_stack_layers_and_the_grid_lanes():
    story = GEN.normalize_general(_visual_story())
    secs = _on(story)
    stack = _topic(story, "foundation")["visual"]["hero"]
    assert _step_table(secs["foundation"]) == [(str(n), p["id"]) for n, p in enumerate(stack["parts"])]
    grid = _topic(story, "first-weeks")["visual"]["hero"]
    assert _step_table(secs["first-weeks"]) == [(str(n), lane["id"]) for n, lane in enumerate(grid["lanes"])]
    for tid in A3_FIXTURE_VISUALS:
        _assert_step_rules(secs[tid])


def test_3_declared_steps_2_2_5_give_builds_0_0_1():
    story = _steps_story()
    sec = _on(story)["declared"]
    ids = [p["id"] for p in _topic(story, "declared")["visual"]["hero"]["parts"]]
    assert _step_table(sec) == [("0", ids[0]), ("0", ids[1]), ("1", ids[2])]
    _assert_step_rules(sec)


def test_3_with_any_step_declared_only_the_parts_that_carry_one_are_steps():
    story = _steps_story()
    sec = _on(story)["partial"]
    ids = [p["id"] for p in _topic(story, "partial")["visual"]["hero"]["parts"]]
    assert _step_table(sec) == [("0", ids[0]), ("1", ids[2])]
    _assert_step_rules(sec)
    waiting = next(n for n in _with(_hero_vis(sec), "node") if _text(n) == "Wait")
    assert "step" not in _cls(waiting) and waiting.get("data-b") is None


def test_3_a_stepped_row_is_one_step_holding_its_nodes_with_no_step_inside():
    story = _steps_story()
    sec = _on(story)["nested"]
    hero = _topic(story, "nested")["visual"]["hero"]
    row_id, node_id = hero["parts"][0]["id"], hero["parts"][1]["id"]
    assert _step_table(sec) == [("0", row_id), ("1", node_id)]
    _assert_step_rules(sec)
    row_step = next(s for s in _steps(_hero_vis(sec)) if s.get("data-build-id") == row_id)
    assert _with(row_step, "vrow"), "the stepped row's element is the step or inside it"
    assert [_text(n) for n in _with(row_step, "node")] == ["Greet", "Check out"]
    assert "Greet" in row_step.get("data-say") and "Check out" in row_step.get("data-say")


def test_3_a_step_s_say_holds_its_own_words():
    story = _parts_story()
    sec = _on(story)["flow-row"]
    for s, part in zip(_steps(_hero_vis(sec)), FLOW_ROW["parts"]):
        say = s.get("data-say")
        assert part["value"] in say, (part["value"], say)
        if part.get("sub"):
            assert part["sub"] in say


# =====================================================================================================================
# 4. Whole and settled scripts (the same rule as GeneralDeck._content, TK:273-285)
# =====================================================================================================================
SAY_ROW = ROW(N("Sign up at the desk", label="First", sub="Once a year"), N("Pick a tool"), N("Bring it back clean"))


def _say_story(**kw):
    return _story(VT("say-row", SAY_ROW, title="How a member borrows", **kw))


def _paragraph_words(part):
    return [part[k] for k in ("label", "value", "sub") if part.get(k)]


def test_4_with_no_own_say_the_whole_script_is_the_headline_then_one_paragraph_per_build():
    sec = _on(_say_story())["say-row"]
    whole, settled = _attr(sec, "data-whole-say"), _attr(sec, "data-settled-say")
    assert _attr(sec, "data-visual") == "order"
    assert whole == settled
    paras = whole.split("\n\n")
    assert paras[0] == "How a member borrows."
    assert len(paras) == 1 + len(SAY_ROW["parts"])
    for para, part in zip(paras[1:], SAY_ROW["parts"]):
        for word in _paragraph_words(part):
            assert word in para, (word, para)
        assert para[-1] in ".!?", para


def test_4_the_own_say_is_added_last_once_and_is_the_settled_script():
    default = _attr(_on(_say_story())["say-row"], "data-whole-say")
    own = "Members sign up, pick a tool and bring it back."
    sec = _on(_say_story(say=own))["say-row"]
    assert _attr(sec, "data-visual") == "order"
    assert _attr(sec, "data-whole-say") == default + "\n\n" + own
    assert _attr(sec, "data-settled-say") == own
    same = _on(_say_story(say=default))["say-row"]
    assert _attr(same, "data-whole-say") == default


def test_4_the_fixture_stack_whole_script_is_headline_layers_then_its_own_say():
    story = GEN.normalize_general(_visual_story())
    sec = _on(story)["foundation"]
    t = _topic(story, "foundation")
    assert _attr(sec, "data-visual") == "layers"
    paras = _attr(sec, "data-whole-say").split("\n\n")
    assert paras[0] == "What the library is built on."
    assert paras[-1] == t["say"]
    assert len(paras) == 2 + len(t["visual"]["hero"]["parts"])
    for para, part in zip(paras[1:-1], t["visual"]["hero"]["parts"]):
        assert part["value"] in para


def test_4_a_stepped_row_build_gives_one_paragraph_holding_both_nodes():
    story = _steps_story()
    sec = _on(story)["nested"]
    assert _attr(sec, "data-visual") == "order"
    paras = _attr(sec, "data-whole-say").split("\n\n")
    assert paras[0] == "A row builds as one."
    assert len(paras) == 3
    assert "Greet" in paras[1] and "Check out" in paras[1] and "Answer" in paras[2]


# =====================================================================================================================
# 5. general_relation, general_is_diagram and general_diagram_ids (R-diagram)
# =====================================================================================================================
def _vt(hero, kind=None, **kw):
    t = {"title": "A topic", "visual": {"hero": hero}, **kw}
    if kind:
        t["kind"] = kind
    return t


RELATION_CASES = [
    ("row-flows", _vt(ROW(N("a"), N("b"))), "order"),
    ("row-flow-true", _vt(ROW(N("a"), N("b"), flow=True)), "order"),
    ("row-flow-false", _vt(ROW(N("a"), N("b"), flow=False)), None),
    ("stack", _vt(STACK(N("a"), N("b"))), "layers"),
    ("sides", _vt(SIDES()), "sides"),
    ("states", _vt(STATES(2)), "states"),
    ("grid", _vt(GRID(["x", "y"], {"parts": [N("a")]}, {"parts": [N("b")]})), "axis"),
    ("grid-one-placed", _vt(GRID(["x", "y"], {"parts": [N("a")]})), None),
    ("grid-one-placed-row", _vt(GRID(["x", "y"], {"parts": [ROW(N("a"), N("b"))]})), "order"),
    ("node-alone", _vt(N("a")), None),
    ("group-of-three-nodes", _vt(GROUP(N("a"), N("b"), N("c"))), None),
    ("group-holding-a-stack", _vt(GROUP(N("a"), STACK(N("b"), N("c")))), "layers"),
    ("first-in-preorder-stack", _vt(GROUP(STACK(N("a"), N("b")), ROW(N("c"), N("d")))), "layers"),
    ("first-in-preorder-row", _vt(GROUP(ROW(N("c"), N("d")), STACK(N("a"), N("b")))), "order"),
    ("plain-row-then-stack", _vt(GROUP(ROW(N("c"), N("d"), flow=False), STACK(N("a"), N("b")))), "layers"),
    ("visual-on-compare", _vt(GROUP(N("a"), N("b")), kind="compare"), None),
    ("compare-kind", {"kind": "compare", "title": "A", "left": {"label": "L", "points": ["x"]},
                      "right": {"label": "R", "points": ["y"]}}, "sides"),
    ("close-three-points", {"kind": "close", "title": "A", "points": ["a", "b", "c"]}, "order"),
    ("close-two-points", {"kind": "close", "title": "A", "points": ["a", "b"]}, "order"),
    ("close-one-point", {"kind": "close", "title": "A", "points": ["a"]}, None),
    ("points-kind", {"kind": "points", "title": "A", "points": ["a", "b", "c"]}, None),
    ("figures-kind", {"kind": "figures", "title": "A", "figures": [{"label": "a", "value": "1"},
                                                                    {"label": "b", "value": "2"}]}, None),
    ("unreadable-visual-on-compare", {"kind": "compare", "title": "A", "visual": "x",
                                      "left": {"label": "L", "points": ["x"]},
                                      "right": {"label": "R", "points": ["y"]}}, "sides"),
    ("unreadable-visual-on-points", {"kind": "points", "title": "A", "points": ["a"],
                                     "visual": {"hero": {"part": "row", "parts": []}}}, None),
    ("not-a-topic", "x", None),
]


@pytest.mark.parametrize("case, topic, want", RELATION_CASES, ids=[c[0] for c in RELATION_CASES])
def test_5_general_relation_table(case, topic, want):
    relation, is_diagram = _k("general_relation"), _k("general_is_diagram")
    before = copy.deepcopy(topic)
    assert relation(topic) == want
    assert is_diagram(topic) is (want is not None)
    assert topic == before, "the diagram test never changes its topic"


def test_5_general_diagram_ids_of_the_fixture():
    """R-diagram on visual_story.json: borrow-path (a flowing row of four), foundation (a stack of three), first-weeks
    (a grid, three axis labels, four placed parts), opening-day (a group whose first part is a flowing row of two),
    lending (a sides tree), shift-size (a states part, three options) and next-step (a close of three points, no
    visual). house-rules is a points topic, and title, section and end topics never pass."""
    diagram_ids = _k("general_diagram_ids")
    story = GEN.normalize_general(_visual_story())
    got = diagram_ids(story)
    assert isinstance(got, frozenset)
    assert got == frozenset({"borrow-path", "foundation", "first-weeks", "opening-day", "lending", "shift-size",
                             "next-step"})


def test_5_general_diagram_ids_use_general_topic_ids():
    """A topic with no id gets the kit's <kind>-<n> id (general_topic_ids)."""
    diagram_ids = _k("general_diagram_ids")
    story = {"mode": "general", "title": "A", "topics": [
        {"kind": "title", "title": "A"},
        {"kind": "close", "title": "B", "points": ["a", "b"]},
        {"kind": "points", "title": "C", "points": ["a"]},
        {"kind": "points", "id": "flow", "title": "D", "points": ["a"], "visual": {"hero": ROW(N("a"), N("b"))}},
        {"kind": "end"}]}
    ids = _kit_fn("general_topic_ids")(story["topics"])
    assert ids[1] == "close-1"
    assert diagram_ids(story) == frozenset({"close-1", "flow"})


# =====================================================================================================================
# 6. Escaping: every string field is escaped exactly once (Review Focus 5)
# =====================================================================================================================
def _payload(tag):
    return f'<script>x</script>"><img src=x onerror=1>&amp; {tag}'


ESCAPE_FIELDS = ("node-value", "node-label", "node-sub", "node-tag", "row-label", "group-label", "grid-axis",
                 "lane-label")


def _escape_story():
    P = _payload
    node = N(P("node-value"), label=P("node-label"), sub=P("node-sub"), tags=[P("node-tag")])
    group = GROUP(ROW(node, N("Plain"), label=P("row-label")), N("Other"), label=P("group-label"), columns=2)
    grid = GRID([P("grid-axis"), "Week two"], {"label": P("lane-label"), "parts": [N("Train", span=1),
                                                                                    N("Run", span=1)]})
    return _story(VT("esc-group", group, title="Escaped group"), VT("esc-grid", grid, title="Escaped grid"))


def _normalised(section_html):
    return section_html.replace("<wbr>", "").replace(" ", " ").replace("&nbsp;", " ")


@pytest.mark.parametrize("field", ESCAPE_FIELDS)
def test_6_every_visual_string_is_escaped_once(field):
    assert _k("general_visual_ok")(_topic(_escape_story(), "esc-group")["visual"])
    secs = _on(_escape_story())
    tid = "esc-grid" if field in ("grid-axis", "lane-label") else "esc-group"
    sec = secs[tid]
    assert _attr(sec, "data-visual") is not None, f"{tid} must render from its tree"
    flat = _normalised(sec)
    payload = _payload(field)
    assert html.escape(payload) in flat, f"{field}: the escaped payload is missing"
    assert payload not in flat and "<script>" not in flat and "<img" not in flat
    # One escape of the payload's "&amp;" is "&amp;amp;"; a second escape would add another "amp;".
    for double in ("&amp;lt;", "&amp;gt;", "&amp;quot;", "&amp;#x27;", "&amp;amp;amp;"):
        assert double not in flat, f"{field}: {double} is a double escape"


# =====================================================================================================================
# 7. GENERAL_CSS: no colour literal, every rule scoped, the new layout classes and the one-level-fit rule
# =====================================================================================================================
def _css_rules():
    return kinds_tests._rules(_k("GENERAL_CSS"))


def _sq(selector):
    return re.sub(r"\s+", " ", selector).strip()


def test_7_general_css_still_holds_no_colour_literal_and_only_kit_variable_colours():
    kinds_tests.test_10_general_css_holds_no_colour_literal()
    kinds_tests.test_10_every_colour_value_in_general_css_is_a_kit_variable_a_mix_of_them_transparent_or_currentcolor()


def test_7_every_general_css_rule_is_scoped_under_a_general_section():
    for selectors, _, _ in _css_rules():
        for sel in selectors:
            assert any(c.startswith("section[data-topic-kind") for c in kinds_tests._compounds(sel)), sel


@pytest.mark.parametrize("cls", [".hero.vis", ".vrow", ".vgroup", ".vgrid", ".vtick", ".vlane"])
def test_7_general_css_styles_each_new_layout_class(cls):
    pat = re.compile(re.escape(cls) + r"(?![\w-])")
    assert any(pat.search(sel) and "section[data-topic-kind" in sel
               for selectors, _, _ in _css_rules() for sel in selectors), f"no GENERAL_CSS rule styles {cls}"


def test_7_a_flowing_row_draws_its_arrow_in_css_between_parts():
    found = []
    for selectors, decls, _ in _css_rules():
        for sel in selectors:
            if re.search(r"\.vrow\.flow\s*>\s*\*\s*\+\s*\*::before\s*$", sel):
                found.append(dict(decls))
    assert found, "no .vrow.flow > * + *::before rule"
    assert any(d.get("content") in ('"→"', "'→'") and d.get("color") == "var(--green)" for d in found), found


def test_7_the_one_level_fit_rule_resets_zoom_on_a_stack_or_compare_inside_hero_vis():
    """.hero applies zoom:var(--hz,1), and so do .stack and .compare; without this rule a fit applies twice."""
    for inner in (".stack", ".compare"):
        hits = []
        for selectors, decls, _ in _css_rules():
            d = dict(decls)
            for sel in selectors:
                s = _sq(sel).replace(", ", ",")
                if s in (f"section[data-topic-kind] .hero.vis {inner}",
                         "section[data-topic-kind] .hero.vis :is(.stack,.compare)",
                         "section[data-topic-kind] .hero.vis :is(.compare,.stack)"):
                    hits.append(d)
        assert any(d.get("zoom") == "1" and d.get("max-width") == "none" for d in hits), (inner, hits)


# =====================================================================================================================
# 8. Unreadable trees: general_visual_ok is false, the deck builds, the topic is its plain points (Review Focus 2)
# =====================================================================================================================
def _deep(n):
    """A tree *n* levels deep (the hero is level 1): rows of two inside rows, a node at the bottom."""
    part = N("Bottom")
    for _ in range(n - 1):
        part = ROW(part, N("Side"))
    return part


# Exactly 30 parts: the group, five rows and 24 nodes (rows of 5, 5, 5, 5 and 4).
THIRTY = GROUP(*[ROW(*[N(f"Item {r}{c}") for c in range(5)]) for r in range(4)], ROW(*[N(f"Item 4{c}") for c in range(4)]))


BROKEN = [
    ("a-string", "x"),
    ("empty-dict", {}),
    ("unknown-part", {"hero": {"part": "spiral"}}),
    ("empty-row", {"hero": ROW()}),
    ("depth-6", {"hero": _deep(6)}),
    ("row-of-seven", {"hero": ROW(*[N(f"Step {i}") for i in range(7)])}),
    ("node-without-value", {"hero": ROW(N("Sign up"), {"part": "node", "label": "Then"})}),
    ("thirty-one-parts", {"hero": GROUP(*[ROW(*[N(f"Item {r}{c}") for c in range(4)]) for r in range(6)])}),
    ("two-states", {"hero": GROUP(STATES(2), STATES(2))}),
    ("step-inside-a-stepped-part", {"hero": GROUP(ROW(N("Greet", step=1), N("Check out"), step=0), N("Answer", step=2))}),
]


def test_8_the_broken_trees_are_what_their_names_say():
    assert len(GEN.visual_parts(BROKEN[7][1])) == 31
    assert len(GEN.visual_parts({"hero": THIRTY})) == 30
    depth = 0
    part = BROKEN[4][1]["hero"]
    while isinstance(part, dict):
        depth += 1
        part = part["parts"][0] if part.get("parts") else None
    assert depth == 6


@pytest.mark.parametrize("case, visual", BROKEN, ids=[c[0] for c in BROKEN])
def test_8_an_unreadable_tree_renders_as_its_plain_points_byte_for_byte(case, visual):
    ok = _k("general_visual_ok")
    assert ok(copy.deepcopy(visual)) is False
    story = _story({"id": "broken", "title": "A slide whose tree cannot be read", "visual": copy.deepcopy(visual)})
    t = _topic(story, "broken")
    assert t["kind"] == "points" and t["points"], "R-kind and R-plain gave the topic plain points"
    plain = copy.deepcopy(story)
    del _topic(plain, "broken")["visual"]
    served = _deck_sections(story)  # render builds the deck
    assert "broken" in served
    for read in (_deck_sections, _on):
        got, want = read(story)["broken"], read(plain)["broken"]
        assert got == want, f"{case}: the section differs from the plain points topic"
        assert _attr(got, "data-visual") is None
    assert htmlit_deck.check_story(story).errors, f"{case}: check_story reports no error"


def test_8_every_tree_in_visual_story_is_readable():
    ok = _k("general_visual_ok")
    for story in (_visual_story(), GEN.normalize_general(_visual_story())):
        for t in story["topics"]:
            if "visual" in t:
                assert ok(t["visual"]) is True, t.get("id")


BOUNDS_OK = [
    ("row-of-2", {"hero": ROW(N("a"), N("b"))}),
    ("row-of-6", {"hero": ROW(*[N(f"n{i}") for i in range(6)])}),
    ("group-of-1", {"hero": GROUP(N("a"))}),
    ("group-of-8", {"hero": GROUP(*[N(f"n{i}") for i in range(8)])}),
    ("stack-of-2", {"hero": STACK(N("a"), N("b"))}),
    ("stack-of-7", {"hero": STACK(*[N(f"n{i}") for i in range(7)])}),
    ("grid-2-axis-1-lane", {"hero": GRID(["x", "y"], {"parts": [N("a")]})}),
    ("grid-6-axis-5-lanes", {"hero": GRID([f"a{i}" for i in range(6)], *[{"parts": [N(f"n{i}")]} for i in range(5)])}),
    ("depth-4", {"hero": _deep(4)}),
    ("thirty-parts", {"hero": THIRTY}),
    ("one-states", {"hero": GROUP(N("a"), STATES(4, before=[N("b"), N("c"), N("d")]))}),
    ("sides-4-points", {"hero": SIDES(left={"label": "L", "points": ["a", "b", "c", "d"]})}),
    ("five-chips", {"hero": N("a"), "chips": ["a", "b", "c", "d", "e"]}),
    ("a-node-with-a-long-value", {"hero": N("x" * 400)}),  # string lengths stay check errors only
]

BOUNDS_BAD = [
    ("no-hero", {"chips": ["a"]}),
    ("hero-not-a-dict", {"hero": "row"}),
    ("part-not-a-dict", {"hero": ROW(N("a"), "b")}),
    ("value-not-a-string", {"hero": ROW(N("a"), N(7))}),
    ("parts-not-a-list", {"hero": {"part": "row", "parts": "ab"}}),
    ("depth-5", {"hero": _deep(5)}),  # one level past the bound: depth-4 is readable, depth-6 alone cannot pin it
    ("group-of-0", {"hero": GROUP()}),
    ("group-of-9", {"hero": GROUP(*[N(f"n{i}") for i in range(9)])}),
    ("stack-of-1", {"hero": STACK(N("a"))}),
    ("stack-of-8", {"hero": STACK(*[N(f"n{i}") for i in range(8)])}),
    ("grid-1-axis", {"hero": GRID(["x"], {"parts": [N("a")]})}),
    ("grid-7-axis", {"hero": GRID([f"a{i}" for i in range(7)], {"parts": [N("a")]})}),
    ("grid-0-lanes", {"hero": GRID(["x", "y"])}),
    ("grid-6-lanes", {"hero": GRID(["x", "y"], *[{"parts": [N(f"n{i}")]} for i in range(6)])}),
    ("grid-without-axis", {"hero": {"part": "grid", "lanes": [{"parts": [N("a")]}]}}),
    ("sides-0-points", {"hero": SIDES(left={"label": "L", "points": []})}),
    ("sides-5-points", {"hero": SIDES(left={"label": "L", "points": ["a", "b", "c", "d", "e"]})}),
    ("sides-without-right", {"hero": {"part": "sides", "left": {"label": "L", "points": ["a"]}}}),
    ("states-1-option", {"hero": STATES(1)}),
    ("states-5-options", {"hero": STATES(5)}),
    ("states-without-default", {"hero": {k: v for k, v in STATES(2).items() if k != "default"}}),
    ("states-4-before", {"hero": STATES(2, before=[N("a"), N("b"), N("c"), N("d")])}),
    ("six-chips", {"hero": N("a"), "chips": ["a", "b", "c", "d", "e", "f"]}),
]


@pytest.mark.parametrize("case, visual", BOUNDS_OK, ids=[c[0] for c in BOUNDS_OK])
def test_8_a_tree_at_each_bound_is_readable(case, visual):
    assert _k("general_visual_ok")(copy.deepcopy(visual)) is True


@pytest.mark.parametrize("case, visual", BOUNDS_BAD, ids=[c[0] for c in BOUNDS_BAD])
def test_8_a_tree_past_each_bound_is_unreadable(case, visual):
    assert _k("general_visual_ok")(copy.deepcopy(visual)) is False


def test_8_general_visual_ok_never_changes_its_argument():
    ok = _k("general_visual_ok")
    for _, visual in BROKEN + BOUNDS_OK:
        before = copy.deepcopy(visual)
        ok(visual)
        assert visual == before


# =====================================================================================================================
# 10. The parts the renderer can draw are the contract's parts
# =====================================================================================================================
def test_10_general_parts_equal_gen_part_kinds():
    assert _k("GENERAL_PARTS") == GEN.PART_KINDS
