"""Task A15 (tests): the Release A docs say what Release A does, in parts and rules, with no shape menu.

The new text ("the scope") is the whole ``### html-it decks`` section of ``docs/technical/slide-viewer.md`` plus
the ``topic_kinds.py`` and ``builds_level.py`` rows of ``scripts/html_it_kit_patches/README.md``. Both are
extracted by heading or row start, never by line number.

Tests 1 to 3 hold for any text: every cited path and symbol exists at HEAD, no long dash, no affirmative menu
phrase (plan Global Constraints: "No capability menu"). Test 4 is behavioural: it is red until the docs name the
Release A rules, each by an anchor that is a fact from the code (a symbol or a short phrase), not an exact
sentence. Test 5 pins that the old rules are gone. B6 extends this file: ``scope_text()``, ``cited_problems()``
and ``menu_hits()`` take any text.

What counts as a path: a backticked token with no space or markup that starts with ``src/``, ``scripts/``,
``frontend/``, ``tests/`` or ``docs/``, or a bare file name ending ``.py .ts .tsx .sh .md .json`` (looked up by
base name). What counts as a symbol: a backticked token (trailing ``(...)`` and ``.attr`` dropped) that is one
identifier and is not a plain word, so it has an underscore, or an inner capital (``textEditable``,
``HtmlitDeckFrame``), or is ALL CAPS of four or more letters (``KINDS``). Plain words (``medium``), keys with a
dot, hyphen, colon or slash (``deck.builds``, ``unsourced-figure``, ``<tid>/<n>``), CSS, URLs and commands are
not symbols. A symbol must appear as a whole word in a source file under ``src/``, ``scripts/``,
``frontend/src/`` or ``tests/`` (this file excluded, so its own fake names never count)."""

from __future__ import annotations

import functools
import os
import pathlib
import re

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
SLIDE_VIEWER = ROOT / "docs" / "technical" / "slide-viewer.md"
README = ROOT / "scripts" / "html_it_kit_patches" / "README.md"
SECTION = "### html-it decks"
README_ROWS = ("topic_kinds.py", "builds_level.py")
CORPUS_DIRS = ("src", "scripts", "frontend/src", "tests")
CORPUS_EXT = (".py", ".ts", ".tsx", ".js", ".sh", ".md", ".json", ".html")
SKIP_DIRS = {"node_modules", ".venv", "__pycache__", ".git", "dist", "build"}
PATH_ROOTS = ("src/", "scripts/", "frontend/", "tests/", "docs/")
FILE_EXT = (".py", ".ts", ".tsx", ".sh", ".md", ".json")
LONG_DASHES = ("—", "–")
MENU_PHRASES = (
    "the slide types are", "supported slide types", "available slide types", "these slide types",
    "slide types you can", "kinds of slide you can", "you can build", "html-it can build these",
    "available shapes", "supported diagrams", "supported shapes",
)


# ---- extraction ------------------------------------------------------------------------------------------

def slide_viewer_section() -> str:
    text = SLIDE_VIEWER.read_text(encoding="utf-8")
    start = text.index(SECTION)
    nxt = re.search(r"^### ", text[start + len(SECTION):], re.M)
    return text[start: start + len(SECTION) + nxt.start()] if nxt else text[start:]


def readme_rows() -> str:
    rows = [ln for ln in README.read_text(encoding="utf-8").splitlines()
            if any(ln.startswith(f"| `{name}`") for name in README_ROWS)]
    return "\n".join(rows)


def scope_text() -> str:
    return slide_viewer_section() + "\n" + readme_rows()


# ---- citations -------------------------------------------------------------------------------------------

@functools.lru_cache(maxsize=1)
def _corpus() -> str:
    me = pathlib.Path(__file__).resolve()
    parts = []
    for d in CORPUS_DIRS:
        for dirpath, dirnames, files in os.walk(ROOT / d):
            dirnames[:] = [x for x in dirnames if x not in SKIP_DIRS]
            for f in files:
                p = pathlib.Path(dirpath, f)
                if f.endswith(CORPUS_EXT) and p.resolve() != me:
                    try:
                        parts.append(p.read_text(encoding="utf-8", errors="ignore"))
                    except OSError:
                        pass
    return "\n".join(parts)


@functools.lru_cache(maxsize=1)
def _basenames() -> frozenset:
    names = set()
    for d in CORPUS_DIRS + ("docs",):
        for _, dirnames, files in os.walk(ROOT / d):
            dirnames[:] = [x for x in dirnames if x not in SKIP_DIRS]
            names.update(files)
    return frozenset(names)


def _symbol_in_code(name: str) -> bool:
    return re.search(rf"(?<![A-Za-z0-9_]){re.escape(name)}(?![A-Za-z0-9_])", _corpus()) is not None


def _is_path(tok: str) -> bool:
    if re.search(r"[\s<>{}:?=*]", tok) or tok.startswith(("http", "/")):
        return False
    return tok.startswith(PATH_ROOTS) or (("/" not in tok) and tok.endswith(FILE_EXT))


def _symbol_of(tok: str):
    """The identifier a token cites, or None when it is not a symbol (see the module docstring)."""
    t = re.sub(r"\(.*\)$", "", tok.strip())
    t = re.sub(r"\.[A-Za-z_]\w*$", "", t) if re.fullmatch(r"[A-Za-z_]\w*\.[A-Za-z_]\w*", t) and "_" in t.split(".")[0] else t
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", t):
        return None
    inner_capital = bool(re.search(r"[a-z]", t) and re.search(r"[A-Z]", t[1:]))
    if "_" in t or inner_capital or (t.isupper() and len(t) >= 4):
        return t
    return None


def cited_problems(text: str) -> list:
    """Every cited path that does not exist and every cited symbol found nowhere in the code."""
    problems = []
    for tok in sorted(set(re.findall(r"`([^`\n]+)`", text))):
        if _is_path(tok):
            ok = (ROOT / tok).exists() if "/" in tok else tok in _basenames()
            if not ok:
                problems.append(f"path not found: {tok}")
            continue
        sym = _symbol_of(tok)
        if sym and not _symbol_in_code(sym):
            problems.append(f"symbol not found: {sym}")
    return problems


def menu_hits(text: str) -> list:
    flat = re.sub(r"\s+", " ", text).casefold()
    return [p for p in MENU_PHRASES if p in flat]


# ---- tests -----------------------------------------------------------------------------------------------

def test_scope_is_found():
    assert len(slide_viewer_section()) > 2000, "the `### html-it decks` section is missing or empty"
    for name in README_ROWS:
        assert f"| `{name}`" in readme_rows(), f"README row for {name} not found"


def test_1_cited_paths_and_symbols_exist():
    assert cited_problems(scope_text()) == []


def test_1b_the_checker_reports_a_fake_symbol_and_a_fake_path():
    fake = ("Uses `render_visual_tree_xyz()` and `scripts/html_it_kit_patches/no_such_file_xyz.py`, "
            "plus the real `render_visual` and `src/services/htmlit_quality.py`, and plain `medium`, "
            "`deck.builds`, `<tid>/<n>`, `unsourced-figure`.")
    got = cited_problems(fake)
    assert "symbol not found: render_visual_tree_xyz" in got
    assert "path not found: scripts/html_it_kit_patches/no_such_file_xyz.py" in got
    assert len(got) == 2, got


def test_2_no_long_dashes():
    text = scope_text()
    assert [d for d in LONG_DASHES if d in text] == []


def test_3_no_affirmative_menu_phrase():
    assert menu_hits(scope_text()) == []


def test_3b_menu_checker_allows_a_negation():
    assert menu_hits("There is no list of slide types. Html-it makes what the content needs.") == []
    assert menu_hits("The Slide  Types are title, section.") == ["the slide types are"]


def _anchors(*needles, rx=()):
    # The rules must be in the slide viewer's section itself: a README row that repeats an anchor never stands in.
    text = slide_viewer_section()
    flat = re.sub(r"\s+", " ", text)
    missing = [n for n in needles if n not in flat]
    missing += [r for r in rx if not re.search(r, flat, re.I)]
    return missing


def test_4a_visual_contract_is_parts_and_a_missing_shape_adds_a_part_or_layout_setting():
    assert _anchors("`visual`", rx=(r"\bparts?\b", r"add(ing)? a part", r"layout setting")) == []


def test_4b_the_diagram_test_is_named_by_its_function():
    kit = (ROOT / "scripts/html_it_kit_patches/topic_kinds.py").read_text(encoding="utf-8")
    assert "def general_relation" in kit
    assert _anchors("`general_relation`", rx=(r"diagram test",)) == []


def test_4c_medium_on_general_decks_builds_every_diagram_topic():
    assert "def general_levels" in (ROOT / "scripts/html_it_kit_patches/builds_level.py").read_text(encoding="utf-8")
    assert _anchors("`general_levels`", "Medium") == []


def test_4d_the_opening_map_has_both_labels_and_its_agenda_rule():
    assert _anchors("The plan", "Map", rx=(r"\bagenda\b", r"\bfive\b")) == []


def test_4e_ground_and_logo_tone_rule():
    assert _anchors("`--ground`", rx=(r"logo[^.]*\btone\b|\btone\b[^.]*logo",)) == []


def test_4f_line_key_for_visual_topics():
    assert _anchors(rx=(r"/@<?[a-z-]*build",)) == []


def test_4g_the_check_has_findings_and_advice_and_the_unsourced_figure_rule():
    # The toggle's key arrives in Release B (B1); at HEAD the gate is story_writer.visuals_on().
    assert "def visuals_on" in (ROOT / "src/services/graph/story_writer.py").read_text(encoding="utf-8")
    assert _anchors("`unsourced-figure`", "`visuals_on`", "`htmlit_quality`",
                    rx=(r"\bfindings?\b", r"\badvice\b", r"\btoggle\b")) == []


def test_4h_the_log_line():
    assert "def turn_log_line" in (ROOT / "src/services/graph/story_writer.py").read_text(encoding="utf-8")
    assert _anchors("`turn_log_line`") == []


def test_4i_databricks_install_shows_the_light_lockup():
    assert _anchors("`databricks_install`", rx=(r"light lockup",)) == []


def test_4j_known_items():
    missing = _anchors("`_ROWS`", rx=(
        r"story view[^.]*\bnumber", r"\brollback\b|\broll back\b|\brolled back\b",
        r"`compare`[^.]*`close`[^.]*Medium|`close`[^.]*`compare`[^.]*Medium",
        r"preset[^.]*ground|ground[^.]*preset"))
    assert missing == []


def test_4k_the_fit_grows_a_short_hero_to_1_80():
    assert _anchors("1.80", "`GENERAL_FIT_RANGE`") == []


def test_5_the_old_rules_are_gone():
    sv = SLIDE_VIEWER.read_text(encoding="utf-8")
    assert "A look with no logo leaves it hidden" not in sv
    assert "the first two built slides" not in sv
    item = re.search(r"^- \*Builds and Medium's fallback\.\*.*$", slide_viewer_section(), re.M)
    if item:
        assert "two at most" not in item.group(0)
    row = next(ln for ln in readme_rows().splitlines() if ln.startswith("| `topic_kinds.py`"))
    assert "first two built topics" not in row
    assert not re.search(r"general_builds_choice[^.|]*first two", row)
