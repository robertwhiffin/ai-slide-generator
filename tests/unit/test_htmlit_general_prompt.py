"""T10a: the general writer prompt, grounded in fe-html-it's writing rules (R-prompt).

The sentence lists below are the contract. ``build_general_prompt`` must carry each one verbatim. Names are read
from ``htmlit_general`` inside each test, so a missing name fails only the tests that need it.

Interface this file requires of ``src/services/htmlit_general.py``:

* ``build_general_prompt(payload, errors=None) -> str``: the rules (``GENERAL_RULES`` plus the structure rules) with
  the parts rule formatted from ``PART_MAX_CONTENT`` when the prompt is built (call time, so a changed constant
  shows); ``prompt_schema(visuals=False)``; ``writing_rules_text()``; then ``EXAMPLE_LABEL``,
  a newline and the compact JSON of ``GENERAL_EXAMPLE`` (``separators=(",", ":")``, ASCII-escaped or not), after
  every rule. With ``current_story`` set it carries ``GENERAL_REVISE_RULES``; without, none of the revise rules.
* ``writing_rules_text(text: Optional[str] = None) -> str``: with no argument, reads
  ``htmlit_deck.KIT / "WRITING_RULES.md"``; with ``text``, works on that raw copy instead (the test seam). It keeps
  only the six blocks of ``HEADINGS`` (from the line that starts with the heading to the next blank line), in
  file order, then applies ``_GENERAL_EDITS``. A missing heading raises ``ValueError`` whose message names it; an
  edit whose ``old`` does not occur exactly once raises ``ValueError``.
* ``GENERAL_EXAMPLE``: a Python dict equal to ``tests/unit/fixtures/htmlit_general/example_story.json``.
* ``GENERAL_REVISE_RULES``: a string holding every sentence of ``REVISE_SENTENCES``.
"""
import inspect
import json
import pathlib
import re

import pytest

from src.services import htmlit_deck
from src.services import htmlit_general as g

FIXTURE = pathlib.Path(__file__).parent / "fixtures" / "htmlit_general" / "example_story.json"

# T2's payload (tests/unit/test_htmlit_general.py:103).
PAYLOAD = {"request": "REQ-TEXT", "outline": None, "data": {"k": "DATA-TEXT"},
           "architect_message": "ARCH", "changes": None, "current_story": None}

# T2's three required sentences (tests/unit/test_htmlit_general.py:109-111).
T2_SENTENCES = (
    "Write one topic per slide you need. Choose the number of topics that fits the content.",
    "Each topic is one slide kind: title, section, points, compare, figures, close or end.",
    "Use only names and figures from the REQUEST and DATA. Never invent one.",
)

T2_BANNED = ("VERTICALS", "LAYERS", "PRODUCT DOCS", "DEMO_PACKAGE", "pov_story", "demo_story", "Databricks")
BANNED = ("Databricks", "Unity Catalog", "Spark", "GYA", "Grow Your Accounts", "EXECUTIVE_SELLING_STYLE",
          "html-it styles", "data-say", "Lakeflow", "Builds: ") + T2_BANNED

EXAMPLE_LABEL = "EXAMPLE of the format, not of the content. Copy its shape, never its words or facts:"


def preset_ids_sentence() -> str:
    """Ruling 4's preset ids, in the kit's own order (``PRESET_IDS``)."""
    return "Never use one of these ids: " + ", ".join(htmlit_deck.kit()["deck"].PRESET_IDS) + "."


def parts_sentence(part_max: int) -> str:
    """C-main-1: the parts rule, always formatted from ``PART_MAX_CONTENT``."""
    return (f'Past about ten topics, group them into at least two parts, each opened by a "section" topic, '
            f"with at most {part_max} content topics in a row.")


# Work item 2: the story format and the general rules (besides T2_SENTENCES and the preset-ids sentence).
FORMAT_SENTENCES = (
    'Return one JSON object: {"mode": "general", "title": "...", "topics": [...], "deck": {...}}.',
    'Give each topic a short unique "id" of lowercase letters, digits and dashes.',
    '- title: "title", and an optional "subtitle".',
    '- section: "title".',
    '- points: "title", "points" (each item a short string, or {"text", "sub", "goto", "detail"} with "text" '
    'required).',
    '- compare: "title", "left" and "right", each with "label" and "points", and an optional "title" and '
    '"detail"; an optional "change" names the one change between them.',
    '- figures: "title", "figures" (a list of {"label", "value"}, with an optional "note" and "detail"; '
    '"value" is a string).',
    '- close: "title", "points" (one to three short strings).',
    '- end: no fields beyond "kind".',
    'Any topic may also carry "eyebrow", "say", "cue", "notes" and "links" (a list of {"label", "url"}).',
    'An "accent" on a title or content topic is the exact last words of its "title".',
    "The schema below sets the limit on every field.",
    "Keep card headings to about 20 characters and subtitles to about 30; the schema limits are the ceiling, "
    "not the target.",
    'In "deck.builds", set "level" to "medium" and list in "topics" at most two topic ids, chosen from the story '
    "turns among the points, compare, figures and close topics. Never list the agenda.",
    'Spell out every acronym at first use, then use the short form, and list each domain acronym in '
    '"deck.glossary" as {"ACRONYM": "the words it stands for"}.',
    "Name a product or company only when the REQUEST or DATA names it.",
    # Kept from the old general rules and the preset prompt (htmlit_deck.py, the "Short plain sentences" line):
    # the six writing-rules blocks cover em dashes and superlatives, but not every dash or hype words.
    # T12c (ruling M3): the pay clause is gone from the general prompt.
    "Write short plain sentences, with no dashes in prose and no hype words.",
    'Put every action for the presenter in "cue", never in "say" or "deck.whole_say".',
)

# Work item 3: the deck-structure rules (besides the parts sentence).
STRUCTURE_SENTENCES = (
    'End on a conclusion: the last content topic before "end" is a short "close".',
    'On a deck past about six topics, put an agenda right after the title: a "points" topic whose title states '
    'the takeaway and whose items name each part, each with a "goto" to the topic that opens it.',
    'Supporting detail a presenter may open on request goes in an item\'s "detail", not on the slide.',
    'Show real differences side by side in one "compare", never as two slides.',
    "Keep a headline on one line, and keep the accent phrase whole.",
    'Every line on a slide reads on the first pass; put caveats and assumptions in "say" or "notes".',
    "A question to the room offers two or three choices the slide already shows.",
    "A link names its source plainly.",
    'A "section" title states the outcome of its part, not a label.',
    'Put extra reference topics in one appendix after "end", opened by a "section" topic with "eyebrow": '
    '"Appendix".',
)

# Work item 6.
REVISE_SENTENCES = (
    "Revise the story below to do what the REQUEST asks.",
    "Keep everything the request does not touch exactly as it is.",
    "Keep every topic `id` exactly as it is; a new topic gets a new id.",
    "When CHANGES names target positions, they count topics in deck order from 0.",
    'Keep "deck.lines" and "deck.builds" exactly as they are unless the REQUEST asks to change them.',
    "Return ONLY the full revised JSON object.",
)

# Work item 4: the six blocks, by the start of their first line.
HEADINGS = (
    "**Structure: goal and takeaway first.**",
    "**Sentences: easy for a high schooler.**",
    "**Tone toward the client: respect the present, sell the future.**",
    "**Mechanics.**",
    "**Tighten and warm the message.**",
    "**Plain words on a client slide, and scripts you can read aloud.**",
)

# Work item 4: (old, new), each old verified once in the vendored WRITING_RULES.md (correction 16).
EDITS = (
    ('e.g. "Unity Catalog (UC)"', 'e.g. "key performance indicator (KPI)"'),
    ("For example, a source deck's Structured Query Language (SQL) may filter on a SELECT alias in a WHERE clause, "
     "which fails in Spark SQL; rewrite it as a common table expression. ", ""),
    # T12c (rulings M3 and M5): the audience-neutral cut. Each old verified once in the vendored WRITING_RULES.md.
    # The give-and-get pair replaces T10a's callout pair, whose old lay inside it.
    ("**Tone toward the client: respect the present, sell the future.**",
     "**Tone: respect what exists.**"),
    # Final review F3 (ruling M5): the change-proposal frame goes too.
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


def _raw() -> str:
    return (htmlit_deck.KIT / "WRITING_RULES.md").read_text(encoding="utf-8")


def _blocks(raw: str):
    """The oracle: each heading's block, from its line to the line before the next blank line, edits applied."""
    lines = raw.split("\n")
    out = []
    for h in HEADINGS:
        [start] = [i for i, line in enumerate(lines) if line.startswith(h)]
        end = start
        while end < len(lines) and lines[end].strip():
            end += 1
        block = "\n".join(lines[start:end])
        for old, new in EDITS:
            block = block.replace(old, new)
        out.append(block)
    return out


def _revise_payload():
    return {**PAYLOAD, "current_story": json.loads(FIXTURE.read_text(encoding="utf-8")),
            "changes": [{"position": 3, "what": "shorter"}]}


def _compact(obj, ascii_only=True) -> str:
    return json.dumps(obj, separators=(",", ":"), ensure_ascii=ascii_only)


# 1. Every rule sentence, the writing rules, the schema and the labelled example are in the prompt.

def test_1_the_prompt_carries_every_rule_sentence():
    p = g.build_general_prompt(PAYLOAD)
    missing = [s for s in (*T2_SENTENCES, preset_ids_sentence(), *FORMAT_SENTENCES, *STRUCTURE_SENTENCES)
               if s not in p]
    assert missing == [], "rule sentences missing from the general prompt"
    assert "REQ-TEXT" in p and "DATA-TEXT" in p and "ARCH" in p


def test_1_the_parts_rule_reads_13_and_follows_part_max_content(monkeypatch):
    assert g.PART_MAX_CONTENT == 13
    p = g.build_general_prompt(PAYLOAD)
    assert parts_sentence(13) in p
    assert "with at most 13 content topics in a row" in p
    monkeypatch.setattr(g, "PART_MAX_CONTENT", 7)
    p7 = g.build_general_prompt(PAYLOAD)
    assert parts_sentence(7) in p7, "the parts rule is formatted from PART_MAX_CONTENT when the prompt is built"
    assert "with at most 13 content topics" not in p7


def test_1_the_prompt_carries_the_writing_rules_and_the_compact_schema():
    p = g.build_general_prompt(PAYLOAD)
    rules = g.writing_rules_text()
    assert rules and rules in p
    assert _compact(g.prompt_schema(visuals=False)) in p


def test_1_the_example_is_compact_json_labelled_as_format_after_every_rule():
    p = g.build_general_prompt(PAYLOAD)
    forms = [EXAMPLE_LABEL + "\n" + _compact(g.GENERAL_EXAMPLE, a) for a in (True, False)]
    shown = [f for f in forms if f in p]
    assert shown, "the example is shown as compact JSON right after its label"
    at = p.index(shown[0])
    for s in (*T2_SENTENCES, *FORMAT_SENTENCES, *STRUCTURE_SENTENCES, g.writing_rules_text()):
        assert p.index(s) < at, f"the example comes after the rules: {s[:60]!r}"
    assert p.index(_compact(g.prompt_schema(visuals=False))) < at


# 2. No Databricks, preset or renderer vocabulary in either prompt.

@pytest.mark.parametrize("which", ["first build", "revise"])
def test_2_no_banned_words(which):
    payload = PAYLOAD if which == "first build" else _revise_payload()
    p = g.build_general_prompt(payload)
    assert [b for b in BANNED if b in p] == []


# 3. writing_rules_text: the six blocks, cut at blank lines, with the five edits; it refuses a drifted copy.

def test_3_the_default_reads_the_vendored_copy():
    assert g.writing_rules_text() == g.writing_rules_text(_raw())


def test_3_it_keeps_exactly_the_six_blocks_in_file_order_with_the_edits():
    raw = _raw()
    out = g.writing_rules_text(raw)
    blocks = _blocks(raw)
    at = [out.index(b) for b in blocks]
    assert at == sorted(at), "the blocks keep the file's order"
    allowed = {line for b in blocks for line in b.split("\n")}
    stray = [line for line in out.split("\n") if line.strip() and line not in allowed]
    assert stray == [], "every line comes from one of the six blocks"


def test_3_the_cut_stops_at_the_blank_line():
    out = g.writing_rules_text(_raw())
    for absent in ("Selling to executives", "EXECUTIVE_SELLING_STYLE", "External documentation hyperlinks",
                   'gets `target="_blank" rel="noopener"`', "Databricks product accuracy",
                   "Lakeflow Declarative Pipelines", "Apply these to everything you write", "CANARY-RULE-HTMLIT",
                   "# Writing rules"):
        assert absent not in out


@pytest.mark.parametrize("old,new", EDITS, ids=[f"edit-{i}" for i in range(1, len(EDITS) + 1)])
def test_3_each_edit_is_applied(old, new):
    raw = _raw()
    assert raw.count(old) == 1, "anchor verified in the vendored file"
    out = g.writing_rules_text(raw)
    assert old not in out
    if new:
        assert out.count(new) == 1
    else:
        assert KEPT_BESIDE[old] in out, "only the sentence goes, the rest of the line stays"
        if "Spark" in old:
            assert "Spark" not in out and "common table expression" not in out


# For each edit that drops a sentence: the text on the same line that must stay.
KEPT_BESIDE = {
    EDITS[1][0]: "Generalize competitive numbers",
    " The client and the new platform are partners, not a before-and-after.":
        '- Prefer "integrated with" over "on top of", "extends" over "replaces", "adds" over "fixes".\n',
    # The two whole-line drops (F3): the Tone bullets beside them stay.
    EDITS[3][0]: "- Never write anything dismissive, condescending, or negative about the audience's current way",
    EDITS[4][0]: '- Prefer "integrated with" over "on top of"',
}


def _drift(old: str) -> str:
    """*old* with its first inner space doubled (an inner one, so an old with a leading space still drifts)."""
    at = old.index(" ", 1)
    return old[:at] + " " + old[at:]


@pytest.mark.parametrize("heading", HEADINGS)
def test_3_a_missing_heading_raises_naming_it(heading):
    raw = _raw()
    assert raw.count(heading) == 1
    with pytest.raises(ValueError) as err:
        g.writing_rules_text(raw.replace(heading, ""))
    assert heading.strip("*") in str(err.value)


@pytest.mark.parametrize("old,new", EDITS, ids=[f"edit-{i}" for i in range(1, len(EDITS) + 1)])
def test_3_a_changed_edit_anchor_raises(old, new):
    raw = _raw()
    drifted = raw.replace(old, _drift(old))
    assert drifted.count(old) == 0
    with pytest.raises(ValueError):
        g.writing_rules_text(drifted)


@pytest.mark.parametrize("old,new", EDITS, ids=[f"edit-{i}" for i in range(1, len(EDITS) + 1)])
def test_3_a_doubled_edit_anchor_raises(old, new):
    raw = _raw()
    doubled = raw.replace(old, old + " " + old)
    with pytest.raises(ValueError):
        g.writing_rules_text(doubled)


# 4. The example is the fixture, it passes the full check, and its scripts hold no click.

def test_4_the_example_is_the_fixture_and_a_python_constant():
    assert g.GENERAL_EXAMPLE == json.loads(FIXTURE.read_text(encoding="utf-8"))
    src = inspect.getsource(g)
    assert "example_story" not in src and "fixtures" not in src, "a file outside src/services would not ship"


def test_4_the_example_passes_check_story_with_links():
    check = htmlit_deck.check_story(g.GENERAL_EXAMPLE, links=True)
    assert check.errors == []
    assert check.gaps == []


def test_4_no_click_in_any_script():
    ex = g.GENERAL_EXAMPLE
    says = [t.get("say", "") for t in ex["topics"]] + list((ex.get("deck") or {}).get("whole_say", {}).values())
    assert [s for s in says if "click" in s.lower()] == []


# 5. Size.

def test_5_the_prompt_stays_compact():
    general = len(g.build_general_prompt(PAYLOAD))
    preset = len(htmlit_deck.build_prompt(PAYLOAD))
    print(f"\nbuild_general_prompt(PAYLOAD): {general} chars; htmlit_deck.build_prompt(PAYLOAD): {preset} chars")
    assert general <= 30_000


# 6. The revise rules ride only on a revise.

def test_6_a_revise_prompt_carries_the_revise_rules():
    rules = g.GENERAL_REVISE_RULES
    assert [s for s in REVISE_SENTENCES if s not in rules] == [], "the revise sentences live in GENERAL_REVISE_RULES"
    p = g.build_general_prompt(_revise_payload())
    assert rules in p
    assert "Keep every topic `id`" in p
    assert "CURRENT STORY:" in p and "CHANGES:" in p


def test_6_a_first_build_prompt_carries_no_revise_rule():
    p = g.build_general_prompt(PAYLOAD)
    assert g.GENERAL_REVISE_RULES not in p
    assert [s for s in REVISE_SENTENCES if s in p] == []
    assert "Keep every topic `id`" not in p


# ---------------------------------------------------------------------------
# T12c (rulings M3 and M5, review B2 and I4): an audience-neutral prompt that ends on "Return ONLY".
# ---------------------------------------------------------------------------

RETURN_ONLY = "Return ONLY the JSON object. No prose, no code fences."

# Field-sales and vendor framing that must never reach the general prompt (case-folded).
T12C_BANNED_PHRASES = ("respect the present", "sell the future", "the new platform", "discovery and qualification",
                       "for this customer", "good to know", "worth confirming", ".callout",
                       # Final review F3 (ruling M5): the change-proposal frame, in the rules and in the example.
                       "future state", "the new approach", "newly possible", "matters most", "show the gain")
# The Mechanics rule that names "matters most" as a superlative to avoid: a ban, not a use, so it is taken out once
# before the phrase scan.
SUPERLATIVES_RULE = ('- Avoid presumptuous claims and superlatives (e.g. "matters most", "the best") unless the user '
                     "has said so.")
# Whole words, case-insensitive, with their plural forms.
T12C_BANNED_WORDS = ("client", "customer", "platform", "qualification", "sell", "pay")

GIVE_AND_GET = ("Never phrase a settled fact as a question, and never phrase an unsettled guess as a fact.")


def _t12c_prompts():
    """The three prompts a general turn can send: a first build, a revise and a retry."""
    return {
        "first build": g.build_general_prompt(PAYLOAD),
        "revise": g.build_general_prompt(_revise_payload()),
        "retry": g.build_general_prompt(PAYLOAD, errors=["bad one"]),
    }


@pytest.mark.parametrize("which", ["first build", "revise", "retry"])
def test_t12c_5_no_field_sales_phrase_in_any_general_prompt(which):
    p = _t12c_prompts()[which]
    assert p.count(SUPERLATIVES_RULE) == 1
    p = p.replace(SUPERLATIVES_RULE, "").casefold()
    assert [b for b in T12C_BANNED_PHRASES if b.casefold() in p] == []


@pytest.mark.parametrize("which", ["first build", "revise", "retry"])
def test_t12c_5_no_field_sales_word_in_any_general_prompt(which):
    # Ruling 4's preset-ids sentence (T10a test 1) names the kit id "platform" as an id never to use. It is an id,
    # not prose, so it is the one place the word may stand; it is taken out, once, before the scan.
    p = _t12c_prompts()[which]
    assert p.count(preset_ids_sentence()) == 1
    p = p.replace(preset_ids_sentence(), "")
    hits = {}
    for word in T12C_BANNED_WORDS:
        found = re.findall(rf"\b{word}s?\b", p, flags=re.IGNORECASE)
        if found:
            hits[word] = found
    assert hits == {}, "client, customer, platform, qualification, sell or pay in the general prompt"


def test_t12c_5_the_pay_clause_is_gone_and_the_writing_rule_stays():
    p = g.build_general_prompt(PAYLOAD)
    assert "Never name a person's pay." not in p
    assert "Never name a person's pay." not in g.GENERAL_RULES
    assert "Write short plain sentences, with no dashes in prose and no hype words." in p


def test_t12c_6_the_give_and_get_rule_is_one_neutral_line_in_the_prompt():
    p = g.build_general_prompt(PAYLOAD)
    line = "- **Ask what you do not know; state what you know.** " + GIVE_AND_GET
    assert p.count(line) == 1
    assert p.count(GIVE_AND_GET) == 1
    assert "**Tone: respect what exists.**" in p


@pytest.mark.parametrize("which", ["first build", "revise", "retry"])
def test_t12c_7_the_example_comes_before_the_request_and_return_only_is_the_last_line(which):
    p = _t12c_prompts()[which]
    label = p.index(EXAMPLE_LABEL)
    assert p.count(EXAMPLE_LABEL) == 1
    assert label < p.index("REQUEST:\n"), "the example sits above the request"
    assert p.index(_compact(g.prompt_schema(visuals=False))) < label, "the example follows the schema"
    if which == "revise":
        assert label < p.index(g.GENERAL_REVISE_RULES), "the revise parts follow the example"
    if which == "retry":
        assert label < p.index("Your last answer did not build."), "the retry errors follow the example"
    assert p.split("\n")[-1] == RETURN_ONLY
    assert p.endswith("\n\n" + RETURN_ONLY) and p.count(RETURN_ONLY) == 1
