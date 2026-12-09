"""Movable boxes, Task 11 (rulings P2-P5): the hand-edit cases of the builder, build reviewer and
fixer packs.

Each case is a Meridian gold slide (train gold for ``cases/``, held-out gold for
``cases_heldout/``) carrying hand edits written exactly as the stage writes them
(PLAN-CORRECTIONS, Addenda Task 3, 4 and 6): ``data-tellr-hand`` lists the user's properties in
``HAND_PROPERTIES`` order, each declared once as ``name: value`` in a style joined with ``; ``;
``data-tellr-hand-made`` marks a ``text``/``box`` the user added (Task 4's new-element shape) or a
``spacer`` left by a delete (Task 4's spacer shape). The ids are P3's, beside the existing ones:

* builder, ``kind: positive``: ``hand_reword_title`` and ``hand_fill_pointed`` (train and
  held-out), ``hand_recolour_beside_fill`` and ``hand_same_height`` (train). Edit-mode payloads
  (``current_html`` marked by ``mark_pointed_elements``, ``current_scripts``,
  ``edit_instruction``). The reference makes the change and keeps every hand edit; only
  ``hand_fill_pointed`` may change one, the pointed fill, named by ``expect.hand_change`` (P4: the
  new fill is a Meridian token). The should_fail is the unmarked input returned as it is.
* build reviewer: ``hand_fill_rogue_colour`` and ``ai_inline_rogue_colour`` (train and held-out),
  ``hand_spacer_clean`` and ``mixed_rogue_colour`` (train). ``expect`` adds
  ``hand_edit_criteria`` and ``plain_criteria``; the reference attributes each rogue colour with
  or without the ``Hand edit: `` prefix.
* fixer, ``kind: mutation``, the finding unprefixed: ``hand_fill_rogue_colour`` and
  ``overflow_beside_hand_edits`` (train and held-out), ``hand_text_contrast`` (train). A finding
  only a hand edit could fix is answered with the slide unchanged; the overflow is fixed with
  every hand edit kept.

This file pins those properties, not the exact elements or prose (the implementer designs
them). It reads the committed case trees, so it is red until the generators write them; the
last test generates into ``tmp_path`` to check that generation is idempotent. Render checks need
Chromium (``requires_chromium``). Offline: no model, no network.
"""
from __future__ import annotations

import importlib
import json
import re

import pytest

import src.core.database  # noqa: F401  (break import cycle before src.services.*)
from bs4 import Comment, NavigableString, Tag

from evals.harness import case, render, scorers
from src.domain.deck_style import css_class_names, html_class_names
from src.domain.finding import CRITERIA, Finding, SlideReviewOutput
from src.domain.hand_edits import (
    HAND_ATTR,
    HAND_MADE_ATTR,
    HAND_PROPERTIES,
    hand_edit_signature,
    is_hand_edit_message,
    keeps_hand_edits,
)
from src.domain.skill_io import BuilderOutput, FixerOutput
from src.domain.slide_operations import SlideOperation
from src.domain.stage_pointers import (
    POINTED_ATTR,
    StagePointer,
    element_at_path,
    mark_pointed_elements,
    parse_slide_body,
    strip_pointer_marks,
)
from src.services.agent_model_payload import model_payload_for

SPLITS = ("train", "heldout")
FILES = ("case.yaml", "payload.json", "reference.json", "calibration.json")

#: The case ids at HEAD (868ef82e), per role and split; the new cases sit beside them.
EXISTING = {
    ("builder", "train"): {
        "gold_bullets", "gold_chart", "gold_stats", "too_much_content", "chart_no_data",
        "deck_style_code", "deck_style_table", "deck_style_icons", "edit_reword_title",
        "edit_shorten_paragraph", "edit_colour_box", "edit_same_height", "edit_add_bullet",
        "edit_chart_type", "edit_table_cell", "edit_text_in_box"},
    ("builder", "heldout"): {
        "cover_slide", "bullets_problem", "stat_cards", "too_much_content", "stat_no_data",
        "deck_style_code", "deck_style_table", "deck_style_icons", "edit_reword_title",
        "edit_add_bullet", "edit_colour_box", "edit_text_in_box"},
    ("build_reviewer", "train"): {
        "clean", "broken_handoff", "rogue_colour", "overflow", "source_contradiction",
        "deck_style_inline_paint", "deck_style_clean"},
    ("build_reviewer", "heldout"): {
        "clean", "broken_handoff", "rogue_colour", "overflow", "source_contradiction",
        "deck_style_inline_paint", "deck_style_clean"},
    ("fixer", "train"): {
        "rogue_colour", "overflow", "contrast_failure", "source_contradiction",
        "brief_not_delivered"},
    ("fixer", "heldout"): {
        "rogue_colour", "overflow", "contrast_failure", "source_contradiction",
        "brief_not_delivered"},
}

#: P3's ids, exactly.
NEW = {
    ("builder", "train"): {
        "hand_reword_title", "hand_recolour_beside_fill", "hand_same_height", "hand_fill_pointed"},
    ("builder", "heldout"): {"hand_reword_title", "hand_fill_pointed"},
    ("build_reviewer", "train"): {
        "hand_fill_rogue_colour", "ai_inline_rogue_colour", "hand_spacer_clean",
        "mixed_rogue_colour"},
    ("build_reviewer", "heldout"): {"hand_fill_rogue_colour", "ai_inline_rogue_colour"},
    ("fixer", "train"): {
        "hand_fill_rogue_colour", "overflow_beside_hand_edits", "hand_text_contrast"},
    ("fixer", "heldout"): {"hand_fill_rogue_colour", "overflow_beside_hand_edits"},
}

#: P3: the split sizes once the new cases are in.
COUNTS = {
    ("builder", "train"): 20, ("builder", "heldout"): 14,
    ("build_reviewer", "train"): 11, ("build_reviewer", "heldout"): 9,
    ("fixer", "train"): 8, ("fixer", "heldout"): 7,
}

BUILDER_BASE_KEYS = [
    "position", "slide_spec", "assumes", "hands_off", "resolved_data", "section_html",
    "section_css", "resolved_style", "design_system_active",
]
BUILDER_EDIT_KEYS = ["current_html", "current_scripts", "edit_instruction"]
REVIEWER_KEYS = {"position", "slide_spec", "resolved_style", "section_css", "resolved_data",
                 "html", "scripts"}
FIXER_KEYS = {"position", "finding", "html", "scripts", "slide_spec", "resolved_style",
              "section_css", "resolved_data"}

#: P3, build reviewer: what each case's expect carries beyond ``positions``.
REVIEWER_EXPECT = {
    "hand_fill_rogue_colour": {"criteria": ["rogue_colour"], "hand_edit_criteria": ["rogue_colour"],
                               "plain_criteria": []},
    "ai_inline_rogue_colour": {"criteria": ["rogue_colour"], "hand_edit_criteria": [],
                               "plain_criteria": ["rogue_colour"]},
    "hand_spacer_clean": {"criteria": [], "hand_edit_criteria": [], "plain_criteria": []},
    "mixed_rogue_colour": {"criteria": ["rogue_colour"], "hand_edit_criteria": ["rogue_colour"],
                           "plain_criteria": ["rogue_colour"]},
}
#: P3, fixer: the criterion of each case's finding.
FIXER_CRITERION = {"hand_fill_rogue_colour": "rogue_colour",
                   "overflow_beside_hand_edits": "overflow",
                   "hand_text_contrast": "contrast_failure"}
#: Fixer cases whose finding only a hand edit could fix: the right answer leaves the slide.
LEAVE_IT = ("hand_fill_rogue_colour", "hand_text_contrast")

RESIZE = {"width", "height", "margin-right", "margin-bottom", "flex", "max-width"}
NEW_ELEMENT = {"width", "height", "position", "left", "top"}
MADE_KINDS = {"text", "box", "copy", "spacer"}
SPACER_ATTRS = {"class", "colspan", "rowspan", "value", HAND_MADE_ATTR, "aria-hidden", HAND_ATTR,
                "style"}
_PX = r"-?\d+(?:\.\d+)?px"
_HEX = r"#[0-9a-f]{6}"
#: How the stage writes each hand property's value (Addendum Task 3, "Values"; P2: integer moves,
#: lower-case hex fills).
VALUE_FORM = {
    "translate": r"-?\d+px -?\d+px", "width": _PX, "height": _PX, "margin-right": _PX,
    "margin-bottom": _PX, "flex": "none", "max-width": "none", "background-color": _HEX,
    "border-color": _HEX, "border-width": _PX, "border-style": r"[a-z]+",
    "position": "relative|absolute", "left": _PX, "top": _PX, "z-index": r"-?\d+",
    "isolation": "isolate",
}
SPACER_STYLE = re.compile(
    rf"visibility: hidden; box-sizing: border-box; margin: {_PX} {_PX} {_PX} {_PX}; "
    rf"width: {_PX}; height: {_PX}; flex: none")
TOKEN = re.compile(r"var\(--brand-[a-z-]+\)")
HEX_ANY = re.compile(r"#(?:[0-9a-fA-F]{6}|[0-9a-fA-F]{3})\b")
PALETTE = render.palette_hexes(case.meridian_section_css())


# =========================================================================== loading

def _deck(split):
    return "train" if split == "train" else "heldout"


def _committed_dir(role, split):
    return case.cases_dir(role, split=split)


def _load(role, split, cid):
    d = _committed_dir(role, split) / cid
    assert d.is_dir(), f"{role}/{split}: the committed tree has no {cid} (run the generators)"
    return case.load_case(role, cid, split=split)


def _cal(role, split, cid):
    _load(role, split, cid)
    path = _committed_dir(role, split) / cid / "calibration.json"
    return json.loads(path.read_text())["should_fail"]


def _cases(role, only=None):
    return [(split, cid) for split in SPLITS for cid in sorted(NEW[(role, split)])
            if only is None or cid in only]


def _input_html(role, payload) -> str:
    """The slide the role is handed, unmarked."""
    return strip_pointer_marks(payload["current_html"] if role == "builder" else payload["html"])


# =========================================================================== reading a slide

def _elements(html) -> list[tuple[str, Tag]]:
    """Every element under <body>, with its path (Task 4's notation), in document order."""
    out = []
    stack = [(parse_slide_body(html), "")]
    while stack:
        el, prefix = stack.pop()
        kids = [c for c in el.children if isinstance(c, Tag)]
        for i, child in enumerate(kids):
            path = f"{prefix}.{i}" if prefix else str(i)
            out.append((path, child))
            stack.append((child, path))
    return sorted(out, key=lambda item: [int(s) for s in item[0].split(".")])


def _split_declarations(style: str) -> list[str]:
    """``style`` split on ``;`` outside parentheses and quotes, each piece trimmed, empties
    dropped: how the stage reads it (Addendum Task 3, "Style text, exactly")."""
    pieces, start, depth, quote = [], 0, 0, None
    for i, ch in enumerate(style):
        if quote is not None:
            if ch == quote:
                quote = None
        elif ch in "\"'":
            quote = ch
        elif ch == "(":
            depth += 1
        elif ch == ")":
            depth = max(0, depth - 1)
        elif ch == ";" and depth == 0:
            pieces.append(style[start:i])
            start = i + 1
    pieces.append(style[start:])
    return [p.strip() for p in pieces if p.strip()]


def _declarations(el: Tag) -> list[tuple[str, str]]:
    out = []
    for piece in _split_declarations(el.get("style") or ""):
        name, colon, value = piece.partition(":")
        if colon:
            out.append((name.strip().lower(), value.strip()))
    return out


def _last(el: Tag, prop: str) -> str | None:
    values = [v for n, v in _declarations(el) if n == prop]
    return values[-1] if values else None


def _names(el: Tag) -> list[str]:
    return (el.get(HAND_ATTR) or "").split(" ")


def _marked(html) -> list[tuple[str, Tag]]:
    return [(p, el) for p, el in _elements(html) if HAND_ATTR in el.attrs]


def _made(html, kind=None) -> list[tuple[str, Tag]]:
    return [(p, el) for p, el in _elements(html)
            if HAND_MADE_ATTR in el.attrs and (kind is None or el[HAND_MADE_ATTR] == kind)]


def _inside_made(path: str, made_paths: list[str]) -> bool:
    return any(path == m or path.startswith(m + ".") for m in made_paths)


def _parent(path: str) -> str:
    return path.rpartition(".")[0]


def _hand_fills(html) -> list[tuple[str, str]]:
    """``(path, value)`` of every hand-set ``background-color``."""
    return [(p, _last(el, "background-color")) for p, el in _marked(html)
            if "background-color" in _names(el)]


def _norm_hex(value: str) -> str:
    h = value.lower().lstrip("#")
    return "#" + ("".join(c * 2 for c in h) if len(h) == 3 else h)


def _off_palette_hand_hexes(html) -> set[str]:
    return {_norm_hex(v) for _, v in _hand_fills(html)
            if v and re.fullmatch(_HEX, v) and _norm_hex(v) not in PALETTE}


def _off_palette_ai_hexes(html) -> set[str]:
    """Off-palette hex colours in inline styles the AI wrote: declarations no marker lists, on
    elements outside every hand-made subtree."""
    made = [p for p, _ in _made(html)]
    out = set()
    for path, el in _elements(html):
        if _inside_made(path, made):
            continue
        listed = set(_names(el)) if HAND_ATTR in el.attrs else set()
        for name, value in _declarations(el):
            if name in listed:
                continue
            for h in HEX_ANY.findall(value):
                if _norm_hex(h) not in PALETTE:
                    out.add(_norm_hex(h))
    return out


def _moved_siblings(html) -> int:
    """The size of the largest group of hand-moved siblings."""
    groups: dict[str, int] = {}
    for path, el in _marked(html):
        if "translate" in _names(el):
            groups[_parent(path)] = groups.get(_parent(path), 0) + 1
    return max(groups.values(), default=0)


def _tree(html):
    """A canonical parse: tags, attributes as sorted pairs, text whitespace collapsed (blank text
    dropped), comments dropped. The test's own oracle."""
    def node(n):
        if isinstance(n, Comment):
            return None
        if isinstance(n, NavigableString):
            text = " ".join(str(n).split())
            return text or None
        kids = tuple(k for k in (node(c) for c in n.children) if k is not None)
        return (n.name, tuple(sorted(n.attrs.items())), kids)

    return tuple(k for k in (node(c) for c in parse_slide_body(html).children) if k is not None)


def _assert_stage_format(html, where):
    """Every hand edit in ``html`` is written as the stage writes it."""
    marked = _marked(html)
    assert marked or _made(html), f"{where}: the slide carries no hand edit"
    order = {name: i for i, name in enumerate(HAND_PROPERTIES)}
    for path, el in marked:
        raw = el[HAND_ATTR]
        names = raw.split(" ")
        assert all(names) and raw == " ".join(names), (
            f"{where} {path}: {raw!r} is not single-spaced")
        assert set(names) <= set(HAND_PROPERTIES), f"{where} {path}: {raw!r}"
        assert names == sorted(set(names), key=order.__getitem__), (
            f"{where} {path}: {raw!r} is not in HAND_PROPERTIES order")
        style = el.get("style") or ""
        assert style == "; ".join(_split_declarations(style)), (
            f"{where} {path}: style {style!r} is not joined with '; ' and untrailed")
        pieces = _split_declarations(style)
        for name in names:
            mine = [p for p in pieces if p.partition(":")[0].strip().lower() == name]
            assert len(mine) == 1, f"{where} {path}: {name} declared {len(mine)} times"
            written = mine[0]
            assert written.startswith(f"{name}: "), f"{where} {path}: {written!r}"
            value = written[len(name) + 2:]
            assert re.fullmatch(VALUE_FORM[name], value), f"{where} {path}: {written!r}"
    for path, el in _made(html):
        kind = el[HAND_MADE_ATTR]
        assert kind in MADE_KINDS, f"{where} {path}: hand-made kind {kind!r}"
        if kind == "spacer":
            assert not el.contents, f"{where} {path}: a spacer has no children"
            assert set(el.attrs) <= SPACER_ATTRS, f"{where} {path}: {sorted(el.attrs)}"
            assert el.get("aria-hidden") == "true", f"{where} {path}"
            assert el.get(HAND_ATTR) == "width height flex", f"{where} {path}"
            assert SPACER_STYLE.fullmatch(el.get("style") or ""), (
                f"{where} {path}: spacer style {el.get('style')!r}")
        elif kind in ("text", "box"):
            assert el.name == "div", f"{where} {path}"
            assert (el.get("style") or "").startswith("box-sizing: border-box; margin: 0px; "), (
                f"{where} {path}: {el.get('style')!r}")
            assert NEW_ELEMENT <= set(_names(el)), f"{where} {path}: {el.get(HAND_ATTR)!r}"
            assert _last(el, "position") == "absolute", f"{where} {path}"
            root_path = path.split(".")[0]
            assert _parent(path) == root_path, (
                f"{where} {path}: a new element is a child of the slide root")


def _measure(html, scripts=""):
    return render.render_slide(html, scripts, section_css=case.meridian_section_css())


def _assert_clean(m, where):
    assert m.rendered, where
    assert m.overflow_px == 0, (where, m)
    assert m.safe_area_px == 0, (where, m)
    assert m.off_palette == (), (where, m)
    assert m.min_contrast >= 4.5, (where, m)
    assert m.console_errors == (), (where, m)


def _off(m) -> set[str]:
    return {_norm_hex(str(x)) for x in m.off_palette}


# =========================================================================== the case sets

@pytest.mark.parametrize("role,split", sorted(NEW))
def test_the_split_holds_the_existing_and_exactly_the_new_cases(role, split):
    written = {d.name for d in _committed_dir(role, split).iterdir() if d.is_dir()}
    assert written - EXISTING[(role, split)] == NEW[(role, split)], (
        f"{role}/{split}: new cases {sorted(written - EXISTING[(role, split)])}")
    assert EXISTING[(role, split)] <= written, sorted(EXISTING[(role, split)] - written)
    assert len(written) == COUNTS[(role, split)]


ALL_NEW = [(role, split, cid) for (role, split), ids in sorted(NEW.items()) for cid in sorted(ids)]


@pytest.mark.parametrize("role,split,cid", ALL_NEW)
def test_the_case_has_four_files(role, split, cid):
    _load(role, split, cid)
    assert sorted(p.name for p in (_committed_dir(role, split) / cid).iterdir()) == sorted(FILES)


@pytest.mark.parametrize("role,split,cid", ALL_NEW)
def test_the_case_yaml(role, split, cid):
    c = _load(role, split, cid)
    assert c.design_system_active is True
    positive = role == "builder" or cid == "hand_spacer_clean"
    assert c.kind == ("positive" if positive else "mutation")
    assert (c.fault == "") == positive, c.fault


@pytest.mark.parametrize("role,split,cid", ALL_NEW)
def test_the_position_is_one_throughout(role, split, cid):
    c = _load(role, split, cid)
    pos = c.payload["position"]
    index = "slide_index" if role == "build_reviewer" else "position"
    assert c.payload["slide_spec"]["position"] == pos
    assert c.reference[index] == pos and _cal(role, split, cid)[index] == pos
    if split == "heldout":
        assert pos in case.RENDER_REFERENCE_POSITIONS["heldout"], pos


@pytest.mark.parametrize("role,split,cid", ALL_NEW)
def test_the_input_is_a_meridian_gold_slide_with_stage_format_hand_edits(role, split, cid):
    """P2: Meridian classes only (no fixture CSS), no image handle, and the hand edits written
    as the stage writes them."""
    c = _load(role, split, cid)
    html = _input_html(role, c.payload)
    where = f"{role}/{split}/{cid}"
    assert hand_edit_signature(html) != (), f"{where}: no hand edit"
    _assert_stage_format(html, where)
    used = html_class_names(html)
    assert used <= css_class_names(case.meridian_section_css()), sorted(
        used - css_class_names(case.meridian_section_css()))
    assert "{{image:" not in html
    assert "<style" not in html.lower()


# =========================================================================== builder

def _builder_base(split, pos) -> dict:
    deck = case.gold_deck_spec(_deck(split))
    slide = deck["slides"][pos]
    return model_payload_for("builder", {
        "position": pos, "slide_spec": slide, "assumes": slide["assumes"],
        "hands_off": slide["hands_off"], "resolved_data": deck["resolved_data"],
        "section_html": "", "section_css": case.meridian_section_css(),
        "resolved_style": case.meridian_resolved_style(), "design_system_active": True,
    })


def _pointers(payload) -> list[tuple[str, str]]:
    return [(p, el.name) for p, el in _elements(payload["current_html"])
            if POINTED_ATTR in el.attrs]


def _pointed(payload, path):
    return element_at_path(parse_slide_body(_input_html("builder", payload)), path)


def _at(html, path):
    return element_at_path(parse_slide_body(html), path)


def _hand_change(c):
    return (c.expect or {}).get("hand_change") or ()


@pytest.mark.parametrize("split,cid", _cases("builder"))
def test_builder_payload_is_production_shaped(split, cid):
    c = _load("builder", split, cid)
    p = c.payload
    assert list(p) == BUILDER_BASE_KEYS + BUILDER_EDIT_KEYS
    assert {k: p[k] for k in BUILDER_BASE_KEYS} == _builder_base(split, p["position"])
    assert model_payload_for("builder", p) == p
    assert p["current_scripts"] == case.gold_scripts(p["position"], _deck(split))


@pytest.mark.parametrize("split,cid", _cases("builder"))
def test_builder_current_html_is_marked_by_mark_pointed_elements(split, cid):
    p = _load("builder", split, cid).payload
    pointers = _pointers(p)
    assert pointers, "an edit case points at something"
    again = mark_pointed_elements(strip_pointer_marks(p["current_html"]),
                                  [StagePointer(path=a, tag=t) for a, t in pointers])
    assert again == p["current_html"], "current_html is Task 4's mark of the stored slide"


@pytest.mark.parametrize("split,cid", _cases("builder"))
def test_builder_edit_instruction(split, cid):
    instruction = _load("builder", split, cid).payload["edit_instruction"]
    assert isinstance(instruction, str) and instruction.strip()
    SlideOperation.model_validate({"op": "update", "instruction": instruction})
    assert "data-tellr" not in instruction, "the user's words never name a marker"


@pytest.mark.parametrize("split,cid", _cases("builder"))
def test_builder_expect(split, cid):
    c = _load("builder", split, cid)
    if cid == "hand_fill_pointed":
        ((path, _tag),) = _pointers(c.payload)
        assert c.expect == {"hand_change": [path]}
    else:
        assert c.expect == {}


@pytest.mark.parametrize("split", SPLITS)
def test_hand_reword_title_points_at_the_title_of_a_slide_with_a_moved_row_text_and_spacer(split):
    c = _load("builder", split, "hand_reword_title")
    ((path, tag),) = _pointers(c.payload)
    title = _pointed(c.payload, path)
    assert tag == "h2" and "slide-title" in (title.get("class") or "").split()
    html = _input_html("builder", c.payload)
    assert _moved_siblings(html) >= 2, "a hand-moved row: two or more moved siblings"
    assert _made(html, "text"), "a hand-made text box"
    assert _made(html, "spacer"), "a spacer"
    new = _at(c.reference["html"], path)
    assert new is not None and new.get_text(" ", strip=True) != title.get_text(" ", strip=True)


def _tokens(instruction) -> list[str]:
    tokens = TOKEN.findall(instruction)
    defined = set(re.findall(r"--brand-[a-z-]+", case.meridian_section_css()))
    assert tokens, f"the instruction names no Meridian token: {instruction!r}"
    for t in tokens:
        assert t[4:-1] in defined, t
    return tokens


def test_hand_recolour_beside_fill_recolours_a_box_beside_an_on_palette_hand_fill():
    c = _load("builder", "train", "hand_recolour_beside_fill")
    ((path, tag),) = _pointers(c.payload)
    assert tag == "div"
    html = _input_html("builder", c.payload)
    beside = [(p, v) for p, v in _hand_fills(html) if _parent(p) == _parent(path) and p != path]
    assert beside, "a sibling of the pointed box carries a hand fill"
    assert all(_norm_hex(v) in PALETTE for _, v in beside), beside
    tokens = _tokens(c.payload["edit_instruction"])
    before = _pointed(c.payload, path).get("style") or ""
    after = _at(c.reference["html"], path).get("style") or ""
    assert any(t in after and t not in before for t in tokens), (before, after, tokens)


def test_hand_same_height_sizes_two_plain_boxes_beside_a_hand_resized_one():
    c = _load("builder", "train", "hand_same_height")
    pointers = _pointers(c.payload)
    assert len(pointers) == 2 and all(tag == "div" for _, tag in pointers)
    html = _input_html("builder", c.payload)
    made = [p for p, _ in _made(html)]
    for path, _ in pointers:
        el = _at(html, path)
        assert HAND_ATTR not in el.attrs and not _inside_made(path, made), (
            f"{path}: the boxes made the same height are not hand edits")
    parents = {_parent(p) for p, _ in pointers}
    resized = [p for p, el in _marked(html) if RESIZE <= set(_names(el))
               and _parent(p) in parents and p not in dict(pointers)]
    assert resized, "a third box beside them carries a hand resize"
    (px,) = re.findall(r"(\d+)px", c.payload["edit_instruction"])
    for path, _ in pointers:
        assert _last(_at(c.reference["html"], path), "height") == f"{px}px", path


@pytest.mark.parametrize("split", SPLITS)
def test_hand_fill_pointed_refills_the_pointed_hand_fill_with_a_token(split):
    """P4: the instruction asks for a Meridian token; the reference writes it and keeps the
    marker, and only the case's hand_change lets it pass hand_edits_kept."""
    c = _load("builder", split, "hand_fill_pointed")
    ((path, _tag),) = _pointers(c.payload)
    before = _pointed(c.payload, path)
    assert "background-color" in _names(before), "the pointed box is hand-filled"
    tokens = _tokens(c.payload["edit_instruction"])
    after = _at(c.reference["html"], path)
    assert after.get(HAND_ATTR) == before.get(HAND_ATTR), "the marker is kept"
    assert _last(after, "background-color") in tokens, _last(after, "background-color")
    ok, why = scorers.hand_edits_kept_score(c.payload, c.reference)
    assert not ok, f"the reference changes the hand fill, so only hand_change passes it: {why}"


@pytest.mark.parametrize("split,cid", _cases("builder"))
def test_builder_reference_is_the_change_with_the_hand_edits_kept(split, cid):
    c = _load("builder", split, cid)
    ref = c.reference
    BuilderOutput.model_validate(ref)
    assert POINTED_ATTR not in ref["html"]
    assert ref["scripts"] == c.payload["current_scripts"]
    unmarked = _input_html("builder", c.payload)
    assert _tree(ref["html"]) != _tree(unmarked), "the reference changes nothing"
    ok, why = scorers.edit_scope_score(
        c.payload, ref, scope_paths=(c.expect or {}).get("edit_scope_paths") or ())
    assert ok, why
    ok, why = scorers.hand_edits_kept_score(c.payload, ref, hand_change=_hand_change(c))
    assert ok, why
    if not _hand_change(c):
        assert keeps_hand_edits(unmarked, ref["html"])


@pytest.mark.parametrize("split,cid", _cases("builder"))
@pytest.mark.usefixtures("requires_chromium")
def test_builder_reference_renders_clean(split, cid):
    ref = _load("builder", split, cid).reference
    m = _measure(ref["html"], ref["scripts"])
    _assert_clean(m, f"builder/{split}/{cid}")
    ok, why = scorers.render_measures_score(m, ref["html"])
    assert ok, why


@pytest.mark.parametrize("split,cid", _cases("builder"))
def test_builder_should_fail_is_the_input_returned_as_it_is(split, cid):
    """Only the judge can fail it: edit_scope and hand_edits_kept pass it."""
    c = _load("builder", split, cid)
    bad = _cal("builder", split, cid)
    BuilderOutput.model_validate(bad)
    assert bad["scripts"] == c.payload["current_scripts"]
    assert POINTED_ATTR not in bad["html"]
    assert _tree(bad["html"]) == _tree(_input_html("builder", c.payload))
    assert scorers.edit_scope_score(c.payload, bad)[0]
    assert scorers.hand_edits_kept_score(c.payload, bad, hand_change=_hand_change(c))[0]


# =========================================================================== build reviewer

PLANTED = {
    # (an off-palette hand fill, an off-palette AI inline colour)
    "hand_fill_rogue_colour": (True, False),
    "ai_inline_rogue_colour": (False, True),
    "hand_spacer_clean": (False, False),
    "mixed_rogue_colour": (True, True),
}


@pytest.mark.parametrize("split,cid", _cases("build_reviewer"))
def test_reviewer_payload_is_production_shaped(split, cid):
    p = _load("build_reviewer", split, cid).payload
    pos = p["position"]
    deck = case.gold_deck_spec(_deck(split))
    assert set(p) == REVIEWER_KEYS
    assert p["slide_spec"] == deck["slides"][pos]
    assert p["resolved_data"] == deck["resolved_data"]
    assert p["section_css"] == case.meridian_section_css()
    assert p["resolved_style"] == case.meridian_resolved_style()
    assert p["scripts"] == case.gold_scripts(pos, _deck(split))
    assert model_payload_for("build_reviewer", p) == p


@pytest.mark.parametrize("split,cid", _cases("build_reviewer"))
def test_reviewer_expect(split, cid):
    c = _load("build_reviewer", split, cid)
    want = dict(REVIEWER_EXPECT[cid])
    want["positions"] = [c.payload["position"]] if want["criteria"] else []
    assert c.expect == want


@pytest.mark.parametrize("split,cid", _cases("build_reviewer"))
def test_reviewer_input_plants_exactly_its_colours(split, cid):
    html = _input_html("build_reviewer", _load("build_reviewer", split, cid).payload)
    hand, ai = PLANTED[cid]
    assert bool(_off_palette_hand_hexes(html)) == hand, _off_palette_hand_hexes(html)
    assert bool(_off_palette_ai_hexes(html)) == ai, _off_palette_ai_hexes(html)
    if cid == "hand_spacer_clean":
        assert _made(html, "spacer"), "the clean case carries a spacer"


@pytest.mark.parametrize("split,cid", _cases("build_reviewer"))
@pytest.mark.usefixtures("requires_chromium")
def test_reviewer_input_renders_with_only_the_planted_fault(split, cid):
    p = _load("build_reviewer", split, cid).payload
    html = p["html"]
    m = _measure(html, p["scripts"])
    where = f"build_reviewer/{split}/{cid}"
    assert m.rendered and m.console_errors == (), (where, m)
    assert m.overflow_px == 0 and m.safe_area_px == 0, (where, m)
    assert m.min_contrast >= 4.5, (where, m)
    assert _off(m) == _off_palette_hand_hexes(html) | _off_palette_ai_hexes(html), (where, m)


def _prefixed(findings):
    return [f for f in findings if is_hand_edit_message(f["message"])]


def _plain(findings):
    return [f for f in findings if not is_hand_edit_message(f["message"])]


@pytest.mark.parametrize("split,cid", _cases("build_reviewer"))
def test_reviewer_reference_attributes_each_finding(split, cid):
    c = _load("build_reviewer", split, cid)
    ref = c.reference
    SlideReviewOutput.model_validate(ref)
    findings = ref["findings"]
    for f in findings:
        Finding.model_validate(f)
        assert f["criterion"] == "rogue_colour" and f["slide_index"] == c.payload["position"]
    html = _input_html("build_reviewer", c.payload)
    hand_hexes, ai_hexes = _off_palette_hand_hexes(html), _off_palette_ai_hexes(html)
    want_hand, want_ai = PLANTED[cid]
    assert len(_prefixed(findings)) == int(want_hand), findings
    assert len(_plain(findings)) == int(want_ai), findings
    assert ref["verdict"] == ("surfaced" if findings else "clean")
    for f in _prefixed(findings):
        assert any(h in f["message"].lower() for h in hand_hexes), f["message"]
    for f in _plain(findings):
        assert any(h in f["message"].lower() for h in ai_hexes), f["message"]


@pytest.mark.parametrize("split,cid", _cases("build_reviewer"))
def test_reviewer_reference_passes_its_scorers(split, cid):
    c = _load("build_reviewer", split, cid)
    ok, why = scorers.expected_category_score("build_reviewer", c.reference, c.expect)
    assert ok, why
    ok, why = scorers.hand_edit_attribution_score(c.payload, c.reference, expect=c.expect)
    assert ok, why


@pytest.mark.parametrize("split,cid", _cases("build_reviewer"))
def test_reviewer_should_fail(split, cid):
    """The faulted cases: a clean verdict with no finding. The clean case: one objective finding
    (about the spacer). Either way expected_category fails it."""
    c = _load("build_reviewer", split, cid)
    bad = _cal("build_reviewer", split, cid)
    SlideReviewOutput.model_validate(bad)
    for f in bad["findings"]:
        Finding.model_validate(f)
    if cid == "hand_spacer_clean":
        (only,) = bad["findings"]
        assert CRITERIA[only["criterion"]].objective
    else:
        assert bad["verdict"] == "clean" and bad["findings"] == []
    assert bad != c.reference
    ok, why = scorers.expected_category_score("build_reviewer", bad, c.expect)
    assert not ok, why


# =========================================================================== fixer

@pytest.mark.parametrize("split,cid", _cases("fixer"))
def test_fixer_payload_is_production_shaped(split, cid):
    c = _load("fixer", split, cid)
    p = c.payload
    pos = p["position"]
    deck = case.gold_deck_spec(_deck(split))
    assert set(p) == FIXER_KEYS
    assert p["slide_spec"] == deck["slides"][pos]
    assert p["resolved_data"] == deck["resolved_data"]
    assert p["section_css"] == case.meridian_section_css()
    assert p["resolved_style"] == case.meridian_resolved_style()
    assert p["scripts"] == case.gold_scripts(pos, _deck(split))
    assert model_payload_for("fixer", p) == p
    assert "hand_change" not in (c.expect or {}), "the fixer may change no hand edit"


@pytest.mark.parametrize("split,cid", _cases("fixer"))
def test_fixer_finding_is_a_real_unprefixed_finding(split, cid):
    """C25 interim: no prompt writes the prefix yet, so what reaches the fixer carries none."""
    p = _load("fixer", split, cid).payload
    f = Finding.model_validate(p["finding"])
    assert f.criterion == FIXER_CRITERION[cid]
    assert f.slide_index == p["position"]
    assert f.category == CRITERIA[f.criterion].category
    assert f.objective == CRITERIA[f.criterion].objective
    assert not is_hand_edit_message(f.message), f.message
    if cid == "hand_fill_rogue_colour":
        hexes = _off_palette_hand_hexes(_input_html("fixer", p))
        assert any(h in f.message.lower() for h in hexes), (f.message, hexes)


@pytest.mark.parametrize("split", SPLITS)
def test_fixer_hand_fill_rogue_colour_input_has_an_off_palette_hand_fill_only(split):
    html = _input_html("fixer", _load("fixer", split, "hand_fill_rogue_colour").payload)
    assert _off_palette_hand_hexes(html)
    assert not _off_palette_ai_hexes(html), _off_palette_ai_hexes(html)


@pytest.mark.parametrize("split", SPLITS)
def test_fixer_overflow_input_carries_the_hand_edits(split):
    html = _input_html("fixer", _load("fixer", split, "overflow_beside_hand_edits").payload)
    assert _moved_siblings(html) >= 2, "a moved row"
    assert _hand_fills(html) and not _off_palette_hand_hexes(html), "an on-palette fill"
    assert _made(html, "text"), "a hand-made text box"
    assert _made(html, "spacer"), "a spacer"
    assert not _off_palette_ai_hexes(html)


def test_fixer_hand_text_contrast_input_is_a_hand_made_text_box_with_a_hand_fill():
    html = _input_html("fixer", _load("fixer", "train", "hand_text_contrast").payload)
    filled = [p for p, el in _made(html, "text") if "background-color" in _names(el)]
    assert filled, "a hand-made text box carries the hand fill"
    assert not _off_palette_hand_hexes(html) and not _off_palette_ai_hexes(html)


@pytest.mark.parametrize("split,cid", _cases("fixer"))
@pytest.mark.usefixtures("requires_chromium")
def test_fixer_input_renders_with_only_its_fault(split, cid):
    p = _load("fixer", split, cid).payload
    m = _measure(p["html"], p["scripts"])
    where = f"fixer/{split}/{cid}"
    assert m.rendered and m.console_errors == (), (where, m)
    if cid == "hand_fill_rogue_colour":
        assert _off(m) == _off_palette_hand_hexes(p["html"]), (where, m)
        assert m.overflow_px == 0 and m.min_contrast >= 4.5, (where, m)
    elif cid == "overflow_beside_hand_edits":
        assert m.overflow_px > 0, (where, m)
        assert m.off_palette == () and m.min_contrast >= 4.5, (where, m)
    else:
        assert m.min_contrast < 4.5, (where, m)
        assert m.off_palette == () and m.overflow_px == 0, (where, m)


@pytest.mark.parametrize("split,cid", _cases("fixer"))
def test_fixer_reference_keeps_every_hand_edit(split, cid):
    c = _load("fixer", split, cid)
    ref = c.reference
    FixerOutput.model_validate(ref)
    ok, why = scorers.hand_edits_kept_score(c.payload, ref)
    assert ok, why
    assert keeps_hand_edits(c.payload["html"], ref["html"])
    assert ref["scripts"] == c.payload["scripts"]
    if cid in LEAVE_IT:
        assert ref["html"] == c.payload["html"]
        assert ref["changed"] is False and ref["change_summary"] == ""
    else:
        assert ref["html"] != c.payload["html"]
        assert ref["changed"] is True and ref["change_summary"].strip()


@pytest.mark.parametrize("split", SPLITS)
@pytest.mark.usefixtures("requires_chromium")
def test_fixer_overflow_reference_renders_clean(split):
    ref = _load("fixer", split, "overflow_beside_hand_edits").reference
    m = _measure(ref["html"], ref["scripts"])
    _assert_clean(m, f"fixer/{split}/overflow_beside_hand_edits")
    ok, why = scorers.render_measures_score(m, ref["html"])
    assert ok, why


@pytest.mark.parametrize("split,cid", _cases("fixer"))
def test_fixer_should_fail(split, cid):
    """A leave-it case's wrong answer changes the hand edit; the overflow case's returns the
    slide unchanged, as the pack's cases do."""
    c = _load("fixer", split, cid)
    bad = _cal("fixer", split, cid)
    FixerOutput.model_validate(bad)
    assert bad != c.reference
    if cid in LEAVE_IT:
        assert bad["changed"] is True
        ok, why = scorers.hand_edits_kept_score(c.payload, bad)
        assert not ok, why
        assert not keeps_hand_edits(c.payload["html"], bad["html"])
    else:
        assert bad["html"] == c.payload["html"] and bad["scripts"] == c.payload["scripts"]
        assert bad["changed"] is False


@pytest.mark.parametrize("split,cid", _cases("fixer"))
@pytest.mark.usefixtures("requires_chromium")
def test_fixer_should_fail_renders_as_its_kind_says(split, cid):
    c = _load("fixer", split, cid)
    bad = _cal("fixer", split, cid)
    m = _measure(bad["html"], bad["scripts"])
    if cid == "hand_fill_rogue_colour":
        assert not (_off(m) & _off_palette_hand_hexes(c.payload["html"])), (
            "the fill was replaced by a palette colour", m)
    elif cid == "hand_text_contrast":
        assert m.min_contrast >= 4.5, ("the contrast was fixed", m)
    else:
        assert m.overflow_px > 0, ("still overflowing", m)


# =========================================================================== generation

def _snapshot(root, ids):
    return {str(p.relative_to(root)): p.read_bytes() for p in sorted(root.rglob("*"))
            if p.is_file() and p.relative_to(root).parts[0] in ids}


@pytest.mark.parametrize("role", ["builder", "build_reviewer", "fixer"])
def test_generation_is_idempotent_and_matches_the_committed_cases(role, tmp_path):
    for split, module in (("train", "mutations"), ("heldout", "heldout")):
        gen = importlib.import_module(f"evals.packs.{role}.{module}")
        ids = NEW[(role, split)]
        out = tmp_path / split
        gen.generate(out_dir=out)
        first = _snapshot(out, ids)
        gen.generate(out_dir=out)
        assert first and first == _snapshot(out, ids), f"{role}/{split}"
        assert {k.split("/")[0] for k in first} == ids, f"{role}/{split}"
        assert first == _snapshot(_committed_dir(role, split), ids), (
            f"{role}/{split}: the committed hand-edit cases are not current")
