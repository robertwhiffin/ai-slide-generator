"""B3: the writer prompt with the visual toggle on (deck-quality plan, Task B3, correction 39).

With ``visuals=True`` the writer is taught what slides are made of: rules for matching a shape to an idea, the kit
parts, and two or three worked example stories that show how a shape is chosen from the content. It is never told
which slides may exist. With the toggle off the prompt is A1's frozen golden, byte for byte.

Interface this file requires of ``src/services/htmlit_general.py`` (names are read inside each test, so a missing
name fails only the tests that need it):

* ``GENERAL_RULES_VISUAL``, ``VISUAL_PARTS_TEXT``, ``GENERAL_REVISE_RULES_VISUAL``: module-level ``str``.
  ``GENERAL_RULES_VISUAL`` keeps the ``__PRESET_IDS__`` and ``__PARTS__`` placeholders.
* ``VISUAL_EXAMPLES``: a tuple of two or three dicts, each with exactly the keys ``"request"`` (str), ``"story"`` (a
  general story in the model-answer shape) and ``"why"`` (``{visual topic id: one short line}``).
* ``visual_examples_text() -> str``: renders every example (its request, its story's JSON and its why lines).
* ``build_general_prompt(payload, errors, visuals=True)``: in this order, joined by blank lines,
  the rules (``GENERAL_RULES_VISUAL`` with both placeholders filled), ``"WRITING RULES:\\n" + writing_rules_text()``,
  ``"PARTS:\\n" + VISUAL_PARTS_TEXT``, ``"SCHEMA:\\n" + <compact prompt_schema(visuals=True)>``,
  ``visual_examples_text()``, the revise parts (``GENERAL_REVISE_RULES_VISUAL``, CURRENT STORY, CHANGES) or the
  outline, REQUEST, WHAT THE ARCHITECT TOLD THE USER, DATA, the retry errors, and last the return-only line.
  CURRENT STORY leaves out the derived ``points`` of every visual topic (R-plain) and never changes the payload.
"""
from __future__ import annotations

import copy
import hashlib
import json
import re

import pytest

from src.services import htmlit_deck
from src.services import htmlit_general as GEN
from src.services import htmlit_quality as Q
from tests.unit.test_htmlit_frozen_markup import DENY_LIST, PROMPT_GOLDENS
from tests.unit.test_htmlit_frozen_markup import _story as frozen_story
from tests.unit.test_htmlit_general import PAYLOAD
from tests.unit.test_htmlit_general_prompt import (BANNED, RETURN_ONLY, SUPERLATIVES_RULE, T12C_BANNED_PHRASES,
                                                   T12C_BANNED_WORDS, _compact, parts_sentence, preset_ids_sentence)

TEMPLATE = (__import__("pathlib").Path(__file__).parent / "fixtures" / "htmlit_general"
            / "template-present-deck.html")
PROMPT_DUMP = "/tmp/htmlit-quality-home/b3-prompt.txt"

# Test 1: the rule sentences, verbatim.
RULE_SENTENCES = (
    "A sequence gets order in a row.",
    "A difference is shown side by side, with the rows aligned.",
    "A choice or a what-if becomes states.",
    "One hero per slide, and one emphasised point in it.",
    "Put short words in nodes, and the spoken line in say.",
    "Use only numbers stated in the REQUEST or DATA; never invent one, and never write an illustrative number.",
    "When the content is a true list with no order or structure, plain points are fine. A sequence or a structure "
    "is drawn from parts.",
    "The builder adds the opening map; never write an agenda.",
    "A title, section or end topic carries only its words.",
)
# GEN:54, today's builds sentence, which contradicts R-medium.
BUILDS_SENTENCE = 'list in "topics" at most two topic ids'

# Test 2: no capability menu (case-folded).
MENU_PHRASES = ("slide kind", "slide type", "kinds of slide", "types of slide", "one of these slides",
                "you may build", "available slides", "choose a layout from")
MENU_SENTENCE = "Each topic is one slide kind"
SEVEN_KINDS = "title, section, points, compare, figures, close or end"
PARTS_SENTENCE = "These are what a slide is made of. Combine and nest them freely."

# Test 8: words that never reach the visual prompt (case-folded), beside the deny list and T12c's lists.
VISUAL_BANNED = ("Databricks", "Unity Catalog", "Spark", "GYA", "good to know", "worth confirming")

# Test 4: the template's own product words; a rebuild "with neutral words" carries none of them (case-folded).
TEMPLATE_PRODUCT_WORDS = ("pipeline", "triggered", "continuous", "governed", "freshness")
# Keys whose strings are ids or references, not words: their digits are not numbers the reader sees.
_ID_KEYS = frozenset({"id", "goto", "key", "default", "url"})
_DIGITS = re.compile(r"\d+")

# The toggle-off revise rules, word for word (A1's prompt golden pins them; correction 39 keeps them).
TOGGLE_OFF_REVISE_RULES = (
    "Revise the story below to do what the REQUEST asks.\n"
    "Keep everything the request does not touch exactly as it is.\n"
    "Keep every topic `id` exactly as it is; a new topic gets a new id.\n"
    "When CHANGES names target positions, they count topics in deck order from 0.\n"
    'Keep "deck.lines" and "deck.builds" exactly as they are unless the REQUEST asks to change them.\n'
    "Return ONLY the full revised JSON object."
)


@pytest.fixture(autouse=True)
def _fresh_cache():
    htmlit_deck.clear_build_cache()
    yield
    htmlit_deck.clear_build_cache()


# ---------------------------------------------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------------------------------------------
def _finding_sentences():
    """A12's three finding sentences, filled with sample values."""
    return [t.format(id="borrow-path", value="7") for t in Q.FINDING_TEMPLATES.values()]


def _visual_prompt(payload=None, errors=None):
    return GEN.build_general_prompt(dict(PAYLOAD) if payload is None else payload, errors, visuals=True)


def _schema_section():
    return "SCHEMA:\n" + _compact(GEN.prompt_schema(visuals=True))


def _without_schema(p):
    section = _schema_section()
    assert p.count(section) == 1, "the visual prompt carries the compact visual schema once"
    return p.replace(section, "")


def _without_writing_rules(p):
    rules = GEN.writing_rules_text()
    assert p.count(rules) == 1, "the writing rules are carried unchanged, once"
    return p.replace(rules, "")


def _small_visual_story():
    """A story with one visual topic (row of three nodes) and one plain points topic, normalized so the visual
    topic carries its derived points (R-plain)."""
    story = {"mode": "general", "title": "Plan the garden day", "topics": [
        {"kind": "title", "id": "opening", "title": "Plan the garden day"},
        {"id": "the-day", "title": "How the day runs", "say": "We dig, then plant, then water.",
         "visual": {"hero": {"part": "row", "parts": [
             {"part": "node", "value": "Dig the beds"},
             {"part": "node", "value": "Plant the seeds", "emphasis": True},
             {"part": "node", "value": "Water the rows"}]}}},
        {"kind": "points", "id": "bring", "title": "What to bring", "points": ["Gloves", "A hat", "Water"]},
        {"kind": "close", "id": "next", "title": "Pick a date", "points": ["Choose a date", "Name a lead"]},
        {"kind": "end", "id": "thanks"}]}
    return GEN.normalize_general(story)


def _revise_payload(current, changes=None):
    return dict(PAYLOAD, current_story=current, changes=changes)


def _section_json(p, header):
    """The JSON of a ``<header>:\\n...`` section, up to the next blank-line section."""
    start = p.index(header + ":\n") + len(header) + 2
    stop = min(i for i in (p.find("\n\n" + h, start) for h in ("CHANGES:\n", "REQUEST:\n")) if i != -1)
    return json.loads(p[start:stop])


def _examples():
    ex = GEN.VISUAL_EXAMPLES
    assert isinstance(ex, tuple) and 2 <= len(ex) <= 3, "two or three worked examples, as a tuple"
    for e in ex:
        assert isinstance(e, dict) and set(e) == {"request", "story", "why"}
        assert isinstance(e["request"], str) and e["request"].strip()
        assert isinstance(e["story"], dict) and isinstance(e["why"], dict)
    return ex


def _content(story):
    """``(position, topic)`` for each content topic of the normalized story, position counted among content topics."""
    kinds = htmlit_deck.kit()["deck"].GENERAL_CONTENT_KINDS
    return list(enumerate(t for t in story["topics"] if isinstance(t, dict) and t.get("kind") in kinds))


def _strings(value, key=""):
    """Every string in *value* (keys of _ID_KEYS skipped), as (key, string)."""
    if key in _ID_KEYS:
        return
    if isinstance(value, str):
        yield key, value
    elif isinstance(value, dict):
        for k, v in value.items():
            yield from _strings(v, k)
    elif isinstance(value, list):
        for v in value:
            yield from _strings(v, key)


def _has_key(value, name):
    if isinstance(value, dict):
        return name in value or any(_has_key(v, name) for v in value.values())
    if isinstance(value, list):
        return any(_has_key(v, name) for v in value)
    return False


def _story_json_forms(story):
    return (_compact(story, True), _compact(story, False), json.dumps(story, indent=1),
            json.dumps(story, indent=1, ensure_ascii=False))


# ---------------------------------------------------------------------------------------------------------------
# 1. The rules: the nine sentences, both placeholders filled, and no builds instruction
# ---------------------------------------------------------------------------------------------------------------
def test_1_the_visual_rules_hold_every_rule_sentence():
    rules = GEN.GENERAL_RULES_VISUAL
    assert isinstance(rules, str)
    assert [s for s in RULE_SENTENCES if s not in rules] == [], "rule sentences missing from GENERAL_RULES_VISUAL"
    p = _visual_prompt()
    assert [s for s in RULE_SENTENCES if s not in p] == [], "rule sentences missing from the visual prompt"
    assert "REQ-TEXT" in p and "DATA-TEXT" in p and "ARCH" in p


def test_1_both_placeholders_are_kept_in_the_rules_and_filled_in_the_prompt(monkeypatch):
    assert "__PRESET_IDS__" in GEN.GENERAL_RULES_VISUAL and "__PARTS__" in GEN.GENERAL_RULES_VISUAL
    p = _visual_prompt()
    assert "__PRESET_IDS__" not in p and "__PARTS__" not in p
    assert p.count(preset_ids_sentence()) == 1, "the visual prompt holds the 'Never use one of these ids' sentence"
    assert p.count(parts_sentence(GEN.PART_MAX_CONTENT)) == 1, "the visual prompt holds the parts rule"
    monkeypatch.setattr(GEN, "PART_MAX_CONTENT", 7)
    assert parts_sentence(7) in _visual_prompt(), "the parts rule is formatted from PART_MAX_CONTENT at call time"


@pytest.mark.parametrize("which", ["first build", "retry"])
def test_1_no_instruction_fills_deck_builds_topics(which):
    p = _visual_prompt(errors=_finding_sentences() if which == "retry" else None)
    assert BUILDS_SENTENCE not in p, "GEN:54's builds sentence contradicts R-medium"
    # The writing rules (unchanged) talk about builds in the presenter's sense; the schema lists the field. Neither
    # tells the writer to fill deck.builds.topics. Everything else must not mention deck builds at all.
    rest = _without_writing_rules(_without_schema(p))
    assert "deck.builds" not in rest and '"builds"' not in rest
    assert not re.search(r"\bbuilds\b", rest, flags=re.IGNORECASE), "no other instruction about deck builds"


# ---------------------------------------------------------------------------------------------------------------
# 2. No capability menu, on the first build and on every retry with an A12 finding
# ---------------------------------------------------------------------------------------------------------------
def _menu_prompts():
    out = {"first build": _visual_prompt()}
    for i, finding in enumerate(_finding_sentences()):
        out[f"retry with finding {i}"] = _visual_prompt(errors=[finding])
    return out


@pytest.mark.parametrize("which", ["first build", "retry with finding 0", "retry with finding 1",
                                   "retry with finding 2"])
def test_2_the_visual_prompt_carries_no_menu(which):
    p = _menu_prompts()[which]
    assert MENU_SENTENCE not in p
    rest = _without_schema(p)  # the kind enum inside the schema is the compatibility carve-out
    folded = rest.casefold()
    assert [m for m in MENU_PHRASES if m in folded] == []
    assert SEVEN_KINDS not in rest, "no sentence lists the seven kinds as the things a topic may be"
    kind_lines = [line for line in rest.split("\n") if re.match(rf"^- ({'|'.join(GEN.KINDS)}):", line)]
    assert kind_lines == [], "no per-kind field list (today's '- compare: ...' lines) reaches the visual prompt"


def test_2_the_finding_sentences_reach_the_retry_prompt():
    for finding in _finding_sentences():
        p = _visual_prompt(errors=[finding])
        assert "- " + finding in p, "the retry prompt carries the finding as written"


# ---------------------------------------------------------------------------------------------------------------
# 3. The parts text names every part once and says the parts combine freely
# ---------------------------------------------------------------------------------------------------------------
def test_3_the_parts_text_names_every_part_once():
    text = GEN.VISUAL_PARTS_TEXT
    assert isinstance(text, str)
    counts = {kind: text.count(f'"{kind}"') for kind in GEN.PART_KINDS}
    assert counts == {kind: 1 for kind in GEN.PART_KINDS}, "each part is named, as \"<part>\", exactly once"
    assert PARTS_SENTENCE in text
    assert ("PARTS:\n" + text) in _visual_prompt()


# ---------------------------------------------------------------------------------------------------------------
# 4. The worked examples
# ---------------------------------------------------------------------------------------------------------------
def test_4_each_example_is_a_valid_general_story():
    for n, e in enumerate(_examples()):
        story = GEN.normalize_general(e["story"])
        check = htmlit_deck.check_story(story, links=True)
        assert check.errors == [], f"example {n} does not build: {check.errors}"
        assert GEN.is_general(e["story"]) and e["story"].get("mode") == "general"


def test_4_each_example_draws_most_content_and_the_heroes_differ_by_position():
    heroes = {}
    for n, e in enumerate(_examples()):
        content = _content(GEN.normalize_general(e["story"]))
        assert content, f"example {n} has content topics"
        drawn = [t for _, t in content if "visual" in t]
        assert len(drawn) * 2 > len(content), f"example {n} uses visual on more than half of its content topics"
        assert Q.stats(GEN.normalize_general(e["story"]))["diagram_share"] > 0.5
        for pos, t in content:
            if "visual" in t:
                heroes.setdefault(pos, []).append((n, t["visual"]["hero"]["part"]))
    for pos, used in heroes.items():
        parts = [part for _, part in used]
        assert len(parts) == len(set(parts)), f"two examples share the hero part at content position {pos}: {used}"


def test_4_each_example_has_one_short_why_line_per_visual_topic_in_the_prompt_text_only():
    text = GEN.visual_examples_text()
    for n, e in enumerate(_examples()):
        visual_ids = [t.get("id") for t in e["story"]["topics"] if isinstance(t, dict) and "visual" in t]
        assert all(isinstance(i, str) and i for i in visual_ids), f"example {n}: every visual topic has its own id"
        assert set(e["why"]) == set(visual_ids), f"example {n}: one why line per visual topic, no other"
        story_json = json.dumps(e["story"], ensure_ascii=False)
        assert not _has_key(e["story"], "why"), "the why lines never sit inside the story JSON"
        for tid, line in e["why"].items():
            assert isinstance(line, str) and line.strip() and "\n" not in line and len(line) <= 140, (
                f"example {n} {tid}: a short one-line why")
            assert line not in story_json, "the why line lives in the prompt text, not in the story"
            assert line in text, "the why line is in the examples text"
            topic = next(t for t in e["story"]["topics"] if isinstance(t, dict) and t.get("id") == tid)
            used = {p.get("part") for p in GEN.visual_parts(topic["visual"])}
            assert any(re.search(rf"\b{k}s?\b", line, flags=re.IGNORECASE) for k in used), (
                f"example {n} {tid}: the why line names the part the content picked")


def test_4_an_example_nests_one_part_inside_another():
    """The parts text says the parts combine and nest freely; an example shows it, so no example set teaches "one
    part per slide" (a menu of six shapes by another name)."""
    nested = [t["id"] for e in _examples() for t in e["story"]["topics"] if isinstance(t, dict) and "visual" in t
              and sum(p.get("part") != "node" for p in GEN.visual_parts(t["visual"])) >= 2]
    assert nested, "no example nests a part (other than a node) inside another part"


def test_4_the_examples_rebuild_the_templates_topics_with_neutral_words():
    template = TEMPLATE.read_text(encoding="utf-8")
    for tid in ("intro", "cover", "compare", "simulate", "close"):
        assert f'data-slide-id="{tid}"' in template, f"the template still has its {tid} topic"
    kit = htmlit_deck.kit()["deck"]
    relations, parts = set(), []
    for n, e in enumerate(_examples()):
        story = GEN.normalize_general(e["story"])
        topics = [t for t in story["topics"] if isinstance(t, dict)]
        for t in topics:
            if "visual" in t:
                relations.add(kit.general_relation(t))
                parts += GEN.visual_parts(t["visual"])
        # intro: the builder draws the opening map, so the example writes no agenda.
        assert not any(isinstance(p, dict) and "goto" in p for t in topics if t.get("kind") == "points"
                       for p in t.get("points") or []), f"example {n} writes an agenda"
        # close: the last content topic before the end topic is a close.
        end = next(i for i, t in enumerate(topics) if t.get("kind") == "end")
        content = [t for t in topics[:end] if t.get("kind") in kit.GENERAL_CONTENT_KINDS]
        assert content[-1].get("kind") == "close", f"example {n} ends on a close, as the template does"
        # A title, section or end topic carries only its words.
        assert not any("visual" in t for t in topics if t.get("kind") in ("title", "section", "end"))
        # Every visual topic has its spoken line.
        assert all(isinstance(t.get("say"), str) and t["say"].strip() for t in topics if "visual" in t)
        words = json.dumps(e, ensure_ascii=False).casefold()
        assert [w for w in TEMPLATE_PRODUCT_WORDS if w in words] == [], f"example {n} keeps the template's words"
        assert [d for d in DENY_LIST if d in json.dumps(e, ensure_ascii=False)] == []
    # cover is one connected path (order), compare is a difference with its one change (sides), simulate is a
    # what-if (states with the input that drives it).
    assert {"order", "sides", "states"} <= relations, f"the template's relations are rebuilt; got {relations}"
    assert any(p.get("part") == "sides" and p.get("change") for p in parts), "a sides part names its one change"
    assert any(p.get("part") == "states" and p.get("before") for p in parts), "a states part shows what drives it"


def test_4_no_number_in_an_example_is_missing_from_its_request():
    for n, e in enumerate(_examples()):
        stated = set(_DIGITS.findall(e["request"]))
        texts = [s for _, s in _strings(e["story"])] + list(e["why"].values())
        unsourced = sorted({d for s in texts for d in _DIGITS.findall(s)} - stated)
        assert unsourced == [], f"example {n} writes numbers its request does not state: {unsourced}"


def test_4_each_example_passes_the_quality_check():
    for n, e in enumerate(_examples()):
        story = GEN.normalize_general(e["story"])
        assert Q.findings(story, sources=e["request"], visuals=True) == [], f"example {n} would spend the retry"
        assert Q.advice(story, sources=e["request"], visuals=True) == [], f"example {n} draws advice"


def test_4_the_examples_text_renders_every_example_and_the_prompt_embeds_it():
    text = GEN.visual_examples_text()
    assert isinstance(text, str)
    for n, e in enumerate(_examples()):
        assert e["request"] in text, f"example {n}'s request is in the examples text"
        assert any(f in text for f in _story_json_forms(e["story"])), f"example {n}'s story JSON is in the text"
    p = _visual_prompt()
    assert p.count(text) == 1
    assert _compact(GEN.GENERAL_EXAMPLE, True) not in p and _compact(GEN.GENERAL_EXAMPLE, False) not in p, (
        "the toggle-off example is not carried with the toggle on")


# ---------------------------------------------------------------------------------------------------------------
# 5. Size of the replaced parts, and the whole prompt for the ledger
# ---------------------------------------------------------------------------------------------------------------
def test_5_the_replaced_parts_are_6000_to_8000_characters():
    rules, parts, examples = (len(GEN.GENERAL_RULES_VISUAL), len(GEN.VISUAL_PARTS_TEXT),
                              len(GEN.visual_examples_text()))
    total = rules + parts + examples
    p = _visual_prompt()
    off = GEN.build_general_prompt(dict(PAYLOAD))
    print(f"\nB3 sizes: GENERAL_RULES_VISUAL {rules}, VISUAL_PARTS_TEXT {parts}, visual_examples_text {examples}, "
          f"total {total}; visual prompt {len(p)} chars; toggle-off prompt {len(off)} chars")
    print("----- build_general_prompt(PAYLOAD, visuals=True) -----\n" + p + "\n----- end -----")
    try:
        with open(PROMPT_DUMP, "w", encoding="utf-8") as fh:
            fh.write(p)
    except OSError:
        pass
    assert 6000 <= total <= 8000, f"the replaced parts are {total} characters"


# ---------------------------------------------------------------------------------------------------------------
# 6. Revise: keep every id, story positions, and CURRENT STORY without derived points
# ---------------------------------------------------------------------------------------------------------------
def test_6_the_visual_revise_rules_keep_ids_and_count_story_positions():
    rules = GEN.GENERAL_REVISE_RULES_VISUAL
    assert isinstance(rules, str)
    folded = rules.casefold()
    assert re.search(r"\bkeep every topic `?id`?", folded), "keep every topic id"
    assert re.search(r"\bevery part `?id`?", folded), "and every part id"
    assert "keep everything the request does not touch" in folded
    assert "count topics in story order from 0" in rules, "correction 39: positions are story positions"
    assert "deck order" not in rules


def test_6_the_toggle_off_revise_rules_keep_their_words():
    assert GEN.GENERAL_REVISE_RULES == TOGGLE_OFF_REVISE_RULES


def test_6_the_visual_revise_prompt_carries_the_visual_revise_rules_only():
    current = _small_visual_story()
    p = _visual_prompt(_revise_payload(current, [{"position": 1, "what": "shorter"}]))
    assert p.count(GEN.GENERAL_REVISE_RULES_VISUAL) == 1
    assert GEN.GENERAL_REVISE_RULES not in p
    assert "they count topics in deck order from 0" not in p
    off = GEN.build_general_prompt(_revise_payload(current, [{"position": 1, "what": "shorter"}]))
    assert GEN.GENERAL_REVISE_RULES_VISUAL not in off
    first = _visual_prompt()
    assert GEN.GENERAL_REVISE_RULES_VISUAL not in first and "CURRENT STORY:" not in first


def test_6_current_story_leaves_out_derived_points_and_keeps_the_payload():
    current = _small_visual_story()
    visual = next(t for t in current["topics"] if t.get("id") == "the-day")
    plain = next(t for t in current["topics"] if t.get("id") == "bring")
    assert visual.get("points"), "sanity: normalize_general derived the visual topic's points"
    payload = _revise_payload(current)
    before = copy.deepcopy(payload)
    p = _visual_prompt(payload)
    assert payload == before, "building the prompt never changes the payload"
    shown = _section_json(p, "CURRENT STORY")
    want = copy.deepcopy(current)
    for t in want["topics"]:
        if "visual" in t:
            t.pop("points", None)
    assert shown == want, "CURRENT STORY is the stored story less the derived points of each visual topic"
    shown_visual = next(t for t in shown["topics"] if t.get("id") == "the-day")
    shown_plain = next(t for t in shown["topics"] if t.get("id") == "bring")
    assert "points" not in shown_visual and shown_visual["visual"] == visual["visual"]
    assert shown_plain["points"] == plain["points"] == ["Gloves", "A hat", "Water"]


# ---------------------------------------------------------------------------------------------------------------
# 7. The toggle-off prompt still equals A1's golden
# ---------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("visuals", ["default", False])
def test_7_the_toggle_off_prompt_equals_a1s_golden(visuals):
    kwargs = {} if visuals == "default" else {"visuals": False}
    revise = dict(PAYLOAD, current_story=frozen_story("example_story"))
    got = {"write": hashlib.sha256(GEN.build_general_prompt(dict(PAYLOAD), **kwargs).encode("utf-8")).hexdigest(),
           "revise": hashlib.sha256(GEN.build_general_prompt(revise, **kwargs).encode("utf-8")).hexdigest()}
    assert got == PROMPT_GOLDENS


# ---------------------------------------------------------------------------------------------------------------
# 8. No deny-list word and no vendor or field-sales word in the visual prompt
# ---------------------------------------------------------------------------------------------------------------
def _all_visual_prompts():
    out = {"first build": _visual_prompt(),
           "revise": _visual_prompt(_revise_payload(_small_visual_story(), [{"position": 1, "what": "shorter"}])),
           "outline": _visual_prompt(dict(PAYLOAD, outline=[{"title": "OUTLINE-TEXT"}]))}
    for i, finding in enumerate(_finding_sentences()):
        out[f"retry {i}"] = _visual_prompt(errors=[finding])
    return out


_WHICH = ["first build", "revise", "outline", "retry 0", "retry 1", "retry 2"]


@pytest.mark.parametrize("which", _WHICH)
def test_8_no_deny_list_or_vendor_word(which):
    p = _all_visual_prompts()[which]
    assert [d for d in DENY_LIST if d in p] == []
    assert [b for b in BANNED if b in p] == []
    folded = p.casefold()
    assert [b for b in VISUAL_BANNED if b.casefold() in folded] == []


@pytest.mark.parametrize("which", _WHICH)
def test_8_t12c_phrases_and_words_stay_banned(which):
    p = _all_visual_prompts()[which]
    assert p.count(SUPERLATIVES_RULE) == 1
    folded = p.replace(SUPERLATIVES_RULE, "").casefold()
    assert [b for b in T12C_BANNED_PHRASES if b.casefold() in folded] == []
    assert p.count(preset_ids_sentence()) == 1
    rest = p.replace(preset_ids_sentence(), "")
    hits = {w: re.findall(rf"\b{w}s?\b", rest, flags=re.IGNORECASE) for w in T12C_BANNED_WORDS}
    assert {w: h for w, h in hits.items() if h} == {}


# ---------------------------------------------------------------------------------------------------------------
# 9. Order: every section in place, the examples before the request, return-only last
# ---------------------------------------------------------------------------------------------------------------
def _head():
    rules = (GEN.GENERAL_RULES_VISUAL.replace("__PRESET_IDS__", preset_ids_sentence())
             .replace("__PARTS__", parts_sentence(GEN.PART_MAX_CONTENT)))
    return "\n\n".join([rules, "WRITING RULES:\n" + GEN.writing_rules_text(), "PARTS:\n" + GEN.VISUAL_PARTS_TEXT,
                        _schema_section(), GEN.visual_examples_text()]) + "\n\n"


def _in_order(p, markers):
    at = [p.index(m) for m in markers]
    assert at == sorted(at), "sections out of order: " + ", ".join(repr(m[:30]) for m in markers)


def test_9_a_first_build_with_an_outline_keeps_the_section_order():
    errors = [_finding_sentences()[1]]
    p = _visual_prompt(dict(PAYLOAD, outline=[{"title": "OUTLINE-TEXT"}]), errors)
    assert p.startswith(_head()), "rules, writing rules, parts, schema, then the examples, in that order"
    _in_order(p, [GEN.visual_examples_text(), "OUTLINE (", "REQUEST:\n", "WHAT THE ARCHITECT TOLD THE USER:\n",
                  "DATA:\n", "Your last answer did not build.", RETURN_ONLY])
    assert p.split("\n")[-1] == RETURN_ONLY
    assert p.endswith("\n\n" + RETURN_ONLY) and p.count(RETURN_ONLY) == 1


def test_9_a_revise_keeps_the_section_order():
    errors = [_finding_sentences()[0]]
    p = _visual_prompt(_revise_payload(_small_visual_story(), [{"position": 1, "what": "shorter"}]), errors)
    assert p.startswith(_head())
    _in_order(p, [GEN.visual_examples_text(), GEN.GENERAL_REVISE_RULES_VISUAL, "CURRENT STORY:\n", "CHANGES:\n",
                  "REQUEST:\n", "WHAT THE ARCHITECT TOLD THE USER:\n", "DATA:\n", "Your last answer did not build.",
                  RETURN_ONLY])
    assert p.index(GEN.visual_examples_text()) < p.index("REQUEST:\n")
    assert p.split("\n")[-1] == RETURN_ONLY and p.count(RETURN_ONLY) == 1


def test_9_a_plain_first_build_ends_on_return_only():
    p = _visual_prompt()
    assert p.startswith(_head())
    assert p.index(GEN.visual_examples_text()) < p.index("REQUEST:\n")
    assert "OUTLINE (" not in p and "Your last answer did not build." not in p
    assert p.split("\n")[-1] == RETURN_ONLY and p.endswith("\n\n" + RETURN_ONLY)
