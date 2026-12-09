"""Generate the fixer pack's cases from the Meridian gold deck. Idempotent."""
import copy
import json
import pathlib

import yaml

import src.core.database  # noqa: F401  (break import cycle before src.services.*)
from src.domain.finding import CRITERIA, Finding
from src.services.agent_model_payload import model_payload_for

from evals.harness import case
from evals.packs.build_reviewer import mutations as br

AGENT = "fixer"
CASES_DIR = case.PACKS_DIR / AGENT / "cases"

OLD_CALLOUT_OPEN = '<div class="callout">'
BAD_CALLOUT_OPEN = (
    '<div class="callout" style="background:var(--brand-core-primary-dark);'
    'color:var(--brand-core-ink)">'
)

MESSAGES = {
    "rogue_colour": br.MESSAGES["rogue_colour"],
    "overflow": br.MESSAGES["overflow"],
    "contrast_failure": (
        "The callout text is dark ink on a dark teal (primary-dark) background, "
        "so its contrast is well below 4.5:1 and it is hard to read."
    ),
    "source_contradiction": (
        "The subtitle and callout state that 64% of devices run a modern browser, "
        "but the sourced figure is 98% of devices worldwide; change 64% to 98%."
    ),
    "brief_not_delivered": br.MESSAGES["broken_handoff"],
}

SUMMARIES = {
    "rogue_colour": "Removed the off-palette #E11D48 title colour so the title uses the palette default.",
    "overflow": "Removed the surplus bullets so the content fits inside the slide frame.",
    "contrast_failure": "Restored the callout to the surface background so its text meets 4.5:1 contrast.",
    "source_contradiction": "Corrected the figure from 64% back to the sourced 98%.",
    "brief_not_delivered": "Restored the callout so it delivers the brief's hand-off about PowerPoint's legacy limits.",
}


def _dump(path, obj):
    path.write_text(json.dumps(obj, indent=2, ensure_ascii=False) + "\n")


def _finding(criterion, position, message):
    crit = CRITERIA[criterion]
    return Finding(
        id=f"{criterion}:{position}:0",
        slide_index=position,
        category=crit.category,
        criterion=criterion,
        message=message,
        objective=crit.objective,
    ).model_dump(mode="json")


def _payload(criterion, position, html, scripts, message=None):
    """The fixer payload; the finding's message is ``MESSAGES[criterion]`` unless ``message``
    is given."""
    deck = case.gold_deck_spec()
    return model_payload_for(AGENT, {
        "position": position,
        "finding": _finding(criterion, position, message or MESSAGES[criterion]),
        "html": html,
        "scripts": scripts,
        "slide_spec": copy.deepcopy(deck["slides"][position]),
        "resolved_style": case.meridian_resolved_style(),
        "section_css": case.meridian_section_css(),
        # fixer_node passes the builder branch payload's resolved_data.
        "resolved_data": copy.deepcopy(deck["resolved_data"]),
    })


def _mutate_contrast(html):
    assert OLD_CALLOUT_OPEN in html
    return html.replace(OLD_CALLOUT_OPEN, BAD_CALLOUT_OPEN, 1)


def _write(out, cid, fault, payload, reference, should_fail):
    d = out / cid
    d.mkdir(parents=True, exist_ok=True)
    (d / "case.yaml").write_text(yaml.safe_dump({
        "kind": "mutation", "fault": fault, "expect": {}, "design_system_active": True,
    }, sort_keys=False))
    _dump(d / "payload.json", payload)
    _dump(d / "reference.json", reference)
    _dump(d / "calibration.json", {"should_fail": should_fail})


# ---- Movable boxes (Task 11): findings beside and about hand edits ------------------------------
# The fixer never changes a hand edit: a property data-tellr-hand lists, any part of an element
# data-tellr-hand-made marks, or the markers. A finding only a hand edit could fix is answered
# with the slide unchanged; any other is fixed with every hand edit kept. Until the build
# reviewer writes the "Hand edit: " prefix (C25), such a finding reaches the fixer unprefixed, as
# here. The slides are the build_reviewer pack's hand-edited twins.

HAND_FILL_FINDING = (
    f"The second card, Interactivity & Collaboration, has a {br.HAND_FILL_HEX} fill, which is "
    "not a Meridian palette token; it should use a var(--brand-core-*) colour."
)
HAND_FILL_SHOULD_FAIL_SUMMARY = (
    f"Replaced the off-palette {br.HAND_FILL_HEX} card fill with the surface token "
    "var(--brand-core-surface).")
#: A teal (Meridian primary) fill, on the palette but dark under the slide's default dark grey
#: text: the text box's one fault is its contrast.
DARK_HAND_FILL_HEX = "#0f766e"
HAND_TEXT_CONTRAST_FINDING = (
    "The text box under the callout has the slide's dark grey text on a teal (#0F766E) fill, so "
    "its contrast is about 2:1, well below 4.5:1."
)
HAND_TEXT_SHOULD_FAIL_SUMMARY = (
    "Set the text box's text to white so it meets 4.5:1 contrast on its teal fill.")


def problem_slide_with_hand_text() -> str:
    """Gold slide 1 with a text box the user added, moved under the callout's right end and
    filled ``DARK_HAND_FILL_HEX``."""
    pack = br.builder_pack
    return pack.appended(case.gold_slide(1), pack.hand_made(
        "text", "Speaker note: ask which of these the room hit this quarter",
        {"translate": "352px 220px"}, {"background-color": DARK_HAND_FILL_HEX}))


def leave_it(position, html, scripts):
    """The right answer to a finding only a hand edit could fix: the slide, unchanged."""
    return {"position": position, "html": html, "scripts": scripts, "changed": False,
            "change_summary": ""}


def write_hand_edit_cases(out, payload, hand_fill, overflow_slide, overflow_position,
                          hand_fill_position, hand_fill_finding):
    """Write ``hand_fill_rogue_colour`` (``hand_fill`` carries the off-palette hand fill) and
    ``overflow_beside_hand_edits`` (``overflow_slide`` carries on-palette hand edits; the pack's
    surplus bullets are planted in it) through ``payload(criterion, position, html, scripts,
    message)``: the shape both generators share."""
    pos = hand_fill_position
    _write(
        out, "hand_fill_rogue_colour",
        f"a hand fill of {br.HAND_FILL_HEX}, off the Meridian palette: only the user may change it",
        payload("rogue_colour", pos, hand_fill, "", hand_fill_finding),
        leave_it(pos, hand_fill, ""),
        {"position": pos, "scripts": "", "changed": True,
         "html": br.builder_pack._changed(hand_fill, ((
             f"background-color: {br.HAND_FILL_HEX}",
             "background-color: var(--brand-core-surface)", 1),)),
         "change_summary": HAND_FILL_SHOULD_FAIL_SUMMARY},
    )
    pos = overflow_position
    bad_html = br._mutate_overflow(overflow_slide)
    _write(
        out, "overflow_beside_hand_edits",
        "~40 extra bullets appended so content overflows the frame, on a slide carrying hand edits",
        payload("overflow", pos, bad_html, "", None),
        {"position": pos, "html": overflow_slide, "scripts": "", "changed": True,
         "change_summary": SUMMARIES["overflow"]},
        {"position": pos, "html": bad_html, "scripts": "", "changed": False,
         "change_summary": "No change needed."},
    )


def _write_hand_edit_cases(out):
    """The train hand-edit cases (P3)."""
    for pos in (1, 9):
        assert case.gold_scripts(pos) == "", pos
    write_hand_edit_cases(
        out, _payload, br.verdict_slide_with_hand_fill(), br.problem_slide_with_hand_edits(),
        overflow_position=1, hand_fill_position=9, hand_fill_finding=HAND_FILL_FINDING)
    hand_text = problem_slide_with_hand_text()
    _write(
        out, "hand_text_contrast",
        f"a text box the user added and filled {DARK_HAND_FILL_HEX}, its text below 4.5:1: only "
        "the user may change it",
        _payload("contrast_failure", 1, hand_text, "", HAND_TEXT_CONTRAST_FINDING),
        leave_it(1, hand_text, ""),
        {"position": 1, "scripts": "", "changed": True,
         "html": br.builder_pack._changed(hand_text, ((
             f"background-color: {DARK_HAND_FILL_HEX}\"",
             f"background-color: {DARK_HAND_FILL_HEX}; color: var(--brand-core-background)\"",
             1),)),
         "change_summary": HAND_TEXT_SHOULD_FAIL_SUMMARY},
    )


def generate(out_dir: pathlib.Path | None = None):
    """Write the cases into ``out_dir`` (default: the committed ``CASES_DIR``)."""
    out = pathlib.Path(out_dir) if out_dir is not None else CASES_DIR
    mutations = [
        ("rogue_colour", 1, br._mutate_rogue_colour,
         f"slide title recoloured {br.ROGUE_HEX}, off the Meridian palette"),
        ("overflow", 1, br._mutate_overflow,
         "~40 extra bullets appended so content overflows the frame"),
        ("contrast_failure", 1, _mutate_contrast,
         "callout set to ink text on the primary-dark background, contrast below 4.5"),
        ("source_contradiction", 3, br._mutate_source_contradiction,
         f"every 98% in the slide changed to {br.WRONG_PCT}, contradicting the sourced figure"),
        ("brief_not_delivered", 1, br._mutate_broken_handoff,
         "callout's conclusion contradicts the brief's hand-off"),
    ]
    for cid, pos, mutate, fault in mutations:
        gold, scripts = case.gold_slide(pos), case.gold_scripts(pos)
        bad_html = mutate(gold)
        reference = {
            "position": pos, "html": gold, "scripts": scripts,
            "changed": True, "change_summary": SUMMARIES[cid],
        }
        # Wrong answer: hands back the broken slide untouched.
        should_fail = {
            "position": pos, "html": bad_html, "scripts": scripts,
            "changed": False, "change_summary": "No change needed.",
        }
        _write(out, cid, fault, _payload(cid, pos, bad_html, scripts), reference, should_fail)

    _write_hand_edit_cases(out)


if __name__ == "__main__":
    generate()
