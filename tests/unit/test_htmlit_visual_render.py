"""The renderer core and the diagram test (deck-quality plan, Task A3).

The ``topic_kinds`` kit patch (``scripts/html_it_kit_patches/topic_kinds.py``, TK) gains, inside its ``_BLOCK``:

* ``general_visual_ok(visual)``: the tree is structurally readable at every level (parts known, required fields typed,
  list counts inside the contract's bounds, depth 4 or less, 30 parts or fewer, one ``states`` at most, no step inside
  a stepped part). The kit never imports Tellr, so this is a restatement, and string lengths, ``goto`` targets, id
  uniqueness and URLs stay ``check_story`` errors only.
* ``general_relation(topic)``, ``general_is_diagram(topic)`` and ``general_diagram_ids(story)`` (R-diagram).
* ``render_visual(t, tid) -> (body, paragraphs, panels)``, ``body`` being the ``div.hero.vis`` element (correction 9).
* ``GENERAL_PARTS`` (equal to ``GEN.PART_KINDS``), ``GeneralDeck.visual_topic`` and new ``GENERAL_CSS`` rules.

Task A4 adds the interaction parts (``sides``, ``states``, a node's ``detail``, ``goto`` and ``source``), the
``chips`` row, the ``callout`` and the automatic fit ``general_fit(visual)`` (the section's ``style="--hz:<fit>"``),
tests 11 to 18. A4 deletes A3's guard (``_general_a3_draws``, ruling R-A3-guard), so every visual topic in
``visual_story.json`` now renders from its tree, and test 1 covers all six. Every other case is a small synthetic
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

# Every fixture visual topic, with the relation R-diagram gives it (A4: no topic falls back any more).
FIXTURE_VISUALS = {"borrow-path": "order", "foundation": "layers", "first-weeks": "axis", "opening-day": "order",
                   "lending": "sides", "shift-size": "states"}
# The fixture topics A3 already drew (a stack and a grid); several A3 tests read only these two.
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
    """A name Task A3 or A4 adds to the kit module; a missing one fails this test by name."""
    mod = htmlit_deck.kit()["deck"]
    if not hasattr(mod, name):
        pytest.fail(f"the vendored builder has no {name!r} yet (Tasks A3, A4: scripts/html_it_kit_patches/topic_kinds.py)")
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


def test_0_the_fixture_has_every_visual_topic_this_file_reads():
    topics = {t["id"]: t for t in GEN.normalize_general(_visual_story())["topics"]}
    assert {tid for tid, t in topics.items() if "visual" in t} == set(FIXTURE_VISUALS)
    heroes = {tid: topics[tid]["visual"]["hero"]["part"] for tid in FIXTURE_VISUALS}
    assert heroes == {"borrow-path": "row", "foundation": "stack", "first-weeks": "grid", "opening-day": "group",
                      "lending": "sides", "shift-size": "states"}
    sections = _on(GEN.normalize_general(_visual_story()))
    assert set(FIXTURE_VISUALS) <= set(sections)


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
        if "visual" in t:
            assert relation(t) == FIXTURE_VISUALS[tid]
            assert _attr(secs[tid], "data-visual") == relation(t), tid
            assert _attr(secs[tid], "data-topic-kind") == t["kind"], tid
            assert t["kind"] == ("compare" if tid == "lending" else "points"), tid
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
    and (A4) one style="--hz:<fit>" (whole-slide script aside); .hd, div.links, the caption bar, the notes aside and
    .pnum are byte-equal to the same topic rendered without its visual."""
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
    # A4: the visual section's opening tag also carries the fit (three short nodes in a row: W3 1.20, grown to the
    # range's top 1.80 by A14's rewrite, the supervisor's ruling), exactly once; the plain topic carries none
    # (correction 11).
    fit = f'{_k("general_fit")(_topic(story, "flow-row")["visual"]):.2f}'
    assert fit == "1.80"
    vis_open = no_whole(_opening(vis_html))
    assert vis_open.count(" style=") == 1 and f' style="--hz:{fit}"' in vis_open, vis_open
    assert " style=" not in _opening(plain_html)
    assert vis_open.replace(f' style="--hz:{fit}"', "", 1) == want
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


# =====================================================================================================================
# A4: synthetic stories for the interaction parts, chips and callout (neutral words)
# =====================================================================================================================
def VTV(tid, visual, title=None, **kw):
    """A kind-less topic with a whole visual (hero plus chips or callout)."""
    return {"id": tid, "title": title or f"About {tid.replace('-', ' ')}", "visual": copy.deepcopy(visual), **kw}


RULES_TOPIC = {"kind": "points", "id": "house-rules", "title": "The house rules", "points": ["Borrow up to three tools"]}

SWAP = {"part": "sides", "id": "swap",
        "left": {"label": "Today", "title": "Every home buys its own",
                 "points": ["Each home buys a drill", "Most tools sit unused"]},
        "change": "Share, do not buy",
        "right": {"label": "Next", "title": "Members share",
                  "points": ["One drill serves many homes", "Tools get used every week", "Fewer tools to store"],
                  "detail": "A shared tool is used by many homes in a month, so each one gets more use."}}
PAIR = {"part": "sides", "id": "pair",
        "left": {"label": "Alone", "points": ["Buy a ladder"], "detail": "A ladder used twice a year fills a shed."},
        "right": {"label": "Together", "points": ["Borrow a ladder"]}}
TWIN = GROUP(SIDES(id="first", left={"label": "Before", "points": ["Buy"], "detail": "The first detail."}),
             SIDES(id="second", left={"label": "Before", "points": ["Store"], "detail": "The second detail."}),
             columns=1)
NESTED_SIDES = GROUP(N("Why we share", id="goal", label="Goal"), SIDES(id="inner"), columns=2)
SHIFT = {"part": "states", "id": "shift", "label": "Shift size", "default": "medium",
         "options": [{"key": "small", "label": "Small", "value": "2 volunteers", "sub": "Quiet mornings"},
                     {"key": "medium", "label": "Medium", "value": "3 volunteers", "sub": "Busy evenings"},
                     {"key": "large", "label": "Large", "value": "4 volunteers"}],
         "before": [N("40 members", id="expected", label="Expected", sub="In the first month"),
                    N("Six days a week", id="open-days")]}
CREW = ROW(N("Members arrive", id="arrive"), STATES(2, id="crew"))
EXTRAS = ROW(N("Ask at the desk", id="ask", label="Help", detail="A volunteer shows how each tool works."),
             N("Read the house rules", id="rules-link", goto="house-rules", tone="quiet"),
             N("Read the tool guide", id="guide", sub="Ten short pages",
               source={"label": "Tool guide", "url": "https://example.org/tool-guide"}))
NOTE_VISUAL = {"hero": N("Open in spring", label="Goal"), "chips": ["Free to join", "Open six days"],
               "callout": {"kind": "note", "text": "A member can renew a tool once."}}
ASK_VISUAL = {"hero": ROW(N("Book the room"), N("Train the team")),
              "callout": {"kind": "ask", "label": "Open question", "text": "Which day suits the first opening?"}}
ASK_PLAIN = {"hero": N("Pick a day"), "callout": {"kind": "ask", "text": "Which evening is quietest?"}}
NOTE_LABELLED = {"hero": N("Open in spring"), "chips": ["Free"],
                 "callout": {"kind": "note", "label": "Keep in mind", "text": "The room needs a key."}}

A4_TOPICS = (
    VTV("change-view", {"hero": SWAP}, title="How sharing changes tool use"),
    VTV("pair-view", {"hero": PAIR}, title="One ladder or many"),
    VTV("twin", {"hero": TWIN}, title="Two choices side by side"),
    VTV("nested-sides", {"hero": NESTED_SIDES}, title="Why we share"),
    VTV("shift", {"hero": SHIFT}, title="Pick the size of each shift"),
    VTV("crew", {"hero": CREW}, title="Who runs the desk"),
    VTV("extras", {"hero": EXTRAS}, title="Where members get help"),
    VTV("note", NOTE_VISUAL, title="The goal for spring",
        links=[{"label": "Library rules", "url": "https://example.org/rules"}]),
    VTV("ask", ASK_VISUAL, title="What we do first"),
    VTV("ask-plain", ASK_PLAIN, title="When we open"),
    VTV("note-labelled", NOTE_LABELLED, title="Before we open"),
    RULES_TOPIC,
)
A4_VISUAL_IDS = [t["id"] for t in A4_TOPICS if "visual" in t]


def _a4_story():
    return _story(*A4_TOPICS)


def _sec(section_html):
    return _el(section_html)


def _stage_of(sec):
    stages = [c for c in _kids(sec) if "stage" in _cls(c)]
    assert len(stages) == 1, "one .stage directly under the section"
    return stages[0]


def _hero_vis_of(sec):
    heroes = [c for c in _kids(_stage_of(sec)) if {"hero", "vis"} <= _cls(c)]
    assert len(heroes) == 1, "one .hero.vis directly under .stage"
    return heroes[0]


def _panels_of(sec):
    """{panel id: panel}: every detail panel is a direct child of .stage, after .hero.vis, and none sits elsewhere."""
    kids = _kids(_stage_of(sec))
    hero_at = kids.index(_hero_vis_of(sec))
    panels = [c for c in kids if "detail-panel" in _cls(c)]
    for p in panels:
        assert kids.index(p) > hero_at, "a detail panel follows .hero.vis in .stage"
    anywhere = [d for d in _desc(sec) if d.get("data-detail-panel") is not None]
    assert anywhere == panels, "every detail panel is a direct child of .stage"
    ids = [p.get("data-detail-panel") for p in panels]
    assert len(ids) == len(set(ids)), f"panel ids repeat: {ids}"
    return dict(zip(ids, panels))


def _assert_panel(panel, words):
    """detail()'s markup: div.detail-panel[role=region][aria-hidden=true], a close button first, then the words."""
    assert panel.tag == "div" and _cls(panel) == {"detail-panel"}
    assert panel.get("role") == "region" and panel.get("aria-hidden") == "true"
    close = _kids(panel)[0]
    assert close.tag == "button" and "close" in _cls(close) and close.get("type") == "button"
    assert close.get("data-close-detail") is not None
    assert words in _text(panel)


def _assert_card(card, side, *, cls, b, bid, inspect=None):
    """GeneralDeck._side's card: article, div.label, h2 (empty with no title), one p per point in order, and a
    button.detail-open naming its panel when the side has a detail."""
    assert card.tag == "article" and _cls(card) == cls, (card.tag, sorted(_cls(card)))
    assert card.get("data-b") == b and card.get("data-build-id") == bid
    kids = _kids(card)
    want = ([("div", {"label"}), ("h2", set())] + [("p", set())] * len(side["points"])
            + ([("button", {"detail-open"})] if side.get("detail") else []))
    assert [(k.tag, _cls(k)) for k in kids] == want
    assert kids[0].text_content() == side["label"]
    assert kids[1].text_content() == side.get("title", "")
    assert [k.text_content() for k in kids[2:2 + len(side["points"])]] == side["points"]
    if side.get("detail"):
        btn = kids[-1]
        assert btn.get("type") == "button" and btn.get("data-inspect") == inspect
        assert btn.get("aria-expanded") == "false"


def _shape(el):
    """(tag, classes, own text, hidden) for *el* and everything below it, in document order; attributes aside."""
    return [(d.tag, sorted(_cls(d)), " ".join((d.text or "").replace(" ", " ").split()),
             d.get("hidden") is not None) for d in _desc(el)]


def test_0_the_a4_story_passes_check_story_and_holds_no_deny_list_word():
    story = _a4_story()
    assert htmlit_deck.check_story(story).errors == []
    for s in _strings(story):
        for word in DENY_LIST:
            assert word not in s, f"{word!r} in {s!r}"


def test_0_every_a4_visual_topic_renders_from_its_tree_so_no_test_here_passes_vacuously():
    secs = _deck_sections(_a4_story())
    assert [tid for tid, s in secs.items() if _attr(s, "data-visual") is not None] == A4_VISUAL_IDS
    for tid in A4_VISUAL_IDS:
        hero = _hero_vis_of(_sec(secs[tid]))
        assert not _with(hero, "points"), f"{tid}: .hero.vis holds the points fallback"


# =====================================================================================================================
# 11. sides: the kit's compare markup, the cards from GeneralDeck._side
# =====================================================================================================================
def test_11_sides_with_a_change_is_div_compare_of_three_cards_in_build_order():
    sec = _sec(_on(_a4_story())["change-view"])
    compare = _kids(_hero_vis_of(sec))
    assert len(compare) == 1, ".hero.vis holds the compare only"
    compare = compare[0]
    assert compare.tag == "div" and _cls(compare) == {"compare"}
    left, middle, right = _kids(compare)
    _assert_card(left, SWAP["left"], cls={"step", "compare-card"}, b="0", bid="swap-left")
    assert middle.tag == "article" and _cls(middle) == {"step", "change-card"}
    assert middle.get("data-b") == "1" and middle.get("data-build-id") == "swap-change"
    assert middle.get("hidden") is None
    assert [_vx_text(SWAP["change"])] == [v.text_content() for v in _with(middle, "v")]
    _assert_card(right, SWAP["right"], cls={"step", "compare-card", "future"}, b="2", bid="swap-right",
                 inspect="change-view-swap-right")
    _assert_step_rules(_on(_a4_story())["change-view"])


def test_11_sides_with_no_change_is_compare_two_and_a_hidden_change_card_with_no_build():
    sec = _sec(_on(_a4_story())["pair-view"])
    (compare,) = _kids(_hero_vis_of(sec))
    assert compare.tag == "div" and _cls(compare) == {"compare", "two"}
    left, middle, right = _kids(compare)
    _assert_card(left, PAIR["left"], cls={"step", "compare-card"}, b="0", bid="pair-left",
                 inspect="pair-view-pair-left")
    assert middle.tag == "article" and _cls(middle) == {"change-card"}
    assert middle.get("hidden") is not None
    assert middle.get("data-b") is None and middle.get("data-build-id") is None
    _assert_card(right, PAIR["right"], cls={"step", "compare-card", "future"}, b="1", bid="pair-right")


@pytest.mark.parametrize("tid, hero", [("change-view", SWAP), ("pair-view", PAIR)])
def test_11_sides_markup_has_the_compare_kind_s_shape(tid, hero):
    """One source for the compare markup: the sides tree draws the same elements, classes and words as a compare topic
    with the same sides (build ids and panel ids aside)."""
    plain = _story({"kind": "compare", "id": tid, "title": "Compare",
                    **{k: copy.deepcopy(hero[k]) for k in ("left", "change", "right") if k in hero}})
    plain_compare = next(d for d in _desc(_stage_of(_sec(_on(plain)[tid]))) if "compare" in _cls(d))
    (vis_compare,) = _kids(_hero_vis_of(_sec(_on(_a4_story())[tid])))
    assert _shape(vis_compare) == _shape(plain_compare)


def test_11_a_side_detail_has_its_panel_in_the_stage_after_the_hero():
    sec = _sec(_on(_a4_story())["change-view"])
    panels = _panels_of(sec)
    assert list(panels) == ["change-view-swap-right"]
    _assert_panel(panels["change-view-swap-right"], SWAP["right"]["detail"])
    triggers = [d for d in _desc(sec) if d.get("data-inspect") is not None]
    assert [t.get("data-inspect") for t in triggers] == ["change-view-swap-right"]


def test_11_two_sides_parts_in_one_visual_never_share_a_panel_id():
    """Correction 12: the panel and data-inspect id is <tid>-<pid>-left / -right."""
    sec = _sec(_on(_a4_story())["twin"])
    panels = _panels_of(sec)
    assert list(panels) == ["twin-first-left", "twin-second-left"]
    _assert_panel(panels["twin-first-left"], "The first detail.")
    _assert_panel(panels["twin-second-left"], "The second detail.")
    triggers = [d.get("data-inspect") for d in _desc(sec) if d.get("data-inspect") is not None]
    assert triggers == ["twin-first-left", "twin-second-left"]
    compares = [d for d in _desc(_hero_vis_of(sec)) if "compare" in _cls(d)]
    assert len(compares) == 2


def test_11_sides_inside_a_group_is_one_step_and_its_cards_take_no_build():
    story = _a4_story()
    html_ = _on(story)["nested-sides"]
    _assert_step_rules(html_)
    hero = _topic(story, "nested-sides")["visual"]["hero"]
    assert _step_table(html_) == [("0", "goal"), ("1", "inner")]
    sec = _sec(html_)
    inner = next(s for s in _steps(_hero_vis_of(sec)) if s.get("data-build-id") == "inner")
    compares = [d for d in _desc(inner) if "compare" in _cls(d)]
    assert len(compares) == 1, "the sides part's .compare is the step or inside it"
    cards = [d for d in _desc(compares[0]) if d.tag == "article"]
    assert len(cards) == 3 and all(c.get("data-b") is None for c in cards)
    assert [p.text_content() for p in _desc(compares[0]) if p.tag == "p"] == \
        hero["parts"][1]["left"]["points"] + hero["parts"][1]["right"]["points"]


# =====================================================================================================================
# 12. states: the shell's simulate markup (SHELL:747-761)
# =====================================================================================================================
def _sim_output(sec, sid):
    outs = [d for d in _desc(sec) if d.get("data-sim-output") is not None]
    assert [o.get("data-sim-output") for o in outs] == [sid], "one output per states part, named by its id"
    return outs[0]


def _sim_map(section_html):
    raw = re.findall(r'\sdata-sim-map="([^"]*)"', section_html)
    assert len(raw) == 1, "one data-sim-map"
    return json.loads(html.unescape(raw[0]))


def _sim_controls(sec):
    stage = _stage_of(sec)
    kids = _kids(stage)
    controls = [c for c in kids if "sim-controls" in _cls(c)]
    assert len(controls) == 1, "one .sim-controls, a direct child of .stage"
    anywhere = [d for d in _desc(sec) if "sim-controls" in _cls(d)]
    assert anywhere == controls
    hero_at = kids.index(_hero_vis_of(sec))
    assert kids.index(controls[0]) == hero_at + 1, ".sim-controls follows .hero.vis directly"
    return controls[0]


def test_12_states_draws_the_before_nodes_then_the_output_with_the_simulate_attributes():
    story = _a4_story()
    html_ = _on(story)["shift"]
    sec = _sec(html_)
    hero = _hero_vis_of(sec)
    nodes = _with(hero, "node")
    assert len(nodes) == 3, "two before nodes and the output"
    for el, part in zip(nodes[:2], SHIFT["before"]):
        _assert_node(el, part, step=True)
    out = _sim_output(sec, "shift")
    assert nodes[2] is out, "the output comes after the before nodes"
    assert out.tag == "div" and {"step", "node", "outcome"} <= _cls(out)
    assert out.get("data-sim-default") == "medium"
    assert _step_table(html_) == [("0", "expected"), ("1", "open-days"), ("2", "shift-out")]
    _assert_step_rules(html_)
    fields = [d for d in _desc(out) if d.get("data-sim-field") is not None]
    assert [(f.tag, _cls(f), f.get("data-sim-field")) for f in fields] == [("span", {"v"}, "v"), ("span", {"s"}, "s")]
    assert _text(fields[0]) == "3 volunteers" and _text(fields[1]) == "Busy evenings"
    assert _sim_map(html_) == {"small": {"v": "2 volunteers", "s": "Quiet mornings"},
                               "medium": {"v": "3 volunteers", "s": "Busy evenings"},
                               "large": {"v": "4 volunteers", "s": ""}}


def test_12_states_controls_are_one_button_per_option_with_only_the_default_pressed():
    sec = _sec(_on(_a4_story())["shift"])
    controls = _sim_controls(sec)
    assert controls.tag == "div" and _cls(controls) == {"sim-controls"}
    assert controls.get("role") == "group" and controls.get("aria-label") == "Choose Shift size"
    kids = _kids(controls)
    assert kids[0].tag == "span" and _cls(kids[0]) == {"sim-label"} and kids[0].text_content() == "Shift size"
    buttons = kids[1:]
    assert [(b.tag, b.get("type"), b.get("data-simulate"), b.get("data-simulate-value"), b.get("aria-pressed"),
             b.text_content()) for b in buttons] == [
        ("button", "button", "shift", "small", "false", "Small"),
        ("button", "button", "shift", "medium", "true", "Medium"),
        ("button", "button", "shift", "large", "false", "Large")]


def test_12_states_inside_a_row_keeps_its_controls_on_the_stage_and_its_output_takes_no_build():
    story = _a4_story()
    html_ = _on(story)["crew"]
    sec = _sec(html_)
    _assert_step_rules(html_)
    assert _step_table(html_) == [("0", "arrive"), ("1", "crew")]
    out = _sim_output(sec, "crew")
    assert out.get("data-b") is None and "step" not in _cls(out)
    assert out.get("data-sim-default") == "small"
    buttons = [b for b in _kids(_sim_controls(sec)) if b.tag == "button"]
    assert [(b.get("data-simulate"), b.get("data-simulate-value"), b.get("aria-pressed")) for b in buttons] == [
        ("crew", "small", "true"), ("crew", "medium", "false")]


def test_12_the_fixture_states_topic_draws_its_output_and_controls():
    story = GEN.normalize_general(_visual_story())
    html_ = _on(story)["shift-size"]
    states = _topic(story, "shift-size")["visual"]["hero"]
    sec = _sec(html_)
    out = _sim_output(sec, states["id"])
    assert out.get("data-sim-default") == "medium"
    assert _sim_map(html_) == {o["key"]: {"v": o["value"], "s": o.get("sub", "")} for o in states["options"]}
    buttons = [b for b in _kids(_sim_controls(sec)) if b.tag == "button"]
    assert [(b.get("data-simulate-value"), b.get("aria-pressed")) for b in buttons] == [
        ("small", "false"), ("medium", "true"), ("large", "false")]
    assert _step_table(html_) == [("0", states["before"][0]["id"]), ("1", f'{states["id"]}-out')]


# =====================================================================================================================
# 13. A node's detail, goto and source
# =====================================================================================================================
def _node_inner(el):
    inner = _kids(el)
    assert len(inner) == 1 and inner[0].tag == "span" and not _cls(inner[0])
    return _kids(inner[0])


def test_13_a_node_with_detail_is_a_button_with_its_panel_after_the_hero():
    sec = _sec(_on(_a4_story())["extras"])
    ask = next(n for n in _with(_hero_vis_of(sec), "node") if n.get("data-build-id") == "ask")
    assert ask.tag == "button" and ask.get("type") == "button" and {"node", "step"} <= _cls(ask)
    assert ask.get("data-inspect") == "extras-ask" and ask.get("aria-expanded") == "false"
    spans = _node_inner(ask)
    assert [(s.tag, _cls(s)) for s in spans] == [("span", {"k"}), ("span", {"v"}), ("span", {"s"})]
    assert spans[0].text_content() == "Help" and spans[1].text_content() == _vx_text("Ask at the desk")
    panels = _panels_of(sec)
    assert list(panels) == ["extras-ask"]
    _assert_panel(panels["extras-ask"], "A volunteer shows how each tool works.")


def test_13_a_node_with_goto_is_a_button_that_names_its_topic():
    sec = _sec(_on(_a4_story())["extras"])
    link = next(n for n in _with(_hero_vis_of(sec), "node") if n.get("data-build-id") == "rules-link")
    assert link.tag == "button" and link.get("type") == "button" and {"node", "step", "quiet"} <= _cls(link)
    assert link.get("data-goto") == "house-rules"
    assert link.get("data-inspect") is None
    assert _node_inner(link)[1].text_content() == _vx_text("Read the house rules")


def test_13_a_node_with_source_links_it_inside_its_s_line():
    sec = _sec(_on(_a4_story())["extras"])
    guide = next(n for n in _with(_hero_vis_of(sec), "node") if n.get("data-build-id") == "guide")
    assert guide.tag == "div" and {"node", "step"} <= _cls(guide)
    spans = _node_inner(guide)
    assert [(s.tag, _cls(s)) for s in spans] == [("span", {"k"}), ("span", {"v"}), ("span", {"s"})]
    links = [d for d in _desc(guide) if d.tag == "a"]
    assert len(links) == 1
    a = links[0]
    assert a.getparent() is spans[2] or spans[2] in a.iterancestors(), "the link sits inside the .s line"
    assert a.get("href") == "https://example.org/tool-guide"
    assert a.get("target") == "_blank" and a.get("rel") == "noopener"
    assert "Tool guide" in _text(a)
    assert "Ten short pages" in _text(spans[2]), "the sub stays on the .s line"


def test_13_every_inspect_and_goto_trigger_in_a_visual_topic_is_a_button():
    found = 0
    for story in (_a4_story(), GEN.normalize_general(_visual_story())):
        for tid, s in _on(story).items():
            if _attr(s, "data-visual") is None:
                continue
            for d in _desc(_sec(s)):
                if d.get("data-inspect") is not None or d.get("data-goto") is not None:
                    found += 1
                    assert d.tag == "button" and d.get("type") == "button", (tid, d.tag, d.get("type"))
    assert found >= 8, f"only {found} triggers drawn"


# =====================================================================================================================
# 14. chips and callout
# =====================================================================================================================
def _section_shape(sec):
    return [(c.tag, _cls(c)) for c in _kids(sec)]


def _assert_callout(el, *, cls, label, text):
    assert el.tag == "div" and _cls(el) == {"discovery", "one"}
    (callout,) = _kids(el)
    assert callout.tag == "div" and _cls(callout) == {"callout", cls}
    spans = _kids(callout)
    assert [(s.tag, _cls(s)) for s in spans] == [("span", {"lbl"}), ("span", {"q"})]
    assert spans[0].text_content() == label and spans[1].text_content() == text


def test_14_chips_and_a_note_callout_sit_after_the_stage_and_before_the_links():
    story = _a4_story()
    assert "label" not in _topic(story, "note")["visual"]["callout"], "the default label is the renderer's alone"
    sec = _sec(_on(story)["note"])
    assert _section_shape(sec) == [("header", {"hd"}), ("div", {"stage"}), ("div", {"vchips"}),
                                   ("div", {"discovery", "one"}), ("div", {"links"}), ("div", {"captionbar"}),
                                   ("aside", {"notes"}), ("span", {"pnum"})]
    chips = _kids(sec)[2]
    assert [(c.tag, _cls(c), c.text_content()) for c in _kids(chips)] == [
        ("span", {"vchip"}, "Free to join"), ("span", {"vchip"}, "Open six days")]
    _assert_callout(_kids(sec)[3], cls="good-to-know", label="Good to know", text="A member can renew a tool once.")
    assert [a.get("href") for a in _desc(_kids(sec)[4]) if a.tag == "a"] == ["https://example.org/rules"]


def test_14_a_labelled_note_keeps_its_label():
    sec = _sec(_on(_a4_story())["note-labelled"])
    assert [c[1] for c in _section_shape(sec)][1:4] == [{"stage"}, {"vchips"}, {"discovery", "one"}]
    _assert_callout(_kids(sec)[3], cls="good-to-know", label="Keep in mind", text="The room needs a key.")


def test_14_an_ask_callout_is_worth_confirming_with_its_label_or_the_kit_s_words():
    secs = _on(_a4_story())
    sec = _sec(secs["ask"])
    assert _section_shape(sec)[1:4] == [("div", {"stage"}), ("div", {"discovery", "one"}), ("div", {"links"})]
    _assert_callout(_kids(sec)[2], cls="worth-confirming", label="Open question",
                    text="Which day suits the first opening?")
    sec = _sec(secs["ask-plain"])
    _assert_callout(_kids(sec)[2], cls="worth-confirming", label="Worth confirming", text="Which evening is quietest?")
    assert not [d for d in _desc(sec) if "vchips" in _cls(d)], "no chips row with no chips"


@pytest.mark.parametrize("cls", [".vchips", ".vchip"])
def test_14_general_css_styles_the_chips_row(cls):
    pat = re.compile(re.escape(cls) + r"(?![\w-])")
    assert any(pat.search(sel) and "section[data-topic-kind" in sel
               for selectors, _, _ in _css_rules() for sel in selectors), f"no GENERAL_CSS rule styles {cls}"


# =====================================================================================================================
# 15. The automatic fit: general_fit(visual) and the section's style="--hz:<fit>"
# =====================================================================================================================
def _nodes(n, prefix="n"):
    return [N(f"{prefix}{i}") for i in range(n)]


# (case, visual, fit). W by width {1: 1.35, 2: 1.30, 3: 1.20, 4: 1.05, 5: 0.95, 6: 0.88}, H by height {1: 1.35,
# 2: 1.25, 3: 1.10, 4: 1.00, 5: 0.92, 6: 0.85}; fit = min(W, H) less 0.05 with chips or a callout, in 0.80..1.40.
# A14 (Addendum A5): a short hero then grows by 0.01 while its estimated height stays inside GENERAL_FIT_FILL (62%)
# of the room. A14 rewrite (the supervisor's ruling): the growth may pass W, to the range's top 1.80, while every word
# stays whole in its box and the biggest words stay under the 48 px headline. So a short hero of one-word nodes reaches
# 1.80 ("grows to the top"), and a taller one stops on the way ("grows to the fill").
FIT_CASES = [
    ("lone-node", {"hero": N("a")}, 1.80),                                       # W1 H1 1.35, grows to the top
    ("row-of-2", {"hero": ROW(*_nodes(2))}, 1.80),                               # W2 1.30, grows to the top
    ("row-of-3", {"hero": ROW(*_nodes(3))}, 1.80),                               # W3 1.20, grows to the top
    ("row-of-4", {"hero": ROW(*_nodes(4))}, 1.80),                               # W4 1.05, grows to the top
    ("row-of-5", {"hero": ROW(*_nodes(5))}, 1.80),                               # W5 0.95, grows to the top
    ("row-of-6", {"hero": ROW(*_nodes(6))}, 1.70),                               # W6 0.88, grows till a word breaks
    ("plain-row-of-4", {"hero": ROW(*_nodes(4), flow=False)}, 1.80),
    ("stack-of-2", {"hero": STACK(*_nodes(2))}, 1.80),                           # H2 1.25, grows to the top
    ("stack-of-3", {"hero": STACK(*_nodes(3))}, 1.80),                           # H3 1.10, grows to the top
    ("stack-of-4", {"hero": STACK(*_nodes(4))}, 1.42),                           # H4 1.00, grows to the fill
    ("stack-of-5", {"hero": STACK(*_nodes(5))}, 1.12),                           # H5 0.92, grows to the fill
    ("stack-of-6", {"hero": STACK(*_nodes(6))}, 0.93),                           # H6 0.85, grows to the fill
    ("stack-of-7", {"hero": STACK(*_nodes(7))}, 0.85),                           # height 7 reads as 6, no room
    ("grid-2-axis-1-lane", {"hero": GRID(["x", "y"], {"parts": [N("a")]})}, 1.80),  # W2, H 1 + 1, grows to the top
    ("grid-3-axis-2-lanes", {"hero": GRID(["x", "y", "z"], {"parts": [N("a")]}, {"parts": [N("b")]})}, 1.68),
    ("grid-6-axis-5-lanes", {"hero": GRID([f"a{i}" for i in range(6)],
                                          *[{"parts": [N(f"n{i}")]} for i in range(5)])}, 0.85),  # W6 0.88, H6 0.85
    ("group-2-columns-4-parts", {"hero": GROUP(*_nodes(4), columns=2)}, 1.62),   # W2, two rows, grows to the fill
    ("group-1-column-3-parts", {"hero": GROUP(*_nodes(3), columns=1)}, 1.11),    # W1, three rows, grows to the fill
    ("group-4-columns-4-parts", {"hero": GROUP(*_nodes(4), columns=4)}, 1.80),   # W4, one row, grows to the top
    ("stack-holding-a-row-of-5", {"hero": STACK(N("a"), ROW(*_nodes(5)), N("b"))}, 1.67),  # W5 anywhere, H3, the fill
    ("row-holding-a-stack-of-4", {"hero": ROW(STACK(*_nodes(4)), N("a"))}, 1.42),          # W2, H4, grows to the fill
    ("lone-node-with-chips", {"hero": N("a"), "chips": ["One", "Two"]}, 1.80),
    ("row-of-3-with-a-callout", {"hero": ROW(*_nodes(3)), "callout": {"kind": "note", "text": "A note."}}, 1.80),
    ("row-of-4-with-chips", {"hero": ROW(*_nodes(4)), "chips": ["One"]}, 1.80),
    ("stack-of-7-chips-and-callout-once", {"hero": STACK(*_nodes(7)), "chips": ["One"],
                                           "callout": {"kind": "ask", "text": "A question?"}}, 0.80),  # the floor
]


@pytest.mark.parametrize("case, visual, want", FIT_CASES, ids=[c[0] for c in FIT_CASES])
def test_15_general_fit_follows_the_table(case, visual, want):
    fit = _k("general_fit")
    before = copy.deepcopy(visual)
    got = fit(visual)
    assert isinstance(got, float)
    assert got == pytest.approx(want, abs=1e-9), (case, got)
    assert round(got, 2) == got, "two decimals"
    assert 0.80 <= got <= 1.80  # A14 ruling: a short hero may grow to 1.80
    assert visual == before, "general_fit never changes its argument"


@pytest.mark.parametrize("case, visual, want", FIT_CASES, ids=[c[0] for c in FIT_CASES])
def test_15_the_section_opening_carries_the_fit_with_two_decimals(case, visual, want):
    story = _story(VTV("fit", visual, title="A slide to fit"))
    for read in (_on, _deck_sections):
        sec = read(story)["fit"]
        assert _attr(sec, "data-visual") is not None, case
        assert _opening(sec).count(" style=") == 1, _opening(sec)
        assert _attr(sec, "style") == f"--hz:{want:.2f}", (case, _attr(sec, "style"))


def test_15_a_topic_outside_visual_topic_keeps_no_style():
    """Correction 11: only visual_topic passes a fit; every other section's opening has no style at all."""
    story = _story(*PARTS_STORY_TOPICS,
                   {"kind": "compare", "id": "plain-compare", "title": "Two ways",
                    "left": {"label": "Today", "points": ["Buy"]}, "right": {"label": "Next", "points": ["Share"]}},
                   {"kind": "close", "id": "plain-close", "title": "Next", "points": ["Book", "Train", "Open"]},
                   {"id": "broken", "title": "A tree that cannot be read", "visual": {"hero": ROW()}})
    for read in (_on, _deck_sections):
        secs = read(story)
        plain = [tid for tid, s in secs.items() if _attr(s, "data-visual") is None]
        assert {"opening", "house-rules", "plain-compare", "plain-close", "broken", "thanks"} <= set(plain)
        for tid in plain:
            assert " style=" not in _opening(secs[tid]), tid
        for tid in PARTS_RELATIONS:
            assert _attr(secs[tid], "style") == f'--hz:{_k("general_fit")(_topic(story, tid)["visual"]):.2f}', tid


# =====================================================================================================================
# 16. Every part in visual_story.json renders (no fallback)
# =====================================================================================================================
def test_16_every_fixture_visual_topic_renders_from_its_tree_with_its_fit():
    fit = _k("general_fit")
    story = GEN.normalize_general(_visual_story())
    secs = _deck_sections(story)
    for tid, relation in FIXTURE_VISUALS.items():
        html_ = secs[tid]
        assert _attr(html_, "data-visual") == relation, tid
        assert _attr(html_, "data-visual") != "none"
        hero = _hero_vis_of(_sec(html_))
        assert not [d for d in _desc(hero) if {"icard", "points"} <= _cls(d)], f"{tid}: .hero.vis holds .icard.points"
        want = fit(_topic(story, tid)["visual"])
        assert 0.80 <= want <= 1.80  # A14 ruling: a short hero may grow to 1.80
        assert _attr(html_, "style") == f"--hz:{want:.2f}", tid


def test_16_the_fixture_s_interaction_parts_chips_and_callout_render():
    story = GEN.normalize_general(_visual_story())
    secs = _on(story)
    # borrow-path: a source link, a detail button and panel, two chips and a note callout.
    t = _topic(story, "borrow-path")
    sec = _sec(secs["borrow-path"])
    last = next(p for p in t["visual"]["hero"]["parts"] if "detail" in p)
    triggers = [d for d in _desc(sec) if d.get("data-inspect") is not None]
    assert [(d.tag, d.get("data-inspect")) for d in triggers] == [("button", f"borrow-path-{last['id']}")]
    _assert_panel(_panels_of(sec)[f"borrow-path-{last['id']}"], last["detail"])
    assert [a.get("href") for a in _desc(_hero_vis_of(sec)) if a.tag == "a"] == ["https://example.org/library-rules"]
    shape = _section_shape(sec)
    assert shape[1:5] == [("div", {"stage"}), ("div", {"vchips"}), ("div", {"discovery", "one"}), ("div", {"links"})]
    assert [c.text_content() for c in _kids(_kids(sec)[2])] == t["visual"]["chips"]
    _assert_callout(_kids(sec)[3], cls="good-to-know", label="Good to know", text=t["visual"]["callout"]["text"])
    # opening-day: a node that jumps to the house rules.
    gotos = [d for d in _desc(_sec(secs["opening-day"])) if d.get("data-goto") is not None]
    assert [(g.tag, g.get("data-goto")) for g in gotos] == [("button", "house-rules")]
    # lending: the right side's detail panel.
    sides = _topic(story, "lending")["visual"]["hero"]
    assert list(_panels_of(_sec(secs["lending"]))) == [f"lending-{sides['id']}-right"]


# A14 (Addendum A5, the review's minor): the fit reads the headline. A tall group, whose height already lowers its
# fit under the table, gets a lower fit still when its title wraps to two lines, since the second line takes room.
_TALL_GROUP = {"hero": GROUP(*[N("Train the next group of desk volunteers", label=f"Week {n}",
                                 sub="Two evenings, with a lead volunteer on hand") for n in range(1, 7)], columns=2)}
_ONE_LINE = "How the desk team trains"
_TWO_LINES = "How the desk team trains, step by step, as the town council asked us to show it to the room"


def test_16_a_tall_group_gets_a_lower_fit_under_a_two_line_title_than_under_a_one_line_one():
    mod = htmlit_deck.kit()["deck"]
    fit, lines = _k("general_fit"), mod._general_lines
    em, px, width, _ = mod.GENERAL_FIT_HEADLINE
    assert (lines(_ONE_LINE, em, px, width), lines(_TWO_LINES, em, px, width)) == (1, 2), "the titles' line counts"
    before = copy.deepcopy(_TALL_GROUP)
    one, two = fit(_TALL_GROUP, _ONE_LINE), fit(_TALL_GROUP, _TWO_LINES)
    table = min(mod.GENERAL_FIT_W[2], mod.GENERAL_FIT_H[3])
    assert one < table, f"the group is tall: its height lowers its fit under the table's {table}: {one}"
    assert mod.GENERAL_FIT_RANGE[0] <= two < one, f"a two-line title lowers the fit: {one} -> {two}"
    assert fit(_TALL_GROUP) == one, "no title reads as a one-line title"
    assert _TALL_GROUP == before, "general_fit never changes its argument"


# A14 re-review (the supervisor's ruling: a short hero grows past W, but its biggest words stay smaller than the 48 px
# headline). The sizes are read from the kit's own CSS (the template copy), so the fit's table cannot drift from what
# the browser draws. With today's sizes the bound is met with room to spare (a node's 24 px value at 1.80 is 43 px; a
# sides hero stops at 1.42 on its 250 px floor), so the last block raises a size to make the bound the one that stops.
_TEMPLATE = REPO / "tests/unit/fixtures/htmlit_general/template-present-deck.html"


def _css_px(rule):
    m = re.search(r"(?m)^" + re.escape(rule) + r"\{[^}]*?font-size:(\d+)px", _TEMPLATE.read_text())
    assert m, f"the template has no {rule!r} font size"
    return int(m.group(1))


def test_16_a_hero_s_biggest_words_stay_under_the_48_px_headline(monkeypatch):
    mod = htmlit_deck.kit()["deck"]
    fit, title_px = _k("general_fit"), mod._general_title_px
    head, node, side = _css_px("h1"), _css_px(".node .v"), _css_px(".compare-card h2")
    assert (head, node, side) == (48, 24, 32), "the kit's headline, node value and side title sizes"
    assert mod.GENERAL_FIT_HEADLINE[1] == head
    assert mod.GENERAL_FIT_TITLE == {"node": node, "states": node, "sides": side}
    trees = (N("a"), STATES(), SIDES(), ROW(N("a"), SIDES()), GROUP(ROW(N("a"), N("b"))), STACK(N("a"), N("b")))
    assert [title_px(p) for p in trees] == [24, 24, 32, 32, 24, 24], "a tree's biggest words are its biggest part's"
    css = {"node": node, "states": node, "sides": side}
    story = GEN.normalize_general(_visual_story())
    visuals = [(c, v) for c, v, _ in FIT_CASES] + [(tid, _topic(story, tid)["visual"]) for tid in FIXTURE_VISUALS]
    for case, visual in visuals:
        big = max(css.get(p.get("part"), 0) for p in GEN.visual_parts(visual))
        assert big and fit(visual) * big < head, (case, fit(visual), big)
    # The bound is the one that stops: a node value of 35 px may grow only to 1.37 (35 x 1.38 is past 48), and a side
    # title of 35 px stops a sides hero there too, under the 1.42 its height alone allows.
    assert (fit({"hero": N("a")}), fit({"hero": SIDES()})) == (1.80, 1.42), "the fits the title bound must lower"
    monkeypatch.setitem(mod.GENERAL_FIT_TITLE, "node", 35)
    monkeypatch.setitem(mod.GENERAL_FIT_TITLE, "sides", 35)
    assert fit({"hero": N("a")}) == 1.37, "a lone node's words stay under the headline"
    assert fit({"hero": SIDES()}) == 1.37, "a sides hero's titles stay under the headline"


# =====================================================================================================================
# 17. Escaping of the A4 fields: each payload escaped exactly once (Review Focus 5)
# =====================================================================================================================
SOURCE_URL = "https://example.org/guide?q=" + _payload("source-url")


def _escape_a4_story():
    P = _payload
    states = {"part": "states", "id": "esc-states", "label": P("states-label"), "default": "one",
              "options": [{"key": "one", "label": P("option-label"), "value": P("option-value"),
                           "sub": P("option-sub")},
                          {"key": "two", "label": "Two", "value": P("other-value")}]}
    guide = N("Read the guide", id="guide", source={"label": P("source-label"), "url": SOURCE_URL})
    helper = N("Ask at the desk", id="helper", detail=P("node-detail"))
    sides = {"part": "sides", "id": "esc-sides", "change": P("side-change"),
             "left": {"label": P("side-label"), "title": P("side-title"), "points": [P("side-point")],
                      "detail": P("side-detail")},
             "right": {"label": "Next", "points": ["Members share"]}}
    one = {"hero": GROUP(states, guide, helper, columns=3), "chips": [P("chip")],
           "callout": {"kind": "ask", "label": P("callout-label"), "text": P("callout-text")}}
    note = {"hero": N("Plain"), "callout": {"kind": "note", "text": P("note-text")}}
    return _story(VTV("esc-one", one, title="Escaped states"), VTV("esc-sides", {"hero": sides}, title="Escaped sides"),
                  VTV("esc-note", note, title="Escaped note"))


ESCAPE_A4_FIELDS = {
    "states-label": "esc-one", "option-label": "esc-one", "option-value": "esc-one", "option-sub": "esc-one",
    "chip": "esc-one", "callout-label": "esc-one", "callout-text": "esc-one", "source-label": "esc-one",
    "source-url": "esc-one", "node-detail": "esc-one", "side-label": "esc-sides", "side-title": "esc-sides",
    "side-point": "esc-sides", "side-detail": "esc-sides", "side-change": "esc-sides", "note-text": "esc-note"}


def _assert_escaped_once(section_html, value, field):
    flat = _normalised(section_html)
    assert html.escape(value) in flat, f"{field}: the escaped payload is missing"
    assert value not in flat and "<script>" not in flat and "<img" not in flat
    for double in ("&amp;lt;", "&amp;gt;", "&amp;quot;", "&amp;#x27;", "&amp;amp;amp;"):
        assert double not in flat, f"{field}: {double} is a double escape"


@pytest.mark.parametrize("field", list(ESCAPE_A4_FIELDS))
def test_17_every_a4_string_is_escaped_once(field):
    tid = ESCAPE_A4_FIELDS[field]
    sec = _on(_escape_a4_story())[tid]
    assert _attr(sec, "data-visual") is not None, f"{tid} must render from its tree"
    _assert_escaped_once(sec, SOURCE_URL if field == "source-url" else _payload(field), field)


def test_17_the_escaped_words_land_in_their_own_elements():
    """The payloads are text, never markup: each element holds its words once unescaped."""
    P = _payload
    secs = _on(_escape_a4_story())
    sec = _sec(secs["esc-one"])
    controls = _sim_controls(sec)
    assert controls.get("aria-label") == "Choose " + P("states-label")
    assert _kids(controls)[0].text_content() == P("states-label")
    assert [b.text_content() for b in _kids(controls)[1:]] == [P("option-label"), "Two"]
    out = _sim_output(sec, "esc-states")
    fields = {f.get("data-sim-field"): f for f in _desc(out) if f.get("data-sim-field")}
    assert _text(fields["v"]) == " ".join(P("option-value").split())
    assert _text(fields["s"]) == " ".join(P("option-sub").split())
    assert [c.text_content() for c in _desc(sec) if "vchip" in _cls(c)] == [P("chip")]
    lbl = next(d for d in _desc(sec) if "lbl" in _cls(d))
    assert lbl.text_content() == P("callout-label")
    a = next(d for d in _desc(_hero_vis_of(sec)) if d.tag == "a")
    assert a.get("href") == SOURCE_URL and P("source-label") in a.text_content()
    side = _sec(secs["esc-sides"])
    assert [p.text_content() for p in _desc(side) if p.tag == "p" and "compare-card" in _cls(p.getparent())] == \
        [P("side-point"), "Members share"]


def test_17_the_sim_map_is_escaped_once_and_parses_back_to_the_option_words():
    P = _payload
    html_ = _on(_escape_a4_story())["esc-one"]
    assert _sim_map(html_) == {"one": {"v": P("option-value"), "s": P("option-sub")},
                               "two": {"v": P("other-value"), "s": ""}}
    raw = re.findall(r'\sdata-sim-map="([^"]*)"', html_)[0]
    assert "&amp;quot;" not in raw and "&amp;lt;" not in raw and "<" not in raw


# =====================================================================================================================
# 18. A part id that repeats a sides or states build id is a check error (supervisor ruling, Addendum A2)
# =====================================================================================================================
CLASH_CASES = [
    ("sides-left", GROUP(SIDES(id="swap"), N("A note", id="swap-left")), "swap-left"),
    ("sides-change", GROUP(SIDES(id="swap", change="Share"), N("A note", id="swap-change")), "swap-change"),
    ("sides-right", GROUP(N("A note", id="swap-right"), SIDES(id="swap")), "swap-right"),
    ("states-out", GROUP(STATES(2, id="shift"), N("A note", id="shift-out")), "shift-out"),
    ("states-out-on-a-before-node", STATES(2, id="shift", before=[N("A note", id="shift-out")]), "shift-out"),
    ("sides-filled-id", GROUP(SIDES(), N("A note", id="sides-1-left")), "sides-1-left"),
    ("sides-right-deeper", GROUP(ROW(N("x"), N("y", id="pair-right")), SIDES(id="pair")), "pair-right"),
]
CLEAN_CASES = [
    ("sides-other-id", GROUP(SIDES(id="swap"), N("A note", id="swap-later"))),
    ("states-other-id", GROUP(STATES(2, id="shift"), N("A note", id="shift-output"))),
    ("states-left-is-no-build-id", GROUP(STATES(2, id="shift"), N("A note", id="shift-left"))),
    ("sides-out-is-no-build-id", GROUP(SIDES(id="swap"), N("A note", id="swap-out"))),
]


def _clash_story(hero):
    return _story(VT("clash", hero, title="A slide with a clash"), RULES_TOPIC)


@pytest.mark.parametrize("case, hero, clash", CLASH_CASES, ids=[c[0] for c in CLASH_CASES])
def test_18_a_part_id_equal_to_a_build_id_is_a_check_error(case, hero, clash):
    story = _clash_story(hero)
    ids = [p.get("id") for p in GEN.visual_parts(_topic(story, "clash")["visual"])]
    assert clash in ids and len(ids) == len(set(ids)), "the clash is not a plain repeated id"
    errors = htmlit_deck.check_story(story).errors
    hits = [e for e in errors if e.startswith(("topics[1].visual", "topics/1/visual")) and clash in e]
    assert hits, f"{case}: no topics[1].visual error names {clash!r}; got {errors}"


@pytest.mark.parametrize("case, hero", CLEAN_CASES, ids=[c[0] for c in CLEAN_CASES])
def test_18_a_visual_without_the_clash_passes(case, hero):
    assert htmlit_deck.check_story(_clash_story(hero)).errors == []


# =====================================================================================================================
# 19. A4 review: a trigger never holds a link, and a stack layer's trigger is a button
# =====================================================================================================================
GUIDE = {"label": "Tool guide", "url": "https://example.org/tool-guide"}
TRIGGER_SOURCE_CASES = [
    ("detail-and-source", N("Ask at the desk", id="ask", detail="A volunteer shows each tool.", source=dict(GUIDE)),
     "detail"),
    ("goto-and-source", N("Read the rules", id="rules", goto="house-rules", source=dict(GUIDE)), "goto"),
]


@pytest.mark.parametrize("case, node, key", TRIGGER_SOURCE_CASES, ids=[c[0] for c in TRIGGER_SOURCE_CASES])
def test_19_a_node_with_a_source_and_a_detail_or_goto_is_a_check_error(case, node, key):
    story = _story(VT("both", ROW(N("Join"), node), title="Borrow a tool"), RULES_TOPIC)
    errors = htmlit_deck.check_story(story).errors
    hits = [e for e in errors if e.startswith(("topics[1].visual", "topics/1/visual")) and "'source'" in e
            and f"'{key}'" in e]
    assert hits, f"{case}: no topics[1].visual error names 'source' and {key!r}; got {errors}"


@pytest.mark.parametrize("case, node, key", TRIGGER_SOURCE_CASES, ids=[c[0] for c in TRIGGER_SOURCE_CASES])
def test_19_a_stored_trigger_with_a_source_holds_no_link(case, node, key):
    """A tree the check refuses can still arrive from a stored story; its trigger button shows the source's label as
    plain words, never a link inside the button (no interactive content inside a button)."""
    story = _story(VT("both", ROW(N("Join"), node), title="Borrow a tool"), RULES_TOPIC)
    sec = _sec(_on(story)["both"])
    (btn,) = [n for n in _with(_hero_vis_of(sec), "node") if n.get("data-build-id") == node["id"]]
    assert btn.tag == "button" and btn.get("type") == "button"
    assert not [d for d in _desc(btn) if d.tag == "a"], "a link sits inside a trigger button"
    assert "Tool guide" in _text(_node_inner(btn)[2])


def test_19_a_stack_layer_with_a_detail_or_goto_is_a_layer_button():
    hero = STACK(N("Tools", id="tools", label="Tools", detail="Drills, saws and ladders."),
                 N("Rules", id="rules", label="Rules", goto="house-rules"), N("Members", id="members", label="Members"))
    story = _story(VT("layers", hero, title="What the library holds"), RULES_TOPIC)
    assert htmlit_deck.check_story(story).errors == []
    sec = _sec(_on(story)["layers"])
    layers = {d.get("data-build-id"): d for d in _desc(_hero_vis_of(sec)) if "layer" in _cls(d)}
    tools, rules, members = layers["tools"], layers["rules"], layers["members"]
    assert tools.tag == "button" and tools.get("type") == "button" and tools.get("aria-expanded") == "false"
    assert tools.get("data-inspect") == "layers-tools"
    assert rules.tag == "button" and rules.get("type") == "button" and rules.get("data-goto") == "house-rules"
    assert rules.get("aria-expanded") is None and rules.get("data-inspect") is None
    assert members.tag == "div" and members.get("data-inspect") is None and members.get("data-goto") is None
    assert [(c.tag, _cls(c)) for c in _kids(tools)] == [("span", {"ln"}), ("span", {"lp"})]
    panels = _panels_of(sec)
    assert list(panels) == ["layers-tools"]
    _assert_panel(panels["layers-tools"], "Drills, saws and ladders.")
