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
   (and so ``save_story_edit``) gives the general Medium topics: every topic that passes the diagram test (the two
   compares and the close), never a title, section, end or points topic such as the agenda (decision 10).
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

Task 12b adds (plan numbering continues):

4. Notes and the Do cue. ``with_line`` saves ``<tid>/notes``, ``<tid>/settled`` and ``<tid>/<n>`` on general topics
   and refuses ids the deck lacks; the built deck's ``tellr-lines`` block, the single file's markup and
   ``export_documents``' notes carry each saved line on its own topic. The topic's ``cue`` is its
   ``data-settled-cue`` (the presenter's read-only "Do" line), never part of a read-aloud script, and a saved
   settled line keeps it.
5. The look. ``save_look`` on a general deck dresses the built and served deck in that design system's values. With no
   ``deck.look``, on an install not marked ``databricks_install`` whose org default is a customer design system
   (R-look), ``branded``, every ``topic_preview``, every ``export_documents`` page and the served deck and single
   file wear that default, and the stored story still has no ``deck.look``. A marked install wears none.
6. Exports. The PowerPoint and Google Slides routes, with the converter stubbed as
   ``tests/unit/test_htmlit_export_routes.py`` stubs it, hand the converter one document per topic in deck order,
   the appendix included. The deck the single file is made from carries exactly one presenter link and one presenter
   placeholder; the single file has the presenter inside once and neither left. ``topic_preview`` (and its route)
   opens every topic.
7. The revise turn. ``architect_view`` of the general story follows ruling 15 field by field, and the architect
   node's html-it branch runs an edit and a discuss turn on a stored general deck with a stubbed model and no
   ``KeyError``.
8. Latency. ``model_guard`` (autouse, so every test in this module, T12a's included, runs under it) records every
   model entry point (``AgentRuntime.run`` and ``run_code_owned_prompt``, ``agent_runtime.get_agent_runtime``,
   graph_env's ``SkillStub.run``, ``gateway_clients``' chat model and OpenAI client) with its caller. A call outside
   a story writer or architect turn, a story writer call from anywhere but ``story_writer.py``, more than two calls
   in one story writer turn, or more than the architect's own one call in an architect turn fails the test. The
   general build, revise and retry turns each count their calls.

SABOTAGE (for the supervisor and reviewer; see task-12a-tests-report.md for the runs):
  - ``with_builds`` takes the preset ``builds_choice`` for a general story   -> the with_builds tests RED (agenda).
  - ``_as_selected`` ignores the person's level                             -> the on and off level tests RED.
  - ``_with_hand_blocks`` drops the deleted block                           -> the test 2 block tests RED.
  - one kind's text wrapped in a ``<span>`` beside text (section ``h1``)     -> the section unit-count tests RED.
  - ``_ADDRESS`` accepts ``javascript:``                                     -> the href test RED.
SABOTAGE (T12b; see task-12b-tests-report.md for the runs):
  - the general topic's ``settled_cue`` dropped in the kit's ``_topic``     -> the test 4 cue tests RED.
  - ``branded`` loses its R-look branch                                    -> the test 5 default tests RED.
  - ``export_documents`` skips the appendix topics                         -> the test 6 route tests RED.
  - the built deck carries a second presenter link                         -> the test 6 single-file tests RED.
  - ``architect_view`` loses its general branch                            -> the test 7 tests RED (KeyError).
  - a stray model call inside ``branded``                                  -> every test that brands a deck RED.
"""
from __future__ import annotations

import base64
import copy
import functools
import html
import html.parser
import json
import pathlib
import re
import sys
from types import SimpleNamespace
from typing import Dict, List, NamedTuple, Optional
from unittest.mock import MagicMock

import pytest

from src.api.routes import export as export_routes
from src.api.routes import google_slides as gs_routes
from src.domain.deck_spec import (
    DeckSpec,
    DesignContractRef,
    ResolvedData,
    ResolvedFigure,
    SlideSpec,
)
from src.services import (
    agent_runtime,
    gateway_clients,
    htmlit_deck,
    htmlit_general,
    pptx_from_html_huashu,
)
from src.services.graph import nodes
from src.services.graph import story_writer as sw
from src.services.graph.state import scoped_vals
from tests.unit.conftest_graph import SkillStub, graph_env  # noqa: F401  (graph_env is a fixture)
from tests.unit.test_generation_rollback import (  # noqa: F401  (fixtures)
    OWNER,
    _no_request_id_in_context,
    env,
)
from tests.unit.test_htmlit_architect import architect_harness  # noqa: F401  (a fixture)
from tests.unit.test_htmlit_brand import (
    BRIEF_TOKENS,
    OPENING,
    _brand_css,
    _brand_module,
    _brand_of,
    _light,
    _make_ds,
)
from tests.unit.test_htmlit_export_routes import PPTX, Recorder
from tests.unit.test_htmlit_general_brand import _customer_default, _mark_install
from tests.unit.test_htmlit_routes import app_client  # noqa: F401  (a fixture)
from tests.unit.test_htmlit_storage import write_story_row
from tests.unit.test_htmlit_story_writer import (  # noqa: F401  (fixtures)
    RETRY_LEAD,
    _no_turn_state_leaks,
    writer_env,
)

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
#: The Medium topics (decision 10): every topic in ``general_diagram_ids``, in story order (correction 17).
MEDIUM_TOPICS = ["options", "paths", "first-step"]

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


def test_1_with_builds_gives_the_general_medium_topics_never_the_agenda():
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


def test_1_with_builds_ignores_named_slides_that_never_build_and_says_nothing():
    """Decision 10: deck.builds.topics no longer chooses on a general deck, so naming slides that never build gives
    the Medium topics and no line (no "never" and no "fallback" note)."""
    story = features_story()
    story["deck"] = {"builds": {"level": "medium", "topics": ["opening", "why", "thanks"]}}
    out, lines = htmlit_deck.with_builds(story)
    assert out["deck"]["builds"] == {"level": "medium", "topics": MEDIUM_TOPICS}
    assert lines == []


def test_1_save_story_edit_stores_the_general_medium_topics(app_client):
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


# ===============================================================================================================
# Task 12b: notes and the Do cue, the look, the exports, the revise turn and the latency budget (tests 4 to 8)
# ===============================================================================================================
ALL_IDS = ["opening", "agenda", "why", "reasons", "options", "inputs", "choices", "paths", "first-step", "thanks",
           "appendix", "reading"]
TITLE = "Plan the team move together"
#: The figures topic's own ``cue``: the presenter's "Do" line for its settled view.
CUE = "Pause on the last figure and ask what would change it."

#: What a person saves: a built topic at Medium (reasons), the whole topic with the Do cue (inputs) and the appendix's
#: points topic (reading). ``reasons/1`` is a build's line; ``inputs/settled`` on a whole topic is its one line.
SAVED_LINES = {
    "reasons/settled": "Our own line for the reasons.",
    "reasons/1": "Our own line for the second build.",
    "reasons/notes": "Our own reasons note.",
    "inputs/settled": "Our own line for the figures.",
    "inputs/notes": "Our own figures note.",
    "reading/notes": "Our own reading note.",
}
_DOC_TOPIC = re.compile(r"history\.replaceState\(null,'',\"#([^\"/]+)/settled\"\)")


def _with_saved_lines(story: dict) -> dict:
    for line_id, text in SAVED_LINES.items():
        story = htmlit_deck.with_line(story, line_id, text)
    return story


def _doc_topic(page: str) -> str:
    """The topic a topic document (an export page or a topic preview) opens on."""
    found = _DOC_TOPIC.findall(page)
    assert len(found) == 1, "a topic document opens on exactly one topic"
    return found[0]


def _section_tag(deck_html: str, tid: str) -> str:
    return re.match(r"<section\b[^>]*>", htmlit_deck.topic_sections(deck_html)[tid]).group(0)


def _notes_paragraphs(deck_html: str, tid: str) -> List[str]:
    aside = re.search(r'<aside\b[^>]*class="notes"[^>]*>(.*?)</aside>', htmlit_deck.topic_sections(deck_html)[tid],
                      re.S)
    assert aside, f"{tid} has its notes block"
    return [html.unescape(p) for p in re.findall(r"<p\b[^>]*>(.*?)</p>", aside.group(1), re.S)]


def _notes_by_topic(documents: List[Dict[str, str]]) -> Dict[str, str]:
    ids = [_doc_topic(d["html"]) for d in documents]
    assert len(set(ids)) == len(ids)
    return dict(zip(ids, (d["notes"] for d in documents)))


# ---------------------------------------------------------------------------------------------------------------
# 8 (the guard every test in this module runs under). Defined first, because it wraps the turns tests 7 and 8 run.
# ---------------------------------------------------------------------------------------------------------------
_SRC = pathlib.Path(htmlit_deck.__file__).resolve().parents[1]
_MODEL_PLUMBING = {"agent_runtime.py", "gateway_clients.py"}


def _caller() -> str:
    """``src/<path>:<function>`` of the nearest frame in ``src`` that is not the model plumbing itself."""
    f = sys._getframe(2)
    while f is not None:
        p = pathlib.Path(f.f_code.co_filename).resolve()
        if _SRC in p.parents and p.name not in _MODEL_PLUMBING:
            return f"{p.relative_to(_SRC.parent).as_posix()}:{f.f_code.co_name}"
        f = f.f_back
    return "<outside src>"


class _TrapRuntime:
    """What a hidden ``get_agent_runtime()`` gets outside a story writer harness: every model call raises. The call
    is already recorded, so code that swallows the error (``branded`` does) still turns the test red."""

    def __getattr__(self, name):
        raise AssertionError(f"a hidden model call: get_agent_runtime().{name}")


class ModelGuard:
    def __init__(self):
        self.calls: List[SimpleNamespace] = []
        self.turns: List[SimpleNamespace] = []
        self._active: List[SimpleNamespace] = []

    def record(self, kind: str, key: Optional[str]) -> None:
        self.calls.append(SimpleNamespace(kind=kind, key=key, caller=_caller(),
                                          turn=self._active[-1] if self._active else None))

    def turn(self, node: str, fn):
        @functools.wraps(fn)
        def wrapper(*args, **kwargs):
            t = SimpleNamespace(node=node)
            self.turns.append(t)
            self._active.append(t)
            try:
                return fn(*args, **kwargs)
            finally:
                self._active.pop()
        return wrapper

    def calls_in(self, t) -> List[SimpleNamespace]:
        return [c for c in self.calls if c.turn is t]

    def turn_calls(self, node: str) -> List[int]:
        """Model calls per turn of *node*, in turn order."""
        return [len(self.calls_in(t)) for t in self.turns if t.node == node]

    def problems(self) -> List[str]:
        out = []
        for c in self.calls:
            if c.turn is None:
                out.append(f"a model call outside any turn ({c.kind} {c.key}) from {c.caller}")
            elif c.turn.node == "story_writer" and not (
                    c.kind == "runtime" and c.caller.startswith("src/services/graph/story_writer.py:")):
                out.append(f"a model call in a story writer turn from {c.caller} ({c.kind} {c.key})")
            elif c.turn.node == "architect" and not (
                    c.kind == "skill" and c.key == "architect" and c.caller == "src/services/graph/nodes.py:architect_node"):
                out.append(f"a model call in an architect turn from {c.caller} ({c.kind} {c.key})")
        for t in self.turns:
            n = len(self.calls_in(t))
            if t.node == "story_writer" and n > 2:
                out.append(f"a story writer turn made {n} model calls: once plus at most one retry is the budget")
            if t.node == "architect" and n > 1:
                out.append(f"an architect turn made {n} model calls: its own one call is the budget")
        return out


@pytest.fixture(autouse=True)
def model_guard(monkeypatch):
    """Every model entry point records its caller; teardown fails the test on any call the latency budget forbids."""
    guard = ModelGuard()

    def wrap_method(cls, name, kind):
        real = getattr(cls, name)

        @functools.wraps(real)
        def recorded(self, *args, **kwargs):
            guard.record(kind, args[0] if args else kwargs.get("name") or kwargs.get("agent_key"))
            return real(self, *args, **kwargs)
        monkeypatch.setattr(cls, name, recorded)

    wrap_method(agent_runtime.AgentRuntime, "run", "runtime")
    wrap_method(agent_runtime.AgentRuntime, "run_code_owned_prompt", "runtime")
    wrap_method(SkillStub, "run", "skill")

    def trap_get_agent_runtime():
        guard.record("get_agent_runtime", None)
        return _TrapRuntime()
    # The story writer harness installs its own runtime over this one; its calls reach AgentRuntime, recorded above.
    monkeypatch.setattr(agent_runtime, "get_agent_runtime", trap_get_agent_runtime)

    for name in ("gateway_chat_model", "gateway_openai_client"):
        def trap(*_a, _name=name, **_k):
            guard.record(_name, None)
            raise AssertionError(f"a hidden model client: {_name}")
        monkeypatch.setattr(gateway_clients, name, trap)

    monkeypatch.setattr(sw, "story_writer_node", guard.turn("story_writer", sw.story_writer_node))
    monkeypatch.setattr(nodes, "architect_node", guard.turn("architect", nodes.architect_node))
    yield guard
    problems = guard.problems()
    assert problems == [], "the latency budget: " + "; ".join(problems)


# ---------------------------------------------------------------------------------------------------------------
# 4. Notes and the Do cue
# ---------------------------------------------------------------------------------------------------------------
def test_4_with_line_saves_notes_settled_and_build_lines_on_general_topics():
    out = _with_saved_lines(features_story())
    # A whole topic has one line: its settled and whole scripts are one (with_line writes both).
    assert htmlit_deck.lines(out) == {**SAVED_LINES, "inputs/whole": SAVED_LINES["inputs/settled"],
                                      "reasons/whole": SAVED_LINES["reasons/settled"]}
    assert out["topics"] == features_story()["topics"], "a line never changes the topics"
    deck = htmlit_deck.render(out, "deck.html")
    assert json_block(deck, htmlit_deck.LINES_BLOCK_ID) == htmlit_deck.lines(out)
    assert json_block(htmlit_deck.render(features_story(), "deck.html"), htmlit_deck.LINES_BLOCK_ID) is None


@pytest.mark.parametrize("line_id", ["intro/settled", "reasons/9", "why/0", "thanks/1", "reasons/cue", "reasons"])
def test_4_with_line_refuses_a_line_the_general_deck_lacks(line_id):
    with pytest.raises(ValueError):
        htmlit_deck.with_line(features_story(), line_id, "A line")


def test_4_the_do_cue_is_the_topic_settled_cue_and_never_read_aloud():
    story = features_story()
    deck = htmlit_deck.render(story, "deck.html")
    cues = {tid: htmlit_deck._attr_of(_section_tag(deck, tid), "data-settled-cue") for tid in ALL_IDS}
    assert {tid: c for tid, c in cues.items() if c} == {"inputs": CUE}, "only the topic with a cue carries one"
    said = re.findall(r'\sdata-(?:settled-say|whole-say|say|caption|settled-caption)="([^"]*)"', deck)
    assert said and all(CUE not in html.unescape(s) for s in said), "the Do cue is never part of a script"
    # A saved settled line replaces the script, never the cue, in the deck and in the single file.
    out = htmlit_deck.with_line(story, "inputs/settled", SAVED_LINES["inputs/settled"])
    for built in (htmlit_deck.render(out, "deck.html"), htmlit_deck.single_file_html(out)):
        assert htmlit_deck._attr_of(_section_tag(built, "inputs"), "data-settled-cue") == CUE
    baked = _section_tag(htmlit_deck.single_file_html(out), "inputs")
    assert htmlit_deck._attr_of(baked, "data-settled-say") == SAVED_LINES["inputs/settled"]


def test_4_the_single_file_carries_each_saved_line_in_its_markup():
    single = htmlit_deck.single_file_html(_with_saved_lines(features_story()))
    reasons = _section_tag(single, "reasons")
    assert htmlit_deck._attr_of(reasons, "data-settled-say") == SAVED_LINES["reasons/settled"]
    # reasons (points) is whole at Medium (decision 10), so its build line shows in the On single file.
    assert 'data-b="' not in htmlit_deck.topic_sections(single)["reasons"]
    single_on = htmlit_deck.single_file_html(htmlit_deck.with_builds_level(_with_saved_lines(features_story()), "on"))
    build_one = re.findall(r'<[a-z]+\b[^>]*\sdata-b="1"[^>]*\sdata-say="([^"]*)"',
                           htmlit_deck.topic_sections(single_on)["reasons"])
    assert build_one == [SAVED_LINES["reasons/1"]]
    for tid in ("reasons", "inputs", "reading"):
        assert _notes_paragraphs(single, tid) == [SAVED_LINES[f"{tid}/notes"]]
    inputs = _section_tag(single, "inputs")
    assert htmlit_deck._attr_of(inputs, "data-settled-say") == htmlit_deck._attr_of(inputs, "data-whole-say") \
        == SAVED_LINES["inputs/settled"]


def test_4_export_notes_read_each_saved_script_line_on_its_own_topic(env):
    plain = _notes_by_topic(htmlit_deck.export_documents(features_story()))
    notes = _notes_by_topic(htmlit_deck.export_documents(_with_saved_lines(features_story())))
    assert list(notes) == ALL_IDS
    assert notes["reasons"].startswith(SAVED_LINES["reasons/settled"] + "\n\n")
    assert notes["inputs"].startswith(SAVED_LINES["inputs/settled"] + "\n\n")
    for tid, text in notes.items():
        for line_id, line in SAVED_LINES.items():
            if not line_id.startswith(tid + "/"):
                assert line not in text, f"{line_id} leaked into {tid}'s notes"
    for tid in set(ALL_IDS) - {"reasons", "inputs", "reading"}:
        assert notes[tid] == plain[tid], f"{tid} has no saved line, so its notes are as before"


def test_4_export_notes_carry_a_saved_notes_line_in_place_of_the_topic_own_notes(env):
    """A saved ``<tid>/notes`` replaces the topic's notes paragraphs (as the deck's applyLine and ``bake_lines`` do),
    so the exported speaker notes carry the person's note, not the model's."""
    notes = _notes_by_topic(htmlit_deck.export_documents(_with_saved_lines(features_story())))
    for tid in ("reasons", "inputs", "reading"):
        assert SAVED_LINES[f"{tid}/notes"] in notes[tid], f"{tid}: the saved note reaches the export"
    assert "Keep each reason short." not in notes["reasons"], "the saved note replaces the model's"


def test_4_save_line_on_a_general_deck_serves_the_lines(app_client):
    app = app_client
    version = app.store_via_save_story(features_story())
    for line_id, text in SAVED_LINES.items():
        version = htmlit_deck.save_line(app.sid, line_id, text, expected_version=version)["version"]
    loaded = htmlit_deck.load(app.sid)["story"]
    assert htmlit_deck.lines(loaded) == {**SAVED_LINES, "inputs/whole": SAVED_LINES["inputs/settled"],
                                         "reasons/whole": SAVED_LINES["reasons/settled"]}
    r = app.get_file("deck.html")
    assert r.status_code == 200, r.text
    assert json_block(r.text, htmlit_deck.LINES_BLOCK_ID) == htmlit_deck.lines(loaded)
    single = app.get_file(htmlit_deck.SINGLE_FILE_NAME)
    assert single.status_code == 200
    assert htmlit_deck._attr_of(_section_tag(single.text, "reasons"), "data-settled-say") \
        == SAVED_LINES["reasons/settled"]
    assert htmlit_deck._attr_of(_section_tag(single.text, "inputs"), "data-settled-cue") == CUE


# ---------------------------------------------------------------------------------------------------------------
# 5. The look, with R-look's default
# ---------------------------------------------------------------------------------------------------------------
#: BRIEF_TOKENS as the light theme's variables (tests/unit/test_htmlit_brand.py's mapping).
BRIEF_LIGHT = {"--accent": "#0055AA", "--ink": "#222222", "--paper": "#FAFAFA", "--bg": "#F0F0F0"}


def _wears(page: str, values: Dict[str, str] = BRIEF_LIGHT) -> bool:
    light = _light(_brand_css(page))
    return all(light.get(k) == v for k, v in values.items())


@pytest.fixture
def fresh_brand_cache():
    _brand_module().clear_brand_cache()
    yield
    _brand_module().clear_brand_cache()


def test_5_save_look_on_a_general_deck_dresses_the_built_and_served_deck(app_client, fresh_brand_cache):
    app = app_client
    ds_id = _make_ds(app.env, tokens=BRIEF_TOKENS)
    v1 = app.store_via_save_story(features_story())
    assert htmlit_deck.save_look(app.sid, ds_id, expected_version=v1) == {"design_system_id": ds_id,
                                                                          "version": v1 + 1}
    loaded = htmlit_deck.load(app.sid)["story"]
    assert htmlit_deck.look_id(loaded) == ds_id
    assert loaded["topics"] == features_story()["topics"]
    plain = htmlit_deck.render(loaded, "deck.html")
    assert OPENING not in plain, "the build cache never holds the branded copy"
    dressed = htmlit_deck.branded(loaded, plain)
    assert _wears(dressed)
    assert dressed == _brand_module().apply_brand(plain, _brand_of(app.env, ds_id))
    r = app.get_file("deck.html")
    assert r.status_code == 200 and _wears(r.text)


def test_5_with_no_look_an_unmarked_install_wears_the_org_default_everywhere(app_client, fresh_brand_cache):
    app = app_client
    ds_id = _customer_default(app.env)
    app.store_via_save_story(features_story())
    loaded = htmlit_deck.load(app.sid)["story"]
    before = copy.deepcopy(loaded)
    assert htmlit_deck.look_id(loaded) is None and "look" not in (loaded.get("deck") or {})
    want = _brand_of(app.env, ds_id)
    plain = htmlit_deck.render(loaded, "deck.html")

    assert htmlit_deck.branded(loaded, plain) == _brand_module().apply_brand(plain, want)
    for tid in ALL_IDS:
        page = htmlit_deck.topic_preview(loaded, tid)
        assert _wears(page), f"the {tid} preview wears the default"
    documents = htmlit_deck.export_documents(loaded)
    assert [_doc_topic(d["html"]) for d in documents] == ALL_IDS
    assert all(_wears(d["html"]) for d in documents), "every export page wears the default"
    for name in ("deck.html", htmlit_deck.SINGLE_FILE_NAME):
        r = app.get_file(name)
        assert r.status_code == 200 and _wears(r.text), name

    assert loaded == before
    stored = htmlit_deck.load(app.sid)["story"]
    assert stored == before and "look" not in (stored.get("deck") or {}), "the default never writes deck.look"


def test_5_a_marked_install_wears_html_it_s_own_look(app_client, fresh_brand_cache):
    app = app_client
    _customer_default(app.env)
    _mark_install(app.env)
    app.store_via_save_story(features_story())
    loaded = htmlit_deck.load(app.sid)["story"]
    plain = htmlit_deck.render(loaded, "deck.html")
    # Decision 4: on a databricks_install install the general deck in html-it's own look shows the light lockup.
    assert htmlit_deck.branded(loaded, plain) == _brand_module().with_house_lockup(plain)
    assert OPENING not in htmlit_deck.topic_preview(loaded, "options")
    assert all(OPENING not in d["html"] for d in htmlit_deck.export_documents(loaded))
    assert OPENING not in app.get_file("deck.html").text


# ---------------------------------------------------------------------------------------------------------------
# 6. PDF, PowerPoint and Save as HTML
# ---------------------------------------------------------------------------------------------------------------
@pytest.fixture
def general_export(env, monkeypatch):
    """A permitted html-it session whose stored story is the features story with saved lines, the pipeline up, as
    tests/unit/test_htmlit_export_routes.py's ``htmlit_session`` sets one up. ``env`` backs ``branded``'s session."""
    story = _with_saved_lines(features_story())
    monkeypatch.setattr(export_routes, "_check_deck_permission_for_session", lambda *_: None)
    monkeypatch.setattr(gs_routes, "_check_deck_permission_for_session", lambda *_: None)
    monkeypatch.setattr(htmlit_deck, "session_kind", lambda *_a, **_k: "htmlit")
    monkeypatch.setattr(htmlit_deck, "load", lambda *_: {"story": copy.deepcopy(story), "version": 3,
                                                          "updated_at": "2026-12-15T00:00:00"})
    monkeypatch.setattr(pptx_from_html_huashu, "is_available", lambda: True)
    recorder = Recorder()
    monkeypatch.setattr(pptx_from_html_huashu, "build_pptx_huashu", recorder)
    return SimpleNamespace(story=story, recorder=recorder)


def _assert_the_topic_documents(documents, story):
    assert [_doc_topic(d["html"]) for d in documents] == ALL_IDS, "one document per topic, in deck order"
    assert ALL_IDS[-2:] == ["appendix", "reading"] and len(documents) == htmlit_deck.topic_count(story) == 12
    assert documents == htmlit_deck.export_documents(story)
    notes = _notes_by_topic(documents)
    assert notes["reasons"].startswith(SAVED_LINES["reasons/settled"])
    assert notes["appendix"].startswith("More detail") and notes["reading"].startswith("Further reading")


def test_6_the_powerpoint_route_gets_one_document_per_topic_with_the_appendix(general_export):
    response = export_routes.export_pptx_huashu_htmlit(export_routes.ExportPPTXEditableRequest(session_id="s"))
    [(args, kwargs)] = general_export.recorder.calls
    assert args[0] == TITLE and kwargs == {"bypass_validation": True}
    _assert_the_topic_documents(args[1], general_export.story)
    assert response.body == PPTX
    assert response.headers["X-Huashu-Total-Slides"] == "12"


def test_6_the_google_slides_route_gets_one_document_per_topic_with_the_appendix(general_export, monkeypatch):
    auth = MagicMock()
    auth.is_authorized.return_value = True
    monkeypatch.setattr(gs_routes, "_get_auth", lambda db: auth)
    uploads = []

    def upload(auth_, session_id, pptx_bytes, title, *, route):
        uploads.append((session_id, pptx_bytes, title, route))
        return "pres-1", "https://docs.google.com/presentation/d/pres-1", False
    monkeypatch.setattr(gs_routes, "_upload_session_deck", upload)

    result = gs_routes.export_google_slides_from_htmlit(gs_routes.GoogleSlidesFromHtmlitRequest(session_id="s"),
                                                        db=MagicMock())
    [(_args, kwargs)] = general_export.recorder.calls
    assert kwargs["target"] == "gslides" and kwargs["title"] == TITLE
    _assert_the_topic_documents(kwargs["slides_html"], general_export.story)
    assert [u[1:3] for u in uploads] == [(PPTX, TITLE)]
    assert result.total_slides == 12


def test_6_the_single_file_holds_the_presenter_once_and_no_presenter_link(app_client):
    app = app_client
    story = _with_saved_lines(features_story())
    app.store_via_save_story(story)
    built = htmlit_deck.render(story, "deck.html")
    quoted = f"'{htmlit_deck.PRESENTER_B64_PLACEHOLDER}'"
    assert built.count(htmlit_deck._NOTES_URL_ATTR) == 1 and built.count("data-notes-url=") == 1
    assert built.count(quoted) == 1
    presenter = base64.b64encode(htmlit_deck.render(story, htmlit_deck.PRESENTER_NAME).encode("utf-8")).decode()
    for single in (htmlit_deck.single_file_html(story), app.get_file(htmlit_deck.SINGLE_FILE_NAME).text):
        assert single.count(presenter) == 1, "the presenter page is inside, once"
        assert "data-notes-url=" not in single and quoted not in single
        assert [t.id for t in htmlit_deck.topics_from_deck(single)] == ALL_IDS


@pytest.mark.parametrize("tid", ALL_IDS)
def test_6_topic_preview_opens_every_general_topic_settled(app_client, tid):
    app = app_client
    app.store_via_save_story(features_story())
    page = htmlit_deck.topic_preview(features_story(), tid)
    assert _doc_topic(page) == tid
    assert "document.documentElement.classList.add('htmlit-capture')" in page
    assert [t.id for t in htmlit_deck.topics_from_deck(page)] == ALL_IDS
    r = app.client.get(f"/api/sessions/{app.sid}/htmlit/topics/{tid}.html")
    assert r.status_code == 200, r.text
    assert _doc_topic(r.text) == tid


def test_6_topic_preview_refuses_a_topic_the_general_deck_lacks(app_client):
    app = app_client
    app.store_via_save_story(features_story())
    with pytest.raises(ValueError):
        htmlit_deck.topic_preview(features_story(), "intro")
    assert app.client.get(f"/api/sessions/{app.sid}/htmlit/topics/intro.html").status_code == 404


# ---------------------------------------------------------------------------------------------------------------
# 7. The revise turn: architect_view through the architect node's html-it branch
# ---------------------------------------------------------------------------------------------------------------
def _ruling_15_view(story: dict, ds_id: Optional[int]) -> DeckSpec:
    """Ruling 15, field by field, written from the fixture rather than from architect_view."""
    ts = htmlit_deck.topics(story)
    return DeckSpec(
        title=TITLE,
        audience="",
        purpose="Presenter name, and the date",
        argument=TITLE,
        call_to_action="Start with version 1.5 of the plan",
        narrative_arc=[t.label for t in ts],
        design_contract=DesignContractRef(design_system_id=ds_id),
        resolved_data=ResolvedData(synthesis="", gaps=[], figures=[
            ResolvedFigure(key="People", value="40", source="html-it story"),
            ResolvedFigure(key="Time", value="2.5 weeks", source="html-it story"),
            ResolvedFigure(key="Budget", value="Small", source="html-it story"),
        ]),
        slides=[SlideSpec(position=i, purpose=t.label, content_brief=t.whole_say or t.settled_say or "", assumes="",
                          hands_off="", data_references=[]) for i, t in enumerate(ts)],
    )


def test_7_architect_view_of_the_general_story_follows_ruling_15():
    story = features_story()
    spec = htmlit_deck.architect_view(story, 7)
    assert spec.model_dump() == _ruling_15_view(story, 7).model_dump()
    assert [s.purpose for s in spec.slides][3] == "Three reasons the team gains"
    assert len(spec.slides) == 12 and spec.slides[-1].purpose == "Further reading"
    with_audience = dict(story, audience="The move team")
    assert htmlit_deck.architect_view(with_audience, 7).audience == "The move team"


def test_7_an_edit_turn_on_a_general_deck_reaches_the_story_writer_with_no_key_error(architect_harness, graph_env,
                                                                                       model_guard):
    story = features_story()
    write_story_row(graph_env.session_id, story)
    run = architect_harness(htmlit=True, story=None, message="Change topic 4 to lead with the kitchen",
                            answer={"intent": "edit", "target_positions": [3],
                                    "operations": [{"op": "insert", "position": 4}]})
    ds_id = htmlit_deck.htmlit_design_system_id()
    assert run.model_calls == 1
    assert run.updates["architect_intent"] == "edit" and run.updates["error_state"] is None
    assert run.payload["committed_slide_count"] == 12
    assert run.payload["slide_numbering"] == [{"slide_number": i + 1, "position": i} for i in range(12)]
    assert run.payload["current_deck_spec"] == _ruling_15_view(story, ds_id).model_dump()
    assert run.payload["current_deck_spec"]["slides"][3]["purpose"] == "Three reasons the team gains"
    assert scoped_vals(run.state_after, "htmlit_changes") == {
        "target_positions": [3], "operations": [{"op": "insert", "position": 4}], "deck_changes": None}
    spec = run.updates["deck_spec"]
    assert isinstance(spec, DeckSpec)
    assert spec.model_dump() == _ruling_15_view(story, ds_id).model_dump()
    assert run.session_slides_written == 0 and run.write_deck_level_columns_calls == 0
    assert model_guard.turn_calls("architect") == [1], "the architect's own one call, and no other"
    assert model_guard.problems() == []


def test_7_a_discuss_turn_on_a_general_deck_sees_the_deck_as_it_is(architect_harness, graph_env):
    story = features_story()
    write_story_row(graph_env.session_id, story)
    run = architect_harness(htmlit=True, story=None, message="What does slide 12 say?")
    assert run.model_calls == 1
    assert run.updates["architect_intent"] == "discuss" and run.updates["error_state"] is None
    assert run.payload["current_deck_spec"]["call_to_action"] == "Start with version 1.5 of the plan"
    assert run.payload["slide_references"][0]["positions"] == [11]


# ---------------------------------------------------------------------------------------------------------------
# 8. Latency: the story writer's one call per turn, plus at most one retry, and no other
# ---------------------------------------------------------------------------------------------------------------
def _raw_features() -> dict:
    return json.loads(FEATURES_STORY_PATH.read_text(encoding="utf-8"))


#: A general-shaped answer the general check rejects (a kind the kit does not have), so the writer retries.
BROKEN_GENERAL = {"mode": "general", "title": TITLE, "topics": [{"kind": "nope", "title": "Not a kind"}]}


def test_8_a_general_build_turn_makes_one_model_call_in_the_story_writer(writer_env, model_guard):
    run = writer_env.fresh().run(answers=[{"story": _raw_features()}], intent="build")
    assert run.model_calls == 1
    stored = htmlit_deck.load(run.session_id)["story"]
    assert htmlit_general.is_general(stored) and [t["id"] for t in stored["topics"]] == ALL_IDS
    assert model_guard.turn_calls("story_writer") == [1]
    assert model_guard.problems() == []


def test_8_a_general_revise_turn_makes_one_model_call_in_the_story_writer(writer_env, model_guard):
    writer_env.store(features_story())
    revised = _raw_features()
    revised["topics"][3]["title"] = "Four reasons the team gains"
    run = writer_env.run(answers=[{"story": revised}], intent="edit",
                         htmlit_changes={"target_positions": [3], "operations": [], "deck_changes": None})
    assert run.model_calls == 1
    assert run.payloads[0]["current_story"] == features_story()
    stored = htmlit_deck.load(run.session_id)["story"]
    assert htmlit_general.is_general(stored) and stored["topics"][3]["title"] == "Four reasons the team gains"
    assert model_guard.turn_calls("story_writer") == [1]
    assert model_guard.problems() == []


def test_8_a_broken_general_answer_gets_one_retry_and_never_a_second(writer_env, model_guard):
    # A third answer is queued: a second retry would take it and be counted, not crash.
    run = writer_env.fresh().run(answers=[{"story": BROKEN_GENERAL}, {"story": BROKEN_GENERAL},
                                          {"story": _raw_features()}], intent="build",
                                 raises=htmlit_deck.HtmlitStoryNotBuiltError)
    assert run.model_calls == 2
    assert RETRY_LEAD not in run.prompts[0] and RETRY_LEAD in run.prompts[1]
    assert model_guard.turn_calls("story_writer") == [2]
    ok = writer_env.fresh().run(answers=[{"story": BROKEN_GENERAL}, {"story": _raw_features()}], intent="build")
    assert ok.model_calls == 2
    assert model_guard.turn_calls("story_writer") == [2, 2]
    assert model_guard.problems() == []


def test_8_the_features_of_a_general_deck_make_no_model_call(app_client, model_guard, fresh_brand_cache):
    """Tests 1 to 6 in one pass, so a hidden call shows here as well as in each test's teardown: builds, edits,
    lines, look, the default look, every preview, every export page and the single file."""
    app = app_client
    _customer_default(app.env)
    version = app.store_via_save_story(features_story())
    version = htmlit_deck.save_builds_level(app.sid, "on", expected_version=version)["version"]
    version = htmlit_deck.save_line(app.sid, "reasons/notes", "A note.", expected_version=version)["version"]
    loaded = htmlit_deck.load(app.sid)["story"]
    htmlit_deck.with_builds(loaded)
    htmlit_deck.architect_view(loaded, 7)
    for tid in ALL_IDS:
        htmlit_deck.topic_preview(loaded, tid)
    htmlit_deck.export_documents(loaded)
    htmlit_deck.single_file_html(loaded)
    for name in htmlit_deck.FILES:
        assert app.get_file(name).status_code == 200
    assert model_guard.calls == [] and model_guard.turns == []
