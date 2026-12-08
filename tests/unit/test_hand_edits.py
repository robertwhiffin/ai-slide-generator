"""Hand edits as the graph reads them from a slide's stored HTML (spec §7, Task 10).

The stage marks what the user did by hand (``frontend/src/services/handLayout.ts``):
``data-tellr-hand`` lists the inline-style properties the user set on an element,
and ``data-tellr-hand-made`` marks an element the user made, whose whole subtree is
the user's.  ``hand_edit_signature`` reduces a slide to exactly those hand edits,
so the fixer guard can tell whether a candidate kept them (``keeps_hand_edits``).

Every signature test here compares signatures for equality or counts entries; none
pins the entry format (ruling T7).  The slides are
``tests/fixtures/hand_layout/flow_row.html`` with markers added by string edits in
this file; the fixture itself is never edited.

What is pinned, by ruling:

* T3 — the prefix is exact and case-sensitive.
* T4 — the style text is split on ``;`` outside parentheses and quotes; a piece
  with no ``:`` is ignored; names compare ASCII-case-insensitively; values are
  never validated (a spacer's ``0px`` is outside validateHandStyles' range).
* T5 — a ``data-tellr-hand`` element's entry is its tag plus, for each marker
  name, the last declaration's value (normalised), or "absent".
* T6 — a ``data-tellr-hand-made`` element's entry is its whole canonical subtree,
  outermost only.
* T7 — entries in document order; ``()`` for marker-free HTML; never raises.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from src.domain.hand_edits import (
    HAND_ATTR,
    HAND_EDIT_PREFIX,
    HAND_MADE_ATTR,
    HAND_PROPERTIES,
    hand_edit_signature,
    is_hand_edit_finding,
    is_hand_edit_message,
    keeps_hand_edits,
)
from tests.unit.conftest_graph import finding

FLOW_ROW = (
    Path(__file__).parents[1] / "fixtures" / "hand_layout" / "flow_row.html"
).read_text()


def _swap(html: str, old: str, new: str) -> str:
    """Replace the one occurrence of *old*; fail loudly if it is not exactly one."""
    assert html.count(old) == 1, f"expected exactly one {old!r} in the slide"
    return html.replace(old, new)


# ---------------------------------------------------------------------------
# The marked slide: flow_row with two hand-marked cards and one hand-made box
# ---------------------------------------------------------------------------

#: The first card's opening tag and title, as the fixture writes them.
CARD1_PLAIN = '<div class="ad-card">\n      <div class="ad-card-title">Ingest</div>'
#: The second card's opening tag (it carries the deck's own inline padding).
CARD2_PLAIN = '<div class="ad-card" style="padding:12px">'
#: The fourth card, whole.
SERVE_PLAIN = (
    '<div class="ad-card">\n'
    '      <div class="ad-card-title">Serve</div>\n'
    '      <div class="ad-cap">One endpoint, scaled on demand</div>\n'
    "    </div>"
)
FOOTER = '<div class="footer">'
TITLE = "From raw events to a served model in four steps"

#: A resize, as setHandStyles writes it (marker in HAND_PROPERTIES order).
CARD1_HAND = (
    '<div class="ad-card" style="width: 220px; height: 140px" '
    'data-tellr-hand="width height">'
)
#: A move and a fill over the deck's own padding, which is kept byte for byte.
CARD2_HAND = (
    '<div class="ad-card" '
    'style="padding:12px; translate: 10px 20px; background-color: #ff0000" '
    'data-tellr-hand="translate background-color">'
)
#: A box the user added (Task 4's addHandElement shape), holding some text.
BOX_HAND = (
    '<div data-tellr-hand-made="box" '
    'data-tellr-hand="width height background-color position left top" '
    'style="box-sizing: border-box; margin: 0px; width: 160px; height: 90px; '
    'background-color: #e8eeed; position: absolute; left: 560px; top: 315px">'
    '<p class="ad-body">Owner <b>note</b></p></div>'
)
#: A spacer where the fourth card was deleted (Task 4 addendum, "Spacers").
SPACER = (
    '<div class="ad-card" data-tellr-hand-made="spacer" aria-hidden="true" '
    'data-tellr-hand="width height flex" '
    'style="visibility: hidden; box-sizing: border-box; margin: 0px 0px 0px 0px; '
    'width: 0px; height: 0px; flex: none"></div>'
)


def _slide(
    *,
    card1: str | None = CARD1_HAND,
    card1_title: str = "Ingest",
    card1_extra: str = "",
    card2: str | None = CARD2_HAND,
    box: str | None = BOX_HAND,
    title: str = TITLE,
) -> str:
    """flow_row with the given hand edits; ``None`` leaves that part as the deck made it."""
    open_tag = card1 if card1 is not None else '<div class="ad-card">'
    html = _swap(
        FLOW_ROW,
        CARD1_PLAIN,
        open_tag
        + '\n      <div class="ad-card-title">'
        + card1_title
        + "</div>"
        + card1_extra,
    )
    if card2 is not None:
        html = _swap(html, CARD2_PLAIN, card2)
    if box is not None:
        html = _swap(html, FOOTER, box + "\n  " + FOOTER)
    if title != TITLE:
        html = _swap(html, TITLE, title)
    return html


MARKED = _slide()


def _box(old: str, new: str) -> str:
    """MARKED with one edit inside the hand-made box."""
    return _slide(box=_swap(BOX_HAND, old, new))


def _card1_style(style: str, marker: str = "width height") -> str:
    """MARKED with the first card's style and marker text replaced."""
    return _slide(
        card1=f'<div class="ad-card" style="{style}" data-tellr-hand="{marker}">'
    )


def _sig(html: str) -> tuple:
    sig = hand_edit_signature(html)
    assert isinstance(sig, tuple)
    assert all(isinstance(entry, str) for entry in sig)
    return sig


# ===========================================================================
# The constants (the TS side is pinned in test_hand_edit_conformance.py)
# ===========================================================================


class TestConstants:
    def test_the_attribute_names_and_the_prefix_are_the_plans(self):
        assert HAND_ATTR == "data-tellr-hand"
        assert HAND_MADE_ATTR == "data-tellr-hand-made"
        assert HAND_EDIT_PREFIX == "Hand edit: "

    def test_hand_properties_is_the_ordered_tuple_of_sixteen_names(self):
        assert isinstance(HAND_PROPERTIES, tuple)
        assert HAND_PROPERTIES == (
            "translate",
            "width",
            "height",
            "margin-right",
            "margin-bottom",
            "flex",
            "max-width",
            "background-color",
            "border-color",
            "border-width",
            "border-style",
            "position",
            "left",
            "top",
            "z-index",
            "isolation",
        )


# ===========================================================================
# T3: what counts as a finding about a hand edit
# ===========================================================================

HAND_MESSAGES = [
    "Hand edit: the second card's fill #ff0000 is outside the palette.",
    "Hand edit: ",
    "Hand edit: Hand edit: twice",
    "Hand edit: text spills out of the box the user shrank.",
]

NEAR_MISSES = [
    "hand edit: lower-case h",
    "HAND EDIT: shouting",
    " Hand edit: a leading space",
    "\tHand edit: a leading tab",
    "Hand edit:no space after the colon",
    "Hand edit:",
    "Hand edits: plural",
    "Hand  edit: two spaces",
    "Hand-edit: hyphen",
    "The fill is off-palette. Hand edit: not at the start",
    "",
]


class TestWhatIsAHandEditFinding:
    @pytest.mark.parametrize("message", HAND_MESSAGES)
    def test_a_message_that_starts_with_the_exact_prefix_is_one(self, message):
        assert is_hand_edit_message(message) is True

    @pytest.mark.parametrize("message", NEAR_MISSES)
    def test_a_message_that_only_resembles_the_prefix_is_not_one(self, message):
        assert is_hand_edit_message(message) is False

    @pytest.mark.parametrize("value", [None, 42, b"Hand edit: bytes", ["Hand edit: x"]])
    def test_a_value_that_is_not_a_string_is_not_one(self, value):
        assert is_hand_edit_message(value) is False

    @pytest.mark.parametrize(
        "criterion", ["rogue_colour", "overflow", "contrast_failure", "brief_not_delivered"]
    )
    def test_a_finding_is_one_by_its_message_alone_whatever_its_criterion(self, criterion):
        for message in HAND_MESSAGES:
            assert is_hand_edit_finding(finding(criterion, message=message)) is True
        for message in NEAR_MISSES:
            assert is_hand_edit_finding(finding(criterion, message=message)) is False


# ===========================================================================
# T5/T6/T7: the signature's shape
# ===========================================================================


class TestSignatureShape:
    @pytest.mark.parametrize(
        "html",
        [
            "",
            "   \n\t",
            FLOW_ROW,
            "<p>plain</p>",
            # Markers that are not elements' attributes are not hand edits.
            "<script>var s = \"<div data-tellr-hand='width' style='width:1px'>\";</script>",
            '<!-- <div data-tellr-hand="width" style="width: 1px">x</div> -->',
            '<p>data-tellr-hand="width" written as text</p>',
        ],
        ids=["empty", "whitespace", "flow_row", "plain", "script-text", "comment", "text"],
    )
    def test_html_with_no_marked_element_has_an_empty_signature(self, html):
        assert _sig(html) == ()

    def test_each_marked_element_gives_one_entry_in_document_order(self):
        """Card 1, card 2, then the box: the slide's entries are the three
        elements' own entries, in the order they appear."""
        only_card1 = _slide(card2=None, box=None)
        only_card2 = _slide(card1=None, box=None)
        only_box = _slide(card1=None, card2=None)

        sig = _sig(MARKED)

        assert len(sig) == 3
        assert sig == _sig(only_card1) + _sig(only_card2) + _sig(only_box)
        assert len(set(sig)) == 3

    def test_a_spacer_gives_one_entry_and_its_zero_values_are_never_validated(self):
        spacer_slide = _swap(FLOW_ROW, SERVE_PLAIN, SPACER)

        sig = _sig(spacer_slide)

        assert len(sig) == 1
        assert _sig(_swap(FLOW_ROW, SERVE_PLAIN, SPACER.replace("width: 0px", "width: 1px"))) != sig
        assert _sig(_swap(FLOW_ROW, SERVE_PLAIN, SPACER.replace(' class="ad-card"', ""))) != sig


# ===========================================================================
# What the signature ignores: none of these is a change to a hand edit
# ===========================================================================

IGNORED = {
    # -- a hand-marked element: only its tag and its listed properties count --
    "attribute-order": _slide(
        card1='<div data-tellr-hand="width height" style="width: 220px; height: 140px" '
        'class="ad-card">'
    ),
    "single-quoted-attributes": _slide(
        card1="<div class='ad-card' style='width: 220px; height: 140px' "
        "data-tellr-hand='width height'>"
    ),
    "marker-name-order": _card1_style("width: 220px; height: 140px", "height width"),
    "marker-whitespace-and-repeats": _card1_style(
        "width: 220px; height: 140px", " width\t\nheight  width "
    ),
    "style-tight-with-a-trailing-semicolon": _card1_style("width:220px;height:140px;"),
    "style-empty-pieces-and-padding": _card1_style(" width :  220px ;; height:140px ; "),
    "property-name-case": _card1_style("WIDTH: 220px; Height: 140px"),
    "value-case": _slide(card2=CARD2_HAND.replace("#ff0000", "#FF0000")),
    "value-inner-whitespace": _slide(
        card2=CARD2_HAND.replace("translate: 10px 20px", "translate:   10px \t 20px  ")
    ),
    "an-earlier-declaration-the-last-overrides": _card1_style(
        "width: 999px; height: 140px; width: 220px"
    ),
    "a-semicolon-inside-single-quotes": _card1_style(
        "width: 220px; height: 140px; background-image: url('a.png;width: 1px')"
    ),
    "a-semicolon-inside-double-quotes": _slide(
        card1="<div class=\"ad-card\" "
        "style='width: 220px; height: 140px; font-family: \"A;width: 1px\"' "
        'data-tellr-hand="width height">'
    ),
    "a-semicolon-inside-parentheses": _card1_style(
        "width: 220px; height: 140px; background-image: url(a.png;width:1px)"
    ),
    "a-piece-with-no-colon": _card1_style("width: 220px; height: 140px; width"),
    "the-decks-padding-on-the-same-element": _slide(
        card2=CARD2_HAND.replace("padding:12px", "padding:16px")
    ),
    "a-non-listed-declaration-added": _card1_style(
        "width: 220px; height: 140px; color: #333333; margin: 4px"
    ),
    "class-on-a-hand-marked-element": _slide(
        card1=CARD1_HAND.replace('class="ad-card"', 'class="ad-card ad-card-wide"')
    ),
    "id-on-a-hand-marked-element": _slide(card1=CARD1_HAND.replace("<div ", '<div id="c1" ')),
    "text-inside-a-hand-marked-element": _slide(card1_title="Ingest data"),
    "a-child-of-a-hand-marked-element": _slide(card1_extra='<span class="ad-cap">new</span>'),
    # -- outside any marked element: nothing counts --
    "outside-any-marked-element": _slide(title="Four steps from events to a model"),
    # -- a hand-made element: its canonical subtree --
    "box-reindented": _box(
        '<p class="ad-body">Owner <b>note</b></p></div>',
        '\n    <p class="ad-body">Owner <b>note</b></p>\n  </div>',
    ),
    "box-attribute-order": _slide(
        box=_swap(
            BOX_HAND,
            '<div data-tellr-hand-made="box" '
            'data-tellr-hand="width height background-color position left top" ',
            '<div data-tellr-hand="width height background-color position left top" '
            'data-tellr-hand-made="box" ',
        )
    ),
    "box-comment-inside": _box("Owner <b>", "Owner <!-- the user's --><b>"),
    "box-attribute-whitespace": _box('class="ad-body"', 'class="  ad-body  "'),
    "box-text-whitespace-runs": _box("Owner <b>", "Owner \n    <b>"),
}


@pytest.mark.parametrize("variant", list(IGNORED.values()), ids=list(IGNORED))
def test_the_signature_ignores_what_is_not_a_hand_edit(variant):
    assert variant != MARKED, "the variant must actually differ from the slide"
    assert _sig(variant) == _sig(MARKED)
    assert keeps_hand_edits(MARKED, variant) is True


# ===========================================================================
# What the signature sees: every one of these changes a hand edit
# ===========================================================================

SEEN = {
    # -- a hand-marked element --
    "a-listed-width": _card1_style("width: 230px; height: 140px"),
    "a-hand-fill": _slide(card2=CARD2_HAND.replace("#ff0000", "#00ff00")),
    "a-hand-move": _slide(card2=CARD2_HAND.replace("10px 20px", "12px 20px")),
    "a-name-added-to-the-marker": _card1_style("width: 220px; height: 140px", "width height left"),
    "a-name-removed-from-the-marker": _card1_style("width: 220px; height: 140px", "width"),
    "an-unknown-name-in-the-marker": _card1_style(
        "width: 220px; height: 140px", "width height colour"
    ),
    "the-hand-declaration-removed-but-the-marker-kept": _card1_style("height: 140px"),
    "the-marker-removed-but-the-declaration-kept": _slide(
        card1='<div class="ad-card" style="width: 220px; height: 140px">'
    ),
    "values-swapped-between-names": _card1_style("width: 140px; height: 220px"),
    "a-later-declaration-overrides": _card1_style("width: 220px; height: 140px; width: 300px"),
    "a-new-marker-on-an-unmarked-element": _swap(
        MARKED,
        '<h2 class="ad-title">',
        '<h2 class="ad-title" style="max-width: 600px" data-tellr-hand="max-width">',
    ),
    # -- a hand-made element: anything inside it --
    "box-text": _box("Owner <b>note</b>", "Owner <b>notes</b>"),
    "box-inter-word-space-removed": _box("Owner <b>", "Owner<b>"),
    "box-child-added": _box("</b></p>", "</b><span>!</span></p>"),
    "box-child-removed": _box("Owner <b>note</b>", "Owner note"),
    "box-child-tag": _box("<b>note</b>", "<i>note</i>"),
    # The same tags and text in the same order, nested differently.
    "box-nesting-changed": _box(
        '<p class="ad-body">Owner <b>note</b></p>', '<p class="ad-body">Owner </p><b>note</b>'
    ),
    "box-attribute-value": _box('class="ad-body"', 'class="ad-cap"'),
    "box-box-sizing": _box("box-sizing: border-box", "box-sizing: content-box"),
    "box-margin": _box("margin: 0px", "margin: 4px"),
    "box-visibility-added": _box("top: 315px", "top: 315px; visibility: hidden"),
    "box-kind": _box('data-tellr-hand-made="box"', 'data-tellr-hand-made="text"'),
    "box-hand-property": _box("width: 160px", "width: 170px"),
    "box-dropped": _slide(box=None),
    "a-second-hand-made-element": _slide(box=BOX_HAND + BOX_HAND),
}


@pytest.mark.parametrize("variant", list(SEEN.values()), ids=list(SEEN))
def test_the_signature_sees_every_change_to_a_hand_edit(variant):
    assert _sig(variant) != _sig(MARKED)
    assert keeps_hand_edits(MARKED, variant) is False


def test_a_name_added_to_the_marker_that_is_declared_is_a_change_too():
    """The deck's own ``margin-right`` was never the user's; marking it is."""
    deck_declared = _card1_style("width: 220px; height: 140px; margin-right: 8px")
    marked_too = _card1_style(
        "width: 220px; height: 140px; margin-right: 8px", "width height margin-right"
    )

    assert _sig(deck_declared) == _sig(MARKED)
    assert _sig(marked_too) != _sig(MARKED)


def test_an_empty_declaration_is_not_an_absent_one():
    absent = '<div class="slide"><div data-tellr-hand="width">x</div></div>'
    empty = '<div class="slide"><div data-tellr-hand="width" style="width:">x</div></div>'

    assert len(_sig(absent)) == len(_sig(empty)) == 1
    assert _sig(absent) != _sig(empty)


def test_a_semicolon_inside_single_quotes_with_no_parentheses_does_not_split():
    """Style text, exactly: a ``;`` inside single quotes never ends a declaration.

    The ``url('...')`` case in IGNORED sits inside parentheses too, so the
    parenthesis rule alone keeps it whole; here nothing but the quotes does.  A
    split would read ``width: 1px'`` as the last width, a change to the resize.
    """
    variant = _card1_style("width: 220px; height: 140px; font-family: 'A;width: 1px'")

    assert _sig(variant) == _sig(MARKED)
    assert keeps_hand_edits(MARKED, variant) is True


# ===========================================================================
# T6: nesting
# ===========================================================================


class TestNesting:
    NESTED = (
        '<div class="slide">'
        '<div data-tellr-hand-made="box" style="width: 300px">'
        '<div data-tellr-hand-made="copy" style="width: 100px">inner</div>'
        '<span data-tellr-hand="width" style="width: 50px; color: red">s</span>'
        "</div>"
        "</div>"
    )

    def test_a_hand_made_element_inside_another_appears_once(self):
        sig = _sig(self.NESTED)
        changed = _sig(self.NESTED.replace(">inner<", ">inside<"))

        assert len(sig) == 1
        assert len(changed) == 1
        assert changed != sig

    def test_a_hand_marked_element_inside_a_hand_made_one_gives_no_entry_of_its_own(self):
        listed = _sig(self.NESTED.replace("width: 50px", "width: 60px"))
        unlisted = _sig(self.NESTED.replace("color: red", "color: blue"))

        assert len(listed) == len(unlisted) == 1
        assert listed != _sig(self.NESTED)
        # The whole subtree is the user's, so a declaration the marker does not
        # list is a change there too.
        assert unlisted != _sig(self.NESTED)

    def test_an_element_with_both_markers_gives_only_its_hand_made_entry(self):
        both = (
            '<div class="slide"><div data-tellr-hand-made="box" '
            'data-tellr-hand="width" style="width: 100px; margin: 0px">t</div></div>'
        )

        assert len(_sig(both)) == 1
        # Hand-made rules: an unlisted declaration and the text are the user's.
        assert _sig(both.replace("margin: 0px", "margin: 2px")) != _sig(both)
        assert _sig(both.replace(">t<", ">u<")) != _sig(both)

    def test_a_hand_made_element_inside_a_hand_marked_one_is_outermost(self):
        outer = (
            '<div class="slide"><div class="row" data-tellr-hand="width" '
            'style="width: 400px">'
            '<div data-tellr-hand-made="text">typed</div></div></div>'
        )

        assert len(_sig(outer)) == 2
        assert _sig(outer.replace('class="row"', 'class="row wide"')) == _sig(outer)
        assert _sig(outer.replace(">typed<", ">retyped<")) != _sig(outer)


# ===========================================================================
# T5/T6: no two different hand edits share a signature
# ===========================================================================


def _in_slide(inner: str) -> str:
    return f'<div class="slide">{inner}</div>'


class TestNoTwoHandEditsCollide:
    def test_text_can_never_spell_markup_inside_a_hand_made_element(self):
        as_text = _in_slide('<div data-tellr-hand-made="text">a &lt;b&gt;c&lt;/b&gt;</div>')
        as_markup = _in_slide('<div data-tellr-hand-made="text">a <b>c</b></div>')

        assert len(_sig(as_text)) == len(_sig(as_markup)) == 1
        assert _sig(as_text) != _sig(as_markup)

    def test_an_attribute_value_can_never_spell_another_attribute(self):
        one = _in_slide("<div data-tellr-hand-made=\"box\" data-z='x\" title=\"y'>t</div>")
        two = _in_slide('<div data-tellr-hand-made="box" data-z="x" title="y">t</div>')

        assert _sig(one) != _sig(two)

    def test_the_tag_is_part_of_a_hand_marked_elements_entry(self):
        as_div = _in_slide('<div data-tellr-hand="width" style="width: 10px">x</div>')
        as_span = _in_slide('<span data-tellr-hand="width" style="width: 10px">x</span>')

        assert _sig(as_div) != _sig(as_span)

    def test_the_same_value_under_another_name_is_another_hand_edit(self):
        width = _in_slide('<div data-tellr-hand="width" style="width: 10px">x</div>')
        height = _in_slide('<div data-tellr-hand="height" style="height: 10px">x</div>')

        assert _sig(width) != _sig(height)


# ===========================================================================
# T7: never raises
# ===========================================================================

AWKWARD = [
    "<",
    "<<<>>>",
    "</div>",
    "<div",
    "<div data-tellr-hand>",
    '<div data-tellr-hand="">x</div>',
    '<div data-tellr-hand="width" style>x</div>',
    '<div data-tellr-hand="width" style="width">x</div>',
    '<div data-tellr-hand="width" style=";;;:::">x</div>',
    '<div data-tellr-hand="width" style="width: calc(1px">x</div>',
    '<div data-tellr-hand="width" style="width: )))">x</div>',
    "<div data-tellr-hand=\"width\" style=\"width: 'unclosed\">x</div>",
    "<div data-tellr-hand-made>x</div>",
    '<div data-tellr-hand-made="">x</div>',
    '<table><tr data-tellr-hand="height" style="height: 1px"><td data-tellr-hand-made="spacer">',
    '<svg><rect data-tellr-hand="width" style="width: 1px"/>'
    '<foreignObject data-tellr-hand-made="box"><p>x</p></foreignObject></svg>',
    '<math><mi data-tellr-hand-made="text">x</mi></math>',
    "<template><div data-tellr-hand-made='box'>t</div></template>",
    "<html><head><title>x</title></head><body data-tellr-hand='width'><p>y</p>",
    "<frameset><frame>",
    "\x00\x01�\U0001f600",
    '<div data-tellr-hand-made="box">' + "<div>" * 3000 + "deep",
    '<div data-tellr-hand="width" style="width: 1px">' * 3000,
]


@pytest.mark.parametrize("html", AWKWARD, ids=[f"awkward-{i}" for i in range(len(AWKWARD))])
def test_the_signature_never_raises(html):
    _sig(html)
    assert keeps_hand_edits(html, html) is True


# ===========================================================================
# keeps_hand_edits
# ===========================================================================


class TestKeepsHandEdits:
    PLAIN_EDITED = _swap(FLOW_ROW, TITLE, "Four steps from events to a model")

    @pytest.mark.parametrize(
        "original, candidate, kept",
        [
            (FLOW_ROW, PLAIN_EDITED, True),
            (MARKED, _slide(card1_title="Ingest data"), True),
            (MARKED, MARKED, True),
            (MARKED, _slide(card2=CARD2_HAND.replace("#ff0000", "#e8eeed")), False),
            (MARKED, FLOW_ROW, False),
            ("", "", True),
        ],
        ids=[
            "plain-slide-edited",
            "hand-marked-text-edited",
            "identical",
            "hand-fill-changed",
            "every-hand-edit-dropped",
            "empty",
        ],
    )
    def test_kept_exactly_when_the_signatures_are_equal(self, original, candidate, kept):
        assert keeps_hand_edits(original, candidate) is kept
        assert kept is (_sig(original) == _sig(candidate))

    def test_a_candidate_that_invents_a_hand_edit_on_a_plain_slide_is_not_kept(self):
        invented_marker = _swap(
            self.PLAIN_EDITED,
            '<h2 class="ad-title">',
            '<h2 class="ad-title" style="max-width: 600px" data-tellr-hand="max-width">',
        )
        invented_element = _swap(self.PLAIN_EDITED, FOOTER, BOX_HAND + FOOTER)

        assert keeps_hand_edits(FLOW_ROW, invented_marker) is False
        assert keeps_hand_edits(FLOW_ROW, invented_element) is False
