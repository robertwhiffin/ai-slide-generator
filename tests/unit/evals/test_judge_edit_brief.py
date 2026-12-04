"""Ask Tellr, Task 5, ruling W3: the judge sees the edit.

Today the builder judge's brief is ``slide_spec`` and ``resolved_data`` (plus ``deck_style`` when
there is one). It cannot tell an applied instruction from an unapplied one, so no pointed-edit
case could be calibrated. ``judge._brief_or_finding`` therefore adds:

* ``edit_instruction`` to the builder's brief when the payload has one;
* ``pointed_elements`` to the architect's brief when the payload has it.

The same rule as ``deck_style`` and ``stage_slide``: added only when the payload carries a
non-null value, so every case without the key keeps exactly its old brief. ``current_html`` and
``current_scripts`` do not join the brief.

The builder ``judge_prompt.md`` gains ONE fail bullet: when ``brief_or_finding`` carries
``edit_instruction``, fail a candidate that does not make the change the instruction asks for.
Nothing else in it changes, and the architect judge prompt is unchanged (hashes of the HEAD
files at 71e38859, copied by hand).

Offline; no model.
"""
from __future__ import annotations

import hashlib
import types

import pytest

import src.core.database  # noqa: F401  (break import cycle before src.services.*)
from evals.harness import case, judge
from evals.harness.case import Case

SPLITS = ("train", "heldout")
SPEC = {"position": 1, "title": "SPEC-SENTINEL", "purpose": "p"}
RD = {"synthesis": "RD-SENTINEL", "figures": [], "gaps": []}
STYLE = {"css": ".dk-code{}", "components": []}
INSTRUCTION = "Reword the title to 'A 30-year-old format holds us back'."
DECK = {"title": "DECK-SENTINEL", "slides": []}
STAGE = {"slide_number": 4, "position": 3}
POINTED = [{"label": "Title", "text": "CSS delivers pixel-perfect typography"}]

#: sha256 of the HEAD judge prompts (71e38859).
HEAD_BUILDER_JUDGE_PROMPT = "b845b10032666f3e9a92696715b751ded5d11ba622a753fb6f24db309b935cea"
HEAD_ARCHITECT_JUDGE_PROMPT = "bfbd708f5c212ecbce18e6c26e64c6d864ec7ce0894d70f7f7bebb6097b98d41"


def _case(agent_key: str, payload: dict) -> Case:
    return Case(case_id="c", agent_key=agent_key, kind="positive", design_system_active=True,
                fault="", payload=payload, reference={}, expect={})


def _brief(agent_key: str, payload: dict):
    return judge.judge_payload(
        _case(agent_key, payload), types.SimpleNamespace(structured={}), None)["brief_or_finding"]


def _edit_payload(**extra) -> dict:
    return {"position": 1, "slide_spec": SPEC, "resolved_data": RD, "section_css": ".slide{}",
            "current_html": "<section>HTML-SENTINEL</section>", "current_scripts": "JS-SENTINEL",
            "edit_instruction": INSTRUCTION, **extra}


# =========================================================================== the builder

def test_an_edit_instruction_reaches_the_builder_judge():
    assert _brief("builder", _edit_payload()) == {
        "slide_spec": SPEC, "resolved_data": RD, "edit_instruction": INSTRUCTION}


def test_an_edit_on_a_deck_style_shows_both():
    assert _brief("builder", _edit_payload(deck_style=STYLE)) == {
        "slide_spec": SPEC, "resolved_data": RD, "deck_style": STYLE,
        "edit_instruction": INSTRUCTION}


@pytest.mark.parametrize("payload", [
    {"position": 1, "slide_spec": SPEC, "resolved_data": RD},
    {"position": 1, "slide_spec": SPEC, "resolved_data": RD, "edit_instruction": None},
], ids=["absent", "null"])
def test_no_edit_instruction_leaves_the_builder_brief_exactly_as_it_was(payload):
    assert _brief("builder", payload) == {"slide_spec": SPEC, "resolved_data": RD}


@pytest.mark.parametrize("split", SPLITS)
def test_every_committed_builder_case_without_an_instruction_keeps_its_brief(split):
    cases = [c for c in case.load_cases("builder", **case.split_kwargs(split))
             if c.payload.get("edit_instruction") is None]
    assert cases
    for c in cases:
        want = {"slide_spec": c.payload.get("slide_spec"),
                "resolved_data": c.payload.get("resolved_data")}
        if c.payload.get("deck_style") is not None:
            want["deck_style"] = c.payload["deck_style"]
        assert judge._brief_or_finding(c) == want, c.case_id


@pytest.mark.parametrize("split", SPLITS)
def test_every_committed_builder_edit_case_shows_its_instruction(split):
    edits = [c for c in case.load_cases("builder", **case.split_kwargs(split))
             if c.payload.get("edit_instruction")]
    assert edits, f"{split}: no committed builder case carries an edit_instruction yet"
    for c in edits:
        brief = judge._brief_or_finding(c)
        assert brief["edit_instruction"] == c.payload["edit_instruction"], c.case_id
        assert "current_html" not in brief and "current_scripts" not in brief, c.case_id


# =========================================================================== the architect

def test_pointed_elements_reach_the_architect_judge():
    payload = {"message": "Make this shorter", "current_deck_spec": DECK, "stage_slide": STAGE,
               "pointed_elements": POINTED}
    assert _brief("architect", payload) == payload


@pytest.mark.parametrize("payload", [
    {"message": "m", "current_deck_spec": DECK, "stage_slide": STAGE},
    {"message": "m", "current_deck_spec": DECK, "stage_slide": STAGE, "pointed_elements": None},
], ids=["absent", "null"])
def test_no_pointed_elements_leaves_the_architect_brief_exactly_as_it_was(payload):
    assert _brief("architect", payload) == {
        "message": "m", "current_deck_spec": DECK, "stage_slide": STAGE}


@pytest.mark.parametrize("split", SPLITS)
def test_every_committed_pointed_case_shows_its_pointed_elements(split):
    pointed = [c for c in case.load_cases("architect", **case.split_kwargs(split))
               if c.payload.get("pointed_elements") is not None]
    assert pointed, f"{split}: no committed architect case carries pointed_elements yet"
    for c in pointed:
        assert judge._brief_or_finding(c)["pointed_elements"] == c.payload["pointed_elements"]


# =========================================================================== the judge prompts

def _sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def _edit_lines(text: str) -> list[str]:
    return [line for line in text.splitlines(keepends=True) if "edit_instruction" in line]


def test_the_builder_judge_prompt_fails_a_candidate_that_does_not_make_the_change():
    text = judge.judge_prompt("builder")
    lines = _edit_lines(text)
    assert len(lines) == 1, f"expected ONE line naming edit_instruction, found {len(lines)}"
    (line,) = lines
    assert line.startswith("- "), f"the rule is not a bullet: {line!r}"
    fail_list = text.index("Fail if any of these holds:")
    assert text.index("Answer with the verdict") > text.index(line) > fail_list, (
        "the edit rule is not in the fail list")
    assert "brief_or_finding" in line and "does not make the change" in line.lower(), line


def test_nothing_else_in_the_builder_judge_prompt_changes():
    text = judge.judge_prompt("builder")
    rest = "".join(line for line in text.splitlines(keepends=True)
                   if "edit_instruction" not in line)
    assert _sha(rest) == HEAD_BUILDER_JUDGE_PROMPT


def test_the_architect_judge_prompt_is_unchanged():
    assert _sha(judge.judge_prompt("architect")) == HEAD_ARCHITECT_JUDGE_PROMPT
