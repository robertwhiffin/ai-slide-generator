"""General-purpose html-it decks through the kit (plan Task 6b, ``scripts/html_it_kit_patches/topic_kinds.py``).

The patch gives the vendored builder a general path: a general story (``"mode": "general"``, or a ``topics`` list
and no preset ``story`` object) builds one ``<section>`` per topic, by its kind, through the kit's own ``topic()``,
``clean_story``, acronym passes and rail. Every preset story still goes to html-it's own ``build`` unchanged.

This task renders the three brand kinds, ``title``, ``section`` and ``end`` (the content kinds arrive in Task 7a), so
every story built here holds only those three. Until Tellr's general branches land (Task 8b), ``render`` and the
other story-level readers still build a runbook from preset fields, so these tests build with
``htmlit_deck.kit()["deck"].build(story, htmlit_deck.PRESENTER_NAME)`` and read the deck only through the HTML
readers (plan corrections 5, 6 and 8).

The kind table the structure tests assert is the plan's ("The kind table"), not the template's markup verbatim; each
class the table keeps is checked against the template's own section, so the two cannot drift apart.

Goldens (test 11): one file per kind section, ``tests/unit/fixtures/htmlit_general/golden/<kind>_topic.html``. Once tests 2 to 10
pass, write them once with ``HTMLIT_REGEN_GOLDENS=1`` (the run writes the files and then fails on purpose, so a
regeneration can never pass silently), read and approve them, then run again without the variable.
"""
from __future__ import annotations

import copy
import html
import html.parser
import json
import os
import pathlib
import re

import pytest

from src.services import htmlit_deck, htmlit_general
from tests.unit import test_htmlit_general_contract as contract

REPO = pathlib.Path(__file__).resolve().parents[2]
FIXTURES = REPO / "tests/unit/fixtures/htmlit_general"
TEMPLATE = FIXTURES / "template-present-deck.html"
EXAMPLE_STORY = FIXTURES / "example_story.json"
GOLDEN = FIXTURES / "golden"
SHELL = htmlit_deck.KIT / "examples/demo-package/DEMO_DECK.html"
REGEN = os.environ.get("HTMLIT_REGEN_GOLDENS") == "1"

# The ten preset topic ids (plan ruling 4), which a general topic may never keep as its own id.
RULING_PRESET_IDS = {"title", "big-picture", "intro", "story", "live-demo", "one-decision", "platform", "phases",
                     "close", "end"}
GENERAL_ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")
# Ruling 13: the kit's GLOSSARY minus the Databricks-specific and health-specific entries.
NOT_GENERAL_GLOSSARY = {"UC", "AI/BI", "SA", "POV", "RN"}
LOGO_SLOT = '<span class="tellr-logo-slot" hidden></span>'

# ---------------------------------------------------------------------------------------------------------------
# The kind table, for the three kinds this task renders. Expected class set of a built section = its section
# classes + every class its body names + the chrome classes (+ ``links`` on content kinds, none here).
# ---------------------------------------------------------------------------------------------------------------
CHROME = {"captionbar", "caption", "notes", "pnum"}
KIND_TABLE = {
    "title": {
        "section": {"slide", "title-topic"},          # + "active" when first
        "body": {"hd", "eyebrow", "g", "byline", "tellr-logo-slot", "brand-shapes", "tri", "cir", "sq"},
        "from_tpl": {"hd", "eyebrow", "g", "byline", "brand-shapes", "tri", "cir", "sq"},
        "adds": {"tellr-logo-slot"},
        "drops": {"lockup"},
        "tpl_id": "title",
        "notes_heading": "Open the session",
    },
    "section": {
        "section": {"slide", "section-topic"},
        "body": {"hd", "eyebrow", "brand-shapes", "tri", "cir", "sq"},
        "from_tpl": {"hd", "eyebrow", "brand-shapes", "tri", "cir", "sq"},
        "adds": set(),
        "drops": set(),
        "tpl_id": "part-2",
        "notes_heading": "Mark the turn",
    },
    "end": {
        "section": {"slide", "end-topic"},
        "body": {"hd", "sub", "tellr-logo-slot"},
        "from_tpl": set(),
        "adds": {"hd", "sub", "tellr-logo-slot"},
        "drops": {"lockup", "legal"},
        "tpl_id": "end",
        "notes_heading": "Thank the room",
    },
}
TITLE_SAY = "Welcome, everyone. Thank you for the time today."
END_SAY = "Thank you, everyone."
END_CAPTION = "Thank you."

# ---------------------------------------------------------------------------------------------------------------
# Stories. Each holds only title, section and end topics.
# ---------------------------------------------------------------------------------------------------------------
# Every optional field set (the golden story).
FULL = {
    "mode": "general",
    "title": "Today's session, from goal to first step",
    "topics": [
        {"kind": "title", "id": "opening", "eyebrow": "Planning session",
         "title": "Today's session, from goal to first step", "accent": "from goal to first step",
         "subtitle": "Presented by the project team", "say": "Welcome, everyone. We start with the goal.",
         "cue": "Pause for introductions", "notes": "Thank the room and say who is presenting."},
        {"kind": "section", "id": "how-it-works", "title": "How it works", "say": "Now let us look at how it works.",
         "cue": "Wait for the room to settle", "notes": "A short pause between parts."},
        {"kind": "end", "id": "thanks", "title": "Thank you all", "subtitle": "Questions are welcome",
         "say": "Thank you, everyone, for your time.", "notes": "Leave this on screen while questions finish."},
    ],
}
# No optional field, no ids, and no "mode": a topics list and no preset story is general too (ruling 9).
MINIMAL = {
    "title": "Plan the first step",
    "topics": [
        {"kind": "title", "title": "Plan the first step"},
        {"kind": "section", "title": "How it works"},
        {"kind": "end"},
    ],
}
RAIL = {
    "mode": "general",
    "title": "Quarterly plan",
    "topics": [
        {"kind": "title", "id": "opening", "title": "Quarterly plan"},
        {"kind": "section", "id": "risks", "title": "Risks & next steps"},
        {"kind": "section", "id": "how", "title": "How it works"},
        {"kind": "end", "id": "thanks"},
    ],
}
PARTS = {
    "mode": "general",
    "title": "Quarterly plan",
    "topics": [
        {"kind": "title", "id": "opening", "title": "Quarterly plan"},
        {"kind": "section", "id": "why", "title": "Why now"},
        {"kind": "section", "id": "how", "title": "How it works"},
        {"kind": "end", "id": "thanks"},
        {"kind": "section", "id": "appendix", "eyebrow": "Appendix", "title": "Reference"},
    ],
}
# A section with no eyebrow after the appendix divider (a story T8a's check refuses, built here only to show that
# neither the appendix divider nor any section after end advances N: N counts the sections before end).
PARTS_AFTER_END = {
    "mode": "general",
    "title": "Quarterly plan",
    "topics": [
        {"kind": "title", "id": "opening", "title": "Quarterly plan"},
        {"kind": "section", "id": "why", "title": "Why now"},
        {"kind": "section", "id": "how", "title": "How it works"},
        {"kind": "end", "id": "thanks"},
        {"kind": "section", "id": "appendix", "eyebrow": "Appendix", "title": "Reference"},
        {"kind": "section", "id": "extra", "title": "More reference"},
    ],
}
OWN_EYEBROW = {
    "mode": "general",
    "title": "Quarterly plan",
    "topics": [
        {"kind": "title", "id": "opening", "title": "Quarterly plan"},
        {"kind": "section", "id": "deep", "eyebrow": "Deep dive", "title": "How it works"},
        {"kind": "end", "id": "thanks"},
    ],
}
ACRONYMS = {
    "mode": "general",
    "title": "Plan the launch — step by step",
    "deck": {"glossary": {"QBR": "quarterly business review"}},
    "topics": [
        {"kind": "title", "id": "opening", "title": "Plan the QBR agenda", "subtitle": "From 2025–2026"},
        {"kind": "section", "id": "again", "title": "QBR timing"},
        {"kind": "section", "id": "bare", "title": "UC and RN rollout"},
        {"kind": "section", "id": "dash", "title": "Plan the launch — step by step"},
        {"kind": "end", "id": "thanks"},
    ],
}
# The notes and the spoken lines each take their own first uses (DECK:1015-1028), so a slide's first use never
# hides the spelled-out term from the notes or the presenter's script.
NOTES_ACRONYMS = {
    "mode": "general",
    "title": "Quarterly plan",
    "deck": {"glossary": {"QBR": "quarterly business review"}},
    "topics": [
        {"kind": "title", "id": "opening", "title": "Plan the QBR agenda", "say": "The QBR sets the plan.",
         "notes": "The QBR opens the year."},
        {"kind": "section", "id": "again", "title": "QBR timing", "say": "Now the QBR timing.",
         "notes": "Set the QBR date."},
        {"kind": "end", "id": "thanks"},
    ],
}
ACCENT = {
    "mode": "general",
    "title": "Plan the first step",
    "topics": [
        {"kind": "title", "id": "opening", "title": "Plan the first step", "accent": "first step"},
        {"kind": "end", "id": "thanks"},
    ],
}
ACCENT_SPACES = {
    "mode": "general",
    "title": "Plan the first step",
    "topics": [
        {"kind": "title", "id": "opening", "title": " Plan the first step ", "accent": " first step "},
        {"kind": "end", "id": "thanks"},
    ],
}
NO_ACCENT = {
    "mode": "general",
    "title": "Plan the first step",
    "topics": [
        {"kind": "title", "id": "opening", "title": "Plan the first step"},
        {"kind": "end", "id": "thanks"},
    ],
}
BAD_IDS = {
    "mode": "general",
    "title": "Quarterly plan",
    "topics": [
        {"kind": "title", "id": "close", "title": "Quarterly plan"},
        {"kind": "section", "id": "Bad_Id", "title": "How it works"},
        {"kind": "end", "id": "thanks"},
    ],
}
NO_SHIMMER = {**copy.deepcopy(FULL), "deck": {"style": {"shimmer": False}}}

STORIES = {name: story for name, story in globals().copy().items()
           if name.isupper() and isinstance(story, dict) and "topics" in story}


# ---------------------------------------------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------------------------------------------
def _kit():
    return htmlit_deck.kit()["deck"]


def _need(name):
    """A name the topic_kinds patch adds to the kit; a missing one fails this test by name."""
    mod = _kit()
    if not hasattr(mod, name):
        pytest.fail(f"the vendored builder has no {name}: scripts/html_it_kit_patches/topic_kinds.py is not applied")
    return getattr(mod, name)


_BUILT: dict = {}


def _deck(name):
    """The kit-built deck for a named story, built once per run (each test that needs it fails, not errors)."""
    if name not in _BUILT:
        story = copy.deepcopy(STORIES[name])
        _BUILT[name] = _kit().build(story, htmlit_deck.PRESENTER_NAME)
        assert story == STORIES[name], "build() must not change the story it is given"
    return _BUILT[name]


def _sections(name):
    return htmlit_deck.topic_sections(_deck(name))


@pytest.fixture(scope="module")
def tpl_sections():
    return htmlit_deck.topic_sections(TEMPLATE.read_text(encoding="utf-8"))


class _Node:
    def __init__(self, tag, attrs):
        self.tag = tag
        self.attrs = dict(attrs)
        self.content = []  # text and child nodes, in order

    @property
    def children(self):
        return [c for c in self.content if isinstance(c, _Node)]

    @property
    def classes(self):
        return (self.attrs.get("class") or "").split()

    @property
    def text(self):
        return "".join(c if isinstance(c, str) else c.text for c in self.content)

    def all_classes(self):
        out = set(self.classes)
        for c in self.children:
            out |= c.all_classes()
        return out

    def find(self, cls):
        """Every descendant (self included) carrying class *cls*, in document order."""
        out = [self] if cls in self.classes else []
        for c in self.children:
            out += c.find(cls)
        return out


class _Tree(html.parser.HTMLParser):
    VOID = {"br", "img", "meta", "link", "input", "hr", "wbr", "source", "area", "col", "embed", "param", "track"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = _Node("#root", [])
        self.stack = [self.root]

    def handle_starttag(self, tag, attrs):
        node = _Node(tag, attrs)
        self.stack[-1].content.append(node)
        if tag not in self.VOID:
            self.stack.append(node)

    def handle_startendtag(self, tag, attrs):
        self.stack[-1].content.append(_Node(tag, attrs))

    def handle_endtag(self, tag):
        for i in range(len(self.stack) - 1, 0, -1):
            if self.stack[i].tag == tag:
                del self.stack[i:]
                return

    def handle_data(self, data):
        self.stack[-1].content.append(data)


def _tree(markup):
    t = _Tree()
    t.feed(markup)
    t.close()
    return t.root


def _section_node(section_html):
    nodes = _tree(section_html).children
    assert len(nodes) == 1 and nodes[0].tag == "section", "one <section> element"
    return nodes[0]


def _shape(node):
    """(tag, sorted classes) for an element, for child-order checks."""
    return node.tag, tuple(sorted(node.classes))


def _squash(text):
    return " ".join(text.split())


def _inner(markup, tag, cls=None):
    """The raw inner HTML of the first <tag class="cls"> (or bare <tag>) in *markup*."""
    opening = rf'<{tag} class="{re.escape(cls)}">' if cls else rf"<{tag}>"
    m = re.search(opening + r"(.*?)</" + tag + ">", markup, re.S)
    assert m, f"no {opening} in the section"
    return m.group(1)


def _opening(section_html):
    return section_html[:section_html.index(">") + 1]


def _ids(story):
    return list(_need("general_topic_ids")(copy.deepcopy(story["topics"])))


def _expected_headline(topic):
    """R-accent through the kit's own headline() and split_title() (DECK:285-296)."""
    k = _kit()
    title = topic["title"].strip()
    accent = (topic.get("accent") or "").strip()
    if accent:
        return k.headline(title[:-len(accent)].strip(), accent)
    return k.headline(*k.split_title(title))


def _part_numbers(topics):
    """The eyebrow each section topic shows: its own eyebrow, else "Part N" over the sections before end."""
    out, n, seen_end = [], 0, False
    for t in topics:
        if t["kind"] == "end":
            seen_end = True
        if t["kind"] != "section":
            continue
        if not seen_end:
            n += 1
        out.append(t.get("eyebrow") or f"Part {n}")
    return out


# ---------------------------------------------------------------------------------------------------------------
# 1. Preset decks stay byte-identical (T1's goldens, re-asserted here so a moved preset byte fails this file too)
# ---------------------------------------------------------------------------------------------------------------
@pytest.fixture(scope="module")
def preset_stories():
    return {"pov": contract._example("pov-package", "pov_story.json"),
            "demo": contract._example("demo-package", "demo_story.json")}


@pytest.mark.parametrize("which, golden", [("pov", contract.POV_DECK_SHA256), ("demo", contract.DEMO_DECK_SHA256)])
def test_1_preset_decks_render_the_bytes_frozen_at_dcde4fcf(which, golden, preset_stories):
    htmlit_deck.clear_build_cache()
    try:
        assert contract._sha(htmlit_deck.render(copy.deepcopy(preset_stories[which]), "deck.html")) == golden
    finally:
        htmlit_deck.clear_build_cache()


def test_1_the_preset_writer_prompt_is_frozen_at_dcde4fcf():
    assert contract._sha(htmlit_deck.build_prompt(dict(contract.PAYLOAD))) == contract.WRITER_PROMPT_SHA256


# ---------------------------------------------------------------------------------------------------------------
# 2. Dispatch, and a general [title, section, end] story builds
# ---------------------------------------------------------------------------------------------------------------
def test_2_is_general_chooses_the_general_path_by_mode_or_by_a_topics_list_without_a_preset_story(preset_stories):
    is_general = _need("is_general")
    topics = [{"kind": "title", "title": "A deck"}]
    assert is_general({"mode": "general", "topics": topics}) is True
    assert is_general({"topics": topics}) is True
    assert is_general({"mode": "general"}) is True
    assert is_general(preset_stories["pov"]) is False
    assert is_general(preset_stories["demo"]) is False
    assert is_general({"topics": topics, "story": {"company": "A company"}}) is False
    assert is_general({"topics": "not a list"}) is False
    for not_a_story in (None, [], "general", 3):
        assert is_general(not_a_story) is False


def test_2_a_general_title_section_end_story_builds_three_brand_sections_in_order():
    deck = _deck("MINIMAL")
    topics = htmlit_deck.topics_from_deck(deck)
    assert [t.id for t in topics] == _ids(MINIMAL) == ["title-1", "section-1", "end-1"]
    sections = htmlit_deck.topic_sections(deck)
    assert list(sections) == ["title-1", "section-1", "end-1"]
    classes = [_section_node(s).attrs["class"] for s in sections.values()]
    assert classes == ["slide title-topic active", "slide section-topic", "slide end-topic"]
    hidden = [_section_node(s).attrs["aria-hidden"] for s in sections.values()]
    assert hidden == ["false", "true", "true"]
    assert sum(s.count('aria-hidden="false"') for s in sections.values()) == 1
    assert deck.count('aria-hidden="false"') == 1
    for (tid, section), kind in zip(sections.items(), ("title", "section", "end")):
        assert _opening(section).count(f'data-slide-id="{tid}" data-topic-kind="{kind}"') == 1
        assert section.count("<section") == 1, "sections never nest"
        assert "data-b=" not in section, "the brand kinds have no builds"
    assert htmlit_deck.line_ids(deck) == {f"{tid}/{x}" for tid in sections for x in ("settled", "whole", "notes")}
    assert _kit().whole_say_gaps(deck) == []


def test_2_the_general_build_swaps_the_presenter_name_and_honours_the_shimmer_switch():
    deck = _deck("FULL")
    assert f'data-notes-url="{htmlit_deck.PRESENTER_NAME}"' in deck
    assert "DEMO_DECK_presenter.html" not in deck
    assert '<html lang="en" data-theme="warm">' in deck
    assert '<html lang="en" data-theme="warm" class="no-shimmer">' in _deck("NO_SHIMMER")


def test_2_the_general_css_sits_in_its_own_style_block_after_the_shell_style_and_before_head_ends():
    css = _need("GENERAL_CSS")
    deck = _deck("FULL")
    block = f'<style id="htmlit-general">{css}</style>'
    assert deck.count(block) == 1
    assert deck.count('<style id="htmlit-general">') == 1
    at = deck.index(block)
    head_end = deck.index("</head>")
    assert at < head_end
    assert deck[at + len(block):head_end].strip() == "", "the block is the last thing in <head>"
    assert deck.index("</style>") < at, "the shell's own <style> comes first"


# ---------------------------------------------------------------------------------------------------------------
# 3. The kind table: child order, class set, dropped classes, which field fills each part, kept classes in TPL
# ---------------------------------------------------------------------------------------------------------------
CASES = [(story, i) for story in ("FULL", "MINIMAL") for i in range(3)]


@pytest.mark.parametrize("name, index", CASES, ids=[f"{s}-{i}" for s, i in CASES])
def test_3_each_brand_section_matches_the_kind_table(name, index, tpl_sections):
    story = STORIES[name]
    topic = story["topics"][index]
    kind = topic["kind"]
    row = KIND_TABLE[kind]
    tid = _ids(story)[index]
    section_html = _sections(name)[tid]
    sec = _section_node(section_html)

    # The section element (kind table, "Optional parts").
    expected_section = row["section"] | ({"active"} if index == 0 else set())
    assert set(sec.classes) == expected_section
    assert sec.attrs["data-slide-id"] == tid
    assert sec.attrs["data-topic-kind"] == kind
    assert _opening(section_html).count(f'data-slide-id="{tid}" data-topic-kind="{kind}"') == 1
    assert sec.attrs["aria-hidden"] == ("false" if index == 0 else "true")
    label = {"title": "Title", "end": "End"}.get(kind, topic.get("title"))
    assert sec.attrs["aria-label"] == label
    assert f'aria-label="{html.escape(label, quote=True)}"' in _opening(section_html), "escaped exactly once"
    caption = {"title": topic.get("title"), "section": topic.get("title"), "end": END_CAPTION}[kind]
    assert sec.attrs["data-settled-caption"] == caption
    default_say = {"title": TITLE_SAY, "section": topic.get("title"), "end": END_SAY}[kind]
    assert sec.attrs["data-settled-say"] == (topic.get("say") or default_say)
    if topic.get("cue"):
        assert sec.attrs["data-settled-cue"] == topic["cue"]
    else:
        assert "data-settled-cue" not in sec.attrs
    attrs = section_html[len("<section"):section_html.index(">")]
    assert htmlit_deck._topic_says(section_html, tid, attrs, {}) == (topic.get("say") or default_say)

    # Class set: exactly the formula's, no dropped class, and every kept class is in TPL's section of the kind.
    expected = expected_section | row["body"] | CHROME
    assert sec.all_classes() == expected
    assert not sec.all_classes() & row["drops"]
    tpl = _section_node(tpl_sections[row["tpl_id"]])
    tpl_classes = tpl.all_classes()
    assert row["from_tpl"] <= tpl_classes, "the kind table's kept classes come from TPL's section"
    assert expected - row["adds"] <= tpl_classes, "every class the table does not add is in TPL's section"
    assert row["drops"] <= tpl_classes, "a dropped class is one TPL's section has"

    # Child order, and which field fills each part.
    kids = sec.children
    hd = kids[0]
    assert (hd.tag, hd.classes) == ("header", ["hd"])
    if kind == "title":
        assert [_shape(k) for k in kids] == [
            ("header", ("hd",)), ("div", ("byline",)), ("span", ("tellr-logo-slot",)), ("div", ("brand-shapes",)),
            ("div", ("captionbar",)), ("aside", ("notes",)), ("span", ("pnum",))]
        assert [_shape(k) for k in hd.children] == [("div", ("eyebrow",)), ("h1", ())]
        assert _inner(section_html, "div", "eyebrow") == html.escape(topic.get("eyebrow") or "", quote=True)
        assert _inner(section_html, "h1") == _expected_headline(topic)
        byline = kids[1]
        assert [_shape(k) for k in byline.children] == [("b", ())]
        assert _inner(section_html, "b") == html.escape(topic.get("subtitle") or "", quote=True)
        assert byline.text == (topic.get("subtitle") or "")
        assert section_html.count(LOGO_SLOT) == 1
        assert kids[2].attrs == {"class": "tellr-logo-slot", "hidden": None} and kids[2].content == []
        assert [_shape(k) for k in kids[3].children] == [("i", ("tri",)), ("i", ("cir",)), ("i", ("sq",))]
    elif kind == "section":
        assert [_shape(k) for k in kids] == [
            ("header", ("hd",)), ("div", ("brand-shapes",)), ("div", ("captionbar",)), ("aside", ("notes",)),
            ("span", ("pnum",))]
        assert [_shape(k) for k in hd.children] == [("div", ("eyebrow",)), ("h1", ())]
        assert hd.children[0].text == _part_numbers(story["topics"])[
            [t["kind"] for t in story["topics"][:index + 1]].count("section") - 1]
        assert _inner(section_html, "h1") == html.escape(topic["title"], quote=True), "a plain h1, no span.g"
        assert [_shape(k) for k in kids[1].children] == [("i", ("tri",)), ("i", ("cir",)), ("i", ("sq",))]
    else:
        assert [_shape(k) for k in kids] == [
            ("header", ("hd",)), ("span", ("tellr-logo-slot",)), ("div", ("captionbar",)), ("aside", ("notes",)),
            ("span", ("pnum",))]
        assert [_shape(k) for k in hd.children] == [("h1", ()), ("p", ("sub",))]
        assert _inner(section_html, "h1") == html.escape(
            topic.get("title") or htmlit_general.NEUTRAL_END["title"], quote=True), "a plain h1, no span.g"
        assert _inner(section_html, "p", "sub") == html.escape(
            topic.get("subtitle") or htmlit_general.NEUTRAL_END["subtitle"], quote=True)
        assert section_html.count(LOGO_SLOT) == 1
        assert kids[1].attrs == {"class": "tellr-logo-slot", "hidden": None} and kids[1].content == []

    # The chrome every section ends with.
    assert [_shape(k) for k in kids[-3].children] == [("div", ("caption",))]
    assert '<div class="captionbar"><div class="caption" aria-live="polite"></div></div>' in section_html
    aside = kids[-2]
    assert section_html.count('<aside class="notes" ') == 1
    assert aside.attrs["data-notes-for"] == tid
    assert [_shape(k) for k in aside.children] == [("h2", ()), ("p", ())]
    assert aside.children[0].text == row["notes_heading"]
    assert _inner(section_html, "p") == html.escape(topic.get("notes") or "", quote=True)
    assert section_html.rstrip().endswith('<span class="pnum"></span>\n    </section>')
    assert section_html.count('<span class="pnum"></span>') == 1


def test_3_empty_optional_parts_are_emitted_with_nothing_between_their_tags():
    sections = _sections("MINIMAL")
    title, end = sections["title-1"], sections["end-1"]
    assert _inner(title, "div", "eyebrow") == ""
    assert _inner(title, "b") == ""
    assert '<div class="byline"><b></b></div>' in title
    for section in sections.values():
        assert _inner(section, "p") == "", "an empty notes paragraph holds nothing"
    assert LOGO_SLOT in title and LOGO_SLOT in end


def test_3_the_logo_slot_constant_is_exactly_the_hidden_span():
    assert _need("GENERAL_LOGO_SLOT") == LOGO_SLOT


# ---------------------------------------------------------------------------------------------------------------
# 4. No Databricks on a general deck
# ---------------------------------------------------------------------------------------------------------------
_NOT_SHOWN = [re.compile(p, re.S | re.I) for p in (r"<style\b.*?</style>", r"<script\b.*?</script>",
                                                       r"<symbol\b.*?</symbol>", r"<!--.*?-->")]


@pytest.mark.parametrize("name", ["FULL", "MINIMAL"])
def test_4_a_general_deck_carries_no_databricks_content(name):
    deck = _deck(name)
    shown = deck
    for pat in _NOT_SHOWN:
        shown = pat.sub("", shown)
    for word in ("Databricks", "FY27", "4 C's", "4 C&#x27;s", "4 C&#39;s"):
        assert word not in shown, f"{word!r} is on a general deck"
    assert "#db-lockup" not in deck
    for section in htmlit_deck.topic_sections(deck).values():
        assert 'class="lockup"' not in section and 'class="legal"' not in section
    titles = re.findall(r"<title>(.*?)</title>", deck, re.S)
    assert titles == [html.escape(STORIES[name]["title"], quote=True)], "the tab title is the story title alone"
    assert "&middot;" not in titles[0] and "demo deck" not in titles[0] and "point of view" not in titles[0]


# ---------------------------------------------------------------------------------------------------------------
# 5. Topic ids
# ---------------------------------------------------------------------------------------------------------------
def test_5_preset_ids_are_the_ten_reserved_ids():
    assert set(_need("PRESET_IDS")) == RULING_PRESET_IDS


def test_5_general_topic_ids_keep_a_valid_unique_own_id_and_replace_the_rest_with_kind_and_number():
    topics = [
        {"kind": "title", "id": "opening"},       # kept
        {"kind": "section", "id": "opening"},     # a duplicate of an earlier id; section-1 is a later own id
        {"kind": "section", "id": "Bad_Id"},      # not the general form (upper case, underscore)
        {"kind": "end", "id": "-lead"},           # starts with a dash
        {"kind": "section", "id": "a" * 41},      # too long
        {"kind": "section", "id": "close"},       # a preset id
        {"kind": "end"},                          # no id
        {"kind": "section", "id": "section-1"},   # kept, so no generated id may take it
        {"kind": "title", "id": 7},               # not a string
        {"kind": "section", "id": "b" * 40},      # the longest valid id, kept
    ]
    before = copy.deepcopy(topics)
    ids = _need("general_topic_ids")(topics)
    assert topics == before, "general_topic_ids must not change its input"
    assert list(ids) == ["opening", "section-2", "section-3", "end-1", "section-4", "section-5", "end-2",
                         "section-1", "title-1", "b" * 40]
    assert list(_need("general_topic_ids")(copy.deepcopy(topics))) == list(ids), "deterministic"
    assert len(set(ids)) == len(ids)
    for tid in ids:
        assert GENERAL_ID.match(tid) and htmlit_deck._TOPIC_ID.match(tid)


@pytest.mark.parametrize("preset_id", sorted(RULING_PRESET_IDS))
def test_5_every_preset_id_becomes_kind_and_number(preset_id):
    assert list(_need("general_topic_ids")([{"kind": "section", "id": preset_id}])) == ["section-1"]


def test_5_the_built_deck_uses_the_general_ids():
    sections = _sections("BAD_IDS")
    assert list(sections) == _ids(BAD_IDS) == ["title-1", "section-1", "thanks"]
    for tid in sections:
        assert htmlit_deck._TOPIC_ID.match(tid)


# ---------------------------------------------------------------------------------------------------------------
# 6. Acronyms and long dashes
# ---------------------------------------------------------------------------------------------------------------
def test_6_the_general_glossary_is_the_kit_glossary_without_databricks_and_health_entries():
    k = _kit()
    assert _need("GENERAL_GLOSSARY") == {a: v for a, v in k.GLOSSARY.items() if a not in NOT_GENERAL_GLOSSARY}


def test_6_a_general_deck_spells_out_its_own_acronyms_once_and_never_the_databricks_ones():
    sections = _sections("ACRONYMS")
    glossary = ACRONYMS["deck"]["glossary"]
    title_h1 = _squash(_tree(_inner(sections["opening"], "h1")).text)
    expected, _ = _kit().expand_acronyms("Plan the QBR agenda", glossary)
    assert "quarterly business review" in expected  # the oracle itself spells it out
    assert title_h1 == _squash(expected)
    assert _squash(_tree(_inner(sections["again"], "h1")).text) == "QBR timing", "only the first use is spelled out"
    bare = sections["bare"]
    assert _squash(_tree(_inner(bare, "h1")).text) == "UC and RN rollout"
    deck_sections = "".join(sections.values())
    for full in ("Unity Catalog", "registered nurse", "solutions architect", "point of view"):
        assert full not in deck_sections


def test_6_the_notes_and_the_spoken_lines_spell_out_an_acronym_at_their_own_first_use():
    sections = _sections("NOTES_ACRONYMS")
    glossary = NOTES_ACRONYMS["deck"]["glossary"]
    spell = lambda text: _kit().expand_acronyms(text, glossary)[0]
    assert "quarterly business review (QBR)" in spell("The QBR opens the year.")  # the oracle spells it out
    # The slide's first use is the title's h1, yet the first note and the first spoken line still spell it out.
    assert _squash(_tree(_inner(sections["opening"], "h1")).text) == _squash(spell("Plan the QBR agenda"))
    assert html.unescape(_inner(sections["opening"], "p")) == spell("The QBR opens the year.")
    assert html.unescape(_inner(sections["again"], "p")) == "Set the QBR date.", "only the first note spells it out"
    # The spoken pass reads captions and says in attribute order: the title's settled caption is the first spoken use.
    opening = _section_node(sections["opening"]).attrs
    assert opening["data-settled-caption"] == spell("Plan the QBR agenda")
    assert opening["data-settled-say"] == "The QBR sets the plan."
    assert _section_node(sections["again"]).attrs["data-settled-say"] == "Now the QBR timing."


def test_6_long_dashes_are_removed_from_every_story_string():
    deck = _deck("ACRONYMS")
    sections = htmlit_deck.topic_sections(deck)
    joined = "".join(sections.values())
    assert "—" not in joined and "–" not in joined
    assert _squash(_tree(_inner(sections["dash"], "h1")).text) == "Plan the launch, step by step"
    assert _squash(_tree(_inner(sections["opening"], "b")).text) == "From 2025 to 2026"
    assert re.findall(r"<title>(.*?)</title>", deck, re.S) == ["Plan the launch, step by step"]


# ---------------------------------------------------------------------------------------------------------------
# 7. The rail
# ---------------------------------------------------------------------------------------------------------------
def test_7_the_rail_has_one_button_per_section_with_the_kind_table_labels():
    deck = _deck("RAIL")
    navs = re.findall(r'  <nav class="rail" id="rail" aria-label="Topics">.*?</nav>', deck, re.S)
    assert len(navs) == 1 and deck.count('<nav class="rail"') == 1
    buttons = _tree(navs[0]).children[0].children
    labels = ["Title", "Risks & next steps", "How it works", "End"]
    assert len(buttons) == len(htmlit_deck.topic_sections(deck)) == len(labels)
    for i, (button, label) in enumerate(zip(buttons, labels)):
        assert button.attrs["data-topic"] == str(i)
        rl = button.children[0]
        assert rl.classes == ["rl"]
        numbers = rl.find("n")
        if i == 0:
            assert numbers == [] and button.attrs.get("aria-current") == "true"
            assert rl.text == label
        else:
            assert [n.text for n in numbers] == [str(i + 1)] and "aria-current" not in button.attrs
            assert rl.text == str(i + 1) + label
    assert '<span class="rl"><span class="n">2</span>Risks &amp; next steps</span>' in navs[0], "escaped once"
    assert 'aria-label="Risks &amp; next steps"' in htmlit_deck.topic_sections(deck)["risks"]


# ---------------------------------------------------------------------------------------------------------------
# 8. Section eyebrows
# ---------------------------------------------------------------------------------------------------------------
def _eyebrow(section_html):
    return _tree(_inner(section_html, "div", "eyebrow")).text


def test_8_sections_count_parts_before_end_and_an_appendix_divider_shows_its_own_eyebrow():
    sections = _sections("PARTS")
    assert list(sections) == ["opening", "why", "how", "thanks", "appendix"], "a topic after end is built"
    assert [_eyebrow(sections[t]) for t in ("why", "how", "appendix")] == ["Part 1", "Part 2", "Appendix"]
    assert _part_numbers(PARTS["topics"]) == ["Part 1", "Part 2", "Appendix"]
    assert _section_node(sections["appendix"]).attrs["aria-label"] == "Reference"
    assert set(_section_node(sections["appendix"]).classes) == {"slide", "section-topic"}


def test_8_neither_the_appendix_divider_nor_a_later_section_advances_the_part_number():
    sections = _sections("PARTS_AFTER_END")
    assert [_eyebrow(sections[t]) for t in ("why", "how", "appendix", "extra")] == [
        "Part 1", "Part 2", "Appendix", "Part 2"]
    assert _part_numbers(PARTS_AFTER_END["topics"]) == ["Part 1", "Part 2", "Appendix", "Part 2"]


def test_8_a_section_with_its_own_eyebrow_shows_it():
    assert _eyebrow(_sections("OWN_EYEBROW")["deep"]) == "Deep dive"


# ---------------------------------------------------------------------------------------------------------------
# 9. The title accent
# ---------------------------------------------------------------------------------------------------------------
def test_9_an_accent_is_kept_whole_in_the_span_and_without_one_split_title_decides():
    general_headline = _need("general_headline")
    want = 'Plan the <span class="g">first step</span>'
    assert _inner(_sections("ACCENT")["opening"], "h1") == want
    assert _inner(_sections("ACCENT_SPACES")["opening"], "h1") == want
    assert general_headline(ACCENT["topics"][0]) == want
    assert general_headline(ACCENT_SPACES["topics"][0]) == want
    k = _kit()
    split = k.headline(*k.split_title("Plan the first step"))
    assert split == 'Plan <span class="g">the first step</span>'
    assert _inner(_sections("NO_ACCENT")["opening"], "h1") == split
    assert general_headline(NO_ACCENT["topics"][0]) == split


# ---------------------------------------------------------------------------------------------------------------
# 10. GENERAL_CSS colours only through kit variables, and restates every hard-coded brand-topic colour
# ---------------------------------------------------------------------------------------------------------------
# The shell lines R-css lists (SHELL:279, 284, 286, 288, 294, 302, 303, 306).
R_CSS_LINES = [279, 284, 286, 288, 294, 302, 303, 306]
LITERAL = re.compile(r"#[0-9A-Fa-f]{3,8}\b|\brgba?\(|\bhsla?\(")
KIND_CLASS = {"title": "title-topic", "section": "section-topic", "end": "end-topic"}
COLOUR_PROPS = {"color", "background", "background-color"}
# Only the brief's keywords: inherit, initial, unset and revert can resolve to a browser default colour (canvastext,
# buttontext) that no look reaches, which is what R-css rules out.
KEYWORDS = {"transparent", "currentcolor"}


def _split_top(text, sep=","):
    """*text* split on *sep* outside parentheses, brackets and quotes."""
    out, depth, quote, cur = [], 0, None, []
    for ch in text:
        if quote:
            quote = None if ch == quote else quote
        elif ch in "\"'":
            quote = ch
        elif ch in "([":
            depth += 1
        elif ch in ")]":
            depth -= 1
        elif ch == sep and depth == 0:
            out.append("".join(cur))
            cur = []
            continue
        cur.append(ch)
    out.append("".join(cur))
    return [p.strip() for p in out]


def _rules(css):
    """Every style rule as (selectors, [(property, value)], start offset), @media blocks flattened."""
    css = re.sub(r"/\*.*?\*/", lambda m: " " * len(m.group(0)), css, flags=re.S)
    out, i = [], 0
    while True:
        a = css.find("{", i)
        if a == -1:
            return out
        head = css[i:a].strip()
        depth, j = 1, a + 1
        while depth:
            depth += {"{": 1, "}": -1}.get(css[j], 0)
            j += 1
        body = css[a + 1:j - 1]
        if head.startswith("@"):
            out += [(s, d, a + 1 + at) for s, d, at in _rules(body)] if "{" in body else []
        else:
            decls = []
            for part in _split_top(body, ";"):
                if ":" in part:
                    prop, value = part.split(":", 1)
                    decls.append((prop.strip().lower(), value.strip()))
            out.append((_split_top(head), decls, i + (len(css[i:a]) - len(css[i:a].lstrip()))))
        i = j


def _compounds(selector):
    """A selector's compound selectors, combinators dropped (whitespace and > + ~ outside parentheses)."""
    out, depth, quote, cur = [], 0, None, ""
    for ch in selector:
        if quote:
            quote = None if ch == quote else quote
        elif ch in "\"'":
            quote = ch
        elif ch in "([":
            depth += 1
        elif ch in ")]":
            depth -= 1
        elif depth == 0 and (ch.isspace() or ch in ">+~"):
            if cur:
                out.append(cur)
            cur = ""
            continue
        cur += ch
    if cur:
        out.append(cur)
    return [c.replace("'", '"') for c in out]


def _specificity(selector):
    """(ids, classes and attributes and pseudo-classes, types) of one selector; :is/:not/:has take their argument's."""
    a = b = c = 0
    i, s = 0, selector
    start = True
    while i < len(s):
        ch = s[i]
        if ch.isspace() or ch in ">+~":
            start = True
            i += 1
            continue
        if ch == "#":
            a += 1
            i += 1
            while i < len(s) and (s[i].isalnum() or s[i] in "-_"):
                i += 1
        elif ch == ".":
            b += 1
            i += 1
            while i < len(s) and (s[i].isalnum() or s[i] in "-_"):
                i += 1
        elif ch == "[":
            b += 1
            i = s.index("]", i) + 1
        elif s.startswith("::", i):
            c += 1
            i += 2
            while i < len(s) and (s[i].isalnum() or s[i] == "-"):
                i += 1
        elif ch == ":":
            m = re.match(r":([\w-]+)(\()?", s[i:])
            name, call = m.group(1), m.group(2)
            i += len(m.group(0))
            if call:
                depth, j = 1, i
                while depth:
                    depth += {"(": 1, ")": -1}.get(s[j], 0)
                    j += 1
                arg = s[i:j - 1]
                i = j
                if name in ("is", "not", "has", "matches"):
                    best = max((_specificity(x) for x in _split_top(arg)), default=(0, 0, 0))
                    a, b, c = a + best[0], b + best[1], c + best[2]
                elif name != "where":
                    b += 1
            else:
                b += 1
        elif ch == "*":
            i += 1
        else:
            if start:
                c += 1
            while i < len(s) and (s[i].isalnum() or s[i] in "-_"):
                i += 1
        start = False
    return a, b, c


def _shell_brand_rules():
    """[(line, selector, kind, tail compounds, property)] for each shell declaration that hard-codes a colour on a
    brand topic (title, section, end), leaving out the parts a general deck drops (the lockup and the legal line)."""
    text = SHELL.read_text(encoding="utf-8")
    start = text.index("<style>") + len("<style>")
    css = text[start:text.index("</style>", start)]
    out = []
    for selectors, decls, at in _rules(css):
        line = text.count("\n", 0, start + at) + 1
        for sel in selectors:
            comps = _compounds(sel)
            for i, comp in enumerate(comps):
                kinds = [k for k, cls in KIND_CLASS.items()
                         if re.search(r"\." + cls + r"(?![\w-])", comp) and ":not(" not in comp]
                if kinds:
                    break
            else:
                continue
            tail = comps[i + 1:]
            if any(re.search(r"\.(lockup|legal)\b", t) for t in tail):
                continue
            for prop, value in decls:
                if LITERAL.search(value):
                    out.append((line, sel, kinds[0], tail, prop))
    return out


def _general_rules_for(kind, tail):
    """[(selector, decls)] for each GENERAL_CSS selector on a general section of *kind* followed by *tail*."""
    out = []
    for selectors, decls, _ in _rules(_need("GENERAL_CSS")):
        for sel in selectors:
            comps = _compounds(sel)
            at = [i for i, comp in enumerate(comps) if "[data-topic-kind" in comp]
            if not at:
                continue
            i = at[-1]
            comp = comps[i]
            named = (re.search(r"\." + KIND_CLASS[kind] + r"(?![\w-])", comp) or f'data-topic-kind="{kind}"' in comp) \
                if kind else True
            if named and [x.replace(" ", "") for x in comps[i + 1:]] == [x.replace(" ", "") for x in tail]:
                out.append((sel, decls))
    return out


def _value(kind, tail, prop):
    """The last value GENERAL_CSS gives *prop* on *kind*'s *tail*, else None (the cascade's winner among equals)."""
    found = None
    for _, decls in _general_rules_for(kind, tail):
        for p, v in decls:
            if p == prop:
                found = v
    return found


def _norm(value):
    v = re.sub(r"\s*!important\s*$", "", value.strip())
    v = re.sub(r"\s+", " ", v)
    return re.sub(r"\s*([(),])\s*", r"\1", v).replace(",", ", ").lower()


def _colour_ok(value):
    v = re.sub(r"\s*!important\s*$", "", value.strip())
    if v.lower() in KEYWORDS:
        return True
    m = re.fullmatch(r"var\(\s*--[\w-]+\s*(?:,(.*))?\)", v, re.S)
    if m:
        return m.group(1) is None or _colour_ok(m.group(1))
    if v.lower().startswith("color-mix(") and v.endswith(")"):
        parts = _split_top(v[len("color-mix("):-1])
        if len(parts) != 3 or not re.fullmatch(r"in\s+[\w-]+(\s+(shorter|longer|increasing|decreasing)\s+hue)?",
                                                 parts[0]):
            return False
        return all(_colour_ok(re.sub(r"^\d+(\.\d+)?%\s+|\s+\d+(\.\d+)?%$", "", p.strip())) for p in parts[1:])
    return False


def test_10_general_css_holds_no_colour_literal():
    css = _need("GENERAL_CSS")
    assert isinstance(css, str) and css.strip()
    for pattern in (r"#[0-9A-Fa-f]{3,8}\b", r"\brgba?\(", r"\bhsla?\(", r"\bwhite\b", r"\bblack\b"):
        assert not re.search(pattern, css), f"GENERAL_CSS matches {pattern}"


def test_10_every_colour_value_in_general_css_is_a_kit_variable_a_mix_of_them_transparent_or_currentcolor():
    rules = _rules(_need("GENERAL_CSS"))
    assert rules
    checked = 0
    for selectors, decls, _ in rules:
        for prop, value in decls:
            if prop in COLOUR_PROPS or prop.startswith("--"):
                if prop.startswith("--") and re.fullmatch(r"-?[\d.]+(px|%|em|rem|s|ms)?", value):
                    continue  # a number, not a colour
                if prop.startswith("background") and value.strip().lower() == "none":
                    continue
                assert _colour_ok(value), f"{', '.join(selectors)} {{{prop}: {value}}} is not a kit variable colour"
                checked += 1
    assert checked


def test_10_the_shell_hard_codes_brand_colours_exactly_on_the_lines_r_css_lists():
    assert sorted({line for line, *_ in _shell_brand_rules()}) == R_CSS_LINES


def test_10_general_css_restates_each_hard_coded_brand_colour_per_kind_at_least_as_specifically():
    missing = []
    for line, sel, kind, tail, prop in _shell_brand_rules():
        rules = [(s, d) for s, d in _general_rules_for(kind, tail) if any(p == prop for p, _ in d)]
        if not rules:
            missing.append(f"SHELL:{line} {sel} {{{prop}}}")
            continue
        assert max(_specificity(s) for s, _ in rules) >= _specificity(sel), (
            f"SHELL:{line} {sel}: GENERAL_CSS's {[s for s, _ in rules]} is less specific")
    assert not missing, "GENERAL_CSS has no general-section rule for: " + "; ".join(missing)


def test_10_on_ground_is_paper_in_light_and_ink_in_dark_and_carries_the_light_text():
    light = dark = None
    for selectors, decls, _ in _rules(_need("GENERAL_CSS")):
        for sel in selectors:
            s = sel.replace("'", '"')
            for prop, value in decls:
                if prop != "--on-ground" or "section[data-topic-kind]" not in s:
                    continue
                if 'html:not([data-theme="dark"])' in s:
                    light = _norm(value)
                elif 'html[data-theme="dark"]' in s:
                    dark = _norm(value)
    assert light == "var(--paper)"
    assert dark == "var(--ink)"
    for kind, tail in (("title", []), ("section", []), ("end", []), ("title", ["h1"]), ("section", ["h1"]),
                       ("title", [".byline", "b"])):
        assert _norm(_value(kind, tail, "color") or "") == "var(--on-ground)", f"{kind} {' '.join(tail)} color"


def test_10_the_brand_shapes_and_eyebrows_take_the_r_css_values():
    assert _norm(_value("title", [".brand-shapes", "i"], "background") or "") == "var(--accent)"
    assert _norm(_value("section", [".brand-shapes", "i"], "background") or "") == _norm(
        "color-mix(in oklab, var(--on-ground) 8%, transparent)")
    for kind in ("title", "section"):
        assert _norm(_value(kind, [".eyebrow"], "color") or "") == _norm(
            "color-mix(in oklab, var(--accent) 45%, var(--on-ground))")


def _hides(kind, tail_end):
    """True when a GENERAL_CSS rule on a general section (of *kind*, or any kind when None) whose selector ends with
    *tail_end* sets display:none."""
    for selectors, decls, _ in _rules(_need("GENERAL_CSS")):
        for sel in selectors:
            comps = _compounds(sel)
            at = [i for i, comp in enumerate(comps) if "[data-topic-kind" in comp]
            if not at or not comps[-1].replace(" ", "").endswith(tail_end):
                continue
            if kind and not any(re.search(r"\." + KIND_CLASS[kind] + r"(?![\w-])", c)
                                or f'data-topic-kind="{kind}"' in c for c in comps[:-1] or comps):
                continue
            if any(p == "display" and _norm(v) == "none" for p, v in decls):
                return True
    return False


def test_10_general_css_hides_the_empty_eyebrow_byline_and_end_subtitle():
    assert _hides(None, ".eyebrow:empty")
    assert _hides(None, ".byline:has(>b:empty)")
    assert _hides("end", ".sub:empty")


# ---------------------------------------------------------------------------------------------------------------
# 11. Goldens: one file per kind section, written once with HTMLIT_REGEN_GOLDENS=1, then frozen
# ---------------------------------------------------------------------------------------------------------------
GOLDENS = [("title", "opening"), ("section", "how-it-works"), ("end", "thanks")]


@pytest.mark.parametrize("kind, tid", GOLDENS, ids=[k for k, _ in GOLDENS])
def test_11_each_kind_section_equals_its_approved_golden(kind, tid):
    section = _sections("FULL")[tid]
    path = GOLDEN / f"{kind}_topic.html"
    if REGEN:
        GOLDEN.mkdir(parents=True, exist_ok=True)
        path.write_bytes(section.encode("utf-8"))
        pytest.fail(f"wrote {path}; read and approve it, then run again without HTMLIT_REGEN_GOLDENS")
    assert path.is_file(), (f"{path} is missing: once tests 2 to 10 pass, write it with HTMLIT_REGEN_GOLDENS=1, "
                            "read and approve it, then run again without the variable")
    assert section == path.read_bytes().decode("utf-8")


# ---------------------------------------------------------------------------------------------------------------
# The worked example story (Work item 5). Content kinds render in Task 7a, so here it is checked as data only.
# ---------------------------------------------------------------------------------------------------------------
@pytest.fixture(scope="module")
def example():
    return json.loads(EXAMPLE_STORY.read_text(encoding="utf-8"))


def test_the_example_story_has_the_planned_topics_in_order(example):
    assert example["mode"] == "general"
    assert isinstance(example["title"], str) and example["title"].strip()
    topics = example["topics"]
    assert [t["id"] for t in topics] == ["opening", "agenda", "how-it-works", "options", "inputs", "first-step",
                                         "thanks"]
    assert [t["kind"] for t in topics] == ["title", "points", "section", "compare", "figures", "close", "end"]
    assert example["deck"]["builds"] == {"level": "medium", "topics": ["options"]}
    assert set(t["kind"] for t in topics) <= set(htmlit_general.KINDS)


def test_the_example_story_fields_follow_the_plan(example):
    by_id = {t["id"]: t for t in example["topics"]}
    opening = by_id["opening"]
    assert opening["title"] == "Today's session, from goal to first step"
    assert opening["accent"] == "from goal to first step"
    assert opening.get("eyebrow") and opening.get("subtitle")
    for t in example["topics"]:
        if "accent" in t:
            assert t["accent"].strip() and t["title"].strip().endswith(t["accent"].strip()), t["id"]
    agenda = by_id["agenda"]["points"]
    assert len(agenda) == 3
    assert all(isinstance(p, dict) and p.get("text") and p.get("sub") for p in agenda)
    ids = [t["id"] for t in example["topics"]]
    gotos = [p["goto"] for p in agenda]
    assert gotos == ["options", "inputs", "first-step"]
    assert all(ids.index(g) > ids.index("agenda") for g in gotos)
    assert by_id["how-it-works"]["title"] == "How it works"
    options = by_id["options"]
    assert options.get("change")
    for side in ("left", "right"):
        assert options[side].get("label") and options[side].get("points")
    assert sum(1 for side in ("left", "right") if options[side].get("detail")) == 1
    figures = by_id["inputs"]["figures"]
    assert figures and all("illustrative" in (f.get("note") or "").lower() for f in figures)
    assert by_id["inputs"].get("cue")
    assert len(by_id["first-step"]["points"]) == 3
    assert all(isinstance(p, str) for p in by_id["first-step"]["points"])


def test_the_example_story_names_no_databricks_and_no_say_says_click(example):
    assert "databricks" not in EXAMPLE_STORY.read_text(encoding="utf-8").lower()
    says = [t["say"] for t in example["topics"] if "say" in t]
    says += list(((example.get("deck") or {}).get("whole_say") or {}).values())
    assert says
    assert not [s for s in says if "click" in s.lower()]
