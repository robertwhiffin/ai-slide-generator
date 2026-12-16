"""Tellr's local patches to the vendored html-it 0.5.3 kit (scripts/html_it_kit_patches/).

Each patch swaps one exact html-it passage for a marked Tellr version. These tests check, for each:

* it applies to html-it's own 0.5.3 text (recovered from the vendored file by swapping back), and the
  result is byte-for-byte the vendored file, so PROVENANCE's checksum is the patch's own output;
* it is idempotent: a second run reports "already" and changes nothing;
* a missing or doubled anchor fails loudly and leaves the file untouched;
* the patched kit still builds a deck and a presenter that carry the patch.

The browser behaviour is in test_htmlit_host_toolbar_browser.py.
"""
from __future__ import annotations

import importlib
import importlib.util
import json
import pathlib
import re
import shutil
import subprocess

import pytest

from scripts.html_it_kit_patches import host_toolbar, present_via_host, presenter_line_edit, presenter_link
from src.services import htmlit_deck

REPO = pathlib.Path(__file__).resolve().parents[2]
KIT = htmlit_deck.KIT
DECK = "examples/demo-package/DEMO_DECK.html"
PRESENTER = "template-present-notes.html"
READING_DOC = "template-reading-doc.html"
BUILDER = "build_demo_deck.py"


class _NotWritten:
    """Stands in for a patch module that is not written yet, so every test that needs it fails by its name and the
    tests that do not need it still run. Once the module exists, the real one is used."""

    def __init__(self, name):
        self.__name__ = f"scripts.html_it_kit_patches.{name}"
        self._name = name

    def __getattr__(self, attr):
        if attr.startswith("__"):  # pytest's collection probes dunders; only a patch's own names fail
            raise AttributeError(attr)
        pytest.fail(f"scripts/html_it_kit_patches/{self._name}.py is not written yet (needed: {attr})")


def _patch_module(name):
    try:
        return importlib.import_module(f"scripts.html_it_kit_patches.{name}")
    except ModuleNotFoundError as exc:
        if exc.name != f"scripts.html_it_kit_patches.{name}":
            raise
        return _NotWritten(name)


# Save as HTML is one file with the presenter inside (plan Task 1): the head swap, and Present opening this same file.
single_file_presenter = _patch_module("single_file_presenter")
single_file_present_open = _patch_module("single_file_present_open")
# The wheel pages the deck (plan Task 3, Robert point 1a): the host's page and goto commands, and htmlit:wheel.
host_nav = _patch_module("host_nav")
# A Builds toggle in the editor (off by default) and in Present (Task 2b, Morgan 2026-12-10): the deck hears the
# presenter's builds command and reports whether it has builds; the presenter gets a Builds on/off button.
builds_toggle = _patch_module("builds_toggle")
presenter_builds = _patch_module("presenter_builds")
# Typing on html-it slides (Task 8, the way #402 types on Tellr slides): one block before html-it's boot lines that
# applies a person's typed text at boot in every context and, framed in Tellr, lets an editor type in place.
text_edit = _patch_module("text_edit")
# Moving and resizing boxes on html-it slides (Task 9, the way #406 lays out Tellr slides): one block before html-it's
# window.HTMLIT_DECK line that applies a person's layout at boot in every context and, framed in Tellr, lets an editor
# drag a box to move it and drag its handle to resize it.
box_layout = _patch_module("box_layout")
# The Edit toggle in the editor (Task 12b, Morgan 2026-12-11): html-it's host-state report also carries Tellr's own
# edit state, tellrEdit, from the body class text_edit.py and box_layout.py set.
edit_state = _patch_module("edit_state")
# The talk track prints readable in dark theme (Task 14, Morgan 2026-12-11): html-it's reading doc flips to its light
# theme on beforeprint, puts the reader's theme back on afterprint, and prints html and body white.
reading_doc_print = _patch_module("reading_doc_print")
# Every Databricks name on the platform topic links to its own docs page (Task 13, Morgan 2026-12-11): html-it's
# builder renders each quiet-row name as its own link from a module-level NAME_DOCS, which Tellr fills from its registry.
platform_docs = _patch_module("platform_docs")
# Builds Medium, On and Off (Task 17a, Morgan 2026-12-14): html-it's build() is wrapped so a topic the story's
# deck.builds does not pick lands whole, a picked topic merges to two builds, and <body> says the level.
builds_level = _patch_module("builds_level")
# General-purpose decks (plan Task 6a): the builder's docstring says a demo or POV story builds ten topics and a
# general story builds one topic per entry.
general_docstring = _patch_module("general_docstring")
# General-purpose decks (plan Task 6b): the builder's build() builds a general story (mode "general", or a topics list
# and no preset story) one topic per entry, by kind, and hands every preset story to html-it's own build unchanged.
topic_kinds = _patch_module("topic_kinds")

PATCHES = [
    pytest.param(host_toolbar, DECK, id="host_toolbar"),
    pytest.param(present_via_host, DECK, id="present_via_host"),
    pytest.param(presenter_link, PRESENTER, id="presenter_link"),
    pytest.param(presenter_line_edit, PRESENTER, id="presenter_line_edit"),
    pytest.param(single_file_presenter, DECK, id="single_file_presenter"),
    pytest.param(single_file_present_open, DECK, id="single_file_present_open"),
    pytest.param(host_nav, DECK, id="host_nav"),
    pytest.param(builds_toggle, DECK, id="builds_toggle"),
    pytest.param(presenter_builds, PRESENTER, id="presenter_builds"),
    pytest.param(text_edit, DECK, id="text_edit"),
    pytest.param(box_layout, DECK, id="box_layout"),
    pytest.param(edit_state, DECK, id="edit_state"),
    pytest.param(reading_doc_print, READING_DOC, id="reading_doc_print"),
    pytest.param(platform_docs, BUILDER, id="platform_docs"),
    pytest.param(builds_level, BUILDER, id="builds_level"),
    pytest.param(general_docstring, BUILDER, id="general_docstring"),
    pytest.param(topic_kinds, BUILDER, id="topic_kinds"),
]
# The order sync_html_it_kit.sh runs them in: present_via_host anchors inside host_toolbar's block.
ORDER = (host_toolbar, present_via_host, presenter_link, presenter_line_edit, single_file_presenter,
         single_file_present_open, host_nav, builds_toggle, presenter_builds, text_edit, box_layout, edit_state,
         reading_doc_print, platform_docs, builds_level, general_docstring, topic_kinds)


def _upstream(rel: str) -> str:
    """html-it 0.5.3's own text for a vendored file: every patch on it swapped back, last first."""
    text = (KIT / rel).read_text(encoding="utf-8")
    for mod in reversed(ORDER):
        if isinstance(mod, _NotWritten):  # not written, so not applied: the tests that need it fail by name
            continue
        if mod.TARGET == rel:
            assert text.count(mod.NEW) == 1, f"{mod.__name__} is not applied to the vendored {rel}"
            text = text.replace(mod.NEW, mod.OLD)
    return text


@pytest.fixture
def kit_copy(tmp_path):
    """A kit folder holding html-it 0.5.3's own deck, presenter, reading doc and deck builder."""
    for rel in (DECK, PRESENTER, READING_DOC, BUILDER):
        dest = tmp_path / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(_upstream(rel), encoding="utf-8")
    return tmp_path


def test_upstream_text_differs_from_the_vendored_text_only_by_the_patches():
    for rel in (DECK, PRESENTER, READING_DOC, BUILDER):
        upstream = _upstream(rel)
        vendored = (KIT / rel).read_text(encoding="utf-8")
        assert upstream != vendored
        for mod in ORDER:
            if mod.TARGET == rel:
                assert mod.MARKER in vendored and mod.MARKER not in upstream


def test_applying_every_patch_in_order_rebuilds_the_vendored_files(kit_copy):
    for mod in ORDER:
        assert all(status == "patched" for _, status in mod.patch(kit_copy))
    for rel in (DECK, PRESENTER, READING_DOC, BUILDER):
        assert (kit_copy / rel).read_bytes() == (KIT / rel).read_bytes()


@pytest.mark.parametrize("mod, rel", PATCHES)
def test_each_patch_is_idempotent(mod, rel, kit_copy):
    for earlier in ORDER[: ORDER.index(mod)]:
        earlier.patch(kit_copy)
    assert mod.patch(kit_copy) == [(str(kit_copy / rel), "patched")]
    once = (kit_copy / rel).read_bytes()
    assert mod.patch(kit_copy) == [(str(kit_copy / rel), "already")]
    assert (kit_copy / rel).read_bytes() == once


@pytest.mark.parametrize("mod, rel", PATCHES)
def test_a_missing_anchor_fails_and_changes_nothing(mod, rel, kit_copy):
    for earlier in ORDER[: ORDER.index(mod)]:
        earlier.patch(kit_copy)
    path = kit_copy / rel
    broken = path.read_text(encoding="utf-8").replace(mod.OLD, mod.OLD.replace("(", "( ", 1))
    path.write_text(broken, encoding="utf-8")
    with pytest.raises(ValueError, match=mod.__name__.rsplit(".", 1)[-1]):
        mod.patch(kit_copy)
    assert path.read_text(encoding="utf-8") == broken


@pytest.mark.parametrize("mod, rel", PATCHES)
def test_a_doubled_anchor_fails_and_changes_nothing(mod, rel, kit_copy):
    for earlier in ORDER[: ORDER.index(mod)]:
        earlier.patch(kit_copy)
    path = kit_copy / rel
    doubled = path.read_text(encoding="utf-8") + mod.OLD
    path.write_text(doubled, encoding="utf-8")
    with pytest.raises(ValueError):
        mod.patch(kit_copy)
    assert path.read_text(encoding="utf-8") == doubled


def _deck_patches():
    return [mod for mod in ORDER if mod.TARGET == DECK]


def test_the_two_deck_patches_touch_separate_passages(kit_copy):
    """Every deck patch anchors on html-it's own text, once, and their passages never overlap, so any one can be
    removed alone and any order gives the same file. (Named for the first two; it now covers every deck patch.)"""
    deck_patches = _deck_patches()
    assert {host_toolbar, present_via_host, single_file_presenter, single_file_present_open, host_nav,
            builds_toggle, text_edit, box_layout, edit_state} <= set(deck_patches)
    assert len(deck_patches) >= 9
    upstream = (kit_copy / DECK).read_text(encoding="utf-8")
    vendored = (KIT / DECK).read_text(encoding="utf-8")
    spans = {}
    for mod in deck_patches:
        name = mod.__name__.rsplit(".", 1)[-1]
        assert upstream.count(mod.OLD) == 1, f"{name} must anchor on html-it's own text, once"
        assert vendored.count(mod.NEW) == 1, name
        at = vendored.index(mod.NEW)
        spans[name] = (at, at + len(mod.NEW))
    for a, (a0, a1) in spans.items():
        for b, (b0, b1) in spans.items():
            if a < b:
                assert a1 <= b0 or b1 <= a0, f"{a} and {b} change overlapping passages"
    for a in deck_patches:
        for b in deck_patches:
            if a is not b:
                assert a.NEW not in b.OLD and a.MARKER not in b.OLD, "a patch anchors on another patch's text"
    # The original pair in the reverse order, and then every deck patch in the reverse order.
    assert present_via_host.patch(kit_copy) == [(str(kit_copy / DECK), "patched")]
    assert host_toolbar.patch(kit_copy) == [(str(kit_copy / DECK), "patched")]
    for mod in reversed(deck_patches):
        if mod not in (host_toolbar, present_via_host):
            assert mod.patch(kit_copy) == [(str(kit_copy / DECK), "patched")], mod.__name__
    assert (kit_copy / DECK).read_bytes() == (KIT / DECK).read_bytes()


def test_the_scripts_run_from_the_command_line_and_report(kit_copy):
    for mod in ORDER:
        script = REPO / "scripts" / "html_it_kit_patches" / (mod.__name__.rsplit(".", 1)[-1] + ".py")
        out = subprocess.run(["python3", "-I", str(script), str(kit_copy)], capture_output=True, text=True)
        assert out.returncode == 0, out.stderr
        assert "1 patched" in out.stdout
        again = subprocess.run(["python3", "-I", str(script), str(kit_copy)], capture_output=True, text=True)
        assert again.returncode == 0 and "0 patched, 1 already" in again.stdout


def test_a_script_exits_non_zero_on_a_missing_anchor(tmp_path):
    (tmp_path / DECK).parent.mkdir(parents=True)
    (tmp_path / DECK).write_text("<html><body>not html-it</body></html>", encoding="utf-8")
    script = REPO / "scripts" / "html_it_kit_patches" / "host_toolbar.py"
    out = subprocess.run(["python3", "-I", str(script), str(tmp_path)], capture_output=True, text=True)
    assert out.returncode == 1 and "host_toolbar" in out.stderr


# --- what each patch says ------------------------------------------------------------


def test_host_toolbar_acts_only_on_the_parent_on_its_own_origin_and_known_commands():
    new = host_toolbar.NEW
    deck = (KIT / DECK).read_text(encoding="utf-8")
    # html-it's own parent check is the line right before the patched passage, in the same listener
    guard = "      if(ev.source !== window.parent || !d || d.type !== 'htmlit:host-cmd') return;\n"
    assert guard + new in deck
    assert "ev.origin === location.origin" in new
    assert "typeof d.cmd === 'string'" in new
    assert "Object.prototype.hasOwnProperty.call(HOST_PRESS, d.cmd)" in new
    for cmd in ("theme", "notes", "present", "fit", "pdf", "slides"):
        assert f"{cmd}:" in new
    assert "edit:" not in new, "Tellr handles no htmlit:edit-request, so the host cannot press Edit"
    # html-it's state and builds lines are kept as they are
    assert "if(d.cmd === 'state'){ asked = true; tellHost(); }" in new
    assert "typeof d.value === 'boolean' && btnBuilds) setBuilds(d.value);" in new


def test_single_file_presenter_writes_the_placeholder_once_and_swaps_only_its_own_link():
    new = single_file_presenter.NEW
    deck = (KIT / DECK).read_text(encoding="utf-8")
    assert "document.documentElement.classList.add('js');\n" in single_file_presenter.OLD
    assert new.endswith(single_file_presenter.OLD), "the swap goes before html-it's first head line"
    # PLAN-CORRECTIONS 2: the placeholder literal appears exactly once across both patches, comments included
    assert new.count("__TELLR_PRESENTER_B64__") == 1
    assert "var TELLR_PRESENTER_B64 = '__TELLR_PRESENTER_B64__';" in new
    assert "__PRESENTER_B64__" not in new, "the upstream placeholder text is not copied"
    for guard in ("#presenter&htmlit=", "embed", "DOMParser", "atob(", "TextDecoder"):
        assert guard in new, guard
    # the swap sits in the head, before the deck boots
    assert deck.index(new) < deck.index("</head>")


def test_single_file_present_open_opens_this_file_only_with_no_presenter_file_and_a_base64_presenter():
    new = single_file_present_open.NEW
    assert "presenterWin = window.open(linkUrl,'htmlit-presenter','width='+pw+',height='+ph);" in \
        single_file_present_open.OLD
    assert "__TELLR_PRESENTER_B64__" not in new and "__PRESENTER_B64__" not in new
    assert "!deck.getAttribute('data-notes-url')" in new
    assert "TELLR_PRESENTER_B64" in new
    # only a base64 presenter (never the placeholder, whose underscores fail the test) turns Present to this file
    assert "/^[A-Za-z0-9+\\/=]+$/.test(TELLR_PRESENTER_B64)" in new
    assert "location.href.split('#')[0] + '#presenter&htmlit=' + encodeURIComponent(LINK_TOKEN)" in new
    assert "linkUrl" in new, "with a presenter file, Present still opens linkUrl"
    # the host block's presenter link (Tellr's own Present, present_via_host) is not touched
    assert "function presenterLink" not in new and "function presenterLink" not in single_file_present_open.OLD


GO_BUILD = "  function goBuild(index){\n"


def test_host_nav_inserts_one_self_contained_block_before_html_it_s_go_build():
    """host_nav.py anchors on html-it's own goBuild line and puts its block just before it, in the engine's scope
    (where moveTopic and goTopic are). Its behaviour is in test_htmlit_host_nav_browser.py."""
    assert host_nav.TARGET == DECK
    assert GO_BUILD in host_nav.OLD
    assert "(" in host_nav.OLD, "test_a_missing_anchor_fails_and_changes_nothing breaks the anchor at its first ("
    new = host_nav.NEW
    assert new.endswith(host_nav.OLD), "the block goes before goBuild, which stays as html-it wrote it"
    assert new.count(host_nav.MARKER) == 1
    upstream = _upstream(DECK)
    assert upstream.count(host_nav.OLD) == 1
    # the anchor sits after html-it's moveTopic and goTopic, so the block can call both
    assert upstream.index("  function moveTopic(delta){\n") < upstream.index(host_nav.OLD)
    assert upstream.index("  function goTopic(index){\n") < upstream.index(host_nav.OLD)
    # what the block hears and posts (its behaviour is proved in the browser; these keep the source honest)
    assert "htmlit:wheel" in new
    assert re.search(r"addEventListener\(\s*'wheel'", new), "a wheel listener"
    assert re.search(r"ev\.source\s*[!=]==\s*window\.parent", new), "commands only from the parent"
    assert re.search(r"ev\.origin\s*[!=]==\s*location\.origin", new), "commands only from the deck's own origin"


def test_the_patched_kit_builds_a_deck_carrying_host_nav_once(example_story):
    htmlit_deck.clear_build_cache()
    try:
        deck = htmlit_deck.render(example_story, "deck.html")
    finally:
        htmlit_deck.clear_build_cache()
    assert deck.count(host_nav.MARKER) == 1
    assert deck.index(host_nav.MARKER) < deck.index(GO_BUILD)


def _presenter_patches():
    return [mod for mod in ORDER if mod.TARGET == PRESENTER]


def test_the_presenter_patches_touch_separate_passages(kit_copy):
    """Every presenter patch anchors on html-it's own text, once, and their passages never overlap, so any one can be
    removed alone and any order gives the same file (Task 2b adds presenter_builds to presenter_link and
    presenter_line_edit)."""
    presenter_patches = _presenter_patches()
    assert presenter_patches == [presenter_link, presenter_line_edit, presenter_builds]
    upstream = (kit_copy / PRESENTER).read_text(encoding="utf-8")
    vendored = (KIT / PRESENTER).read_text(encoding="utf-8")
    spans = {}
    for mod in presenter_patches:
        name = mod.__name__.rsplit(".", 1)[-1]
        assert upstream.count(mod.OLD) == 1, f"{name} must anchor on html-it's own text, once"
        assert vendored.count(mod.NEW) == 1, name
        at = vendored.index(mod.NEW)
        spans[name] = (at, at + len(mod.NEW))
    for a, (a0, a1) in spans.items():
        for b, (b0, b1) in spans.items():
            if a < b:
                assert a1 <= b0 or b1 <= a0, f"{a} and {b} change overlapping passages"
    for a in presenter_patches:
        for b in presenter_patches:
            if a is not b:
                assert a.NEW not in b.OLD and a.MARKER not in b.OLD, "a patch anchors on another patch's text"
    for mod in reversed(presenter_patches):
        assert mod.patch(kit_copy) == [(str(kit_copy / PRESENTER), "patched")], mod.__name__
    assert (kit_copy / PRESENTER).read_bytes() == (KIT / PRESENTER).read_bytes()


# --- builds_toggle.py (Task 2b): the deck's half of the Builds toggle ----------------------------------------------

FOLLOW_PRESENTER = "  function followPresenter(){\n"
HOST_BLOCK = "  (function(){\n    var root = document.documentElement, framed = window.parent !== window"


def test_builds_toggle_inserts_one_block_in_the_engine_s_scope_before_the_host_block():
    """builds_toggle.py is one marked block on html-it's own text, in the engine's scope: after the presenter channel's
    LINK_TOKEN, originOk and presenterPayload, after setBuilds, and before the host IIFE (so it is not inside it).
    The supervisor's anchor is html-it's followPresenter line. Its behaviour is in test_htmlit_builds_toggle_browser.py."""
    assert builds_toggle.TARGET == DECK
    assert builds_toggle.MARKER == "/* tellr:builds_toggle */"
    assert "(" in builds_toggle.OLD, "test_a_missing_anchor_fails_and_changes_nothing breaks the anchor at its first ("
    new = builds_toggle.NEW
    assert new.count(builds_toggle.MARKER) == 1
    assert new.endswith(builds_toggle.OLD) or new.startswith(builds_toggle.OLD), "the anchor stays as html-it wrote it"
    upstream = _upstream(DECK)
    assert upstream.count(builds_toggle.OLD) == 1
    at = upstream.index(builds_toggle.OLD)
    for earlier in ("  function setBuilds(on){\n", "  function presenterPayload(){\n", "  function originOk(ev){",
                    "  var LINK_TOKEN = "):
        assert upstream.index(earlier) < at, f"the block must sit after html-it's {earlier.strip()!r}"
    assert upstream.count(HOST_BLOCK) == 1
    assert at < upstream.index(HOST_BLOCK), "the block sits before the host IIFE, in the engine's own scope"
    if builds_toggle.OLD == FOLLOW_PRESENTER:
        assert upstream.index(FOLLOW_PRESENTER) < upstream.index(HOST_BLOCK)


def test_builds_toggle_hears_only_the_linked_presenter_s_builds_command_and_reports_only_after_state():
    """The source keeps its guards (the browser file proves the behaviour; these keep the source honest)."""
    new = builds_toggle.NEW
    # has = the kit's own rule for hiding its Builds button
    assert "btnBuilds" in new and "maxBuild.some(function(m){ return m >= 0; })" in new
    # the presenter command: html-it's own origin check and link token, never from a preview, typed value only
    assert "originOk(ev)" in new
    assert re.search(r"d\.token\s*[!=]==\s*LINK_TOKEN", new), "the presenter's link token"
    assert "'htmlit:cmd'" in new and "'builds'" in new
    assert "classList.contains('embed')" in new, "a ?embed=1 preview takes no builds command"
    assert re.search(r"typeof d\.value\s*[!=]==\s*'boolean'", new)
    assert "setBuilds(d.value)" in new
    # every presenter sync carries the builds state and whether the deck has builds
    assert "presenterPayload" in new
    assert re.search(r"builds\s*:\s*!BUILDS_OFF", new)
    assert re.search(r"hasBuilds\s*:", new)
    # the host report: on the parent's state ask, from the parent on the deck's own origin, framed on http(s)
    assert "'htmlit:host-builds'" in new
    assert re.search(r"version\s*:\s*1", new)
    assert re.search(r"ev\.source\s*[!=]==\s*window\.parent", new), "the state ask only from the parent"
    assert re.search(r"ev\.origin\s*[!=]==\s*location\.origin", new), "the state ask only from the deck's own origin"
    assert "'htmlit:host-cmd'" in new and "'state'" in new
    assert "/^https?:$/" in new, "reports only when framed on http(s)"
    assert re.search(r"window\.parent\.postMessage\(\{[^}]*'htmlit:host-builds'[^}]*\},\s*location\.origin\)", new), \
        "the report goes to window.parent with target location.origin, with no other field than its own"
    assert "postMessage(" in new and new.count("postMessage(") == 1, "the block posts one message: the host report"


def test_the_patched_kit_builds_a_deck_carrying_builds_toggle_once(example_story):
    htmlit_deck.clear_build_cache()
    try:
        deck = htmlit_deck.render(example_story, "deck.html")
    finally:
        htmlit_deck.clear_build_cache()
    assert deck.count(builds_toggle.MARKER) == 1
    assert deck.count(builds_toggle.NEW) == 1
    # html-it's own host IIFE is the one holding host_toolbar's block. host_nav.py's block opens with the same two
    # lines and sits earlier (before goBuild), so the first HOST_BLOCK in the patched deck is host_nav's, not html-it's.
    host_iife = deck.rindex(HOST_BLOCK, 0, deck.index(host_toolbar.MARKER))
    assert deck.index(host_nav.MARKER) < deck.index(HOST_BLOCK) < host_iife
    assert deck.index(builds_toggle.MARKER) < host_iife


# --- presenter_builds.py (Task 2b): the presenter's Builds on/off button ---------------------------------------------

NOTES_BTN_LISTENER = "  document.getElementById('notesBtn').addEventListener('click', toggleNotes);\n"


def test_presenter_builds_inserts_its_block_after_html_it_s_notes_button_listener():
    assert presenter_builds.TARGET == PRESENTER
    assert presenter_builds.MARKER == "/* tellr:presenter_builds */"
    assert presenter_builds.OLD == NOTES_BTN_LISTENER
    new = presenter_builds.NEW
    assert new.startswith(presenter_builds.OLD), "the block goes after html-it's notesBtn listener, which stays"
    assert new.count(presenter_builds.MARKER) == 1
    assert _upstream(PRESENTER).count(NOTES_BTN_LISTENER) == 1


def test_presenter_builds_follows_the_deck_s_sync_and_sends_the_linked_builds_command():
    new = presenter_builds.NEW
    assert "buildsBtn" in new and "notesBtn" in new, "the button goes right after #notesBtn"
    assert "hasBuilds === true" in new, "shown only on a sync that says the deck has builds"
    assert "Builds on" in new and "Builds off" in new
    assert "aria-pressed" in new
    # it wraps html-it's render, so it updates only from a sync html-it accepted (source and token checked there)
    assert re.search(r"\brender\s*=\s*function", new), "render is wrapped"
    # the click: html-it's own command shape, token and target, to the opener, with cmd()'s guard
    assert "'htmlit:cmd'" in new
    assert re.search(r"cmd\s*:\s*'builds'", new)
    assert re.search(r"token\s*:\s*LINK_TOKEN", new)
    assert "TARGET" in new
    assert "opener && !opener.closed" in new
    # no new key binding
    assert "keydown" not in new and "keyup" not in new and "handleKey" not in new


def test_the_patched_kit_builds_a_presenter_carrying_presenter_builds_once(example_story):
    htmlit_deck.clear_build_cache()
    try:
        presenter = htmlit_deck.render(example_story, htmlit_deck.PRESENTER_NAME)
    finally:
        htmlit_deck.clear_build_cache()
    assert presenter.count(presenter_builds.MARKER) == 1
    assert presenter.count(presenter_builds.NEW) == 1


# --- text_edit.py (Task 8): typing on html-it slides -------------------------------------------------------------------

BOOT_LINES = "  fitScale();\n  readHash();\n  render();\n"
HTMLIT_DECK_LINE = "  window.HTMLIT_DECK={"


def _calls(source: str, name: str) -> list:
    """Each ``name(...)`` call in *source*: the text before it on its line and its argument text (parentheses matched)."""
    out = []
    at = source.find(name + "(")
    while at >= 0:
        depth, i = 0, at + len(name)
        while i < len(source):
            depth += {"(": 1, ")": -1}.get(source[i], 0)
            if depth == 0:
                break
            i += 1
        line_start = source.rfind("\n", 0, at) + 1
        out.append((source[line_start:at], source[at + len(name) + 1:i]))
        at = source.find(name + "(", i)
    return out


def test_text_edit_inserts_one_block_just_before_html_it_s_boot_lines():
    """text_edit.py is one marked block on html-it's own boot lines, in the engine's scope: after
    ``window.HTMLIT_DECK=`` and html-it's host IIFE (which has applied tellr-lines, Correction 21), before the first
    ``render()``, so it can take each element's path on the section as built. Its behaviour is in
    test_htmlit_text_edit_browser.py."""
    assert text_edit.TARGET == DECK
    assert text_edit.MARKER == "/* tellr:text_edit */"
    assert text_edit.OLD == BOOT_LINES
    assert "(" in text_edit.OLD, "test_a_missing_anchor_fails_and_changes_nothing breaks the anchor at its first ("
    new = text_edit.NEW
    assert new.startswith("  " + text_edit.MARKER), "NEW is the marker, the block, then html-it's boot lines"
    assert new.endswith(text_edit.OLD), "html-it's boot lines stay as html-it wrote them, after the block"
    assert new.count(text_edit.MARKER) == 1
    assert "__TELLR_PRESENTER_B64__" not in new, "PLAN-CORRECTIONS 2: the placeholder literal appears once, elsewhere"
    upstream = _upstream(DECK)
    assert upstream.count(BOOT_LINES) == 1
    at = upstream.index(BOOT_LINES)
    assert upstream.index(HTMLIT_DECK_LINE) < at
    assert upstream.count(HOST_BLOCK) == 1 and upstream.index(HOST_BLOCK) < at, "after html-it's host IIFE"


def test_text_edit_hears_the_parent_s_host_commands_and_posts_only_to_the_parent():
    """The source keeps its guards and its fixed names (the browser file proves the behaviour; these keep the source
    honest)."""
    new = text_edit.NEW
    # commands: from the parent, on the deck's own origin, html-it's host command type, the three names it knows
    assert re.search(r"ev\.source\s*[!=]==\s*window\.parent", new), "commands only from the parent"
    assert re.search(r"ev\.origin\s*[!=]==\s*location\.origin", new), "commands only from the deck's own origin"
    assert "'htmlit:host-cmd'" in new
    for name in ("'state'", "'text-edit'", "'text'"):
        assert name in new, name
    # only framed on http(s), never in an ?embed=1 preview
    assert "/^https?:$/" in new or ("'http:'" in new and "'https:'" in new)
    assert "classList.contains('embed')" in new
    # what it posts, and where: every post goes to window.parent with target location.origin
    assert "'htmlit:text-edit'" in new and "'htmlit:typing'" in new
    posts = _calls(new, "postMessage")
    assert posts, "the block posts its typing and edit reports"
    for before, args in posts:
        assert before.rstrip().endswith("window.parent."), f"a post not to window.parent: {before + args!r}"
        assert args.rstrip().endswith("location.origin"), f"a post not to the deck's own origin: {args!r}"
    # the stored text, the one whitespace rule, the cut, and builds off
    assert re.search(r"""[#'"]tellr-text['"]""", new), "reads the tellr-text block"
    assert "JSON.parse" in new
    assert re.search(r"replace\(/\\s\+/g,\s*' '\)\.trim\(\)", new), "collapse(s) = s.replace(/\\s+/g, ' ').trim()"
    assert "2000" in new
    assert "builds-off" in new, "editing turns on only with builds off"
    # editing: the class, the marks, plain-text editing, the caret at the click, keys kept from the deck
    assert "tellr-text-on" in new and "data-tellr-text" in new
    assert "plaintext-only" in new
    assert "caretPositionFromPoint" in new or "caretRangeFromPoint" in new
    assert "stopImmediatePropagation" in new
    for kind in ("'keydown'", "'keypress'", "'keyup'"):
        assert kind in new, kind
    # the hover look is an outline, never a border, so the layout never moves
    assert "outline" in new
    assert not re.search(r"\bborder(-[a-z]+)?\s*:", new), "no border in the patch's style"


def test_the_patched_kit_builds_a_deck_carrying_text_edit_once_before_its_boot_lines(example_story):
    htmlit_deck.clear_build_cache()
    try:
        deck = htmlit_deck.render(example_story, "deck.html")
    finally:
        htmlit_deck.clear_build_cache()
    assert deck.count(text_edit.MARKER) == 1
    assert deck.count(text_edit.NEW) == 1
    at = deck.index(text_edit.NEW)
    assert at + len(text_edit.NEW) - len(BOOT_LINES) == deck.index(BOOT_LINES), "right before html-it's boot lines"
    host_iife = deck.rindex(HOST_BLOCK, 0, deck.index(host_toolbar.MARKER))
    assert host_iife < deck.index(host_toolbar.MARKER) < at, "after html-it's host IIFE, which applies tellr-lines"
    assert deck.index(HTMLIT_DECK_LINE) < at
    for earlier in (host_nav, builds_toggle):
        assert deck.index(earlier.MARKER) < at, earlier.__name__


def test_every_inline_script_of_a_deck_with_typed_text_parses(example_story, tmp_path):
    """A deck with a person's typed text carries the tellr-text JSON block; its scripts (the patch's included) still
    parse, and the block is data, not code."""
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed here")
    assert text_edit.MARKER  # the patch is in the build being parsed
    htmlit_deck.clear_build_cache()
    try:
        first = htmlit_deck.topics(example_story)[0].id
        story = htmlit_deck.with_text(example_story, f"{first}/0.0", "MK-OLD", "MK-TEXT </script> & 'q'")
        page = htmlit_deck.render(story, "deck.html")
    finally:
        htmlit_deck.clear_build_cache()
    assert 'id="tellr-text"' in page and page.count(text_edit.MARKER) == 1
    scripts = [s for s in _inline_scripts(page) if s.strip()]
    for i, body in enumerate(scripts):
        f = tmp_path / f"script{i}.js"
        f.write_text(body, encoding="utf-8")
        out = subprocess.run([node, "--check", str(f)], capture_output=True, text=True)
        assert out.returncode == 0, f"script {i}: {out.stderr}"


# --- box_layout.py (Task 9): moving and resizing boxes on html-it slides ------------------------------------------------

HTMLIT_DECK_ANCHOR = "  window.HTMLIT_DECK={getState:function(){return clone(publicState());},"
TRANSLATE_RULE = "^(0|-?[1-9][0-9]{0,3})px (0|-?[1-9][0-9]{0,3})px$"
SIZE_RULE = "^([1-9][0-9]{0,3})px$"


def test_box_layout_inserts_one_block_just_before_html_it_s_window_htmlit_deck_line():
    """box_layout.py is one marked block before html-it's own ``window.HTMLIT_DECK=`` line (the brief's anchor, one
    occurrence): after html-it's host IIFE, before text_edit.py's block and the first ``render()`` (Correction 21), so
    it takes each element's path on the sections as built. Its behaviour is in test_htmlit_box_layout_browser.py."""
    assert box_layout.TARGET == DECK
    assert box_layout.MARKER == "/* tellr:box_layout */"
    assert box_layout.OLD == HTMLIT_DECK_ANCHOR
    assert "(" in box_layout.OLD, "test_a_missing_anchor_fails_and_changes_nothing breaks the anchor at its first ("
    new = box_layout.NEW
    assert new.startswith("  " + box_layout.MARKER), "NEW is the marker, the block, then html-it's own line"
    assert new.endswith("\n" + box_layout.OLD), "the block ends in a newline and html-it's line stays as it wrote it"
    assert new.count(box_layout.MARKER) == 1
    assert "__TELLR_PRESENTER_B64__" not in new, "PLAN-CORRECTIONS 2: the placeholder literal appears once, elsewhere"
    upstream = _upstream(DECK)
    assert upstream.count(HTMLIT_DECK_ANCHOR) == 1
    at = upstream.index(HTMLIT_DECK_ANCHOR)
    assert upstream.count(HOST_BLOCK) == 1 and upstream.index(HOST_BLOCK) < at, "after html-it's host IIFE"
    assert at < upstream.index(BOOT_LINES), "before html-it's boot lines and their first render()"
    assert at < upstream.index(text_edit.OLD)


def test_box_layout_hears_the_parent_s_host_commands_and_posts_only_layout_edits_to_the_parent():
    """The source keeps its guards and its fixed names (the browser file proves the behaviour; these keep the source
    honest)."""
    new = box_layout.NEW
    # commands: from the parent, on the deck's own origin, html-it's host command type, the names it knows (Task 16b
    # adds hand, added and deleted)
    assert re.search(r"ev\.source\s*[!=]==\s*window\.parent", new), "commands only from the parent"
    assert re.search(r"ev\.origin\s*[!=]==\s*location\.origin", new), "commands only from the deck's own origin"
    assert "'htmlit:host-cmd'" in new
    for name in ("'state'", "'layout-edit'", "'layout'", "'hand'", "'added'", "'deleted'"):
        assert name in new, name
    heard = set(re.findall(r"d\.cmd\s*===\s*'([a-z-]+)'", new))
    assert heard == {"state", "edit", "layout-edit", "layout", "hand", "added", "deleted"}, \
        f"the only commands it hears: {heard}"
    # only framed on http(s), never in an ?embed=1 preview
    assert "/^https?:$/" in new or ("'http:'" in new and "'https:'" in new)
    assert "classList.contains('embed')" in new
    # what it posts, and where: Task 9's htmlit:layout-edit, Task 16a's htmlit:layout-edits (a gesture that changes 2
    # to 20 elements) and htmlit:select-limit (the 20 cap), Task 16b's htmlit:selection (the bar's state) and
    # htmlit:hand-edit (a Duplicate or Delete), every post to window.parent with target location.origin
    assert "'htmlit:layout-edit'" in new
    posted_types = set(re.findall(r"type\s*:\s*'(htmlit:[a-z-]+)'", new))
    assert posted_types == {"htmlit:layout-edit", "htmlit:layout-edits", "htmlit:select-limit", "htmlit:selection",
                            "htmlit:hand-edit"}, f"the only message types it posts: {posted_types}"
    posts = _calls(new, "postMessage")
    assert posts, "the block posts its layout edits"
    for before, args in posts:
        assert before.rstrip().endswith("window.parent."), f"a post not to window.parent: {before + args!r}"
        assert args.rstrip().endswith("location.origin"), f"a post not to the deck's own origin: {args!r}"
    # the stored layout, the three properties set one by one, the shared value rules and the canvas
    assert re.search(r"""[#'"]tellr-layout['"]""", new), "reads the tellr-layout block"
    assert "JSON.parse" in new
    assert "setProperty" in new
    for prop in ("'translate'", "'width'", "'height'"):
        assert prop in new, prop
    assert TRANSLATE_RULE in new and SIZE_RULE in new, "the deck's value rules are the server's"
    for limit in ("1360", "765"):
        assert limit in new, limit
    assert "--fit" in new and "Math.hypot" in new
    # editing: only with builds off, trusted presses, the class, Escape and the swallowed click
    assert "builds-off" in new, "layout editing turns on only with builds off"
    assert "isTrusted" in new
    assert "tellr-layout-on" in new
    assert "'Escape'" in new
    assert "stopImmediatePropagation" in new
    assert "data-tellr-text" in new, "a click on typed text still goes to text editing"
    # the hover look is an outline, never a border, so the layout never moves
    assert "outline" in new
    assert not re.search(r"\bborder(-[a-z]+)?\s*:", new), "no border in the patch's style"
    assert "__TELLR_PRESENTER_B64__" not in new


def test_the_patched_kit_builds_a_deck_carrying_box_layout_once_before_text_edit(example_story):
    htmlit_deck.clear_build_cache()
    try:
        deck = htmlit_deck.render(example_story, "deck.html")
    finally:
        htmlit_deck.clear_build_cache()
    assert deck.count(box_layout.MARKER) == 1
    assert deck.count(box_layout.NEW) == 1
    at = deck.index(box_layout.NEW)
    assert at + len(box_layout.NEW) - len(HTMLIT_DECK_ANCHOR) == deck.index(HTMLIT_DECK_ANCHOR), \
        "right before html-it's window.HTMLIT_DECK line"
    assert at + len(box_layout.NEW) <= deck.index(text_edit.NEW), "box_layout's block runs before text_edit's"
    host_iife = deck.rindex(HOST_BLOCK, 0, deck.index(host_toolbar.MARKER))
    assert host_iife < deck.index(host_toolbar.MARKER) < at, "after html-it's host IIFE, which applies tellr-lines"
    assert at < deck.index(BOOT_LINES)
    for earlier in (host_nav, builds_toggle):
        assert deck.index(earlier.MARKER) < at, earlier.__name__


def test_every_inline_script_of_a_deck_with_a_layout_parses(example_story, tmp_path):
    """A deck with a person's layout carries the tellr-layout JSON block; its scripts (the patch's included) still
    parse, and the block is data, not code."""
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed here")
    assert box_layout.MARKER  # the patch is in the build being parsed
    import copy

    htmlit_deck.clear_build_cache()
    try:
        first = htmlit_deck.topics(example_story)[0].id
        story = copy.deepcopy(example_story)
        story.setdefault("deck", {})["layout"] = {f"{first}/0": {"translate": "12px -3px", "height": "100px"}}
        page = htmlit_deck.render(story, "deck.html")
    finally:
        htmlit_deck.clear_build_cache()
    assert 'id="tellr-layout"' in page and page.count(box_layout.MARKER) == 1
    scripts = [s for s in _inline_scripts(page) if s.strip()]
    for i, body in enumerate(scripts):
        f = tmp_path / f"script{i}.js"
        f.write_text(body, encoding="utf-8")
        out = subprocess.run([node, "--check", str(f)], capture_output=True, text=True)
        assert out.returncode == 0, f"script {i}: {out.stderr}"


# --- box_layout.py (Task 16a): select anything, multi-select, move, resize, nudge, snap --------------------------------
# task-16a-constraints.md rules 1-14. The behaviour is pinned in test_htmlit_hand_layout_browser.py; these keep the
# source and its docs honest about the names the browser file, the frame and the server rely on.

# #406's INLINE set (frontend/src/services/inlineEdit.ts) plus the tags pointing.ts never points at.
NOT_SELECTABLE_TAGS = ("a abbr b bdi bdo br cite code data del dfn em font i ins kbd label mark q s samp small span "
                       "strong sub sup time u var wbr script style template noscript").split()
HANDLE_NAMES = ("nw", "n", "ne", "e", "se", "s", "sw", "w")


def _inline_tags_in_inline_ts() -> set:
    """#406's own INLINE set, read from its source, so this file follows it."""
    src = (REPO / "frontend/src/services/inlineEdit.ts").read_text(encoding="utf-8")
    m = re.search(r"export const INLINE\b[^=]*=\s*new Set\((.*?)\.split\(' '\)", src, re.S)
    assert m, "inlineEdit.ts defines INLINE as a Set of space-separated tag names"
    words = "".join(re.findall(r"'([^']*)'", m.group(1))).split()
    assert words, "INLINE names tags"
    return set(words)


def test_the_not_selectable_tags_are_406_s_inline_set_and_the_tags_it_never_points_at():
    assert _inline_tags_in_inline_ts() <= set(NOT_SELECTABLE_TAGS), "every #406 inline tag is left out here too"


def test_box_layout_names_every_tag_it_never_selects_and_takes_no_box_rule_from_computed_style():
    """Rule 1: what is selectable is the element's tag, place and id, never its computed look, so boot apply decides
    the same way in every context. Task 9's visible-background-or-border rule is gone."""
    new = box_layout.NEW
    for tag in NOT_SELECTABLE_TAGS:
        assert re.search(r"""['" ,|(/]""" + tag + r"""['" ,|)/]""", new), f"the patch names {tag!r} as not selectable"
    for gone in ("backgroundColor", "backgroundImage", "borderTopStyle", "function visible(", "function alpha("):
        assert gone not in new, f"computed style plays no part in being selectable: {gone!r}"
    assert "svg" in new, "the inside of an svg is never selected"
    for part in (".notes", ".toolbar", ".rail", ".dots", ".hint", ".captionbar", ".detail-panel", ".edit-panel"):
        assert part in new, part


def test_box_layout_names_the_16a_parts_messages_and_values():
    new = box_layout.NEW
    assert "data-tellr-selected" in new, "rule 2: the selection's attribute"
    assert "tellr-layout-handle" in new and "data-handle" in new, "rule 6: the handles"
    for name in HANDLE_NAMES:
        assert f"'{name}'" in new, f"rule 6: the {name} handle"
    assert "tellr-layout-guide" in new, "rule 8: the guides"
    assert "#ec4899" in new.lower(), "rule 8: the guides are #406's pink"
    assert "altKey" in new, "rule 8: Alt turns snapping off"
    for key in ("'ArrowLeft'", "'ArrowRight'", "'ArrowUp'", "'ArrowDown'"):
        assert key in new, f"rule 7: {key} nudges"
    assert "shiftKey" in new and "metaKey" in new and "ctrlKey" in new, "rules 3 and 7: the modifiers"
    assert "'contextmenu'" in new, "rule 3: a Ctrl-held context menu is suppressed with Edit on"
    assert "600" in new, "rule 7: one post 600 ms after a burst of nudges"
    assert re.search(r"\b20\b", new), "rule 4: the cap"
    assert "'htmlit:layout-edits'" in new and "'htmlit:select-limit'" in new
    assert "'Escape'" in new


def test_box_layout_s_docstring_and_readme_row_describe_16a_not_task_9_s_box_rule():
    doc = box_layout.__doc__ or ""
    readme = (REPO / "scripts/html_it_kit_patches/README.md").read_text(encoding="utf-8")
    [row] = [ln for ln in readme.splitlines() if ln.startswith("| `box_layout.py` |")]
    for text, where in ((doc, "the docstring"), (row, "the README row")):
        assert "visible background" not in text, f"{where} still says a box needs a visible background or border"
        for name in ("htmlit:layout-edits", "htmlit:select-limit", "data-tellr-selected"):
            assert name in text, f"{where} names {name}"


# --- box_layout.py (Task 16b): the selection bar's fill, border, front, back, duplicate and delete ---------------------
# task-16b-constraints.md rules 1 to 14. The behaviour is pinned in test_htmlit_selection_bar_browser.py; these keep the
# source and its docs honest about the names the browser file, the frame and the server rely on.

# The grown layout set (rule 1), in the server's order, and the derived properties that are never stored or posted.
HAND_PROPS = ("translate", "width", "height", "background-color", "border-color", "border-width", "border-style",
              "position", "left", "top", "z-index")


def test_box_layout_names_the_16b_parts_messages_and_values():
    new = box_layout.NEW
    for prop in HAND_PROPS:
        assert f"'{prop}'" in new, f"rule 1: the patch knows the {prop} property"
    for name in ("'htmlit:selection'", "'htmlit:hand-edit'", "'hand'", "'added'", "'deleted'"):
        assert name in new, f"rules 11 and 14: {name}"
    for op in ("'fill'", "'border'", "'front'", "'back'", "'duplicate'", "'delete'"):
        assert op in new, f"rule 11: the {op} op"
    for block in ("tellr-added", "tellr-deleted"):
        assert re.search(r"""[#'"]""" + block + r"""['"]""", new), f"rule 7: reads the {block} block"
    for attr in ("data-tellr-added", "data-tellr-deleted", "aria-hidden"):
        assert attr in new, f"rules 7 and 9: {attr}"
    assert "visibility" in new and "hidden" in new and "!important" in new, "rule 9: a deleted element renders nothing"
    assert "isolation" in new and "isolate" in new, "rule 12: a section holding a negative z-index is isolated"
    assert "box-sizing" in new and "border-box" in new, "rule 7: a copy root's fixed declarations"
    assert re.search(r"\b16\b", new), "rule 12: a copy sits 16 canvas px right and down"
    assert "1000" in new, "rule 1: z-index within -1000 to 1000"
    assert "1360" in new and "'transparent'" in new and "'none'" in new and "'solid'" in new
    assert "'relative'" in new and "'absolute'" in new
    assert "canvas" in new, "rule 12: a chart (a canvas) is never duplicated"
    for key in ("'Delete'", "'Backspace'"):
        assert key in new, f"rule 13: {key} deletes an armed selection"
    assert "cloneNode" in new, "rule 7: a copy is a deep clone of the element as built"


def test_box_layout_never_stores_or_posts_a_derived_property():
    """Rule 1: ``margin-right``, ``margin-bottom``, ``max-width``, ``flex`` and ``isolation`` are never stored, posted or
    read from the layout block as hand properties: the patch's property list is exactly the grown set."""
    new = box_layout.NEW
    m = re.search(r"var PROPS\s*=\s*\[([^\]]*)\]", new)
    assert m, "the patch keeps one list of the properties it stores and posts"
    assert tuple(re.findall(r"'([a-z-]+)'", m.group(1))) == HAND_PROPS


def test_box_layout_s_docstring_and_readme_row_describe_16b():
    doc = box_layout.__doc__ or ""
    readme = (REPO / "scripts/html_it_kit_patches/README.md").read_text(encoding="utf-8")
    [row] = [ln for ln in readme.splitlines() if ln.startswith("| `box_layout.py` |")]
    for text, where in ((doc, "the docstring"), (row, "the README row")):
        for name in ("htmlit:selection", "htmlit:hand-edit", "tellr-added", "tellr-deleted", "data-tellr-added",
                     "data-tellr-deleted"):
            assert name in text, f"{where} names {name}"
        assert "Nothing is ever added inside a section." not in text, \
            f"{where}: copies are added inside a section now (rule 10)"


# --- box_layout.py and text_edit.py (Task 16c): Add text box, Add box, and typing inside added elements --------------
# task-16c-constraints.md rules 5 to 11. The behaviour is pinned in test_htmlit_add_elements_browser.py; these keep the
# source honest about the names the browser file, the frame and the server rely on.

HAND_OPS_16B = ("fill", "border", "front", "back", "duplicate", "delete")


def test_box_layout_s_hand_command_gains_the_add_text_and_add_box_ops():
    """Rule 10: ``{cmd:'hand', op}`` gains ``add-text`` and ``add-box`` beside 16b's six ops, and the commands heard
    stay exactly 16b's (an op is a value of ``hand``, never a new ``cmd``)."""
    new = box_layout.NEW
    for op in HAND_OPS_16B + ("add-text", "add-box"):
        assert f"'{op}'" in new, f"rule 10: the {op} op"
    compared = set(re.findall(r"\bop\s*===\s*'([a-z-]+)'", new))
    assert compared <= set(HAND_OPS_16B) | {"add-text", "add-box"}, f"no other op is acted on: {compared}"
    heard = set(re.findall(r"d\.cmd\s*===\s*'([a-z-]+)'", new))
    assert heard == {"state", "edit", "layout-edit", "layout", "hand", "added", "deleted"}, \
        f"no new command: {heard}"


def test_box_layout_names_the_16c_kinds_sizes_and_look():
    """Rules 1, 5 and 6: the two kinds, #406's new sizes (400 x 64 and 320 x 200 canvas px) and placeholder, the
    ``icard`` class, #406's card and text class rules, and its fallback look (white fill, a 1 px line, ``#e5e7eb``)."""
    new = box_layout.NEW
    for kind in ("'text'", "'box'", "'copy'"):
        assert kind in new, f"rule 1: the {kind} kind"
    for size in ("400", "64", "320", "200"):
        assert re.search(r"\b" + size + r"\b", new), f"rule 6: #406's new-element size {size}"
    assert "'Text'" in new, "rule 6: a new text box holds the text node Text"
    assert "icard" in new, "rule 5: a box takes html-it's plain card class"
    assert "(?:[a-z0-9]+-)?card$" in new, "rule 5: #406's deckLook card class rule"
    assert "(?:[a-z0-9]+-)?(?:body|text)$" in new, "rule 5: #406's deckLook text class rule"
    assert "#e5e7eb" in new.lower() and "#ffffff" in new.lower(), "rule 5: #406's fallback line and fill"
    assert "'htmlit:hand-edit'" in new, "rule 11: an Add posts one htmlit:hand-edit"


def test_typing_inside_added_elements_uses_task_8_s_plain_text_editing_and_posts_no_text_edit_for_them():
    """Rule 9: typing in an added element is Task 8's (``plaintext-only``, the one collapse rule, the 2000 cut), marked
    with text_edit.py's ``data-tellr-text``, and its commit is a ``htmlit:hand-edit``. Only box_layout.py and
    text_edit.py post, each only to the parent on the deck's own origin (the post-rule checks above cover both)."""
    both = box_layout.NEW + text_edit.NEW
    assert "plaintext-only" in text_edit.NEW
    assert "data-tellr-added" in text_edit.NEW, "text_edit.py knows the added elements"
    assert "data-tellr-text" in box_layout.NEW
    assert "'htmlit:hand-edit'" in both
    assert re.search(r"replace\(/\\s\+/g,\s*' '\)\.trim\(\)", both), "collapse(s) = s.replace(/\\s+/g, ' ').trim()"
    for mod in (box_layout, text_edit):
        for before, args in _calls(mod.NEW, "postMessage"):
            assert before.rstrip().endswith("window.parent."), f"a post not to window.parent: {before + args!r}"
            assert args.rstrip().endswith("location.origin"), f"a post not to the deck's own origin: {args!r}"


def test_box_layout_s_docstring_describes_16c():
    doc = box_layout.__doc__ or ""
    for name in ("add-text", "add-box", "Add text box", "Add box", "icard"):
        assert name in doc, f"the docstring names {name}"


# --- box_layout.py and text_edit.py (Task 16d): undo and redo ----------------------------------------------------------
# task-16d-constraints.md rules 1 to 10 and 14. The behaviour is pinned in test_htmlit_undo_browser.py (and the saves in
# test_htmlit_undo_roundtrip.py); these keep the source and its docs honest: no new host command, no new message type,
# page events kept inside the deck, and the history only in the deck document. Where the history lives (one block or
# both, shared by page events) is the implementer's (rule 10), so the checks read the two blocks together.

COMMANDS_16C = {"box_layout": {"state", "edit", "layout-edit", "layout", "hand", "added", "deleted"},
                "text_edit": {"state", "edit", "text-edit", "text"}}
POSTED_16C = {"htmlit:layout-edit", "htmlit:layout-edits", "htmlit:select-limit", "htmlit:selection", "htmlit:hand-edit",
              "htmlit:text-edit", "htmlit:typing"}
# Task 16e (task-16e-constraints.md rules 9 and 10) adds text_edit.py's link command and its htmlit:link post; the
# 16d test below pins exactly these (Test edit: the sets grew by Task 16e, nothing else changed).
COMMANDS_16E = {"box_layout": COMMANDS_16C["box_layout"], "text_edit": COMMANDS_16C["text_edit"] | {"link"}}
POSTED_16E = POSTED_16C | {"htmlit:link"}


def test_undo_and_redo_add_no_host_command_and_no_message_type():
    """Rule 10: an undo or a redo posts one of the messages a gesture posts, and the frame sends nothing new: each
    block hears exactly the commands it heard in 16c, and the two together post no type beyond 16c's."""
    for mod, name in ((box_layout, "box_layout"), (text_edit, "text_edit")):
        heard = set(re.findall(r"d\.cmd\s*===\s*'([a-z-]+)'", mod.NEW))
        assert heard == COMMANDS_16E[name], f"{name} hears no new command beyond Task 16e's link: {heard}"
    posted = set(re.findall(r"type\s*:\s*'(htmlit:[a-z-]+)'", box_layout.NEW + text_edit.NEW))
    assert posted <= POSTED_16E, f"no new message type beyond Task 16e's htmlit:link: {posted - POSTED_16E}"
    compared = set(re.findall(r"\bop\s*===\s*'([a-z-]+)'", box_layout.NEW))
    assert compared <= set(HAND_OPS_16B) | {"add-text", "add-box"}, f"no new hand op (no Undo button): {compared}"


def test_the_patches_share_only_tellr_page_events_on_the_document_and_hear_every_one_they_raise():
    """Rule 10: if the two blocks share the history by page events (as 16c shares a typed commit), each event is a
    ``tellr:`` CustomEvent dispatched on ``document`` and heard there by one of the two blocks."""
    both = box_layout.NEW + text_edit.NEW
    raised = set(re.findall(r"new CustomEvent\(\s*'([^']+)'", both))
    heard = set(re.findall(r"document\.addEventListener\(\s*'([^']+)'", both))
    assert raised, "16c's tellr:added-typed and tellr:added-entry at least"
    for name in raised:
        assert name.startswith("tellr:"), f"a page event of Tellr's own: {name}"
        assert name in heard, f"{name} is heard on document by one of the blocks"
    for call in re.findall(r"(\w+(?:\.\w+)*)\.dispatchEvent\(", both):
        assert call == "document", f"page events go on document only: {call}.dispatchEvent"


def test_the_history_lives_only_in_the_deck_document():
    """Rule 3: the history starts empty whenever the document loads, so neither block keeps anything across a load."""
    both = box_layout.NEW + text_edit.NEW
    for store in ("localStorage", "sessionStorage", "indexedDB", "window.name", "document.cookie", "BroadcastChannel"):
        assert store not in both, f"nothing of the history outlives the document: {store}"


def test_the_docstrings_and_readme_rows_describe_16d_undo_and_redo():
    doc = (box_layout.__doc__ or "") + (text_edit.__doc__ or "")
    readme = (REPO / "scripts/html_it_kit_patches/README.md").read_text(encoding="utf-8")
    rows = " ".join(ln for ln in readme.splitlines()
                    if ln.startswith("| `box_layout.py` |") or ln.startswith("| `text_edit.py` |"))
    for text, where in ((doc, "the docstrings"), (rows, "the README rows")):
        low = text.lower()
        assert "undo" in low and "redo" in low, f"{where} describe undo and redo"
    assert "Ctrl+Y" in doc, "the docstrings name the keys, Ctrl+Y among them (rule 1)"
    assert re.search(r"per topic|each topic|one undo", doc, re.I), "the docstrings say the history is per topic (rule 3)"


# --- edit_state.py (Task 12b): Tellr's edit state in html-it's host-state report --------------------------------------

HOST_STATE_LINE = ("        builds:!BUILDS_OFF, frame:window.name, presenter:presenterLink()}, HOST_TARGET); }catch(e){}")
TELL_HOST = "    function tellHost(){\n"
EDIT_REPORT = re.compile(r"tellrEdit\s*:\s*document\.body\.classList\.contains\('tellr-edit-on'\)")
EDIT_CLASS = ("document.body.classList.toggle('tellr-edit-on', root.classList.contains('tellr-text-on')"
              " || root.classList.contains('tellr-layout-on'))")


def test_edit_state_replaces_html_it_s_host_state_line_with_one_that_also_reports_tellr_edit():
    """edit_state.py swaps html-it's own last line of the host-state literal (inside tellHost, once) for one that also
    carries ``tellrEdit`` from ``<body>``'s ``tellr-edit-on`` class. The field is never ``edit`` (html-it's own Edit
    button), and the patch posts nothing of its own: html-it's tellHost, which its body-class observer already calls,
    is the report. Its behaviour is in test_htmlit_edit_toggle_browser.py."""
    assert edit_state.TARGET == DECK
    assert edit_state.MARKER == "/* tellr:edit_state */"
    assert edit_state.OLD.rstrip("\n") == HOST_STATE_LINE
    assert "(" in edit_state.OLD, "test_a_missing_anchor_fails_and_changes_nothing breaks the anchor at its first ("
    new = edit_state.NEW
    assert new.count(edit_state.MARKER) == 1
    assert len(EDIT_REPORT.findall(new)) == 1, "one tellrEdit field, read from the body class"
    for kept in ("builds:!BUILDS_OFF", "frame:window.name", "presenter:presenterLink()", "HOST_TARGET); }catch(e){}"):
        assert kept in new, f"html-it's own {kept!r} stays in the report"
    assert not re.search(r"(?<![A-Za-z])edit\s*:", new), "the field is tellrEdit, never html-it's own edit"
    assert "postMessage" not in new and "addEventListener" not in new, "it adds a field, not a post or a listener"
    assert "__TELLR_PRESENTER_B64__" not in new
    upstream = _upstream(DECK)
    assert upstream.count(edit_state.OLD) == 1
    # the line is the end of html-it's host-state literal, in tellHost, which the body-class observer calls
    at = upstream.index(edit_state.OLD)
    assert upstream.count(TELL_HOST) == 1
    tell = upstream.index(TELL_HOST)
    assert tell < at < upstream.index("    }\n", tell), "the line is in tellHost's body"
    assert "type:'htmlit:host-state'" in upstream[tell:at]
    assert at < upstream.index("watch.observe(document.body, {attributes:true, attributeFilter:['class']});")


def test_the_patched_kit_builds_a_deck_carrying_edit_state_once_in_tell_host(example_story):
    htmlit_deck.clear_build_cache()
    try:
        deck = htmlit_deck.render(example_story, "deck.html")
    finally:
        htmlit_deck.clear_build_cache()
    assert deck.count(edit_state.MARKER) == 1
    assert deck.count(edit_state.NEW) == 1
    assert HOST_STATE_LINE not in deck, "html-it's own line is replaced, not kept beside the new one"
    tell = deck.index(TELL_HOST)
    assert tell < deck.index(edit_state.NEW) < deck.index("    }\n", tell)
    assert len(EDIT_REPORT.findall(deck)) == 1


def test_text_edit_and_box_layout_hear_the_one_edit_switch_and_set_the_body_s_edit_class():
    """Both editing patches hear the host's ``{cmd:'edit', value:boolean}`` beside their own ``text-edit`` and
    ``layout-edit`` (which stay), and each one's setOn keeps ``<body>``'s ``tellr-edit-on`` class true while either is
    on. The browser file proves the behaviour; these keep the source honest."""
    for mod, own in ((text_edit, "'text-edit'"), (box_layout, "'layout-edit'")):
        name = mod.__name__.rsplit(".", 1)[-1]
        new = mod.NEW
        assert own in new, f"{name} still hears its own {own}"
        assert re.search(r"d\.cmd\s*===\s*'edit'\s*&&\s*typeof\s+d\.value\s*===\s*'boolean'\s*\)\s*setOn\(\s*d\.value\s*\)",
                         new), f"{name} hears {{cmd:'edit', value:boolean}} and calls its own setOn"
        assert new.count(EDIT_CLASS) >= 1, f"{name} sets the body's tellr-edit-on class from both root classes"
        setter = new[new.index("    function setOn(value){"):]
        setter = setter[:setter.index("\n    }\n")]
        refused = setter.index("return;")
        assert EDIT_CLASS not in setter[:refused], f"{name}: a refused turn-on changes no class"
        assert setter.count(EDIT_CLASS) == 2, f"{name}: the class follows both the on and the off branch"
        # the edit command is heard in the same listener as the others: from the parent, on the deck's own origin
        listener = new[new.index("window.addEventListener('message'"):]
        listener = listener[:listener.index("});")]
        assert "'edit'" in listener
        assert re.search(r"ev\.source\s*[!=]==\s*window\.parent", listener)
        assert re.search(r"ev\.origin\s*[!=]==\s*location\.origin", listener)
        assert "'htmlit:host-cmd'" in listener


@pytest.mark.parametrize("which", ["deck.html", "deck_single_file.html", "presenter"])
def test_no_built_file_carries_the_editing_classes_in_its_markup(which, example_story):
    """Save as HTML and the exports never carry the editing patches in an active state (rule 8): no built file has
    ``tellr-edit-on``, ``tellr-text-on`` or ``tellr-layout-on`` in a class attribute; the patches set them only at run
    time, framed in Tellr, on the host's command."""
    htmlit_deck.clear_build_cache()
    try:
        page = htmlit_deck.render(example_story, htmlit_deck.PRESENTER_NAME if which == "presenter" else which)
    finally:
        htmlit_deck.clear_build_cache()
    for cls in ("tellr-edit-on", "tellr-text-on", "tellr-layout-on"):
        assert not re.search(r"""class\s*=\s*["'][^"']*\b""" + cls, page), f"{which} carries {cls} in its markup"


# --- reading_doc_print.py (Task 14): the talk track prints on the light theme ----------------------------------------

READER_START = "<!-- html-it reader: start"
READER_END = "<!-- html-it reader: end -->"
READER_PRINT_RULE = "  @media print { .keyhint, .rail, .toolbar { display: none !important; }"
THEME_BLOCK_END = "    syncTheme();\n  }\n"
NO_SECTIONS = "  if (!secs.length) return;\n"
# The brief's added text, verbatim: the JavaScript block (each line, indentation aside) and the print-rule addition.
PRINT_JS = [
    "// Print is always on the light theme, whatever is on screen; afterprint puts the reader's theme back.",
    "var printTheme = null;",
    'window.addEventListener("beforeprint", function () { if (printTheme === null) { printTheme = root.dataset.theme;'
    ' root.dataset.theme = "warm"; } });',
    'window.addEventListener("afterprint", function () { if (printTheme === null) return; if (printTheme === undefined)'
    ' delete root.dataset.theme; else root.dataset.theme = printTheme; printTheme = null; });',
]
PRINT_CSS = "html, body { background: #fff !important; }"
SETS_THEME = re.compile(r"dataset\.theme\s*=(?!=)|setAttribute\(\s*['\"]data-theme['\"]|delete\s+[\w.]*dataset\.theme")
# An upstream fix in other words: a reader-module beforeprint listener that sets data-theme, the anchor left intact.
OTHER_WORDING_FLIP = ("<script>window.addEventListener('beforeprint', () => { "
                      "document.documentElement.setAttribute('data-theme','warm'); })</script>\n")
TITLE_ONLY_LISTENER = "<script>window.addEventListener('beforeprint', function () { document.title = 'x'; });</script>\n"
POV_FIXTURE = pathlib.Path(__file__).parent / "fixtures/htmlit_stories/pov_example.json"


def _listeners(source: str, event: str) -> list:
    """Each ``addEventListener("<event>", ...)`` call in *source*: its position and its text (parentheses matched)."""
    out = []
    for m in re.finditer(r"addEventListener\(\s*(['\"])" + event + r"\1", source):
        depth, i = 0, m.start() + len("addEventListener")
        while i < len(source):
            depth += {"(": 1, ")": -1}.get(source[i], 0)
            if depth == 0:
                break
            i += 1
        out.append((m.start(), source[m.start():i + 1]))
    return out


def _print_block(source: str, needle: str) -> str:
    """The ``@media print { ... }`` block of *source* that holds *needle* (braces matched)."""
    at = source.index(needle)
    start = source.rindex("@media print", 0, at)
    depth, i = 0, source.index("{", start)
    while True:
        depth += {"{": 1, "}": -1}.get(source[i], 0)
        if depth == 0:
            return source[start:i + 1]
        i += 1


def _reader_span(page: str) -> tuple:
    assert page.count(READER_START) == 1 and page.count(READER_END) == 1, "one html-it reader module"
    return page.index(READER_START), page.index(READER_END)


@pytest.fixture
def pov_story():
    import json

    return json.loads(POV_FIXTURE.read_text(encoding="utf-8"))


def _runbook(story: dict) -> str:
    htmlit_deck.clear_build_cache()
    try:
        return htmlit_deck.render(story, "runbook.html")
    finally:
        htmlit_deck.clear_build_cache()


def test_reading_doc_print_is_one_pair_over_the_reader_s_print_rule_and_theme_block():
    """One OLD/NEW pair (the harness swaps NEW back to OLD): one contiguous passage of html-it's reader module, from
    its print rule to ``if (!secs.length) return;``. NEW adds the brief's text verbatim and changes nothing else. Its
    behaviour is in test_htmlit_print_theme_browser.py."""
    assert reading_doc_print.TARGET == READING_DOC
    assert reading_doc_print.MARKER == "/* tellr:reading_doc_print */"
    old, new, marker = reading_doc_print.OLD, reading_doc_print.NEW, reading_doc_print.MARKER
    assert isinstance(old, str) and isinstance(new, str), "one OLD/NEW pair"
    assert "(" in old, "test_a_missing_anchor_fails_and_changes_nothing breaks the anchor at its first ("
    for passage in (READER_PRINT_RULE, THEME_BLOCK_END, NO_SECTIONS):
        assert old.count(passage) == 1, f"OLD spans html-it's {passage.strip()!r}"
    upstream = _upstream(READING_DOC)
    assert upstream.count(old) == 1
    start, end = _reader_span(upstream)
    at = upstream.index(old)
    assert start < at and at + len(old) < end, "inside the reader module, so upgrade_reading_doc.py carries it"
    assert new.count(marker) == 1
    # the JavaScript block, verbatim, as consecutive lines (the marker may share a line; indentation is the file's)
    lines = [ln.replace(marker, "").strip() for ln in new.splitlines()]
    lines = [ln for ln in lines if ln]
    assert any(lines[i:i + len(PRINT_JS)] == PRINT_JS for i in range(len(lines))), "the brief's JavaScript, verbatim"
    # the reader module's own print rule gains html, body, and nothing else changes in it
    new_rule, old_rule = _print_block(new, ".keyhint, .rail, .toolbar"), _print_block(old, ".keyhint, .rail, .toolbar")
    assert new_rule.count(PRINT_CSS) == 1, "html, body print white in the reader module's print rule"

    def norm(s):
        return " ".join(s.replace(PRINT_CSS, "").replace(marker, "").split())

    assert norm(new_rule) == norm(old_rule), "the print rule keeps html-it's own declarations"
    # every other line of html-it's passage stays in NEW, verbatim and in order
    rest = old.replace(old_rule, "").splitlines()
    new_lines, i = new.replace(new_rule, "").splitlines(), 0
    for ln in rest:
        while i < len(new_lines) and new_lines[i] != ln:
            i += 1
        assert i < len(new_lines), f"html-it's line {ln!r} is kept, in order"
        i += 1


def test_html_it_053_s_own_print_listeners_sit_outside_the_reader_module_and_never_set_the_theme(kit_copy):
    """So the guard does not fire on today's template: its only beforeprint and afterprint listeners set the PDF's
    title, after the reader module."""
    upstream = _upstream(READING_DOC)
    start, end = _reader_span(upstream)
    listeners = _listeners(upstream, "beforeprint") + _listeners(upstream, "afterprint")
    assert len(listeners) == 2, "html-it 0.5.3's PDF-title pair"
    for at, call in listeners:
        assert at > end, "after the reader module"
        assert not SETS_THEME.search(call), call
    assert reading_doc_print.patch(kit_copy) == [(str(kit_copy / READING_DOC), "patched")]


def test_reading_doc_print_refuses_a_reader_module_that_already_flips_the_theme_and_changes_nothing(kit_copy):
    """An upstream fix in other words leaves the anchor intact; the patch must not add a second listener."""
    path = kit_copy / READING_DOC
    flipped = path.read_text(encoding="utf-8").replace(READER_END, OTHER_WORDING_FLIP + READER_END)
    assert flipped.count(reading_doc_print.OLD) == 1, "the anchor is intact"
    path.write_text(flipped, encoding="utf-8")
    with pytest.raises(ValueError, match=r"(?i)delete this patch"):
        reading_doc_print.patch(kit_copy)
    assert path.read_text(encoding="utf-8") == flipped
    script = REPO / "scripts" / "html_it_kit_patches" / "reading_doc_print.py"
    out = subprocess.run(["python3", "-I", str(script), str(kit_copy)], capture_output=True, text=True)
    assert out.returncode == 1, out.stdout + out.stderr
    assert "reading_doc_print" in out.stderr and "delete this patch" in out.stderr.lower(), out.stderr
    assert path.read_text(encoding="utf-8") == flipped


def test_reading_doc_print_still_applies_beside_a_reader_module_print_listener_that_leaves_the_theme(kit_copy):
    """The guard is about a theme flip: a reader-module beforeprint listener that only sets the title does not stop
    the patch."""
    path = kit_copy / READING_DOC
    path.write_text(path.read_text(encoding="utf-8").replace(READER_END, TITLE_ONLY_LISTENER + READER_END),
                    encoding="utf-8")
    assert reading_doc_print.patch(kit_copy) == [(str(path), "patched")]
    assert path.read_text(encoding="utf-8").count(reading_doc_print.NEW) == 1


@pytest.mark.parametrize("which_story", ["demo", "pov"])
def test_the_built_runbook_carries_reading_doc_print_once(which_story, example_story, pov_story):
    page = _runbook(example_story if which_story == "demo" else pov_story)
    assert page.count(reading_doc_print.MARKER) == 1
    assert page.count(reading_doc_print.NEW) == 1


@pytest.mark.parametrize("which_story", ["demo", "pov"])
def test_the_built_runbook_has_one_beforeprint_theme_flip_in_the_reader_module_before_its_sections(
        which_story, example_story, pov_story):
    """The source test: exactly one beforeprint listener that sets data-theme, inside the reader module, after the
    theme block and before ``if (!secs.length) return;`` (so a doc with no sections, or no Theme button, gets it).
    Its afterprint partner is there too."""
    page = _runbook(example_story if which_story == "demo" else pov_story)
    start, end = _reader_span(page)
    after_theme = page.index(THEME_BLOCK_END, start)
    no_sections = page.index(NO_SECTIONS, start)
    assert after_theme < no_sections < end
    for event in ("beforeprint", "afterprint"):
        flips = [at for at, call in _listeners(page, event) if SETS_THEME.search(call)]
        assert len(flips) == 1, f"exactly one {event} listener sets data-theme: {len(flips)}"
        assert after_theme < flips[0] < no_sections, f"the {event} listener sits after the theme block, before sections"


@pytest.mark.parametrize("which_story", ["demo", "pov"])
def test_every_inline_script_of_the_patched_runbook_parses(which_story, example_story, pov_story, tmp_path):
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed here")
    page = _runbook(example_story if which_story == "demo" else pov_story)
    assert page.count(reading_doc_print.MARKER) == 1, "the patch is in the runbook being parsed"
    scripts = [s for s in _inline_scripts(page) if s.strip()]
    assert scripts
    for i, body in enumerate(scripts):
        f = tmp_path / f"script{i}.js"
        f.write_text(body, encoding="utf-8")
        out = subprocess.run([node, "--check", str(f)], capture_output=True, text=True)
        assert out.returncode == 0, f"runbook script {i}: {out.stderr}"


def test_the_sync_runs_exactly_the_patches_in_order_with_builds_level_then_the_scrub_last():
    sync = (REPO / "scripts/sync_html_it_kit.sh").read_text(encoding="utf-8")
    m = re.search(r"^PATCHES=\(([^)]*)\)$", sync, re.M)
    assert m, "one PATCHES=(...) line"
    listed = m.group(1).split()
    # scrub_internal.py (tests/unit/test_htmlit_kit_no_internal.py) runs after every passage patch here.
    assert listed == [mod.__name__.rsplit(".", 1)[-1] + ".py" for mod in ORDER] + ["scrub_internal.py"]
    assert listed[-4:] == ["builds_level.py", "general_docstring.py", "topic_kinds.py", "scrub_internal.py"]
    assert len(listed) == 18


def test_present_via_host_asks_the_host_only_after_its_handshake_and_only_for_a_real_click():
    new = present_via_host.NEW
    assert "!asked || !ev.isTrusted" in new
    assert "type:'htmlit:present'" in new
    assert "HOST_TARGET" in new                                      # the deck's own origin, as host-state
    assert "stopImmediatePropagation" in new


def test_presenter_link_tells_the_host_and_raises_the_named_window_for_a_framed_deck():
    new = presenter_link.NEW
    assert "type:'htmlit:host-back'" in new
    assert "if(DECK_FRAME && host && !host.closed)" in new
    assert "window.open('', BACK_NAME)" in new
    assert "back !== host" in new                                    # never close the host page
    assert new.index("htmlit:host-back") < new.index("window.open('', BACK_NAME)")


# --- the patched kit still builds ------------------------------------------------------


@pytest.fixture
def example_story():
    import json

    return json.loads((KIT / "examples/demo-package/demo_story.json").read_text(encoding="utf-8"))


def test_the_patched_kit_builds_a_deck_carrying_the_single_file_patches_once(example_story):
    htmlit_deck.clear_build_cache()
    try:
        deck = htmlit_deck.render(example_story, "deck.html")
    finally:
        htmlit_deck.clear_build_cache()
    assert deck.count(single_file_presenter.MARKER) == 1
    assert deck.count(single_file_present_open.MARKER) == 1


def test_the_patched_kit_builds_a_deck_and_presenter_carrying_the_patches(example_story):
    htmlit_deck.clear_build_cache()
    try:
        deck = htmlit_deck.render(example_story, "deck.html")
        presenter = htmlit_deck.render(example_story, htmlit_deck.PRESENTER_NAME)
    finally:
        htmlit_deck.clear_build_cache()
    assert host_toolbar.MARKER in deck and present_via_host.MARKER in deck
    assert presenter_link.MARKER in presenter
    assert deck.count(host_toolbar.MARKER) == 1 and deck.count(present_via_host.MARKER) == 1


def _inline_scripts(page: str) -> list[str]:
    """Each inline script that runs as JavaScript. JSON data blocks (``tellr-lines``, ``type="application/json"``)
    are data, not code, so they are left out (PLAN-CORRECTIONS 4)."""
    import re

    return [m.group(1) for m in re.finditer(
        r"<script(?![^>]*\bsrc=)(?![^>]*\btype=\"application/json\")[^>]*>(.*?)</script>", page, re.S)]


def _with_a_line(story: dict) -> dict:
    import copy

    out = copy.deepcopy(story)
    ids = sorted(htmlit_deck.line_ids(htmlit_deck.render(story, "deck.html")))
    out.setdefault("deck", {})["lines"] = {i: "MK-LINE </script> & 'q'" for i in ids[:3]}
    return out


@pytest.mark.parametrize("which, lined", [
    ("deck.html", False),
    (htmlit_deck.PRESENTER_NAME, False),
    ("deck_single_file.html", False),
    ("deck_single_file.html", True),
], ids=["deck", "presenter", "single-file", "single-file-with-lines"])
def test_every_inline_script_of_the_patched_build_parses(which, lined, example_story, tmp_path):
    """A patch that breaks the JavaScript would silently kill the deck's engine: node parses each script.
    The single file is checked too, with and without a person's lines (which add a JSON block)."""
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed here")
    htmlit_deck.clear_build_cache()
    try:
        story = _with_a_line(example_story) if lined else example_story
        page = htmlit_deck.render(story, which)
    finally:
        htmlit_deck.clear_build_cache()
    if lined:
        assert 'id="tellr-lines"' in page, "the JSON filter is exercised: the lines block is in the file"
    scripts = [s for s in _inline_scripts(page) if s.strip()]
    assert scripts
    for i, body in enumerate(scripts):
        f = tmp_path / f"script{i}.js"
        f.write_text(body, encoding="utf-8")
        out = subprocess.run([node, "--check", str(f)], capture_output=True, text=True)
        assert out.returncode == 0, f"{which} script {i}: {out.stderr}"


def test_sync_runs_the_patches_after_the_copy_and_before_provenance():
    sync = (REPO / "scripts/sync_html_it_kit.sh").read_text(encoding="utf-8")
    copy_at = sync.index('cp "$RES/$f" "$DEST/$f"')
    provenance_at = sync.index('> "$DEST/PROVENANCE.md"')
    for mod in ORDER:
        name = mod.__name__.rsplit(".", 1)[-1] + ".py"
        assert copy_at < sync.index(name) < provenance_at, name
    assert sync.index("host_toolbar.py") < sync.index("present_via_host.py")
    assert (sync.index("presenter_line_edit.py") < sync.index("single_file_presenter.py")
            < sync.index("single_file_present_open.py") < sync.index("host_nav.py")
            < sync.index("builds_toggle.py") < sync.index("presenter_builds.py") < sync.index("text_edit.py")
            < sync.index("box_layout.py") < sync.index("edit_state.py") < sync.index("reading_doc_print.py")
            < sync.index("platform_docs.py") < sync.index("builds_level.py"))


def test_the_patches_readme_has_a_row_for_every_patch():
    readme = (REPO / "scripts/html_it_kit_patches/README.md").read_text(encoding="utf-8")
    for mod in ORDER:
        name = mod.__name__.rsplit(".", 1)[-1] + ".py"
        assert f"| `{name}` |" in readme, name


def test_provenance_names_the_patches():
    text = (KIT / "PROVENANCE.md").read_text(encoding="utf-8")
    assert "scripts/html_it_kit_patches/" in text
    for mod in ORDER:
        assert mod.__name__.rsplit(".", 1)[-1] + ".py" in text
    # The sentence naming the files the patches change names all four, the deck builder included (Task 13).
    changed = text[text.index("), which"):text.index("The checksums below")]
    for rel in (DECK, PRESENTER, READING_DOC, BUILDER):
        assert f"`{rel}`" in changed, rel
    sync = (REPO / "scripts/sync_html_it_kit.sh").read_text(encoding="utf-8")
    [line] = [ln for ln in sync.splitlines() if ln.lstrip().startswith('echo "change ')]
    for rel in (DECK, PRESENTER, READING_DOC, BUILDER):
        assert f"\\`{rel}\\`" in line, rel


def test_the_sync_reproduces_the_vendored_kit_from_html_it_053(tmp_path):
    """Where html-it 0.5.3 is on this machine, a full sync into a scratch copy of the repo's scripts gives
    the vendored files byte for byte. Elsewhere (CI) this skips."""
    src = pathlib.Path.home() / ".claude/plugins/marketplaces/html-it"
    res = src / "skills/html-it/resources"
    if not (res / "build_demo_deck.py").is_file():
        pytest.skip("html-it's source is not on this machine")
    head = subprocess.run(["git", "-C", str(src), "rev-parse", "HEAD"], capture_output=True, text=True).stdout
    if not head.startswith("32c31cf"):
        pytest.skip("the html-it checkout here is not 0.5.3 (32c31cf)")
    root = tmp_path / "repo"
    shutil.copytree(REPO / "scripts", root / "scripts", ignore=shutil.ignore_patterns("__pycache__"))
    out = subprocess.run(["bash", str(root / "scripts/sync_html_it_kit.sh"), str(src)], capture_output=True, text=True)
    assert out.returncode == 0, out.stderr
    for rel in (DECK, PRESENTER, READING_DOC, BUILDER):
        assert (root / "src/vendor/html_it" / rel).read_bytes() == (KIT / rel).read_bytes(), rel


# --- platform_docs.py (Task 13): every quiet-row name on the platform topic links to its own page -------------------

QUIET_NAMES = ("Delta Lake", "Apache Iceberg", "Lakeflow", "Lakehouse", "Lakebase", "Unity Catalog",
               "Genie Ontology", "Genie", "AI/BI dashboards", "Agent Bricks", "Databricks Apps")
STORY_FIXTURES = pathlib.Path(__file__).parent / "fixtures/htmlit_stories"


def _builder_module(source: str, root: pathlib.Path, name: str):
    """html-it's deck builder loaded from *source*, in a scratch copy of the vendored kit (its shell and pack)."""
    kit_dir = root / name
    shutil.copytree(KIT, kit_dir, ignore=shutil.ignore_patterns("__pycache__"))
    (kit_dir / BUILDER).write_text(source, encoding="utf-8")
    spec = importlib.util.spec_from_file_location(f"tellr_task13_{name}_build_demo_deck", kit_dir / BUILDER)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _section(deck_html: str, sid: str) -> str:
    for m in re.finditer(r"<section\b([^>]*)>(.*?)</section>", deck_html, re.S):
        if f'data-slide-id="{sid}"' in m.group(1):
            return m.group(0)
    raise AssertionError(f"no {sid} topic")


def _story_fixture(name: str) -> dict:
    return htmlit_deck.with_product_docs(json.loads((STORY_FIXTURES / name).read_text(encoding="utf-8")))


def test_platform_docs_is_one_pair_on_html_it_s_platform_rows():
    assert platform_docs.TARGET == BUILDER
    old, new, marker = platform_docs.OLD, platform_docs.NEW, platform_docs.MARKER
    assert isinstance(old, str) and isinstance(new, str) and isinstance(marker, str), "one OLD/NEW pair"
    assert "(" in old, "test_a_missing_anchor_fails_and_changes_nothing breaks the anchor at its first ("
    upstream = _upstream(BUILDER)
    assert upstream.count(old) == 1, "anchors on html-it's own text, once"
    assert new.count(marker) == 1 and marker not in old and marker not in upstream
    vendored = (KIT / BUILDER).read_text(encoding="utf-8")
    assert vendored.count(new) == 1
    assert re.search(r"^NAME_DOCS = \{\}", vendored, re.M), "a module-level NAME_DOCS, empty in html-it's own builder"
    compile(vendored, BUILDER, "exec")  # the patched builder is valid Python


@pytest.mark.parametrize("change, old, new, says", [
    ("LAYER_SHORT names", '"Agentic development": "Agent Bricks",',
     '"Agentic development": "Agent Bricks · Knowledge Assistant",', "LAYER_SHORT or the row markup"),
    ("quiet-row markup", '<span class="lp">{lp}</span></div>', '<span class="lp names">{lp}</span></div>',
     "LAYER_SHORT or the row markup"),
    ("html-it's own NAME_DOCS", "\nLAYER_SHORT = {\n", "\nNAME_DOCS = {}\nLAYER_SHORT = {\n",
     "already has its own NAME_DOCS"),
], ids=["layer-short", "row-markup", "own-name-docs"])
def test_platform_docs_refuses_a_changed_quiet_row_and_changes_nothing(change, old, new, says, kit_copy):
    """The wrapper rewrites html-it's quiet rows as html-it writes them, so a change to the names, the row markup,
    or an upstream NAME_DOCS stops the sync with no change, even while the end of the Deck class still matches."""
    path = kit_copy / BUILDER
    upstream = path.read_text(encoding="utf-8")
    assert upstream.count(old) == 1, change
    changed = upstream.replace(old, new)
    assert changed.count(platform_docs.OLD) == 1, "the end of the Deck class still matches: only this guard refuses"
    path.write_text(changed, encoding="utf-8")
    with pytest.raises(ValueError, match=says):
        platform_docs.patch(kit_copy)
    assert path.read_text(encoding="utf-8") == changed


def test_the_vendored_builder_still_carries_html_it_s_own_quiet_row_text():
    deck_mod = htmlit_deck.kit()["deck"]
    assert deck_mod.LAYER_SHORT == {
        "Open infrastructure": "Delta Lake and Apache Iceberg",
        "Agentic data": "Lakeflow · Lakehouse · Lakebase",
        "Unified governance": "Unity Catalog",
        "Enterprise context": "Genie Ontology",
        "Agentic work": "Genie · AI/BI dashboards",
        "Agentic development": "Agent Bricks",
        "Agentic apps": "Databricks Apps",
    }


@pytest.mark.parametrize("fixture", ["governance_pov.json", "pov_example.json", "demo_example.json"])
def test_with_name_docs_empty_the_patched_builder_builds_html_it_s_own_deck(fixture, tmp_path):
    """A standalone html-it build (NAME_DOCS empty) is byte for byte the unpatched kit's output for the same story."""
    vendored = (KIT / BUILDER).read_text(encoding="utf-8")
    assert vendored.count(platform_docs.MARKER) == 1, "platform_docs.py is applied to the vendored builder"
    patched = _builder_module(vendored, tmp_path, "patched")
    upstream = _builder_module(_upstream(BUILDER), tmp_path, "upstream")
    assert patched.NAME_DOCS == {}
    # Task 17a: at builds level On the patched builder is html-it's own deck but for the level on <body>
    # (builds_level.py); Medium, the default, is that patch's own subject (test_htmlit_builds_medium.py).
    story = _on_level(_story_fixture(fixture))
    assert patched.build(copy_story(story), htmlit_deck.PRESENTER_NAME) == _with_level_attr(upstream.build(
        copy_story(story), htmlit_deck.PRESENTER_NAME), "on")


def copy_story(story: dict) -> dict:
    return json.loads(json.dumps(story))


def _on_level(story: dict) -> dict:
    """*story* pinned to builds level On (Task 17a), so the deck has html-it's own builds."""
    out = copy_story(story)
    out.setdefault("deck", {})["builds"] = {"level": "on"}
    return out


def _with_level_attr(deck_html: str, level: str) -> str:
    """*deck_html* with ``data-builds-level`` right after its first ``<body``, as builds_level.py writes it."""
    at = deck_html.index("<body")
    assert deck_html[at:at + 6] == "<body>"
    return deck_html[:at] + f'<body data-builds-level="{level}">' + deck_html[at + 6:]


@pytest.mark.parametrize("cloud", ["aws", "azure"])
def test_with_name_docs_filled_only_the_quiet_rows_gain_links_for_the_deck_s_cloud(cloud, tmp_path):
    vendored = (KIT / BUILDER).read_text(encoding="utf-8")
    assert vendored.count(platform_docs.MARKER) == 1, "platform_docs.py is applied to the vendored builder"
    patched = _builder_module(vendored, tmp_path, "patched")
    upstream = _builder_module(_upstream(BUILDER), tmp_path, "upstream")
    fake = {c: {n: f"https://example.com/{c}/{i}" for i, n in enumerate(QUIET_NAMES)} for c in ("aws", "azure")}
    patched.NAME_DOCS = fake
    story = _on_level(_story_fixture("governance_pov.json"))   # Task 17a: html-it's own builds, as before
    if cloud == "azure":
        story["deck"]["docs_cloud"] = "azure"
    got = patched.build(copy_story(story), htmlit_deck.PRESENTER_NAME)
    want = _with_level_attr(upstream.build(copy_story(story), htmlit_deck.PRESENTER_NAME), "on")
    # Outside the platform topic nothing changes.
    assert got.replace(_section(got, "platform"), "") == want.replace(_section(want, "platform"), "")
    mine, theirs = _section(got, "platform"), _section(want, "platform")
    strip = lambda s: re.sub(r"<[^>]+>", "", s)  # noqa: E731
    assert strip(mine) == strip(theirs), "the visible text stays html-it's own, character for character"
    for i, name in enumerate(QUIET_NAMES):
        if name == "Unity Catalog":
            continue  # its row is used in this deck: the product's own link
        url = fake[cloud][name]
        shown = ("artificial intelligence and business intelligence (AI/BI) dashboards"
                 if name == "AI/BI dashboards" else name)
        assert mine.count(f'<a href="{url}" target="_blank" rel="noopener">{shown}</a>') == 1, (name, url)
    other = "azure" if cloud == "aws" else "aws"
    assert "https://example.com/" + other not in mine


def test_the_built_deck_carries_no_platform_docs_marker(tmp_path):
    """The marker is in the builder's source, not in any deck it writes."""
    htmlit_deck.clear_build_cache()
    try:
        deck = htmlit_deck.render(_story_fixture("governance_pov.json"), "deck.html")
    finally:
        htmlit_deck.clear_build_cache()
    assert platform_docs.MARKER not in deck


# --- builds_level.py (Task 17a): builds Medium, On and Off, by the story's deck.builds -------------------------------

BUILDS_ANCHOR = "    return head + topics + tail\n\n\n"


def test_builds_level_is_one_pair_between_html_it_s_build_and_main():
    assert builds_level.TARGET == BUILDER
    assert builds_level.MARKER == "# tellr:builds_level"
    old, new, marker = builds_level.OLD, builds_level.NEW, builds_level.MARKER
    assert isinstance(old, str) and isinstance(new, str), "one OLD/NEW pair"
    assert old in (BUILDS_ANCHOR + "def main():", BUILDS_ANCHOR + "def main():\n")
    assert new.startswith(BUILDS_ANCHOR + marker) and new.endswith(old[len(BUILDS_ANCHOR):])
    assert new.count(marker) == 1 and marker not in old
    upstream = _upstream(BUILDER)
    assert upstream.count(old) == 1 and marker not in upstream
    vendored = (KIT / BUILDER).read_text(encoding="utf-8")
    assert vendored.count(new) == 1
    assert vendored.index(platform_docs.NEW) < vendored.index(new), "after platform_docs.py's block"
    for name in ("BUILDS_LEVELS", "BUILDS_NEVER", "BUILDS_FALLBACK", "BUILDS_MAX_TOPICS", "BUILDS_MAX_STEPS",
                 "BUILDS_TURN_TOPICS", "_html_it_build = build"):
        assert re.search(rf"^{re.escape(name)}\b", new, re.M), f"a module-level {name}"
    assert re.search(r"^def builds_choice\(value, ids, built\):", new, re.M)
    assert re.search(r"^def build\(story, notes_name\):", new, re.M), "the wrapper keeps html-it's signature"
    compile(vendored, BUILDER, "exec")


@pytest.mark.parametrize("old, new", [
    ("\ndef shell():", "\ndef builds_choice(value, ids, built):\n    return 'medium', [], []\n\n\ndef shell():"),
    ("\nNAME_DOCS = {}\n", "\nNAME_DOCS = {}\nBODY = '<body data-builds-level=\"medium\">'\n"),
], ids=["own-builds-choice", "own-level-attribute"])
def test_builds_level_refuses_a_builder_that_already_has_builds_levels_and_changes_nothing(old, new, kit_copy):
    for earlier in ORDER[: ORDER.index(builds_level)]:
        earlier.patch(kit_copy)
    path = kit_copy / BUILDER
    text = path.read_text(encoding="utf-8")
    assert text.count(old) == 1
    changed = text.replace(old, new, 1)
    path.write_text(changed, encoding="utf-8")
    with pytest.raises(ValueError, match="builds_level") as info:
        builds_level.patch(kit_copy)
    assert "delete" in str(info.value).lower(), "it says to delete this patch"
    assert path.read_text(encoding="utf-8") == changed
    script = REPO / "scripts" / "html_it_kit_patches" / "builds_level.py"
    out = subprocess.run(["python3", "-I", str(script), str(kit_copy)], capture_output=True, text=True)
    assert out.returncode == 1 and "builds_level" in out.stderr
    assert path.read_text(encoding="utf-8") == changed


def test_the_patches_readme_names_builds_level_s_target():
    readme = (REPO / "scripts/html_it_kit_patches/README.md").read_text(encoding="utf-8")
    assert "| `builds_level.py` | `build_demo_deck.py` |" in readme


@pytest.mark.parametrize("fixture", ["pov_example.json", "demo_example.json"])
def test_at_level_on_the_builder_is_its_build_without_builds_level_but_for_the_body(fixture, tmp_path):
    vendored = (KIT / BUILDER).read_text(encoding="utf-8")
    assert vendored.count(builds_level.NEW) == 1, "builds_level.py is applied to the vendored builder"
    patched = _builder_module(vendored, tmp_path, "patched")
    without = _builder_module(vendored.replace(builds_level.NEW, builds_level.OLD), tmp_path, "without")
    story = _on_level(_story_fixture(fixture))
    got = patched.build(copy_story(story), htmlit_deck.PRESENTER_NAME)
    assert got == _with_level_attr(without.build(copy_story(story), htmlit_deck.PRESENTER_NAME), "on")
    assert got == _with_level_attr(patched._html_it_build(copy_story(story), htmlit_deck.PRESENTER_NAME), "on")


def test_the_built_deck_carries_no_builds_level_marker():
    htmlit_deck.clear_build_cache()
    try:
        deck = htmlit_deck.render(_story_fixture("pov_example.json"), "deck.html")
    finally:
        htmlit_deck.clear_build_cache()
    assert builds_level.MARKER not in deck
    assert deck.count("data-builds-level=") == 1


# --- Task 16e: type every piece of slide text, a link's address, the grab band and the Do cue ---------------------------
# task-16e-constraints.md rules 1 to 16 and rule 18's kit patch source tests. The behaviour is in
# test_htmlit_type_all_text_browser.py, test_htmlit_move_typeable_browser.py and the frame's vitest files; these keep
# the sources and docstrings honest.

NOT_TEXT_16E = {".notes", "svg", ".toolbar", ".rail", ".dots", ".hint", ".captionbar", ".detail-panel", ".edit-panel"}


def test_text_edit_s_not_text_loses_links_and_buttons_and_keeps_the_rest():
    """Rule 1: text inside a <button> or an <a> is typed like any slide text; the rest is never typed in."""
    m = re.search(r"var NOT_TEXT\s*=\s*'([^']*)'", text_edit.NEW)
    assert m, "text_edit.py still names what it never types in as one NOT_TEXT selector list"
    parts = {p.strip() for p in m.group(1).split(",")}
    assert parts == NOT_TEXT_16E, f"NOT_TEXT is the notes, svg and the deck's controls and panels only: {parts}"
    assert ".pnum" in text_edit.NEW and "data-tellr-deleted" in text_edit.NEW


def test_text_edit_names_runs_and_addresses_by_their_typed_ids():
    """Rules 3, 6 and 10: a run is ``<element id>~<k>``, an address ``<link id>@href``."""
    new = text_edit.NEW
    assert re.search(r"""['"]~""", new), "the run id suffix, joined as id + '~' + k"
    assert "@href" in new, "the address id suffix"
    assert "'htmlit:link'" in new, "the pointed link is posted as htmlit:link"
    assert re.search(r"d\.cmd\s*===\s*'link'", new), "the host's link command is heard"
    for scheme in ("https", "mailto"):
        assert scheme in new, f"the address check names {scheme}"
    assert "_blank" in new and "noopener" in new, "the link keeps target=_blank rel=noopener"


def test_text_edit_s_docstring_describes_16e_and_drops_the_link_and_button_rule():
    doc = text_edit.__doc__ or ""
    never = doc[doc.index("Never typed in"):] if "Never typed in" in doc else ""
    assert never, "the docstring still says what is never typed in"
    first = never.split("\n\n")[0]
    assert "a link" not in first and "a button" not in first, f"links and buttons are typed now: {first!r}"
    assert "styled run only" not in doc, "a heading's lead is typed now, as a run"
    low = doc.lower()
    assert "run" in low and "@href" in doc and "htmlit:link" in doc
    assert "https:" in doc and "mailto:" in doc and "javascript:" in doc


def test_the_grab_band_is_406_s_six_screen_px_ring_on_the_body():
    """Rule 13: #406's BAND_PX, 6 screen px, around the open element; on <body>, never inside a section."""
    both = box_layout.NEW + text_edit.NEW
    assert re.search(r"\bBAND_PX\s*=\s*6\b", both), "the band width is #406's BAND_PX = 6"
    assert "document.body.appendChild" in both


def test_host_toolbar_s_host_where_carries_html_it_s_own_cue():
    """Rule 15: htmlit:host-where gains ``cue`` from html-it's own cueFor for the state on screen."""
    new = host_toolbar.NEW
    at = new.index("'htmlit:host-where'")
    literal = new[at:new.index("HOST_TARGET", at)]
    assert re.search(r"\bcue\s*:\s*cueFor\(", literal), f"the report's cue is cueFor(...): {literal!r}"
    deck = (KIT / DECK).read_text(encoding="utf-8")
    assert "function cueFor(index,build){" in deck, "html-it's own cueFor"


def test_the_readme_rows_describe_16e():
    readme = (REPO / "scripts/html_it_kit_patches/README.md").read_text(encoding="utf-8")
    row = next(ln for ln in readme.splitlines() if ln.startswith("| `text_edit.py` |"))
    assert "is typed in its styled run only" not in row
    assert "links, buttons" not in row
    assert "@href" in row and "htmlit:link" in row
    tool = next(ln for ln in readme.splitlines() if ln.startswith("| `host_toolbar.py` |"))
    assert "cue" in tool
