# ruff: noqa: F811 — fixtures are imported, then requested by name.
"""Integration: Tasks 16e, 17a and 17b together on the merged branch, the server half.

16e stores a typed run as ``deck.text["<element id>~<k>"]`` and a link's address as ``deck.text["<link id>@href"]``.
17a lands topics whole or merges them to two builds (``deck.builds``), and 17b's Builds select
(``deck.builds_level``) overrides the level at ``_build_all``. What is pinned here:

1. A typed leaf, a typed run and a link address show the same under Medium, On and Off, on a topic every level shows
   whole (``intro`` under Medium and Off), on a topic Medium merges (``story``, and ``platform`` when picked) and on a
   topic Medium shows whole only because it is not picked (``platform`` under the default pick). The level comes from
   the story's own ``deck.builds`` or from the person's select; both are checked. "Shows" is read by running the deck's
   own boot apply rule (text_edit.py) on the built markup: the deck applies each entry only where the element at its
   path still holds ``old``, so a level that moved an element, or dropped the entry, shows html-it's own words.
2. A chat turn after a Builds select keeps the runs, the address and ``builds_level`` together, and the rebuilt deck
   shows all three at the person's level. The model is stubbed as the story-writer tests do (``writer_env``).

The browser half is ``test_htmlit_cross_task_browser.py``.
"""
from __future__ import annotations

import copy
import json
import pathlib
import re
from html.parser import HTMLParser

import pytest

from src.services import htmlit_deck
from src.services.graph.state import scoped
from tests.unit.test_htmlit_story_writer import (  # noqa: F401  (fixtures)
    graph_env,
    writer_env,
)

FIX = pathlib.Path(__file__).parent / "fixtures" / "htmlit_stories"
POV = json.loads((FIX / "pov_example.json").read_text())
DEMO = json.loads((FIX / "demo_example.json").read_text())

# The typed ids, the same paths on both worked examples.
PATH_TITLE = "intro/1.0.0.2.0.1.1.0"      # a leaf in a path-row <button>, "The story"
CHECK_RUN = "intro/1.0.0.4.0.1~0"         # a checklist row's words beside its check mark
STORY_RUN = "story/0.1~0"                 # the story heading's lead beside its accent span
STORY_LEAF = "story/1.0.0.0.0.0"          # a leaf in the story's first build step
DOCS = "platform/1.0.2.0.1.0"             # the docs link "Genie Ontology" (a leaf in an <a>)
DOCS_HREF = DOCS + "@href"
OWN_HREF = "https://docs.databricks.com/aws/en/genie/genie-ontology"
NEW_HREF = "https://example.com/mk-cross-task"

TYPED_IDS = (PATH_TITLE, CHECK_RUN, STORY_RUN, STORY_LEAF, DOCS, DOCS_HREF)
OWN_KNOWN = {PATH_TITLE: "The story", CHECK_RUN: "A first use case", DOCS: "Genie Ontology", DOCS_HREF: OWN_HREF}

PICK_PLATFORM = ["story", "platform"]
_DATA_B = re.compile(r'\sdata-b="(\d+)"')
_BUILD_ATTRS = {"data-b", "data-say", "data-caption", "data-cue", "data-settled-say", "data-settled-cue",
                "data-builds-level"}


@pytest.fixture(autouse=True)
def _fresh_cache():
    htmlit_deck.clear_build_cache()
    yield
    htmlit_deck.clear_build_cache()


# --- a small DOM, and text_edit.py's boot apply on it -------------------------------------------------------------

_VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}


class _El:
    def __init__(self, tag, attrs, parent):
        self.tag, self.attrs, self.kids, self.parent = tag, dict(attrs), [], parent


class _Comment:
    def __init__(self, data):
        self.data = data


class _Tree(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = _El("#root", {}, None)
        self.cur = self.root

    def handle_starttag(self, tag, attrs):
        el = _El(tag, attrs, self.cur)
        self.cur.kids.append(el)
        if tag not in _VOID:
            self.cur = el

    def handle_startendtag(self, tag, attrs):
        self.cur.kids.append(_El(tag, attrs, self.cur))

    def handle_endtag(self, tag):
        at = self.cur
        while at is not self.root and at.tag != tag:
            at = at.parent
        if at is not self.root:
            self.cur = at.parent

    def handle_data(self, data):
        self.cur.kids.append(data)

    def handle_comment(self, data):
        self.cur.kids.append(_Comment(data))


def _children(el):
    return [k for k in el.kids if isinstance(k, _El)]


def _text(el) -> str:
    return "".join(_text(k) if isinstance(k, _El) else k for k in el.kids if not isinstance(k, _Comment))


def _collapse(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip()


def _runs(el):
    """text_edit.py's ``runsOf``: each maximal sequence of consecutive text nodes whose collapsed text is not empty."""
    out, cur = [], None
    for k in el.kids:
        if isinstance(k, str):
            if cur is None:
                cur = []
                out.append(cur)
            cur.append(k)
        else:
            cur = None
    return ["".join(r) for r in out if _collapse("".join(r))]


def _parse(deck_html: str):
    tree = _Tree()
    tree.feed(deck_html)
    return tree.root


def _sections(root) -> dict:
    out = {}

    def walk(el):
        for k in _children(el):
            if k.tag == "section" and "slide" in k.attrs.get("class", "").split() and k.attrs.get("data-slide-id"):
                out.setdefault(k.attrs["data-slide-id"], k)
            else:
                walk(k)

    walk(root)
    return out


def _by_id(root, element_id: str):
    for el in _all(root):
        if el.attrs.get("id") == element_id:
            return el
    return None


def _all(el):
    for k in _children(el):
        yield k
        yield from _all(k)


def _at_path(sections: dict, base_id: str):
    topic, path = base_id.split("/", 1)
    el = sections.get(topic)
    for step in path.split("."):
        kids = _children(el) if el is not None else []
        el = kids[int(step)] if int(step) < len(kids) else None
    return el


def _shown(deck_html: str) -> dict:
    """What the deck shows for each typed id after text_edit.py's boot apply: a leaf's words, a run's words, a link's
    address. Each stored entry is applied only where its element still holds ``old`` (the deck's own rule)."""
    root = _parse(deck_html)
    sections = _sections(root)
    block = _by_id(root, "tellr-text")
    found = json.loads(_text(block)) if block is not None else {}
    shown = {}
    for text_id in TYPED_IDS:
        if text_id.endswith("@href"):
            a = _at_path(sections, text_id[:-5])
            assert a is not None and a.tag == "a", text_id
            shown[text_id] = a.attrs.get("href")
            entry = found.get(text_id)
            if entry and a.attrs.get("href") == entry["old"]:
                shown[text_id] = entry["text"]
        elif "~" in text_id:
            base, k = text_id.split("~")
            el = _at_path(sections, base)
            assert el is not None and _children(el), text_id
            runs = _runs(el)
            shown[text_id] = _collapse(runs[int(k)])
            entry = found.get(text_id)
            if entry and shown[text_id] == entry["old"]:
                shown[text_id] = _collapse(entry["text"])
        else:
            el = _at_path(sections, text_id)
            assert el is not None and not _children(el), text_id
            shown[text_id] = _collapse(_text(el))
            entry = found.get(text_id)
            if entry and shown[text_id] == entry["old"]:
                shown[text_id] = entry["text"]
    return shown


def _shape(deck_html: str, topic: str) -> str:
    """A topic section as markup with every attribute a builds level may touch left out."""
    sec = _sections(_parse(deck_html))[topic]

    def out(el):
        attrs = "".join(f' {k}="{v}"' for k, v in sorted(el.attrs.items()) if k not in _BUILD_ATTRS)
        inner = "".join(out(k) if isinstance(k, _El) else ("" if isinstance(k, _Comment) else k) for k in el.kids)
        return f"<{el.tag}{attrs}>{inner}</{el.tag}>"

    return out(sec)


def _builds_in(deck_html: str, topic: str) -> set:
    return {int(b) for b in _DATA_B.findall(htmlit_deck.topic_sections(deck_html)[topic])}


# --- the stories --------------------------------------------------------------------------------------------------


def _story(base: dict, builds, builds_level=None) -> dict:
    out = copy.deepcopy(base)
    out.setdefault("deck", {})["builds"] = copy.deepcopy(builds)
    if builds_level is not None:
        out["deck"]["builds_level"] = builds_level
    return out


def _own(base: dict) -> dict:
    """html-it's own words and address for each typed id, read off the On deck."""
    return _shown(htmlit_deck.render(_story(base, {"level": "on"}), "deck.html"))


def _typed(base: dict) -> dict:
    """The ``deck.text`` entries of a person who typed every id and changed the link's address."""
    own = _own(base)
    for text_id, words in OWN_KNOWN.items():
        assert own[text_id] == words, text_id
    entries = {}
    for text_id in TYPED_IDS:
        new = NEW_HREF if text_id == DOCS_HREF else f"MK {text_id.split('/')[0]} {len(entries)}"
        entries[text_id] = {"old": own[text_id], "text": new}
    return entries


def _with_typed(story: dict, entries: dict) -> dict:
    for text_id, entry in entries.items():
        story = htmlit_deck.with_text(story, text_id, entry["old"], entry["text"])
    return story


# Each variant: the stored deck.builds, the person's select (or None), the level as built, and which of the three
# typed topics build as built (merged to builds 0 and 1 under Medium, html-it's own under On).
VARIANTS = [
    ("medium-default", {"level": "medium", "topics": ["big-picture", "story"]}, None, "medium", {"story"}),
    ("medium-platform", {"level": "medium", "topics": PICK_PLATFORM}, None, "medium", {"story", "platform"}),
    ("on", {"level": "on", "topics": PICK_PLATFORM}, None, "on", {"intro", "story", "platform"}),
    ("off", {"level": "off", "topics": PICK_PLATFORM}, None, "off", set()),
    ("select-on", {"level": "medium", "topics": PICK_PLATFORM}, "on", "on", {"intro", "story", "platform"}),
    ("select-off", {"level": "medium", "topics": PICK_PLATFORM}, "off", "off", set()),
    ("select-medium", {"level": "on", "topics": PICK_PLATFORM}, "medium", "medium", {"story", "platform"}),
]


@pytest.mark.parametrize("base", [DEMO, POV], ids=["demo", "pov"])
@pytest.mark.parametrize("name, builds, select, level, built", VARIANTS, ids=[v[0] for v in VARIANTS])
def test_typed_words_runs_and_an_address_show_the_same_at_every_level(base, name, builds, select, level, built):
    entries = _typed(base)
    story = _with_typed(_story(base, builds, select), entries)
    want = {text_id: entry["text"] for text_id, entry in entries.items()}
    for which in ("deck.html", htmlit_deck.SINGLE_FILE_NAME):
        deck = htmlit_deck.render(story, which)
        assert f'<body data-builds-level="{level}"' in deck, which
        for topic in ("intro", "story", "platform"):
            steps = _builds_in(deck, topic)
            if topic not in built:
                assert steps == set(), f"{topic} shows whole at {name}"
            elif level == "medium":
                assert steps == {0, 1}, f"{topic} is merged to two builds at {name}"
            else:
                assert len(steps) >= 2, f"{topic} keeps html-it's own builds at {name}"
        assert _shown(deck) == want, which


@pytest.mark.parametrize("base", [DEMO, POV], ids=["demo", "pov"])
def test_the_typed_topics_are_the_same_markup_at_every_level_but_for_the_build_attributes(base):
    story = _with_typed(_story(base, {"level": "medium", "topics": PICK_PLATFORM}), _typed(base))
    decks = {name: htmlit_deck.render(_story(story, builds, select), "deck.html")
             for name, builds, select, _, _ in VARIANTS}
    for topic in ("intro", "story", "platform"):
        shapes = {name: _shape(deck, topic) for name, deck in decks.items()}
        assert len(set(shapes.values())) == 1, f"{topic} differs between levels: {sorted(shapes)}"


@pytest.mark.parametrize("base", [DEMO, POV], ids=["demo", "pov"])
def test_with_no_typed_entries_every_level_shows_html_it_s_own(base):
    own = _own(base)
    for _, builds, select, _, _ in VARIANTS:
        assert _shown(htmlit_deck.render(_story(base, builds, select), "deck.html")) == own


# --- 2: a chat turn after a Builds select --------------------------------------------------------------------------


RUNS_AND_ADDRESS = (CHECK_RUN, STORY_RUN, DOCS_HREF)


@pytest.mark.parametrize("select", ["on", "off", "medium"])
def test_a_chat_turn_after_a_builds_select_keeps_the_runs_the_address_and_the_level(writer_env, select):
    first = writer_env.run(answers=[{"story": copy.deepcopy(POV)}], intent="build")
    assert first.updates == {"htmlit_saved": scoped(first.turn_id, True)}
    sid = first.session_id
    typed = {text_id: entry for text_id, entry in _typed(POV).items() if text_id in RUNS_AND_ADDRESS}
    for text_id, entry in typed.items():
        htmlit_deck.save_text(sid, text_id, entry["old"], entry["text"], expected_version=None)
    out = htmlit_deck.save_builds_level(sid, select, expected_version=None)
    assert out["builds_level"] == select
    before = htmlit_deck.load(sid)
    assert before["story"]["deck"]["text"] == typed

    # The model sees the story as the Story view shows it (no person edits) and answers a revision that writes its
    # own deck.text and builds_level, which a turn never keeps over a person's.
    revised = dict(htmlit_deck.story_for_editing(before["story"]), title="Revised title")
    revised["deck"] = dict(revised.get("deck", {}), text={CHECK_RUN: {"old": "x", "text": "model words"}},
                           builds_level="on" if select != "on" else "off")
    run = writer_env.run(answers=[{"story": copy.deepcopy(revised)}], intent="edit")
    assert run.model_calls == 1
    assert run.updates == {"htmlit_saved": scoped(run.turn_id, True)}

    saved = htmlit_deck.load(sid)
    assert saved["version"] == before["version"] + 1
    assert saved["story"]["title"] == "Revised title"
    assert saved["story"]["deck"]["text"] == typed, "the runs and the address survive the turn"
    assert saved["story"]["deck"]["builds_level"] == select, "the select survives the turn"
    assert saved["story"]["deck"]["builds"] == before["story"]["deck"]["builds"]

    deck = htmlit_deck.render(saved["story"], "deck.html")
    assert f'<body data-builds-level="{select}"' in deck
    shown = _shown(deck)
    for text_id, entry in typed.items():
        assert shown[text_id] == entry["text"], text_id
    [reply] = [r for r in run.replies if r.request_id == run.request_id]
    assert "Builds select" not in reply.text, "the turn asked for no level"


def test_a_chat_turn_that_asks_for_another_level_keeps_the_typed_edits_and_says_the_select_wins(writer_env):
    first = writer_env.run(answers=[{"story": copy.deepcopy(POV)}], intent="build")
    sid = first.session_id
    typed = {text_id: entry for text_id, entry in _typed(POV).items() if text_id in RUNS_AND_ADDRESS}
    for text_id, entry in typed.items():
        htmlit_deck.save_text(sid, text_id, entry["old"], entry["text"], expected_version=None)
    htmlit_deck.save_builds_level(sid, "off", expected_version=None)
    before = htmlit_deck.load(sid)["story"]

    revised = dict(htmlit_deck.story_for_editing(before), title="Revised title")
    revised["deck"] = dict(revised.get("deck", {}), builds={"level": "on", "topics": ["story"]})
    run = writer_env.run(answers=[{"story": copy.deepcopy(revised)}], intent="edit")
    saved = htmlit_deck.load(sid)["story"]
    assert saved["deck"]["text"] == typed
    assert saved["deck"]["builds_level"] == "off"
    assert saved["deck"]["builds"]["level"] == "on"
    deck = htmlit_deck.render(saved, "deck.html")
    assert '<body data-builds-level="off"' in deck and not _DATA_B.search(deck)
    shown = _shown(deck)
    assert all(shown[text_id] == entry["text"] for text_id, entry in typed.items())
    [reply] = [r for r in run.replies if r.request_id == run.request_id]
    assert reply.text.endswith("To change it, pick another level in that select.")
