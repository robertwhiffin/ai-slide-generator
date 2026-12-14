"""The html-it kit in Tellr's public wheel holds no internal material and no real names or figures.

Tellr ships ``src/vendor/html_it/`` in its public app wheel (``packages/databricks-tellr-app/setup.py``), and the
story writer reads the kit's story guide and worked examples into its prompt. html-it 0.5.3 carries a
Databricks-internal positioning pack and internal references, which ``scripts/html_it_kit_patches/scrub_internal.py``
removes at sync. These tests scan every shipped kit file, and check that the scrub patch is idempotent, refuses a pack
it has not reviewed, and leaves the example pack in the shape the builder and Tellr read.
"""
from __future__ import annotations

import ast
import json
import pathlib
import re
import shutil

import pytest

from scripts.html_it_kit_patches import scrub_internal
from src.services import htmlit_deck

REPO = pathlib.Path(__file__).resolve().parents[2]
SRC = REPO / "src"
KIT = htmlit_deck.KIT

FORBIDDEN = {
    "internal Google document": re.compile(r"docs\.google\.com/(document|presentation|spreadsheets)"),
    # The templates' generic "drive/my-drive" upload link is fine; a link to one file or folder is not.
    "internal Google Drive item": re.compile(r"drive\.google\.com/(file|drive/folders)"),
    "fiscal-year pitch": re.compile(r"FY2?7"),
    "dollar figure": re.compile(r"\$\d+(\.\d+)?[BMK]"),
    "local user path": re.compile(r"/Users/"),
    "email address": re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}"),
    "internal sales process": re.compile(r"Grow Your Accounts|\bGYA\b"),
    "internal skill path": re.compile(r"databricks-solution-builder"),
    "internal positioning document": re.compile(r"DATABRICKS_POSITIONING"),
    "internal tool": re.compile(r"Solution Builder"),
}


def _wheel_patterns() -> list[str]:
    tree = ast.parse((REPO / "packages" / "databricks-tellr-app" / "setup.py").read_text(encoding="utf-8"))
    calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call)
             and getattr(n.func, "id", getattr(n.func, "attr", None)) == "setup"]
    assert len(calls) == 1
    package_data = ast.literal_eval({k.arg: k.value for k in calls[0].keywords}["package_data"])
    return [p for p in package_data["src"] if p.startswith("vendor/html_it/")]


def shipped_kit_files() -> list[pathlib.Path]:
    """Every file under src/vendor/html_it/ that setup.py's package_data puts in the wheel."""
    files = {p for pattern in _wheel_patterns() for p in SRC.glob(pattern)
             if p.is_file() and "__pycache__" not in p.parts and p.suffix != ".pyc"}
    return sorted(files)


def _hits(text: str) -> list[str]:
    out = []
    for i, line in enumerate(text.splitlines(), 1):
        for name, pattern in FORBIDDEN.items():
            for m in pattern.finditer(line):
                out.append(f"line {i}: {name}: {line[max(0, m.start() - 40):m.end() + 40]!r}")
    return out


def test_the_scan_covers_every_kit_file_the_wheel_ships():
    rels = {p.relative_to(KIT).as_posix() for p in shipped_kit_files()}
    assert {"positioning_data.json", "DEMO_PACKAGE.md", "build_demo_deck.py", "build_demo_runbook.py",
            "examples/demo-package/demo_story.json", "examples/demo-package/DEMO_DECK.html",
            "examples/pov-package/pov_story.json", "template-present-notes.html", "PROVENANCE.md"} <= rels


@pytest.mark.parametrize("path", shipped_kit_files(), ids=lambda p: p.relative_to(KIT).as_posix())
def test_no_shipped_kit_file_holds_internal_material(path):
    hits = _hits(path.read_text(encoding="utf-8"))
    assert hits == [], f"{path.relative_to(REPO)} holds internal material:\n" + "\n".join(hits)


@pytest.mark.parametrize("sample", [
    "https://docs.google.com/presentation/d/abc/edit", "https://drive.google.com/file/d/abc", "the FY27 pitch",
    "$12B to $34B", "/Users/someone/x", "someone@example.com", "Grow Your Accounts", "GYA",
    ".claude/skills/databricks-solution-builder/tools", "DATABRICKS_POSITIONING.md", "Solution Builder",
])
def test_the_scan_catches_each_forbidden_kind(sample):
    assert _hits(sample)


def test_the_scan_allows_the_generic_upload_link_and_public_docs():
    assert _hits("https://drive.google.com/drive/my-drive https://docs.databricks.com/aws/en/genie/ "
                 "https://learn.microsoft.com/en-us/azure/databricks/ 30-day readmission, 450-bed") == []


# --- the example pack --------------------------------------------------------------


def test_the_pack_is_a_labelled_example_with_no_sources_dates_or_figures():
    pack = json.loads((KIT / "positioning_data.json").read_text(encoding="utf-8"))
    assert pack["positioning_version"] == "example"
    assert "not Databricks positioning" in pack["note"]
    for key in ("sources", "generated_from", "last_verified", "review_by"):
        assert key not in pack
    assert pack["verticals"]
    for v in pack["verticals"]:
        assert set(v) == {"vertical", "kpis", "one_decision"}, v["vertical"]


def test_the_pack_keeps_the_shape_the_builder_and_tellr_read():
    pack = json.loads((KIT / "positioning_data.json").read_text(encoding="utf-8"))
    assert pack["four_cs"] == ["Context", "Control", "Cost", "Choice"]
    # The builder's quiet platform rows and platform_docs.py's linked names are keyed by these layer names.
    deck = htmlit_deck.kit()["deck"]
    assert [l["layer"] for l in pack["layers"]] == list(deck.LAYER_SHORT) == list(deck.QUIET_NAMES)
    for l in pack["layers"]:
        assert l["products"] and l["gives"] and set(l["answers"]) <= set(pack["four_cs"])
    names = {v["vertical"] for v in pack["verticals"]}
    # The builder's healthcare and life sciences set, and the two worked examples' verticals.
    assert {"Health plan", "Health system (provider)", "Biopharma", "Medical technology (MedTech)",
            "Energy and utilities"} <= names


def test_every_example_figure_is_marked_illustrative():
    for rel in ("examples/demo-package/demo_story.json", "examples/pov-package/pov_story.json"):
        story = json.loads((KIT / rel).read_text(encoding="utf-8"))
        assert story["key_numbers"]
        assert all(k.get("illustrative") is True for k in story["key_numbers"]), rel
        assert all("fictional" in s.lower() or "example" in s.lower() for s in story["sources"]), rel
        for k in story["key_numbers"]:
            if "source" in k:
                assert "fictional" in k["source"].lower(), (rel, k)


# --- the scrub patch -----------------------------------------------------------------


@pytest.fixture
def kit_copy(tmp_path):
    dest = tmp_path / "kit"
    shutil.copytree(KIT, dest, ignore=shutil.ignore_patterns("__pycache__"))
    return dest


def test_the_scrub_is_idempotent_on_the_vendored_kit(kit_copy):
    before = {p: p.read_bytes() for p in kit_copy.rglob("*") if p.is_file()}
    results = scrub_internal.patch(kit_copy)
    assert results and all(status == "already" for _, status in results)
    assert {p: p.read_bytes() for p in kit_copy.rglob("*") if p.is_file()} == before


def test_the_scrub_converts_only_html_it_053s_own_pack(kit_copy):
    pack = kit_copy / "positioning_data.json"
    pack.write_text(json.dumps({"verticals": [], "layers": [], "four_cs": []}), encoding="utf-8")
    deck = (kit_copy / "build_demo_deck.py").read_bytes()
    with pytest.raises(ValueError, match="not html-it 0.5.3's positioning pack"):
        scrub_internal.patch(kit_copy)
    assert (kit_copy / "build_demo_deck.py").read_bytes() == deck


def test_a_moved_passage_fails_loudly_and_leaves_the_kit_untouched(kit_copy):
    guide = kit_copy / "DEMO_PACKAGE.md"
    # A release that rewords the passage: neither html-it's text nor the scrubbed text is there any more.
    text = guide.read_text(encoding="utf-8")
    assert text.count("The order works outside in:") == 1
    guide.write_text(text.replace("The order works outside in:", "The topics run in this order:"), encoding="utf-8")
    before = {p: p.read_bytes() for p in kit_copy.rglob("*") if p.is_file()}
    with pytest.raises(ValueError, match="passage changed"):
        scrub_internal.patch(kit_copy)
    assert {p: p.read_bytes() for p in kit_copy.rglob("*") if p.is_file()} == before


def test_the_example_pack_is_built_from_the_upstream_shape():
    upstream = {
        "generated_from": "X.md", "positioning_version": "FY27", "narrative": "n", "last_verified": "d",
        "review_by": "d", "sources": ["s"], "four_cs": ["Context"], "note": "internal",
        "layers": [{"layer": "L", "products": "P", "gives": "G", "answers": ["Context"]}],
        "verticals": [{"vertical": "Telecommunications", "value_at_stake": "a figure",
                       "kpis": ["Churn", *scrub_internal.EBITDA_SPLIT], "one_decision": "Q?"}],
    }
    pack = scrub_internal.example_pack(upstream)
    assert pack == {
        "note": scrub_internal.PACK_NOTE, "positioning_version": "example", "narrative": scrub_internal.PACK_NARRATIVE,
        "four_cs": ["Context"], "layers": upstream["layers"],
        "verticals": [{"vertical": "Telecommunications", "kpis": ["Churn", scrub_internal.EBITDA],
                       "one_decision": "Q?"}],
    }


@pytest.mark.parametrize("rel, drop_vertical", [
    ("examples/demo-package/demo_story.json", False),
    ("examples/pov-package/pov_story.json", False),
    ("examples/pov-package/pov_story.json", True),
])
def test_the_builders_default_notes_name_no_figure_and_no_fiscal_year(rel, drop_vertical):
    """With the story's own notes removed, the deck and runbook carry the builders' default notes."""
    story = json.loads((KIT / rel).read_text(encoding="utf-8"))
    story.get("deck", {}).pop("notes", None)
    if drop_vertical:
        story.pop("vertical", None)
    htmlit_deck.clear_build_cache()
    try:
        pages = [htmlit_deck.render(story, "deck.html"), htmlit_deck.render(story, "runbook.html")]
    finally:
        htmlit_deck.clear_build_cache()
    for page in pages:
        assert _hits(page) == []
        assert "value at stake" not in page.lower() and "fiscal year" not in page.lower()
