"""Whole-slide scripts and Builds Medium, On and Off on general html-it decks (plan Task 7b).

The ``topic_kinds`` kit patch (``scripts/html_it_kit_patches/topic_kinds.py``) builds a general story's On deck: every
content topic (``points``, ``compare``, ``figures``, ``close``) carries one ``.step[data-b]`` per item. Task 7b adds:

* R-whole: every content topic gets a whole-slide script (``data-whole-say``) through ``add_whole_say``: the story's
  ``deck.whole_say[id]`` when set, else the same default text as the topic's default settled say (the headline as one
  sentence, then each item as its own paragraph, a blank line between).
* ``general_builds_choice(value, ids, built, kinds, *, diagrams)`` in the kit (Task A6, decision 10; the rules live in
  the ``builds_level`` patch's block), with ``builds_choice``'s return shape: the Medium picks are every id in deck
  order that passes the diagram test (``general_diagram_ids``), has builds in the On deck and is not a ``title``,
  ``section``, ``end`` or ``map`` topic, with no cap. ``deck.builds.topics`` never chooses; its only notes are
  ``("level",)`` and ``("unknown", entry)``.
* The general ``build`` applies ``deck.builds`` through ``general_levels`` (a Medium pick keeps every build, no merge;
  every other built topic is whole; every build is kept at On and stripped at Off), then writes
  ``data-builds-level`` on ``<body>``.

Until Task 8b, ``render`` and the story-level readers cannot build a general story (plan correction 5), so every deck
here is built with ``htmlit_deck.kit()["deck"].build(story, htmlit_deck.PRESENTER_NAME)`` and read only through the
HTML readers. The level is chosen as the kit reads it for preset decks: ``deck.builds.level`` (Tellr maps the person's
``deck.builds_level`` onto it before every build, ``htmlit_deck.py`` near line 196).
"""

from __future__ import annotations

import copy
import html
import inspect
import re
import subprocess

import pytest

from src.services import htmlit_deck
from tests.unit import test_htmlit_general_contract as contract
from tests.unit import test_htmlit_topic_kinds as kinds_tests

REPO = kinds_tests.REPO
EXAMPLE = kinds_tests.EXAMPLE
CONTENT_KINDS = ("points", "compare", "figures", "close")
LEVELS = ("medium", "on", "off")
BODY_LEVEL = re.compile(r'<body\b[^>]*\sdata-builds-level="([^"]*)"')

_tree = kinds_tests._tree
_section_node = kinds_tests._section_node
_steps = kinds_tests._steps
_typeable = kinds_tests._typeable
_paths = kinds_tests._paths
_shape = kinds_tests._shape
_assert_default_say = kinds_tests._assert_default_say


def _kit():
    return htmlit_deck.kit()["deck"]


def _need(name):
    """A name Task 7b adds to the kit; a missing one fails the test by name, never errors at import."""
    mod = _kit()
    if not hasattr(mod, name):
        pytest.fail(f"the vendored builder has no {name}: Task 7b's part of scripts/html_it_kit_patches/topic_kinds.py "
                    "is not applied")
    return getattr(mod, name)


# A six-topic general deck: four content topics, each with three builds or more (the compare has a change), so a
# merge at Medium would be visible and the general split (the first item, then the rest) differs from the turn split (all
# but the last, then the last). No acronyms anywhere, so every spoken pass leaves the text as written.
SIX = {
    "mode": "general",
    "title": "Plan the next quarter",
    "topics": [
        {"kind": "title", "id": "opening", "title": "Plan the next quarter"},
        {"kind": "points", "id": "plan", "title": "Our plan for today",
         "points": [{"text": "The options", "sub": "Side by side"}, {"text": "What it takes", "sub": "The inputs"},
                    "First step"]},
        {"kind": "figures", "id": "sizing", "title": "What the first step takes",
         "figures": [{"label": "People", "value": "3"}, {"label": "Weekly time", "value": "4 hours"},
                     {"label": "First review", "value": "2 weeks"}]},
        {"kind": "compare", "id": "options", "title": "Two ways to start",
         "left": {"label": "Today", "points": ["A known path", "It works"]}, "change": "One change",
         "right": {"label": "Next", "points": ["A clearer route"]}},
        {"kind": "close", "id": "next", "title": "Agree the first step",
         "points": ["Choose the step", "Name the owner", "Set a date"]},
        {"kind": "end", "id": "thanks"},
    ],
}
# An agenda (a points topic whose items jump) right after the title, then three more built topics (test 2).
AGENDA = {
    "mode": "general",
    "title": "Quarterly plan",
    "topics": [
        {"kind": "title", "id": "opening", "title": "Quarterly plan"},
        {"kind": "points", "id": "agenda", "title": "Where today goes",
         "points": [{"text": "The options", "goto": "options"}, {"text": "What it takes", "goto": "sizing"},
                    "A plain item"]},
        {"kind": "compare", "id": "options", "title": "Two ways to start",
         "left": {"label": "Today", "points": ["A known path"]}, "change": "One change",
         "right": {"label": "Next", "points": ["A clearer route"]}},
        {"kind": "figures", "id": "sizing", "title": "What it takes",
         "figures": [{"label": "People", "value": "3"}, {"label": "Weeks", "value": "2"},
                     {"label": "Reviews", "value": "1"}]},
        {"kind": "end", "id": "thanks"},
    ],
}
# Two parts, so a section id can be named in deck.builds.topics (test 4).
PARTS = {
    "mode": "general",
    "title": "Two parts",
    "topics": [
        {"kind": "title", "id": "opening", "title": "Two parts"},
        {"kind": "section", "id": "part-one", "title": "Where we are"},
        {"kind": "points", "id": "plan", "title": "Our plan for today",
         "points": ["The options", "What it takes", "First step"]},
        {"kind": "figures", "id": "sizing", "title": "What it takes",
         "figures": [{"label": "People", "value": "3"}, {"label": "Weeks", "value": "2"}]},
        {"kind": "section", "id": "part-two", "title": "Where we go"},
        {"kind": "close", "id": "next", "title": "Agree the first step",
         "points": ["Choose the step", "Name the owner", "Set a date"]},
        {"kind": "end", "id": "thanks"},
    ],
}


# ---------------------------------------------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------------------------------------------
def _with_builds(story, level=None, topics=None, whole_say=None):
    """A copy of *story* with deck.builds set (level and, when given, topics) and deck.whole_say when given."""
    out = copy.deepcopy(story)
    deck = out.setdefault("deck", {})
    if level is not None or topics is not None:
        builds = {}
        if level is not None:
            builds["level"] = level
        if topics is not None:
            builds["topics"] = list(topics)
        deck["builds"] = builds
    if whole_say is not None:
        deck["whole_say"] = dict(whole_say)
    if not deck:
        out.pop("deck")
    return out


_BUILT: dict = {}


def _build(story):
    """The kit-built deck of *story*, cached by its JSON; build() must not change the story it is given."""
    key = repr(sorted(_flat(story)))
    if key not in _BUILT:
        given = copy.deepcopy(story)
        _BUILT[key] = _kit().build(given, htmlit_deck.PRESENTER_NAME)
        assert given == story, "build() must not change the story it is given"
    return _BUILT[key]


def _flat(x, path=""):
    if isinstance(x, dict):
        return [p for k, v in x.items() for p in _flat(v, f"{path}/{k}")] + [(path, "{}")]
    if isinstance(x, list):
        return [p for i, v in enumerate(x) for p in _flat(v, f"{path}[{i}]")] + [(path, f"[{len(x)}]")]
    return [(path, repr(x))]


def _sections(deck_html):
    """{id: (attrs, body)} for every section of a built deck, in deck order (htmlit_deck's own section regex)."""
    out = {}
    for m in htmlit_deck._SECTION.finditer(deck_html):
        sid = re.search(r'\sdata-slide-id="([^"]*)"', m.group(1))
        if sid:
            out[sid.group(1)] = (m.group(1), m.group(2))
    return out


def _attr(attrs, name):
    """An attribute of a section's opening tag, unescaped once, or None."""
    found = re.findall(r'\s' + re.escape(name) + r'="([^"]*)"', attrs)
    assert len(found) <= 1, f"the opening tag carries {name} {len(found)} times: {attrs!r}"
    return html.unescape(found[0]) if found else None


def _on_facts(story):
    """(ids, built, kinds, agenda) of the story's On deck, as the general build reads them: every section id in deck
    order; the ids whose section body has a data-b; {id: data-topic-kind}; the ids whose body has a data-goto."""
    sections = _sections(_build(_with_builds(story, "on")))
    ids = list(sections)
    built = {sid for sid, (_, body) in sections.items() if re.search(r'\sdata-b="\d+"', body)}
    kinds = {sid: _attr(attrs, "data-topic-kind") for sid, (attrs, _) in sections.items()}
    agenda = frozenset(sid for sid, (_, body) in sections.items() if "data-goto=" in body)
    return ids, built, kinds, agenda


def _builds_of(deck_html, tid):
    """[(data-build-id, data-b, data-say)] of every step of a section, in document order."""
    attrs, body = _sections(deck_html)[tid]
    sec = _section_node(f"<section{attrs}>{body}</section>")
    return [(s.attrs.get("data-build-id"), int(s.attrs["data-b"]), s.attrs.get("data-say")) for s in _steps(sec)]


def _body_level(deck_html):
    found = BODY_LEVEL.findall(deck_html)
    assert len(found) == 1, f"<body> carries data-builds-level exactly once, found {found!r}"
    return found[0]


def _topic(story, tid):
    return next(t for t in story["topics"] if t.get("id") == tid)


def _assert_every_build(medium, on, tid):
    """The Medium section of *tid* keeps every build of the On deck (decision 10: no merge): the same steps, in the
    same order, each with its own build number and its own script."""
    on_steps = _builds_of(on, tid)
    steps = _builds_of(medium, tid)
    assert len(on_steps) > 2, f"{tid}: the fixture needs more than two builds for a merge to show"
    assert [s[0] for s in steps] == [s[0] for s in on_steps], f"{tid}: every step is kept, in order"
    assert [s[1] for s in steps] == [s[1] for s in on_steps] == list(range(len(on_steps))), (
        f"{tid}: each item keeps its own build at Medium (no merge to two), got {steps!r}")
    assert [s[2] for s in steps] == [s[2] for s in on_steps], f"{tid}: each build keeps its own script"


def _assert_whole(deck_html, tid):
    _, body = _sections(deck_html)[tid]
    assert not re.search(r'\sdata-b="', body), f"{tid}: a whole topic carries no data-b"


# ---------------------------------------------------------------------------------------------------------------
# 1. Medium with no deck.builds.topics: every diagram topic keeps every build, the rest are whole (decision 10)
# ---------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("deck", ["no-deck", "level-only"])
def test_1_medium_builds_every_diagram_topic_with_every_step_and_leaves_every_other_whole(deck):
    story = copy.deepcopy(SIX) if deck == "no-deck" else _with_builds(SIX, "medium")
    on = _build(_with_builds(SIX, "on"))
    medium = _build(story)
    ids, built, _, _ = _on_facts(SIX)
    diagrams = [t for t in ids if t in built and t in _kit().general_diagram_ids(SIX)]
    assert diagrams == ["options", "next"], "the fixture's diagram topics (a compare and a three-point close)"
    assert _body_level(medium) == "medium"
    for tid in ids:
        if tid in diagrams:
            _assert_every_build(medium, on, tid)
        else:
            _assert_whole(medium, tid)


def test_1_general_builds_choice_never_picks_a_title_section_or_end_id():
    """The choice reads the kinds: a never kind is never a Medium pick, even if it reached the built and diagram
    sets."""
    choose = _need("general_builds_choice")
    ids, built, kinds, agenda = _on_facts(SIX)
    assert kinds == {"opening": "title", "plan": "points", "sizing": "figures", "options": "compare",
                     "next": "close", "thanks": "end"}
    diagrams = _kit().general_diagram_ids(SIX)
    assert diagrams == {"options", "next"}
    for value in (None, {"level": "medium"}):
        assert choose(copy.deepcopy(value), ids, set(built), dict(kinds), diagrams=diagrams) == (
            "medium", ["options", "next"], [])
        level, topics, _ = choose(copy.deepcopy(value), ids, set(built) | {"opening", "thanks"}, dict(kinds),
                                  diagrams=frozenset(diagrams) | {"opening", "thanks"})
        assert (level, topics) == ("medium", ["options", "next"]), "a title or end id is never a Medium pick"


# ---------------------------------------------------------------------------------------------------------------
# 2. The agenda is a points topic, so it is whole at Medium whatever deck.builds.topics names (decision 10)
# ---------------------------------------------------------------------------------------------------------------
def test_2_the_agenda_is_whole_at_medium():
    on = _build(_with_builds(AGENDA, "on"))
    medium = _build(copy.deepcopy(AGENDA))
    ids, built, _, agenda = _on_facts(AGENDA)
    assert agenda == {"agenda"} and built == {"agenda", "options", "sizing"}
    assert _body_level(medium) == "medium"
    _assert_whole(medium, "agenda")
    _assert_every_build(medium, on, "options")
    _assert_whole(medium, "sizing")
    for tid in ("opening", "thanks"):
        _assert_whole(medium, tid)


def test_2_deck_builds_topics_naming_the_agenda_leaves_it_whole():
    on = _build(_with_builds(AGENDA, "on"))
    medium = _build(_with_builds(AGENDA, "medium", ["agenda"]))
    _assert_whole(medium, "agenda")
    _assert_every_build(medium, on, "options")
    _assert_whole(medium, "sizing")


def test_2_general_builds_choice_never_picks_the_agenda():
    choose = _need("general_builds_choice")
    ids, built, kinds, agenda = _on_facts(AGENDA)
    diagrams = _kit().general_diagram_ids(AGENDA)
    assert diagrams == {"options"}, "the agenda (points) and the figures fail the diagram test"
    assert choose({"level": "medium"}, ids, set(built), dict(kinds), diagrams=diagrams) == ("medium", ["options"], [])
    assert choose({"level": "medium"}, ids, set(built), dict(kinds), diagrams=frozenset(diagrams) | {"agenda"}) == (
        "medium", ["agenda", "options"], []), "the choice reads only the diagram ids: nothing else is skipped"
    assert choose({"level": "medium", "topics": ["agenda"]}, ids, set(built), dict(kinds), diagrams=diagrams) == (
        "medium", ["options"], [])


# ---------------------------------------------------------------------------------------------------------------
# 3. Medium script: a whole content topic reads its headline and every item, and deck.whole_say wins
# ---------------------------------------------------------------------------------------------------------------
def test_3_every_content_topic_carries_a_whole_slide_script_equal_to_its_default_settled_say():
    on = _build(_with_builds(SIX, "on"))
    assert _kit().whole_say_gaps(on) == [], "no content topic is left without a whole-slide script"
    for tid, (attrs, _) in _sections(on).items():
        kind = _attr(attrs, "data-topic-kind")
        if kind not in CONTENT_KINDS:
            continue
        whole = _attr(attrs, "data-whole-say")
        assert whole is not None, f"{tid}: a content topic carries data-whole-say"
        assert whole == _attr(attrs, "data-settled-say"), f"{tid}: the default whole-say is the default settled say"
        _assert_default_say(whole, _topic(SIX, tid))
    # The exact default: the headline as one sentence, then each item as its own paragraph.
    assert _attr(_sections(on)["next"][0], "data-whole-say") == (
        "Agree the first step.\n\nChoose the step.\n\nName the owner.\n\nSet a date.")


@pytest.mark.parametrize("tid", ["plan", "sizing"])
def test_3_a_whole_topic_at_medium_reads_its_headline_and_every_item_in_the_script_and_the_notes(tid):
    medium = _build(copy.deepcopy(SIX))
    attrs, body = _sections(medium)[tid]
    assert not re.search(r'\sdata-b="', body), f"{tid} is whole at Medium"
    settled = _attr(attrs, "data-settled-say")
    assert settled == _attr(attrs, "data-whole-say"), "_builds_whole set the settled say to the whole-slide script"
    _assert_default_say(settled, _topic(SIX, tid))
    notes = htmlit_deck._topic_notes(body, tid, attrs, {})
    for words in kinds_tests._say_items(_topic(SIX, tid)):
        for w in words:
            assert w in notes, f"{tid}: the speaker notes read {w!r}"


def test_3_deck_whole_say_is_used_instead_of_the_default():
    own = "We agree one step today, with an owner and a date."
    own_next = "We close on one step, its owner and its date."
    medium = _build(_with_builds(SIX, whole_say={"plan": own, "next": own_next}))
    # plan (points) is whole at Medium: its settled say and its notes read deck.whole_say.
    attrs, body = _sections(medium)["plan"]
    assert _attr(attrs, "data-whole-say") == own, "deck.whole_say wins, and the section carries it once"
    assert _attr(attrs, "data-settled-say") == own
    assert htmlit_deck._topic_notes(body, "plan", attrs, {}).startswith(own)
    # next (close) builds at Medium (decision 10), so only its whole-slide script reads deck.whole_say.
    assert _attr(_sections(medium)["next"][0], "data-whole-say") == own_next
    other = _sections(medium)["options"][0]
    _assert_default_say(_attr(other, "data-whole-say"), _topic(SIX, "options"))


# ---------------------------------------------------------------------------------------------------------------
# 4. deck.builds.topics: only unknown and level notes, and the deck builds every diagram topic whatever it names
# ---------------------------------------------------------------------------------------------------------------
def test_4_general_builds_choice_notes_only_unknown_and_level():
    choose = _need("general_builds_choice")
    ids, built, kinds, agenda = _on_facts(PARTS)
    assert [kinds[t] for t in ids] == ["title", "section", "points", "figures", "section", "close", "end"]
    diagrams = _kit().general_diagram_ids(PARTS)
    assert diagrams == {"next"}
    value = {"level": "medium", "topics": ["opening", "part-one", "thanks", "nope", 5, "plan", "sizing", "next"]}
    assert choose(copy.deepcopy(value), ids, set(built), dict(kinds), diagrams=diagrams) == (
        "medium", ["next"], [("unknown", "nope"), ("unknown", 5)])
    assert choose({"level": "medium", "topics": ["part-two"]}, ids, set(built), dict(kinds), diagrams=diagrams) == (
        "medium", ["next"], [])
    assert choose({"level": "loud"}, ids, set(built), dict(kinds), diagrams=diagrams) == ("medium", ["next"],
                                                                                         [("level",)])
    for level in ("on", "off"):
        got = choose({"level": level, "topics": ["opening", "nope"]}, ids, set(built), dict(kinds),
                     diagrams=diagrams)
        assert got[0] == level and got[2] == [], "notes are Medium only"


def test_4_the_deck_builds_every_diagram_topic_whatever_deck_builds_topics_names():
    on = _build(_with_builds(PARTS, "on"))
    medium = _build(_with_builds(PARTS, "medium", ["opening", "part-one", "nope", "next"]))
    _assert_every_build(medium, on, "next")
    for tid in ("opening", "part-one", "plan", "sizing", "part-two", "thanks"):
        _assert_whole(medium, tid)
    named = _build(_with_builds(PARTS, "medium", ["next", "plan", "sizing"]))
    _assert_every_build(named, on, "next")
    _assert_whole(named, "plan")
    _assert_whole(named, "sizing")


# ---------------------------------------------------------------------------------------------------------------
# 5. On keeps every build; Off strips every data-b and still reads every item
# ---------------------------------------------------------------------------------------------------------------
def test_5_on_keeps_every_build():
    on = _build(_with_builds(SIX, "on"))
    assert _body_level(on) == "on"
    counts = {"plan": 3, "sizing": 3, "options": 3, "next": 3}
    for tid, (attrs, _) in _sections(on).items():
        steps = _builds_of(on, tid)
        assert [b for _, b, _ in steps] == list(range(counts.get(tid, 0))), f"{tid}: every item keeps its own build"


def test_5_off_strips_every_build_and_still_reads_every_item():
    off = _build(_with_builds(SIX, "off"))
    assert _body_level(off) == "off"
    sections = _sections(off)
    assert sections and all(not re.search(r'\sdata-b="', body) for _, body in sections.values())
    for tid, (attrs, body) in sections.items():
        if _attr(attrs, "data-topic-kind") in CONTENT_KINDS:
            _assert_default_say(_attr(attrs, "data-settled-say"), _topic(SIX, tid))
            notes = htmlit_deck._topic_notes(body, tid, attrs, {})
            for words in kinds_tests._say_items(_topic(SIX, tid)):
                assert all(w in notes for w in words), f"{tid}: the notes read every item at Off"


# ---------------------------------------------------------------------------------------------------------------
# 6. Preset parity: builds_choice is the text frozen at dcde4fcf, and T1's goldens hold
# ---------------------------------------------------------------------------------------------------------------
def _frozen_builds_choice():
    text = subprocess.run(["git", "-C", str(REPO), "show", "dcde4fcf:src/vendor/html_it/build_demo_deck.py"],
                          check=True, capture_output=True, text=True).stdout
    lines = text.splitlines(keepends=True)
    start = next(i for i, line in enumerate(lines) if line.startswith("def builds_choice("))
    end = len(lines)
    for i in range(start + 1, len(lines)):
        if lines[i].strip() and not lines[i][0].isspace() and not lines[i - 1].strip():
            end = i
            break
    return "".join(lines[start:end]).rstrip()


def test_6_builds_choice_is_byte_identical_to_dcde4fcf():
    assert inspect.getsource(_kit().builds_choice).rstrip() == _frozen_builds_choice()


@pytest.mark.parametrize("which, folder, name, golden", [
    ("pov", "pov-package", "pov_story.json", contract.POV_DECK_SHA256),
    ("demo", "demo-package", "demo_story.json", contract.DEMO_DECK_SHA256)])
def test_6_the_preset_decks_keep_the_bytes_frozen_at_dcde4fcf(which, folder, name, golden):
    htmlit_deck.clear_build_cache()
    try:
        assert contract._sha(htmlit_deck.render(contract._example(folder, name), "deck.html")) == golden
    finally:
        htmlit_deck.clear_build_cache()


# ---------------------------------------------------------------------------------------------------------------
# 7. Path stability: every typeable element keeps its child-index path at Medium, On and Off
# ---------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("name", ["SIX", "EXAMPLE"])
def test_7_every_typeable_path_is_the_same_at_medium_on_and_off(name):
    story = {"SIX": SIX, "EXAMPLE": EXAMPLE}[name]
    decks = {level: _build(_with_builds(story, level, (story.get("deck") or {}).get("builds", {}).get("topics")))
             for level in LEVELS}
    for level, deck in decks.items():
        assert _body_level(deck) == level
    by_level = {level: _sections(deck) for level, deck in decks.items()}
    assert len({tuple(s) for s in by_level.values()}) == 1, "the same sections in the same order at every level"
    builds = {level: {tid: [b for _, b, _ in _builds_of(decks[level], tid)] for tid in by_level[level]}
              for level in LEVELS}
    assert builds["medium"] != builds["on"] != builds["off"] != builds["medium"], (
        "the three levels give three different builds, so the comparison below is not vacuous")
    for tid in by_level["on"]:
        nodes = {level: _section_node("<section{}>{}</section>".format(*by_level[level][tid])) for level in LEVELS}
        shapes = {level: {p: _shape(n) for p, n in _paths(node).items()} for level, node in nodes.items()}
        typed = {level: _typeable(node) for level, node in nodes.items()}
        assert shapes["medium"] == shapes["on"] == shapes["off"], f"{tid}: every element keeps its path"
        assert typed["medium"] == typed["on"] == typed["off"], f"{tid}: every typeable unit keeps its path and text"


# ---------------------------------------------------------------------------------------------------------------
# 8. Pass-list parity (R-dup): the general path runs the preset build's passes in the same order
# ---------------------------------------------------------------------------------------------------------------
PASSES = ("clean_story", "expand_acronyms", "add_whole_say", "expand_spoken", "generate_rail")
BUILDS = ("_builds_merged", "_builds_whole")
EXPECTED_PASSES = ["clean_story", "expand_acronyms", "add_whole_say", "expand_acronyms", "expand_spoken",
                   "expand_acronyms@spoken", "expand_acronyms", "generate_rail"]


def _record(monkeypatch):
    """Wrap the passes and the two builds functions on the kit module; returns the call list. An expand_acronyms
    call made while expand_spoken runs is recorded as expand_acronyms@spoken; a builds call records its section id."""
    mod = _kit()
    calls = []
    depth = [0]
    for name in PASSES + BUILDS:
        original = getattr(mod, name)

        def wrapper(*args, _original=original, _name=name, **kwargs):
            if _name == "expand_acronyms" and depth[0]:
                calls.append(("expand_acronyms@spoken", None))
            elif _name == "_builds_merged":
                calls.append((_name, args[0]))
            elif _name == "_builds_whole":
                calls.append((_name, re.search(r'\sdata-slide-id="([^"]*)"', args[0][:args[0].index(">")]).group(1)))
            else:
                calls.append((_name, None))
            if _name == "expand_spoken":
                depth[0] += 1
            try:
                return _original(*args, **kwargs)
            finally:
                if _name == "expand_spoken":
                    depth[0] -= 1

        monkeypatch.setattr(mod, name, wrapper)
    return calls


def _collapsed(names):
    out = []
    for n in names:
        if not out or out[-1] != n:
            out.append(n)
    return out


def _preset_case():
    story = contract._example("pov-package", "pov_story.json")
    value = (story.get("deck") or {}).get("builds")
    on = _sections(_kit().build(_with_builds(story, "on"), htmlit_deck.PRESENTER_NAME))
    ids = list(on)
    built = {sid for sid, (_, body) in on.items() if re.search(r'\sdata-b="\d+"', body)}
    level, topics, _ = _kit().builds_choice(copy.deepcopy(value), ids, built)
    assert level == "medium"
    return story, ids, built, topics


def _general_case():
    choose = _need("general_builds_choice")
    ids, built, kinds, _ = _on_facts(EXAMPLE)
    level, topics, _ = choose(copy.deepcopy(EXAMPLE["deck"]["builds"]), ids, set(built), dict(kinds),
                              diagrams=_kit().general_diagram_ids(EXAMPLE))
    assert (level, topics) == ("medium", ["options", "first-step"]), (
        "example_story.json's diagram topics (a compare and a close) are its Medium picks")
    return copy.deepcopy(EXAMPLE), ids, built, topics


@pytest.mark.parametrize("which", ["preset-pov", "general-example"])
def test_8_the_general_path_runs_the_preset_passes_in_the_same_order(which, monkeypatch):
    story, ids, built, topics = _preset_case() if which == "preset-pov" else _general_case()
    calls = _record(monkeypatch)
    deck = _kit().build(story, htmlit_deck.PRESENTER_NAME)
    assert _body_level(deck) == "medium"
    names = [n for n, _ in calls]
    passes = [n for n in names if n not in BUILDS]
    assert _collapsed(passes) == EXPECTED_PASSES, f"{which}: the passes, consecutive repeats collapsed"
    rail = max(i for i, n in enumerate(names) if n == "generate_rail")
    builds = [(i, n, sid) for i, (n, sid) in enumerate(calls) if n in BUILDS]
    assert all(i > rail for i, _, _ in builds), f"{which}: every builds call comes after generate_rail"
    if which == "preset-pov":
        assert [sid for _, _, sid in builds] == [t for t in ids if t in built], (
            f"{which}: exactly one builds call per section with builds in the On deck, in deck order")
        for _, n, sid in builds:
            assert n == ("_builds_merged" if sid in topics else "_builds_whole"), (
                f"{which}: {sid} is {'a Medium pick' if sid in topics else 'whole'}, so it goes through the other call")
    else:
        # Decision 10: a general Medium pick keeps every data-b, so it goes through no builds call.
        assert topics and set(topics) <= built
        assert [sid for _, _, sid in builds] == [t for t in ids if t in built and t not in topics], (
            f"{which}: exactly one builds call per built section that is not a Medium pick, in deck order")
        for _, n, sid in builds:
            assert n == "_builds_whole", f"{which}: {sid} is whole, so it goes through _builds_whole"
