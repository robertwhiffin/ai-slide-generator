# ruff: noqa: F811 — fixtures are imported, then requested by name.
"""Features on a general deck, below the browser (plan Task 12a; T12b and T13a append to this file).

The fixture ``tests/unit/fixtures/htmlit_general/features_story.json`` is a 12-topic general story that uses every
kind: a title with an ``accent``, a ``points`` agenda whose items ``goto`` a topic (one with no ``sub``), a
``section``, a ``points`` topic with one ``detail``, a ``compare`` with a ``change`` and a side ``detail``, a
``figures`` topic with a ``cue``, a link and one ``detail``, a second ``section``, a ``compare`` with no ``change``,
a ``close``, the ``end``, then the appendix ``section`` (eyebrow "Appendix") and one ``points`` topic whose accent is
its whole title (so its ``h1`` has no lead run). Its ids are already the normalized ones, so ``normalize_general``
leaves the topics as they are.

What is pinned here:

1. Builds select. ``save_builds_level`` to ``on``, ``off`` and ``medium`` rebuilds the served deck at that level
   (``effective_builds_level``, ``<body data-builds-level>`` and which topics keep a ``data-b``), and ``with_builds``
   (and so ``save_story_edit``) gives the general fallback topics, which skip the title, the sections, the end and
   the agenda.
2. Edit and hand layout. ``with_layout``, ``with_added`` and ``with_deleted`` take ids on general topics, refuse a
   topic the deck lacks, and the built (and served) deck carries the ``tellr-layout``, ``tellr-added`` and
   ``tellr-deleted`` blocks with exactly what was saved.
3. Typing every visible text. Over each general section, every visible text sits in a unit the text editor can type
   (``scripts/html_it_kit_patches/text_edit.py``: a leaf element with words, or a run of words beside an element's
   children; nothing in ``NOT_TEXT`` or the page number). The units of each topic equal, in order and count, the
   table written from the plan's kind table (``TYPEABLE_COUNTS`` and ``expected_units``). ``with_text`` saves one id
   per kind and the deck's ``tellr-text`` block carries each, with the ``old`` the deck itself shows at that id. A
   link's ``@href`` saves an ``https:`` address and refuses ``javascript:``.

The typeable-unit table (one row per kind, from the plan's kind table and the Task 7a addendum on ``vx()``):

* every header (``title`` and content kinds): ``div.eyebrow`` when set; the ``h1``'s lead as a run only when the lead
  is non-empty; ``span.g`` (the accent, or ``split_title``'s last words).
* ``title``: the header, then ``b`` (the subtitle) when set. The logo slot and brand shapes hold no text.
* ``section``: ``div.eyebrow`` (own, else "Part N"), then the plain ``h1``.
* ``points``: per plain item ``span.qt`` and ``span.qs`` when ``sub`` is set; a ``detail`` item is the same (its
  ``button.iq`` keeps the ``div``'s children); per ``goto`` item ``span.in`` (the target's position), ``span.it``,
  ``span.is`` when ``sub`` is set, and ``span.ig`` ("▸").
* ``compare``: per side ``div.label``, ``h2`` when ``title`` is set, one ``p`` per point, and ``button.detail-open``
  ("Details") when the side has a ``detail``; the change card's ``span.v`` when ``change`` is set (the hidden card of
  a compare with no change holds no text).
* ``figures``: per figure ``span.k``, ``span.v``, and ``span.s`` when ``note`` is set.
* ``close``: per point its ``span.v``.
* ``end``: ``h1`` and ``p.sub``.
* every content kind: one ``a`` per link ("label ↗").
* a ``span.v`` (figure value, change, close point) goes through the kit's ``vx()``: each ``.``, ``/`` or ``_`` is
  followed by a ``<wbr>``, so the value is one run per piece ("2.5 weeks" is "2." and "5 weeks").
* never a unit inside a detail panel, the notes, the caption bar or the page number.

The database is the rollback suite's file-backed SQLite (``env`` from ``tests/unit/test_generation_rollback.py``)
through ``app_client`` of ``tests/unit/test_htmlit_routes.py``, as every html-it save test uses.

SABOTAGE (for the supervisor and reviewer; see task-12a-tests-report.md for the runs):
  - ``with_builds`` takes the preset ``builds_choice`` for a general story   -> the with_builds tests RED (agenda).
  - ``_as_selected`` ignores the person's level                             -> the on and off level tests RED.
  - ``_with_hand_blocks`` drops the deleted block                           -> the test 2 block tests RED.
  - one kind's text wrapped in a ``<span>`` beside text (section ``h1``)     -> the section unit-count tests RED.
  - ``_ADDRESS`` accepts ``javascript:``                                     -> the href test RED.
"""
from __future__ import annotations

import copy
import html
import html.parser
import json
import pathlib
import re
from typing import Dict, List, NamedTuple, Optional

import pytest

from src.services import htmlit_deck, htmlit_general
from tests.unit.test_generation_rollback import (  # noqa: F401  (fixtures)
    OWNER,
    _no_request_id_in_context,
    env,
)
from tests.unit.test_htmlit_routes import app_client  # noqa: F401  (a fixture)

FIXTURES = pathlib.Path(__file__).parent / "fixtures" / "htmlit_general"
FEATURES_STORY_PATH = FIXTURES / "features_story.json"


def features_story() -> dict:
    """A fresh copy of the 12-topic general fixture story, as stored (normalized)."""
    raw = json.loads(FEATURES_STORY_PATH.read_text(encoding="utf-8"))
    return htmlit_general.normalize_general(raw)


def topic_by_id(story: dict, tid: str) -> dict:
    for t in story["topics"]:
        if t.get("id") == tid:
            return t
    raise AssertionError(f"no topic {tid!r} in the story")


#: Every content topic of the fixture (the topics that have builds in the On deck).
CONTENT_IDS = ("agenda", "reasons", "options", "inputs", "paths", "first-step", "reading")
#: The Medium fallback: the first two built topics that are not a title, section, end or agenda (ruling 6).
MEDIUM_TOPICS = ["reasons", "options"]

_BODY_LEVEL = re.compile(r'<body\b[^>]*\sdata-builds-level="([^"]*)"')
_DATA_B = re.compile(r'\sdata-b="\d+"')


def body_level(deck_html: str) -> Optional[str]:
    m = _BODY_LEVEL.search(deck_html)
    return m.group(1) if m else None


def built_topics(deck_html: str) -> set:
    """The ids of the sections that still hold a ``data-b`` step."""
    return {sid for sid, sec in htmlit_deck.topic_sections(deck_html).items() if _DATA_B.search(sec)}


def json_block(deck_html: str, block_id: str):
    """The parsed JSON of ``<script type="application/json" id="block_id">`` in the deck's head, or None."""
    m = re.search(r'<script type="application/json" id="' + re.escape(block_id) + r'">(.*?)</script>', deck_html,
                  re.S)
    if not m:
        return None
    head_end = deck_html.find("</head>")
    assert m.start() < head_end, f"{block_id} sits in <head>"
    return json.loads(m.group(1))


# ---------------------------------------------------------------------------------------------------------------
# A small DOM, to mirror text_edit.py's take() on a built section
# ---------------------------------------------------------------------------------------------------------------
class Node:
    def __init__(self, tag, attrs):
        self.tag = tag
        self.attrs = dict(attrs)
        self.content: list = []  # text (str), child Nodes and COMMENT markers, in order

    @property
    def children(self) -> List["Node"]:
        return [c for c in self.content if isinstance(c, Node)]

    @property
    def classes(self) -> List[str]:
        return (self.attrs.get("class") or "").split()

    @property
    def text(self) -> str:
        return "".join(c if isinstance(c, str) else c.text for c in self.content if c is not COMMENT)


COMMENT = object()  # a comment ends a run, as any non-text node does in text_edit.py's runsOf()


class _Tree(html.parser.HTMLParser):
    VOID = {"br", "img", "meta", "link", "input", "hr", "wbr", "source", "area", "col", "embed", "param", "track"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = Node("#root", [])
        self.stack = [self.root]

    def handle_starttag(self, tag, attrs):
        node = Node(tag, attrs)
        self.stack[-1].content.append(node)
        if tag not in self.VOID:
            self.stack.append(node)

    def handle_startendtag(self, tag, attrs):
        self.stack[-1].content.append(Node(tag, attrs))

    def handle_endtag(self, tag):
        for i in range(len(self.stack) - 1, 0, -1):
            if self.stack[i].tag == tag:
                del self.stack[i:]
                return

    def handle_data(self, data):
        self.stack[-1].content.append(data)

    def handle_comment(self, data):
        self.stack[-1].content.append(COMMENT)


def section_node(section_html: str) -> Node:
    t = _Tree()
    t.feed(section_html)
    t.close()
    nodes = t.root.children
    assert len(nodes) == 1 and nodes[0].tag == "section", "one <section> element"
    return nodes[0]


def section_nodes(deck_html: str) -> Dict[str, Node]:
    return {sid: section_node(sec) for sid, sec in htmlit_deck.topic_sections(deck_html).items()}


# text_edit.py: NOT_TEXT = '.notes, svg, .toolbar, .rail, .dots, .hint, .captionbar, .detail-panel, .edit-panel'
# (el.closest, so the element and everything under it), and never the page number (el.matches('.pnum')).
NOT_TEXT_CLASSES = {"notes", "toolbar", "rail", "dots", "hint", "captionbar", "detail-panel", "edit-panel"}
NOT_TEXT_TAGS = {"svg"}
TEXT_ID = re.compile(r"^([A-Za-z0-9][A-Za-z0-9_-]{0,79})/(\d{1,3}(?:\.\d{1,3}){0,15})$")


def _collapse(s: str) -> str:
    # JavaScript's \s covers the no-break space that vx() puts between a value's last two words.
    return " ".join(s.replace(" ", " ").split())


def _excluded(node: Node) -> bool:
    return node.tag in NOT_TEXT_TAGS or bool(set(node.classes) & NOT_TEXT_CLASSES)


def _runs(node: Node) -> List[str]:
    """runsOf(): each maximal sequence of text between elements (or comments) whose collapsed text is not empty."""
    out, cur = [], None
    for part in node.content:
        if isinstance(part, str):
            if cur is None:
                cur = []
                out.append(cur)
            cur.append(part)
        else:
            cur = None
    return [_collapse("".join(r)) for r in out if _collapse("".join(r))][:1000]


def holder(node: Node, run: bool = False) -> str:
    """``tag.class1.class2`` (classes sorted) of the element that holds a unit, ``~`` added for a run."""
    return ".".join([node.tag] + sorted(node.classes)) + ("~" if run else "")


class Unit(NamedTuple):
    id: str        # <topic>/<path> for a leaf, <topic>/<path>~<k> for a run
    holder: str    # holder()
    text: str      # collapsed, as text_edit.py's own text


def typeable(sec: Node, topic: str) -> List[Unit]:
    """Every unit the text editor can type in a section, in take()'s order: an element with a valid id, outside
    NOT_TEXT and not the page number, is a leaf with words (one unit) or gives one unit per run of words beside its
    children, then its children in order."""
    out: List[Unit] = []

    def walk(n: Node, path: str):
        for i, el in enumerate(n.children):
            p = str(i) if path == "" else f"{path}.{i}"
            if not TEXT_ID.match(f"{topic}/{p}"):
                continue  # too deep or too wide: no id here, nor below
            if _excluded(el):
                continue
            if not el.children:
                if "pnum" not in el.classes and _collapse(el.text):
                    out.append(Unit(f"{topic}/{p}", holder(el), _collapse(el.text)))
                continue
            for k, run in enumerate(_runs(el)):
                out.append(Unit(f"{topic}/{p}~{k}", holder(el, run=True), run))
            walk(el, p)
    walk(sec, "")
    return out


def visible_texts(sec: Node) -> List[str]:
    """Every run of words in the section outside NOT_TEXT and the page number, whatever its depth or position."""
    out: List[str] = []

    def walk(n: Node):
        for el in n.children:
            if _excluded(el) or "pnum" in el.classes:
                continue
            out.extend(_runs(el))
            walk(el)
    walk(sec)
    return out


def units_by_id(deck_html: str) -> Dict[str, Unit]:
    out = {}
    for sid, sec in section_nodes(deck_html).items():
        out.update({u.id: u for u in typeable(sec, sid)})
    return out


# ---------------------------------------------------------------------------------------------------------------
# The typeable-unit table, written from the plan's kind table (see the module docstring)
# ---------------------------------------------------------------------------------------------------------------
#: The exact number of typeable units of each fixture topic, counted by hand from the table.
TYPEABLE_COUNTS = {
    "opening": 4,      # eyebrow, h1 lead run, span.g, b
    "agenda": 14,      # eyebrow, lead, g; (in, it, is, ig), (in, it, ig), (in, it, is, ig)
    "why": 2,          # "Part 1", h1
    "reasons": 7,      # eyebrow, lead, g; qt; qt, qs; qt (the detail item's button)
    "options": 11,     # eyebrow, lead, g; label, h2, p, p; change v; label, p, Details
    "inputs": 12,      # lead, g; k, v, s; k, v "2." and "5 weeks"; k, v, s; the link
    "choices": 2,      # "Part 2", h1
    "paths": 9,        # lead, g; label, h2, p; label, h2, p, p (the hidden change card holds none)
    "first-step": 7,   # eyebrow, lead, g; v; v; v "Start with version 1." and "5 of the plan"
    "thanks": 2,       # h1, p.sub
    "appendix": 2,     # "Appendix", h1
    "reading": 4,      # g only (no lead); qt, qs; qt
}


def _split_headline(t: dict):
    """(lead, accent) of a topic's h1: its accent when the title ends with it, else the last three words of a title
    longer than three words (a short title is all accent)."""
    title = (t.get("title") or "").strip()
    accent = (t.get("accent") or "").strip()
    if accent and title.endswith(accent):
        return title[:-len(accent)].strip(), accent
    words = title.split()
    if len(words) <= 3:
        return "", title
    return " ".join(words[:-3]), " ".join(words[-3:])


def vx_pieces(value: str) -> List[str]:
    """The runs of a ``span.v``: the value cut after each ``.``, ``/`` and ``_`` (vx()'s ``<wbr>``)."""
    pieces = re.split(r"(?<=[._/])", " ".join(value.split()))
    return [_collapse(p) for p in pieces if _collapse(p)]


def _v_units(value: str) -> List[tuple]:
    pieces = vx_pieces(value)
    if len(pieces) == 1:
        return [("span.v", pieces[0])]
    return [("span.v~", p) for p in pieces]


def _header(t: dict) -> List[tuple]:
    out = []
    if (t.get("eyebrow") or "").strip():
        out.append(("div.eyebrow", t["eyebrow"].strip()))
    lead, accent = _split_headline(t)
    if lead:
        out.append(("h1~", lead))
    out.append(("span.g", accent))
    return out


def _links(t: dict) -> List[tuple]:
    return [("a", f"{link.get('label') or link['url']} ↗") for link in t.get("links") or [] if link.get("url")]


def _side(s: dict) -> List[tuple]:
    out = [("div.label", s["label"])]
    if (s.get("title") or "").strip():
        out.append(("h2", s["title"].strip()))
    out += [("p", p) for p in s["points"]]
    if (s.get("detail") or "").strip():
        out.append(("button.detail-open", "Details"))
    return out


def expected_units(story: dict, tid: str) -> List[tuple]:
    """[(holder, text)] of a topic's typeable units, in order, from the table."""
    topics = story["topics"]
    ids = [t["id"] for t in topics]
    t = topic_by_id(story, tid)
    kind = t["kind"]
    if kind == "title":
        sub = (t.get("subtitle") or "").strip()
        return _header(t) + ([("b", sub)] if sub else [])
    if kind == "section":
        own = (t.get("eyebrow") or "").strip()
        if not own:
            end = next((i for i, x in enumerate(topics) if x["kind"] == "end"), len(topics))
            n = sum(1 for x in topics[:ids.index(tid) + 1] if x["kind"] == "section")
            assert ids.index(tid) < end, "a section after the end carries its own eyebrow in this fixture"
            own = f"Part {n}"
        return [("div.eyebrow", own), ("h1", t["title"])]
    if kind == "end":
        return [("h1", t["title"]), ("p.sub", t["subtitle"])]
    out = _header(t)
    if kind == "points":
        for p in t["points"]:
            text = p if isinstance(p, str) else p["text"]
            sub = "" if isinstance(p, str) else (p.get("sub") or "")
            if isinstance(p, dict) and p.get("goto"):
                out += [("span.in", str(ids.index(p["goto"]) + 1)), ("span.it", text)]
                out += [("span.is", sub)] if sub else []
                out += [("span.ig", "▸")]
            else:
                out += [("span.qt", text)] + ([("span.qs", sub)] if sub else [])
    elif kind == "compare":
        out += _side(t["left"])
        if (t.get("change") or "").strip():
            out += _v_units(t["change"])
        out += _side(t["right"])
    elif kind == "figures":
        for f in t["figures"]:
            out += [("span.k", f["label"])] + _v_units(f["value"])
            out += [("span.s", f["note"])] if (f.get("note") or "").strip() else []
    elif kind == "close":
        for p in t["points"]:
            out += _v_units(p)
    return out + _links(t)


# ---------------------------------------------------------------------------------------------------------------
# The fixture itself
# ---------------------------------------------------------------------------------------------------------------
def test_the_fixture_is_a_valid_twelve_topic_general_story_with_every_kind():
    raw = json.loads(FEATURES_STORY_PATH.read_text(encoding="utf-8"))
    story = features_story()
    assert htmlit_general.is_general(raw) and htmlit_general.check_general_story(raw) == []
    assert [t["id"] for t in story["topics"]] == [t["id"] for t in raw["topics"]], "the ids are already normalized"
    assert len(story["topics"]) == 12
    assert {t["kind"] for t in story["topics"]} == set(htmlit_general.KINDS)
    assert htmlit_deck.check_story(story, links=True).errors == []
    assert [t.id for t in htmlit_deck.topics(story)] == [t["id"] for t in story["topics"]]
    assert set(TYPEABLE_COUNTS) == {t["id"] for t in story["topics"]}


# ---------------------------------------------------------------------------------------------------------------
# 1. Builds select
# ---------------------------------------------------------------------------------------------------------------
#: For each level: the person's level stored before the save (always another one), and the topics left with builds.
LEVELS = {
    "on": ("off", set(CONTENT_IDS)),
    "off": ("on", set()),
    "medium": ("off", set(MEDIUM_TOPICS)),
}


@pytest.mark.parametrize("level", sorted(LEVELS))
def test_1_save_builds_level_rebuilds_the_served_general_deck_at_that_level(app_client, level):
    app = app_client
    before, with_builds = LEVELS[level]
    stored = htmlit_deck.with_builds_level(features_story(), before)
    v1 = app.store_via_save_story(stored)
    r0 = app.get_file("deck.html")
    assert r0.status_code == 200, r0.text
    assert body_level(r0.text) == before

    out = htmlit_deck.save_builds_level(app.sid, level, expected_version=v1)

    assert out == {"builds_level": level, "version": v1 + 1}
    loaded = htmlit_deck.load(app.sid)["story"]
    assert htmlit_deck.effective_builds_level(loaded) == level
    assert loaded["topics"] == stored["topics"], "a level save never changes the topics"
    r = app.get_file("deck.html")
    assert r.status_code == 200, r.text
    assert body_level(r.text) == level
    assert built_topics(r.text) == with_builds
    assert [t.id for t in htmlit_deck.topics_from_deck(r.text)] == [t["id"] for t in stored["topics"]]


def test_1_the_person_level_beats_the_story_own_builds_level():
    story = features_story()
    story["deck"] = {"builds": {"level": "on"}}
    assert htmlit_deck.effective_builds_level(story) == "on"
    assert built_topics(htmlit_deck.render(story, "deck.html")) == set(CONTENT_IDS)
    off = htmlit_deck.with_builds_level(story, "off")
    assert htmlit_deck.effective_builds_level(off) == "off"
    deck = htmlit_deck.render(off, "deck.html")
    assert body_level(deck) == "off" and built_topics(deck) == set()


def test_1_with_builds_gives_the_general_fallback_topics_never_the_agenda():
    out, lines = htmlit_deck.with_builds(features_story())
    assert out["deck"]["builds"] == {"level": "medium", "topics": MEDIUM_TOPICS}
    assert lines == []
    assert "agenda" not in out["deck"]["builds"]["topics"]
    assert htmlit_deck.render(features_story(), "deck.html").count('data-goto="') == 3, "the agenda has 3 path cards"


@pytest.mark.parametrize("level", ["on", "off"])
def test_1_with_builds_keeps_the_medium_list_at_every_level(level):
    story = features_story()
    story["deck"] = {"builds": {"level": level}}
    out, lines = htmlit_deck.with_builds(story)
    assert out["deck"]["builds"] == {"level": level, "topics": MEDIUM_TOPICS}
    assert lines == []


def test_1_with_builds_falls_back_past_slides_that_never_build_and_says_so():
    story = features_story()
    story["deck"] = {"builds": {"level": "medium", "topics": ["opening", "why", "thanks"]}}
    out, lines = htmlit_deck.with_builds(story)
    assert out["deck"]["builds"] == {"level": "medium", "topics": MEDIUM_TOPICS}
    assert lines == [
        "Builds: left out opening, which always shows whole.",
        "Builds: left out why, which always shows whole.",
        "Builds: left out thanks, which always shows whole.",
        "Builds: no slide chosen can build, so these build: reasons, options.",
    ]


def test_1_save_story_edit_stores_the_general_fallback_topics(app_client):
    app = app_client
    v1 = app.store_via_save_story(features_story())
    edit = features_story()
    edit["deck"] = {"builds": {"level": "medium", "topics": ["why"]}}
    assert htmlit_deck.save_story_edit(app.sid, edit, expected_version=v1) == {"version": v1 + 1}
    loaded = htmlit_deck.load(app.sid)["story"]
    assert loaded["deck"]["builds"] == {"level": "medium", "topics": MEDIUM_TOPICS}
    r = app.get_file("deck.html")
    assert body_level(r.text) == "medium" and built_topics(r.text) == set(MEDIUM_TOPICS)


# ---------------------------------------------------------------------------------------------------------------
# 2. Edit and hand layout
# ---------------------------------------------------------------------------------------------------------------
def _path_of(deck_html: str, tid: str, cls: str) -> tuple:
    """(path, tag) of the first element with class *cls* in section *tid*, as text_edit.py numbers it."""
    sec = section_nodes(deck_html)[tid]

    def walk(n, path):
        for i, el in enumerate(n.children):
            p = str(i) if path == "" else f"{path}.{i}"
            if cls in el.classes:
                return p, el.tag
            found = walk(el, p)
            if found:
                return found
        return None
    found = walk(sec, "")
    assert found, f"no .{cls} in {tid}"
    return found


def _hand_edits(deck_html: str):
    """One layout, one copy and one delete per content kind, on paths the general deck really has."""
    layout, copies, gone = {}, {}, {}
    for n, (tid, cls) in enumerate([("reasons", "qt"), ("options", "compare-card"), ("inputs", "node"),
                                    ("first-step", "outcome"), ("agenda", "iact")], 1):
        path, tag = _path_of(deck_html, tid, cls)
        layout[f"{tid}/{path}"] = {"translate": f"{4 * n}px -{2 * n}px", "width": f"{100 + n}px"}
        copies[f"{tid}/h1"] = {"kind": "copy", "of": f"{tid}/{path}", "tag": tag, "texts": {}, "hidden": []}
        gone[f"{tid}/{_path_of(deck_html, tid, 'eyebrow')[0]}"] = {"tag": "div"}
    copies["paths/h2"] = {"kind": "text", "text": "A note beside the paths"}
    return layout, copies, gone


def test_2_layout_copies_and_deletes_on_general_topics_reach_the_built_deck():
    story = features_story()
    deck0 = htmlit_deck.render(story, "deck.html")
    layout, copies, gone = _hand_edits(deck0)
    out = story
    for aid, entry in copies.items():
        out = htmlit_deck.with_added(out, aid, entry)
    for lid, styles in layout.items():
        out = htmlit_deck.with_layout(out, lid, styles)
    for pid, entry in gone.items():
        out = htmlit_deck.with_deleted(out, pid, entry)

    assert out["deck"]["layout"] == layout and out["deck"]["added"] == copies and out["deck"]["deleted"] == gone
    deck = htmlit_deck.render(out, "deck.html")
    assert json_block(deck, htmlit_deck.LAYOUT_BLOCK_ID) == layout
    assert json_block(deck, htmlit_deck.ADDED_BLOCK_ID) == copies
    assert json_block(deck, htmlit_deck.DELETED_BLOCK_ID) == gone
    assert htmlit_deck.check_story(out, links=True).errors == []
    for block in (htmlit_deck.LAYOUT_BLOCK_ID, htmlit_deck.ADDED_BLOCK_ID, htmlit_deck.DELETED_BLOCK_ID):
        assert json_block(deck0, block) is None, f"{block} is absent before any edit"


@pytest.mark.parametrize("tid", ["intro", "big-picture", "nope"])
def test_2_ids_on_a_topic_the_general_deck_lacks_are_refused(tid):
    story = features_story()
    with pytest.raises(ValueError):
        htmlit_deck.with_layout(story, f"{tid}/1.0", {"translate": "4px 4px"})
    with pytest.raises(ValueError):
        htmlit_deck.with_added(story, f"{tid}/h1", {"kind": "text", "text": "A note"})
    with pytest.raises(ValueError):
        htmlit_deck.with_deleted(story, f"{tid}/1.0", {"tag": "div"})


def test_2_save_hand_edits_on_a_general_deck_serves_the_three_blocks(app_client):
    app = app_client
    v1 = app.store_via_save_story(features_story())
    layout, copies, gone = _hand_edits(app.get_file("deck.html").text)
    out = htmlit_deck.save_hand_edits(
        app.sid,
        layout=[{"id": k, "styles": v} for k, v in layout.items()],
        added=[{"id": k, "entry": v} for k, v in copies.items()],
        deleted=[{"id": k, "entry": v} for k, v in gone.items()],
        expected_version=v1)
    assert out["version"] == v1 + 1
    r = app.get_file("deck.html")
    assert r.status_code == 200, r.text
    assert json_block(r.text, htmlit_deck.LAYOUT_BLOCK_ID) == layout
    assert json_block(r.text, htmlit_deck.ADDED_BLOCK_ID) == copies
    assert json_block(r.text, htmlit_deck.DELETED_BLOCK_ID) == gone


# ---------------------------------------------------------------------------------------------------------------
# 3. Typing every visible text
# ---------------------------------------------------------------------------------------------------------------
@pytest.fixture(scope="module")
def built():
    story = features_story()
    deck = htmlit_deck.render(story, "deck.html")
    return story, deck, section_nodes(deck)


def test_3_every_visible_text_of_every_general_section_is_typeable(built):
    story, deck, secs = built
    assert list(secs) == [t["id"] for t in story["topics"]]
    for sid, sec in secs.items():
        units = typeable(sec, sid)
        assert [u.text for u in units] == visible_texts(sec), f"{sid}: a visible text the editor cannot reach"
        assert len({u.id for u in units}) == len(units), f"{sid}: ids are unique"


def test_3_no_unit_sits_in_a_detail_panel_the_notes_or_the_page_number(built):
    story, deck, secs = built
    texts = {u.text for sid, sec in secs.items() for u in typeable(sec, sid)}
    panels = {sid: [n for n in _all(sec) if "detail-panel" in n.classes] for sid, sec in secs.items()}
    assert sorted(sid for sid, p in panels.items() if p) == ["inputs", "options", "reasons"]
    for sid, found in panels.items():
        for panel in found:
            words = _collapse(panel.text).replace("×", "").strip()
            assert words and words not in texts, f"{sid}: the detail panel's text is never typeable"
    assert "Keep each reason short." not in texts, "the notes are never typeable"
    assert "Talk track" not in texts and "Open the session" not in texts


def _all(n: Node) -> List[Node]:
    out = []
    for c in n.children:
        out.append(c)
        out += _all(c)
    return out


@pytest.mark.parametrize("tid", list(TYPEABLE_COUNTS))
def test_3_each_topic_has_exactly_the_typeable_units_of_the_kind_table(built, tid):
    story, deck, secs = built
    units = typeable(secs[tid], tid)
    assert len(units) == TYPEABLE_COUNTS[tid], (tid, [(u.holder, u.text) for u in units])
    assert [(u.holder, u.text) for u in units] == expected_units(story, tid)


def test_3_the_count_table_covers_every_kind_and_matches_the_derived_table():
    story = features_story()
    for tid, n in TYPEABLE_COUNTS.items():
        assert len(expected_units(story, tid)) == n, tid
    kinds = {topic_by_id(story, tid)["kind"] for tid in TYPEABLE_COUNTS}
    assert kinds == set(htmlit_general.KINDS)
    assert vx_pieces("2.5 weeks") == ["2.", "5 weeks"] and vx_pieces("Small") == ["Small"]


#: One unit per kind that a person types in: (topic, holder of the unit).
TYPED = [("opening", "b"), ("why", "h1"), ("reasons", "span.qt"), ("options", "p"), ("inputs", "span.k"),
         ("first-step", "span.v~"), ("thanks", "p.sub"), ("agenda", "span.it"), ("paths", "h1~")]


def _pick(secs, tid, hold):
    for u in typeable(secs[tid], tid):
        if u.holder == hold:
            return u
    raise AssertionError(f"no {hold} unit in {tid}")


def test_3_with_text_saves_one_id_per_kind_and_the_deck_block_carries_each(built, app_client):
    story, deck, secs = built
    app = app_client
    version = app.store_via_save_story(features_story())
    want = {}
    for tid, hold in TYPED:
        unit = _pick(secs, tid, hold)
        typed = f"Typed in {tid}"
        version = htmlit_deck.save_text(app.sid, unit.id, unit.text, typed, expected_version=version)["version"]
        want[unit.id] = {"old": unit.text, "text": typed}
    kinds = {topic_by_id(story, i.split("/")[0])["kind"] for i in want}
    assert kinds == set(htmlit_general.KINDS)
    assert any("~" in i for i in want), "a run beside an element is typed too"

    loaded = htmlit_deck.load(app.sid)["story"]
    assert htmlit_deck.texts(loaded) == want
    r = app.get_file("deck.html")
    assert r.status_code == 200, r.text
    block = json_block(r.text, htmlit_deck.TEXT_BLOCK_ID)
    assert block == want
    # The editor applies a typed text only where the deck still shows its old: each old is the deck's own text there.
    own = units_by_id(r.text)
    for tid, entry in block.items():
        assert own[tid].text == entry["old"], tid


def test_3_with_text_refuses_a_topic_the_general_deck_lacks():
    with pytest.raises(ValueError):
        htmlit_deck.with_text(features_story(), "intro/0.1", "Old", "New")


def test_3_a_link_href_saves_an_https_address_and_refuses_javascript(built):
    story, deck, secs = built
    path, tag = _path_of(deck, "inputs", "links")
    link = f"inputs/{path}.0@href"
    assert tag == "div"
    old = "https://example.com/guide"
    assert f'<a href="{old}"' in htmlit_deck.topic_sections(deck)["inputs"]

    out = htmlit_deck.with_text(story, link, old, "https://example.org/new-guide")
    assert htmlit_deck.texts(out) == {link: {"old": old, "text": "https://example.org/new-guide"}}
    assert json_block(htmlit_deck.render(out, "deck.html"), htmlit_deck.TEXT_BLOCK_ID) == htmlit_deck.texts(out)
    for bad in ("javascript:alert(1)", "JavaScript:alert(1)", " javascript:alert(1)", "data:text/html,x"):
        with pytest.raises(ValueError):
            htmlit_deck.with_text(story, link, old, bad)
