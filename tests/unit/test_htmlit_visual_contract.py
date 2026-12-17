"""The visual contract in the general story (deck-quality plan, Task A2).

A content topic may carry an optional ``visual`` tree of the kit's own parts. ``src.services.htmlit_general`` (GEN)
states it and checks it:

* ``GENERAL_SCHEMA`` gains the topic property ``visual`` (``{"$ref": "#/$defs/visual"}``, appended last, with no
  ``allOf`` entry) and a root ``$defs`` (appended last), taken from ``VISUAL_SCHEMA["$defs"]``. It stays a valid Draft
  2020-12 schema (plan corrections 6 and 7).
* ``PART_KINDS`` names the parts. ``visual_parts(visual)`` lists every part dict in preorder (a ``sides`` part's two
  sides and a grid's lanes are not parts; the parts inside a lane are). ``visual_signature(topic)`` is JSON of
  ``part``, ``id`` and nesting only. ``prompt_schema(visuals=...)`` gives today's schema when ``visuals`` is false.
* ``check_general_story`` adds what a schema cannot state: depth, total parts, one ``states``, unique ids, step
  nesting, ``states.default``, grid spans, ``goto`` targets and ``goto`` with ``detail``.
* ``normalize_general`` gives a kind-less visual topic ``kind: "points"`` (R-kind), re-derives ``points`` from the
  tree on every ``points`` topic with a ``visual`` (R-plain, correction 4), and fills part and lane ids.

Every GEN name is looked up inside its test (``_need``), so a missing name fails that test alone, with its own reason.
Test 1 is a plain assertion, not an xfail (correction 3). No test expects a raw kind-less visual topic to pass
(correction 8).

``visual_story.json`` carries a top-level ``"request"`` string read only by these tests. The root schema allows extra
keys and ``check_story`` passes a story that carries it (checked at ``c32b499d``), so the tests check the fixture with
the field in place, as a stored story would carry it.
"""
from __future__ import annotations

import copy
import html
import json
import pathlib
import re

import jsonschema
import pytest

from src.services import htmlit_deck
from src.services import htmlit_general as GEN

REPO = pathlib.Path(__file__).resolve().parents[2]
FIXTURES = REPO / "tests/unit/fixtures/htmlit_general"
VISUAL_STORY = FIXTURES / "visual_story.json"
FROZEN_SCHEMA = FIXTURES / "frozen" / "general_schema.json"

DENY_LIST = ("Databricks", "DoorDash", "Novartis", "Lakebase", "Unity Catalog", "NextGen", "BR ", "Integra",
             "EventForge", "Solution Builder", "GMR")

ID_FORM = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")


@pytest.fixture(autouse=True)
def _fresh_cache():
    htmlit_deck.clear_build_cache()
    yield
    htmlit_deck.clear_build_cache()


def _need(name):
    if not hasattr(GEN, name):
        pytest.fail(f"src.services.htmlit_general has no {name!r} yet (Task A2)")
    return getattr(GEN, name)


def _visual_story():
    return json.loads(VISUAL_STORY.read_text(encoding="utf-8"))


def _strings(value):
    if isinstance(value, dict):
        return [s for v in value.values() for s in _strings(v)]
    if isinstance(value, list):
        return [s for v in value for s in _strings(v)]
    return [value] if isinstance(value, str) else []


def _walk_parts(part):
    """Preorder over a hand-written tree, for building expectations (sides and lanes are not parts)."""
    if not isinstance(part, dict):
        return []
    out = [part]
    for child in part.get("parts") or []:
        out += _walk_parts(child)
    for lane in part.get("lanes") or []:
        for child in lane.get("parts") or []:
            out += _walk_parts(child)
    for child in part.get("before") or []:
        out += _walk_parts(child)
    return out


def N(value, **kw):
    return {"part": "node", "value": value, **kw}


def ROW(*parts, **kw):
    return {"part": "row", "parts": list(parts), **kw}


def GROUP(*parts, **kw):
    return {"part": "group", "parts": list(parts), **kw}


# =====================================================================================================================
# 1. visual_story.json passes check_story once normalized (correction 3: a plain assertion at A2)
# =====================================================================================================================
def test_1_visual_story_passes_check_story_once_normalized():
    story = _visual_story()
    normalized = GEN.normalize_general(story)
    assert GEN.check_general_story(normalized) == []
    schema_errors = [f"{'/'.join(map(str, e.absolute_path))}: {e.message}"
                     for e in jsonschema.Draft202012Validator(GEN.GENERAL_SCHEMA).iter_errors(normalized)]
    assert schema_errors == []
    assert htmlit_deck.check_story(normalized, links=True).errors == []


def test_1_the_fixture_uses_every_part_and_every_named_feature():
    """The fixture is what the brief lists: every part at least once, and each named feature (a guard on the fixture
    itself, so a later edit cannot quietly drop a case)."""
    story = _visual_story()
    topics = story["topics"]
    visuals = [t["visual"] for t in topics if "visual" in t]
    parts = [p for v in visuals for p in _walk_parts(v["hero"])]
    kinds = {p["part"] for p in parts}
    assert kinds == {"node", "row", "group", "stack", "grid", "sides", "states"}
    rows = [p for p in parts if p["part"] == "row" and len(p["parts"]) == 4]
    assert rows and sum(1 for c in rows[0]["parts"] if c.get("emphasis")) == 1, "a row of four nodes, one emphasised"
    assert any(p["part"] == "stack" and len(p["parts"]) == 3 for p in parts)
    grid = next(p for p in parts if p["part"] == "grid")
    assert len(grid["axis"]) == 3 and len(grid["lanes"]) == 2
    assert any("span" in c for lane in grid["lanes"] for c in lane["parts"])
    assert any(p["part"] == "group" and p.get("columns") == 2 and any(c["part"] == "row" for c in p["parts"])
               for p in parts)
    states = next(p for p in parts if p["part"] == "states")
    assert len(states["options"]) == 3 and len(states["before"]) == 1
    nodes = [p for p in parts if p["part"] == "node"]
    for field in ("detail", "goto", "source", "tags"):
        assert any(field in n for n in nodes), f"one node with {field!r}"
    assert any(v.get("chips") for v in visuals) and any(v.get("callout") for v in visuals)
    plain = [t for t in topics if t.get("kind") == "points" and "visual" not in t]
    assert plain and not any(isinstance(p, dict) and "goto" in p for t in topics for p in t.get("points") or []
                             if t.get("kind") == "points"), "a plain points topic, and no agenda"
    assert any(t.get("kind") == "close" for t in topics) and any(t.get("kind") == "section" for t in topics)
    content = [t for t in topics if t.get("kind", "points") in ("points", "compare", "figures", "close")]
    assert len(content) >= 6
    assert any("visual" in t and "kind" not in t for t in topics), "a kind-less visual topic (R-kind)"


def test_1_every_number_in_the_fixture_is_in_its_request():
    story = _visual_story()
    request = story["request"]
    allowed = set(re.findall(r"\d+", request))
    rest = {k: v for k, v in story.items() if k != "request"}
    found = {n for s in _strings(rest) for n in re.findall(r"\d+", s)}
    assert found and found <= allowed, f"numbers missing from the request: {sorted(found - allowed)}"


# =====================================================================================================================
# 2. Each limit fails with an error naming the topic's visual and the field
# =====================================================================================================================
def _base():
    """A raw, complete story whose visual topics each sit at a known index. Every mutation below changes one thing."""
    return {
        "mode": "general",
        "title": "Open the town tool library",
        "topics": [
            {"kind": "title", "id": "opening", "title": "Open the town tool library"},
            {"kind": "points", "id": "flow", "title": "How a member borrows", "points": ["Borrow"],  # 1: a row
             "visual": {
                 "hero": ROW(N("Sign up at the desk", id="ask", label="First", emphasis=True),
                             N("Pick a tool", id="lend", source={"label": "Library rules",
                                                                "url": "https://example.org/rules"}),
                             N("Read the house rules", id="see-plan", goto="plan"),
                             N("Bring it back", id="return", detail="A volunteer checks each tool.")),
                 "chips": ["No fee to join"],
                 "callout": {"kind": "ask", "label": "Worth asking", "text": "Who runs the desk on Saturdays?"}}},
            {"kind": "points", "id": "plan", "title": "The first weeks", "points": ["Plan"],  # 2: a grid
             "visual": {"hero": {"part": "grid", "axis": ["First week", "Second week", "Third week"], "lanes": [
                 {"label": "Volunteers", "parts": [N("Train", span=2), N("Run the desk", span=1)]},
                 {"label": "Members", "parts": [N("Sign up", span=3)]}]}}},
            {"kind": "points", "id": "choose", "title": "Pick a shift size", "points": ["Choose"],  # 3: one states
             "visual": {"hero": GROUP(N("Today"), {
                 "part": "states", "label": "Shift size", "default": "small",
                 "options": [{"key": "small", "label": "Small", "value": "Two"},
                             {"key": "large", "label": "Large", "value": "Four"}],
                 "before": [N("Members")]}, columns=2)}},
            {"kind": "points", "id": "many", "title": "Thirty parts", "points": ["Many"],  # 4: exactly 30 parts
             "visual": {"hero": GROUP(*[ROW(*[N(f"Item {r}{c}") for c in range(5)]) for r in range(4)],
                                      ROW(*[N(f"Item 4{c}") for c in range(4)]))}},
            {"kind": "points", "id": "build", "title": "Built in steps", "points": ["Build"],  # 5: stepped parts
             "visual": {"hero": GROUP(ROW(N("Greet"), N("Check out"), step=0), N("Answer", step=1))}},
            {"kind": "end", "id": "thanks"},
        ],
    }


def _hero(story, i):
    return story["topics"][i]["visual"]["hero"]


def _deep(n):
    """A child of the topic-1 row that makes the tree *n* deep in total (the hero row is depth 1)."""
    part = N("Deep")
    for _ in range(n - 2):
        part = GROUP(part)
    return part


def _m_row7(s):
    _hero(s, 1)["parts"] += [N("More"), N("And more"), N("Still more")]


def _m_row1(s):
    del _hero(s, 1)["parts"][1:]


def _m_unknown_part(s):
    _hero(s, 1)["parts"][1]["part"] = "blob"


def _m_no_value(s):
    del _hero(s, 1)["parts"][1]["value"]


def _m_value_91(s):
    _hero(s, 1)["parts"][1]["value"] = "x" * 91


def _m_depth_5(s):
    _hero(s, 1)["parts"][3] = _deep(5)


def _m_31_parts(s):
    _hero(s, 4)["parts"][-1]["parts"].append(N("One too many"))


def _m_default(s):
    _hero(s, 3)["parts"][1]["default"] = "huge"


def _m_spans(s):
    _hero(s, 2)["lanes"][0]["parts"][0]["span"] = 3


def _m_nested_step(s):
    _hero(s, 5)["parts"][0]["parts"][0]["step"] = 2


def _m_duplicate_id(s):
    _hero(s, 1)["parts"][1]["id"] = "ask"


def _m_goto_and_detail(s):
    _hero(s, 1)["parts"][2]["detail"] = "Both a jump and a panel."


def _m_goto_nowhere(s):
    _hero(s, 1)["parts"][2]["goto"] = "nowhere"


def _m_two_states(s):
    _hero(s, 3)["parts"][0] = {"part": "states", "label": "Day", "default": "weekday",
                               "options": [{"key": "weekday", "label": "Weekday", "value": "Quiet"},
                                           {"key": "weekend", "label": "Weekend", "value": "Busy"}]}


def _m_javascript(s):
    _hero(s, 1)["parts"][1]["source"]["url"] = "javascript:alert(1)"


def _m_id_form(s):
    _hero(s, 1)["parts"][1]["id"] = "Not An Id"


def _m_before_not_a_node(s):
    _hero(s, 3)["parts"][1]["before"] = [ROW(N("Members"), N("Volunteers"))]


def _m_repeated_option_key(s):
    _hero(s, 3)["parts"][1]["options"][1]["key"] = "small"


# (case id, topic index, mutation, field words: an error must name one of them)
LIMITS = [
    ("row-of-7", 1, _m_row7, ("parts",)),
    ("row-of-1", 1, _m_row1, ("parts",)),
    ("unknown-part", 1, _m_unknown_part, ("part",)),
    ("node-without-value", 1, _m_no_value, ("value",)),
    ("value-of-91", 1, _m_value_91, ("value",)),
    ("depth-5", 1, _m_depth_5, ("depth", "deep")),
    ("31-parts", 4, _m_31_parts, ("parts",)),
    ("default-names-no-option", 3, _m_default, ("default",)),
    ("spans-past-the-axis", 2, _m_spans, ("span", "spans")),
    ("step-inside-a-stepped-part", 5, _m_nested_step, ("step",)),
    ("duplicate-id", 1, _m_duplicate_id, ("id",)),
    ("goto-with-detail", 1, _m_goto_and_detail, ("goto",)),
    ("goto-names-no-topic", 1, _m_goto_nowhere, ("goto",)),
    ("two-states", 3, _m_two_states, ("states",)),
    ("javascript-source-url", 1, _m_javascript, ("url",)),
    ("id-not-in-id-form", 1, _m_id_form, ("id",)),
    ("before-holds-a-non-node", 3, _m_before_not_a_node, ("before", "part")),  # A2 review: `before` is [<node>]
    ("repeated-option-key", 3, _m_repeated_option_key, ("key",)),  # A2 review
]


def _names(error, words):
    return any(re.search(rf"(?<![A-Za-z_]){re.escape(w)}(?![A-Za-z_])", error) for w in words)


def _visual_errors(errors, i, words):
    prefixes = (f"topics/{i}/visual", f"topics[{i}].visual")
    return [e for e in errors if e.startswith(prefixes) and _names(e, words)]


def test_2_the_unmutated_base_passes():
    """Without this, a checker that rejects every visual would pass every limit case below."""
    story = _base()
    assert htmlit_deck.check_story(story, links=True).errors == []


@pytest.mark.parametrize("case, i, mutate, words", LIMITS, ids=[c[0] for c in LIMITS])
def test_2_each_limit_fails_with_an_error_naming_the_topic_visual_and_the_field(case, i, mutate, words):
    story = _base()
    mutate(story)
    errors = htmlit_deck.check_story(story, links=True).errors
    assert _visual_errors(errors, i, words), (
        f"{case}: no error starts with topics/{i}/visual or topics[{i}].visual and names {words}; got {errors}")


# At the limit passes: each pins the bound from the other side, so a checker cannot be one off.
def _a_row6(s):
    _hero(s, 1)["parts"] += [N("More"), N("And more")]


def _a_row2(s):
    del _hero(s, 1)["parts"][2:]


def _a_value_90(s):
    _hero(s, 1)["parts"][1]["value"] = "x" * 90


def _a_depth_4(s):
    _hero(s, 1)["parts"][3] = _deep(4)


def _a_spans_fill_the_axis(s):
    _hero(s, 2)["lanes"][1]["parts"] = [N("Sign up", span=1), N("Borrow", span=2)]


AT_LIMIT = [("row-of-6", _a_row6), ("row-of-2", _a_row2), ("value-of-90", _a_value_90), ("depth-4", _a_depth_4),
            ("spans-fill-the-axis", _a_spans_fill_the_axis)]


@pytest.mark.parametrize("case, mutate", AT_LIMIT, ids=[c[0] for c in AT_LIMIT])
def test_2_a_visual_at_each_limit_passes(case, mutate):
    story = _base()
    mutate(story)
    assert htmlit_deck.check_story(story, links=True).errors == [], case


def test_2_thirty_parts_is_the_limit_and_the_base_holds_exactly_thirty():
    story = _base()
    assert len(_walk_parts(_hero(story, 4))) == 30
    assert len(_need("visual_parts")(story["topics"][4]["visual"])) == 30


# =====================================================================================================================
# 3. visual_parts and the normalizer's ids
# =====================================================================================================================
def test_3_visual_parts_lists_every_part_dict_in_preorder_and_never_a_side_or_a_lane():
    visual_parts = _need("visual_parts")
    sides = {"part": "sides", "left": {"label": "Today", "points": ["a"]}, "right": {"label": "Next", "points": ["b"]}}
    lane_a = {"label": "One", "parts": [N("g1", span=1)]}
    lane_b = {"label": "Two", "parts": [N("g2", span=2)]}
    grid = {"part": "grid", "axis": ["x", "y"], "lanes": [lane_a, lane_b]}
    states = {"part": "states", "label": "Size", "default": "s",
              "options": [{"key": "s", "label": "S", "value": "1"}, {"key": "l", "label": "L", "value": "2"}],
              "before": [N("before")]}
    inner = ROW(N("r1"), N("r2"))
    hero = GROUP(N("first"), inner, sides, grid, states)
    visual = {"hero": hero, "chips": ["c"]}
    got = visual_parts(visual)
    want = [hero, hero["parts"][0], inner, inner["parts"][0], inner["parts"][1], sides, grid,
            lane_a["parts"][0], lane_b["parts"][0], states, states["before"][0]]
    assert [id(p) for p in got] == [id(p) for p in want], "the same dicts, in preorder"
    for not_a_part in (sides["left"], sides["right"], lane_a, lane_b, *states["options"]):
        assert all(p is not not_a_part for p in got)


def _norm_topic(visual, kind="points", **kw):
    """normalize_general on a story with one points topic holding *visual*; returns that normalized topic."""
    topic = {"kind": kind, "id": "only", "title": "Only topic", "points": ["x"], "visual": visual, **kw}
    if kind is None:
        del topic["kind"]
    out = GEN.normalize_general({"topics": [{"kind": "title", "title": "T"}, topic, {"kind": "end"}]})
    return out["topics"][1]


def test_3_a_part_with_no_id_gets_part_and_the_smallest_free_number_in_preorder():
    _need("visual_parts")
    hero = ROW(N("a"), N("b"), GROUP(N("c"), ROW(N("d"), N("e"))))
    topic = _norm_topic({"hero": hero})
    ids = [p["id"] for p in GEN.visual_parts(topic["visual"])]
    assert ids == ["row-1", "node-1", "node-2", "group-1", "node-3", "row-2", "node-4", "node-5"]


def test_3_the_smallest_free_number_skips_a_kept_own_id():
    _need("visual_parts")
    topic = _norm_topic({"hero": ROW(N("a"), N("b", id="node-2"), N("c"))})
    assert [p["id"] for p in GEN.visual_parts(topic["visual"])] == ["row-1", "node-1", "node-2", "node-3"]


def test_3_a_valid_unique_own_id_is_kept_and_a_duplicate_or_bad_one_is_replaced():
    _need("visual_parts")
    hero = ROW(N("a", id="node-1"), N("b", id="main"), N("c", id="Bad Id"), N("d"), id="main")
    topic = _norm_topic({"hero": hero})
    ids = [p["id"] for p in GEN.visual_parts(topic["visual"])]
    # preorder: the row keeps "main" (first), the node's repeat of "main" is replaced, "Bad Id" is not id form
    assert ids == ["main", "node-1", "node-2", "node-3", "node-4"]
    assert all(ID_FORM.match(x) for x in ids) and len(set(ids)) == len(ids)


def test_3_ids_count_from_one_in_each_topic():
    _need("visual_parts")
    story = {"topics": [{"kind": "title", "title": "T"},
                        {"kind": "points", "title": "A", "points": ["x"], "visual": {"hero": ROW(N("a"), N("b"))}},
                        {"kind": "points", "title": "B", "points": ["y"], "visual": {"hero": ROW(N("c"), N("d"))}},
                        {"kind": "end"}]}
    out = GEN.normalize_general(story)
    for t in out["topics"][1:3]:
        assert [p["id"] for p in GEN.visual_parts(t["visual"])] == ["row-1", "node-1", "node-2"]


def test_3_lanes_get_lane_and_a_number_and_keep_a_valid_own_id():
    _need("visual_parts")
    grid = {"part": "grid", "axis": ["x", "y", "z"], "lanes": [
        {"label": "One", "parts": [N("a", span=1)]},
        {"id": "desk", "label": "Two", "parts": [N("b", span=1)]},
        {"label": "Three", "parts": [N("c", span=1)]}]}
    topic = _norm_topic({"hero": grid})
    assert [lane["id"] for lane in topic["visual"]["hero"]["lanes"]] == ["lane-1", "desk", "lane-2"]
    assert [p["id"] for p in GEN.visual_parts(topic["visual"])] == ["grid-1", "node-1", "node-2", "node-3"]


def test_3_a_second_normalize_changes_nothing_and_the_argument_is_never_changed():
    _need("visual_parts")
    story = _visual_story()
    before = copy.deepcopy(story)
    once = GEN.normalize_general(story)
    assert story == before, "normalize_general must not change its argument"
    snapshot = copy.deepcopy(once)
    twice = GEN.normalize_general(once)
    assert once == snapshot, "normalize_general must not change its argument"
    assert twice == once
    for t in once["topics"]:
        if "visual" in t:
            ids = [p.get("id") for p in GEN.visual_parts(t["visual"])]
            assert all(isinstance(x, str) and ID_FORM.match(x) for x in ids), (t["id"], ids)
            assert len(set(ids)) == len(ids), (t["id"], ids)
    pick = [p for t in once["topics"] if t["id"] == "borrow-path" for p in GEN.visual_parts(t["visual"])]
    assert [p["id"] for p in pick] == ["row-1", "node-1", "pick", "node-2", "node-3"], "the own id 'pick' is kept"


# =====================================================================================================================
# 4. R-kind and R-plain (correction 4: points are re-derived only on a points topic)
# =====================================================================================================================
def test_4_a_visual_topic_with_no_kind_becomes_a_points_topic():
    topic = _norm_topic({"hero": ROW(N("Sign up"), N("Borrow"))}, kind=None)
    assert topic.get("kind") == "points"
    assert topic["points"] == ["Sign up", "Borrow"]


def test_4_points_come_from_a_preorder_walk_of_the_tree():
    hero = GROUP(
        ROW(N("Sign up", label="First", sub="Once a year", tags=["Free"]), N("Borrow a tool"), label="Path"),
        {"part": "sides", "left": {"label": "Today", "title": "Own", "points": ["Each home buys"]},
         "right": {"label": "Next", "title": "Share", "points": ["Homes share"]}, "change": "Share"},
        {"part": "states", "label": "Shift size", "default": "small",
         "options": [{"key": "small", "label": "Small", "value": "Two", "sub": "Quiet"},
                     {"key": "large", "label": "Large", "value": "Four"}]},
        label="Overview")
    topic = _norm_topic({"hero": hero, "chips": ["A chip"], "callout": {"kind": "note", "text": "A callout"}})
    # A node with a label reads "<label>: <value>"; a side gives its label; a states option gives its label.
    # Container labels, subs, tags, side points, the states label, chips and the callout are never points.
    assert topic["points"] == ["First: Sign up", "Borrow a tool", "Today", "Next", "Small", "Large"]


def test_4_a_states_before_node_is_walked_too():
    hero = {"part": "states", "label": "Size", "default": "s",
            "options": [{"key": "s", "label": "Small", "value": "Two"}, {"key": "l", "label": "Large", "value": "Four"}],
            "before": [N("Forty members", label="Expected")]}
    topic = _norm_topic({"hero": hero})
    # The order of the states' own options against its before nodes is left to the implementer (R-plain says only
    # "preorder"); every one is a point.
    assert sorted(topic["points"]) == sorted(["Small", "Large", "Expected: Forty members"])


def test_4_at_most_six_points_each_cut_to_120_characters():
    long_label, long_value = "L" * 40, "v" * 90
    hero = ROW(N(long_value, label=long_label), *[N(f"Node {k}") for k in range(2, 6)],
               GROUP(N("Sixth"), N("Seventh"), N("Eighth")))
    topic = _norm_topic({"hero": hero})
    assert topic["points"] == [(long_label + ": " + long_value)[:120], "Node 2", "Node 3", "Node 4", "Node 5",
                               "Sixth"]
    assert len(topic["points"][0]) == 120


@pytest.mark.parametrize("visual", [
    "x", {}, {"hero": "x"}, {"hero": {"part": "row", "parts": [{"part": "group", "parts": []}]}},
    {"hero": {"part": "node", "value": 5}}, {"hero": {"part": "row", "parts": ["x", 3, None]}},
], ids=["a-string", "empty", "hero-string", "no-node", "value-not-a-string", "children-not-dicts"])
def test_4_a_tree_with_nothing_to_read_gives_the_title(visual):
    topic = _norm_topic(visual)
    assert topic["points"] == ["Only topic"]


def test_4_points_are_re_derived_on_every_normalize():
    once = _norm_topic({"hero": ROW(N("Sign up"), N("Borrow"))})
    assert once["points"] == ["Sign up", "Borrow"], "the stale ['x'] is replaced"
    story = {"topics": [{"kind": "title", "title": "T"}, once, {"kind": "end"}]}
    story["topics"][1]["points"] = ["Stale"]
    story["topics"][1]["visual"]["hero"]["parts"][1]["value"] = "Bring back"
    again = GEN.normalize_general(story)["topics"][1]
    assert again["points"] == ["Sign up", "Bring back"]


def test_4_the_fixture_s_kind_less_topics_become_points_topics_with_derived_points():
    out = GEN.normalize_general(_visual_story())
    by_id = {t["id"]: t for t in out["topics"]}
    for tid in ("borrow-path", "foundation", "first-weeks", "opening-day"):
        assert by_id[tid].get("kind") == "points", tid
    assert by_id["borrow-path"]["points"] == ["First: Sign up at the desk", "Then: Pick a tool from the shelf",
                                              "Next: Borrow it for 7 days", "Last: Bring it back clean"]
    assert by_id["foundation"]["points"] == ["A dry room in the town hall", "Shelves for 120 tools",
                                             "A desk run by volunteers"]
    assert by_id["first-weeks"]["points"] == ["Train the desk team", "Run the desk", "Open sign up",
                                              "Borrow and return"]
    assert by_id["opening-day"]["points"] == ["Greet each visitor", "Check out the tools",
                                              "See also: Read the house rules"]
    assert sorted(by_id["shift-size"]["points"]) == sorted(["Small", "Medium", "Large",
                                                            "Expected: 40 members in the first month"])


@pytest.mark.parametrize("kind, fields", [
    ("compare", {"left": {"label": "Today", "points": ["Own"]}, "right": {"label": "Next", "points": ["Share"]}}),
    ("figures", {"figures": [{"label": "Tools", "value": "120"}]}),
    ("close", {"points": ["Agree the date"]}),
], ids=["compare", "figures", "close"])
def test_4_correction_4_a_visual_on_another_content_kind_leaves_its_own_fields_untouched(kind, fields):
    topic = {"kind": kind, "id": "only", "title": "Only topic", **copy.deepcopy(fields),
             "visual": {"hero": ROW(N("One"), N("Two"), N("Three"))}}
    out = GEN.normalize_general({"topics": [{"kind": "title", "title": "T"}, topic, {"kind": "end"}]})["topics"][1]
    assert out["kind"] == kind
    for key, value in fields.items():
        assert out[key] == value
    if "points" not in fields:
        assert "points" not in out
    assert GEN.check_general_story(GEN.normalize_general({"topics": [{"kind": "title", "title": "T"}, topic]})) == []


def test_3_a_node_goto_follows_a_topic_id_the_normalizer_renames():
    """A2 review: an agenda item's goto is rewritten when the normalizer replaces its target's own id, and a visual
    node's goto is rewritten the same way, so the normalized story still passes its check."""
    story = {"topics": [
        {"kind": "title", "title": "T"},
        {"kind": "points", "id": "flow", "title": "A", "points": ["x"],
         "visual": {"hero": ROW(N("Read the rules", goto="House Rules"), N("Borrow"))}},
        {"kind": "points", "id": "House Rules", "title": "The house rules", "points": ["y"]},
        {"kind": "end"}]}
    out = GEN.normalize_general(story)
    target = out["topics"][2]["id"]
    assert target != "House Rules", "the normalizer replaces an id not in id form"
    assert out["topics"][1]["visual"]["hero"]["parts"][0]["goto"] == target
    assert GEN.check_general_story(out) == []


def test_4_guard_a_points_topic_with_no_visual_keeps_its_points():
    """Guard, green before A2: the re-derive touches only visual topics."""
    out = GEN.normalize_general({"topics": [{"kind": "points", "title": "P", "points": ["a", {"text": "b"}]}]})
    assert out["topics"][1]["points"] == ["a", {"text": "b"}]


# =====================================================================================================================
# 5. Rollback (Review Focus 3): code with no reader sees a plain points topic
# =====================================================================================================================
def _qt_texts(section):
    return [html.unescape(t) for t in re.findall(r'<span class="qt">(.*?)</span>', section, re.S)]


def test_5_with_every_visual_stripped_the_normalized_story_checks_and_builds_and_shows_the_derived_points():
    normalized = GEN.normalize_general(_visual_story())
    stripped = copy.deepcopy(normalized)
    for t in stripped["topics"]:
        t.pop("visual", None)
    assert GEN.check_general_story(stripped) == []
    assert htmlit_deck.check_story(stripped).errors == []
    deck = htmlit_deck.render(stripped, "deck.html")
    sections = htmlit_deck.topic_sections(deck)
    visual_points = [t for t in normalized["topics"] if "visual" in t and t["kind"] == "points"]
    assert [t["id"] for t in visual_points] == ["borrow-path", "foundation", "first-weeks", "opening-day",
                                                "shift-size"], "every kind-less visual topic and the states topic"
    for t in visual_points:
        assert t["id"] in sections, t["id"]
        assert 'data-topic-kind="points"' in sections[t["id"]]
        assert _qt_texts(sections[t["id"]]) == t["points"], t["id"]


# =====================================================================================================================
# 6. prompt_schema and the stored schema (corrections 6 and 7)
# =====================================================================================================================
def test_6_prompt_schema_without_visuals_dumps_byte_equal_to_a1_s_golden():
    prompt_schema = _need("prompt_schema")
    dumped = json.dumps(prompt_schema(visuals=False), separators=(",", ":"))
    assert dumped.encode("utf-8") == FROZEN_SCHEMA.read_bytes()
    plain = prompt_schema(visuals=False)
    assert "visual" not in plain["properties"]["topics"]["items"]["properties"]
    assert "$defs" not in plain


def test_6_prompt_schema_with_visuals_holds_visual_and_defs_and_equals_the_stored_schema():
    prompt_schema = _need("prompt_schema")
    full = prompt_schema(visuals=True)
    assert full["properties"]["topics"]["items"]["properties"]["visual"] == {"$ref": "#/$defs/visual"}
    assert "visual" in full["$defs"]
    assert full == GEN.GENERAL_SCHEMA


def test_6_prompt_schema_never_changes_general_schema():
    prompt_schema = _need("prompt_schema")
    before = copy.deepcopy(GEN.GENERAL_SCHEMA)
    try:
        for visuals in (False, True):
            s = prompt_schema(visuals=visuals)
            s["properties"]["topics"]["items"]["properties"].clear()
            s.pop("$defs", None)
        changed = GEN.GENERAL_SCHEMA != before
    finally:  # an aliased result must not break every later test in the run
        GEN.GENERAL_SCHEMA.clear()
        GEN.GENERAL_SCHEMA.update(before)
    assert not changed, "prompt_schema returned (part of) GENERAL_SCHEMA itself, not a copy"
    assert "visual" in GEN.GENERAL_SCHEMA["properties"]["topics"]["items"]["properties"]


def test_6_correction_6_visual_is_the_last_topic_property_and_defs_the_last_root_key_with_no_allof_entry():
    _need("VISUAL_SCHEMA")
    topic = GEN.GENERAL_SCHEMA["properties"]["topics"]["items"]
    assert list(topic["properties"])[-1] == "visual"
    assert list(GEN.GENERAL_SCHEMA)[-1] == "$defs"
    for rule in topic["allOf"]:
        assert "const" in rule["if"]["properties"]["kind"], "every allOf entry is a kind rule"
        assert "visual" not in json.dumps(rule)
    assert GEN.GENERAL_SCHEMA["$defs"] == GEN.VISUAL_SCHEMA["$defs"]


def test_6_part_kinds_are_the_seven_parts():
    assert _need("PART_KINDS") == ("node", "row", "group", "stack", "grid", "sides", "states")


def test_7_correction_7_general_schema_is_a_valid_draft_2020_12_schema_whose_visual_ref_is_live():
    _need("VISUAL_SCHEMA")
    jsonschema.Draft202012Validator.check_schema(GEN.GENERAL_SCHEMA)
    validator = jsonschema.Draft202012Validator(GEN.GENERAL_SCHEMA)
    assert list(validator.iter_errors(GEN.normalize_general(_visual_story()))) == []
    # The schema itself caps parts, lengths and counts (not only GEN's checks): the $ref resolves and is enforced.
    for mutate in (_m_unknown_part, _m_value_91, _m_row7, _m_id_form):
        story = _base()
        mutate(story)
        paths = ["/".join(map(str, e.absolute_path)) for e in validator.iter_errors(story)]
        assert any(p.startswith("topics/1/visual") for p in paths), (mutate.__name__, paths)


def _m_key_form(s):
    states = _hero(s, 3)["parts"][1]
    states["options"][0]["key"] = "Not A Key"
    states["default"] = "Not A Key"


def test_7_a_states_key_and_default_carry_the_id_pattern_in_the_schema():
    """A11 tells ids from free strings by the id pattern on ``id``, a states option's ``key`` and ``default``. The key
    and the default still agree here, so only the pattern can refuse them."""
    _need("VISUAL_SCHEMA")
    story = _base()
    _m_key_form(story)
    validator = jsonschema.Draft202012Validator(GEN.GENERAL_SCHEMA)
    paths = ["/".join(map(str, e.absolute_path)) for e in validator.iter_errors(story)]
    assert any(p.startswith("topics/3/visual") and p.endswith("/key") for p in paths), paths
    assert any(p.startswith("topics/3/visual") and p.endswith("/default") for p in paths), paths


# =====================================================================================================================
# 7. visual_signature: part, id and nesting only
# =====================================================================================================================
def _sig_topic():
    return {"kind": "points", "id": "t", "title": "T", "points": ["x"], "visual": {
        "hero": GROUP(
            ROW(N("Sign up", id="a", label="First", sub="Once"), N("Borrow", id="b", tags=["Free"]), id="r"),
            {"part": "grid", "id": "g", "axis": ["One", "Two"], "lanes": [
                {"id": "l1", "label": "Lane", "parts": [N("In lane", id="c", span=1)]},
                {"id": "l2", "label": "Other", "parts": [N("Also", id="d", span=1)]}]},
            {"part": "sides", "id": "s", "left": {"label": "L", "points": ["p"]},
             "right": {"label": "R", "points": ["q"]}},
            id="hero", label="Overview"),
        "chips": ["chip"], "callout": {"kind": "note", "text": "Callout"}}}


def _restring(value):
    """Every free string changed; ids, part names and other fixed values kept."""
    if isinstance(value, dict):
        return {k: (v if k in ("part", "id", "kind") else _restring(v)) for k, v in value.items()}
    if isinstance(value, list):
        return [_restring(v) for v in value]
    return value + " changed" if isinstance(value, str) else value


def test_7_visual_signature_is_equal_for_trees_that_differ_only_in_strings():
    visual_signature = _need("visual_signature")
    a = _sig_topic()
    b = copy.deepcopy(a)
    b["visual"] = _restring(b["visual"])
    b["title"] = "Another title"
    assert b["visual"] != a["visual"]
    sig = visual_signature(a)
    assert isinstance(sig, str) and json.loads(sig) is not None
    assert visual_signature(b) == sig


def _added(t):
    t["visual"]["hero"]["parts"][0]["parts"].append(N("New", id="e"))


def _removed(t):
    del t["visual"]["hero"]["parts"][0]["parts"][1]


def _moved_order(t):
    parts = t["visual"]["hero"]["parts"]
    parts[0], parts[1] = parts[1], parts[0]


def _moved_lane(t):
    lanes = t["visual"]["hero"]["parts"][1]["lanes"]
    lanes[1]["parts"].append(lanes[0]["parts"].pop())


def _moved_out(t):
    hero = t["visual"]["hero"]
    hero["parts"].append(hero["parts"][0]["parts"].pop())


def _part_changed(t):
    t["visual"]["hero"]["parts"][0]["part"] = "stack"


@pytest.mark.parametrize("change", [_added, _removed, _moved_order, _moved_lane, _moved_out, _part_changed],
                         ids=["added", "removed", "reordered", "moved-between-lanes", "moved-up-a-level",
                              "part-changed"])
def test_7_visual_signature_differs_when_the_structure_changes(change):
    visual_signature = _need("visual_signature")
    a = _sig_topic()
    b = copy.deepcopy(a)
    change(b)
    assert visual_signature(b) != visual_signature(a)


def test_7_visual_signature_never_changes_its_topic():
    visual_signature = _need("visual_signature")
    a = _sig_topic()
    before = copy.deepcopy(a)
    visual_signature(a)
    assert a == before


# =====================================================================================================================
# 8. R-fixtures: no deny-list word
# =====================================================================================================================
def test_8_visual_story_holds_no_deny_list_word():
    text = VISUAL_STORY.read_text(encoding="utf-8")
    found = [w for w in DENY_LIST if w in text]
    assert not found, f"visual_story.json holds deny-list words: {found}"


# =====================================================================================================================
# 9. Task A11: a Story-view save of a visual story (the existing save path checks the tree)
# =====================================================================================================================
# The save fixtures of ``tests/unit/test_htmlit_routes.py``: ``app_client`` on the rollback suite's real, file-backed
# SQLite ``env``. Imported here, as ``test_htmlit_general_scripts.py`` does.
from tests.unit.test_generation_rollback import (  # noqa: E402,F401  (fixtures)
    _no_request_id_in_context,
    env,
)
from tests.unit.test_htmlit_routes import app_client  # noqa: E402,F401  (a fixture)

#: The node a person edits in the Story view: the borrow-path topic's second hero node.
A11_TOPIC = "borrow-path"
A11_OLD = "Pick a tool from the shelf"
A11_NEW = "Choose a tool from the shelf"
A11_STEP_ERROR = "sets 'step' inside a part that already has one"


def _a11_topic(story, topic_id):
    found = [t for t in story["topics"] if t.get("id") == topic_id]
    assert len(found) == 1, topic_id
    return found[0]


def _a11_edit_node_value(story):
    """*story* with the one node value edited, as the Story view sends it (``setAt`` copies, nothing else moves)."""
    out = copy.deepcopy(story)
    node = _a11_topic(out, A11_TOPIC)["visual"]["hero"]["parts"][1]
    assert node["value"] == A11_OLD
    node["value"] = A11_NEW
    return out


def test_9_a_story_view_edit_of_one_node_value_saves_and_every_structure_field_is_kept(app_client):  # noqa: F811
    """GUARD (expected green at HEAD 4615a9fb): ``save_story_edit`` already normalizes and runs ``check_story``.

    SABOTAGE: drop a structure field in the save path (for example strip ``emphasis``) -> RED (visual differs)."""
    app = app_client
    stored = GEN.normalize_general(_visual_story())
    v1 = app.store_via_save_story(copy.deepcopy(stored))
    edit = _a11_edit_node_value(stored)
    assert htmlit_deck.save_story_edit(app.sid, copy.deepcopy(edit), expected_version=v1) == {"version": v1 + 1}
    loaded = htmlit_deck.load(app.sid)["story"]
    # The edited topic's tree is the edit exactly: the one value changed, every part, id, step, emphasis, tone,
    # span and option key as stored.
    assert _a11_topic(loaded, A11_TOPIC)["visual"] == _a11_topic(edit, A11_TOPIC)["visual"]
    assert _a11_topic(loaded, A11_TOPIC)["visual"]["hero"]["parts"][1]["value"] == A11_NEW
    # Every other topic's tree is untouched.
    for t in stored["topics"]:
        if "visual" in t and t["id"] != A11_TOPIC:
            assert _a11_topic(loaded, t["id"])["visual"] == t["visual"], t["id"]


def test_9_a_story_view_save_of_a_broken_tree_raises_value_error_carrying_the_check_s_error(app_client):  # noqa: F811
    """A ``step`` on a part nested inside a stepped part is refused by the save, with the check's own words, and the
    stored story keeps its version. GUARD (expected green at HEAD 4615a9fb): the save path runs ``check_story``.

    SABOTAGE: skip ``check_story`` in ``save_story_edit`` -> RED (no ValueError)."""
    app = app_client
    stored = GEN.normalize_general(_visual_story())
    v1 = app.store_via_save_story(copy.deepcopy(stored))
    broken = _a11_edit_node_value(stored)
    hero = _a11_topic(broken, A11_TOPIC)["visual"]["hero"]
    hero["step"] = 1
    hero["parts"][0]["step"] = 2
    with pytest.raises(ValueError) as caught:
        htmlit_deck.save_story_edit(app.sid, broken, expected_version=v1)
    assert A11_STEP_ERROR in str(caught.value), str(caught.value)
    assert htmlit_deck.load(app.sid)["version"] == v1
    kept = _a11_topic(htmlit_deck.load(app.sid)["story"], A11_TOPIC)["visual"]["hero"]["parts"][1]
    assert kept["value"] == A11_OLD


# =====================================================================================================================
# 10. Task A11: the Story view's VISUAL_HIDDEN_KEYS is derived from the visual schema (correction 32)
# =====================================================================================================================
STORY_VIEW_TSX = REPO / "frontend/src/components/HtmlitDeck/HtmlitStoryView.tsx"
#: The derivation's answer at c3cf2bbc plus A2 (A5 added no part or setting), pinned so a derivation bug shows on its
#: own and not only as a mismatch with the frontend.
A11_EXPECTED_HIDDEN = {"part", "step", "emphasis", "tone", "columns", "gap", "span", "flow", "default", "kind", "key"}


def _a11_resolve(schema, defs):
    seen = 0
    while isinstance(schema, dict) and "$ref" in schema:
        ref = schema["$ref"]
        assert ref.startswith("#/$defs/"), ref
        schema = defs[ref[len("#/$defs/"):]]
        seen += 1
        assert seen < 10, "a $ref loop"
    return schema


def _a11_properties(node):
    """Every ``(name, schema)`` a ``properties`` map declares anywhere under *node*: in ``properties`` themselves, in
    ``items``, ``allOf`` and ``if``/``then``. A ``$ref`` is not followed here (each ``$defs`` entry is walked itself)."""
    if isinstance(node, list):
        for item in node:
            yield from _a11_properties(item)
        return
    if not isinstance(node, dict):
        return
    props = node.get("properties")
    if isinstance(props, dict):
        for name, sub in props.items():
            yield name, sub
            yield from _a11_properties(sub)
    for key, value in node.items():
        if key != "properties":
            yield from _a11_properties(value)


def _a11_is_hidden_scalar(schema):
    """Correction 32: a scalar that is not a free string. A boolean, integer or number, or a string (or a typeless
    scalar) carrying a ``pattern``, ``enum`` or ``const``. Objects and arrays are never hidden: the view recurses."""
    if not isinstance(schema, dict):
        return False
    kind = schema.get("type")
    if kind in ("object", "array"):
        return False
    if kind in ("boolean", "integer", "number"):
        return True
    return any(k in schema for k in ("pattern", "enum", "const"))


def _a11_derived_hidden_keys():
    defs = GEN.VISUAL_SCHEMA["$defs"]
    hidden = {name for name, sub in _a11_properties(defs) if _a11_is_hidden_scalar(_a11_resolve(sub, defs))}
    return (hidden | {"part"}) - {"id", "goto"}


def _a11_story_view_hidden_keys():
    text = STORY_VIEW_TSX.read_text(encoding="utf-8")
    found = re.findall(r"^export const VISUAL_HIDDEN_KEYS\s*=\s*\[([^\]\n]*)\](?:\s*as const)?\s*;?\s*$", text, re.M)
    if len(found) != 1:
        pytest.fail(f"{STORY_VIEW_TSX.name} has no one-line `export const VISUAL_HIDDEN_KEYS = [...]` array literal "
                    f"(found {len(found)}; Task A11)")
    members = re.findall(r"'([^']*)'|\"([^\"]*)\"", found[0])
    keys = [a or b for a, b in members]
    assert len(keys) == len(set(keys)), f"VISUAL_HIDDEN_KEYS repeats a key: {keys}"
    return set(keys)


def test_10_the_derivation_gives_the_eleven_structure_fields_today():
    """GUARD on the derivation itself (green at HEAD): correction 32's rule over ``VISUAL_SCHEMA["$defs"]``.

    A part or setting added later with a non-free-string scalar field changes this set; update the pin and the
    Story view together."""
    derived = _a11_derived_hidden_keys()
    assert derived == A11_EXPECTED_HIDDEN, (sorted(derived - A11_EXPECTED_HIDDEN), sorted(A11_EXPECTED_HIDDEN - derived))
    # The free strings stay editable; the locked ones are removed by name.
    for free in ("value", "sub", "label", "url", "text", "title", "detail", "change", "id", "goto"):
        assert free not in derived, free


def test_10_the_story_view_hides_exactly_the_derived_structure_fields():
    """RED at HEAD: ``VISUAL_HIDDEN_KEYS`` does not exist yet.

    SABOTAGE: drop ``span`` from ``VISUAL_HIDDEN_KEYS`` -> RED; add a part setting with an integer field to the schema
    without hiding it -> RED."""
    assert _a11_story_view_hidden_keys() == _a11_derived_hidden_keys()
