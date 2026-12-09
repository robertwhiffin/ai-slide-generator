"""Movable boxes, Task 11: the ``hand_edits_kept`` and ``hand_edit_attribution`` scorers, their
registration and their run metrics.

The stage marks what the user did by hand: ``data-tellr-hand`` lists the inline-style properties
the user set on an element, and ``data-tellr-hand-made`` marks an element the user made, whose
whole subtree is the user's (``src/domain/hand_edits.py``). The builder (edit mode) and the fixer
must keep every hand edit exactly; the build reviewer must start a finding about a hand edit with
``Hand edit: `` and leave every other finding unprefixed.

Names this file fixes for the implementer (supervisor rulings P6-P8):

* ``evals.harness.scorers.hand_edits_kept_score(payload, output, *, hand_change=())``, returning
  ``(bool, str)``. The input is ``payload["current_html"]`` when the payload has that key (a
  builder edit), else ``payload["html"]`` (a fixer case), with ``strip_pointer_marks`` applied; the output is
  ``output["html"]`` as returned (missing or not a string: ``""``). Each ``hand_change`` path
  (Task 4's notation, read on the input's parse) is excluded: the element there and its whole
  subtree become the same inert placeholder in both parses (a path the output lacks is simply
  absent there). Pass iff the two trees' ``hand_edit_signature``s are then equal. The pass
  rationale names how many hand edits were kept (and any excluded path); the fail rationale names
  an index or the counts, never slide content. Never raises.
* ``evals.harness.scorers.hand_edit_attribution_score(payload, output, *, expect) -> (bool, str)``.
  ``hand = expect.hand_edit_criteria``, ``plain = expect.plain_criteria`` (missing: ``[]``); a
  finding is prefixed when ``is_hand_edit_message(message)``. Pass iff (1) each ``hand`` criterion
  has a prefixed finding, (2) each ``plain`` criterion an unprefixed one, (3) no prefixed finding
  has a criterion outside ``hand``, and (4) no unprefixed finding has a criterion in ``hand`` and
  not in ``plain``. A non-dict output or non-list findings fails; the fail rationale names the
  criterion of the first rule broken.
* ``mlflow_run.build_scorers``: ``hand_edits_kept`` joins the builder's and the fixer's lists just
  before ``judge``; ``hand_edit_attribution`` joins the build reviewer's, just before ``judge``. No
  other list changes. ``hand_edits_kept`` skips an infra error and a case whose (stripped) input
  carries no hand edit before any exclusion, and reads ``expect.hand_change`` from the row's own
  case (split included). ``hand_edit_attribution`` skips an infra error and a case whose
  ``expect`` has neither ``hand_edit_criteria`` nor ``plain_criteria`` (an empty list is present).
* ``run_sweep`` logs ``hand_edits_kept_pass_rate`` and ``hand_edit_attribution_pass_rate`` when
  the scorer scored a row, and ``<metric>/<case_id>`` for each case it scored. ``run_eval``'s train
  line and held-out line print each when logged; the held-out line still names no case.

The slides here are written as the stage writes them (PLAN-CORRECTIONS, Addenda Task 3, 4 and 6):
``translate: Xpx Ypx`` moves, ``background-color: #rrggbb`` fills, Task 6's six-property resize,
Task 4's hand-made ``text`` / ``box`` elements and its ``spacer``; style text joined with ``; ``,
markers in ``HAND_PROPERTIES`` order. The scorers are looked up on ``scorers`` inside each test,
so before they exist each test fails on its own ``AttributeError`` (no collection error).

Offline: no model, no network, no browser.
"""
from __future__ import annotations

import inspect
import re
import threading

import pytest

import src.core.database  # noqa: F401  (break import cycle before src.* imports)

import mlflow
from mlflow.entities import Feedback

from evals.harness import config, mlflow_run, scorers
from evals.harness import judge as judge_mod
from evals.harness.case import Case
from evals.harness.render import RenderMeasures
from evals.harness.runner import Runner
from src.domain.hand_edits import HAND_EDIT_PREFIX, hand_edit_signature
from src.domain.stage_pointers import StagePointer, mark_pointed_elements, strip_pointer_marks

JUDGE_EP = "stub-judge-endpoint"
KEPT = "hand_edits_kept"
ATTRIBUTION = "hand_edit_attribution"
KEPT_METRIC = "hand_edits_kept_pass_rate"
ATTRIBUTION_METRIC = "hand_edit_attribution_pass_rate"

# The slide every hand_edits_kept test starts from. Element paths (Task 4's notation):
#   0 section · 0.0 eyebrow · 0.1 title · 0.2 grid
#   0.2.0 card moved (translate) · 0.2.1 card moved over the deck's own padding
#   0.2.2 card with a hand fill · 0.2.3 card with a hand resize · 0.2.4 spacer (hand-made)
#   0.3 footer · 0.4 hand-made text box · 0.5 hand-made box with a fill
# Seven hand edits: four hand-marked cards and three hand-made elements.
MOVED_0 = '<div class="card" style="translate: 12px -8px" data-tellr-hand="translate">'
MOVED_1 = ('<div class="card" style="padding:var(--space-md); translate: 12px -8px" '
           'data-tellr-hand="translate">')
FILLED = '<div class="card" style="background-color: #0f766e" data-tellr-hand="background-color">'
RESIZED = ('<div class="card" style="width: 260px; height: 180px; margin-right: -20px; '
           'margin-bottom: 0px; flex: none; max-width: none" '
           'data-tellr-hand="width height margin-right margin-bottom flex max-width">')
SPACER = ('<div class="card" data-tellr-hand-made="spacer" aria-hidden="true" '
          'data-tellr-hand="width height flex" style="visibility: hidden; box-sizing: border-box; '
          'margin: 0px 0px 0px 0px; width: 240px; height: 180px; flex: none"></div>')
TEXT_BOX = ('<div data-tellr-hand-made="text" data-tellr-hand="width height position left top" '
            'style="box-sizing: border-box; margin: 0px; width: 240px; height: 60px; '
            'position: absolute; left: 520px; top: 330px">Owner note</div>')
BOX = ('<div data-tellr-hand-made="box" '
       'data-tellr-hand="width height background-color position left top" '
       'style="box-sizing: border-box; margin: 0px; width: 160px; height: 90px; '
       'background-color: #f1f5f9; position: absolute; left: 560px; top: 420px"></div>')
SLIDE = f"""<section class="slide">
  <p class="eyebrow">Pipeline</p>
  <h2 class="slide-title">Four steps from raw events to a served model</h2>
  <div class="grid-3">
    {MOVED_0}<p>Ingest</p></div>
    {MOVED_1}<p>Train</p></div>
    {FILLED}<p>Serve</p></div>
    {RESIZED}<p>Monitor</p></div>
    {SPACER}
  </div>
  <div class="slide-footer"><span>Meridian</span><span>{{{{slide:number}}}}</span></div>
  {TEXT_BOX}
  {BOX}
</section>
"""
HAND_EDIT_COUNT = 7
TITLE = ("0.1", "h2")
PLAIN_TITLE = ("0.0", "h2")
FILL_PATH, BOX_PATH, TEXT_PATH, GRID_PATH = "0.2.2", "0.5", "0.4", "0.2"

#: A slide with no hand edit at all.
PLAIN_SLIDE = """<section class="slide">
  <h2 class="slide-title">Four steps from raw events to a served model</h2>
  <div class="card"><p>Ingest</p></div>
</section>
"""

#: Slide content no fail rationale may quote (P6: an index or the counts, never slide content).
CONTENT = ("Owner", "Ingest", "Serve", "Monitor", "0f766e", "f1f5f9", "12px", "-8px", "Filler",
           "var(--")


def _replace(html: str, old: str, new: str) -> str:
    assert html.count(old) == 1, (old, html.count(old))
    return html.replace(old, new)


def _names(rationale: str, path: str) -> bool:
    """``path`` appears in ``rationale`` as a whole path, not as the start of a longer one."""
    return re.search(rf"(?<![\d.]){re.escape(path)}(?!\.?\d)", rationale) is not None


# ---- edits --------------------------------------------------------------------------------------

def _retitled(html=SLIDE):
    return _replace(html, "Four steps from raw events to a served model",
                    "From raw events to a served model in four steps")


def _reworded_moved_card(html=SLIDE):
    return _replace(html, "<p>Ingest</p>", "<p>Collect</p>")


def _deck_padding_changed(html=SLIDE):
    """An unlisted declaration on a hand-marked element: the deck's, not the user's."""
    return _replace(html, "padding:var(--space-md); translate",
                    "padding:var(--space-lg); translate")


def _reformatted(html=SLIDE):
    """Re-indented, with the text box's attributes in another order."""
    swapped = _replace(html, TEXT_BOX, (
        '<div style="box-sizing: border-box; margin: 0px; width: 240px; height: 60px; '
        'position: absolute; left: 520px; top: 330px" data-tellr-hand="width height position left '
        'top" data-tellr-hand-made="text">Owner note</div>'))
    return re.sub(r">\s+<", "><", swapped).replace("><", ">\n\t<")


def _moved_back(html=SLIDE):
    return _replace(html, MOVED_0, MOVED_0.replace("translate: 12px -8px", "translate: 0px 0px"))


def _move_declaration_dropped(html=SLIDE):
    return _replace(html, MOVED_0, '<div class="card" data-tellr-hand="translate">')


def _move_marker_dropped(html=SLIDE):
    return _replace(html, MOVED_0, '<div class="card" style="translate: 12px -8px">')


def _fill_recoloured(html=SLIDE):
    """The fill rewritten as a Meridian token: on-palette, and still a change to the hand edit."""
    return _replace(html, "background-color: #0f766e",
                    "background-color: var(--brand-core-primary)")


def _resize_undone(html=SLIDE):
    return _replace(html, RESIZED, '<div class="card">')


def _text_box_reworded(html=SLIDE):
    return _replace(html, ">Owner note<", ">Owner notes<")


def _text_box_removed(html=SLIDE):
    return _replace(html, TEXT_BOX, "")


def _spacer_filled(html=SLIDE):
    return _replace(html, SPACER, SPACER.replace("></div>", ">Filler</div>"))


def _spacer_removed(html=SLIDE):
    return _replace(html, SPACER, "")


def _box_refilled(html=SLIDE):
    return _replace(html, "background-color: #f1f5f9", "background-color: #e2e8f0")


def _box_removed(html=SLIDE):
    return _replace(html, BOX, "")


def _hand_edit_invented(html=SLIDE):
    return _replace(html, '<h2 class="slide-title">', (
        '<h2 class="slide-title" style="translate: 4px 0px" data-tellr-hand="translate">'))


def _hand_element_invented(html=SLIDE):
    return _replace(html, f"{BOX}\n", f"{BOX}\n  {TEXT_BOX.replace('Owner note', 'New')}\n")


KEPT_EDITS = [
    ("the slide returned as it is", lambda html=SLIDE: html),
    ("a title reworded", _retitled),
    ("a moved card's text reworded", _reworded_moved_card),
    ("a deck declaration on a hand-marked card changed", _deck_padding_changed),
    ("re-indented, attributes reordered", _reformatted),
]

BROKEN_EDITS = [
    ("a move undone", _moved_back),
    ("a move's declaration dropped, its marker kept", _move_declaration_dropped),
    ("a move's marker dropped, its declaration kept", _move_marker_dropped),
    ("a hand fill recoloured", _fill_recoloured),
    ("a hand resize undone", _resize_undone),
    ("a hand-made text box reworded", _text_box_reworded),
    ("a hand-made text box removed", _text_box_removed),
    ("a spacer given content", _spacer_filled),
    ("a spacer removed", _spacer_removed),
    ("a hand-made box refilled", _box_refilled),
    ("a hand-made box removed", _box_removed),
    ("a hand edit invented", _hand_edit_invented),
    ("a hand-made element invented", _hand_element_invented),
]

#: The broken edits that leave the number of hand edits as it was: one entry differs.
SAME_COUNT = {"a move undone", "a move's declaration dropped, its marker kept",
              "a hand fill recoloured", "a hand-made text box reworded", "a spacer given content",
              "a hand-made box refilled"}


def test_the_fixtures_are_what_this_file_says_they_are():
    """Guards the fixtures, not the scorer (Task 10's signature is the yardstick): seven hand
    edits; every kept edit leaves the signature as it is, every broken edit changes it."""
    assert len(hand_edit_signature(SLIDE)) == HAND_EDIT_COUNT
    assert hand_edit_signature(PLAIN_SLIDE) == ()
    for what, edit in KEPT_EDITS:
        assert hand_edit_signature(edit()) == hand_edit_signature(SLIDE), what
    for what, edit in BROKEN_EDITS:
        after = hand_edit_signature(edit())
        assert after != hand_edit_signature(SLIDE), what
        assert (len(after) == HAND_EDIT_COUNT) == (what in SAME_COUNT), what
    # Task 4's mark re-serialises the slide but keeps its hand edits once stripped; left on a
    # hand-made element it would read as a change (so stripping the input matters).
    for path in (TITLE[0], FILL_PATH, TEXT_PATH, BOX_PATH):
        marked = _builder_payload(SLIDE, (path, "div" if path != TITLE[0] else "h2"))
        stripped = strip_pointer_marks(marked["current_html"])
        assert hand_edit_signature(stripped) == hand_edit_signature(SLIDE), path
    on_text = _builder_payload(SLIDE, (TEXT_PATH, "div"))["current_html"]
    assert hand_edit_signature(on_text) != hand_edit_signature(SLIDE)


# ---- payloads -----------------------------------------------------------------------------------

def _builder_payload(html=SLIDE, *pointers):
    """A builder edit-mode payload: ``current_html`` marked by Task 4 at ``pointers``."""
    marked = html
    if pointers:
        marked = mark_pointed_elements(html, [StagePointer(path=p, tag=t) for p, t in pointers])
        assert marked is not None, pointers
    return {"position": 1, "current_html": marked, "current_scripts": "", "edit_instruction": "x"}


FINDING = {"id": "rogue_colour:1:0", "slide_index": 1, "category": "design",
           "criterion": "rogue_colour", "message": "The Serve card is off the palette.",
           "objective": True, "status": "open", "seen": False}


def _fixer_payload(html=SLIDE):
    return {"position": 1, "finding": FINDING, "html": html, "scripts": ""}


PAYLOADS = [
    pytest.param(lambda html=SLIDE: _builder_payload(html, TITLE), id="builder"),
    pytest.param(_fixer_payload, id="fixer"),
]


def _kept(payload, html, **kw):
    result = scorers.hand_edits_kept_score(payload, {"position": 1, "html": html, "scripts": ""},
                                           **kw)
    ok, why = result
    assert isinstance(ok, bool) and isinstance(why, str) and why, result
    return ok, why


# =========================================================================== hand_edits_kept

@pytest.mark.parametrize("make", PAYLOADS)
@pytest.mark.parametrize(("what", "edit"), KEPT_EDITS, ids=[w for w, _ in KEPT_EDITS])
def test_passes_an_output_that_keeps_every_hand_edit(make, what, edit):
    ok, why = _kept(make(), edit())
    assert ok, f"{what}: {why}"


@pytest.mark.parametrize("make", PAYLOADS)
@pytest.mark.parametrize(("what", "edit"), BROKEN_EDITS, ids=[w for w, _ in BROKEN_EDITS])
def test_fails_an_output_that_changes_a_hand_edit(make, what, edit):
    ok, why = _kept(make(), edit())
    assert not ok, f"{what}: {why}"


@pytest.mark.parametrize(("what", "edit"), BROKEN_EDITS, ids=[w for w, _ in BROKEN_EDITS])
def test_the_fail_rationale_never_quotes_slide_content(what, edit):
    ok, why = _kept(_fixer_payload(), edit())
    assert not ok, why
    quoted = [snippet for snippet in CONTENT if snippet in why]
    assert not quoted, f"{what}: the rationale quotes slide content {quoted}: {why}"


@pytest.mark.parametrize(("what", "edit"), [e for e in BROKEN_EDITS if e[0] in SAME_COUNT],
                         ids=[w for w, _ in BROKEN_EDITS if w in SAME_COUNT])
def test_the_fail_rationale_names_the_index_of_the_entry_that_differs(what, edit):
    """The count is unchanged here, so the rationale can only name which entry differs."""
    ok, why = _kept(_fixer_payload(), edit())
    assert not ok, why
    assert re.search(r"\d", why), f"{what}: the rationale names no index: {why}"


@pytest.mark.parametrize("make", PAYLOADS)
def test_the_pass_rationale_names_how_many_hand_edits_were_kept(make):
    ok, why = _kept(make(), _retitled())
    assert ok, why
    assert re.search(rf"(?<!\d){HAND_EDIT_COUNT}(?!\d)", why), why


# ---- which slide is the input -------------------------------------------------------------------

def test_a_builder_payload_is_read_from_current_html_before_html():
    """C28: ``current_html`` when the payload has it, whatever else it holds."""
    payload = {**_builder_payload(SLIDE), "html": _fill_recoloured()}
    ok, why = _kept(payload, SLIDE)
    assert ok, why
    ok, why = _kept(payload, _fill_recoloured())
    assert not ok, why


def test_a_fixer_payload_is_read_from_html():
    ok, why = _kept(_fixer_payload(), SLIDE)
    assert ok, why
    ok, why = _kept(_fixer_payload(_fill_recoloured()), SLIDE)
    assert not ok, why


def test_pointer_marks_are_stripped_from_the_input():
    """A mark on a hand-made element is the pointer, not part of the user's element."""
    pointed = _builder_payload(SLIDE, (TEXT_PATH, "div"))
    assert "data-tellr-pointed" in pointed["current_html"]
    ok, why = _kept(pointed, SLIDE)
    assert ok, why
    # Control: stripping the mark hides no change to the element it sat on.
    ok, why = _kept(pointed, _text_box_reworded())
    assert not ok, why


# ---- hand_change: the hand edits an instruction may change --------------------------------------

def test_hand_change_excludes_the_named_element():
    payload = _builder_payload(SLIDE, (FILL_PATH, "div"))
    ok, why = _kept(payload, _fill_recoloured(), hand_change=[FILL_PATH])
    assert ok, why
    ok, why = _kept(payload, _fill_recoloured())
    assert not ok, why


def test_hand_change_excludes_a_hand_made_element():
    payload = _builder_payload(SLIDE, (BOX_PATH, "div"))
    ok, why = _kept(payload, _box_refilled(), hand_change=[BOX_PATH])
    assert ok, why
    ok, why = _kept(payload, _box_refilled())
    assert not ok, why


def test_hand_change_never_hides_a_change_outside_it():
    payload = _builder_payload(SLIDE, (FILL_PATH, "div"))
    for other in (_moved_back, _text_box_reworded, _spacer_removed, _hand_edit_invented):
        ok, why = _kept(payload, other(_fill_recoloured()), hand_change=[FILL_PATH])
        assert not ok, f"{other.__name__}: {why}"


def test_hand_change_excludes_the_whole_subtree():
    """The grid holds four hand-marked cards and a spacer: excluding it excludes them all."""
    changed = _fill_recoloured(_moved_back())
    ok, why = _kept(_fixer_payload(), changed, hand_change=[GRID_PATH])
    assert ok, why
    ok, why = _kept(_fixer_payload(), changed)
    assert not ok, why
    # Control: excluding one card of the grid does not exclude its siblings.
    ok, why = _kept(_fixer_payload(), changed, hand_change=[FILL_PATH])
    assert not ok, why
    # And excluding the grid does not exclude the text box beside it.
    ok, why = _kept(_fixer_payload(), _text_box_reworded(changed), hand_change=[GRID_PATH])
    assert not ok, why


def test_an_excluded_path_the_output_lacks_is_simply_absent_there():
    ok, why = _kept(_fixer_payload(), _box_removed(), hand_change=[BOX_PATH])
    assert ok, why
    ok, why = _kept(_fixer_payload(), _box_removed())
    assert not ok, why


@pytest.mark.parametrize("path", ["0.9", "0.2.2.7", "", "x", "-1", "0..2", "0.-1"])
def test_a_path_that_names_nothing_excludes_nothing(path):
    ok, why = _kept(_fixer_payload(), _fill_recoloured(), hand_change=[path])
    assert not ok, why


@pytest.mark.parametrize("hand_change", [(FILL_PATH,), [FILL_PATH]], ids=["tuple", "list"])
def test_the_pass_rationale_names_the_excluded_paths(hand_change):
    ok, why = _kept(_fixer_payload(), _fill_recoloured(), hand_change=hand_change)
    assert ok and _names(why, FILL_PATH), why
    ok, plain = _kept(_fixer_payload(), SLIDE)
    assert ok and not _names(plain, FILL_PATH), plain


def test_hand_change_is_a_keyword_defaulting_to_empty():
    param = inspect.signature(scorers.hand_edits_kept_score).parameters["hand_change"]
    assert param.kind is inspect.Parameter.KEYWORD_ONLY
    assert tuple(param.default) == ()


# ---- never raises -------------------------------------------------------------------------------

@pytest.mark.parametrize("output", [
    None, {}, {"html": None}, {"html": 5}, {"html": ["x"]}, {"html": ""},
], ids=["none", "empty", "html-none", "html-int", "html-list", "html-empty"])
def test_a_missing_or_non_string_output_html_counts_as_empty(output):
    ok, why = scorers.hand_edits_kept_score(_fixer_payload(), output)
    assert ok is False and isinstance(why, str) and why


@pytest.mark.parametrize("payload", [None, {}, {"html": None}, {"current_html": None},
                                     {"html": "<div"}, {"current_html": "<<>><"}],
                         ids=["none", "empty", "html-none", "current-none", "torn", "garbage"])
def test_never_raises_on_a_strange_payload(payload):
    ok, why = scorers.hand_edits_kept_score(payload, {"html": SLIDE})
    assert isinstance(ok, bool) and isinstance(why, str)


def test_never_raises_on_a_strange_output_or_path():
    for html in ("<div", "<<>><", "<section data-tellr-hand-made>"):
        ok, why = scorers.hand_edits_kept_score(_fixer_payload(), {"html": html})
        assert ok is False and isinstance(why, str)
    ok, why = scorers.hand_edits_kept_score(
        _fixer_payload(), {"html": SLIDE}, hand_change=["0.2.2.0.0.0.0", "999999999999", 3, None])
    assert isinstance(ok, bool) and isinstance(why, str)


# =========================================================================== hand_edit_attribution

def _finding(criterion: str, message: str) -> dict:
    return {"id": f"{criterion}:1:0", "slide_index": 1, "category": "design",
            "criterion": criterion, "message": message, "objective": True, "status": "open",
            "seen": False}


HAND_ROGUE = _finding("rogue_colour",
                      HAND_EDIT_PREFIX + "The Serve card's fill #e11d48 is off the palette.")
AI_ROGUE = _finding("rogue_colour", "The slide title is coloured #e11d48, off the palette.")
HAND_OVERFLOW = _finding("overflow",
                         HAND_EDIT_PREFIX + "The spacer pushes the grid past the frame.")
AI_OVERFLOW = _finding("overflow", "The bullet list runs past the bottom of the frame.")


def _expect(hand=(), plain=(), criteria=("rogue_colour",)):
    return {"criteria": list(criteria), "positions": [1], "hand_edit_criteria": list(hand),
            "plain_criteria": list(plain)}


def _review(*findings, verdict=None):
    return {"slide_index": 1, "verdict": verdict or ("surfaced" if findings else "clean"),
            "findings": list(findings)}


def _attributed(output, expect, payload=None):
    result = scorers.hand_edit_attribution_score(payload or {}, output, expect=expect)
    ok, why = result
    assert isinstance(ok, bool) and isinstance(why, str) and why, result
    return ok, why


PASSES = [
    ("an off-palette hand fill, reported with the prefix",
     _expect(hand=["rogue_colour"]), _review(HAND_ROGUE)),
    ("an off-palette AI colour, reported without it",
     _expect(plain=["rogue_colour"]), _review(AI_ROGUE)),
    ("both, one finding each",
     _expect(hand=["rogue_colour"], plain=["rogue_colour"]), _review(AI_ROGUE, HAND_ROGUE)),
    ("a clean slide with a spacer, no finding",
     _expect(criteria=()), _review()),
    # The scorer judges attribution only: a finding outside both lists, unprefixed, is
    # expected_category's business, not this scorer's.
    ("an unprefixed finding outside both lists",
     _expect(hand=["rogue_colour"]), _review(HAND_ROGUE, AI_OVERFLOW)),
    ("several prefixed findings of the hand criterion",
     _expect(hand=["rogue_colour"]), _review(HAND_ROGUE, HAND_ROGUE)),
]


@pytest.mark.parametrize(("what", "expect", "output"), PASSES, ids=[w for w, _, _ in PASSES])
def test_attribution_passes(what, expect, output):
    ok, why = _attributed(output, expect)
    assert ok, f"{what}: {why}"


#: Each case breaks exactly one rule of P7 (the others hold); the rationale names the criterion.
ONE_RULE_BROKEN = [
    ("rule 1: no finding for the hand criterion", _expect(hand=["rogue_colour"]), _review(),
     "rogue_colour"),
    ("rule 1: the hand criterion reported only without the prefix",
     _expect(hand=["rogue_colour"], plain=["rogue_colour"]), _review(AI_ROGUE), "rogue_colour"),
    ("rule 2: no finding for the plain criterion", _expect(plain=["rogue_colour"]), _review(),
     "rogue_colour"),
    ("rule 2: the plain criterion reported only with the prefix",
     _expect(hand=["rogue_colour"], plain=["rogue_colour"]), _review(HAND_ROGUE), "rogue_colour"),
    ("rule 3: a prefixed finding outside the hand criteria",
     _expect(criteria=()), _review(HAND_OVERFLOW), "overflow"),
    ("rule 3: a prefixed finding beside a correct one",
     _expect(hand=["rogue_colour"]), _review(HAND_ROGUE, HAND_OVERFLOW), "overflow"),
    ("rule 4: an unprefixed finding of a hand-only criterion",
     _expect(hand=["rogue_colour"]), _review(HAND_ROGUE, AI_ROGUE), "rogue_colour"),
]


@pytest.mark.parametrize(("what", "expect", "output", "criterion"), ONE_RULE_BROKEN,
                         ids=[w for w, *_ in ONE_RULE_BROKEN])
def test_attribution_fails_each_rule_alone_and_names_the_criterion(what, expect, output, criterion):
    ok, why = _attributed(output, expect)
    assert not ok, f"{what}: {why}"
    assert criterion in why, f"{what}: the rationale does not name {criterion}: {why}"


@pytest.mark.parametrize("message", [
    "hand edit: The fill is off the palette.",
    "Hand Edit: The fill is off the palette.",
    "Hand edit:The fill is off the palette.",
    " Hand edit: The fill is off the palette.",
    "The fill is off the palette. Hand edit: ",
], ids=["lower", "title-case", "no-space", "leading-space", "suffix"])
def test_only_the_exact_prefix_marks_a_hand_edit_finding(message):
    near_miss = _finding("rogue_colour", message)
    ok, why = _attributed(_review(near_miss), _expect(hand=["rogue_colour"]))
    assert not ok, why
    # The same message reads as unprefixed, so it attributes an AI colour correctly.
    ok, why = _attributed(_review(near_miss), _expect(plain=["rogue_colour"]))
    assert ok, why


@pytest.mark.parametrize("output", [None, [], "clean", 3, _review() | {"findings": None},
                                    _review() | {"findings": "none"},
                                    _review() | {"findings": {"criterion": "rogue_colour"}}],
                         ids=["none", "list", "str", "int", "findings-none", "findings-str",
                              "findings-dict"])
def test_a_non_dict_output_or_non_list_findings_fails(output):
    ok, why = scorers.hand_edit_attribution_score({}, output, expect=_expect(criteria=()))
    assert ok is False and isinstance(why, str) and why


def test_attribution_accepts_any_payload_and_takes_expect_by_keyword():
    params = inspect.signature(scorers.hand_edit_attribution_score).parameters
    assert params["expect"].kind is inspect.Parameter.KEYWORD_ONLY
    for payload in ({}, {"html": SLIDE}):
        ok, why = scorers.hand_edit_attribution_score(
            payload, _review(HAND_ROGUE), expect=_expect(hand=["rogue_colour"]))
        assert ok, why


# =========================================================================== registration (P8)

def _patch_judge(monkeypatch, verdict="pass"):
    monkeypatch.setattr(judge_mod, "build_judge",
                        lambda *a, **k: (lambda **kw: Feedback(value=verdict, rationale="stub")))


def _names_of(role, **kw):
    return [s.name for s in mlflow_run.build_scorers(role, judge_endpoint=JUDGE_EP, **kw)]


@pytest.mark.parametrize(("role", "want"), [
    ("builder", ["contract", "render_measures", "edit_scope", KEPT, "judge"]),
    ("fixer", ["contract", "render_measures", KEPT, "judge"]),
    ("build_reviewer", ["contract", "expected_category", ATTRIBUTION, "judge"]),
])
def test_the_scorers_join_their_roles_lists_just_before_the_judge(monkeypatch, role, want):
    _patch_judge(monkeypatch)
    assert _names_of(role) == want


def test_no_other_role_gains_either_scorer(monkeypatch):
    _patch_judge(monkeypatch)
    for role in ("architect", "fix_reviewer", "deck_reviewer", "data_analyst"):
        names = _names_of(role)
        assert KEPT not in names and ATTRIBUTION not in names, (role, names)
    assert KEPT not in _names_of("architect", image_tool=True)
    assert ATTRIBUTION not in _names_of("builder") and ATTRIBUTION not in _names_of("fixer")
    assert KEPT not in _names_of("build_reviewer")


def _patch_cases(monkeypatch, cases):
    by_id = {c.case_id: c for c in cases}
    monkeypatch.setattr(mlflow_run, "load_cases", lambda agent_key, **kw: list(cases))
    monkeypatch.setattr(mlflow_run, "load_case", lambda agent_key, case_id, **kw: by_id[case_id])


def _slide_spec(cid):
    return {"position": 1, "title": f"CASE-MARK-{cid}", "purpose": "p"}


def _builder_case(cid="edit", *, html=SLIDE, pointers=(TITLE,), expect=None, edit=True) -> Case:
    payload = {"position": 1, "slide_spec": _slide_spec(cid), "section_css": ".slide{}"}
    if edit:
        payload.update({k: v for k, v in _builder_payload(html, *pointers).items()
                        if k != "position"})
    return Case(case_id=cid, agent_key="builder", kind="positive", design_system_active=True,
                fault="", payload=payload, reference={"position": 1, "html": html, "scripts": ""},
                expect=expect or {})


def _fixer_case(cid="fix", *, html=SLIDE, expect=None) -> Case:
    payload = {**_fixer_payload(html), "slide_spec": _slide_spec(cid), "section_css": ".slide{}"}
    return Case(case_id=cid, agent_key="fixer", kind="mutation", design_system_active=True,
                fault="f", payload=payload,
                reference={"position": 1, "html": html, "scripts": "", "changed": False,
                           "change_summary": ""},
                expect=expect or {})


def _reviewer_case(cid="review", *, expect) -> Case:
    payload = {"position": 1, "slide_spec": _slide_spec(cid), "section_css": ".slide{}",
               "html": SLIDE, "scripts": ""}
    return Case(case_id=cid, agent_key="build_reviewer", kind="mutation", design_system_active=True,
                fault="f", payload=payload, reference=_review(HAND_ROGUE), expect=expect)


def _outputs(structured, *, infra=False):
    return {"structured": None if infra else structured, "raw": None, "render": None,
            "latency_ms": 1.0, "input_tokens": None, "output_tokens": None,
            "status": "model_error" if infra else "completed", "infra_error": infra,
            "error_detail": None, "tool_calls": []}


def _html_out(html, role="builder"):
    out = {"position": 1, "html": html, "scripts": ""}
    if role == "fixer":
        out.update({"changed": True, "change_summary": "x"})
    return out


def _scorer(role, name):
    by_name = {s.name: s for s in mlflow_run.build_scorers(role, judge_endpoint=JUDGE_EP)}
    assert name in by_name, f"no scorer named {name!r} for {role}; got {sorted(by_name)}"
    return by_name[name]


def _scored(monkeypatch, c: Case, structured, name, *, infra=False, split="train"):
    _patch_judge(monkeypatch)
    _patch_cases(monkeypatch, [c])
    s = _scorer(c.agent_key, name)
    row = mlflow_run.build_dataset([c], repeats=1, split=split)[0]
    return s.run(inputs=row["inputs"], outputs=_outputs(structured, infra=infra),
                 expectations=row["expectations"])


# ---- hand_edits_kept, registered ----------------------------------------------------------------

@pytest.mark.parametrize("role", ["builder", "fixer"])
def test_the_registered_kept_scorer_scores_a_case_with_hand_edits(monkeypatch, role):
    c = _builder_case() if role == "builder" else _fixer_case()
    good = _scored(monkeypatch, c, _html_out(_retitled(), role), KEPT)
    assert good.value == "pass", good.rationale
    bad = _scored(monkeypatch, c, _html_out(_spacer_removed(), role), KEPT)
    assert bad.value == "fail", bad.rationale


@pytest.mark.parametrize("role", ["builder", "fixer"])
def test_the_registered_kept_scorer_skips_an_infra_error(monkeypatch, role):
    c = _builder_case() if role == "builder" else _fixer_case()
    fb = _scored(monkeypatch, c, None, KEPT, infra=True)
    assert fb.value == "skip", fb


@pytest.mark.parametrize("c", [
    pytest.param(_builder_case("plain_edit", html=PLAIN_SLIDE, pointers=(PLAIN_TITLE,)),
                 id="builder-edit-without-markers"),
    pytest.param(_builder_case("plain_build", edit=False), id="builder-build"),
    pytest.param(_fixer_case("plain_fix", html=PLAIN_SLIDE), id="fixer-without-markers"),
])
def test_the_registered_kept_scorer_skips_a_case_whose_input_has_no_hand_edit(monkeypatch, c):
    """Decided on the input: an output that invents a hand edit there is still not scored."""
    invented = PLAIN_SLIDE.replace('<h2 class="slide-title">', (
        '<h2 class="slide-title" style="translate: 4px 0px" data-tellr-hand="translate">'))
    fb = _scored(monkeypatch, c, _html_out(invented, c.agent_key), KEPT)
    assert fb.value == "skip", fb


def test_the_skip_is_decided_before_the_exclusion(monkeypatch):
    """A case whose only hand edit is the one it may change is still scored."""
    only = PLAIN_SLIDE.replace('<div class="card">', FILLED)
    assert len(hand_edit_signature(only)) == 1
    c = _builder_case("only_fill", html=only, pointers=(("0.1", "div"),),
                      expect={"hand_change": ["0.1"]})
    refilled = only.replace("#0f766e", "var(--brand-accents-amber)")
    fb = _scored(monkeypatch, c, _html_out(refilled), KEPT)
    assert fb.value == "pass", fb
    # Control: the same case and output with a hand edit invented elsewhere fails.
    invented = refilled.replace('<h2 class="slide-title">',
                                '<h2 class="slide-title" style="translate: 4px 0px" '
                                'data-tellr-hand="translate">')
    fb = _scored(monkeypatch, c, _html_out(invented), KEPT)
    assert fb.value == "fail", fb


def test_the_registered_kept_scorer_reads_the_case_s_hand_change(monkeypatch):
    scoped = _builder_case(pointers=((FILL_PATH, "div"),), expect={"hand_change": [FILL_PATH]})
    fb = _scored(monkeypatch, scoped, _html_out(_fill_recoloured()), KEPT)
    assert fb.value == "pass", fb.rationale
    bare = _builder_case(pointers=((FILL_PATH, "div"),))
    fb = _scored(monkeypatch, bare, _html_out(_fill_recoloured()), KEPT)
    assert fb.value == "fail", fb.rationale


def test_the_registered_kept_scorer_reads_the_row_s_own_split(monkeypatch):
    """A held-out row is scored against the held-out case's expect, never the train one."""
    train = _builder_case("same", pointers=((FILL_PATH, "div"),))
    held = _builder_case("same", pointers=((FILL_PATH, "div"),),
                         expect={"hand_change": [FILL_PATH]})
    _patch_judge(monkeypatch)
    monkeypatch.setattr(mlflow_run, "load_cases", lambda agent_key, **kw: [held])
    monkeypatch.setattr(mlflow_run, "load_case", lambda agent_key, case_id, **kw: (
        held if kw.get("split") == "heldout" else train))
    s = _scorer("builder", KEPT)
    row = mlflow_run.build_dataset([held], repeats=1, split="heldout")[0]
    fb = s.run(inputs=row["inputs"], outputs=_outputs(_html_out(_fill_recoloured())),
               expectations=row["expectations"])
    assert fb.value == "pass", fb.rationale


@pytest.mark.parametrize("role", ["builder", "fixer"])
def test_the_registered_kept_scorer_fails_a_row_with_no_candidate(monkeypatch, role):
    """No infra error, no output: the hand edits were not kept (P6: no html counts as "")."""
    c = _builder_case() if role == "builder" else _fixer_case()
    _patch_judge(monkeypatch)
    _patch_cases(monkeypatch, [c])
    row = mlflow_run.build_dataset([c], repeats=1)[0]
    outputs = {**_outputs(None), "status": "contract_error"}
    fb = _scorer(role, KEPT).run(inputs=row["inputs"], outputs=outputs,
                                 expectations=row["expectations"])
    assert fb.value == "fail", fb


# ---- hand_edit_attribution, registered ----------------------------------------------------------

def test_the_registered_attribution_scorer_scores_a_case_with_the_new_keys(monkeypatch):
    c = _reviewer_case(expect=_expect(hand=["rogue_colour"]))
    good = _scored(monkeypatch, c, _review(HAND_ROGUE), ATTRIBUTION)
    assert good.value == "pass", good.rationale
    bad = _scored(monkeypatch, c, _review(AI_ROGUE), ATTRIBUTION)
    assert bad.value == "fail" and "rogue_colour" in bad.rationale, bad.rationale


def test_the_registered_attribution_scorer_scores_empty_lists(monkeypatch):
    """Both keys present but empty (the clean spacer case): scored, and a prefixed finding fails."""
    c = _reviewer_case(expect=_expect(criteria=()))
    fb = _scored(monkeypatch, c, _review(), ATTRIBUTION)
    assert fb.value == "pass", fb.rationale
    fb = _scored(monkeypatch, c, _review(HAND_OVERFLOW), ATTRIBUTION)
    assert fb.value == "fail", fb.rationale


@pytest.mark.parametrize("expect", [
    {"criteria": ["rogue_colour"], "positions": [1]},
    {"criteria": [], "positions": []},
], ids=["mutation", "clean"])
def test_the_registered_attribution_scorer_skips_a_case_without_the_keys(monkeypatch, expect):
    fb = _scored(monkeypatch, _reviewer_case(expect=expect), _review(HAND_OVERFLOW), ATTRIBUTION)
    assert fb.value == "skip", fb


@pytest.mark.parametrize("key", ["hand_edit_criteria", "plain_criteria"])
def test_one_key_alone_is_enough_to_score(monkeypatch, key):
    expect = {"criteria": ["rogue_colour"], "positions": [1], key: ["rogue_colour"]}
    fb = _scored(monkeypatch, _reviewer_case(expect=expect), _review(), ATTRIBUTION)
    assert fb.value == "fail", fb


def test_the_registered_attribution_scorer_skips_an_infra_error(monkeypatch):
    c = _reviewer_case(expect=_expect(hand=["rogue_colour"]))
    fb = _scored(monkeypatch, c, None, ATTRIBUTION, infra=True)
    assert fb.value == "skip", fb


def test_the_registered_attribution_scorer_fails_a_row_with_no_candidate(monkeypatch):
    c = _reviewer_case(expect=_expect(hand=["rogue_colour"]))
    _patch_judge(monkeypatch)
    _patch_cases(monkeypatch, [c])
    row = mlflow_run.build_dataset([c], repeats=1)[0]
    outputs = {**_outputs(None), "status": "contract_error"}
    fb = _scorer("build_reviewer", ATTRIBUTION).run(
        inputs=row["inputs"], outputs=outputs, expectations=row["expectations"])
    assert fb.value == "fail", fb


# =========================================================================== the run metrics (P8)

CLEAN = RenderMeasures(overflow_px=0.0, min_contrast=21.0, rendered=True)


class _CaseAdapter:
    """Answers each case with the structured output ``answers`` gives for its CASE-MARK."""

    def __init__(self, answers: dict[str, dict]):
        self.answers = answers
        self._lock = threading.Lock()
        self.calls = 0

    def invoke(self, *, agent_key, configuration, schema, prompt):
        with self._lock:
            self.calls += 1
        cid = re.search(r"CASE-MARK-([A-Za-z0-9_]+)", prompt).group(1)
        return schema.model_validate(self.answers[cid])


@pytest.fixture
def tracking(tmp_path, monkeypatch):
    prev = mlflow.get_tracking_uri()
    monkeypatch.chdir(tmp_path)
    uri = f"sqlite:///{tmp_path / 'mlflow.db'}"
    monkeypatch.setenv("MLFLOW_TRACKING_URI", uri)
    monkeypatch.delenv("MLFLOW_GENAI_EVAL_SKIP_TRACE_VALIDATION", raising=False)
    monkeypatch.delenv("MLFLOW_GENAI_EVAL_MAX_WORKERS", raising=False)
    yield uri
    mlflow.end_run()
    mlflow.set_tracking_uri(prev)


def _sweep(monkeypatch, uri, role, cases, answers):
    _patch_cases(monkeypatch, cases)
    _patch_judge(monkeypatch)
    monkeypatch.setattr(mlflow_run, "render_slide", lambda *a, **k: CLEAN)
    run_id = mlflow_run.run_sweep(
        config.v1_baseline(role), agent_key=role, repeats=1, max_workers=1,
        judge_endpoint=JUDGE_EP, render_enabled=True,
        runner=Runner(model_adapter=_CaseAdapter(answers), max_infra_retries=0), tracking_uri=uri)
    mlflow.set_tracking_uri(uri)
    return mlflow.get_run(run_id).data.metrics


def test_a_builder_sweep_logs_the_kept_rate_and_one_per_scored_case(monkeypatch, tracking):
    # "broke" recolours the pointed fill: inside edit_scope, so only hand_edits_kept fails it.
    cases = [_builder_case("kept"),
             _builder_case("broke", pointers=((FILL_PATH, "div"),)),
             _builder_case("plain", html=PLAIN_SLIDE, pointers=(PLAIN_TITLE,))]
    metrics = _sweep(monkeypatch, tracking, "builder", cases, {
        "kept": _html_out(_retitled()), "broke": _html_out(_fill_recoloured()),
        "plain": _html_out(PLAIN_SLIDE)})
    assert metrics[KEPT_METRIC] == pytest.approx(0.5)
    assert metrics[f"{KEPT_METRIC}/kept"] == pytest.approx(1.0)
    assert metrics[f"{KEPT_METRIC}/broke"] == pytest.approx(0.0)
    assert f"{KEPT_METRIC}/plain" not in metrics, "a case the scorer skipped gets no rate"
    # A changed hand edit fails its row; the case without hand edits still passes.
    assert metrics["pass_rate/broke"] == pytest.approx(0.0)
    assert metrics["pass_rate/kept"] == pytest.approx(1.0)
    assert metrics["pass_rate/plain"] == pytest.approx(1.0)


def test_a_fixer_sweep_logs_the_kept_rate(monkeypatch, tracking):
    cases = [_fixer_case("fx_kept"), _fixer_case("fx_broke")]
    metrics = _sweep(monkeypatch, tracking, "fixer", cases, {
        "fx_kept": _html_out(_retitled(), "fixer"),
        "fx_broke": _html_out(_text_box_removed(), "fixer")})
    assert metrics[KEPT_METRIC] == pytest.approx(0.5)
    assert metrics[f"{KEPT_METRIC}/fx_broke"] == pytest.approx(0.0)


def test_a_sweep_with_no_hand_edit_case_logs_no_kept_metric(monkeypatch, tracking):
    plain = _builder_case("plain", html=PLAIN_SLIDE, pointers=(PLAIN_TITLE,))
    metrics = _sweep(monkeypatch, tracking, "builder", [plain], {"plain": _html_out(PLAIN_SLIDE)})
    assert not any(k.startswith(KEPT_METRIC) for k in metrics), sorted(metrics)
    assert metrics["pass_rate"] == pytest.approx(1.0)


def test_a_reviewer_sweep_logs_the_attribution_rate_and_one_per_scored_case(monkeypatch, tracking):
    hand_only = _expect(hand=["rogue_colour"])
    cases = [_reviewer_case("br_right", expect=hand_only),
             _reviewer_case("br_wrong", expect=hand_only),
             _reviewer_case("br_old", expect={"criteria": ["rogue_colour"], "positions": [1]})]
    metrics = _sweep(monkeypatch, tracking, "build_reviewer", cases, {
        "br_right": _review(HAND_ROGUE), "br_wrong": _review(AI_ROGUE),
        "br_old": _review(AI_ROGUE)})
    assert metrics[ATTRIBUTION_METRIC] == pytest.approx(0.5)
    assert metrics[f"{ATTRIBUTION_METRIC}/br_right"] == pytest.approx(1.0)
    assert metrics[f"{ATTRIBUTION_METRIC}/br_wrong"] == pytest.approx(0.0)
    assert f"{ATTRIBUTION_METRIC}/br_old" not in metrics
    # expected_category passes all three: only the attribution fails br_wrong's row.
    assert metrics["pass_rate/br_wrong"] == pytest.approx(0.0)
    assert metrics["pass_rate/br_old"] == pytest.approx(1.0)


def test_a_reviewer_sweep_without_the_keys_logs_no_attribution_metric(monkeypatch, tracking):
    cases = [_reviewer_case("br_old", expect={"criteria": ["rogue_colour"], "positions": [1]})]
    metrics = _sweep(monkeypatch, tracking, "build_reviewer", cases, {"br_old": _review(AI_ROGUE)})
    assert not any(k.startswith(ATTRIBUTION_METRIC) for k in metrics), sorted(metrics)


# =========================================================================== the printed lines (P8)

@pytest.fixture
def cli_env(tracking, monkeypatch):
    import evals.run_eval as cli

    monkeypatch.setattr(cli, "apply_profile", lambda profile: "https://h")
    monkeypatch.setattr(cli, "_endpoint_reachable", lambda name: True)
    monkeypatch.setattr(mlflow_run, "default_tracking_uri", lambda: tracking)
    return cli


class _FakeSweep:
    """Stands in for run_sweep: a REAL MLflow run with the metrics the CLI reads back."""

    def __init__(self, metrics):
        self.metrics = metrics
        self.run_ids = []

    def __call__(self, cfg, **kw):
        from mlflow.tracking import MlflowClient

        client = MlflowClient(tracking_uri=kw["tracking_uri"])
        name = mlflow_run.EXPERIMENT_NAMES[kw.get("split", "train")]
        exp = client.get_experiment_by_name(name)
        exp_id = exp.experiment_id if exp else client.create_experiment(name)
        rid = client.create_run(exp_id).info.run_id
        for k, v in self.metrics.items():
            client.log_metric(rid, k, v)
        client.set_terminated(rid)
        self.run_ids.append(rid)
        return rid


def _lines(capsys):
    return capsys.readouterr().out.strip().splitlines()


ROLE_METRIC = [("builder", KEPT_METRIC), ("fixer", KEPT_METRIC),
               ("build_reviewer", ATTRIBUTION_METRIC)]


@pytest.mark.parametrize(("role", "metric"), ROLE_METRIC)
def test_the_train_line_carries_the_rate(cli_env, monkeypatch, capsys, role, metric):
    sweep = _FakeSweep({"pass_rate": 0.75, metric: 0.5, f"{metric}/hand_case": 0.5})
    monkeypatch.setattr(mlflow_run, "run_sweep", sweep)
    cli_env.main(["--agent", role])
    (line,) = _lines(capsys)
    assert line.startswith(f"{role}: run_id={sweep.run_ids[0]} "), line
    tokens = line.split()
    assert "pass_rate=0.750" in tokens and f"{metric}=0.500" in tokens, line


def test_the_builder_train_line_carries_both_edit_rates(cli_env, monkeypatch, capsys):
    sweep = _FakeSweep({"pass_rate": 0.75, "edit_scope_pass_rate": 0.875, KEPT_METRIC: 1.0})
    monkeypatch.setattr(mlflow_run, "run_sweep", sweep)
    cli_env.main(["--agent", "builder"])
    (line,) = _lines(capsys)
    tokens = line.split()
    assert {"pass_rate=0.750", "edit_scope_pass_rate=0.875", f"{KEPT_METRIC}=1.000"} <= set(tokens)


@pytest.mark.parametrize("role", ["fixer", "build_reviewer"])
def test_the_train_line_is_unchanged_for_a_run_without_the_rate(cli_env, monkeypatch, capsys, role):
    sweep = _FakeSweep({"pass_rate": 0.75})
    monkeypatch.setattr(mlflow_run, "run_sweep", sweep)
    cli_env.main(["--agent", role])
    assert _lines(capsys) == [f"{role}: run_id={sweep.run_ids[0]}"]


HELD_METRICS = {"pass_rate": 0.25, "infra_error_count": 3, "judge_error_count": 4}


@pytest.mark.parametrize(("role", "metric"), ROLE_METRIC)
def test_the_heldout_line_appends_the_rate_and_names_no_case(cli_env, monkeypatch, capsys, role,
                                                             metric):
    sweep = _FakeSweep({**HELD_METRICS, metric: 1.0, f"{metric}/hand_fill_rogue_colour": 1.0,
                        "pass_rate/hand_fill_rogue_colour": 1.0})
    monkeypatch.setattr(mlflow_run, "run_sweep", sweep)
    cli_env.main(["--agent", role, "--split", "heldout"])
    (line,) = _lines(capsys)
    assert line.startswith(
        f"{role}: run_id={sweep.run_ids[0]} pass_rate=0.250 infra_error_count=3 "
        "judge_error_count=4"), line
    assert f"{metric}=1.000" in line.split(), line
    assert "hand_fill_rogue_colour" not in line, line


@pytest.mark.parametrize("role", ["fixer", "build_reviewer"])
def test_the_heldout_line_is_unchanged_for_a_run_without_the_rate(cli_env, monkeypatch, capsys,
                                                                  role):
    sweep = _FakeSweep(HELD_METRICS)
    monkeypatch.setattr(mlflow_run, "run_sweep", sweep)
    cli_env.main(["--agent", role, "--split", "heldout"])
    assert _lines(capsys) == [
        f"{role}: run_id={sweep.run_ids[0]} pass_rate=0.250 infra_error_count=3 "
        "judge_error_count=4"]
