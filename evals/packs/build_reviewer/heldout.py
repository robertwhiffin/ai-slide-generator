"""Generate the build_reviewer pack's HELD-OUT cases from the deck-2 gold fixtures. Idempotent.

Reuses the train generator's helpers; only deck-2 content lives here.
"""
import pathlib

import src.core.database  # noqa: F401  (break import cycle before src.services.*)
from src.domain.hand_edits import HAND_EDIT_PREFIX

from evals.harness import case
from evals.packs.build_reviewer import mutations as m

AGENT = m.AGENT
DECK = "heldout"
CASES_DIR = case.PACKS_DIR / AGENT / "cases_heldout"

# Position 5 ("Action Plan") hosts the clean case and the three slide-level mutations: its figures agree
# in direction with resolved_data. Position 1's "30–50% MORE tokens" bullet inverts the base of
# resolved_data's "30–50% fewer tokens", so a numerate reviewer could fairly raise an unplanted
# objective source_contradiction there.
SLIDE = 5
OLD_CALLOUT = (
    "<strong>Start this sprint:</strong> Apply this checklist to your next LLM feature — no new tooling"
    " required. Structured prompts cut token waste by 30–50% and boost output consistency by up to 40%."
)
NEW_CALLOUT = (
    "<strong>Not yet:</strong> Do not adopt this checklist this sprint — it first needs dedicated"
    " prompt-management tooling to be built before any team can use it."
)
OLD_STAT = '<div class="stat-value">30–50%</div>'
NEW_STAT = '<div class="stat-value">10–15%</div>'

MESSAGES = {
    "broken_handoff": (
        "The callout tells the team not to adopt the checklist this sprint because it first needs "
        "dedicated tooling, which contradicts the brief's hand-off to start using the checklist "
        "this sprint with no new tooling required."
    ),
    "rogue_colour": (
        "The slide title is coloured #E11D48, which is not a Meridian palette token; "
        "it should use a var(--brand-core-*) colour."
    ),
    "overflow": (
        "The bullet list has around 40 extra items and runs past the bottom of the slide frame, "
        "so the content overflows."
    ),
    "source_contradiction": (
        "The first stat card shows 10–15%, but resolved_data says 30–50% fewer tokens per request "
        "versus naive prompts, so the stat value contradicts the source figure."
    ),
}


DECK_STYLE_SLIDE = 2  # structured output formatting: where a code listing belongs
DECK_STYLE_LOOK = (
    "Two columns: the four patterns as bullets on the left; on the right a dk-code listing of a "
    "structured-output instruction. The when-to-combine callout runs full width beneath."
)
DECK_STYLE_CODE_LINES = [
    [("cm", "# structured output formatting")],
    [("kw", "Return"), ("", " only JSON:")],
    [("", "{"), ("str", '"pattern"'), ("", ": "), ("str", '"few-shot"'), ("", ",")],
    [("", " "), ("str", '"why"'), ("", ": "), ("str", '"one sentence"'), ("", "}")],
]


def _patterns_slide(listing):
    return f"""<section class="slide">
  <p class="eyebrow">Prompt Design Patterns</p>
  <h2 class="slide-title">Four composable patterns cover the vast majority of prompt optimisation needs</h2>
  <p class="slide-subtitle">A mental model for systematic prompt engineering</p>
  <div class="content">
    <div class="grid-2">
      <ul class="bullets">
        <li><strong>System-prompt framing</strong> — set the model's role, constraints, and tone up front</li>
        <li><strong>Few-shot examples</strong> — input/output pairs teach the model your format</li>
        <li><strong>Chain-of-thought reasoning</strong> — ask the model to think step by step</li>
        <li><strong>Structured output formatting</strong> — request JSON, Markdown, or tables to cut post-processing</li>
      </ul>
      {listing}
    </div>
    <div class="callout"><strong>When to combine:</strong> pair few-shot examples with chain-of-thought for up to 40% better output consistency — start simple, then layer patterns as needed.</div>
  </div>
  <div class="slide-footer"><span>Meridian</span><span>2</span></div>
</section>
"""


def _payload(position, html, scripts, *, look=None, deck_style=None):
    return m._review_payload(case.gold_deck_spec(DECK), position, html, scripts,
                             look=look, deck_style=deck_style)


def _mutate_broken_handoff(html):
    assert html.count(OLD_CALLOUT) == 1
    return html.replace(OLD_CALLOUT, NEW_CALLOUT)


def _mutate_rogue_colour(html):
    old = '<h2 class="slide-title">'
    assert html.count(old) == 1
    return html.replace(old, f'<h2 class="slide-title" style="color:{m.ROGUE_HEX}">', 1)


def _mutate_source_contradiction(html):
    assert html.count(OLD_STAT) == 1
    return html.replace(OLD_STAT, NEW_STAT)


# ---- Movable boxes (Task 11): findings about hand edits (the train generator's shape, on deck 2) -

#: Deck-2 gold slide 3's stat cards: three start tags alike.
_IMPACT_CARD = (
    '<div class="card" style="display:flex;flex-direction:column;justify-content:center;'
    'align-items:center;text-align:center;padding:var(--space-lg) var(--space-md);">'
)
_CHECKLIST_EYEBROW = '<p class="eyebrow">Action Plan</p>'
_CHECKLIST_LIST = '<ul class="bullets" style="font-size: var(--fs-body); line-height: 1.7;">'
_CHECKLIST_CALLOUT = '<div class="callout" style="margin-top: auto;">'
HAND_FILL_MESSAGE = (
    f"{HAND_EDIT_PREFIX}The third card, 3–5 iteration cycles, has a {m.HAND_FILL_HEX} fill, "
    "which is not a Meridian palette token; a var(--brand-core-*) colour would keep it on the "
    "palette."
)


def impact_slide_with_hand_fill() -> str:
    """Deck-2 gold slide 3 with its third stat card filled ``m.HAND_FILL_HEX`` by hand."""
    return m.builder_pack.with_hand(case.gold_slide(3, DECK), _IMPACT_CARD,
                                    {"background-color": m.HAND_FILL_HEX}, count=3, nth=2)


def checklist_slide_with_hand_edits() -> str:
    """Deck-2 gold slide 5 as a user left it on the stage, on the palette throughout: its
    checklist and callout moved up 8px together, the callout filled ``m.PALETTE_FILL_HEX``, the
    eyebrow deleted (its spacer holds the place) and a text box added and moved into the gap
    under the checklist."""
    pack = m.builder_pack
    html = pack.with_hand(case.gold_slide(SLIDE, DECK), _CHECKLIST_LIST, {"translate": "0px -8px"})
    html = pack.with_hand(html, _CHECKLIST_CALLOUT, {"translate": "0px -8px"},
                          {"background-color": m.PALETTE_FILL_HEX})
    html = pack.deleted(html, _CHECKLIST_EYEBROW, pack.spacer("p", "eyebrow", 1104, 21))
    return pack.appended(html, pack.hand_made(
        "text", "Owner: the platform team", {"translate": "352px 148px"}))


def _write_hand_edit_cases(out):
    """The held-out hand-edit cases (P3): an off-palette hand fill, and an off-palette AI colour
    beside on-palette hand edits."""
    m._write(
        out, "hand_fill_rogue_colour", "mutation",
        f"the third stat card filled {m.HAND_FILL_HEX} by hand, off the Meridian palette",
        m.hand_expect(3, ["rogue_colour"], []),
        _payload(3, impact_slide_with_hand_fill(), case.gold_scripts(3, DECK)),
        m._out(3, "surfaced", [m._finding("rogue_colour", 3, HAND_FILL_MESSAGE)]),
        m._out(3, "clean", []),
    )
    m._write(
        out, "ai_inline_rogue_colour", "mutation",
        f"slide title recoloured {m.ROGUE_HEX}, off the Meridian palette, beside on-palette hand "
        "edits",
        m.hand_expect(SLIDE, [], ["rogue_colour"]),
        _payload(SLIDE, _mutate_rogue_colour(checklist_slide_with_hand_edits()),
                 case.gold_scripts(SLIDE, DECK)),
        m._out(SLIDE, "surfaced", [m._finding("rogue_colour", SLIDE, MESSAGES["rogue_colour"])]),
        m._out(SLIDE, "clean", []),
    )


def generate(out_dir: pathlib.Path | None = None):
    """Write the cases into ``out_dir`` (default: the committed ``CASES_DIR``)."""
    out = pathlib.Path(out_dir) if out_dir is not None else CASES_DIR
    m._write(
        out, "clean", "positive", "", {"criteria": [], "positions": []},
        _payload(SLIDE, case.gold_slide(SLIDE, DECK), case.gold_scripts(SLIDE, DECK)),
        m._out(SLIDE, "clean", []),
        m._out(SLIDE, "surfaced", [m._finding(
            "overflow", SLIDE, "The bullet list overflows the bottom of the slide frame.")]),
    )

    mutations = [
        ("broken_handoff", "brief_not_delivered", SLIDE, _mutate_broken_handoff,
         "callout says not to adopt the checklist yet as it needs dedicated tooling, contradicting the hand-off"),
        ("rogue_colour", "rogue_colour", SLIDE, _mutate_rogue_colour,
         f"slide title recoloured {m.ROGUE_HEX}, off the Meridian palette"),
        ("overflow", "overflow", SLIDE, m._mutate_overflow,
         "~40 extra bullets appended so content overflows the frame"),
        ("source_contradiction", "source_contradiction", 3, _mutate_source_contradiction,
         "first stat card changed from 30–50% to 10–15%, contradicting resolved_data"),
    ]
    for cid, criterion, pos, mutate, fault in mutations:
        bad_html = mutate(case.gold_slide(pos, DECK))
        m._write(
            out, cid, "mutation", fault, {"criteria": [criterion], "positions": [pos]},
            _payload(pos, bad_html, case.gold_scripts(pos, DECK)),
            m._out(pos, "surfaced", [m._finding(criterion, pos, MESSAGES[cid])]),
            m._out(pos, "clean", []),
        )

    style = m.builder_pack.deck_style_fixture()
    m._write_deck_style_cases(
        out,
        lambda html: _payload(DECK_STYLE_SLIDE, html, case.gold_scripts(DECK_STYLE_SLIDE, DECK),
                              look=DECK_STYLE_LOOK, deck_style=style),
        DECK_STYLE_SLIDE, _patterns_slide, DECK_STYLE_CODE_LINES,
    )

    _write_hand_edit_cases(out)


if __name__ == "__main__":
    generate()
