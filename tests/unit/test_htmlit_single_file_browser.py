"""Save as HTML in a real browser: the one downloaded file opens from ``file://`` and presents itself.

Morgan's Requirement 1 (2026-12-09): today's download is ``deck.html``, whose Present opens a sibling
``deck_presenter.html`` that is not there (ERR_FILE_NOT_FOUND). The single file must open from ``file://``, its own
Present must open the presenter from the same file, and both presenter previews must paint.

Each test writes the single file ALONE into a fresh folder, so a sibling presenter file cannot rescue it, and opens it
at its ``file://`` address, the way a person opens a download. The browser fixtures are
``test_htmlit_browser.py``'s, so these tests skip where it skips (no ``SHARED_BROWSER_CDP`` and no ``CI``), attach
only to the shared browser, and open one context per test.

SABOTAGE (for the reviewer):
  - keep data-notes-url in the single file          -> the popup is deck_presenter.html, not this file: RED.
  - base64 anything but the presenter build         -> the popup has no #nowFrame: RED.
  - skip the embed=1 guard on the swap               -> the previews show the presenter, not a slide: RED.
  - drop bake_lines                                  -> Read aloud shows html-it's line: RED.
"""
from __future__ import annotations

import copy
import json
import pathlib
import re

import pytest

from src.services import htmlit_deck
from tests.unit import test_htmlit_browser as base
from tests.unit.test_htmlit_browser import browser, browsing  # noqa: F401  (fixtures)

pytestmark = [
    pytest.mark.network,
    pytest.mark.skipif(base._NO_BROWSER, reason=base.SKIP_REASON),
]

FIXTURE = pathlib.Path(__file__).parent / "fixtures/htmlit_stories/demo_example.json"
TITLE_LINE = "MK-SINGLE-TITLE: a person's own welcome line, read from the downloaded file."
STEP_LINE = "MK-SINGLE-STEP: a person's own line for the first build of the big picture."


def _story() -> dict:
    story = json.loads(FIXTURE.read_text())
    story = copy.deepcopy(story)
    story.setdefault("deck", {})["lines"] = {"title/settled": TITLE_LINE, "big-picture/0": STEP_LINE}
    return story


def _single_file(tmp_path):
    """The single file for the story, alone in a fresh folder: ``(path, file:// URL, story)``. Called inside each
    test, so a missing ``SINGLE_FILE_NAME`` fails the test by name rather than erroring its setup."""
    htmlit_deck.clear_build_cache()
    story = _story()
    try:
        body = htmlit_deck.render(story, htmlit_deck.SINGLE_FILE_NAME)
    finally:
        htmlit_deck.clear_build_cache()
    folder = tmp_path / "download"
    folder.mkdir()
    path = folder / "Readmissions.html"
    path.write_text(body, encoding="utf-8")
    assert [p.name for p in folder.iterdir()] == ["Readmissions.html"], "the file must be alone"
    return path, path.resolve().as_uri(), story


class _Traffic:
    """Every request in the context, and every one that failed, with its error text."""

    def __init__(self, context):
        self.requests: list = []
        self.failed: list = []
        self.errors: list = []
        context.on("request", lambda r: self.requests.append(r.url))
        context.on("requestfailed", lambda r: self.failed.append((r.url, r.failure or "")))
        context.on("page", self._watch)

    def _watch(self, page):
        page.on("pageerror", lambda exc: self.errors.append((page.url, str(exc))))


def _open_file(browsing, url):
    traffic = _Traffic(browsing.context)
    page = browsing.context.new_page()            # the context's "page" event watches it for errors
    page.goto(url)
    page.wait_for_selector("#btnPresent", state="attached")
    page.wait_for_function("!!(window.HTMLIT_DECK && window.HTMLIT_DECK.getState)")
    return traffic, page


def _present(browsing, page):
    with browsing.context.expect_page() as popup:
        base._click_in_toolbar(page, "#btnPresent")
    presenter = popup.value
    presenter.wait_for_load_state("load")
    return presenter


def _preview(presenter, frame_id):
    handle = presenter.locator("#" + frame_id).element_handle()
    frame = handle.content_frame()
    for _ in range(100):
        if frame is not None and frame.url not in ("", "about:blank"):
            break
        presenter.wait_for_timeout(100)
        frame = handle.content_frame()
    assert frame is not None, f"{frame_id} never attached"
    frame.wait_for_selector("section.slide.active", state="visible")
    return frame


def _all_urls(browsing) -> list:
    return [f.url for p in browsing.context.pages for f in p.frames]


def _assert_no_missing_presenter(traffic, browsing):
    for url in traffic.requests + _all_urls(browsing):
        assert "deck_presenter.html" not in url, url
    missing = [(u, e) for u, e in traffic.failed if "ERR_FILE_NOT_FOUND" in e]
    assert not missing, missing


def test_the_downloaded_file_opens_from_file_and_shows_a_topic(tmp_path, browsing):
    path, url, story = _single_file(tmp_path)
    traffic, page = _open_file(browsing, url)
    topics = htmlit_deck.topics(story)
    base._wait_active(page, topics[0].id)
    box = page.locator("section.slide.active").bounding_box()
    assert box and box["width"] > 100 and box["height"] > 50, box
    assert page.evaluate("document.querySelectorAll('section.slide').length") == len(topics)
    assert page.evaluate("!!document.querySelector('[data-notes-url]')") is False
    assert not traffic.errors, traffic.errors
    _assert_no_missing_presenter(traffic, browsing)


def test_present_opens_the_presenter_from_the_same_file_and_both_previews_paint(tmp_path, browsing):
    path, url, story = _single_file(tmp_path)
    traffic, page = _open_file(browsing, url)
    presenter = _present(browsing, page)

    # The popup is this same file with the presenter fragment, never a sibling file.
    assert presenter.url.startswith(url + "#presenter&htmlit="), presenter.url
    assert re.fullmatch(re.escape(url) + r"#presenter&htmlit=[^&#]+", presenter.url), presenter.url
    # Its top document is the presenter, swapped in: the two preview frames and no deck slide.
    presenter.wait_for_selector("#nowFrame", state="attached")
    presenter.wait_for_selector("#nextFrame", state="attached")
    assert presenter.evaluate("document.querySelectorAll('section.slide').length") == 0
    base._wait_linked(presenter)

    presenter.wait_for_function("document.getElementById('nowFrame').src.indexOf('embed=1') >= 0")
    for frame_id, query in (("nowFrame", "?embed=1&live=1"), ("nextFrame", "?embed=1")):
        frame = _preview(presenter, frame_id)
        # Both previews load this same file, as a preview (embed=1), so they never swap.
        assert frame.url.split("#")[0] == url + query, frame.url
        assert frame.evaluate("document.documentElement.classList.contains('embed')") is True
        assert frame.evaluate("document.querySelectorAll('section.slide').length") == len(htmlit_deck.topics(story))
        assert frame.evaluate("!!document.getElementById('nowFrame')") is False, "a preview swapped in the presenter"
        # They paint: the active slide is laid out at a real size, inside a preview that is on screen.
        box = frame.locator("section.slide.active").bounding_box()
        assert box and box["width"] > 100 and box["height"] > 50, (frame_id, box)
        outer = presenter.locator("#" + frame_id).bounding_box()
        assert outer and outer["width"] > 100, (frame_id, outer)

    assert not traffic.errors, traffic.errors
    assert not browsing.violations, browsing.violations
    _assert_no_missing_presenter(traffic, browsing)


def test_the_presenter_s_next_moves_the_deck_and_reads_a_person_s_saved_lines(tmp_path, browsing):
    path, url, story = _single_file(tmp_path)
    topics = htmlit_deck.topics(story)
    assert topics[0].id == "title" and topics[1].id == "big-picture", "fixture drift: the demo deck's first topics"
    kit_deck = htmlit_deck.render(json.loads(FIXTURE.read_text()), "deck.html")
    assert TITLE_LINE not in kit_deck and STEP_LINE not in kit_deck

    traffic, page = _open_file(browsing, url)
    presenter = _present(browsing, page)
    base._wait_linked(presenter)
    say = "document.getElementById('say').textContent.replace(/\\s+/g, ' ').trim()"

    # On the title, settled, Read aloud is the person's own settled line from deck.lines.
    presenter.wait_for_function(f"(t) => {say} === t", arg=TITLE_LINE)
    before = page.evaluate("window.HTMLIT_DECK.getState()")
    assert before["topic"] == 0

    presenter.click("#next-btn")
    page.wait_for_function("(t) => window.HTMLIT_DECK.getState().topic !== t", arg=before["topic"])
    after = page.evaluate("window.HTMLIT_DECK.getState()")
    assert after["topic"] == 1 and after["slideId"] == "big-picture" and after["build"] == 0, after
    base._wait_active(page, "big-picture")
    # On build 0 of the big picture, Read aloud is the person's own line for that build.
    presenter.wait_for_function(f"(t) => {say} === t", arg=STEP_LINE)

    assert not traffic.errors, traffic.errors
    _assert_no_missing_presenter(traffic, browsing)


def test_only_a_top_level_presenter_address_swaps_and_a_tellr_deck_never_does(tmp_path, browsing):
    """The head swap runs only for ``#presenter&htmlit=`` without ``?embed=1`` and only on a base64 value: a preview
    (``?embed=1``) of the single file stays the deck, and the deck Tellr serves (its placeholder has underscores) stays
    the deck even at the presenter address."""
    path, url, story = _single_file(tmp_path)
    tellr = tmp_path / "tellr" / "deck.html"
    tellr.parent.mkdir()
    htmlit_deck.clear_build_cache()
    try:
        tellr.write_text(htmlit_deck.render(story, "deck.html"), encoding="utf-8")
    finally:
        htmlit_deck.clear_build_cache()
    assert htmlit_deck.PRESENTER_B64_PLACEHOLDER in tellr.read_text(encoding="utf-8")

    def shows(address):
        page = browsing.context.new_page()
        errors: list = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.goto(address)
        page.wait_for_load_state("load")
        page.wait_for_function("!!document.querySelector('section.slide') || !!document.getElementById('nowFrame')")
        seen = page.evaluate("({slides: document.querySelectorAll('section.slide').length,"
                             " presenter: !!document.getElementById('nowFrame')})")
        page.close()
        assert not errors, (address, errors)    # e.g. atob() on the placeholder would throw in the head script
        return seen

    n = len(htmlit_deck.topics(story))
    # positive control: the presenter address swaps the presenter in
    assert shows(url + "#presenter&htmlit=MK-TOKEN") == {"slides": 0, "presenter": True}
    # a preview at the same address stays the deck
    assert shows(url + "?embed=1#presenter&htmlit=MK-TOKEN") == {"slides": n, "presenter": False}
    # the deck Tellr serves never swaps
    assert shows(tellr.resolve().as_uri() + "#presenter&htmlit=MK-TOKEN") == {"slides": n, "presenter": False}


def test_a_deck_without_a_base64_presenter_opens_its_companion_presenter(tmp_path, browsing):
    """Present opens this same file only when the file holds a base64 presenter. A deck with no ``data-notes-url``
    whose TELLR_PRESENTER_B64 is still the placeholder opens html-it's companion presenter beside it, as before
    (the base64 test in single_file_present_open.py)."""
    story = _story()
    htmlit_deck.clear_build_cache()
    try:
        deck = htmlit_deck.render(story, "deck.html")
    finally:
        htmlit_deck.clear_build_cache()
    notes_url = ' data-notes-url="deck_presenter.html"'
    assert deck.count(notes_url) == 1 and deck.count(f"'{htmlit_deck.PRESENTER_B64_PLACEHOLDER}'") == 1
    folder = tmp_path / "kit"
    folder.mkdir()
    path = folder / "deck.html"
    path.write_text(deck.replace(notes_url, ""), encoding="utf-8")
    companion = folder / "template-present-notes.html"
    companion.write_text("<!doctype html><title>MK-COMPANION</title><p id='mk-companion'>companion</p>",
                         encoding="utf-8")
    traffic, page = _open_file(browsing, path.resolve().as_uri())
    presenter = _present(browsing, page)
    assert presenter.url.startswith(companion.resolve().as_uri() + "?htmlit="), presenter.url
    assert "#presenter&htmlit=" not in presenter.url, presenter.url
    presenter.wait_for_selector("#mk-companion", state="attached")
    assert not traffic.errors, traffic.errors


def test_the_single_file_s_presenter_toggles_builds_on_file_and_a_preview_ignores_the_command(tmp_path, browsing):
    """Task 2b (brief item 7): the single file's presenter has the Builds toggle, and it works on ``file://`` under
    html-it's own presenter rules (``originOk`` and the link token, builds_toggle.py). A preview (``?embed=1``) of the
    same file never takes the command, even from the presenter with the right token."""
    path, url, story = _single_file(tmp_path)
    traffic, page = _open_file(browsing, url)
    deck_off = "document.body.classList.contains('builds-off')"
    assert page.evaluate(deck_off) is False, "the downloaded file opens with builds on"
    presenter = _present(browsing, page)
    base._wait_linked(presenter)
    button = ("() => { var b = document.getElementById('buildsBtn'); return b && !b.hidden ?"
              " [b.textContent.trim(), b.getAttribute('aria-pressed')] : null; }")
    presenter.wait_for_function(f"({button})() !== null && ({button})()[0] === 'Builds on'")
    assert presenter.evaluate(button) == ["Builds on", "true"]

    # the toggle turns the deck's builds off, and the button follows the deck's next sync
    presenter.click("#buildsBtn")
    page.wait_for_function(deck_off)
    presenter.wait_for_function(f"({button})()[0] === 'Builds off'")
    assert presenter.evaluate(button) == ["Builds off", "false"]

    # a preview of this same file takes no builds command, even with the presenter's own link token
    preview = _preview(presenter, "nextFrame")
    assert preview.evaluate("document.documentElement.classList.contains('embed')") is True
    preview_off = preview.evaluate(deck_off)
    presenter.evaluate(
        "(v) => { var t = decodeURIComponent(/[?#&]htmlit=([^&]+)/.exec(location.search + location.hash)[1]);"
        " document.getElementById('nextFrame').contentWindow.postMessage("
        "{type: 'htmlit:cmd', cmd: 'builds', value: v, token: t}, '*'); }",
        preview_off)
    presenter.wait_for_timeout(400)
    assert preview.evaluate(deck_off) is preview_off, "a preview took the presenter's builds command"

    # and the toggle turns the deck's builds on again
    presenter.click("#buildsBtn")
    page.wait_for_function(f"!({deck_off})")
    presenter.wait_for_function(f"({button})()[0] === 'Builds on'")
    assert not traffic.errors, traffic.errors
    assert not browsing.violations, browsing.violations
