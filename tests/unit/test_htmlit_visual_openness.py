"""The openness test (deck-quality plan, Task A5): one hero from each of the nine flagged reference decks, as a
``visual`` tree of kit parts.

Each fixture under ``tests/unit/fixtures/htmlit_general/openness/<slug>.json`` is a one-topic general story (a title
topic, the visual topic, an end topic). The visual topic copies its source panel's structure, counts, emphasis and
build order in neutral words (ruling R-fixtures): no client words, no client numbers. For every fixture:

1. the normalized story passes ``check_story(..., links=True)`` with no errors;
2. the kit's diagram test (``general_is_diagram``) holds for the visual topic;
3. the deck as served draws the topic from its tree: the section's ``data-visual`` is set and is not ``none``, and
   ``.stage > .hero.vis`` is there (no fallback to the plain kind);
4. neither the fixture nor the drawn section holds a deny-list word;
5. the tree's node count, and the number of builds the On deck gives the topic, equal the counts read from the source
   panel's HTML (``EXPECTED``). The drawn hero also holds that many node boxes (``.node`` or a stack ``.layer``), so
   a tree that only claims its nodes does not pass.

The counts are hardcoded here from the source decks, never read from the tree or from the build ledger (which is
outside git). Browser geometry for the same fixtures is ``test_htmlit_visual_openness_browser.py``.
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

REPO = pathlib.Path(__file__).resolve().parents[2]
OPENNESS = REPO / "tests/unit/fixtures/htmlit_general/openness"

DENY_LIST = ("Databricks", "DoorDash", "Novartis", "Lakebase", "Unity Catalog", "NextGen", "BR ", "Integra",
             "EventForge", "Solution Builder", "GMR")

# (nodes, builds) per slug, read from the source panel's HTML. "nodes" counts the panel's content boxes (each card,
# stage or item with its own heading); "builds" counts the panel's distinct builds (data-b values, or the deck's own
# step attribute). A reading-doc panel with no build markup shows whole: one build.
EXPECTED = {
    # /Users/morgan.williams/Vibe/Novartis/shobert_br_evaluation/datafactory/paolo_call/data_factory_deck/
    #   data_factory_on_databricks_BR_deck.html, data-slide-id="snapshot" (lines 1260-1324): 7 div.stg stages
    #   (2 in the default lane, 2 in the ignition track, 3 in the data track); data-b="0" and data-b="1", one per lane.
    "br-data-factory": (7, 2),
    # /Users/morgan.williams/Vibe/GTM_Accelerator/enrich/captures/doordash_ceo_deck_2026-11-18/deck_v4/deck/
    #   doordash_ceo_pov_v4_client.html, data-slide-id="dated-force" (lines 735-788): 5 items (the lane-a card holds two
    #   in .pov-ind-row, then the two lane-b cards and the lane-c card); data-b 0, 1, 2, one per lane.
    "doordash-v4": (5, 3),
    # /Users/morgan.williams/Vibe/GTM_Accelerator/PresentationLayer/Field_Code_Sharing/deck/fe_managed_repo_journey.html,
    #   data-slide-id="journey" (lines 550-557): 7 .node.jnode boxes (steps 1 to 6 and the highlighted repo node);
    #   data-b 0 to 6, each arrow sharing the build of the node after it.
    "fe-repo-journey": (7, 7),
    # /Users/morgan.williams/Vibe/GTM_Accelerator/PresentationLayer/SB_Touchbase/sb_eventforge_explainer.html,
    #   data-slide-id="proof" (lines 211-233): 2 .lane cards and 4 .loop-card cards; 5 .step elements (the two lanes
    #   are one step, "native", then one per loop card).
    "eventforge": (6, 5),
    # /Users/morgan.williams/Vibe/GTM_Accelerator/PresentationLayer/LakebaseExecPreso/FINAL_lakebase_cdo_call/
    #   lakebase_cdo_presentation.html, section id="s2" (lines 389-441): .prod, 3 .branch, .shared-layer and the 3
    #   .branch-note items; no build markup (a reading doc), so one build.
    "lakebase-cdo": (8, 1),
    # /Users/morgan.williams/Vibe/Novartis/br_sql_experience/client/br_sql_analyst_researcher.html, section id="s1"
    #   (lines 223-240): 4 article.pnode stages; no build markup, so one build.
    "br-sql-analyst": (4, 1),
    # /Users/morgan.williams/Vibe/Integra/dabs_cicd/integra_dabs_cicd_for_susmit.html, div.sec id="s2"
    #   (lines 211-296): 6 .var-frame boxes, two in each of the three columns; no build markup, so one build.
    "integra-dabs": (6, 1),
    # /Users/morgan.williams/Vibe/Novartis/shobert_br_evaluation/data_mesh_recommendation/data_products/
    #   br_data_products_recommendation_v3.html, section id="s2" (lines 527-557): 2 .sepcard zones and the .gov-bar
    #   layer; no build markup, so one build.
    "br-data-products": (3, 1),
    # /Users/morgan.williams/Vibe/Novartis/br_nextgen_shared_capabilities/br_nextgen_shared_capabilities.html, the one
    #   slide, overview scene (lines 280-372): 2 .srccard, 3 .gs git-flow items, the .pkg card and 2 .env-card, plus
    #   one node for build 5 (the "validate downstream, then prod" pills, which a node shown at build 4 cannot add
    #   later); data-step 1 to 5 (the zoom scene, STEPS step 6, and the details step 7 are other views).
    "br-nextgen": (9, 5),
}

SLUGS = sorted(EXPECTED)


@pytest.fixture(autouse=True)
def _fresh_cache():
    htmlit_deck.clear_build_cache()
    yield
    htmlit_deck.clear_build_cache()


def _raw(slug):
    return (OPENNESS / f"{slug}.json").read_text(encoding="utf-8")


def openness_story(slug):
    """The fixture's story, normalized as Tellr stores it."""
    return GEN.normalize_general(json.loads(_raw(slug)))


def visual_topic(story):
    """The one content topic that carries a visual (asserted)."""
    found = [t for t in story["topics"] if isinstance(t, dict) and "visual" in t]
    assert len(found) == 1, f"one visual topic per fixture, found {[t.get('id') for t in found]}"
    return found[0]


def _children(p):
    if p.get("part") == "grid":
        return [c for lane in p.get("lanes") or [] for c in lane.get("parts") or []]
    if p.get("part") == "states":
        return list(p.get("before") or [])
    return list(p.get("parts") or [])


def tree_nodes(part):
    """The node parts in *part*'s tree, preorder."""
    own = [part] if part.get("part") == "node" else []
    return own + [n for c in _children(part) for n in tree_nodes(c)]


def _cls(el):
    return set((el.get("class") or "").split())


def _opening(section_html):
    return section_html[:section_html.index(">") + 1]


def _attr(section_html, name):
    m = re.search(r"\s" + re.escape(name) + r'="([^"]*)"', _opening(section_html))
    return html.unescape(m.group(1)) if m else None


def _hero_vis(section_html):
    sec = lxml.html.fragment_fromstring(section_html)
    stages = [c for c in sec if isinstance(c.tag, str) and "stage" in _cls(c)]
    heroes = [c for s in stages for c in s if isinstance(c.tag, str) and {"hero", "vis"} <= _cls(c)]
    return heroes[0] if len(stages) == 1 and len(heroes) == 1 else None


def _strings(value):
    if isinstance(value, dict):
        return [s for v in value.values() for s in _strings(v)]
    if isinstance(value, list):
        return [s for v in value for s in _strings(v)]
    return [value] if isinstance(value, str) else []


def _deny_hits(text):
    low = text.lower()
    return [w for w in DENY_LIST if (w in text if w == "BR " else w.lower() in low)]


def test_0_there_is_one_fixture_per_flagged_deck_and_nothing_else():
    assert sorted(p.stem for p in OPENNESS.glob("*.json")) == SLUGS
    for slug in SLUGS:
        story = openness_story(slug)
        kinds = [t.get("kind") for t in story["topics"]]
        assert kinds[0] == "title" and kinds[-1] == "end" and len(kinds) == 3, f"{slug}: {kinds}"


@pytest.mark.parametrize("slug", SLUGS)
def test_1_the_story_passes_check_story_with_links(slug):
    check = htmlit_deck.check_story(copy.deepcopy(openness_story(slug)), links=True)
    assert check.errors == [], f"{slug}: {check.errors}"


@pytest.mark.parametrize("slug", SLUGS)
def test_2_the_visual_topic_passes_the_diagram_test(slug):
    mod = htmlit_deck.kit()["deck"]
    t = visual_topic(openness_story(slug))
    assert mod.general_visual_ok(t["visual"]), f"{slug}: the renderer cannot read the tree"
    assert mod.general_is_diagram(t) is True, f"{slug}: relation {mod.general_relation(t)!r}"


@pytest.mark.parametrize("slug", SLUGS)
def test_3_the_served_section_draws_the_tree_with_no_fallback(slug):
    story = openness_story(slug)
    t = visual_topic(story)
    sec = htmlit_deck.topic_sections(htmlit_deck.render(story, "deck.html"))[t["id"]]
    visual = _attr(sec, "data-visual")
    assert visual not in (None, "none"), f"{slug}: data-visual is {visual!r}"
    assert visual == htmlit_deck.kit()["deck"].general_relation(t), slug
    assert _hero_vis(sec) is not None, f"{slug}: no .stage > .hero.vis (the topic fell back to its plain kind)"


@pytest.mark.parametrize("slug", SLUGS)
def test_4_no_deny_list_word_in_the_fixture_or_its_drawn_section(slug):
    raw = _raw(slug)
    assert _deny_hits(raw) == [], f"{slug}.json: {_deny_hits(raw)}"
    story = openness_story(slug)
    for s in _strings(story):
        assert _deny_hits(s) == [], f"{slug}: {s!r}"
    sec = htmlit_deck.topic_sections(htmlit_deck.render(story, "deck.html"))[visual_topic(story)["id"]]
    shown = lxml.html.fragment_fromstring(sec).text_content()
    assert _deny_hits(shown) == [], f"{slug} section text: {_deny_hits(shown)}"


@pytest.mark.parametrize("slug", SLUGS)
def test_5_node_and_build_counts_equal_the_source_panel(slug):
    nodes, builds = EXPECTED[slug]
    story = openness_story(slug)
    t = visual_topic(story)
    assert len(tree_nodes(t["visual"]["hero"])) == nodes, f"{slug}: tree nodes"
    on = htmlit_deck.topic_sections(htmlit_deck.on_deck(story))[t["id"]]
    hero = _hero_vis(on)
    assert hero is not None, f"{slug}: no .hero.vis on the On deck"
    drawn = [el for el in hero.iter() if isinstance(el.tag, str) and _cls(el) & {"node", "layer"}]
    assert len(drawn) == nodes, f"{slug}: drawn node boxes {len(drawn)}"
    got = sorted({int(b) for b in re.findall(r'\sdata-b="(\d+)"', on)})
    assert got == list(range(builds)), f"{slug}: builds {got}, want {builds}"


# 6. The fit's height check (A5 review). general_fit's height estimate (_general_tall) and the stage's room
# (_general_room) are what lower the fit of a word-heavy hero, so their direction is pinned here: more words or a
# narrower width give a taller estimate, a chips row or a callout leaves less room, and the fit steps down from its
# table value for a word-heavy hero but never under the range's floor. A hero of the same shape with short words
# keeps the table's fit.
_SUB = "The guide drafts the plan with the member, then checks it against the plot list and the season's calendar"
_WORDY = {"part": "node", "label": "Step 1", "value": "A longer stage name to wrap", "sub": _SUB,
          "tags": ["Planning", "Checking"]}
_SHORT = {"part": "node", "label": "Step 1", "value": "Plan"}


def _two_columns(node, n):
    """A row of two one-column groups, each *n* copies of *node*."""
    group = {"part": "group", "columns": 1, "parts": [dict(node) for _ in range(n)]}
    return {"part": "row", "parts": [copy.deepcopy(group), copy.deepcopy(group)]}


def test_6_the_height_check_grows_with_words_steps_the_fit_down_and_keeps_the_floor():
    mod = htmlit_deck.kit()["deck"]
    tall, room, fit = mod._general_tall, mod._general_room, mod.general_fit
    assert tall(_WORDY, 300) > tall(_SHORT, 300)
    assert tall(_WORDY, 160) > tall(_WORDY, 380)
    assert tall(_two_columns(_WORDY, 3), 700) > tall(_two_columns(_WORDY, 3), 1120)
    assert tall(_two_columns(_WORDY, 3), 1120) > tall(_two_columns(_WORDY, 2), 1120)

    bare = {"hero": _SHORT}
    one = {**bare, "chips": ["One chip"]}
    assert room(one) < room(bare)
    assert room({**bare, "chips": ["A chip of some length"] * 12}) < room(one)
    assert room({**bare, "callout": {"kind": "note", "text": "One line."}}) < room(bare)

    lo = mod.GENERAL_FIT_RANGE[0]
    for n, table in ((3, mod.GENERAL_FIT_H[3]), (4, mod.GENERAL_FIT_H[4])):
        assert fit({"hero": _two_columns(_SHORT, n)}) == table, f"{n} short nodes a column keep the table's fit"
    heavy = fit({"hero": _two_columns(_WORDY, 3)})
    assert lo < heavy < mod.GENERAL_FIT_H[3], f"a word-heavy hero steps down from {mod.GENERAL_FIT_H[3]}: {heavy}"
    floor = {"hero": _two_columns(_WORDY, 5)}
    # Even at the floor the estimate is over the room, so only the range's floor stops the step-down.
    assert tall(floor["hero"], mod.GENERAL_FIT_HERO_W / lo) * lo > room(floor) * mod.GENERAL_FIT_SLACK
    assert fit(floor) == lo, "the fit never goes under the floor"
