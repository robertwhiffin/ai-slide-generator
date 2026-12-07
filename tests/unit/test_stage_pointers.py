"""Pointer paths resolve on the stored slide, and marks come and go cleanly (Ask Tellr,
plan Task 4; PLAN-CORRECTIONS C16-C20; supervisor rulings U3, U4, U6).

The user points at parts of the slide on the stage.  The browser names each part by
its PATH, the dot-joined 0-based **element**-child indices from ``<body>`` after
``new DOMParser().parseFromString('<!DOCTYPE html><body>' + html, 'text/html')``,
and by its lowercase TAG.  ``src.domain.stage_pointers`` resolves the same paths on
the slide's STORED HTML with ``BeautifulSoup('<!DOCTYPE html><body>' + html,
'html5lib')``, marks the pointed elements with ``data-tellr-pointed=""`` for the
builder, and strips any mark from what the builder answers.  The contract this file
pins:

* Browser/html5lib tree parity (Review Focus 3): every case in the shared fixture
  ``tests/fixtures/pointer_paths.json`` resolves to its tag, and to the very element
  meant (``IDENTITY`` below).  Task 6 tests the TypeScript path code against the
  same file.  Every expected path was worked out from the HTML parsing spec and then
  cross-checked in real Chromium (DOMParser) and html5lib; lxml and html.parser get
  7 and 9 of the cases wrong, so a resolver on the wrong parser is red here.
* ``element_at_path`` parses each step with ``int()`` (a non-ASCII digit, a leading
  zero) and returns ``None``, never raising, for a path that is empty, malformed or
  out of range (U3).
* ``mark_pointed_elements`` first removes any mark already in the slide, then marks
  exactly the named elements (duplicates allowed, tags compared case-insensitively).
  Its output is the body's inner HTML, html5lib's serialisation (C20), so it is
  compared as a TREE: the marked tree is the input tree plus ``data-tellr-pointed=""``
  on the named elements and nothing else, and stripping the marks gives the input
  tree back.  Any missing path or differing tag returns ``None`` for the whole call.
  Every stored handle survives verbatim (U6).
* ``strip_pointer_marks`` works on attribute syntax only, inside start tags: it
  removes the attribute, with the whitespace before it, in every value form and any
  case, and every other byte stays identical (U4).

How this file asserts: the tree comparator (``_tree``) is the test's own, built on its
own html5lib parse with ``multi_valued_attributes=None``, so a module that parsed or
serialised wrongly cannot also make the comparison agree.  It compares tag names,
namespaces, attribute dicts, text and comments in order; its self-test shows it sees
a changed attribute value and a dropped text node.  The module is imported inside
each test (``_sp()``), so each test fails on its own.
"""

from __future__ import annotations

import dataclasses
import importlib
import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import pytest

_REPO = Path(__file__).resolve().parents[2]
POINTER_PATHS = _REPO / "tests" / "fixtures" / "pointer_paths.json"
REAL_SLIDES_DIR = _REPO / "tests" / "fixtures" / "export_fidelity" / "slides"

#: The mark's attribute name (the interface's ``POINTED_ATTR``), as a literal.
POINTED = "data-tellr-pointed"

#: The shared fixture's entries, read by key only (C19: the key set is not pinned,
#: so Task 6 may read the same file).
ENTRIES: List[Dict[str, str]] = json.loads(POINTER_PATHS.read_text(encoding="utf-8"))
ENTRY_IDS = [entry["name"] for entry in ENTRIES]

REAL_SLIDES = sorted(REAL_SLIDES_DIR.glob("*.html"))


def _real(name: str) -> str:
    return (REAL_SLIDES_DIR / name).read_text(encoding="utf-8")


#: The real KPI card-grid slide.  ``div.slide`` > [p.dk-eyebrow (0), h2.dk-title (1),
#: div.dk-grid3 (2) > six div.dk-card, p.dk-source (3), div.dk-footer (4)].
KPI = _real("08-kpi-cards-grid.html")
#: The real combo-chart slide: an svg chart, a legend svg and a table with no tbody.
COMBO = _real("03-svg-combo-chart-legend-callout.html")

#: The stored-slide handles of Task 3's handle test, plus a pointable image.
HANDLES_HTML = (
    '<div class="slide"><h1>Revenue</h1>'
    '<img src="{{image:abc}}" alt="Revenue chart">'
    '<div class="logo" style="background-image:url(\'{{ds-asset:logo}}\')"></div>'
    "<p>Slide {{slide:number}} of {{slide:count}} &amp; more</p></div>"
)
HANDLES = ("{{image:abc}}", "{{ds-asset:logo}}", "{{slide:number}}", "{{slide:count}}")

#: SVG children whose names html5lib keeps in camelCase (``linearGradient``,
#: ``foreignObject``), while the browser's pointer tag is lowercase (U3).
CAMEL_SVG = (
    '<div class="slide"><svg viewBox="0 0 10 10"><defs>'
    '<linearGradient id="g"><stop offset="0"></stop></linearGradient></defs>'
    '<foreignObject width="10" height="10"><p>Inside</p></foreignObject></svg></div>'
)


def _sp():
    """The module under test, imported per test so each test fails on its own."""
    return importlib.import_module("src.domain.stage_pointers")


def _ptr(path: str, tag: str):
    return _sp().StagePointer(path=path, tag=tag)


# ---------------------------------------------------------------------------
# The test's own html5lib tree, independent of the module under test
# ---------------------------------------------------------------------------


def _parse(html: str):
    """*html* parsed exactly as the browser parses it (body context), as bs4 nodes.

    ``multi_valued_attributes=None`` keeps every attribute value a plain string, so a
    ``class`` whose spacing changed is a change."""
    from bs4 import BeautifulSoup

    return BeautifulSoup(
        "<!DOCTYPE html><body>" + html, "html5lib", multi_valued_attributes=None
    ).body


def _children(element) -> list:
    from bs4 import Tag

    return [child for child in element.children if isinstance(child, Tag)]


def _walk(body, path: str):
    element = body
    for step in path.split("."):
        kids = _children(element)
        index = int(step)
        assert 0 <= index < len(kids), f"test fixture: {path!r} is not in this tree"
        element = kids[index]
    return element


def _path_of(element) -> str:
    steps: List[str] = []
    while element.parent is not None and element.name != "body":
        steps.append(str(_children(element.parent).index(element)))
        element = element.parent
    return ".".join(reversed(steps))


def _nodes(parent) -> list:
    from bs4 import Tag
    from bs4.element import PreformattedString

    out: list = []
    for child in parent.contents:
        if isinstance(child, Tag):
            out.append(("element", child.namespace, child.name, dict(child.attrs), _nodes(child)))
        elif isinstance(child, PreformattedString):  # Comment, CData, Doctype, ...
            out.append((type(child).__name__, str(child)))
        else:
            out.append(("text", str(child)))
    return out


def _tree(html: str, *, mark: Optional[Sequence[str]] = None) -> list:
    """The parsed body of *html* as nested tuples: tag name, namespace, attribute
    dict and children for an element; the string for text and for comments.

    With *mark*, every ``data-tellr-pointed`` already in the tree is dropped and the
    elements at those paths get ``data-tellr-pointed=""``: the tree a correct
    ``mark_pointed_elements(html, ...)`` must return."""
    body = _parse(html)
    if mark is not None:
        for element in body.find_all(True):
            if POINTED in element.attrs:
                del element[POINTED]
        for path in mark:
            _walk(body, path)[POINTED] = ""
    return _nodes(body)


def _marked(html: str) -> List[Tuple[str, str, Any]]:
    """Every element of *html* carrying the mark: ``(path, tag, value)``, in order."""
    body = _parse(html)
    return [
        (_path_of(element), element.name, element.get(POINTED))
        for element in body.find_all(True)
        if POINTED in element.attrs
    ]


def _text(element) -> str:
    """Every text node under *element*, comments excluded (style text included)."""
    from bs4 import Comment, NavigableString

    return "".join(
        str(node)
        for node in element.descendants
        if isinstance(node, NavigableString) and not isinstance(node, Comment)
    )


def _attr(element, name: str) -> Optional[str]:
    value = element.get(name)
    return " ".join(value) if isinstance(value, list) else value


def _assert_body_inner_html(out: str) -> None:
    lowered = out.lower()
    for wrapper in ("<!doctype", "<html", "<head", "<body", "</body", "</html"):
        assert wrapper not in lowered, f"the output must be the body's inner HTML: {wrapper}"


def test_the_tree_comparator_sees_every_change_the_parity_tests_rely_on():
    """Harness self-test: the comparator would catch a changed attribute value, a
    dropped text node and the rest, and ignores only what serialisation may change
    (attribute order, quoting, entity spelling)."""
    assert _tree(KPI) == _tree(KPI)
    assert _tree('<p class="a" id="b">x &amp; y</p>') == _tree("<p id=b class='a'>x &#38; y</p>")

    changed = {
        "attribute value": KPI.replace('style="margin-top:20px;"', 'style="margin-top:21px;"'),
        "dropped text node": KPI.replace('<div class="k">Revenue</div>', '<div class="k"></div>'),
        "dropped whitespace text": KPI.replace("</p>\n  <h2", "</p><h2", 1),
        "added attribute": KPI.replace('<span class="pg">', '<span class="pg" data-x="">'),
        "class spacing": KPI.replace('class="dk-card dk-kpi"', 'class="dk-card  dk-kpi"', 1),
        "renamed tag": KPI.replace(
            '<p class="dk-source">Source: Illustrative (fictional)</p>',
            '<div class="dk-source">Source: Illustrative (fictional)</div>',
        ),
    }
    for what, html in changed.items():
        assert html != KPI, f"test fixture: the {what} edit did not apply"
        assert _tree(html) != _tree(KPI), what

    assert _tree("<p>a<!--c--></p>") != _tree("<p>a</p>"), "a dropped comment"
    assert _tree("<p>a<!--c--></p>") != _tree("<p>a<!--d--></p>"), "a changed comment"
    assert _tree("<p>a</p><p>b</p>") != _tree("<p>b</p><p>a</p>"), "order"
    assert _tree("<div><p>a</p></div>") != _tree("<div></div><p>a</p>"), "nesting"
    assert _tree("<svg><g></g></svg>") != _tree("<div><g></g></div>"), "namespace"
    # The mark option is what a correct marking returns, and only that.
    assert _tree('<p>a</p><p data-tellr-pointed="">b</p>') == _tree("<p>a</p><p>b</p>", mark=["1"])
    assert _tree('<p data-tellr-pointed="x">a</p>') != _tree("<p>a</p>", mark=["0"])
    assert _tree('<p data-tellr-pointed="">a</p><p>b</p>') != _tree("<p>a</p><p>b</p>", mark=["1"])
    assert _marked('<p>a</p><div><b data-tellr-pointed="">c</b></div>') == [("1.0", "b", "")]


# ===========================================================================
# 1. The interface
# ===========================================================================


def test_the_mark_attribute_is_data_tellr_pointed():
    assert _sp().POINTED_ATTR == "data-tellr-pointed"


def test_a_stage_pointer_is_a_frozen_path_and_tag():
    pointer = _ptr("0.1", "h2")
    assert (pointer.path, pointer.tag) == ("0.1", "h2")
    assert [field.name for field in dataclasses.fields(pointer)] == ["path", "tag"]
    with pytest.raises(dataclasses.FrozenInstanceError):
        pointer.path = "0.2"  # type: ignore[misc]


def test_the_slide_is_parsed_in_body_context_with_html5lib():
    """``parse_slide_body`` returns the bs4 ``<body>`` of an html5lib parse with the
    ``<!DOCTYPE html><body>`` prefix: a leading ``<style>`` stays in the body (without
    the prefix it would go to ``<head>``) and a ``<table>`` gains its implied
    ``<tbody>`` (lxml and html.parser leave it out)."""
    from bs4 import Tag

    sp = _sp()
    body = sp.parse_slide_body(
        "<style>.a>.b{color:red}</style><div class='slide'><table><tr><td>1</td></tr></table></div>"
    )
    assert isinstance(body, Tag) and body.name == "body"
    assert [child.name for child in body.find_all(recursive=False)] == ["style", "div"]
    table = body.find("table")
    assert [child.name for child in table.find_all(recursive=False)] == ["tbody"]


# ===========================================================================
# 2. Browser/html5lib tree parity: the shared fixture (Review Focus 3)
# ===========================================================================

#: What the element each fixture path names IS, beyond its tag, so an index that is
#: off by one onto a sibling with the same tag is red: ``text`` is the element's whole
#: text, ``starts`` a prefix of it, ``attrs`` a subset of its attributes.  Test-side
#: only: the fixture stays ``{name, html, path, tag}`` (C19).
IDENTITY: Dict[str, Dict[str, Any]] = {
    "kpi-cards-grid-title": {"text": "Profitable, cash-generative, de-levering growth"},
    "kpi-cards-grid-card-value": {"text": "$82.6M", "attrs": {"class": "v"}},
    "kpi-cards-grid-footer-logo": {"attrs": {"alt": "databricks"}},
    "kpi-cards-grid-footer-page": {"text": "8 / 16", "attrs": {"class": "pg"}},
    "cover-svg": {"attrs": {"width": "220", "height": "240"}},
    "cover-svg-centre-circle": {"attrs": {"cx": "110", "cy": "120", "r": "5"}},
    "cover-title": {"starts": "Meridian Components", "attrs": {"class": "dk-title"}},
    "cover-title-line-break": {"text": ""},
    "combo-chart-highlight-bar": {"attrs": {"class": "bar hi", "x": "590"}},
    "combo-chart-legend-swatch-svg": {"attrs": {"width": "24", "height": "14"}},
    "combo-chart-table-implied-tbody-cell": {"text": "1,240"},
    "combo-chart-callout-paragraph": {"starts": "Operating margin rose 2.1 points"},
    "chartjs-canvas": {"attrs": {"id": "segChart"}},
    "chartjs-card-value": {"text": "29%"},
    "table-without-tbody-cell": {"text": "1,240"},
    "table-without-tbody-implied-tbody": {"text": "MetricFY24Revenue1,240"},
    "p-holding-div-block": {"text": "Inner block", "attrs": {"class": "box"}},
    "p-holding-div-stray-end-tag-p": {"text": ""},
    "p-holding-div-following-heading": {"text": "After"},
    "leading-style-element": {"starts": ".slide > h1 { color: #FF3621; }"},
    "leading-style-title": {"text": "Profit & loss"},
    "leading-style-paragraph": {"text": "R&D <up> 12%"},
    "comments-and-whitespace-title": {"text": "Title"},
    "comments-and-whitespace-list-item": {"text": "Two"},
    "foster-parented-div": {"text": "Fostered", "attrs": {"class": "note"}},
    "foster-parented-table-cell": {"text": "1"},
    "auto-closed-list-item": {"text": "Three"},
    "auto-closed-paragraph": {"text": "Next"},
    "handles-text-span": {"text": "Slide {{slide:number}} of {{slide:count}}"},
    "handles-asset-background": {"attrs": {"class": "logo"}},
}


#: The brief's required cases, and the real slide each real-slide case pastes
#: verbatim (C19); ``None`` for the hand-written parser edge cases.
REQUIRED_CASES = {
    "kpi-cards-grid-card-value": "08-kpi-cards-grid.html",
    "combo-chart-highlight-bar": "03-svg-combo-chart-legend-callout.html",
    "cover-svg": "01-cover-gradient-svg-art.html",
    "chartjs-canvas": "11-chartjs-canvas.html",
    "table-without-tbody-cell": None,
    "p-holding-div-block": None,
    "leading-style-title": None,
    "comments-and-whitespace-list-item": None,
}


def test_the_fixture_holds_the_required_cases_with_unique_names():
    assert len(ENTRY_IDS) == len(set(ENTRY_IDS)), "fixture names must be unique"
    assert set(IDENTITY) <= set(ENTRY_IDS), sorted(set(IDENTITY) - set(ENTRY_IDS))
    by_name = {entry["name"]: entry for entry in ENTRIES}
    for name, source in REQUIRED_CASES.items():
        assert name in by_name, name
        if source is not None:
            assert by_name[name]["html"] == _real(source), f"{name} must paste {source} verbatim"
    leading = by_name["leading-style-title"]["html"]
    css = leading[len("<style>") : leading.index("</style>")]
    assert leading.startswith("<style>") and ">" in css, "a > in the leading style's CSS"
    assert "&amp;" in leading
    assert "<tbody" not in by_name["table-without-tbody-cell"]["html"]


@pytest.mark.parametrize("entry", ENTRIES, ids=ENTRY_IDS)
def test_every_fixture_path_resolves_to_its_tag(entry):
    """``element_at_path(parse_slide_body(html), path).name == tag`` for every case,
    and it is the element meant."""
    sp = _sp()
    element = sp.element_at_path(sp.parse_slide_body(entry["html"]), entry["path"])
    assert element is not None, f"{entry['path']!r} did not resolve"
    assert element.name == entry["tag"]
    expected = IDENTITY.get(entry["name"], {})
    if "text" in expected:
        assert _text(element) == expected["text"]
    if "starts" in expected:
        assert _text(element).startswith(expected["starts"]), _text(element)[:80]
    for name, value in expected.get("attrs", {}).items():
        assert _attr(element, name) == value, name


# ===========================================================================
# 3. element_at_path: int() steps, and None for a bad path (U3)
# ===========================================================================


@pytest.mark.parametrize(
    "spelled, plain",
    [
        ("0.٣", "0.3"),  # ARABIC-INDIC DIGIT THREE: \d admits it, int() reads 3
        ("0.0003", "0.3"),
        ("00.1", "0.1"),
        ("0.2.٣.01", "0.2.3.1"),
    ],
    ids=["non-ascii-digit", "leading-zeros", "leading-zero-first-step", "mixed"],
)
def test_each_path_step_is_read_with_int(spelled, plain):
    sp = _sp()
    body = sp.parse_slide_body(KPI)
    expected = sp.element_at_path(body, plain)
    assert expected is not None
    assert sp.element_at_path(body, spelled) is expected


@pytest.mark.parametrize(
    "path",
    [
        "",
        "a",
        "0.a",
        "0..1",
        ".0",
        "0.",
        "1",  # body has one element child
        "0.5",  # div.slide has five
        "0.2.6",  # the grid has six cards
        "0.2.3.1.0",  # the card value holds only text
        "9999",
        "-1",  # out of range: never Python's last child
        "0.-1",
    ],
)
def test_a_bad_path_resolves_to_none_and_never_raises(path):
    sp = _sp()
    body = sp.parse_slide_body(KPI)
    assert sp.element_at_path(body, "0.2.3.1") is not None, "control: a good path resolves"
    assert sp.element_at_path(body, path) is None


# ===========================================================================
# 4. mark_pointed_elements marks exactly the named elements (U3, C20)
# ===========================================================================


@pytest.mark.parametrize("entry", ENTRIES, ids=ENTRY_IDS)
def test_marking_a_fixture_element_marks_exactly_it(entry):
    """The output is the input tree plus ``data-tellr-pointed=""`` on that element
    and nothing else; stripping the marks gives the input tree back; and it is the
    body's inner HTML (C20: html5lib's serialisation, compared as a tree)."""
    sp = _sp()
    html, path, tag = entry["html"], entry["path"], entry["tag"]
    out = sp.mark_pointed_elements(html, [_ptr(path, tag)])
    assert isinstance(out, str), f"{path!r} {tag!r} should mark, got {out!r}"
    assert _marked(out) == [(path, tag, "")]
    assert _tree(out) == _tree(html, mark=[path])
    assert _tree(sp.strip_pointer_marks(out)) == _tree(html)
    _assert_body_inner_html(out)


def test_marking_several_elements_marks_exactly_them():
    """Four pointers on the real combo-chart slide, given out of document order: the
    title, the FY24 bar inside the svg, a cell of the table with no tbody and a
    callout paragraph."""
    sp = _sp()
    pointers = [
        _ptr("0.2.0.3.0.2.1", "td"),
        _ptr("0.1", "h2"),
        _ptr("0.2.1.1", "p"),
        _ptr("0.2.0.0.15", "rect"),
    ]
    out = sp.mark_pointed_elements(COMBO, pointers)
    assert isinstance(out, str)
    assert _marked(out) == [
        ("0.1", "h2", ""),
        ("0.2.0.0.15", "rect", ""),
        ("0.2.0.3.0.2.1", "td", ""),
        ("0.2.1.1", "p", ""),
    ]
    assert _tree(out) == _tree(COMBO, mark=["0.1", "0.2.0.0.15", "0.2.0.3.0.2.1", "0.2.1.1"])
    assert _tree(sp.strip_pointer_marks(out)) == _tree(COMBO)
    _assert_body_inner_html(out)


def test_a_duplicate_pointer_marks_its_element_once():
    sp = _sp()
    out = sp.mark_pointed_elements(KPI, [_ptr("0.1", "h2"), _ptr("0.1", "h2")])
    assert isinstance(out, str)
    assert _marked(out) == [("0.1", "h2", "")]
    assert _tree(out) == _tree(KPI, mark=["0.1"])


def test_a_mark_already_in_the_slide_is_removed_before_marking():
    """U3: the result carries the mark on the named elements and on nothing else, so a
    stray mark the stored slide already holds (bare, valued, on another element or on
    the pointed one with another value) is gone."""
    sp = _sp()
    stray = (
        '<div class="slide"><h1 data-tellr-pointed="old">Title</h1>'
        "<p data-tellr-pointed>Body</p>"
        '<ul><li DATA-TELLR-POINTED="x">One</li><li>Two</li></ul></div>'
    )
    clean = '<div class="slide"><h1>Title</h1><p>Body</p><ul><li>One</li><li>Two</li></ul></div>'
    out = sp.mark_pointed_elements(stray, [_ptr("0.0", "h1"), _ptr("0.2.1", "li")])
    assert isinstance(out, str)
    assert _marked(out) == [("0.0", "h1", ""), ("0.2.1", "li", "")]
    assert _tree(out) == _tree(clean, mark=["0.0", "0.2.1"])
    # Control: the same pointers on the same slide without the strays.
    assert _tree(
        sp.mark_pointed_elements(clean, [_ptr("0.0", "h1"), _ptr("0.2.1", "li")])
    ) == _tree(out)


@pytest.mark.parametrize(
    "pointers",
    [
        [("0.5", "p")],  # div.slide has five element children
        [("0.2.3.9", "div")],
        [("0.1", "h1")],  # the title is an h2
        [("0.4.1", "div")],  # the page number is a span
        [("", "div")],
        [("0.x", "p")],
        [("0..1", "h2")],
        [("-1", "div")],
        [("0.1", "h2"), ("0.2.3.1", "div"), ("0.9", "p")],  # one stale among good
        [("0.9", "p"), ("0.1", "h2")],  # the stale one first
        [("0.1", "h2"), ("0.2.3.1", "span")],  # one wrong tag among good
    ],
    ids=[
        "missing-path",
        "missing-deep-path",
        "tag-differs",
        "tag-differs-deep",
        "empty-path",
        "malformed-step",
        "empty-step",
        "negative-step",
        "one-stale-among-good",
        "stale-first",
        "one-wrong-tag-among-good",
    ],
)
def test_any_stale_pointer_gives_none_for_the_whole_call(pointers):
    sp = _sp()
    good = sp.mark_pointed_elements(KPI, [_ptr("0.1", "h2"), _ptr("0.2.3.1", "div")])
    assert isinstance(good, str), "control: the good pointers alone mark"
    assert sp.mark_pointed_elements(KPI, [_ptr(path, tag) for path, tag in pointers]) is None


def test_tags_are_compared_case_insensitively():
    """U3: ``StageElement.tag`` is lowercase, html5lib keeps ``linearGradient`` and
    ``foreignObject`` in camelCase; and an uppercase pointer tag matches too."""
    sp = _sp()
    out = sp.mark_pointed_elements(
        CAMEL_SVG, [_ptr("0.0.0.0", "lineargradient"), _ptr("0.0.1", "foreignobject")]
    )
    assert isinstance(out, str)
    assert _marked(out) == [("0.0.0.0", "linearGradient", ""), ("0.0.1", "foreignObject", "")]
    assert _tree(out) == _tree(CAMEL_SVG, mark=["0.0.0.0", "0.0.1"])

    upper = sp.mark_pointed_elements(KPI, [_ptr("0.1", "H2")])
    assert isinstance(upper, str)
    assert _marked(upper) == [("0.1", "h2", "")]
    # Control: case-insensitive is not "any tag".
    assert sp.mark_pointed_elements(CAMEL_SVG, [_ptr("0.0.1", "foreign")]) is None


def test_the_marked_slide_keeps_every_handle_verbatim():
    """U6: the stored ``{{image:…}}``, ``{{ds-asset:…}}`` and ``{{slide:number}}`` /
    ``{{slide:count}}`` handles survive marking verbatim, in attributes and in text,
    including on a marked element whose own attributes hold one."""
    sp = _sp()
    out = sp.mark_pointed_elements(
        HANDLES_HTML, [_ptr("0.0", "h1"), _ptr("0.1", "img"), _ptr("0.2", "div")]
    )
    assert isinstance(out, str)
    for handle in HANDLES:
        assert out.count(handle) == 1, handle
    body = _parse(out)
    assert body.find("img")["src"] == "{{image:abc}}"
    assert body.find("div", class_="logo")["style"] == "background-image:url('{{ds-asset:logo}}')"
    assert body.find("p").get_text() == "Slide {{slide:number}} of {{slide:count}} & more"
    assert _tree(out) == _tree(HANDLES_HTML, mark=["0.0", "0.1", "0.2"])


# ===========================================================================
# 5. strip_pointer_marks: attribute syntax only, every other byte kept (U4)
# ===========================================================================


@pytest.mark.parametrize("slide", REAL_SLIDES, ids=[path.name for path in REAL_SLIDES])
def test_strip_leaves_every_real_slide_byte_identical(slide):
    html = slide.read_text(encoding="utf-8")
    out = _sp().strip_pointer_marks(html)
    assert type(out) is str
    assert out.encode("utf-8") == html.encode("utf-8")


@pytest.mark.parametrize(
    "html",
    [
        '<h1 data-tellr-pointed-by="x">T</h1>',
        '<h1 data-tellr-pointedx="1">T</h1>',
        '<h1 x-data-tellr-pointed="">T</h1>',
        '<p>Set data-tellr-pointed="x" on it, or data-tellr-pointed alone</p>',
        "<p>data-tellr-pointed</p>",
        "<p>&lt;h1 data-tellr-pointed&gt; is how a mark looks</p>",
        "<style>[data-tellr-pointed] { outline: 2px solid red; }</style><p>a &gt; b</p>",
        '<DIV CLASS="A"><P>x &amp; y &nbsp;▲</P></DIV>\r\n<!-- note -->\r\n',
        "<div title='a>b'><img src=\"{{image:abc}}\" alt=x></div>",
    ],
    ids=[
        "name-only-starts-with-it",
        "name-with-a-suffix",
        "name-with-a-prefix",
        "text-mentions-it",
        "text-is-it",
        "escaped-tag-in-text",
        "css-selector-in-style",
        "uppercase-crlf-entities-unicode",
        "quoted-gt-and-handle",
    ],
)
def test_strip_leaves_markup_without_a_mark_byte_identical(html):
    out = _sp().strip_pointer_marks(html)
    assert out.encode("utf-8") == html.encode("utf-8")


@pytest.mark.parametrize(
    "marked, expected",
    [
        ("<h1 data-tellr-pointed>T</h1>", "<h1>T</h1>"),
        ('<h1 data-tellr-pointed="">T</h1>', "<h1>T</h1>"),
        ('<h1 data-tellr-pointed="x">T</h1>', "<h1>T</h1>"),
        ("<h1 data-tellr-pointed='x'>T</h1>", "<h1>T</h1>"),
        ("<h1 data-tellr-pointed=x>T</h1>", "<h1>T</h1>"),
        ('<h1 DATA-TELLR-POINTED="">T</h1>', "<h1>T</h1>"),
        ("<H1 Data-Tellr-Pointed>T</H1>", "<H1>T</H1>"),
        ('<h1 class="t" data-tellr-pointed="" id="a">T</h1>', '<h1 class="t" id="a">T</h1>'),
        ('<h1 data-tellr-pointed class="t">T</h1>', '<h1 class="t">T</h1>'),
        ('<h1 class="t" data-tellr-pointed>T</h1>', '<h1 class="t">T</h1>'),
        ('<img src="a.png" data-tellr-pointed="">', '<img src="a.png">'),
        ("<br data-tellr-pointed/>", "<br/>"),
        ('<rect data-tellr-pointed="" x="1" />', '<rect x="1" />'),
        ('<h1\n  data-tellr-pointed=""\n  class="t">T</h1>', '<h1\n  class="t">T</h1>'),
        ('<h1\tdata-tellr-pointed="">T</h1>', "<h1>T</h1>"),
        ('<h1 data-tellr-pointed="a>b">T</h1>', "<h1>T</h1>"),
        ('<h1 title="a>b" data-tellr-pointed="">T</h1>', '<h1 title="a>b">T</h1>'),
        (
            '<h1 data-tellr-pointed-by="x" data-tellr-pointed="">T</h1>',
            '<h1 data-tellr-pointed-by="x">T</h1>',
        ),
        (
            '<div data-tellr-pointed=""><p data-tellr-pointed>a data-tellr-pointed b</p></div>',
            "<div><p>a data-tellr-pointed b</p></div>",
        ),
    ],
    ids=[
        "bare",
        "empty-value",
        "double-quoted-value",
        "single-quoted-value",
        "unquoted-value",
        "uppercase-name",
        "mixed-case-name-and-tag",
        "between-attributes",
        "bare-before-another",
        "bare-last",
        "void-element",
        "self-closing-no-space",
        "svg-self-closing",
        "newline-whitespace",
        "tab-whitespace",
        "gt-inside-its-value",
        "gt-inside-an-earlier-value",
        "beside-a-longer-name",
        "nested-with-text-mention",
    ],
)
def test_strip_removes_the_attribute_and_the_whitespace_before_it(marked, expected):
    out = _sp().strip_pointer_marks(marked)
    assert out.encode("utf-8") == expected.encode("utf-8")


@pytest.mark.parametrize(
    "marked, expected",
    [
        ("<img src=a.png data-tellr-pointed/>", "<img src=a.png />"),
        ('<br class=x data-tellr-pointed=""/>', "<br class=x />"),
        ('<p class=t data-tellr-pointed="x"id=a>T</p>', "<p class=t id=a>T</p>"),
        ('<p data-tellr-pointed=""class="x">T</p>', '<p class="x">T</p>'),
        (
            '<p a=b data-tellr-pointed data-tellr-pointed="y"/>',
            "<p a=b />",
        ),
        ('<br class="x" data-tellr-pointed=""/>', '<br class="x"/>'),
    ],
    ids=[
        "slash-after-an-unquoted-value",
        "valued-mark-then-slash-after-an-unquoted-value",
        "no-space-after-the-mark-after-an-unquoted-value",
        "no-space-after-the-mark-after-the-tag-name",
        "two-marks-then-slash-after-an-unquoted-value",
        "control-slash-after-a-quoted-value",
    ],
)
def test_strip_never_joins_the_marks_neighbours(marked, expected):
    """Reviewer (Task 4): the whitespace before a mark stays when taking it would join
    the tokens either side: an unquoted value would swallow the ``/`` after the mark
    (``src`` = ``a.png/``), or the attribute after a quoted mark value would run into
    the tag name or the value before it.  The tree is the input's without the marks."""
    out = _sp().strip_pointer_marks(marked)
    assert out.encode("utf-8") == expected.encode("utf-8")
    assert _tree(out) == _tree(marked, mark=[])


@pytest.mark.parametrize(
    "html",
    [
        "<div><pre>\n\ncode</pre><textarea>\n\ny &amp; z</textarea><listing>\n\nq</listing></div>",
        "<div><xmp>a &amp; <b></xmp><iframe>a &amp; b</iframe></div>",
        "<div><noembed>a &amp; b</noembed><noframes>&lt;p&gt;</noframes></div>",
    ],
    ids=["leading-newline-kept", "xmp-and-iframe-text", "noembed-and-noframes-text"],
)
def test_marking_keeps_the_tree_of_text_the_parser_reads_specially(html):
    """Reviewer (Task 4): C20's tree equality on what the fixture does not hold.  The
    parser drops the first newline of a ``pre``, ``textarea`` or ``listing``, so a
    second one must be written back; and the text of a raw-text element is written as
    is, or an ``&`` read back as ``&amp;``."""
    sp = _sp()
    out = sp.mark_pointed_elements(html, [_ptr("0", "div")])
    assert isinstance(out, str)
    assert _tree(out) == _tree(html, mark=["0"])
    assert _tree(sp.strip_pointer_marks(out)) == _tree(html)


def test_strip_restores_a_hand_marked_real_slide_byte_for_byte():
    """Marks in several forms on several elements of the real KPI slide: every one
    goes, and every other byte (newlines, ``▲``, ``·``, the base64 logo) is kept."""
    marked = (
        KPI.replace('<h2 class="dk-title">', '<h2 class="dk-title" data-tellr-pointed="">')
        .replace('<div class="v">$82.6M', '<div data-tellr-pointed class="v">$82.6M')
        .replace('<span class="pg">', "<span class=\"pg\" Data-Tellr-Pointed='x'>")
        .replace('alt="databricks">', 'alt="databricks" data-tellr-pointed=1>')
    )
    assert marked.lower().count(POINTED) == 4, "test fixture: four marks"
    assert _sp().strip_pointer_marks(marked).encode("utf-8") == KPI.encode("utf-8")
