"""Ask Tellr, Task 5 (C21, W4, W5): the builder pack's pointed-edit cases.

An Agent-mode update of an existing slide reaches the builder in edit mode: its payload is the
position's usual payload plus, in this order, ``current_html`` (the stored slide's HTML with each
pointed element marked ``data-tellr-pointed=""`` by Task 4's ``mark_pointed_elements``),
``current_scripts`` and ``edit_instruction``. These cases measure that edit.

* Train (``mutations.generate``, ``cases/``): eight cases, one per instruction kind of the brief,
  on the Meridian train gold slides; the table case edits ``mutations.TABLE_SLIDE`` (the gold
  deck has no table: a Meridian slide the generator writes, holding one ``<table>``).
* Held-out (``heldout.generate``, ``cases_heldout/``, C21): four of the kinds on the deck-2 gold
  slides, at positions the held-out pack renders (never 4).

Every case is ``kind: positive`` with ``fault: ""`` and no ``deck_style`` (W4). Its ``expect`` is
``{}``, except the container case's, which is ``{"edit_scope_paths": [<the box's path>]}`` (W5).
Its ``reference`` is the correct edit: it passes ``edit_scope_score`` (with those scope paths)
and changes the slide (its HTML, or for the chart case its scripts). Its ``should_fail`` is the
instruction not applied: the unmarked ``current_html`` returned as it is, with
``current_scripts`` (W4), which ``edit_scope`` passes and the judge must fail (W3).

The pointers are pinned literally here (paths in Task 4's notation, checked against the gold
slides), so a drift in a case is visible. Behavioural and offline; no model, no network.
"""
from __future__ import annotations

import json
import re

import pytest

import src.core.database  # noqa: F401  (break import cycle before src.services.*)
from bs4 import Comment, NavigableString, Tag

from evals.harness import case, scorers
from src.domain.deck_style import css_class_names, html_class_names
from src.domain.skill_io import BuilderOutput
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

AGENT = "builder"
SPLITS = ("train", "heldout")
FILES = ("case.yaml", "payload.json", "reference.json", "calibration.json")
BASE_KEYS = [
    "position", "slide_spec", "assumes", "hands_off", "resolved_data", "section_html",
    "section_css", "resolved_style", "design_system_active",
]
EDIT_KEYS = ["current_html", "current_scripts", "edit_instruction"]
TABLE_CASE = "edit_table_cell"
CHART_CASE = "edit_chart_type"
COLOUR_CASE = "edit_colour_box"
CONTAINER_CASE = "edit_text_in_box"

#: Per split and case: the gold position and the pointers ``(path, tag)``; the container case's
#: ``scope`` is its ``expect.edit_scope_paths``. The table case's pointer is one ``td`` of
#: ``mutations.TABLE_SLIDE`` (its path depends on that slide), so only its tag is pinned.
EDITS = {
    "train": {
        "edit_reword_title": {"position": 8, "pointers": [("0.1", "h2")]},
        "edit_shorten_paragraph": {"position": 2, "pointers": [("0.2", "p")]},
        COLOUR_CASE: {"position": 5, "pointers": [("0.3.0.1.1", "div")]},
        "edit_same_height": {
            "position": 9, "pointers": [("0.1.0", "div"), ("0.1.1", "div"), ("0.1.2", "div")]},
        "edit_add_bullet": {"position": 1, "pointers": [("0.3.0", "ul")]},
        CHART_CASE: {"position": 3, "pointers": [("0.3.0.0", "canvas")]},
        TABLE_CASE: {"position": 3, "pointers": None},
        CONTAINER_CASE: {
            "position": 4, "pointers": [("0.3.0.1.1.1.1", "div")], "scope": ["0.3.0.1.1"]},
    },
    "heldout": {
        "edit_reword_title": {"position": 1, "pointers": [("0.1", "h2")]},
        "edit_add_bullet": {"position": 2, "pointers": [("0.3.0", "ul")]},
        COLOUR_CASE: {"position": 3, "pointers": [("0.3.2", "div")]},
        CONTAINER_CASE: {"position": 3, "pointers": [("0.3.0.0", "div")], "scope": ["0.3.0"]},
    },
}
#: What each pointed element is on its gold slide: (tag, a class it carries or None).
POINTED_IS = {
    "edit_reword_title": ("h2", "slide-title"),
    "edit_shorten_paragraph": ("p", "slide-subtitle"),
    COLOUR_CASE: ("div", "card"),
    "edit_same_height": ("div", "card"),
    "edit_add_bullet": ("ul", "bullets"),
    CHART_CASE: ("canvas", None),
}


def _deck(split):
    return "train" if split == "train" else "heldout"


def _snapshot(root):
    return {str(p.relative_to(root)): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


@pytest.fixture(scope="module")
def trees(tmp_path_factory):
    """Both splits generated once into tmp trees; the committed trees are never rewritten."""
    from evals.packs.builder import heldout, mutations

    root = tmp_path_factory.mktemp("builder_edit_cases")
    out = {"train": root / "cases", "heldout": root / "cases_heldout"}
    mutations.generate(out_dir=out["train"])
    heldout.generate(out_dir=out["heldout"])
    return out


def _load(trees, split, cid):
    d = trees[split] / cid
    assert d.is_dir(), f"{split}: the generator does not write {cid}"
    return case.load_case(AGENT, cid, root=trees[split])


def _cal(trees, split, cid):
    return json.loads((trees[split] / cid / "calibration.json").read_text())["should_fail"]


def _cases():
    return [(split, cid) for split in SPLITS for cid in EDITS[split]]


def _source(split, cid) -> tuple[str, str]:
    """The slide a case edits, as stored: (html, scripts)."""
    if cid == TABLE_CASE:
        from evals.packs.builder import mutations

        return mutations.TABLE_SLIDE, ""
    pos = EDITS[split][cid]["position"]
    return case.gold_slide(pos, _deck(split)), case.gold_scripts(pos, _deck(split))


def _element_paths(html) -> list[tuple[str, Tag]]:
    out = []

    def walk(el, prefix):
        for i, child in enumerate(c for c in el.children if isinstance(c, Tag)):
            path = f"{prefix}.{i}" if prefix else str(i)
            out.append((path, child))
            walk(child, path)

    walk(parse_slide_body(html), "")
    return out


def _marked(html) -> list[tuple[str, str]]:
    """``(path, tag)`` of every element carrying the mark, in document order."""
    return [(p, el.name) for p, el in _element_paths(html) if POINTED_ATTR in el.attrs]


def _tree(html):
    """A canonical parse: tags, attributes as sorted pairs, text whitespace collapsed (blank text
    dropped), comments dropped. The test's own oracle, independent of the scorer."""
    def node(n):
        if isinstance(n, Comment):
            return None
        if isinstance(n, NavigableString):
            text = " ".join(str(n).split())
            return text or None
        kids = tuple(k for k in (node(c) for c in n.children) if k is not None)
        return (n.name, tuple(sorted(n.attrs.items())), kids)

    return tuple(k for k in (node(c) for c in parse_slide_body(html).children) if k is not None)


def _scope(split, cid):
    return EDITS[split][cid].get("scope", [])


def _pointers(split, cid, payload) -> list[StagePointer]:
    pinned = EDITS[split][cid]["pointers"]
    if pinned is None:
        pinned = _marked(payload["current_html"])
    return [StagePointer(path=p, tag=t) for p, t in pinned]


# =========================================================================== the case sets

@pytest.mark.parametrize("split", SPLITS)
def test_the_split_carries_exactly_the_pinned_edit_cases(trees, split):
    written = {d.name for d in trees[split].iterdir() if d.is_dir()}
    assert {cid for cid in written if cid.startswith("edit_")} == set(EDITS[split])


def test_the_train_cases_cover_the_brief_s_eight_instruction_kinds():
    assert len(EDITS["train"]) == 8 and len(EDITS["heldout"]) >= 4
    assert set(EDITS["heldout"]) <= set(EDITS["train"])


@pytest.mark.parametrize(("split", "cid"), _cases())
def test_the_case_has_four_files_and_its_case_yaml(trees, split, cid):
    assert sorted(p.name for p in (trees[split] / cid).iterdir()) == sorted(FILES)
    c = _load(trees, split, cid)
    assert c.kind == "positive" and c.fault == "" and c.design_system_active is True
    scope = _scope(split, cid)
    assert c.expect == ({"edit_scope_paths": scope} if scope else {})


# =========================================================================== the payload

def _expected_base(split, pos) -> dict:
    slide = case.gold_deck_spec(_deck(split))["slides"][pos]
    return model_payload_for(AGENT, {
        "position": pos,
        "slide_spec": slide,
        "assumes": slide["assumes"],
        "hands_off": slide["hands_off"],
        "resolved_data": case.gold_deck_spec(_deck(split))["resolved_data"],
        "section_html": "",
        "section_css": case.meridian_section_css(),
        "resolved_style": case.meridian_resolved_style(),
        "design_system_active": True,
    })


@pytest.mark.parametrize(("split", "cid"), _cases())
def test_the_payload_is_production_shaped(trees, split, cid):
    p = _load(trees, split, cid).payload
    pos = EDITS[split][cid]["position"]
    assert list(p) == BASE_KEYS + EDIT_KEYS, "the builder's keys, then the three edit keys"
    assert {k: p[k] for k in BASE_KEYS} == _expected_base(split, pos)
    assert model_payload_for(AGENT, p) == p, "the production projection keeps every key"
    assert "deck_style" not in p


@pytest.mark.parametrize(("split", "cid"), _cases())
def test_current_html_is_the_stored_slide_marked_at_the_pointers(trees, split, cid):
    p = _load(trees, split, cid).payload
    html, _ = _source(split, cid)
    pointers = _pointers(split, cid, p)
    assert pointers, "a pointed-edit case points at something"
    assert p["current_html"] == mark_pointed_elements(html, pointers), (
        "current_html must be Task 4's mark of the source slide at the case's pointers")
    assert _marked(p["current_html"]) == [(ptr.path, ptr.tag) for ptr in pointers], (
        "the marks sit exactly on the pointed elements")
    assert _tree(strip_pointer_marks(p["current_html"])) == _tree(html)


@pytest.mark.parametrize(("split", "cid"), [k for k in _cases() if k[1] in POINTED_IS])
def test_the_pointers_name_what_the_instruction_kind_points_at(split, cid):
    """The pinned paths resolve on the gold slide to the element the kind is about."""
    html, _ = _source(split, cid)
    tag, cls = POINTED_IS[cid]
    for path, ptag in EDITS[split][cid]["pointers"]:
        el = element_at_path(parse_slide_body(html), path)
        assert el is not None and el.name == ptag == tag, (split, cid, path)
        if cls is not None:
            assert cls in (el.get("class") or "").split(), (split, cid, path, el.get("class"))


@pytest.mark.parametrize("split", SPLITS)
def test_the_container_case_points_at_text_inside_the_box_it_names(split):
    html, _ = _source(split, CONTAINER_CASE)
    ((path, _tag),) = EDITS[split][CONTAINER_CASE]["pointers"]
    (box,) = EDITS[split][CONTAINER_CASE]["scope"]
    assert path.startswith(box + "."), "the scope path is an ancestor of the pointed text"
    text = element_at_path(parse_slide_body(html), path)
    container = element_at_path(parse_slide_body(html), box)
    assert text.get_text(strip=True), "the pointed element is text"
    assert "card" in (container.get("class") or "").split(), "the container is a box"


@pytest.mark.parametrize(("split", "cid"), _cases())
def test_current_scripts_are_the_stored_slide_s(trees, split, cid):
    p = _load(trees, split, cid).payload
    assert p["current_scripts"] == _source(split, cid)[1]
    if cid == CHART_CASE:
        assert "type: 'bar'" in p["current_scripts"], "the chart case edits the gold bar chart"


def _palette(css: str) -> set[str]:
    names = set(re.findall(r"--brand-[a-z-]+", css))
    hexes = {h.lower() for h in re.findall(r"#[0-9a-fA-F]{6}\b", css.split("}")[0])}
    return names | hexes


@pytest.mark.parametrize(("split", "cid"), _cases())
def test_the_edit_instruction(trees, split, cid):
    instruction = _load(trees, split, cid).payload["edit_instruction"]
    assert isinstance(instruction, str) and instruction.strip()
    SlideOperation.model_validate({"op": "update", "instruction": instruction})  # <= 2000 chars
    assert POINTED_ATTR not in instruction
    low = instruction.lower()
    if cid == COLOUR_CASE:
        # W4: a Meridian palette colour, so a correct answer is on-palette.
        assert any(tok in low for tok in _palette(case.meridian_section_css())), instruction
    if cid == CONTAINER_CASE:
        assert "box" in low, "the instruction names the pointed text's box"
    if cid == CHART_CASE:
        assert "chart" in low, instruction


# =========================================================================== the reference

@pytest.mark.parametrize(("split", "cid"), _cases())
def test_the_reference_is_a_clean_builder_output(trees, split, cid):
    c = _load(trees, split, cid)
    BuilderOutput.model_validate(c.reference)
    assert c.reference["position"] == EDITS[split][cid]["position"]
    assert POINTED_ATTR not in c.reference["html"], "a correct answer carries no mark"


@pytest.mark.parametrize(("split", "cid"), _cases())
def test_the_reference_passes_edit_scope(trees, split, cid):
    c = _load(trees, split, cid)
    ok, why = scorers.edit_scope_score(c.payload, c.reference, scope_paths=_scope(split, cid))
    assert ok, f"{split}/{cid}: {why}"


@pytest.mark.parametrize(("split", "cid"), _cases())
def test_the_reference_makes_the_change(trees, split, cid):
    c = _load(trees, split, cid)
    unmarked = strip_pointer_marks(c.payload["current_html"])
    if cid == CHART_CASE:
        assert c.reference["scripts"] != c.payload["current_scripts"], "the chart type changes"
        assert "type: 'bar'" not in c.reference["scripts"]
    else:
        assert _tree(c.reference["html"]) != _tree(unmarked), "the reference changes nothing"
        assert c.reference["scripts"] == c.payload["current_scripts"], (
            "current_scripts stay unchanged unless the instruction concerns a chart")


@pytest.mark.parametrize("split", SPLITS)
def test_the_container_reference_changes_the_box_outside_the_pointed_text(trees, split):
    """W5: the right answer edits the box, which the bare scorer counts as outside the scope."""
    c = _load(trees, split, CONTAINER_CASE)
    ok, why = scorers.edit_scope_score(c.payload, c.reference)
    assert not ok, why
    (box,) = _scope(split, CONTAINER_CASE)
    assert re.search(rf"(?<![\d.]){re.escape(box)}(?!\.?\d)", why), why
    ok, why = scorers.edit_scope_score(c.payload, c.reference, scope_paths=[box])
    assert ok, why


@pytest.mark.parametrize(("split", "cid"), [k for k in _cases() if k[1] != CONTAINER_CASE])
def test_every_other_reference_stays_inside_the_pointed_elements(trees, split, cid):
    c = _load(trees, split, cid)
    assert not _scope(split, cid)
    ok, why = scorers.edit_scope_score(c.payload, c.reference)
    assert ok, f"{split}/{cid}: {why}"


# =========================================================================== the should_fail

@pytest.mark.parametrize(("split", "cid"), _cases())
def test_the_should_fail_is_the_unmarked_input_returned_as_it_is(trees, split, cid):
    """W4: the instruction not applied. ``edit_scope`` passes it; the judge must fail it."""
    c = _load(trees, split, cid)
    bad = _cal(trees, split, cid)
    BuilderOutput.model_validate(bad)
    assert bad["position"] == c.reference["position"]
    assert bad["scripts"] == c.payload["current_scripts"]
    assert POINTED_ATTR not in bad["html"]
    assert _tree(bad["html"]) == _tree(strip_pointer_marks(c.payload["current_html"]))
    assert _tree(bad["html"]) == _tree(_source(split, cid)[0])
    ok, why = scorers.edit_scope_score(c.payload, bad, scope_paths=_scope(split, cid))
    assert ok, why


# =========================================================================== the table slide

def test_the_table_slide_is_a_meridian_slide_holding_one_table():
    from evals.packs.builder import mutations

    html = mutations.TABLE_SLIDE
    tables = [el for _, el in _element_paths(html) if el.name == "table"]
    assert len(tables) == 1
    used = html_class_names(html)
    assert used <= css_class_names(case.meridian_section_css()), sorted(
        used - css_class_names(case.meridian_section_css()))
    assert not any(name.startswith("dk-") for name in used)
    assert "<canvas" not in html and "<style" not in html.lower()


def test_the_table_case_points_at_one_table_cell(trees):
    p = _load(trees, "train", TABLE_CASE).payload
    ((path, tag),) = _marked(p["current_html"])
    assert tag == "td"
    by_path = dict(_element_paths(p["current_html"]))
    ancestors = [by_path[".".join(path.split(".")[:i])] for i in range(1, path.count(".") + 1)]
    assert any(el.name == "table" for el in ancestors)


# =========================================================================== generation

def test_generation_is_idempotent(trees, tmp_path):
    from evals.packs.builder import heldout, mutations

    for split, gen in (("train", mutations), ("heldout", heldout)):
        out = tmp_path / split
        gen.generate(out_dir=out)
        first = {k: v for k, v in _snapshot(out).items() if k.startswith("edit_")}
        gen.generate(out_dir=out)
        again = {k: v for k, v in _snapshot(out).items() if k.startswith("edit_")}
        assert first and first == again, split
        assert first == {k: v for k, v in _snapshot(trees[split]).items()
                         if k.startswith("edit_")}, split
