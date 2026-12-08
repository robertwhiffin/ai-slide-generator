"""Hand layout (movable boxes) in the PPTX export: a hand-edited slide exports as the stage shows.

Task 12's export check (task-12-brief.md Step 1, ruling J5 of task-12-context.md). One slide built
from ``tests/fixtures/hand_layout/flow_row.{html,css}`` carries, as literal stored HTML in the exact
formats the stage writes (PLAN-CORRECTIONS, Addenda (Task 3), (Task 4) and (Task 6)):

* card 1 moved: ``translate: 0px 48px``, marked ``translate``;
* card 2 resized as the bridge's resize writes it: ``width`` = round(S0 + dx), ``height`` =
  round(S0 + dy), ``margin-right`` / ``margin-bottom`` = round(M0 + S0 - S), ``flex: none``,
  ``max-width: none``, all marked, after the deck's own ``padding:12px``;
* card 3 with a hand ``background-color`` in a hex the fixture uses nowhere else;
* a hand-made box, ``addHandElement``'s shape for a deck with a card class, centred on the slide;
* a spacer in place of card 4, ``deleteElements``' shape: the card's own tag and class, hidden, no
  children, sized to its ``offsetWidth`` x ``offsetHeight``. It keeps the ``ad-card`` class, whose
  background and border would otherwise export.

The same fixture is exported unmoved, and ``ppt/slides/slide1.xml`` of each export is read back
(``slide_shapes``: every spTree child with its ``a:off`` / ``a:ext`` in CSS px, EMU / 9525).

The start sizes the edits are written from (card 2's CSS size, card 4's offset size) are read from
the unmoved document in the sidecar's own browser (``browser_each_layout_box``), as the bridge reads
them from the stage frame before it writes a resize or a spacer.

Gating: the snapshot engine's sidecar (node, ``services/pptx-emit-huashu/node_modules`` and a local
Chrome/Chromium), with the markers of ``tests/unit/test_export_svg_raster.py``'s huashu tests.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pytest

from src.utils.slide_number_tokens import substitute_slide_numbers
from tests.fixtures.export_snapshot_support import (
    Shape,
    browser_each_layout_box,
    build_pptx_guarded,
    requires_huashu_sidecar,
    slide_document,
    slide_shapes,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURE_DIR = REPO_ROOT / "tests" / "fixtures" / "hand_layout"
FLOW_ROW_HTML = (FIXTURE_DIR / "flow_row.html").read_text(encoding="utf-8")
FLOW_ROW_CSS = (FIXTURE_DIR / "flow_row.css").read_text(encoding="utf-8")

# What the GET resolves the fixture's image handle to: a data: URI, so the export loads nothing.
IMAGE_URI = (
    "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9a"
    "wAAAABJRU5ErkJggg=="
)

CARDS = ".ad-row > .ad-card"
# The card look flow_row.css gives `.ad-card`, as slide_shapes reads its colours.
CARD_FILL = "FFFFFF"
CARD_LINE = "E8EEED"
# The hand fill: a hex flow_row.{html,css} use nowhere.
HAND_FILL = "#7a3cf0"
# addHandElement for a deck with a card class: 320 x 200 centred on (640, 360), from the root's
# padding box, which is the slide's own box here (`.slide{position:absolute;inset:0}`, no border).
HAND_BOX = (480.0, 260.0, 320.0, 200.0)
# The resize card 2 carries, in slide px (the se handle dragged by this much).
RESIZE_BY = (40, 30)
MOVE_BY = 48
# CSS px. The snapshot writes the browser's boxes in whole EMU; a neighbour of the resized card or
# the spacer may shift by the sub-px the whole-px footprints round away.
TOLERANCE = 0.5
NEIGHBOUR_TOLERANCE = 1.0

FIXTURE_CARDS = (
    '<div class="ad-card">\n      <div class="ad-card-title">Ingest</div>',
    '<div class="ad-card" style="padding:12px">\n      <div class="ad-card-title">Prepare</div>',
    '<div class="ad-card">\n      <img class="ad-icon"',
)
CARD_4 = (
    '<div class="ad-card">\n      <div class="ad-card-title">Serve</div>\n'
    '      <div class="ad-cap">One endpoint, scaled on demand</div>\n    </div>'
)

Box = tuple[float, float, float, float]


def _document(body: str) -> str:
    """The export document for the slide as the app hands it over.

    Its image handle is resolved and its page tokens rendered, as the GET does.
    """
    return slide_document(
        substitute_slide_numbers(body.replace("{{image:abc123}}", IMAGE_URI), 1, 1),
        css=FLOW_ROW_CSS,
    )


def _export(document: str) -> list[Shape]:
    pptx, failures = build_pptx_guarded(
        "hand layout export", [{"html": document, "notes": "hand layout"}]
    )
    assert failures == [], f"huashu rejected the slide: {failures}"
    assert pptx, "huashu produced no pptx bytes"
    return slide_shapes(pptx, 0)  # ppt/slides/slide1.xml: the deck's one slide


def _box(shape: Shape) -> Box:
    return (shape.x, shape.y, shape.w, shape.h)


def _describe(shapes: list[Shape]) -> str:
    return "\n".join(
        f"  {s.kind:7} {s.geometry or '-':9} x={s.x:8.3f} y={s.y:8.3f} w={s.w:8.3f} h={s.h:8.3f} "
        f"fill={s.fill} line={s.line} text={s.text[:30]!r}"
        for s in shapes
    )


def _card_shapes(shapes: list[Shape]) -> list[Shape]:
    """The shapes stroked in the cards' border colour (each card's own box, not its text), by x."""
    return sorted(
        (s for s in shapes if s.kind == "shape" and s.line == CARD_LINE), key=lambda s: s.x
    )


def _close(a: float, b: float, tolerance: float = TOLERANCE) -> bool:
    return abs(a - b) <= tolerance


def _at(shapes: list[Shape], box: Box, tolerance: float = TOLERANCE) -> list[Shape]:
    return [s for s in shapes if all(_close(v, w, tolerance) for v, w in zip(_box(s), box))]


@dataclass(frozen=True)
class Exports:
    unmoved: list[Shape]
    edited: list[Shape]
    # The unmoved export's four card shapes, left to right.
    cards: list[Box]
    # How the export draws a card's box inside its border box (its stroke): dx, dy, dw, dh.
    inset: Box
    # Card 2: its CSS size before the resize, and what the edited slide writes.
    resized_from: tuple[float, float]
    resized_to: tuple[int, int]


def _edited_slide(layout: list[dict]) -> tuple[str, tuple[float, float], tuple[int, int]]:
    """flow_row with the five hand edits, written as the stage stores them."""
    html = FLOW_ROW_HTML
    for card in (*FIXTURE_CARDS, CARD_4):
        assert html.count(card) == 1, f"fixture drift: {card!r} is not in flow_row.html once"

    # The bridge's resize (layoutBridge.ts resizeAxis / resizeTo) for card 2 (content-box): S0 is
    # its CSS size, the border box less padding and borders; M0 is 0.
    card_2 = layout[1]
    start = (
        card_2["w"]
        - card_2["padding"]["left"]
        - card_2["padding"]["right"]
        - card_2["border"]["left"]
        - card_2["border"]["right"],
        card_2["h"]
        - card_2["padding"]["top"]
        - card_2["padding"]["bottom"]
        - card_2["border"]["top"]
        - card_2["border"]["bottom"],
    )
    width = round(start[0] + RESIZE_BY[0])
    height = round(start[1] + RESIZE_BY[1])
    margin_right = round(start[0] - width)
    margin_bottom = round(start[1] - height)
    # deleteElements' spacer for card 4: its offset size, its margins (none).
    spacer = (int(layout[3]["offset_w"]), int(layout[3]["offset_h"]))

    html = html.replace(
        FIXTURE_CARDS[0],
        f'<div class="ad-card" style="translate: 0px {MOVE_BY}px" data-tellr-hand="translate">\n'
        '      <div class="ad-card-title">Ingest</div>',
    )
    html = html.replace(
        FIXTURE_CARDS[1],
        f'<div class="ad-card" style="padding:12px; width: {width}px; height: {height}px; '
        f"margin-right: {margin_right}px; margin-bottom: {margin_bottom}px; "
        'flex: none; max-width: none" '
        'data-tellr-hand="width height margin-right margin-bottom flex max-width">\n'
        '      <div class="ad-card-title">Prepare</div>',
    )
    html = html.replace(
        FIXTURE_CARDS[2],
        f'<div class="ad-card" style="background-color: {HAND_FILL}" '
        'data-tellr-hand="background-color">\n'
        '      <img class="ad-icon"',
    )
    html = html.replace(
        CARD_4,
        '<div class="ad-card" data-tellr-hand-made="spacer" aria-hidden="true" '
        'style="visibility: hidden; box-sizing: border-box; margin: 0px 0px 0px 0px; '
        f'width: {spacer[0]}px; height: {spacer[1]}px; flex: none" '
        'data-tellr-hand="width height flex"></div>',
    )
    # addHandElement appends the new box as the last child of the slide root.
    root_end = html.rindex("</div>")
    html = (
        html[:root_end] + '<div class="ad-card" data-tellr-hand-made="box" '
        'style="box-sizing: border-box; margin: 0px; '
        'width: 320px; height: 200px; position: absolute; left: 480px; top: 260px" '
        'data-tellr-hand="width height position left top"></div>\n' + html[root_end:]
    )
    return html, start, (width, height)


@pytest.fixture(scope="module")
def exports() -> Exports:
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("HUASHU_PIPELINE_ENABLED", "1")
        document = _document(FLOW_ROW_HTML)
        layout = browser_each_layout_box(document, CARDS)
        assert len(layout) == 4, "fixture drift: flow_row has four cards"
        unmoved = _export(document)
        card_shapes = _card_shapes(unmoved)
        assert len(card_shapes) == 4, (
            "harness check: the unmoved export draws each card's box\n" + _describe(unmoved)
        )
        # Harness check: each card's shape is its border box, inset alike by the stroke.
        insets = [
            (s.x - b["x"], s.y - b["y"], b["w"] - s.w, b["h"] - s.h)
            for s, b in zip(card_shapes, layout)
        ]
        for inset in insets:
            assert all(_close(v, w, 0.01) for v, w in zip(inset, insets[0])), insets
            assert all(0 <= v <= 2 for v in inset), insets
        html, resized_from, resized_to = _edited_slide(layout)
        edited = _export(_document(html))
    return Exports(
        unmoved=unmoved,
        edited=edited,
        cards=[_box(s) for s in card_shapes],
        inset=insets[0],
        resized_from=resized_from,
        resized_to=resized_to,
    )


@pytest.mark.slow
@requires_huashu_sidecar
class TestHandLayoutExport:
    def test_the_moved_card_sits_48_px_below_where_the_unmoved_export_puts_it(
        self, exports: Exports
    ) -> None:
        x, y, w, h = exports.cards[0]
        # Its own box (the card-stroked shape), found by its place across the row and its size.
        moved = [
            s
            for s in _card_shapes(exports.edited)
            if _close(s.x, x, NEIGHBOUR_TOLERANCE)
            and _close(s.w, w, NEIGHBOUR_TOLERANCE)
            and _close(s.h, h, NEIGHBOUR_TOLERANCE)
        ]
        assert len(moved) == 1, f"card 1's own shape, near x={x:.3f} w={w:.3f}\n" + _describe(
            exports.edited
        )
        (card,) = moved
        assert abs(card.y - (y + MOVE_BY)) <= TOLERANCE, (
            f"card 1's shape is at y={card.y:.3f}; the unmoved export puts it at {y:.3f}, "
            f"so it should be at {y + MOVE_BY:.3f}"
        )
        assert abs(card.x - x) <= TOLERANCE, f"card 1's shape is at x={card.x:.3f}, unmoved {x:.3f}"
        # Its text moved with it.
        (title,) = [s for s in exports.edited if s.kind == "text" and s.text.strip() == "Ingest"]
        (unmoved_title,) = [
            s for s in exports.unmoved if s.kind == "text" and s.text.strip() == "Ingest"
        ]
        assert abs(title.y - (unmoved_title.y + MOVE_BY)) <= TOLERANCE
        assert abs(title.x - unmoved_title.x) <= TOLERANCE

    def test_the_resized_card_has_its_new_extent(self, exports: Exports) -> None:
        x, y, w, h = exports.cards[1]
        (from_w, from_h), (to_w, to_h) = exports.resized_from, exports.resized_to
        # Its left and top edges stay; its box grows by exactly what its CSS size grew.
        expected = (x, y, w + (to_w - from_w), h + (to_h - from_h))
        resized = _at(_card_shapes(exports.edited), expected)
        assert len(resized) == 1, (
            f"card 2's shape at {tuple(round(v, 3) for v in expected)}: its CSS size went from "
            f"{from_w:.3f} x {from_h:.3f} to {to_w} x {to_h}\n" + _describe(exports.edited)
        )

    def test_the_hand_fill_is_the_filled_cards_fill(self, exports: Exports) -> None:
        filled = _at(_card_shapes(exports.edited), exports.cards[2], NEIGHBOUR_TOLERANCE)
        assert len(filled) == 1, f"card 3's shape at {exports.cards[2]}\n" + _describe(
            exports.edited
        )
        hand_fill = HAND_FILL.removeprefix("#").upper()
        assert filled[0].fill == hand_fill, (
            f"card 3's fill is {filled[0].fill}, the hand fill is {HAND_FILL}"
        )
        assert all(s.fill != hand_fill for s in exports.unmoved), (
            "harness check: the hex is the hand edit's"
        )

    def test_the_hand_made_box_is_a_shape_at_its_place(self, exports: Exports) -> None:
        dx, dy, dw, dh = exports.inset
        x, y, w, h = HAND_BOX
        # Drawn as the cards are: its border box, inset by the same stroke.
        expected = (x + dx, y + dy, w - dw, h - dh)
        boxes = _at(exports.edited, expected)
        assert len(boxes) == 1, (
            f"the hand-made box's shape at {expected} (its box {HAND_BOX})\n"
            + _describe(exports.edited)
        )
        (box,) = boxes
        assert box.kind == "shape"
        assert (box.fill, box.line) == (CARD_FILL, CARD_LINE), "the box takes the deck's card look"

    def test_no_shape_is_written_for_the_spacer(self, exports: Exports) -> None:
        x, y, w, h = exports.cards[3]

        def centred_in_card_4(s: Shape) -> bool:
            cx, cy = s.x + s.w / 2, s.y + s.h / 2
            return x <= cx <= x + w and y <= cy <= y + h

        # Harness check: unmoved, card 4 is drawn there (its box and its text).
        assert len([s for s in exports.unmoved if centred_in_card_4(s)]) >= 2, _describe(
            exports.unmoved
        )
        # Edited, the spacer keeps the `ad-card` class but is hidden: nothing is drawn there.
        assert _at(exports.edited, exports.cards[3], NEIGHBOUR_TOLERANCE) == [], (
            "a shape at the deleted card's box\n" + _describe(exports.edited)
        )
        drawn = [s for s in exports.edited if centred_in_card_4(s)]
        assert drawn == [], "something is drawn where the deleted card was\n" + _describe(drawn)
        assert len(_card_shapes(exports.edited)) == 4, (
            "card-stroked boxes: cards 1-3 and the hand-made box, none for the spacer\n"
            + _describe(exports.edited)
        )
