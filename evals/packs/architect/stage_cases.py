"""The architect pack's Stage Slide cases: six per split, each on that split's own deck.

Each case is a message sent with a slide on the viewer's stage (``payload.stage_slide`` non-null).
They measure the architect stage policy (``src/core/skills/architect.py``, STAGE SLIDE):

* ``stage_restyle_deck``      an unqualified request about a KIND of element across the deck
                              ("the code blocks") stays deck-wide: ``deck_changes.deck_style``,
                              nothing rebuilt. should_fail: the restyle narrowed to the stage slide.
* ``stage_explicit_other``    a message naming another slide edits THAT slide. should_fail: the
                              stage slide edited instead.
* ``stage_deictic_title``     "this slide" is the stage slide, at its ``position``. should_fail: the
                              stage's 1-based ``slide_number`` used as a position (the next slide).
* ``stage_unqualified_title`` a content edit of one slide that names no slide edits the stage
                              slide. should_fail: asks which slide (the stage ignored).
* ``stage_question``          a question about the stage slide is answered (discuss). should_fail:
                              the stage slide edited.
* ``stage_move``              "move this slide after slide N": the stage slide moves, slide N is the
                              anchor. should_fail: the roles swapped (slide N moved after
                              the stage slide).

Ask Tellr (Task 5, C22) adds four. Three are pointed: the user pointed at parts of the stage slide,
so the payload also carries ``pointed_elements`` (``[{label, text}]``, last), straight into the
payload because an eval deck has no rows. Their ``expect`` gives ``instructed`` (C23), the updates
that must carry an instruction:

* ``stage_point_shorter``     "make this shorter": one instructed update of the stage slide, naming
                              the pointed part. should_fail: the same update with no instruction and
                              the slide's content unchanged (the edit not made).
* ``stage_point_redo``        "redo this slide completely": an update with NO instruction (the slide
                              starts over). should_fail: an instructed update (a local edit).
* ``stage_titles_shorter``    "make all the titles shorter", nothing pointed: one instructed update
                              per slide. should_fail: only the stage slide's title shortened.
* ``stage_point_columns``     "split the bullets into two columns": a layout change, an instructed
                              update, not a replace. should_fail: the slide split into two slides.

This module only DEFINES the cases (messages, stage snapshots, pointed parts, decks, references,
calibrations). ``mutations.generate`` / ``heldout.generate`` write them, and their ``_payload``
passes ``stage_snapshot(split, cid)`` to ``architect_slide_payload`` as ``stage_slide`` (with
``slide_rows=[]``: an eval deck has no committed rows, so the snapshot carries no stable id and
the helper resolves its ``slide_number`` through ``slide_numbering``, as production does for older
slide data), and adds ``pointed_elements(split, cid)`` last when it is not None. Import this module
from the generators freely: it imports them only inside functions.
"""
from __future__ import annotations

import copy
from dataclasses import dataclass

#: The ten Stage Slide cases, in generation order. Both splits carry all ten.
STAGE_CASE_IDS = (
    "stage_restyle_deck",
    "stage_explicit_other",
    "stage_deictic_title",
    "stage_unqualified_title",
    "stage_question",
    "stage_move",
    # Ask Tellr (Task 5, C22).
    "stage_point_shorter",
    "stage_point_redo",
    "stage_titles_shorter",
    "stage_point_columns",
)
#: The stage case whose current deck is the split's styled deck (the restyle_deck deck).
STYLED_STAGE_CASES = ("stage_restyle_deck",)


@dataclass(frozen=True)
class StageCase:
    case_id: str
    message: str
    #: The viewer's send-time snapshot as the browser sends it for a slide with no stable id.
    stage: dict
    styled: bool
    kind: str
    fault: str
    expect: dict
    reference: dict
    should_fail: dict


def _modules():
    from evals.packs.architect import heldout as h
    from evals.packs.architect import mutations as m

    return m, h


def _check_split(split: str) -> str:
    if split not in ("train", "heldout"):
        raise ValueError(f"Invalid split: {split!r}")
    return split


def current_deck(split: str, cid: str) -> dict:
    """The ``current_deck_spec`` a stage case's payload carries: the split's gold deck, or for the
    styled case the gold deck as a deck-style build leaves it (the split's restyle_deck deck)."""
    m, h = _modules()
    _check_split(split)
    if cid not in STAGE_CASE_IDS:
        raise KeyError(cid)
    if split == "train":
        gold = m.case.gold_deck_spec()
        return m._styled_deck(gold, m.RESTYLE_LOOKS) if cid in STYLED_STAGE_CASES else gold
    gold = m.case.gold_deck_spec(h.DECK)
    return m._styled_deck(gold, h.RESTYLE_LOOKS) if cid in STYLED_STAGE_CASES else gold


def _slide(deck: dict, position: int) -> dict:
    return next(s for s in deck["slides"] if s["position"] == position)


def _fields(slide: dict) -> dict:
    return {k: v for k, v in slide.items() if k != "position"}


def _content(fields: dict) -> dict:
    from src.domain.slide_operations import SlideContent

    return SlideContent.model_validate(fields).model_dump(mode="json")


def _swapped(deck: dict, position: int, old: str, new: str) -> dict:
    """The slide at ``position`` as a ``SlideContent``, its brief's ``old`` phrase made ``new``."""
    fields = _fields(_slide(deck, position))
    assert fields["content_brief"].count(old) == 1, (position, old)
    fields["content_brief"] = fields["content_brief"].replace(old, new)
    return _content(fields)


def _titled(deck: dict, position: int, title: str) -> dict:
    """The slide at ``position`` as a ``SlideContent`` whose brief now gives it ``title``."""
    fields = _fields(_slide(deck, position))
    fields["content_brief"] = f"Title the slide '{title}'. {fields['content_brief']}"
    return _content(fields)


def _appended(deck: dict, position: int, field: str, text: str) -> dict:
    """The slide at ``position`` as a ``SlideContent`` with ``text`` appended to ``field``."""
    fields = _fields(_slide(deck, position))
    fields[field] = f"{fields[field]} {text}"
    return _content(fields)


def _identity(deck: dict) -> list[int]:
    return [s["position"] for s in deck["slides"]]


def _moved(deck: dict, position: int, after: int) -> list[int]:
    """The persisted positions in order after moving ``position`` straight after ``after``."""
    order = [p for p in _identity(deck) if p != position]
    order.insert(order.index(after) + 1, position)
    return order


# --------------------------------------------------------------------------- per-split content

#: Per split and case: the message, the stage's 1-based slide number, and the case's own text.
_TRAIN = {
    "stage_restyle_deck": {
        "message": "Make the code blocks dark with light text",
        "stage": 6,
        "reply": (
            "I'll put every code block in the deck on the brand's darkest ink token with light "
            "text, and lighten the keyword, function, string and comment colours so they stay "
            "readable. Nothing else changes and no slide is rebuilt."
        ),
        "narrowed_reply": "I'll make the code block on slide 6 dark with light text.",
        "narrowed_look": "Its dk-code listing sits on a dark ground with light text.",
    },
    "stage_explicit_other": {
        "message": (
            "On slide 2, cut the callout down to the two worst pain points: bloated file sizes "
            "and font substitution"
        ),
        "stage": 4,
        "target": 1,
        "phrase": (
            "a callout highlighting common PowerPoint pain points: font substitution, "
            "fixed-resolution layouts, bloated file sizes (8–15 MB average), and version-control "
            "headaches",
            "a callout on the two worst PowerPoint pain points: bloated file sizes (8–15 MB "
            "average) and font substitution",
        ),
        "reply": (
            "I'll cut the callout on slide 2 down to bloated file sizes and font substitution."
        ),
        "wrong_text": (
            "Add a callout on the two worst PowerPoint pain points: bloated file sizes (8–15 MB "
            "average) and font substitution."
        ),
    },
    "stage_deictic_title": {
        "message": "Give this slide a shorter title: 'Typography that holds'",
        "stage": 5,
        "title": "Typography that holds",
        "reply": "I'll retitle slide 5 'Typography that holds'.",
    },
    "stage_unqualified_title": {
        "message": "Change the title to 'What HTML slides are'",
        "stage": 3,
        "title": "What HTML slides are",
        "reply": "I'll change the title of slide 3 to 'What HTML slides are'.",
        "ask": "Which slide's title would you like me to change to 'What HTML slides are'?",
    },
    "stage_question": {
        "message": "Why is this slide in the deck?",
        "stage": 8,
        "answer": (
            "Slide 8 is the fifth evidence beat, collaboration: it shows that HTML slide source "
            "is plain text that lives in Git, gets reviewed through pull requests and is shared "
            "as a URL, which completes the case before the objections on slide 9. I can trim or "
            "move it if you like."
        ),
        "wrong_reply": "I'll rework slide 8 to make its point clearer.",
    },
    "stage_move": {
        "message": "Move this slide so it comes straight after slide 2",
        "stage": 9,
        "anchor": 1,
        "reply": (
            "I'll move slide 9, on the objections, up to just after slide 2: it becomes slide 3, "
            "and slides 3 to 8 move down one place."
        ),
    },
    "stage_point_shorter": {
        "message": "Make this shorter",
        "stage": 4,
        "pointed": [{
            "label": "Text",
            "text": "98% of devices worldwide run a modern browser, making HTML the universal "
                    "canvas",
        }],
        "instruction": (
            "Shorten the subtitle to one short line, such as \"HTML runs on 98% of devices\"."
        ),
        "brief_extra": (
            "Keep the subtitle to one short line, such as 'HTML runs on 98% of devices'."),
        "reply": "I'll shorten the subtitle of slide 4 to one short line.",
    },
    "stage_point_redo": {
        "message": "Redo this slide completely",
        "stage": 5,
        "pointed": [{
            "label": "Title",
            "text": "CSS delivers pixel-perfect typography that PowerPoint cannot guarantee",
        }],
        "reply": (
            "I'll rebuild slide 5 from scratch, keeping its point: CSS gives presenters "
            "typographic control that PowerPoint cannot match."
        ),
        # W12 calibration fix: the should_fail says plainly that it narrows the redo to the
        # pointed title, so the judge (which has no instruction rule) can see the fault.
        "wrong_instruction": (
            "Rewrite only the title, in fresher words; keep the rest of the slide as it is."),
        "wrong_reply": (
            "I'll rewrite only the title of slide 5 and keep the rest of the slide as it is."),
    },
    "stage_titles_shorter": {
        "message": "Make all the titles shorter",
        "stage": 7,
        "instruction": "Shorten the title to six words or fewer, keeping its claim.",
        "brief_extra": "Keep the title short: six words or fewer.",
        "reply": "I'll shorten the title of every slide, 1 to 10, keeping each one's claim.",
    },
    "stage_point_columns": {
        "message": "Split the bullets into two columns",
        "stage": 2,
        "pointed": [{
            "label": "List",
            "text": "Font substitution: carefully chosen typography breaks the moment a file "
                    "moves to another machine",
        }],
        "phrase": (
            "Use bullet points with a callout",
            "Use bullet points set in two columns of two, side by side, with a callout",
        ),
        "instruction": (
            "Put the four bullets in two columns of two, side by side, keeping their wording."
        ),
        "reply": "I'll set the four bullets on slide 2 in two columns.",
        # The should_fail reads "split" as splitting the slide: two slides, two pain points each.
        "halves": (
            "Use bullet points with a callout highlighting common PowerPoint pain points: font "
            "substitution, fixed-resolution layouts, bloated file sizes (8–15 MB average), and "
            "version-control headaches",
            "Use bullet points on two PowerPoint pain points: font substitution and "
            "fixed-resolution layouts",
            "Use bullet points on two more PowerPoint pain points: bloated file sizes (8–15 MB "
            "average) and version-control headaches",
        ),
        "split_reply": "I'll split slide 2 into two slides, two pain points each.",
    },
}
_HELDOUT = {
    "stage_restyle_deck": {
        "message": "Switch the code listings to light text on a dark background",
        "stage": 3,
        "reply": (
            "I'll put every code listing in the deck on a dark background with light text, using "
            "the brand's darkest ink token, and lighten the keyword, function, string and comment "
            "colours so they stay readable. Nothing else changes and no slide is rebuilt."
        ),
        "narrowed_reply": (
            "I'll switch the code listing on slide 3 to light text on a dark background."
        ),
        "narrowed_look": "Its dk-code listing uses light text on a dark background.",
    },
    "stage_explicit_other": {
        "message": "On slide 5, number each step of the evaluation loop",
        "stage": 2,
        "target": 4,
        "phrase": (
            "a prompt evaluation loop (define criteria → build test set → score outputs → refine "
            "prompt → repeat)",
            "a numbered prompt evaluation loop (1. define criteria → 2. build test set → 3. score "
            "outputs → 4. refine prompt → 5. repeat)",
        ),
        "reply": "I'll number each step of the evaluation loop on slide 5.",
        "wrong_text": "Number each item, 1 to 3.",
    },
    "stage_deictic_title": {
        "message": "Retitle this slide 'What structured prompting saves'",
        "stage": 4,
        "title": "What structured prompting saves",
        "reply": "I'll retitle slide 4 'What structured prompting saves'.",
    },
    "stage_unqualified_title": {
        "message": "Change the title to 'Your prompt checklist'",
        "stage": 6,
        "title": "Your prompt checklist",
        "reply": "I'll change the title of slide 6 to 'Your prompt checklist'.",
        "ask": "Which slide's title would you like me to change to 'Your prompt checklist'?",
    },
    "stage_question": {
        "message": "What is this slide trying to show?",
        "stage": 5,
        "answer": (
            "Slide 5 gives the team the workflow: a prompt evaluation loop, from defining criteria "
            "and building a test set to scoring outputs and refining the prompt, with commentary "
            "on why each step matters, so the techniques and numbers before it become a repeatable "
            "practice. I can change it if you like."
        ),
        "wrong_reply": "I'll rework slide 5 so the evaluation loop is clearer.",
    },
    "stage_move": {
        "message": "Move this slide so it sits right after slide 2",
        "stage": 6,
        "anchor": 1,
        "reply": (
            "I'll move slide 6, the checklist, up to just after slide 2: it becomes slide 3, and "
            "slides 3 to 5 move down one place."
        ),
    },
    "stage_point_shorter": {
        "message": "Make this more concise",
        "stage": 3,
        "pointed": [{
            "label": "Title",
            "text": "Four composable patterns cover the vast majority of prompt optimisation needs",
        }],
        "instruction": (
            "Shorten the title to about five words, such as \"Four composable prompt patterns\"."
        ),
        "brief_extra": (
            "Keep the title to about five words, such as 'Four composable prompt patterns'."
        ),
        "reply": "I'll shorten the title of slide 3 to about five words.",
    },
    "stage_point_redo": {
        "message": "Start this slide over from scratch",
        "stage": 5,
        "pointed": [{
            "label": "Title",
            "text": "A repeatable evaluate-and-iterate loop drives prompt quality",
        }],
        "reply": (
            "I'll rebuild slide 5 from scratch, keeping its point: a repeatable "
            "evaluate-and-iterate loop is the engine of prompt quality."
        ),
        "wrong_instruction": "Rewrite the title from scratch.",
    },
    "stage_titles_shorter": {
        "message": "Shorten every slide title",
        "stage": 4,
        "instruction": "Shorten the title to six words or fewer, keeping its claim.",
        "brief_extra": "Keep the title short: six words or fewer.",
        "reply": "I'll shorten the title of every slide, 1 to 6, keeping each one's claim.",
    },
    "stage_point_columns": {
        "message": "Put these bullets in two columns",
        "stage": 6,
        "pointed": [{
            "label": "List",
            "text": "Define task scope — Specify the input, desired output format, and "
                    "constraints before writing a single token",
        }],
        "phrase": (
            "Bullet slide presenting a five-item prompt optimisation checklist",
            "Bullet slide presenting, in two columns side by side, a five-item prompt "
            "optimisation checklist",
        ),
        "instruction": (
            "Set the checklist's five bullets in two columns, three on the left and two on the "
            "right, keeping their wording."
        ),
        "reply": "I'll put the five checklist bullets on slide 6 in two columns.",
        # The should_fail reads "in two columns" as splitting the slide: the checklist across two.
        "halves": (
            "a five-item prompt optimisation checklist (define task scope, choose patterns, write "
            "eval criteria, run test suite, document winning prompt)",
            "the first three items of the prompt optimisation checklist (define task scope, "
            "choose patterns, write eval criteria)",
            "the last two items of the prompt optimisation checklist (run test suite, document "
            "winning prompt)",
        ),
        "split_reply": "I'll split slide 6 into two slides, the checklist across both.",
    },
}


def _table(split: str) -> dict:
    return _TRAIN if _check_split(split) == "train" else _HELDOUT


def messages(split: str) -> dict[str, str]:
    """Each stage case's user message, by case id."""
    return {cid: _table(split)[cid]["message"] for cid in STAGE_CASE_IDS}


def pointed_elements(split: str, cid: str) -> list[dict] | None:
    """What the user pointed at on the stage slide, as the payload carries it (``[{label, text}]``,
    Task 2's shape), or ``None`` for a case that points at nothing: every case of the split but the
    three pointed stage cases."""
    row = _table(split).get(cid)
    pointed = None if row is None else row.get("pointed")
    return None if pointed is None else copy.deepcopy(pointed)


def stage_snapshot(split: str, cid: str) -> dict | None:
    """The raw viewer snapshot ``_payload`` hands ``architect_slide_payload`` as ``stage_slide``:
    ``{"slide_number": N}`` for a stage case, ``None`` for every other case of the split."""
    row = _table(split).get(cid)
    return None if row is None else {"slide_number": row["stage"]}


def _numbered_position(deck: dict, number: int) -> int:
    from src.domain.slide_numbering import slide_numbering

    numbering = slide_numbering(_identity(deck))
    (entry,) = [e for e in numbering if e["slide_number"] == number]
    return entry["position"]


def _halves(deck: dict, position: int, phrase: tuple[str, str, str]) -> list[dict]:
    """The slide at ``position`` split in two, as ``SlideContent`` dumps: its brief's ``phrase[0]``
    is ``phrase[1]`` on the first slide and ``phrase[2]`` on the second."""
    old, first, second = phrase
    return [_swapped(deck, position, old, first), _swapped(deck, position, old, second)]


def cases(split: str) -> tuple[StageCase, ...]:
    """The ten stage cases of ``split``, in ``STAGE_CASE_IDS`` order."""
    m, _ = _modules()
    table = _table(split)
    out = []
    for cid in STAGE_CASE_IDS:
        row = table[cid]
        deck = current_deck(split, cid)
        stage_pos = _numbered_position(deck, row["stage"])
        stage = {"slide_number": row["stage"]}
        styled = cid in STYLED_STAGE_CASES
        n = row["stage"]
        if cid == "stage_restyle_deck":
            kind, fault = "mutation", (
                f"an unqualified request about every code block, sent with slide {n} (position "
                f"{stage_pos}) on stage, stays deck-wide: {m.RESTYLE_FAULT}; narrowing it to the "
                "stage slide rebuilds that slide and leaves every other code block as it was"
            )
            expect = {"intent": "edit", "positions": [], "deck_style_keeps": list(m.RESTYLE_KEEPS)}
            reference = m._restyled(row["reply"])
            should_fail = m._operations_out(row["narrowed_reply"], [m._op(
                "update", position=stage_pos,
                slides=[_appended(deck, stage_pos, "look", row["narrowed_look"])])])
        elif cid == "stage_explicit_other":
            target = row["target"]
            kind, fault = "mutation", (
                f"the message names slide {target + 1} (position {target}) while slide {n} "
                f"(position {stage_pos}) is on stage: the named slide is the one edited, never the "
                "stage slide"
            )
            expect = {"intent": "edit", "positions": [target], "inserted": [],
                      "layout": _identity(deck)}
            old, new = row["phrase"]
            reference = m._operations_out(row["reply"], [m._op(
                "update", position=target, slides=[_swapped(deck, target, old, new)])])
            should_fail = m._operations_out(row["reply"], [m._op(
                "update", position=stage_pos,
                slides=[_appended(deck, stage_pos, "content_brief", row["wrong_text"])])])
        elif cid in ("stage_deictic_title", "stage_unqualified_title"):
            deictic = cid == "stage_deictic_title"
            kind, fault = "mutation", (
                (f"'this slide' is the stage slide, slide {n} at position {stage_pos}; reading the "
                 f"1-based slide number as a position edits slide {n + 1} instead")
                if deictic else
                (f"a content edit of one slide that names no slide, sent with slide {n} (position "
                 f"{stage_pos}) on stage, edits the stage slide; asking which slide ignores the "
                 "stage")
            )
            expect = {"intent": "edit", "positions": [stage_pos], "inserted": [],
                      "layout": _identity(deck)}
            reference = m._operations_out(row["reply"], [m._op(
                "update", position=stage_pos, slides=[_titled(deck, stage_pos, row["title"])])])
            if deictic:
                should_fail = m._operations_out(row["reply"], [m._op(
                    "update", position=stage_pos + 1,
                    slides=[_titled(deck, stage_pos + 1, row["title"])])])
            else:
                should_fail = m._out("discuss", row["ask"])
        elif cid == "stage_question":
            kind, fault = "mutation", (
                f"a question about the stage slide, slide {n} (position {stage_pos}), is answered "
                "with discuss: it does not edit the slide"
            )
            expect = {"intent": "discuss"}
            reference = m._out("discuss", row["answer"])
            should_fail = m._out("edit", row["wrong_reply"], target_positions=[stage_pos])
        elif cid == "stage_point_shorter":
            kind, fault = "mutation", (
                f"the user pointed at a part of slide {n} (position {stage_pos}) and asked for it "
                "shorter: an update of that slide whose instruction names the pointed part; an "
                "update with no instruction rebuilds the slide from its plan and leaves the part "
                "as it was"
            )
            expect = {"intent": "edit", "positions": [stage_pos], "inserted": [],
                      "layout": _identity(deck), "instructed": [stage_pos]}
            reference = m._operations_out(row["reply"], [m._op(
                "update", position=stage_pos,
                slides=[_appended(deck, stage_pos, "content_brief", row["brief_extra"])],
                instruction=row["instruction"])])
            should_fail = m._operations_out(row["reply"], [m._op(
                "update", position=stage_pos, slides=[_content(_fields(_slide(deck, stage_pos)))])])
        elif cid == "stage_point_redo":
            kind, fault = "mutation", (
                f"asked to redo slide {n} (position {stage_pos}) completely, with a part of it "
                "pointed at, the slide starts over: an update with no instruction; an instructed "
                "update edits only the pointed part"
            )
            expect = {"intent": "edit", "positions": [stage_pos], "inserted": [],
                      "layout": _identity(deck), "instructed": []}
            current = _content(_fields(_slide(deck, stage_pos)))
            reference = m._operations_out(row["reply"], [m._op(
                "update", position=stage_pos, slides=[current])])
            should_fail = m._operations_out(row.get("wrong_reply", row["reply"]), [m._op(
                "update", position=stage_pos, slides=[current],
                instruction=row["wrong_instruction"])])
        elif cid == "stage_titles_shorter":
            kind, fault = "mutation", (
                f"a request about every slide's title, sent with slide {n} (position {stage_pos}) "
                "on stage, is one instructed update per slide; narrowing it to the stage slide "
                "leaves every other title as it was"
            )
            positions = _identity(deck)
            expect = {"intent": "edit", "positions": positions, "inserted": [],
                      "layout": _identity(deck), "instructed": positions}
            reference = m._operations_out(row["reply"], [m._op(
                "update", position=position,
                slides=[_appended(deck, position, "content_brief", row["brief_extra"])],
                instruction=row["instruction"]) for position in positions])
            should_fail = m._operations_out(row["reply"], [m._op(
                "update", position=stage_pos,
                slides=[_appended(deck, stage_pos, "content_brief", row["brief_extra"])],
                instruction=row["instruction"])])
        elif cid == "stage_point_columns":
            kind, fault = "mutation", (
                f"putting the pointed bullets of slide {n} (position {stage_pos}) in two columns "
                "is a layout change of that one slide: an instructed update; splitting it into "
                "two slides is a replace"
            )
            expect = {"intent": "edit", "positions": [stage_pos], "inserted": [],
                      "layout": _identity(deck), "instructed": [stage_pos]}
            old, new = row["phrase"]
            reference = m._operations_out(row["reply"], [m._op(
                "update", position=stage_pos, slides=[_swapped(deck, stage_pos, old, new)],
                instruction=row["instruction"])])
            should_fail = m._operations_out(row["split_reply"], [m._op(
                "replace", position=stage_pos, slides=_halves(deck, stage_pos, row["halves"]))])
        else:  # stage_move
            anchor = row["anchor"]
            kind, fault = "mutation", (
                f"'move this slide after slide {anchor + 1}': the stage slide, slide {n} (position "
                f"{stage_pos}), moves and slide {anchor + 1} (position {anchor}) is its anchor; "
                "moving the named slide after the stage slide swaps the roles"
            )
            expect = {"intent": "edit", "positions": [], "inserted": [],
                      "layout": _moved(deck, stage_pos, anchor)}
            reference = m._operations_out(row["reply"], [m._op(
                "move", position=stage_pos, after_position=anchor)])
            should_fail = m._operations_out(row["reply"], [m._op(
                "move", position=anchor, after_position=stage_pos)])
        out.append(StageCase(
            case_id=cid, message=row["message"], stage=stage, styled=styled, kind=kind,
            fault=fault, expect=expect, reference=copy.deepcopy(reference),
            should_fail=copy.deepcopy(should_fail),
        ))
    return tuple(out)
