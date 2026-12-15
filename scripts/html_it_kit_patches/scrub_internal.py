"""Tellr's local patch to the vendored html-it 0.5.3 kit: no internal material and no real figures in the public wheel.

Why: Tellr ships the kit in its public wheel (packages/databricks-tellr-app/setup.py), and the story writer reads the
story guide and both worked examples into its prompt. html-it 0.5.3 carries a Databricks-internal positioning pack and
internal references that must not ship. Owner Morgan's instruction (2026-12-14): everything non-PII and generalized;
if the positioning pack is an example, it names no source and uses no real numbers.

What it does:

* ``positioning_data.json`` becomes a clearly labelled illustrative example pack. Only html-it 0.5.3's own pack
  (checked by its SHA-256) is converted, so a new pack in a later release fails loudly and is reviewed by hand. The
  conversion keeps ``four_cs``, ``layers`` (public product names) and each vertical's name, key performance
  indicators (KPIs) and ``one_decision``, which the builder, the schema and Tellr's writer prompt read. It drops the
  source addresses, the dates, the fiscal-year version, the internal note and every vertical's ``value_at_stake``
  figure, sets version "example", and adds a top-level note saying it is an example, not Databricks positioning.
* ``build_demo_deck.py``: the default speaker notes drop the fiscal-year framing and the value-at-stake figure, the
  glossary drops the fiscal-year entry, and comments drop the internal process and document-section names.
* ``build_demo_runbook.py``, ``prose_lint.py``, ``DEMO_PACKAGE.md``: internal tool, process and document names go,
  and the story guide's rules stay.
* ``WRITING_RULES.md`` (the writer prompt's rules): the two Grow Your Accounts sentences go.
* ``template-present-deck.html``, only when the kit holds it (the sync scrubs it, then moves it to
  tests/unit/fixtures/htmlit_general/): the four "Solution Builder" comments go.
* The worked examples (``demo_story.json``, ``pov_story.json``, ``DEMO_DECK.html``) and the two templates: the
  internal source path and tool names go, the notes drop the fiscal-year framing and the value-at-stake figure, and
  the POV example's sources say they are fictional. Every example figure was already marked illustrative.

It runs last in scripts/sync_html_it_kit.sh, after the four other patches. Its passages in the deck and the presenter
do not overlap theirs. tests/unit/test_htmlit_kit_no_internal.py scans every shipped kit file for internal material.

Delete a passage here once a synced html-it release no longer carries it, and this patch once none is left.

Usage: python3 -I scrub_internal.py <kit dir>   (idempotent; exits 1 when html-it's passage changed)
"""
import hashlib
import json
import pathlib
import sys

PACK = "positioning_data.json"
# html-it 0.5.3's own pack (32c31cf). Any other pack is refused, so its contents are reviewed before they ship.
PACK_UPSTREAM_SHA256 = "ced616696d8d592620f02e2f83a6a61d99547a4a723eafad7259804c10c538a7"
PACK_NOTE = ("Illustrative example pack, not Databricks positioning. It shows the shape the html-it builders read: the "
             "platform layers and the needs each one answers, and for each vertical a few example key performance "
             "indicators (KPIs) and one decision. It carries no value figures, sources, or dates. Replace it with your "
             "own pack before you rely on it.")
PACK_NARRATIVE = "An open data and artificial intelligence (AI) platform (illustrative example)"
# 0.5.3 split one KPI at its commas; the example carries it whole.
EBITDA_SPLIT = ["earnings before interest", "taxes", "depreciation", "and amortization (EBITDA) margin"]
EBITDA = "earnings before interest, taxes, depreciation, and amortization (EBITDA) margin"

DECK = "examples/demo-package/DEMO_DECK.html"
PRESENTER = "template-present-notes.html"
READING = "template-reading-doc.html"

# The example's notes on the one-decision, platform and phases topics, as the story holds them and as the built deck
# escapes them. (old, new) pairs; each old passage must appear the given number of times.
_NOTE_ONE_DECISION = ("This is the Databricks fiscal year 2027 (FY27) one decision, four reasons for confidence slide "
                      "for health systems, adapted to readmissions. The insert{q}s own decision is disease-onset "
                      "prevention; the frame is the same. Ask the question, then let them answer before you start the "
                      "demo. The four claims come from the health system insert. Do not add numbers here.",
                      "This is the one decision, four reasons for confidence slide for health systems, adapted to "
                      "readmissions. The example pack{q}s own health system decision is disease-onset prevention; the "
                      "frame is the same. Ask the question, then let them answer before you start the demo. Do not add "
                      "numbers here.")
_NOTE_PLATFORM = ("These are the FY27 layer names on the Databricks Data + AI Platform.",
                  "These are the example pack{q}s layer names for the Databricks Data + AI Platform.")
_NOTE_PHASES = ("The phases and use cases come from the FY27 health system insert. The grouping of use cases into "
                "phases is our reading of that slide, so confirm it against the insert before a high-stakes call. The "
                "insert also sizes the value at stake for a $10B-revenue system. That is an estimate for an "
                "illustrative system: resize it with their revenue before you say it, and keep it off the slide.",
                "The phases and use cases are illustrative examples for a health system, so confirm them with the "
                "room before a high-stakes call. Keep any estimate of value off the slide, and size it only with "
                "their own published figures.")


def _notes(q):
    return [(old.format(q=q), new.format(q=q), 1) for old, new in (_NOTE_ONE_DECISION, _NOTE_PLATFORM, _NOTE_PHASES)]


_TOOLBAR_COMMENT = ("/* html-it toolbar: start. Solution Builder's order, labels, and icons, in house tokens. */",
                    "/* html-it toolbar: start. Its order, labels, and icons, in house tokens. */", 1)
_LUCIDE = ("(lucide-react, the version Solution Builder renders)", "(lucide-react)", 1)

PASSAGES = {
    "build_demo_deck.py": [
        ("name their phases Augment, Automate, Re-imagine (pack section 5).",
         "name their phases Augment, Automate, Re-imagine.", 1),
        ("for a layer the demo does not use (pack section 4).", "for a layer the demo does not use.", 1),
        ("two per need (pack section 5).", "two per need.", 1),
        ("PHASES = [  # key, default label (HLS label), default use cases, measure (pack section 3)",
         "PHASES = [  # key, default label (HLS label), default use cases, measure", 1),
        ('"FY27": "fiscal year 2027", ', "", 1),
        ("the buyer's world before any product (Grow Your Accounts: outside in)",
         "the buyer's world before any product (outside in)", 1),
        ("then the details, then how it works (Grow Your Accounts: outside in)",
         "then the details, then how it works (outside in)", 1),
        ("(the industry insert and the 4 C's in one topic)", "(the vertical's decision and the 4 C's in one topic)", 1),
        ("This is the Databricks fiscal year 2027 (FY27) one decision, four reasons for confidence slide",
         "This is the one decision, four reasons for confidence slide", 3),
        ("Databricks' fiscal year 2027 messaging frames the {self.vertical} decision as:",
         "The positioning pack frames the {self.vertical} decision as:", 2),
        ('default="These are the FY27 layer names on the Databricks Data + AI Platform.',
         "default=\"These are the positioning pack's layer names for the Databricks Data + AI Platform.", 1),
        ("phases_note = f\"The phases come from the FY27 pitch, which sizes the value at stake for {self.vertical} at "
         "{pv['value_at_stake']}. That is an estimate for an illustrative firm: resize it with their revenue before "
         "you say it, and keep it off the slide.\"",
         "phases_note = f\"The phases and the {self.vertical} framing come from the positioning pack. Keep any "
         "estimate of value off the slide, and size it only with their own published figures.\"", 1),
        ('phases_note = "The phases come from the FY27 pitch. Keep any estimate',
         'phases_note = "The phases come from the positioning pack. Keep any estimate', 1),
    ],
    "build_demo_runbook.py": [
        ("(for example Solution Builder at the end\nof a build)", "(for example a demo builder at the end\nof a build)", 1),
        ("(an SB agent once ran this", "(an agent once ran this", 1),
        ("\"<b>Keep value at stake off the screen.</b> The industry insert sizes it for an illustrative firm. \"\n"
         "    \"Resize it with the buyer's revenue before you say it.\"",
         "\"<b>Keep estimates of value off the screen.</b> Size any estimate only with the buyer's own \"\n"
         "    \"published figures, and say it rather than show it.\"", 1),
    ],
    "prose_lint.py": [
        ('are exempt (see\n    # DATABRICKS_POSITIONING.md), so a deck', "are exempt,\n    # so a deck", 1),
        ('# Letters may run into digits ("FY27", "HL7")', '# Letters may run into digits ("ICD10", "HL7")', 1),
    ],
    "DEMO_PACKAGE.md": [
        ("html-it turns it into the pair. Solution Builder (SB) is the first intended\nproducer. A tool",
         "html-it turns it into the pair. A tool", 1),
        ("over a built deck. A first Solution\nBuilder run did that: it broke the deck's styles and left most of the "
         "example's text in place. Change the story\nand build again.",
         "over a built deck. That breaks the\ndeck's styles and leaves most of the example's text in place. Change "
         "the story and build again.", 1),
        ("built from SB's healthcare readmissions reference\ndemo.", "a fictional healthcare readmissions\ndemo.", 1),
        ("one decision and its insert framing.", "one decision and its framing.", 1),
        ("\"The pack\" below means\n[`DATABRICKS_POSITIONING.md`](DATABRICKS_POSITIONING.md), which also defines "
         "the 4 C's: Context,\nControl, Cost, and Choice.",
         "\"The pack\" below means\n`positioning_data.json`, an illustrative example pack with the layers, the "
         "verticals, and the 4 C's: Context,\nControl, Cost, and Choice.", 1),
        ("| `decision`, `vertical`, `products`, pack sections 4 and 5 |", "| `decision`, `vertical`, `products`, the pack |", 1),
        ("| `vertical`, pack sections 3 and 5 |", "| `vertical`, the pack |", 1),
        ("The order follows Grow Your Accounts (GYA): the big picture first", "The order works outside in: the big picture first", 1),
        (" in the story. Enrich is the first producer. The same two", " in the story. The same two", 1),
        ("borrows no industry's decision or value at stake.", "borrows no industry's decision.", 1),
        ("Use current names from `DATABRICKS_POSITIONING.md`. Soften\n  any claim the demo's own script makes that the "
         "pack's guardrails flag.",
         "Use the pack's current product names. Soften\n  any claim the demo's own script makes that the current "
         "product docs do not support.", 1),
        ("- **Value at stake stays in the notes.** The vertical's estimate is for an illustrative firm.\n  Resize it "
         "with the buyer's revenue before saying it, and never put the illustrative figure on a\n  slide.",
         "- **Estimates of value stay off the slides.** The pack carries no value figures. Size any estimate\n  only "
         "with the buyer's own published figures, and say it in the notes, never on a slide.", 1),
        ("- **Run the positioning critic.** A demo package is client-facing and positions Databricks, so the\n  html-it "
         "positioning critic (Step 4c of the html-it workflow) always runs.",
         "- **Check every product claim.** A demo package is client-facing and positions Databricks, so check\n  each "
         "product claim against the current product docs before the call.", 1),
    ],
    "examples/demo-package/demo_story.json": [
        ('"Solution Builder reference demo: .claude/skills/databricks-solution-builder/tools/demo_references/'
         'healthcare-patient-readmissions/ (01-overview.md, 10-walkthrough.md)",\n'
         '    "html-it DATABRICKS_POSITIONING.md and positioning_data.json (Health system (provider) insert)"',
         '"A fictional healthcare readmissions demo, written as the html-it worked example",\n'
         '    "The html-it example positioning pack, positioning_data.json (Health system (provider))"', 1),
        ("This is the FY27 4 C's frame:", "This is the 4 C's frame:", 1),
        *_notes("'"),
    ],
    "examples/pov-package/pov_story.json": [
        ('"Annual report 2025 (illustrative)"', '"A fictional annual report 2025 (illustrative)"', 1),
        ('"source": "Annual report 2025, p.', '"source": "Fictional annual report 2025, p.', 3),
    ],
    DECK: [
        _TOOLBAR_COMMENT,
        _LUCIDE,
        ("posts the batch to the host, for example Solution Builder's agent.",
         "posts the batch to the host, for example the host page's agent.", 1),
        ("// a host page (Solution Builder, for example) unlocks Send", "// a host page unlocks Send", 1),
        *_notes("&#x27;"),
    ],
    PRESENTER: [
        ("followed (the name Solution Builder gives its frame), and only",
         "followed (the name a host page gives its frame), and only", 1),
    ],
    READING: [_TOOLBAR_COMMENT, _LUCIDE],
    "WRITING_RULES.md": [
        (" Every client-facing asset, executive or not, also follows that file's section 9: the Grow Your Accounts "
         "(GYA) story order, Why Change, then Why Now, then Why You, with at most three claims about Databricks per "
         "topic.", "", 1),
        (" This is the give-and-get technique behind the `gya-brief` skill, which builds strategic briefs for the "
         "Grow Your Accounts (GYA) program, Databricks' executive engagement training; keep the wording consistent "
         "with it.", "", 1),
    ],
}

# html-it's template-present-deck.html carries the deck's first four passages (the toolbar comment, the lucide note and
# the two host comments) and nothing else the scrub touches. The sync moves it to tests/unit/fixtures/htmlit_general/
# once the patches ran, so a kit without it (the vendored one) is fine: its entry is skipped, and reports nothing.
TEMPLATE = "template-present-deck.html"
PASSAGES[TEMPLATE] = PASSAGES[DECK][:4]
OPTIONAL = {TEMPLATE}


def example_pack(upstream: dict) -> dict:
    """html-it 0.5.3's pack as an illustrative example: its structure, no sources, dates, version or figures."""
    verticals = []
    for v in upstream["verticals"]:
        kpis = list(v["kpis"])
        if EBITDA_SPLIT[0] in kpis:
            i = kpis.index(EBITDA_SPLIT[0])
            if kpis[i:i + len(EBITDA_SPLIT)] == EBITDA_SPLIT:
                kpis[i:i + len(EBITDA_SPLIT)] = [EBITDA]
        verticals.append({"vertical": v["vertical"], "kpis": kpis, "one_decision": v["one_decision"]})
    return {
        "note": PACK_NOTE,
        "positioning_version": "example",
        "narrative": PACK_NARRATIVE,
        "four_cs": list(upstream["four_cs"]),
        "layers": [{k: l[k] for k in ("layer", "products", "gives", "answers")} for l in upstream["layers"]],
        "verticals": verticals,
    }


def _pack(root: pathlib.Path) -> tuple[str, str]:
    path = root / PACK
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() == PACK_UPSTREAM_SHA256:
        out = json.dumps(example_pack(json.loads(raw)), indent=2, ensure_ascii=False) + "\n"
        path.write_text(out, encoding="utf-8")
        return str(path), "patched"
    pack = json.loads(raw)
    if pack.get("positioning_version") == "example" and pack.get("note") == PACK_NOTE:
        return str(path), "already"
    raise ValueError(f"scrub_internal: {path}: this is not html-it 0.5.3's positioning pack, so it was not "
                     "converted. Review the new pack for internal sources, dates and figures, then update "
                     "PACK_UPSTREAM_SHA256 and example_pack() in scrub_internal.py.")


def _passages(root: pathlib.Path, rel: str, passages) -> tuple[str, str]:
    path = root / rel
    text = path.read_text(encoding="utf-8")
    out, changed = text, False
    for old, new, count in passages:
        n = out.count(old)
        if n == count:
            out, changed = out.replace(old, new), True
        elif n == 0 and (new == "" or out.count(new) >= count):
            continue   # already patched
        else:
            raise ValueError(f"scrub_internal: {path}: expected {count} of {old[:80]!r}, found {n}. html-it's "
                             "passage changed, so this patch no longer matches it. If the synced release no longer "
                             "carries the passage, delete it here; if not, update scrub_internal.py.")
    if changed:
        path.write_text(out, encoding="utf-8")
    return str(path), "patched" if changed else "already"


def patch(root: pathlib.Path) -> list[tuple[str, str]]:
    root = pathlib.Path(root)
    # Check every passage before writing anything, so a moved passage leaves the kit untouched.
    present = {rel: passages for rel, passages in PASSAGES.items() if rel not in OPTIONAL or (root / rel).is_file()}
    for rel, passages in present.items():
        text = (root / rel).read_text(encoding="utf-8")
        for old, new, count in passages:
            n = text.count(old)
            if not (n == count or (n == 0 and (new == "" or text.count(new) >= count))):
                raise ValueError(f"scrub_internal: {root / rel}: expected {count} of {old[:80]!r}, found {n}. "
                                 "html-it's passage changed, so this patch no longer matches it. If the synced "
                                 "release no longer carries the passage, delete it here; if not, update "
                                 "scrub_internal.py.")
    pack = json.loads((root / PACK).read_bytes())
    if (hashlib.sha256((root / PACK).read_bytes()).hexdigest() != PACK_UPSTREAM_SHA256
            and not (pack.get("positioning_version") == "example" and pack.get("note") == PACK_NOTE)):
        _pack(root)   # raises with the review message
    return [_pack(root)] + [_passages(root, rel, passages) for rel, passages in present.items()]


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print(__doc__, file=sys.stderr)
        sys.exit(2)
    try:
        results = patch(pathlib.Path(sys.argv[1]))
    except (ValueError, OSError) as e:
        print(f"scrub_internal: {e}", file=sys.stderr)
        sys.exit(1)
    n = sum(r == "patched" for _, r in results)
    print(f"scrub_internal: {n} patched, {len(results) - n} already patched")
