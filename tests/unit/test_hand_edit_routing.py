# ruff: noqa: F811 — the conftest_graph fixtures are imported, then requested by name.
"""The graph keeps hand edits (spec §7; Task 10, rulings T8–T11, C23, C24).

A finding about a hand edit (its message starts ``"Hand edit: "``) goes to the
feedback drawer only: it never opens a fix, never keeps a real fix from winning,
is never marked fixed, never fails a slide in the deck re-review and never reaches
a revise instruction.  And the fixer never changes a hand edit: a candidate whose
hand edits differ from the original's is replaced by the whole original.

Every test drives the real node functions through the fake runtime
(``graph_env.skills``) and asserts on what reaches the fixer, the fix map, the row
written, the failing set, the revise instruction and the log.

This file deliberately does not import ``src.domain.hand_edits``: the prefix is the
plan's literal (``HAND``), so each test here fails on behaviour rather than on an
import.
"""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path

import pytest

from src.domain.finding import VERDICT_KEY
from src.domain.skill_io import FixerOutput
from src.services.graph.nodes import (
    _REVIEW_EDIT_INSTRUCTION_PREFIX,
    _review_edit_instructions,
    build_reviewer_node,
    fix_reviewer_node,
    fixer_node,
    rereview_committed_slides,
    slide_pipeline_node,
)
from src.services.graph.state import scoped, turn_scoped_merge
from src.utils.slide_hash import compute_slide_hash
from tests.unit.conftest_graph import (  # noqa: F401 — graph_env is a fixture
    builder_out,
    finding,
    graph_env,
    make_spec,
    review_out,
)
from tests.unit.test_graph_nodes import TURN, _branch_payload, _fix_state

#: The plan's prefix, verbatim (Global Constraints).
HAND = "Hand edit: "
NODES_LOGGER = "src.services.graph.nodes"

FLOW_ROW = (
    Path(__file__).parents[1] / "fixtures" / "hand_layout" / "flow_row.html"
).read_text()


def _swap(html: str, old: str, new: str) -> str:
    assert html.count(old) == 1, f"expected exactly one {old!r} in the slide"
    return html.replace(old, new)


# ---------------------------------------------------------------------------
# Slides: flow_row with a hand move + fill on card 2 and a hand-made text box
# ---------------------------------------------------------------------------

CARD2_PLAIN = '<div class="ad-card" style="padding:12px">'
CARD2_TITLE = '<div class="ad-card-title">Prepare</div>'
EYEBROW_PLAIN = '<p class="ad-eyebrow">'
H2_PLAIN = '<h2 class="ad-title">'
FOOTER = '<div class="footer">'
#: The callout text the fixer shortens to clear an overflow.
CALLOUT = (
    "Every step keeps its lineage, so a bad prediction traces back to the rows "
    "that caused it."
)
LONG_CALLOUT = CALLOUT + " ORIGSENTINEL"
SHORT_CALLOUT = "Every step keeps its lineage. CANDSENTINEL"

CARD2_HAND = (
    '<div class="ad-card" '
    'style="padding:12px; translate: 10px 20px; background-color: #ff0000" '
    'data-tellr-hand="translate background-color">'
)
BOX_HAND = (
    '<div data-tellr-hand-made="text" '
    'data-tellr-hand="width height position left top" '
    'style="box-sizing: border-box; margin: 0px; width: 240px; height: 60px; '
    'position: absolute; left: 520px; top: 330px">'
    "<p>Owner note</p><p>HANDMADESENTINEL</p></div>"
)


def _slide(
    *,
    callout: str = LONG_CALLOUT,
    card2: str | None = CARD2_HAND,
    card2_title: str = "Prepare",
    box: str | None = BOX_HAND,
    eyebrow: str = EYEBROW_PLAIN,
    h2: str = H2_PLAIN,
    asides: str = "",
) -> str:
    html = _swap(FLOW_ROW, CALLOUT, callout)
    if card2 is not None:
        html = _swap(html, CARD2_PLAIN, card2)
    if card2_title != "Prepare":
        html = _swap(html, CARD2_TITLE, f'<div class="ad-card-title">{card2_title}</div>')
    if eyebrow != EYEBROW_PLAIN:
        html = _swap(html, EYEBROW_PLAIN, eyebrow)
    if h2 != H2_PLAIN:
        html = _swap(html, H2_PLAIN, h2)
    tail = (box or "") + asides
    if tail:
        html = _swap(html, FOOTER, tail + FOOTER)
    return html


#: The built slide, carrying the user's hand edits and an overflowing callout.
ORIGINAL = _slide()
#: The same slide with no hand edits at all.
PLAIN_ORIGINAL = _slide(card2=None, box=None)
#: A fix that clears the overflow and keeps every hand edit.
KEPT = _slide(callout=SHORT_CALLOUT)
#: A fix that clears the overflow and also recolours the user's hand fill.
FILL_CHANGED = _slide(callout=SHORT_CALLOUT, card2=CARD2_HAND.replace("#ff0000", "#e8eeed"))

ORIG_SCRIPTS = "// Canvas: none\nconsole.log('ORIGSCRIPTSENTINEL');"
CAND_SCRIPTS = "console.log('CANDSCRIPTSENTINEL');"
ORIG_NOTES = "Original notes NOTESENTINEL0."
ORIG_TALK = "Original talk track TALKSENTINEL0."
FIX_NOTES = "Fixed notes NOTESENTINEL1."
FIX_TALK = "Fixed talk track TALKSENTINEL1."
ASIDES = (
    f'<aside data-presenter="talk-track" hidden><p>{FIX_TALK}</p></aside>'
    f'<aside data-presenter="speaker-notes" hidden><p>{FIX_NOTES}</p></aside>'
)
SUMMARY = "Shortened the callout SUMMARYSENTINEL."
FINDING_MSG = "Text spills out of the callout FINDINGSENTINEL."
HAND_ROGUE_MSG = HAND + "the second card's fill #ff0000 is outside the palette HANDSENTINEL."
HAND_SPILL_MSG = HAND + "text spills out of the box the user shrank."
HAND_BRIEF_MSG = HAND + "the box the user added says something the brief does not."

#: Messages that only resemble the prefix (T3): none of them is a hand edit's.
NEAR_MISSES = [
    "hand edit: the fill is outside the palette.",
    " Hand edit: the fill is outside the palette.",
    "Hand edits: the fill is outside the palette.",
]


def _record(row) -> dict:
    """The verdict the row was written with, keyed on the row's own html."""
    return json.loads(row.verification_record)[compute_slide_hash(row.html)][VERDICT_KEY]


def _persisted(row) -> list:
    return [(f["criterion"], f["message"], f["status"]) for f in _record(row)["findings"]]


def _fixer_answer(html: str, *, asides: bool = True, scripts: str = CAND_SCRIPTS):
    def _answer(payload):
        body = _swap(html, FOOTER, ASIDES + FOOTER) if asides else html
        return FixerOutput(
            position=payload["position"],
            html=body,
            scripts=scripts,
            changed=True,
            change_summary=SUMMARY,
        )

    return _answer


def _entry(position: int = 0, original: str = ORIGINAL) -> dict:
    """A fix_map entry as build_reviewer_node writes it, for one real overflow."""
    real = finding("overflow", slide_index=position, message=FINDING_MSG)
    return {
        "original_html": original,
        "original_scripts": ORIG_SCRIPTS,
        "original_speaker_notes": ORIG_NOTES,
        "original_talk_track": ORIG_TALK,
        "finding": real.model_dump(),
        "findings": [real.model_dump()],
        "payload": {"slide_spec": make_spec((position,)).slide_at(position).model_dump()},
    }


def _run_fixer(env, candidate_answer, *, position: int = 0, entry: dict | None = None):
    entry = entry if entry is not None else _entry(position)
    env.skills.set("fixer", candidate_answer)
    state = _fix_state(env, {position: entry})
    return entry, state, fixer_node(state)


def _after_fixer(state: dict, fixed: dict) -> dict:
    return {
        **state,
        "fix_map": turn_scoped_merge(state["fix_map"], fixed["fix_map"]),
        "fixed": fixed["fixed"],
        "fix_target": fixed["fix_target"],
    }


def _honest_fix_reviewer(payload):
    """Reports the overflow only while the long callout is still on the slide."""
    still = (
        [finding("overflow", slide_index=payload["position"], message=FINDING_MSG)]
        if CALLOUT in payload["html"]
        else []
    )
    return review_out(payload["position"], still)


def _the_whole_original(entry: dict) -> dict:
    return {
        "html": entry["original_html"],
        "scripts": entry["original_scripts"],
        "speaker_notes": entry["original_speaker_notes"],
        "talk_track": entry["original_talk_track"],
        "changed": False,
        "change_summary": "",
    }


def _guard_records(caplog) -> list:
    return [
        r
        for r in caplog.records
        if r.name == NODES_LOGGER and "hand_edit_guard" in r.getMessage()
    ]


# ===========================================================================
# build_reviewer_node (T8): a hand-edit finding never opens a fix
# ===========================================================================


class TestBuildReviewer:
    def test_a_hand_edit_rogue_colour_finding_gets_no_fix_and_stays_open(self, graph_env):
        graph_env.skills.set(
            "build_reviewer",
            review_out(0, [finding("rogue_colour", message=HAND_ROGUE_MSG)]),
        )

        updates = build_reviewer_node(
            _branch_payload(
                graph_env,
                0,
                html=ORIGINAL,
                scripts=ORIG_SCRIPTS,
                speaker_notes=ORIG_NOTES,
                talk_track=ORIG_TALK,
            )
        )

        assert "fix_map" not in updates, "a hand-edit finding opened a fix"
        assert updates["landed_positions"] == scoped(TURN, {0})
        (written,) = updates["findings"]
        assert (written.criterion, written.message, written.status) == (
            "rogue_colour",
            HAND_ROGUE_MSG,
            "open",
        )
        assert written.objective is True, "the finding itself is stored as it always was"
        (row,) = graph_env.rows()
        assert row.html == ORIGINAL
        assert row.scripts == ORIG_SCRIPTS
        assert row.speaker_notes == ORIG_NOTES
        assert row.talk_track == ORIG_TALK
        assert _record(row)["verdict"] == "surfaced"
        assert _persisted(row) == [("rogue_colour", HAND_ROGUE_MSG, "open")]
        assert graph_env.skills.calls_for("fixer") == []

    def test_a_review_whose_only_objective_findings_are_hand_edits_lands_through_the_no_fix_path(
        self, graph_env
    ):
        graph_env.skills.set(
            "build_reviewer",
            review_out(
                0,
                [
                    finding("rogue_colour", message=HAND_ROGUE_MSG),
                    finding("overflow", message=HAND_SPILL_MSG),
                    finding("brief_not_delivered", message="The brief asks for a timeline."),
                ],
            ),
        )

        updates = build_reviewer_node(_branch_payload(graph_env, 0, html=ORIGINAL))

        assert "fix_map" not in updates
        assert [f.status for f in updates["findings"]] == ["open", "open", "open"]
        (row,) = graph_env.rows()
        assert row.html == ORIGINAL
        assert _record(row)["verdict"] == "surfaced"
        assert _persisted(row) == [
            ("rogue_colour", HAND_ROGUE_MSG, "open"),
            ("overflow", HAND_SPILL_MSG, "open"),
            ("brief_not_delivered", "The brief asks for a timeline.", "open"),
        ]

    def test_a_real_overflow_beside_a_hand_edit_finding_still_goes_to_the_fixer(
        self, graph_env
    ):
        """The hand-edit finding comes FIRST in the review, so the fixer being
        handed ``objective[0]`` would be handed the hand edit."""
        graph_env.skills.set(
            "build_reviewer",
            review_out(
                0,
                [
                    finding("rogue_colour", message=HAND_ROGUE_MSG),
                    finding("overflow", message=FINDING_MSG),
                    finding("brief_not_delivered", message="The brief asks for a timeline."),
                ],
            ),
        )

        reviewed = build_reviewer_node(
            _branch_payload(graph_env, 0, html=ORIGINAL, scripts=ORIG_SCRIPTS)
        )

        assert graph_env.rows() == [], "the fix path writes no row"
        assert "findings" not in reviewed
        entry = reviewed["fix_map"]["vals"][0]
        assert (entry["finding"]["criterion"], entry["finding"]["message"]) == (
            "overflow",
            FINDING_MSG,
        )
        assert [(f["criterion"], f["message"], f["status"]) for f in entry["findings"]] == [
            ("rogue_colour", HAND_ROGUE_MSG, "open"),
            ("overflow", FINDING_MSG, "open"),
            ("brief_not_delivered", "The brief asks for a timeline.", "open"),
        ]

        # The fixer is given the overflow, and never sees the hand-edit finding.
        state = _fix_state(graph_env, {0: entry})
        graph_env.skills.set("fixer", _fixer_answer(KEPT, asides=False))
        fixed = fixer_node(state)
        (call,) = graph_env.skills.calls_for("fixer")
        assert call["payload"]["finding"]["message"] == FINDING_MSG
        assert "HANDSENTINEL" not in json.dumps(call["payload"]["finding"])

        # The fix lands; only the overflow is marked fixed.
        graph_env.skills.set("fix_reviewer", _honest_fix_reviewer)
        fix_reviewer_node(_after_fixer(state, fixed))
        (row,) = graph_env.rows()
        assert row.html == KEPT
        assert _record(row)["verdict"] == "fixed"
        assert _persisted(row) == [
            ("rogue_colour", HAND_ROGUE_MSG, "open"),
            ("overflow", FINDING_MSG, "fixed"),
            ("brief_not_delivered", "The brief asks for a timeline.", "open"),
        ]

    @pytest.mark.parametrize("message", NEAR_MISSES)
    def test_a_message_that_only_resembles_the_prefix_still_opens_a_fix(
        self, graph_env, message
    ):
        graph_env.skills.set(
            "build_reviewer", review_out(0, [finding("rogue_colour", message=message)])
        )

        updates = build_reviewer_node(_branch_payload(graph_env, 0, html=ORIGINAL))

        assert updates["fix_map"]["vals"][0]["finding"]["message"] == message
        assert graph_env.rows() == []


# ===========================================================================
# fixer_node (T11, C24): a candidate that changed a hand edit is discarded
# ===========================================================================

DISCARDED = {
    "a-hand-fill-changed": FILL_CHANGED,
    "a-hand-move-changed": _slide(
        callout=SHORT_CALLOUT, card2=CARD2_HAND.replace("10px 20px", "0px 0px")
    ),
    "the-hand-declaration-removed-but-the-marker-kept": _slide(
        callout=SHORT_CALLOUT,
        card2='<div class="ad-card" style="padding:12px; translate: 10px 20px" '
        'data-tellr-hand="translate background-color">',
    ),
    "the-marker-removed-but-the-declaration-kept": _slide(
        callout=SHORT_CALLOUT,
        card2='<div class="ad-card" '
        'style="padding:12px; translate: 10px 20px; background-color: #ff0000">',
    ),
    "a-hand-made-element-dropped": _slide(callout=SHORT_CALLOUT, box=None),
    "text-inside-a-hand-made-element-edited": _slide(
        callout=SHORT_CALLOUT, box=BOX_HAND.replace("Owner note", "Owner notes")
    ),
    "a-deck-declaration-inside-a-hand-made-element-changed": _slide(
        callout=SHORT_CALLOUT,
        box=BOX_HAND.replace("box-sizing: border-box", "box-sizing: content-box"),
    ),
    "a-hand-edit-invented": _slide(
        callout=SHORT_CALLOUT,
        h2='<h2 class="ad-title" style="max-width: 600px" data-tellr-hand="max-width">',
    ),
}

#: (original, candidate): fixes the guard must let through untouched.
KEPT_CASES = {
    "the-callout-only": (ORIGINAL, KEPT),
    "a-slide-with-no-hand-edits": (
        PLAIN_ORIGINAL,
        _slide(
            callout=SHORT_CALLOUT,
            card2='<div class="ad-card" style="padding:12px; background-color: #e8eeed">',
            box=None,
        ),
    ),
    "text-of-a-hand-marked-element": (ORIGINAL, _slide(callout=SHORT_CALLOUT, card2_title="Prep")),
    "a-deck-declaration-of-a-hand-marked-element": (
        ORIGINAL,
        _slide(callout=SHORT_CALLOUT, card2=CARD2_HAND.replace("padding:12px", "padding:8px")),
    ),
    "a-re-serialised-hand-marked-element": (
        ORIGINAL,
        _slide(
            callout=SHORT_CALLOUT,
            card2='<div data-tellr-hand="background-color translate" '
            'style="padding:12px;translate:10px 20px;background-color:#FF0000" '
            'class="ad-card">',
        ),
    ),
}


class TestFixerGuard:
    def test_a_fixer_candidate_that_changed_a_hand_fill_is_discarded_and_the_original_lands(
        self, graph_env
    ):
        """fixer -> fix reviewer.  The fix reviewer is honest: it would pass the
        candidate (the overflow is gone), so only the guard keeps the hand fill."""
        entry, state, fixed = _run_fixer(graph_env, _fixer_answer(FILL_CHANGED))
        graph_env.skills.set("fix_reviewer", _honest_fix_reviewer)

        updates = fix_reviewer_node(_after_fixer(state, fixed))

        (call,) = graph_env.skills.calls_for("fix_reviewer")
        assert call["payload"]["html"] == ORIGINAL, "the fix reviewer judges the restored original"
        (row,) = graph_env.rows()
        assert row.html == ORIGINAL
        assert row.scripts == ORIG_SCRIPTS
        assert row.speaker_notes == ORIG_NOTES
        assert row.talk_track == ORIG_TALK
        assert _record(row)["verdict"] == "surfaced"
        assert _persisted(row) == [("overflow", FINDING_MSG, "open")]
        assert [f.status for f in updates["findings"]] == ["open"]

    def test_a_fooled_fix_reviewer_still_cannot_land_a_discarded_candidate(self, graph_env):
        """C24: the whole original, not just its html, replaces the candidate, so
        even a fix reviewer that passes it lands the user's slide as it was, and
        no "I also fixed this" notice describes a change that never shipped."""
        entry = _entry()
        entry["payload"]["edit_instruction"] = "Make the title shorter."
        _, state, fixed = _run_fixer(graph_env, _fixer_answer(FILL_CHANGED), entry=entry)
        graph_env.skills.set("fix_reviewer", lambda payload: review_out(payload["position"]))

        fix_reviewer_node(_after_fixer(state, fixed))

        (row,) = graph_env.rows()
        assert row.html == ORIGINAL
        assert row.scripts == ORIG_SCRIPTS
        assert row.speaker_notes == ORIG_NOTES
        assert row.talk_track == ORIG_TALK
        notices = [m.get("content") or "" for m in graph_env.messages()]
        assert not [n for n in notices if "SUMMARYSENTINEL" in n]

    @pytest.mark.parametrize("candidate", list(DISCARDED.values()), ids=list(DISCARDED))
    def test_a_candidate_that_changed_a_hand_edit_becomes_the_whole_original(
        self, graph_env, candidate, caplog
    ):
        with caplog.at_level(logging.WARNING, logger=NODES_LOGGER):
            entry, _, updates = _run_fixer(graph_env, _fixer_answer(candidate))

        assert set(updates) == {"fix_target", "fixed", "fix_map"}
        assert updates["fix_target"] == 0
        assert updates["fixed"]["vals"][0] == _the_whole_original(entry)
        assert updates["fix_map"]["vals"][0] == {**entry, "in_flight": True}
        assert len(_guard_records(caplog)) == 1

    def test_a_fix_that_invents_a_hand_edit_on_a_slide_with_none_is_discarded(
        self, graph_env
    ):
        invented = _slide(
            callout=SHORT_CALLOUT,
            card2=None,
            box=None,
            h2='<h2 class="ad-title" style="max-width: 600px" data-tellr-hand="max-width">',
        )

        entry, _, updates = _run_fixer(
            graph_env, _fixer_answer(invented), entry=_entry(original=PLAIN_ORIGINAL)
        )

        assert updates["fixed"]["vals"][0] == _the_whole_original(entry)

    @pytest.mark.parametrize(
        "original, candidate", list(KEPT_CASES.values()), ids=list(KEPT_CASES)
    )
    def test_a_fix_that_keeps_every_hand_edit_goes_on_exactly_as_today(
        self, graph_env, original, candidate, caplog
    ):
        with caplog.at_level(logging.WARNING, logger=NODES_LOGGER):
            entry, _, updates = _run_fixer(
                graph_env,
                _fixer_answer(candidate, asides=False),
                entry=_entry(original=original),
            )

        assert updates["fixed"]["vals"][0] == {
            "html": candidate,
            "scripts": CAND_SCRIPTS,
            "speaker_notes": None,
            "talk_track": None,
            "changed": True,
            "change_summary": SUMMARY,
        }
        assert updates["fix_map"]["vals"][0] == {**entry, "in_flight": True}
        assert _guard_records(caplog) == []

    def test_a_kept_fix_carries_its_own_notes_and_talk_track(self, graph_env):
        _, state, fixed = _run_fixer(graph_env, _fixer_answer(KEPT))

        landed = fixed["fixed"]["vals"][0]
        assert SHORT_CALLOUT in landed["html"]
        assert "ORIGSENTINEL" not in landed["html"]
        assert "<aside" not in landed["html"]
        assert (landed["speaker_notes"], landed["talk_track"]) == (FIX_NOTES, FIX_TALK)
        assert (landed["scripts"], landed["changed"], landed["change_summary"]) == (
            CAND_SCRIPTS,
            True,
            SUMMARY,
        )

        graph_env.skills.set("fix_reviewer", _honest_fix_reviewer)
        fix_reviewer_node(_after_fixer(state, fixed))
        (row,) = graph_env.rows()
        assert row.html == landed["html"]
        assert (row.speaker_notes, row.talk_track) == (FIX_NOTES, FIX_TALK)
        assert _persisted(row) == [("overflow", FINDING_MSG, "fixed")]

    def test_the_guard_judges_the_html_that_would_land_after_the_safety_retry(
        self, graph_env
    ):
        """The first answer keeps the hand edits but is unsafe; the retry is safe
        and recolours the hand fill.  The retry is what would land, so it is what
        the guard judges."""

        def answer(payload):
            if payload.get("corrective_instruction"):
                html = _swap(FILL_CHANGED, FOOTER, ASIDES + FOOTER)
            else:
                html = _swap(KEPT, FOOTER, "<img src='https://evil.example/x.png'>" + FOOTER)
            return FixerOutput(
                position=payload["position"],
                html=html,
                scripts=CAND_SCRIPTS,
                changed=True,
                change_summary=SUMMARY,
            )

        entry, _, updates = _run_fixer(graph_env, answer)

        assert len(graph_env.skills.calls_for("fixer")) == 2, "the safety retry ran"
        assert updates["fixed"]["vals"][0] == _the_whole_original(entry)

    def test_the_guard_judges_the_html_after_its_literal_escapes_are_stripped(
        self, graph_env
    ):
        """A literal ``\\n`` between two tags inside the hand-made box is stripped
        before the slide lands, so it is no change to the box."""
        escaped = _slide(
            callout=SHORT_CALLOUT, box=_swap(BOX_HAND, "</p><p>", "</p>\\n<p>")
        )

        _, _, updates = _run_fixer(graph_env, _fixer_answer(escaped, asides=False))

        landed = updates["fixed"]["vals"][0]
        assert landed["html"] == KEPT
        assert (landed["changed"], landed["change_summary"]) == (True, SUMMARY)

    def test_the_guard_logs_one_warning_naming_the_position_and_no_slide_content(
        self, graph_env, caplog
    ):
        entry = _entry(7)
        hand = finding("rogue_colour", slide_index=7, message=HAND_ROGUE_MSG)
        entry["findings"].append(hand.model_dump())

        with caplog.at_level(logging.DEBUG, logger=NODES_LOGGER):
            _run_fixer(graph_env, _fixer_answer(FILL_CHANGED), position=7, entry=entry)

        records = _guard_records(caplog)
        assert len(records) == 1, f"expected one hand_edit_guard warning, got {len(records)}"
        record = records[0]
        assert record.levelno == logging.WARNING
        message = record.getMessage()
        assert re.search(r"(?<!\d)7(?!\d)", message), "the warning names the position"
        standard = set(logging.LogRecord("", 0, "", 0, "", (), None).__dict__) | {
            "message",
            "asctime",
        }
        extras = {k: v for k, v in record.__dict__.items() if k not in standard}
        blob = " ".join(
            [message, repr(record.args), repr(extras), repr(record.exc_info), str(record.exc_text)]
        )
        for secret in (
            "ORIGSENTINEL",
            "CANDSENTINEL",
            "HANDMADESENTINEL",
            "ORIGSCRIPTSENTINEL",
            "CANDSCRIPTSENTINEL",
            "NOTESENTINEL",
            "TALKSENTINEL",
            "FINDINGSENTINEL",
            "HANDSENTINEL",
            "SUMMARYSENTINEL",
            "#ff0000",
            "#e8eeed",
            "ad-card",
            "Owner note",
            "<div",
        ):
            assert secret not in blob, f"the guard's warning carries {secret!r}"


# ===========================================================================
# fix_reviewer_node (T10, C23)
# ===========================================================================

ROGUE_ORIGINAL = _slide(eyebrow='<p class="ad-eyebrow" style="color: #00ff00">')
ROGUE_FIXED = _slide()
REAL_ROGUE_MSG = "The eyebrow's text colour #00ff00 is outside the palette."


class TestFixReviewer:
    def _review_fix_and_re_review(self, env, re_review):
        """Build review (hand-edit rogue_colour first, then a real one) -> fixer
        (which clears the real one and keeps the hand fill) -> fix review."""
        env.skills.set(
            "build_reviewer",
            review_out(
                0,
                [
                    finding("rogue_colour", message=HAND_ROGUE_MSG),
                    finding("rogue_colour", message=REAL_ROGUE_MSG),
                ],
            ),
        )
        reviewed = build_reviewer_node(
            _branch_payload(env, 0, html=ROGUE_ORIGINAL, scripts=ORIG_SCRIPTS)
        )
        entry = reviewed["fix_map"]["vals"][0]
        state = _fix_state(env, {0: entry})
        env.skills.set("fixer", _fixer_answer(ROGUE_FIXED, asides=False))
        fixed = fixer_node(state)
        assert fixed["fixed"]["vals"][0]["html"] == ROGUE_FIXED, "the fix kept the hand edits"
        env.skills.set("fix_reviewer", re_review)
        updates = fix_reviewer_node(_after_fixer(state, fixed))
        (row,) = env.rows()
        return updates, row

    @staticmethod
    def _hand_fill_still_reported(payload):
        return review_out(
            payload["position"], [finding("rogue_colour", message=HAND_ROGUE_MSG)]
        )

    def test_a_hand_edit_finding_of_the_same_criterion_does_not_keep_a_real_fix_from_winning(
        self, graph_env
    ):
        _, row = self._review_fix_and_re_review(graph_env, self._hand_fill_still_reported)

        assert row.html == ROGUE_FIXED
        assert _record(row)["verdict"] == "fixed"

    def test_a_winning_fix_never_marks_a_hand_edit_finding_fixed(self, graph_env):
        updates, row = self._review_fix_and_re_review(
            graph_env, self._hand_fill_still_reported
        )

        assert _persisted(row) == [
            ("rogue_colour", HAND_ROGUE_MSG, "open"),
            ("rogue_colour", REAL_ROGUE_MSG, "fixed"),
        ]
        assert [(f.message, f.status) for f in updates["findings"]] == [
            (HAND_ROGUE_MSG, "open"),
            (REAL_ROGUE_MSG, "fixed"),
        ]

    def test_only_the_fixed_criterions_real_findings_keep_the_original(self, graph_env):
        """T10 changes nothing else in the node: a re-review finding of another
        criterion does not decide the fix, as it does not today."""

        def hand_fill_and_another_criterion(payload):
            return review_out(
                payload["position"],
                [
                    finding("rogue_colour", message=HAND_ROGUE_MSG),
                    finding("contrast_failure", message="The footer text is faint."),
                ],
            )

        _, row = self._review_fix_and_re_review(graph_env, hand_fill_and_another_criterion)

        assert row.html == ROGUE_FIXED
        assert _record(row)["verdict"] == "fixed"

    def test_a_real_finding_the_fix_did_not_clear_still_keeps_the_original(self, graph_env):
        def both_still_there(payload):
            return review_out(
                payload["position"],
                [
                    finding("rogue_colour", message=HAND_ROGUE_MSG),
                    finding("rogue_colour", message=REAL_ROGUE_MSG),
                ],
            )

        _, row = self._review_fix_and_re_review(graph_env, both_still_there)

        assert row.html == ROGUE_ORIGINAL
        assert _record(row)["verdict"] == "surfaced"
        assert [status for _, _, status in _persisted(row)] == ["open", "open"]

    @pytest.mark.parametrize("message", NEAR_MISSES)
    def test_a_message_that_only_resembles_the_prefix_still_counts_as_open(
        self, graph_env, message
    ):
        def near_miss(payload):
            return review_out(payload["position"], [finding("rogue_colour", message=message)])

        _, row = self._review_fix_and_re_review(graph_env, near_miss)

        assert row.html == ROGUE_ORIGINAL
        assert _record(row)["verdict"] == "surfaced"


# ===========================================================================
# rereview_committed_slides and the revise instruction (T9, C23)
# ===========================================================================


def _brand() -> dict:
    return {
        "resolved_style": "STUB STYLE PROSE",
        "deterministic_css": "",
        "design_system_active": False,
        "template_layout_html": "",
    }


def _rereview(env, findings_by_position: dict) -> dict:
    env.seed_slides([PLAIN_ORIGINAL, ORIGINAL, ORIGINAL])
    env.skills.set(
        "build_reviewer",
        lambda payload: review_out(
            payload["position"], findings_by_position.get(payload["position"], [])
        ),
    )
    return rereview_committed_slides(env.session_id, make_spec((0, 1, 2)), _brand(), 1)


class TestRereview:
    def test_rereview_never_counts_a_hand_edit_finding_as_failing(self, graph_env):
        """Both arms of the failing test: an objective criterion (rogue_colour)
        and the one subjective criterion that fails a slide (brief_not_delivered)."""
        verdicts = _rereview(
            graph_env,
            {
                1: [finding("rogue_colour", slide_index=1, message=HAND_ROGUE_MSG)],
                2: [finding("brief_not_delivered", slide_index=2, message=HAND_BRIEF_MSG)],
            },
        )

        assert verdicts["reviewed"] == {0, 1, 2}
        assert verdicts["failing"] == set()
        assert verdicts["surfaced"] == [
            {
                "position": 1,
                "criterion": "rogue_colour",
                "message": HAND_ROGUE_MSG,
                "objective": True,
            },
            {
                "position": 2,
                "criterion": "brief_not_delivered",
                "message": HAND_BRIEF_MSG,
                "objective": False,
            },
        ]

    @pytest.mark.parametrize(
        "criterion, message",
        [
            ("overflow", HAND_SPILL_MSG),
            ("rogue_colour", HAND_ROGUE_MSG),
            ("brief_not_delivered", HAND_BRIEF_MSG),
        ],
        ids=["objective-arm-overflow", "objective-arm-rogue-colour", "failing-criteria-arm"],
    )
    def test_each_arm_of_the_failing_test_skips_a_hand_edit_finding(
        self, graph_env, criterion, message
    ):
        verdicts = _rereview(graph_env, {1: [finding(criterion, slide_index=1, message=message)]})

        assert verdicts["failing"] == set()
        assert [item["message"] for item in verdicts["surfaced"]] == [message]

    def test_a_real_finding_beside_a_hand_edit_one_still_fails_the_slide(self, graph_env):
        verdicts = _rereview(
            graph_env,
            {
                1: [
                    finding("rogue_colour", slide_index=1, message=HAND_ROGUE_MSG),
                    finding("overflow", slide_index=1, message=FINDING_MSG),
                ],
                2: [finding("brief_not_delivered", slide_index=2, message="Off brief.")],
            },
        )

        assert verdicts["failing"] == {1, 2}

    @pytest.mark.parametrize("message", NEAR_MISSES)
    def test_a_message_that_only_resembles_the_prefix_still_fails_the_slide(
        self, graph_env, message
    ):
        verdicts = _rereview(
            graph_env, {1: [finding("rogue_colour", slide_index=1, message=message)]}
        )

        assert verdicts["failing"] == {1}


class TestReviseInstruction:
    def test_a_hand_edit_message_never_reaches_a_revise_instruction(self, graph_env):
        verdicts = _rereview(
            graph_env,
            {
                1: [
                    finding("rogue_colour", slide_index=1, message=HAND_ROGUE_MSG),
                    finding("overflow", slide_index=1, message="Text spills out of the callout."),
                    finding("brief_not_delivered", slide_index=1, message=HAND_BRIEF_MSG),
                    finding("brief_not_delivered", slide_index=1, message="Off brief."),
                ],
                2: [finding("rogue_colour", slide_index=2, message=HAND_ROGUE_MSG)],
            },
        )

        instructions = _review_edit_instructions(verdicts, set())

        assert instructions == {
            1: _REVIEW_EDIT_INSTRUCTION_PREFIX + "Text spills out of the callout.; Off brief."
        }
        assert verdicts["failing"] == {1}

    def test_a_failing_slide_keeps_its_other_messages_in_order(self):
        def item(position, criterion, message):
            return {
                "position": position,
                "criterion": criterion,
                "message": message,
                "objective": criterion != "brief_not_delivered",
            }

        verdicts = {
            "failing": {0, 2},
            "placeheld": set(),
            "surfaced": [
                item(0, "rogue_colour", HAND + "x"),
                item(0, "overflow", "keep a"),
                item(0, "rogue_colour", NEAR_MISSES[0]),
                item(2, "overflow", "keep b"),
                item(2, "brief_not_delivered", HAND + "y"),
                item(2, "brief_not_delivered", "keep c"),
            ],
        }

        assert _review_edit_instructions(verdicts, set()) == {
            0: _REVIEW_EDIT_INSTRUCTION_PREFIX + "keep a; " + NEAR_MISSES[0],
            2: _REVIEW_EDIT_INSTRUCTION_PREFIX + "keep b; keep c",
        }


# ===========================================================================
# slide_pipeline_node: the same rules end to end, through one slide's chain
# ===========================================================================


class TestSlidePipeline:
    def test_a_slide_whose_only_objective_finding_is_a_hand_edit_never_reaches_the_fixer(
        self, graph_env
    ):
        graph_env.skills.set(
            "builder", lambda payload: builder_out(payload, html=ORIGINAL, scripts=ORIG_SCRIPTS)
        )
        graph_env.skills.set(
            "build_reviewer",
            lambda payload: review_out(
                payload["position"], [finding("rogue_colour", message=HAND_ROGUE_MSG)]
            ),
        )
        graph_env.skills.set("fixer", _fixer_answer(FILL_CHANGED))
        graph_env.skills.set("fix_reviewer", lambda payload: review_out(payload["position"]))

        slide_pipeline_node(_branch_payload(graph_env, 0))

        assert graph_env.skills.calls_for("fixer") == []
        (row,) = graph_env.rows()
        assert row.html == ORIGINAL
        assert _persisted(row) == [("rogue_colour", HAND_ROGUE_MSG, "open")]

    def test_the_pipeline_lands_the_built_slide_when_its_fix_changes_a_hand_edit(
        self, graph_env
    ):
        graph_env.skills.set(
            "builder", lambda payload: builder_out(payload, html=ORIGINAL, scripts=ORIG_SCRIPTS)
        )
        graph_env.skills.set("build_reviewer", _honest_fix_reviewer)
        graph_env.skills.set("fixer", _fixer_answer(FILL_CHANGED))
        graph_env.skills.set("fix_reviewer", _honest_fix_reviewer)

        slide_pipeline_node(_branch_payload(graph_env, 0))

        assert len(graph_env.skills.calls_for("fixer")) == 1
        (call,) = graph_env.skills.calls_for("fix_reviewer")
        assert call["payload"]["html"] == ORIGINAL
        (row,) = graph_env.rows()
        assert row.html == ORIGINAL
        assert row.scripts == ORIG_SCRIPTS
        assert _persisted(row) == [("overflow", FINDING_MSG, "open")]
