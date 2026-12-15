"""The sync tooling for general-purpose html-it decks (plan Task 6a).

scripts/sync_html_it_kit.sh now also:

* vendors html-it's ``WRITING_RULES.md`` (scrubbed of the internal sales-process sentences) for the writer prompt;
* copies html-it's ``template-present-deck.html``, scrubs it with the same patches, and moves it to
  ``tests/unit/fixtures/htmlit_general/`` as the structure tests' reference, so it never ships in the wheel;
* rewrites the builder's ten-topic docstring (``scripts/html_it_kit_patches/general_docstring.py``).

These tests check the synced result and the scrub patch's handling of the template, which is optional in a kit.
"""
from __future__ import annotations

import ast
import hashlib
import html.parser
import importlib
import pathlib
import shutil

import pytest

from scripts.html_it_kit_patches import scrub_internal
from src.services import htmlit_deck
from tests.unit import test_htmlit_kit_no_internal as no_internal

REPO = pathlib.Path(__file__).resolve().parents[2]
KIT = htmlit_deck.KIT
UPSTREAM = pathlib.Path.home() / ".claude/plugins/marketplaces/html-it/skills/html-it/resources"
TEMPLATE = "template-present-deck.html"
FIXTURE = REPO / "tests/unit/fixtures/htmlit_general" / TEMPLATE
RULES = "WRITING_RULES.md"
BUILDER = "build_demo_deck.py"

# html-it 0.5.3's template, in order (TPL:421-620).
SLIDE_IDS = ["title", "intro", "cover", "part-2", "compare", "simulate", "close", "end"]
# The two Grow Your Accounts sentences the scrub removes from WRITING_RULES.md (:18 and :58), leading space included.
GYA_SENTENCES = (
    " Every client-facing asset, executive or not, also follows that file's section 9: the Grow Your Accounts (GYA) "
    "story order, Why Change, then Why Now, then Why You, with at most three claims about Databricks per topic.",
    " This is the give-and-get technique behind the `gya-brief` skill, which builds strategic briefs for the Grow "
    "Your Accounts (GYA) program, Databricks' executive engagement training; keep the wording consistent with it.",
)
HEADINGS = (
    "**Structure: goal and takeaway first.**",
    "**Sentences: easy for a high schooler.**",
    "**Tone toward the client: respect the present, sell the future.**",
    "**Mechanics.**",
    "**Tighten and warm the message.**",
    "**Plain words on a client slide, and scripts you can read aloud.**",
)
OLD_SENTENCE = "The ten topics are generated"


def _upstream(rel: str) -> bytes:
    path = UPSTREAM / rel
    if not path.is_file():
        pytest.skip(f"html-it's source is not on this machine ({path})")
    return path.read_bytes()


def _general_docstring():
    try:
        return importlib.import_module("scripts.html_it_kit_patches.general_docstring")
    except ModuleNotFoundError as exc:
        if exc.name != "scripts.html_it_kit_patches.general_docstring":
            raise
        pytest.fail("scripts/html_it_kit_patches/general_docstring.py is not written yet")


class _SlideIds(html.parser.HTMLParser):
    """Every data-slide-id on an element, in document order (script text is not parsed as markup)."""

    def __init__(self):
        super().__init__()
        self.ids = []

    def handle_starttag(self, tag, attrs):
        for name, value in attrs:
            if name == "data-slide-id":
                self.ids.append(value)


def _slide_ids(text: str) -> list[str]:
    parser = _SlideIds()
    parser.feed(text)
    parser.close()
    return parser.ids


# --- 1. the template is a test fixture, not a kit file ------------------------------


def test_the_template_is_moved_out_of_the_kit_into_the_test_fixture():
    assert not (KIT / TEMPLATE).exists(), "the template must not stay in src/vendor/html_it/ after the sync"
    assert FIXTURE.is_file(), f"the sync writes {FIXTURE.relative_to(REPO)}"
    assert _slide_ids(FIXTURE.read_text(encoding="utf-8")) == SLIDE_IDS


# --- 2. the wheel never ships it ------------------------------------------------------


def test_no_wheel_pattern_ships_the_template():
    patterns = no_internal._wheel_patterns()
    assert patterns
    for pattern in patterns:
        assert not pattern.startswith("tests/"), pattern
        shipped = [p for p in (REPO / "src").glob(pattern) if p.name == TEMPLATE]
        assert shipped == [], f"{pattern} ships {shipped}"
    # No package_data entry of the app wheel names the tests folder at all.
    tree = ast.parse((REPO / "packages" / "databricks-tellr-app" / "setup.py").read_text(encoding="utf-8"))
    [call] = [n for n in ast.walk(tree) if isinstance(n, ast.Call)
              and getattr(n.func, "id", getattr(n.func, "attr", None)) == "setup"]
    package_data = ast.literal_eval({k.arg: k.value for k in call.keywords}["package_data"])
    for key, entries in package_data.items():
        assert not key.startswith("tests"), key
        for entry in entries:
            assert "tests/" not in entry, (key, entry)


# --- 3. the fixture is the scrubbed upstream template --------------------------------


def test_the_template_fixture_holds_no_internal_material():
    assert FIXTURE.is_file(), f"the sync writes {FIXTURE.relative_to(REPO)}"
    text = FIXTURE.read_text(encoding="utf-8")
    hits = no_internal._hits(text)
    assert hits == [], "the template fixture holds internal material:\n" + "\n".join(hits)
    assert "Solution Builder" not in text
    upstream = _upstream(TEMPLATE)
    assert FIXTURE.read_bytes() != upstream, "the fixture must be the scrubbed template, not html-it's copy"
    # The template's four "Solution Builder" passages are the deck's first four scrub passages (TPL:78, 400, 1886,
    # 1909); with only those swapped, html-it's template is the fixture byte for byte.
    expected = upstream.decode("utf-8")
    passages = scrub_internal.PASSAGES[scrub_internal.DECK][:4]
    for old, new, count in passages:
        assert "Solution Builder" in old
        assert expected.count(old) == 1, old
        expected = expected.replace(old, new)
    assert text == expected


# --- 4. WRITING_RULES.md is vendored, scrubbed and recorded ----------------------------


def test_writing_rules_is_vendored_scrubbed_and_in_provenance():
    path = KIT / RULES
    assert path.is_file(), "the sync vendors WRITING_RULES.md into src/vendor/html_it/"
    text = path.read_bytes().decode("utf-8")
    assert "Grow Your Accounts" not in text
    assert "GYA" not in text
    for heading in HEADINGS:
        assert heading in text, heading
    # Only the two sentences go; the rest of html-it's file is intact.
    expected = _upstream(RULES).decode("utf-8")
    for sentence in GYA_SENTENCES:
        assert expected.count(sentence) == 1, sentence
        expected = expected.replace(sentence, "", 1)
    assert text == expected
    # PROVENANCE's checksums are taken after the patches (sync_html_it_kit.sh), so its row is the scrubbed file's.
    digest = hashlib.sha256(expected.encode("utf-8")).hexdigest()
    assert hashlib.sha256(path.read_bytes()).hexdigest() == digest
    provenance = (KIT / "PROVENANCE.md").read_text(encoding="utf-8")
    assert f"| `{RULES}` | `{digest}` |" in provenance.splitlines()
    # The template is not a kit file, so it has no checksum row.
    assert f"| `{TEMPLATE}` |" not in provenance


# --- 5. the builder's docstring describes both kinds of story -------------------------


def test_the_builder_docstring_no_longer_says_ten_topics_are_generated():
    general_docstring = _general_docstring()
    source = (KIT / BUILDER).read_text(encoding="utf-8")
    docstring = ast.get_docstring(ast.parse(source), clean=False)
    assert OLD_SENTENCE not in docstring
    assert OLD_SENTENCE not in source
    assert general_docstring.MARKER == "tellr:general_docstring"
    assert source.count(general_docstring.NEW) == 1
    assert source.count(general_docstring.MARKER) == 1
    assert general_docstring.NEW in docstring
    assert OLD_SENTENCE not in general_docstring.NEW


# --- 6. the scrub treats the template as optional ---------------------------------------


def _kit(tmp_path: pathlib.Path, with_template: bool) -> pathlib.Path:
    """The vendored kit, plus html-it's own template when asked for."""
    dest = tmp_path / "kit"
    shutil.copytree(KIT, dest, ignore=shutil.ignore_patterns("__pycache__"))
    if not (dest / RULES).exists():   # the scrub's WRITING_RULES.md passages need the file
        (dest / RULES).write_bytes(_upstream(RULES))
    if with_template:
        (dest / TEMPLATE).write_bytes(_upstream(TEMPLATE))
    return dest


def test_the_scrub_cleans_the_template_and_is_idempotent(tmp_path):
    kit = _kit(tmp_path, with_template=True)
    template = kit / TEMPLATE
    assert no_internal._hits(template.read_text(encoding="utf-8")), "html-it's template carries the passages"
    others = {p: p.read_bytes() for p in kit.rglob("*") if p.is_file() and p.name not in (TEMPLATE, RULES)}
    results = scrub_internal.patch(kit)
    hits = no_internal._hits(template.read_text(encoding="utf-8"))
    assert hits == [], "the scrub left internal material in the template:\n" + "\n".join(hits)
    assert (str(template), "patched") in results
    once = template.read_bytes()
    again = scrub_internal.patch(kit)
    assert (str(template), "already") in again
    assert template.read_bytes() == once
    assert {p: p.read_bytes() for p in others} == others, "only the template changes"
    assert once == FIXTURE.read_bytes(), "the scrub gives the fixture the sync wrote"


def test_the_scrub_skips_a_kit_without_the_template(tmp_path):
    kit = _kit(tmp_path, with_template=False)
    results = scrub_internal.patch(kit)
    assert results
    assert [path for path, _ in results if pathlib.Path(path).name == TEMPLATE] == []
    assert not (kit / TEMPLATE).exists()
