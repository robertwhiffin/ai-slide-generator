"""Tellr's header bar replaces the deck's own toolbar: Tellr sends {cmd:'toolbar', value:false} and the deck hides its bar.

Morgan saw two bars on 2026-12-07: Tellr's header bar and html-it's own toolbar inside the frame. host_toolbar.py now
also takes ``toolbar`` with the value ``false``. The deck hides its toolbar and nothing else; its keys still work, and the
host's bar still presses the hidden buttons. As with every host command, it is heard only from ``window.parent`` on the
deck's own origin. A deck framed by anything that does not send it (the presenter's previews, a plain page) keeps its bar.

The browser half uses test_htmlit_host_toolbar_browser.py's host page and fixtures, so it skips where that module skips.
"""
from __future__ import annotations

import os

import pytest

from scripts.html_it_kit_patches import host_toolbar
from tests.unit import test_htmlit_host_toolbar_browser as hostmod
from tests.unit.test_htmlit_host_toolbar_browser import _host, browser, context, server  # noqa: F401  (fixtures)

needs_browser = pytest.mark.skipif(
    not (hostmod.CDP or os.environ.get("CI")),
    reason="browser checks run only on the shared browser (SHARED_BROWSER_CDP) or in CI",
)


def test_the_patch_takes_toolbar_false_only_from_the_parent_on_its_own_origin():
    new = host_toolbar.NEW
    line = next(l for l in new.splitlines() if "d.cmd === 'toolbar'" in l)
    assert "ev.origin === location.origin" in line
    assert "d.value === false" in line
    assert line.strip().startswith("else if(") and line.strip().endswith("hideToolbar();")
    assert "function hideToolbar(){" in new
    assert "edit:" not in new


def _toolbar_shown(deck) -> bool:
    return deck.evaluate("getComputedStyle(document.querySelector('.toolbar')).display !== 'none'")


@needs_browser
@pytest.mark.network
def test_toolbar_false_hides_the_deck_s_bar_and_the_host_bar_still_works(server, context):  # noqa: F811
    page, deck = _host(server, context)
    assert _toolbar_shown(deck)

    page.evaluate("window.__cmd({cmd: 'toolbar', value: false})")
    deck.wait_for_function("getComputedStyle(document.querySelector('.toolbar')).display === 'none'")

    # the host's bar still presses the hidden buttons, and the deck's keys still work
    page.evaluate("window.__cmd({cmd: 'theme'})")
    page.wait_for_function("() => window.__state && window.__state.theme === 'dark'")
    page.evaluate("window.__cmd({cmd: 'notes'})")
    page.wait_for_function("() => window.__state && window.__state.notes === true")
    before = deck.evaluate("location.hash")
    deck.evaluate("window.focus()")
    page.keyboard.press("ArrowDown")
    deck.wait_for_function("(h) => location.hash !== h", arg=before)
    assert not _toolbar_shown(deck)


@needs_browser
@pytest.mark.network
def test_only_false_from_the_parent_hides_the_bar(server, context):  # noqa: F811
    page, deck = _host(server, context)
    page.evaluate("window.__cmd({cmd: 'toolbar', value: true})")
    page.evaluate("window.__cmd({cmd: 'toolbar', value: 'false'})")
    page.evaluate("window.__cmd({cmd: 'toolbar'})")
    deck.evaluate("window.postMessage({type: 'htmlit:host-cmd', cmd: 'toolbar', value: false}, '*')")
    page.evaluate("window.__cmd({cmd: 'state'})")      # a round trip, so every message above has landed
    page.wait_for_timeout(200)
    assert _toolbar_shown(deck)
