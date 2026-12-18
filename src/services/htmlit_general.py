"""General html-it story: slide kinds, a validator and a writer prompt.

This is the neutral, non-Databricks path. It holds no product names, verticals
or layers. The writer prompt states the story format, the general writing rules
(six blocks of the kit's WRITING_RULES.md, edited into story terms), the deck
structure rules and one worked example. The preset writer prompt in
``htmlit_deck`` is not touched.
"""
import copy
import json
import re
from typing import List, Optional

MAX_TOPICS = 40

# kind id -> required fields (besides "kind").
KINDS = {
    "title": ("title",),
    "section": ("title",),
    "points": ("title", "points"),
    "compare": ("title", "left", "right"),
    "figures": ("title", "figures"),
    "close": ("title", "points"),
    "end": (),
}

NEUTRAL_TITLE = {"title": "Your title here", "subtitle": "A short line about this deck"}
NEUTRAL_END = {"title": "Thank you", "subtitle": "Questions and next steps"}

GENERAL_RULES = """\
You write ONE story file as JSON for a presenter. A separate builder turns it
into the deck. You write only the story: never HTML, never styles.

Write one topic per slide you need. Choose the number of topics that fits the content.
Each topic is one slide kind: title, section, points, compare, figures, close or end.
Return one JSON object: {"mode": "general", "title": "...", "topics": [...], "deck": {...}}.
Give each topic a short unique "id" of lowercase letters, digits and dashes.
__PRESET_IDS__
- title: "title", and an optional "subtitle".
- section: "title".
- points: "title", "points" (each item a short string, or {"text", "sub", "goto", "detail"} with "text" required).
- compare: "title", "left" and "right", each with "label" and "points", and an optional "title" and "detail"; an optional "change" names the one change between them.
- figures: "title", "figures" (a list of {"label", "value"}, with an optional "note" and "detail"; "value" is a string).
- close: "title", "points" (one to three short strings).
- end: no fields beyond "kind".
Any topic may also carry "eyebrow", "say", "cue", "notes" and "links" (a list of {"label", "url"}).
An "accent" on a title or content topic is the exact last words of its "title".
The schema below sets the limit on every field.
Keep card headings to about 20 characters and subtitles to about 30; the schema limits are the ceiling, not the target.
Use only names and figures from the REQUEST and DATA. Never invent one.
Write short plain sentences, with no dashes in prose and no hype words.
Name a product or company only when the REQUEST or DATA names it.
Spell out every acronym at first use, then use the short form, and list each domain acronym in "deck.glossary" as {"ACRONYM": "the words it stands for"}.
Put every action for the presenter in "cue", never in "say" or "deck.whole_say".
In "deck.builds", set "level" to "medium" and list in "topics" at most two topic ids, chosen from the story turns among the points, compare, figures and close topics. Never list the agenda.

How the deck is built:
End on a conclusion: the last content topic before "end" is a short "close".
__PARTS__
On a deck past about six topics, put an agenda right after the title: a "points" topic whose title states the takeaway and whose items name each part, each with a "goto" to the topic that opens it.
Supporting detail a presenter may open on request goes in an item's "detail", not on the slide.
Show real differences side by side in one "compare", never as two slides.
Keep a headline on one line, and keep the accent phrase whole.
Every line on a slide reads on the first pass; put caveats and assumptions in "say" or "notes".
A question to the room offers two or three choices the slide already shows.
A link names its source plainly.
A "section" title states the outcome of its part, not a label.
Put extra reference topics in one appendix after "end", opened by a "section" topic with "eyebrow": "Appendix".
"""

# Rules of fe-html-it's deck-structure list that are left out of the prompt on purpose:
# - rule 7 (release stages): it names Databricks release stages, and this path is neutral.
# - rules 9, 20 and 21: they describe renderer behaviour, which the builder owns.
# - rule 10 (brand topics): the brand topics are kept in code, not written by the model.
# - rule 16: it needs an input kind the seven general kinds lack.
# - rule 18: it conflicts with the bundled lint's unexpanded-acronym rule, which would spend the retry.

GENERAL_REVISE_RULES = (
    "Revise the story below to do what the REQUEST asks.\n"
    "Keep everything the request does not touch exactly as it is.\n"
    "Keep every topic `id` exactly as it is; a new topic gets a new id.\n"
    "When CHANGES names target positions, they count topics in deck order from 0.\n"
    'Keep "deck.lines" and "deck.builds" exactly as they are unless the REQUEST asks to change them.\n'
    "Return ONLY the full revised JSON object."
)

_WRITING_HEADINGS = (
    "**Structure: goal and takeaway first.**",
    "**Sentences: easy for a high schooler.**",
    "**Tone toward the client: respect the present, sell the future.**",
    "**Mechanics.**",
    "**Tighten and warm the message.**",
    "**Plain words on a client slide, and scripts you can read aloud.**",
)

# (old, new): each old must occur exactly once. They make the writing rules speak in story terms with no product example.
_GENERAL_EDITS = (
    ('e.g. "Unity Catalog (UC)"', 'e.g. "key performance indicator (KPI)"'),
    ("For example, a source deck's Structured Query Language (SQL) may filter on a SELECT alias in a WHERE clause, "
     "which fails in Spark SQL; rewrite it as a common table expression. ", ""),
    # T12c (rulings M3 and M5): the audience-neutral cut. Each old verified once in the vendored WRITING_RULES.md.
    # The give-and-get pair replaces T10a's callout pair, whose old lay inside it.
    ("**Tone toward the client: respect the present, sell the future.**",
     "**Tone: respect what exists.**"),
    # Final review F3 (ruling M5): the change-proposal frame goes too, so a deck is not pushed toward selling a move.
    ("- Frame value as the gain from moving to the future state, not as fixing a broken present. Lead with what the "
     "new approach makes easier or newly possible, not with what the old one lacks.\n", ""),
    ("- When you must name a limitation, first state what the current state covers, then frame the change as an "
     "improvement or extension, never as a rescue.\n", ""),
    ("the client's current system", "the audience's current way of working"),
    (" The client and the new platform are partners, not a before-and-after.", ""),
    ("a client's product term", "an organization's product term"),
    ("- **Ask what you do not know; map what you do (the give-and-get rhythm).** Vary client-facing material "
     "between giving and getting, so it captures discovery and qualification while still delivering value. Two "
     "callout components carry this, and html-it styles both (`.callout.good-to-know` and "
     "`.callout.worth-confirming`):\n"
     '  - **"Good to know"** gives value without asking. State something we already know as a helpful mapping, '
     "for example how a system the client already runs maps to the new approach. If we already know the answer, "
     "it belongs here, not in a question.\n"
     '  - **"Worth confirming"** gets discovery while still giving. Ask one genuine, open question about a '
     "decision that is still open for this customer, framed so the question itself teaches something. Then "
     "invite their answer.\n"
     "  - Alternate the two so the rhythm is give, then get, then give. Never phrase a settled fact as a question "
     '("good to know"), and never phrase an unsettled guess as a fact.',
     "- **Ask what you do not know; state what you know.** Never phrase a settled fact as a question, and never "
     "phrase an unsettled guess as a fact."),
    ("Never hand the client their own numbers", "Never hand the audience their own numbers"),
    ("Before a client-facing doc states a fact about the client's own system",
     "Before a deck states a fact about the audience's own system"),
    ("or the client's own words", "or the audience's own words"),
    ("**Plain words on a client slide, and scripts you can read aloud.**",
     "**Plain words on a slide, and scripts you can read aloud.**"),
    ("Never quote or name the client's executive on screen.",
     "Never quote or name a senior person from the audience on screen."),
    ('Keep "click", "toggle", "tap", and "on the slide" out of `data-say`, `data-settled-say`, and '
     "`data-whole-say`. Put the action in `data-cue` (per build) or `data-settled-cue` (for the settled view), "
     "which only the presenter sees.",
     'Keep "click", "toggle", "tap", and "on the slide" out of `say` and `deck.whole_say`. Put the action in the '
     "topic's `cue`, which only the presenter sees."),
    ("write `data-whole-say`", "write `deck.whole_say`"),
)

# Left out of the writing rules on purpose: "Selling to executives" (a Databricks sales framework), "External
# documentation hyperlinks" (the renderer writes every link with target and rel) and "Databricks product accuracy".


def writing_rules_text(text: Optional[str] = None) -> str:
    """The general writing rules: six blocks of the kit's WRITING_RULES.md, edited into story terms.

    ``text`` is a raw copy of the file (a test seam); by default the kit's own copy is read.
    """
    if text is None:
        from src.services import htmlit_deck  # lazy: htmlit_deck imports this module
        text = (htmlit_deck.KIT / "WRITING_RULES.md").read_text(encoding="utf-8")
    lines = text.split("\n")
    blocks = []
    for heading in _WRITING_HEADINGS:
        start = next((i for i, line in enumerate(lines) if line.startswith(heading)), None)
        if start is None:
            raise ValueError(f"WRITING_RULES.md has no block starting {heading.strip('*')!r}")
        stop = start
        while stop < len(lines) and lines[stop].strip():
            stop += 1
        blocks.append((start, "\n".join(lines[start:stop])))
    out = "\n\n".join(b for _, b in sorted(blocks))
    for old, new in _GENERAL_EDITS:
        if out.count(old) != 1:
            raise ValueError(f"WRITING_RULES.md edit anchor must occur exactly once, found {out.count(old)}: {old[:60]!r}")
        out = out.replace(old, new)
    return out


EXAMPLE_LABEL = "EXAMPLE of the format, not of the content. Copy its shape, never its words or facts:"

GENERAL_EXAMPLE = {'mode': 'general',
 'title': "Today's session, from goal to first step",
 'topics': [{'kind': 'title',
             'id': 'opening',
             'eyebrow': 'Team name · session name',
             'title': "Today's session, from goal to first step",
             'accent': 'from goal to first step',
             'subtitle': 'Presenter name, and the date',
             'say': 'Welcome, everyone. Thank you for the time today.',
             'notes': 'Welcome the room and thank them for the time. Say who is presenting, then move to the '
                      'plan.'},
            {'kind': 'points',
             'id': 'agenda',
             'eyebrow': "Today's path",
             'title': 'Our plan for the time today',
             'accent': 'the time today',
             'points': [{'text': 'The options', 'sub': 'Side by side', 'goto': 'options'},
                        {'text': 'What it takes', 'sub': 'The inputs, kept illustrative', 'goto': 'inputs'},
                        {'text': 'First step', 'sub': 'Owner and date', 'goto': 'first-step'}],
             'say': 'That is the plan for today. Which part would you like to spend the most time on? We can '
                    'go straight to it.',
             'notes': 'Name the three parts in one breath. Offer to go straight to the part the room cares '
                      'about.'},
            {'kind': 'section',
             'id': 'how-it-works',
             'title': 'How it works',
             'say': 'Now let us look at how it works.',
             'notes': 'A short pause between parts. Name what comes next in one sentence.'},
            {'kind': 'compare',
             'id': 'options',
             'eyebrow': 'Decision · comparison',
             'title': 'Change the answer, not the layout',
             'accent': 'not the layout',
             'left': {'label': 'Option A',
                      'title': 'Weekly meeting',
                      'points': ['One meeting a week keeps everyone on the same page.']},
             'change': 'The difference',
             'right': {'label': 'Option B',
                       'title': 'Weekly written update',
                       'points': ['A short note each week lets people read it when it suits them.'],
                       'detail': 'Option B trades a live talk for flexible timing, so questions move to a '
                                 'shared thread.'},
             'say': 'Side by side, the difference is easy to see. Which of these fits your team better?',
             'notes': 'Give each option a fair hearing. Name the one difference, then ask the room which '
                      'fits.'},
            {'kind': 'figures',
             'id': 'inputs',
             'eyebrow': 'Decision · what it takes',
             'title': 'What the first step takes',
             'figures': [{'label': 'People', 'value': '3', 'note': 'Illustrative, a small working group'},
                         {'label': 'Weekly time', 'value': '4 hours', 'note': 'Illustrative, per person'},
                         {'label': 'First review',
                          'value': '2 weeks',
                          'note': 'Illustrative, from the start date'}],
             'say': 'These figures are illustrative. A small group, a few hours a week, and a first review '
                    'after two weeks.',
             'cue': 'Pause on the last figure and ask what would change these numbers.',
             'notes': 'Keep the figures illustrative. Do not present them as a measured estimate.'},
            {'kind': 'close',
             'id': 'first-step',
             'eyebrow': 'Close · next step',
             'title': 'Finish on the decision',
             'accent': 'decision',
             'points': ['The decision: choose the first step',
                        'The owner: who carries it forward',
                        'A date to begin'],
             'say': 'So we agree the decision, the owner, and a date for the first step. Does that work for '
                    'everyone?',
             'notes': 'Recap what was agreed. Name the owner and timing. Finish early.'},
            {'kind': 'end',
             'id': 'thanks',
             'say': 'Thank you, everyone.',
             'notes': 'Thank everyone for the time. Leave this on screen while questions finish.'}],
 'deck': {'builds': {'level': 'medium', 'topics': ['options']}}}



PART_MAX_CONTENT = 13
CONTENT_KINDS = ("points", "compare", "figures", "close")
_WARN_FROM = 10  # a deck of this many topics (up to its end topic) or fewer gets no structure advice

NO_RUNBOOK_PAGE = (
    '<!doctype html><html lang="en"><head><meta charset="utf-8"><title>No talk track page</title>'
    "<style>body{font-family:system-ui,sans-serif;max-width:36rem;margin:15vh auto;padding:0 1.5rem;"
    "color:#1B3139;background:#F9F7F4}</style></head><body><p>"
    "This deck has no talk track page. Its script is in the presenter view and the speaker notes."
    "</p></body></html>"
)


def _str(max_len=None, min_len=None) -> dict:
    s = {"type": "string"}
    if max_len is not None:
        s["maxLength"] = max_len
    if min_len is not None:
        s["minLength"] = min_len
    return s


def _kind_rule(kind, required, **properties) -> dict:
    then = {"required": list(required)}
    if properties:
        then["properties"] = properties
    return {"if": {"properties": {"kind": {"const": kind}}, "required": ["kind"]}, "then": then}


def _list(item, lo, hi) -> dict:
    return {"type": "array", "minItems": lo, "maxItems": hi, "items": item}


def _side() -> dict:
    return {"type": "object", "required": ["label", "points"], "properties": {
        "label": _str(40, 1), "title": _str(60), "detail": _str(400),
        "points": _list(_str(90, 1), 1, 4)}}


_POINT_ITEM = {"oneOf": [_str(120, 1), {
    "type": "object", "required": ["text"], "properties": {
        "text": _str(120, 1), "sub": _str(60), "goto": _str(), "detail": _str(400)}}]}

_FIGURE = {"type": "object", "required": ["label", "value"], "properties": {
    "label": _str(40, 1), "value": _str(16, 1), "note": _str(60), "detail": _str(400)}}

_LINK = {"type": "object", "required": ["label", "url"], "properties": {"label": _str(60, 1), "url": _str(None, 1)}}

_OBJECT = {"type": "object"}

# The parts a visual tree is made of (what slides are made of). A new part is appended here and given a rule below.
PART_KINDS = ("node", "row", "group", "stack", "grid", "sides", "states")

_ID_PATTERN = "^[a-z0-9][a-z0-9-]{0,39}$"
_PART_ID = re.compile(r"[a-z0-9][a-z0-9-]{0,39}")
MAX_VISUAL_DEPTH = 4
MAX_VISUAL_PARTS = 30
MAX_DERIVED_POINTS = 6
MAX_POINT_CHARS = 120

_ID = {"type": "string", "pattern": _ID_PATTERN}
_PART_REF = {"$ref": "#/$defs/part"}


def _part_rule(part, required=(), **properties) -> dict:
    then = {}
    if required:
        then["required"] = list(required)
    if properties:
        then["properties"] = properties
    return {"if": {"properties": {"part": {"const": part}}, "required": ["part"]}, "then": then}


def _visual_side() -> dict:
    return {"type": "object", "required": ["label", "points"], "properties": {
        "label": _str(40, 1), "title": _str(60), "detail": _str(400), "points": _list(_str(120, 1), 1, 4)}}


VISUAL_SCHEMA = {"$defs": {
    "visual": {
        "type": "object",
        "required": ["hero"],
        "properties": {
            "hero": _PART_REF,
            "chips": _list(_str(40, 1), 0, 5),
            "callout": {"type": "object", "required": ["kind", "text"], "properties": {
                "kind": {"enum": ["note", "ask"]}, "label": _str(30), "text": _str(160, 1)}},
        },
    },
    "part": {
        "type": "object",
        "required": ["part"],
        "properties": {
            "part": {"enum": list(PART_KINDS)},
            "id": _ID,
            "step": {"type": "integer", "minimum": 0, "maximum": 20},
            "emphasis": {"type": "boolean"},
            "label": _str(40),
            "span": {"type": "integer", "minimum": 1, "maximum": 6},
        },
        "allOf": [
            _part_rule("node", ["value"], value=_str(90, 1), sub=_str(140), tags=_list(_str(30, 1), 0, 4),
                       tone={"enum": ["plain", "start", "quiet"]}, detail=_str(400), goto=_str(1000, 1),
                       source={"type": "object", "required": ["label", "url"],
                               "properties": {"label": _str(60, 1), "url": _str(None, 1)}}),
            _part_rule("row", ["parts"], parts=_list(_PART_REF, 2, 6), flow={"type": "boolean"}),
            _part_rule("group", ["parts"], parts=_list(_PART_REF, 1, 8),
                       columns={"type": "integer", "minimum": 1, "maximum": 6},
                       gap={"enum": ["tight", "normal", "loose"]}, tone={"enum": ["plain", "sand", "mint"]}),
            _part_rule("stack", ["parts"], parts=_list(_PART_REF, 2, 7)),
            _part_rule("grid", ["axis", "lanes"], axis=_list(_str(30, 1), 2, 6),
                       lanes=_list({"type": "object", "required": ["parts"], "properties": {
                           "id": _ID, "label": _str(40), "parts": _list(_PART_REF, 1, 6)}}, 1, 5)),
            _part_rule("sides", ["left", "right"], left=_visual_side(), right=_visual_side(), change=_str(60)),
            _part_rule("states", ["label", "options", "default"], label=_str(30, 1),
                       options=_list({"type": "object", "required": ["key", "label", "value"], "properties": {
                           "key": _ID, "label": _str(30, 1), "value": _str(90, 1), "sub": _str(140)}}, 2, 4),
                       default=_ID, before=_list({"allOf": [_PART_REF, {"properties": {"part": {"const": "node"}}}]},
                                                 0, 3)),
        ],
    },
}}


GENERAL_SCHEMA = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "type": "object",
    "required": ["topics"],
    "properties": {
        "mode": {"const": "general"},
        "title": _str(90),
        "topics": _list({
            "type": "object",
            "required": ["kind"],
            "properties": {
                "kind": {"enum": list(KINDS)},
                "id": _str(),
                "eyebrow": _str(40),
                "title": _str(90),
                "accent": _str(60),
                "subtitle": _str(140),
                "say": _str(),
                "cue": _str(),
                "notes": _str(),
                "change": _str(60),
                "links": _list(_LINK, 0, 3),
            },
            "allOf": [
                _kind_rule("title", ["title"]),
                _kind_rule("section", ["title"]),
                _kind_rule("points", ["title", "points"], points=_list(_POINT_ITEM, 1, 6)),
                _kind_rule("compare", ["title", "left", "right"], left=_side(), right=_side()),
                _kind_rule("figures", ["title", "figures"], figures=_list(_FIGURE, 1, 4)),
                _kind_rule("close", ["title", "points"], points=_list(_str(60, 1), 1, 3)),
            ],
        }, 1, MAX_TOPICS),
        "deck": {
            "type": "object",
            "properties": {
                "builds": {"type": "object", "properties": {
                    "level": {"type": "string"}, "topics": {"type": "array", "items": {"type": "string"}}}},
                "whole_say": {"type": "object", "additionalProperties": {"type": "string"}},
                "lines": _OBJECT, "text": _OBJECT, "layout": _OBJECT, "look": _OBJECT,
                "added": _OBJECT, "deleted": _OBJECT,
                "builds_level": {"type": "string"},
            },
        },
    },
}


# `visual` sits under the topic's properties only (no allOf entry), last; the root `$defs` come last.
GENERAL_SCHEMA["properties"]["topics"]["items"]["properties"]["visual"] = {"$ref": "#/$defs/visual"}
GENERAL_SCHEMA["$defs"] = VISUAL_SCHEMA["$defs"]


def prompt_schema(*, visuals: bool) -> dict:
    """A copy of ``GENERAL_SCHEMA``. With *visuals* false it is today's schema: no topic ``visual`` property and no
    root ``$defs``. Never changes ``GENERAL_SCHEMA``."""
    out = copy.deepcopy(GENERAL_SCHEMA)
    if not visuals:
        del out["properties"]["topics"]["items"]["properties"]["visual"]
        del out["$defs"]
    return out


# ---------------------------------------------------------------------------
# The writer prompt with the visual toggle on (B3). It teaches what slides are made of: rules that match a shape to
# an idea, the parts, and worked examples that show a shape chosen from the content. It never lists slides or
# diagram shapes as the things the writer may build. The toggle-off prompt (GENERAL_RULES, GENERAL_REVISE_RULES,
# GENERAL_EXAMPLE) is unchanged.
# ---------------------------------------------------------------------------
GENERAL_RULES_VISUAL = """\
You write ONE story file as JSON for a presenter. A separate builder turns it
into the deck. You write only the story: never HTML, never styles.

Write one topic per slide you need. Choose the number of topics that fits the content.
Return one JSON object: {"mode": "general", "title": "...", "topics": [...], "deck": {...}}.
Give each topic a short unique "id" of lowercase letters, digits and dashes.
__PRESET_IDS__

How a slide shows its idea:
A content topic draws its idea in a "visual". Its "hero" is one part, and parts hold other parts.
Read what the content is first. Then pick the parts that show its shape.
A sequence gets order in a row.
Layers that rest on each other go in a stack, bottom first.
Work that lines up over time, lane by lane, goes in a grid.
A difference is shown side by side, with the rows aligned.
A choice or a what-if becomes states. Put the boxes that feed it in "before".
A group holds parts that belong together.
When the content is a true list with no order or structure, plain points are fine. A sequence or a structure is drawn from parts.
A topic with a "visual" needs no "kind". A plain list is "kind": "points" with its "points".
One hero per slide, and one emphasised point in it.
Put short words in nodes, and the spoken line in say.
Keep a node's "value" to about 20 characters and its "sub" to about 30. Put at most five parts in a row.
Use only numbers stated in the REQUEST or DATA; never invent one, and never write an illustrative number.
Use only names from the REQUEST and DATA. Never invent one.

How the deck is built:
The first topic is a "title" topic and the last is an "end" topic.
A title, section or end topic carries only its words.
The builder adds the opening map; never write an agenda.
End on a conclusion: the last content topic before "end" is a "close" with one to three short "points".
__PARTS__
A "section" title states the outcome of its part, not a label.
Keep a headline on one line. An "accent" is the exact last words of its "title".
Every line on a slide reads on the first pass; put caveats and assumptions in "say" or "notes".
Put every action for the presenter in "cue", never in "say" or "deck.whole_say".
A question to the room offers two or three choices the slide already shows.
Spell out every acronym at first use, then use the short form, and list each domain acronym in "deck.glossary" as {"ACRONYM": "the words it stands for"}.
A link names its source plainly.
Put extra reference topics in one appendix after "end", opened by a "section" topic with "eyebrow": "Appendix".
"""

# Each part is named once in double quotes; the test pins that every member of PART_KINDS is.
VISUAL_PARTS_TEXT = (
    "These are what a slide is made of. Combine and nest them freely.\n"
    '"node": one box. "value" holds its short words, "sub" a line under them, "tags" small tags. "detail" opens '
    'on request, "goto" jumps to a topic, "source" ({"label", "url"}) names where a fact came from.\n'
    '"row": two to six parts in a line. They read in order, with arrows, unless "flow" is false.\n'
    '"group": one to eight parts that belong together, set in "columns".\n'
    '"stack": two to seven parts as layers, bottom first.\n'
    '"grid": "axis" labels across the top and "lanes" of parts under them. Each lane has a "label", and a '
    "part's \"span\" covers more than one axis label.\n"
    '"sides": a "left" and a "right", each with a "label", an optional "title" and up to four "points" that line '
    'up row by row. "change" names the one difference.\n'
    '"states": a control with a "label" and two to four "options", each with a "key", "label" and "value". '
    '"default" names the key shown first, and "before" holds up to three boxes that feed it.\n'
    'Any part may carry a "label" (its role), "emphasis" (the one point) and "step" (when it appears).\n'
    'Besides its "hero", a "visual" may carry "chips" (up to five short tags under it) and a "callout" '
    '({"kind": "note" or "ask", "label", "text"}).\n'
    f"A visual nests at most {MAX_VISUAL_DEPTH} levels deep and holds at most {MAX_VISUAL_PARTS} parts, with one "
    "states part at most."
)

VISUAL_EXAMPLES_LABEL = ("WORKED EXAMPLES. Each shows how the content picks the parts. Copy the way of choosing, "
                         "never the words or facts.")

# Two or three worked examples: {"request", "story", "why"}. "why" maps each visual topic id to one short line that
# names the property of the content that picked its parts. The why lines live in the prompt text only.
VISUAL_EXAMPLES = (
    {"request": ("For the library staff meeting. Every return goes through the front desk, and staff spend 2 "
                 "hours a day scanning them. We propose a drop box by the door. Emptied once a "
                 "day, books are back on the shelf the next morning. Emptied twice a day, they are back the same "
                 "day. Ask staff to pick one."),
     "story": {"mode": "general", "title": "A drop box for book returns", "topics": [
         {"kind": "title", "id": "opening", "title": "A drop box for book returns", "accent": "book returns",
          "subtitle": "Staff meeting"},
         {"id": "return-path", "title": "How a return moves today",
          "say": "Every return comes to the front desk. Staff scan each book, then shelve it.",
          "visual": {"hero": {"part": "row", "parts": [
              {"part": "node", "value": "Patron returns"},
              {"part": "node", "value": "Staff scan", "sub": "2 hours a day", "emphasis": True},
              {"part": "node", "value": "Back on shelf"}]}}},
         {"id": "desk-or-box", "title": "The desk beside a drop box",
          "say": "Only one thing changes: returns no longer wait for the desk.",
          "visual": {"hero": {"part": "sides", "emphasis": True,
                              "left": {"label": "Today", "title": "Front desk",
                                       "points": ["Every return goes through the desk",
                                                  "Staff scan each book on arrival"]},
                              "change": "Returns skip the desk",
                              "right": {"label": "Proposed", "title": "Drop box",
                                        "points": ["Patrons drop books in a box",
                                                   "Staff scan them when it is emptied"]}}}},
         {"id": "how-often", "title": "How often we empty the box",
          "say": "Emptied once a day, books are back the next morning. Twice a day, the same day. Which suits us?",
          "cue": "Switch the options before you ask.",
          "visual": {"hero": {"part": "states", "emphasis": True, "label": "Emptied", "default": "once",
                              "before": [{"part": "node", "value": "Drop box"}],
                              "options": [{"key": "once", "label": "Once a day", "value": "Next morning"},
                                          {"key": "twice", "label": "Twice a day", "value": "Same day"}]}}},
         {"kind": "close", "id": "agree", "title": "Agree the drop box plan",
          "points": ["Pick once or twice a day", "Name who empties the box", "Choose a start date"]},
         {"kind": "end", "id": "thanks"}]},
     "why": {"return-path": "The steps happen in order, so a row of nodes; the slow step is emphasised.",
             "desk-or-box": "Two ways of doing one job differ in one place, so sides with one change.",
             "how-often": "One choice changes the result, so states, with the box as the node that feeds it."}},
    {"request": ("Plan the first 3 weeks for new starters on the support team. Week 1 is setup: laptop, accounts "
                 "and team tools. Week 2 is shadowing a buddy. Week 3 is taking their own tickets, with the buddy "
                 "on hand for questions. Ask managers to book a buddy for each starter."),
     "story": {"mode": "general", "title": "The first 3 weeks on the support team", "topics": [
         {"kind": "title", "id": "opening", "title": "The first 3 weeks on the support team"},
         {"id": "ready-to-work", "title": "What a starter needs, from the ground up",
          "say": "Laptop and accounts come first, then team tools. Only then can a starter take tickets.",
          "visual": {"hero": {"part": "stack", "parts": [
              {"part": "group", "parts": [{"part": "node", "value": "Laptop"},
                                          {"part": "node", "value": "Accounts"}]},
              {"part": "node", "value": "Team tools"},
              {"part": "node", "value": "Own tickets", "emphasis": True}]}}},
         {"id": "first-weeks", "title": "Starter and buddy, week by week",
          "say": "The starter sets up, shadows, then takes tickets. The buddy stays on hand throughout.",
          "visual": {"hero": {"part": "grid", "axis": ["Week 1", "Week 2", "Week 3"], "lanes": [
              {"label": "Starter", "parts": [{"part": "node", "value": "Set up"},
                                             {"part": "node", "value": "Shadow"},
                                             {"part": "node", "value": "Own tickets", "emphasis": True}]},
              {"label": "Buddy", "parts": [{"part": "node", "value": "Show the tools"},
                                           {"part": "node", "value": "Answer questions", "span": 2}]}]}}},
         {"kind": "close", "id": "book-buddies", "title": "Book a buddy for each starter",
          "points": ["Book a buddy for each starter", "Block week 2 for shadowing"]},
         {"kind": "end", "id": "thanks"}]},
     "why": {"ready-to-work": "Each need rests on the one below it, so a stack, bottom first; two share the base, so a group.",
             "first-weeks": "Two people's work lines up week by week, so a grid with one lane each."}},
)


def visual_examples_text() -> str:
    """The worked examples as the visual prompt embeds them: each request, its story's compact JSON, and one why line
    per visual topic. Reads ``VISUAL_EXAMPLES`` at call time."""
    blocks = [VISUAL_EXAMPLES_LABEL]
    for n, example in enumerate(VISUAL_EXAMPLES, 1):
        why = "\n".join(f"- {tid}: {line}" for tid, line in example["why"].items())
        blocks.append(f"Example {n}. Request: {example['request']}\n"
                      f"Story: {json.dumps(example['story'], separators=(',', ':'))}\n"
                      f"Why these parts:\n{why}")
    return "\n\n".join(blocks)


GENERAL_REVISE_RULES_VISUAL = (
    "Revise the story below to do what the REQUEST asks.\n"
    "Keep everything the request does not touch exactly as it is.\n"
    "Keep every topic `id` and every part `id` exactly as they are; a new topic or part gets a new id.\n"
    "When CHANGES names target positions, they count topics in story order from 0.\n"
    "A topic with a \"visual\" gets its plain points from that visual, so change the visual, never its points.\n"
    'Keep "deck" exactly as it is unless the REQUEST asks to change it.\n'
    "Return ONLY the full revised JSON object."
)


def _without_derived_points(story):
    """A copy of *story* for CURRENT STORY: each visual topic's derived ``points`` (R-plain) left out. A visual topic
    of kind ``points`` (``normalize_general`` gives a kindless one that kind) has its points made from its visual.
    Never changes *story*."""
    out = copy.deepcopy(story)
    topics = out.get("topics") if isinstance(out, dict) else None
    for t in topics if isinstance(topics, list) else []:
        if isinstance(t, dict) and "visual" in t and t.get("kind", "points") == "points":
            t.pop("points", None)
    return out


def is_general(story) -> bool:
    """True for a general story: "mode" is "general", or "topics" is a list and there is no preset "story" object.
    Agrees with the kit's ``is_general`` (ruling 9)."""
    if not isinstance(story, dict):
        return False
    return story.get("mode") == "general" or (isinstance(story.get("topics"), list) and "story" not in story)


def _is_strings(v) -> bool:
    return isinstance(v, list) and bool(v) and all(isinstance(s, str) for s in v)


def _is_point_item(p) -> bool:
    return isinstance(p, str) or (isinstance(p, dict) and isinstance(p.get("text"), str) and bool(p["text"]))


def _check_topic(i: int, topic) -> List[str]:
    where = f"topics[{i}]"
    if not isinstance(topic, dict):
        return [f"{where} must be an object"]
    kind = topic.get("kind")
    if kind not in KINDS:
        return [f"{where} has unknown kind {kind!r}; use one of {', '.join(KINDS)}"]
    errors = []
    for field in KINDS[kind]:
        if field not in topic or topic[field] in (None, "", [], {}):
            errors.append(f"{where} ({kind}) is missing required field {field!r}")
    if errors:
        return errors
    if kind == "points" and not (isinstance(topic["points"], list) and topic["points"]
                                 and all(_is_point_item(p) for p in topic["points"])):
        errors.append(f"{where} (points) field 'points' must be a non-empty list of strings or items with a 'text'")
    if kind == "close" and not _is_strings(topic["points"]):
        errors.append(f"{where} (close) field 'points' must be a non-empty list of strings")
    if kind == "compare":
        for side in ("left", "right"):
            s = topic[side]
            if not isinstance(s, dict) or not s.get("label") or not _is_strings(s.get("points")):
                errors.append(f"{where} (compare) {side!r} needs a 'label' and a non-empty list of string 'points'")
    if kind == "figures":
        figs = topic["figures"]
        if not isinstance(figs, list) or not all(
                isinstance(f, dict) and f.get("label") and f.get("value") not in (None, "") for f in figs):
            errors.append(f"{where} (figures) every figure needs a 'label' and a 'value'")
    return errors


def _is_appendix_divider(t) -> bool:
    eyebrow = t.get("eyebrow")
    return t.get("kind") == "section" and isinstance(eyebrow, str) and eyebrow.strip().casefold() == "appendix"


def _kit_ids(topics):
    from src.services import htmlit_deck
    return htmlit_deck.kit()["deck"].general_topic_ids(topics)


def _structure_errors(topics) -> List[str]:
    """Title first, one end, the appendix part, unique ids (ruling 5, ruling 1). Reads only well-formed topics."""
    errors: List[str] = []
    ok = [(i, t) for i, t in enumerate(topics) if isinstance(t, dict) and t.get("kind") in KINDS]
    for i, t in ok:
        if t["kind"] == "title" and i > 0:
            errors.append(f"topics[{i}] (title) must be the first topic; a deck has one title slide, at the start")
    ends = [i for i, t in ok if t["kind"] == "end"]
    for i in ends[1:]:
        errors.append(f"topics[{i}] (end) is a second end slide; a deck has one, after the last part")
    if ends:
        first_end = ends[0]
        after = [(i, t) for i, t in ok if i > first_end]
        if first_end + 1 < len(topics):
            nxt = topics[first_end + 1]
            if not (isinstance(nxt, dict) and _is_appendix_divider(nxt)):
                errors.append(f"topics[{first_end + 1}] comes after the end slide, so it must open an appendix: "
                              "a section slide with the eyebrow 'Appendix'")
            else:
                for i, t in after:
                    if i > first_end + 1 and t["kind"] in ("title", "section"):
                        errors.append(f"topics[{i}] ({t['kind']}) is inside the appendix; "
                                      "after its divider the appendix holds only content slides")
    seen = {}
    for i, t in ok:
        tid = t.get("id")
        if isinstance(tid, str) and tid:
            if tid in seen:
                errors.append(f"topics[{i}] ({t['kind']}) repeats the id {tid!r} used by topics[{seen[tid]}]; "
                              "give each topic its own id")
            else:
                seen[tid] = i
    return errors


def _goto_targets(topics) -> set:
    """Every id a ``goto`` may name: the ids of the normalized story (R-agenda), including a title or end topic the
    normalizer adds, and a replaced own id that appeared once (the normalizer rewrites that ``goto``)."""
    normalized = normalize_general({"topics": topics})["topics"]
    ids = {t["id"] for t in normalized if isinstance(t, dict)}
    own = [t.get("id") for t in topics if isinstance(t, dict) and isinstance(t.get("id"), str)]
    ids |= {o for o in own if own.count(o) == 1}
    return ids


def _reference_errors(topics) -> List[str]:
    errors: List[str] = []
    targets = None
    for i, t in enumerate(topics):
        if not isinstance(t, dict) or t.get("kind") not in KINDS:
            continue
        kind = t["kind"]
        where = f"topics[{i}] ({kind})"
        if "accent" in t:
            accent, title = t["accent"], t.get("title")
            if kind not in ("title",) + CONTENT_KINDS:
                errors.append(f"{where} cannot have an 'accent'; only the title slide and content slides take one")
            elif not (isinstance(accent, str) and isinstance(title, str) and accent.strip()
                      and title.strip().endswith(accent.strip())):
                errors.append(f"{where} 'accent' must be the last words of its 'title', written the same way")
        if kind == "points" and isinstance(t.get("points"), list):
            for j, p in enumerate(t["points"]):
                if not isinstance(p, dict):
                    continue
                if "goto" in p and "detail" in p:
                    errors.append(f"{where} item {j + 1} has both 'goto' and 'detail'; an item does one or the other")
                if "goto" in p:
                    if targets is None:
                        targets = _goto_targets(topics)
                    if not (isinstance(p["goto"], str) and p["goto"] in targets):
                        errors.append(f"{where} item {j + 1} has a 'goto' that names no topic id: {p['goto']!r}")
    return errors



# ---------------------------------------------------------------------------
# Visual trees: walking, checking, ids, plain points
# ---------------------------------------------------------------------------
def _lanes(part: dict) -> list:
    lanes = part.get("lanes") if part.get("part") == "grid" else None
    return [lane for lane in lanes if isinstance(lane, dict)] if isinstance(lanes, list) else []


def _children(part: dict) -> list:
    """The direct child parts of *part*, in preorder: a grid's lane parts, a states part's ``before`` nodes, else
    ``parts``. Anything that is not a dict is skipped."""
    kind = part.get("part")
    if kind == "grid":
        kids = [c for lane in _lanes(part) if isinstance(lane.get("parts"), list) for c in lane["parts"]]
    elif kind == "states":
        kids = part.get("before")
    else:
        kids = part.get("parts")
    return [c for c in kids if isinstance(c, dict)] if isinstance(kids, list) else []


def _walk(part: dict, out: list) -> None:
    out.append(part)
    for child in _children(part):
        _walk(child, out)


def visual_parts(visual) -> List[dict]:
    """Every part dict of a visual tree, in preorder (the same dict objects). A ``sides`` part's sides, a grid's lanes
    and a states part's options are not parts."""
    out: List[dict] = []
    hero = visual.get("hero") if isinstance(visual, dict) else None
    if isinstance(hero, dict):
        _walk(hero, out)
    return out


def visual_signature(topic) -> str:
    """JSON of a topic's visual tree with only ``part``, ``id`` and nesting: the same for two trees that differ only in
    strings, different when a part is added, removed, moved or changes its ``part``."""
    def sig(part: dict) -> dict:
        out = {"part": part.get("part"), "id": part.get("id")}
        if part.get("part") == "grid":
            out["lanes"] = [{"id": lane.get("id"), "parts": [sig(c) for c in lane["parts"] if isinstance(c, dict)]
                             if isinstance(lane.get("parts"), list) else []} for lane in _lanes(part)]
        elif part.get("part") == "states":
            out["before"] = [sig(c) for c in _children(part)]
        else:
            out["parts"] = [sig(c) for c in _children(part)]
        return out

    visual = topic.get("visual") if isinstance(topic, dict) else None
    hero = visual.get("hero") if isinstance(visual, dict) else None
    return json.dumps(sig(hero) if isinstance(hero, dict) else None, sort_keys=True, separators=(",", ":"))


def _fill_ids(items: List[dict], prefix, used: set) -> None:
    """Keep each item's own id when it is in id form and unused; give the others ``<prefix>-<n>`` (smallest free n)."""
    own, kept = [], set(used)
    for item in items:
        pid = item.get("id")
        ok = isinstance(pid, str) and _PART_ID.fullmatch(pid) is not None and pid not in kept
        own.append(ok)
        if ok:
            kept.add(pid)
    used |= kept
    for item, ok in zip(items, own):
        if not ok:
            name = prefix(item)
            n = 1
            while f"{name}-{n}" in used:
                n += 1
            item["id"] = f"{name}-{n}"
            used.add(item["id"])


def _fill_part_ids(visual: dict) -> None:
    parts = visual_parts(visual)
    used: set = set()
    _fill_ids(parts, lambda p: p.get("part") if p.get("part") in PART_KINDS else "part", used)
    _fill_ids([lane for p in parts for lane in _lanes(p)], lambda lane: "lane", used)


def _derived_points(topic: dict) -> List[str]:
    """Plain points from a visual tree (R-plain): a node's value (``<label>: <value>`` with a label), each side's
    label, each states option's label, in preorder; the first six, each cut to 120; the title when none read."""
    found: List[str] = []
    for p in visual_parts(topic.get("visual")):
        kind = p.get("part")
        if kind == "node":
            value, label = p.get("value"), p.get("label")
            if isinstance(value, str) and value:
                found.append(f"{label}: {value}" if isinstance(label, str) and label else value)
        elif kind == "sides":
            for side in ("left", "right"):
                label = p[side].get("label") if isinstance(p.get(side), dict) else None
                if isinstance(label, str) and label:
                    found.append(label)
        elif kind == "states" and isinstance(p.get("options"), list):
            found += [o["label"] for o in p["options"]
                      if isinstance(o, dict) and isinstance(o.get("label"), str) and o["label"]]
    points = [f[:MAX_POINT_CHARS] for f in found[:MAX_DERIVED_POINTS]]
    title = topic.get("title")
    return points or ([title] if isinstance(title, str) and title else [])


def _visual_errors(i: int, topic: dict, topics: list, cache: dict) -> List[str]:
    """What the schema cannot state about a topic's ``visual``: depth, part count, one ``states``, unique ids, step
    nesting, a ``default`` that names an option, spans, ``goto``, a ``source`` on a node that is a button, and a part
    id that repeats a sides or states build id."""
    visual = topic.get("visual")
    hero = visual.get("hero") if isinstance(visual, dict) else None
    if not isinstance(hero, dict):
        return []
    where = f"topics[{i}].visual"
    errors: List[str] = []
    parts = visual_parts(visual)
    if len(parts) > MAX_VISUAL_PARTS:
        errors.append(f"{where} has {len(parts)} parts; the most allowed is {MAX_VISUAL_PARTS}")
    states = [p for p in parts if p.get("part") == "states"]
    if len(states) > 1:
        errors.append(f"{where} has {len(states)} 'states' parts; a visual may hold at most one")
    deepest = [0]

    def walk(part: dict, depth: int, stepped: bool) -> None:
        deepest[0] = max(deepest[0], depth)
        has_step = "step" in part
        if has_step and stepped:
            errors.append(f"{where} part {part.get('id') or part.get('part')!r} sets 'step' inside a part that "
                          "already has one; only the outer part takes a step")
        for child in _children(part):
            walk(child, depth + 1, stepped or has_step)

    walk(hero, 1, False)
    if deepest[0] > MAX_VISUAL_DEPTH:
        errors.append(f"{where} is {deepest[0]} levels deep; the depth limit is {MAX_VISUAL_DEPTH} (the hero is level 1)")
    seen: set = set()
    for item in parts + [lane for p in parts for lane in _lanes(p)]:
        pid = item.get("id")
        if isinstance(pid, str) and pid:
            if pid in seen:
                errors.append(f"{where} repeats the id {pid!r}; give each part its own id")
            seen.add(pid)
    # A sides part's cards and a states part's output build under ids made from the part's own id; another part
    # holding one of those ids would repeat a build id.
    for p in parts:
        pid = p.get("id")
        if not isinstance(pid, str) or not pid:
            continue
        made = {"sides": ("left", "change", "right"), "states": ("out",)}.get(p.get("part"), ())
        for build in (f"{pid}-{suffix}" for suffix in made):
            if build in seen:
                errors.append(f"{where} has a part id {build!r} that repeats a build id of {p.get('part')!r} part "
                              f"{pid!r}; give that part another id")
    for p in states:
        keys = [o.get("key") for o in p.get("options", []) if isinstance(o, dict)] if isinstance(
            p.get("options"), list) else []
        named = [k for k in keys if isinstance(k, str)]
        if len(set(named)) < len(named):
            errors.append(f"{where} 'states' repeats an option key; give each option its own key")
        default = p.get("default")
        if isinstance(default, str) and keys and default not in keys:
            errors.append(f"{where} 'states' has a 'default' that names no option key: {default!r}")
    for p in parts:
        if p.get("part") == "grid" and isinstance(p.get("axis"), list):
            for lane in _lanes(p):
                spans = sum(c.get("span", 1) if isinstance(c.get("span", 1), int) else 1
                            for c in lane.get("parts", []) if isinstance(c, dict)) if isinstance(
                                lane.get("parts"), list) else 0
                if spans > len(p["axis"]):
                    errors.append(f"{where} a grid lane's spans add up to {spans}, past its {len(p['axis'])} "
                                  "axis labels")
        if p.get("part") == "node" and "source" in p:
            # A detail or goto makes the node a button, and a button holds no link.
            for key in ("detail", "goto"):
                if key in p:
                    errors.append(f"{where} node {p.get('id') or p.get('value')!r} has both 'source' and '{key}'; "
                                  "a node that opens a detail or jumps holds no link, so give the source to "
                                  "another node")
        if p.get("part") == "node" and "goto" in p:
            if "detail" in p:
                errors.append(f"{where} node {p.get('id') or p.get('value')!r} has both 'goto' and 'detail'; "
                              "a node does one or the other")
            if "targets" not in cache:
                cache["targets"] = _goto_targets(topics)
            if not (isinstance(p["goto"], str) and p["goto"] in cache["targets"]):
                errors.append(f"{where} node {p.get('id') or p.get('value')!r} has a 'goto' that names no topic "
                              f"id: {p['goto']!r}")
    return errors


def check_general_story(story) -> List[str]:
    """Plain error strings; empty when the story is valid."""
    topics = story.get("topics") if isinstance(story, dict) else None
    if not isinstance(topics, list):
        return ["story needs a 'topics' list"]
    if not topics:
        return ["'topics' must not be empty"]
    first = topics[0]
    total = (len(topics) + (0 if isinstance(first, dict) and first.get("kind") == "title" else 1)
             + (0 if any(isinstance(t, dict) and t.get("kind") == "end" for t in topics) else 1))
    if total > MAX_TOPICS:
        return [f"'topics' has {len(topics)} entries, {total} once the title and end slides are added; "
                f"the most allowed is {MAX_TOPICS}"]
    errors: List[str] = []
    for i, topic in enumerate(topics):
        errors += _check_topic(i, topic)
    errors += _structure_errors(topics) + _reference_errors(topics)
    cache: dict = {}
    for i, topic in enumerate(topics):
        if isinstance(topic, dict) and "visual" in topic:
            errors += _visual_errors(i, topic, topics, cache)
    return errors


def _end_position(topics) -> int:
    """Index to insert a missing ``end`` topic: right before a trailing appendix, else the end of the list."""
    for i in range(len(topics) - 1, -1, -1):
        t = topics[i]
        if isinstance(t, dict) and _is_appendix_divider(t):
            if not any(isinstance(u, dict) and u.get("kind") == "section" for u in topics[i + 1:]):
                return i
            break
    return len(topics)


def normalize_general(story) -> dict:
    """A copy of *story* with ``mode``, a title, a first title topic, one end topic and an id on every topic
    (rulings 4 and 5). Never changes its argument; a second call changes nothing."""
    out = copy.deepcopy(story)
    out["mode"] = "general"
    topics = out.get("topics")
    if not isinstance(topics, list):
        return out
    story_title = out.get("title")
    if not (isinstance(story_title, str) and story_title.strip()):
        story_title = next((t["title"] for t in topics if isinstance(t, dict) and t.get("kind") == "title"
                            and isinstance(t.get("title"), str) and t["title"].strip()), NEUTRAL_TITLE["title"])
    out["title"] = story_title
    if not (topics and isinstance(topics[0], dict) and topics[0].get("kind") == "title"):
        topics.insert(0, {"kind": "title", "title": story_title})
    if not any(isinstance(t, dict) and t.get("kind") == "end" for t in topics):
        topics.insert(_end_position(topics), {"kind": "end"})
    for t in topics:  # a visual topic keeps a kind old code reads, with plain points; every part gets an id
        if isinstance(t, dict) and "visual" in t:
            if not t.get("kind"):
                t["kind"] = "points"
            derived = _derived_points(t) if t["kind"] == "points" else None
            if derived:
                t["points"] = derived
            if isinstance(t["visual"], dict):
                _fill_part_ids(t["visual"])
    old_own = [t.get("id") for t in topics if isinstance(t, dict) and isinstance(t.get("id"), str)]
    dicts = [t for t in topics if isinstance(t, dict)]
    renamed = {}
    for t, new in zip(dicts, _kit_ids(dicts)):
        old = t.get("id")
        if isinstance(old, str) and old != new and old_own.count(old) == 1:
            renamed[old] = new
        t["id"] = new
    if renamed:
        for t in dicts:
            if t.get("kind") == "points" and isinstance(t.get("points"), list):
                for p in t["points"]:
                    if isinstance(p, dict) and isinstance(p.get("goto"), str) and p["goto"] in renamed:
                        p["goto"] = renamed[p["goto"]]
            for p in visual_parts(t.get("visual")):  # a node's goto follows a renamed topic too
                if p.get("part") == "node" and isinstance(p.get("goto"), str) and p["goto"] in renamed:
                    p["goto"] = renamed[p["goto"]]
        deck = out.get("deck")
        if isinstance(deck, dict):
            builds = deck.get("builds")
            if isinstance(builds, dict) and isinstance(builds.get("topics"), list):
                builds["topics"] = [renamed.get(x, x) if isinstance(x, str) else x for x in builds["topics"]]
            if isinstance(deck.get("whole_say"), dict):
                deck["whole_say"] = {renamed.get(k, k): v for k, v in deck["whole_say"].items()}
    return out


def general_warnings(story) -> List[str]:
    """Advice on a long deck's parts, as plain sentences. Never errors. Counts the topics up to and including the
    first end topic (the appendix part is left out) and says nothing for a deck of 10 or fewer."""
    topics = story.get("topics") if isinstance(story, dict) else None
    if not isinstance(topics, list):
        return []
    kinds = [t.get("kind") if isinstance(t, dict) else None for t in topics]
    if "end" in kinds:
        kinds = kinds[:kinds.index("end") + 1]
    if len(kinds) <= _WARN_FROM:
        return []
    out: List[str] = []
    sections = kinds.count("section")
    if sections < 2:
        have = "no section divider" if sections == 0 else "only one section divider"
        out.append(f"This deck has {len(kinds)} slides and {have}. "
                   "Group the slides into at least two parts, each opened by a section slide.")
    longest = run = 0
    for k in kinds:
        run = run + 1 if k in CONTENT_KINDS else 0
        longest = max(longest, run)
    if longest > PART_MAX_CONTENT:
        out.append(f"This deck has {longest} content slides in a row with no section slide between them. "
                   f"Split them with a section slide so no part runs past {PART_MAX_CONTENT} slides.")
    content = [k for k in kinds if k in CONTENT_KINDS]
    if content and content[-1] != "close":
        out.append("The last content slide before the end slide is not a close slide. "
                   "Finish with a close slide that states the conclusion or the next step.")
    return out


def build_general_prompt(payload: dict, errors: Optional[List[str]] = None, *, visuals: bool = False) -> str:
    """Writer prompt for a general deck, from the payload ``story_writer.story_payload`` builds. ``visuals`` is the
    workspace toggle. Off, it is A1's frozen prompt. On, it carries ``GENERAL_RULES_VISUAL``, the PARTS, the visual
    schema and the worked examples, and a revise shows CURRENT STORY without the derived points of visual topics."""
    from src.services import htmlit_deck  # lazy: htmlit_deck imports this module
    parts_rule = (f'Past about ten topics, group them into at least two parts, each opened by a "section" topic, '
                  f"with at most {PART_MAX_CONTENT} content topics in a row.")
    preset_ids = "Never use one of these ids: " + ", ".join(htmlit_deck.kit()["deck"].PRESET_IDS) + "."
    rules = ((GENERAL_RULES_VISUAL if visuals else GENERAL_RULES)
             .replace("__PRESET_IDS__", preset_ids).replace("__PARTS__", parts_rule))
    parts = [rules, "WRITING RULES:\n" + writing_rules_text()]
    if visuals:
        parts += ["PARTS:\n" + VISUAL_PARTS_TEXT,
                  "SCHEMA:\n" + json.dumps(prompt_schema(visuals=True), separators=(",", ":")),
                  visual_examples_text()]
    else:
        parts.append("SCHEMA:\n" + json.dumps(prompt_schema(visuals=False), separators=(",", ":")))
        parts.append(EXAMPLE_LABEL + "\n" + json.dumps(GENERAL_EXAMPLE, separators=(",", ":")))
    current = payload.get("current_story")
    if current is not None:
        if visuals:
            parts += [GENERAL_REVISE_RULES_VISUAL,
                      "CURRENT STORY:\n" + json.dumps(_without_derived_points(current), indent=1)]
        else:
            parts += [GENERAL_REVISE_RULES,
                      "CURRENT STORY:\n" + json.dumps(current, indent=1)]
        if payload.get("changes"):
            parts.append("CHANGES:\n" + json.dumps(payload["changes"], indent=1))
    elif payload.get("outline"):
        parts.append("OUTLINE (the architect's plan; follow its order and points):\n"
                     + json.dumps(payload["outline"], indent=1))
    parts += [
        "REQUEST:\n" + (payload.get("request") or ""),
        "WHAT THE ARCHITECT TOLD THE USER:\n" + (payload.get("architect_message") or ""),
        "DATA:\n" + json.dumps(payload.get("data") or {}, indent=1),
    ]
    if errors:
        parts.append("Your last answer did not build. Fix every one of these and return the whole story again:\n"
                     + "\n".join(f"- {e}" for e in errors))
    parts.append("Return ONLY the JSON object. No prose, no code fences.")
    return "\n\n".join(parts)
