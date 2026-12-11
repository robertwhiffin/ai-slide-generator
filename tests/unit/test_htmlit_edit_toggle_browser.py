"""The Edit toggle (Task 12b, Morgan 2026-12-11), deck side, in a real browser: with Edit off the deck's own
interactions work in the editor; with Edit on typing and box moves work as Tasks 8 and 9 built them.

What is pinned (TASK-12b-edit-toggle.md rules 2, 3, 4 and 8; task-12b-constraints.md "Deck side" items 1-3):

* One switch, ``{type:'htmlit:host-cmd', cmd:'edit', value:boolean}``, heard by both text_edit.py and box_layout.py
  (from ``window.parent`` only, on the deck's own origin, html-it's host command type, a boolean value), each calling
  its own setOn: refused before the host's ``state`` ask and while builds are on.
* With no ``edit`` (Tellr's frame sends none until the person presses Edit), and with ``edit:false`` after
  ``edit:true``: ``<html>`` carries neither ``tellr-text-on`` nor ``tellr-layout-on``, ``<body>`` no ``tellr-edit-on``;
  no element is marked, outlined, made editable or given a move cursor, and no handle shows. A click on a
  ``data-inspect`` card opens its detail panel (html-it's own inspect interaction), a click on a card advances the deck
  (builds off: to the next topic), a click on the card's text advances it too and starts no typing, a simulate control
  switches, the Right key moves the deck, and a wheel is reported to the host.
* With ``edit:true``: the same click on the card selects it (its resize handle shows, the deck stays), and a click on
  its text starts typing (``contenteditable="plaintext-only"``, ``htmlit:typing on``).
* ``tellrEdit`` in html-it's host-state report (edit_state.py) is ``document.body.classList.contains('tellr-edit-on')``,
  and the class is true while either patch is on. The body-class observer html-it already has reports each change
  without a state ask, so ``edit:true`` and builds turning on (which turns editing off) both arrive as reports.
* A deck alone, or framed as an ``?embed=1`` preview, never turns editing on (rule 8: exports and previews carry the
  patches inactive).

Fixture facts (each asserted where used): the demo deck's ``one-decision`` topic has four ``data-inspect`` cards, which
are ``<button>``s (so Task 9 never counts them as boxes, and Task 8 never types in them); ``context`` opens the
``[data-detail-panel="context"]`` panel and sets html-it's ``interaction`` to ``{type:'inspect', id:'context'}``. The
big picture's signal card (``big-picture/1.0.1``) is a box whose value ``.v`` is typed text (Task 9's fixture). The
``phases`` topic has ``data-simulate="phase"`` buttons.

GAP RULING (test author, flagged in the report): the brief's browser bullet says "with Edit on, the same click selects
the card". A ``data-inspect`` card is a ``<button>``, which Task 9 excludes from boxes, and rule 3 says Edit on works
"exactly as Tasks 8 and 9 built them", so with Edit on an inspect card still opens its detail (probed on the built
deck). The select half is therefore pinned on the click that advances with Edit off: the big picture's signal card.
Edit-on behaviour on an inspect card is not pinned here.

Same rules as test_htmlit_box_layout_browser.py, whose host page, server and helpers this file uses: the module skips
unless ``SHARED_BROWSER_CDP`` (attach to the shared headless browser, one new context per test, closed after it) or
``CI`` is set; the deck is a real built deck served by Tellr's own routes through the real
``SecurityHeadersMiddleware``; every CSP violation and every page error in a test's context fails that test.

SABOTAGE (for the reviewer):
  - a patch that ignores 'edit' (only text-edit / layout-edit)    -> "edit true turns on both" RED.
  - only one patch hears 'edit'                                    -> "both patches" RED.
  - set tellr-edit-on from one root class, or never clear it       -> "follows either patch" RED.
  - tellrEdit not in the report, or named edit                     -> every tellrEdit check RED.
  - accept edit with builds on, before state, or a non-boolean     -> the refusal tests RED.
  - an editing listener that acts with editing off                 -> the Edit-off interaction tests RED.
"""
from __future__ import annotations

import os

import pytest

from tests.unit.test_htmlit_box_layout_browser import (
    BP,
    CARD,
    CARD_ID,
    CARD_VALUE,
    FRAME_NAME,
    SESSION,
    _at,
    _corner_hits_the_slide,
    _goto,
    _handle,
    _handle_shown,
    _host,
    _path_of,
    _posted,
    _round_trip,
    _settle,
    _where,
    context,  # noqa: F401  (fixture)
    frame_query,  # noqa: F401  (fixture)
    server,  # noqa: F401  (fixture)
)
from tests.unit.test_htmlit_browser import browser  # noqa: F401  (fixture)
from tests.unit.test_htmlit_host_nav_browser import _count_wheels_seen, _wheel_over

CDP = os.environ.get("SHARED_BROWSER_CDP")
pytestmark = [
    pytest.mark.network,
    pytest.mark.skipif(
        not (CDP or os.environ.get("CI")),
        reason="browser checks run only on the shared browser (SHARED_BROWSER_CDP) or in CI",
    ),
]

INSPECT_TOPIC = "one-decision"
INSPECT = f'section[data-slide-id="{INSPECT_TOPIC}"] [data-inspect="context"]'
INSPECT_PANEL = f'section[data-slide-id="{INSPECT_TOPIC}"] [data-detail-panel="context"]'
SIM_TOPIC = "phases"
SIM_OFF = f'section[data-slide-id="{SIM_TOPIC}"] [data-simulate="phase"][data-simulate-value="automate"]'
TYPING_ON = {"type": "htmlit:typing", "version": 1, "on": True}


# --- helpers ---------------------------------------------------------------------------------------------------------


def _classes(deck) -> dict:
    return deck.evaluate(
        "() => ({text: document.documentElement.classList.contains('tellr-text-on'),"
        " layout: document.documentElement.classList.contains('tellr-layout-on'),"
        " edit: document.body.classList.contains('tellr-edit-on')})")


OFF = {"text": False, "layout": False, "edit": False}
ON = {"text": True, "layout": True, "edit": True}


def _states(page) -> list:
    return _posted(page, "htmlit:host-state")


def _last_state(page) -> dict:
    states = _states(page)
    assert states, "the deck reported its state"
    return states[-1]


def _send(page, message: str) -> None:
    page.evaluate(f"window.__cmd({message})")


def _edit(page, deck, value: bool) -> None:
    """Send the one switch and wait for both patches to follow it."""
    _send(page, "{cmd: 'edit', value: %s}" % ("true" if value else "false"))
    want = "true" if value else "false"
    deck.wait_for_function(
        "() => document.documentElement.classList.contains('tellr-text-on') === %s"
        " && document.documentElement.classList.contains('tellr-layout-on') === %s" % (want, want))


def _wait_report(page, count: int, key: str, value) -> dict:
    """Wait for a host-state after the first ``count`` whose ``key`` is ``value``, with no state ask."""
    page.wait_for_function(
        "([n, k, v]) => window.__log.filter(function (m) { return m.type === 'htmlit:host-state'; })"
        ".slice(n).some(function (m) { return m[k] === v; })", arg=[count, key, value])
    return [m for m in _states(page)[count:] if m.get(key) == value][0]


def _inert(deck) -> dict:
    """What editing leaves on the page: marks, editable elements, a handle, and the hover look of a card and its text."""
    return deck.evaluate(
        "([card, text]) => ({marked: document.querySelectorAll('[data-tellr-text], [data-tellr-box]').length,"
        " editable: document.querySelectorAll('[contenteditable]').length,"
        " handle: document.querySelectorAll('.tellr-layout-handle').length,"
        " cardCursor: getComputedStyle(document.querySelector(card)).cursor,"
        " textCursor: getComputedStyle(document.querySelector(text)).cursor})", [CARD, CARD_VALUE])


def _inspect_open(deck) -> dict:
    return deck.evaluate(
        "([card, panel]) => { var p = document.querySelector(panel), cs = getComputedStyle(p);"
        " return {expanded: document.querySelector(card).getAttribute('aria-expanded'),"
        " panelOn: p.classList.contains('on'), visible: cs.visibility === 'visible' && Number(cs.opacity) > 0,"
        " interaction: HTMLIT_DECK.getState().interaction}; }", [INSPECT, INSPECT_PANEL])


INSPECT_CLOSED = {"expanded": "false", "panelOn": False, "visible": False, "interaction": None}
INSPECT_OPENED = {"expanded": "true", "panelOn": True, "visible": True,
                  "interaction": {"type": "inspect", "id": "context"}}


def _deck_s_own_interactions_work(page, deck) -> None:
    """Rule 2: with editing off, every click, key and wheel reaches html-it as in Present."""
    assert _classes(deck) == OFF
    # an inspect card opens its detail
    _goto(page, deck, INSPECT_TOPIC)
    _settle(deck)
    assert deck.evaluate("(s) => document.querySelector(s).tagName", INSPECT) == "BUTTON", "fixture drift"
    assert _inspect_open(deck) == INSPECT_CLOSED, "fixture drift: the detail starts closed"
    page.mouse.click(*_at(page, deck, INSPECT, "center"))
    deck.wait_for_function("(s) => document.querySelector(s).getAttribute('aria-expanded') === 'true'", arg=INSPECT)
    _settle(deck)
    assert _inspect_open(deck) == INSPECT_OPENED

    # a simulate control switches
    _goto(page, deck, SIM_TOPIC)
    _settle(deck)
    assert deck.evaluate("(s) => document.querySelector(s).getAttribute('aria-pressed')", SIM_OFF) == "false"
    page.mouse.click(*_at(page, deck, SIM_OFF, "center"))
    deck.wait_for_function("(s) => document.querySelector(s).getAttribute('aria-pressed') === 'true'", arg=SIM_OFF)

    # a click on a card advances the deck, and so does a click on the card's text, which starts no typing
    for target in (CARD, CARD_VALUE):
        _goto(page, deck, "big-picture")
        _settle(deck)
        at = _where(deck)
        assert at[1] == "big-picture" and at[3] is True, f"builds off: the topic shows settled: {at}"
        page.mouse.move(*_at(page, deck, target, "center"))
        page.wait_for_timeout(150)
        look = _inert(deck)
        assert look == {"marked": 0, "editable": 0, "handle": 0, "cardCursor": look["cardCursor"],
                        "textCursor": look["textCursor"]}, look
        assert look["cardCursor"] != "move" and look["textCursor"] != "text", look
        hovered = deck.evaluate("(s) => getComputedStyle(document.querySelector(s)).outlineStyle", target)
        assert hovered == "none", f"no hover outline on {target}"
        page.mouse.click(*_at(page, deck, target, "center"))
        deck.wait_for_function("(n) => HTMLIT_DECK.getState().topic === n", arg=at[0] + 1)
        assert deck.evaluate("document.querySelectorAll('[contenteditable]').length") == 0
    _round_trip(page)
    assert [m for m in page.evaluate("window.__log") if m.get("type") in ("htmlit:typing", "htmlit:text-edit",
                                                                           "htmlit:layout-edit")] == []

    # the Right key moves the deck, and a wheel over it is reported to the host
    _goto(page, deck, "big-picture")
    _settle(deck)
    at = _where(deck)
    page.keyboard.press("ArrowRight")
    deck.wait_for_function("(n) => HTMLIT_DECK.getState().topic === n", arg=at[0] + 1)
    _count_wheels_seen(deck)
    wheels = len(_posted(page, "htmlit:wheel"))
    _wheel_over(page, page.frame_locator(f'iframe[name="{FRAME_NAME}"]').locator(".deck"), 120, seen_in=deck)
    page.wait_for_function("(n) => window.__log.filter(function (m) { return m.type === 'htmlit:wheel'; }).length > n",
                           arg=wheels)
    assert _classes(deck) == OFF


# --- Edit off -------------------------------------------------------------------------------------------------------


def test_with_no_edit_command_the_deck_s_own_clicks_keys_and_wheel_work(server, context):
    """Tellr's frame sends no edit command until the person presses Edit: the deck behaves as in Present."""
    page, deck = _host(server, context)
    assert _classes(deck) == OFF
    state = _last_state(page)
    assert state.get("tellrEdit") is False, f"the report carries tellrEdit, false: {state}"
    assert state.get("edit") is False, "html-it's own edit field is kept as it was"
    _deck_s_own_interactions_work(page, deck)


def test_edit_false_after_edit_true_gives_the_deck_s_own_interactions_back(server, context):
    page, deck = _host(server, context)
    _goto(page, deck, "big-picture")
    _settle(deck)
    _edit(page, deck, True)
    assert _classes(deck) == ON
    _edit(page, deck, False)
    assert _classes(deck) == OFF
    _deck_s_own_interactions_work(page, deck)


# --- Edit on --------------------------------------------------------------------------------------------------------


def test_edit_true_turns_on_both_patches_the_same_click_on_a_card_selects_it_and_its_text_types(server, context):
    page, deck = _host(server, context)
    _goto(page, deck, "big-picture")
    _settle(deck)
    at = _where(deck)

    # control, Edit off: a click on the card advances the deck
    page.mouse.click(*_at(page, deck, CARD))
    deck.wait_for_function("(n) => HTMLIT_DECK.getState().topic === n", arg=at[0] + 1)
    _goto(page, deck, "big-picture")
    _settle(deck)

    _edit(page, deck, True)
    assert _classes(deck) == ON
    # Edit on: the same click selects the card (its handle shows) and the deck stays
    assert _corner_hits_the_slide(deck, CARD)
    page.mouse.click(*_at(page, deck, CARD))
    deck.wait_for_function("() => !!document.querySelector('.tellr-layout-handle')")
    handle = _handle(deck, CARD)
    assert handle is not None and handle["inSection"] is False and _handle_shown(deck)
    _round_trip(page)
    assert _where(deck) == at, "the click selected the card and never reached the deck"
    assert _posted(page, "htmlit:layout-edit") == []

    # and a click on its text starts typing
    page.mouse.click(*_at(page, deck, CARD_VALUE, "center"))
    deck.wait_for_function("(s) => document.querySelector(s).getAttribute('contenteditable') === 'plaintext-only'",
                           arg=CARD_VALUE)
    page.wait_for_function("() => window.__log.some(function (m) { return m.type === 'htmlit:typing'; })")
    assert _posted(page, "htmlit:typing") == [TYPING_ON]
    assert _where(deck) == at
    page.keyboard.press("Escape")


def test_edit_true_marks_the_topic_as_text_edit_and_layout_edit_do(server, context):
    """``edit:true`` is the two Task 8 and 9 switches at once: the same marks as ``text-edit`` plus ``layout-edit``."""
    page, deck = _host(server, context)
    _goto(page, deck, "big-picture")
    _settle(deck)
    marks = ("() => ({text: Array.prototype.map.call(document.querySelectorAll('[data-tellr-text]'),"
             " function (e) { return e.getAttribute('data-tellr-text'); }).sort(),"
             " boxes: document.querySelectorAll('[data-tellr-box]').length})")
    _send(page, "{cmd: 'text-edit', value: true}")
    _send(page, "{cmd: 'layout-edit', value: true}")
    deck.wait_for_function("() => document.documentElement.classList.contains('tellr-layout-on')")
    by_two = deck.evaluate(marks)
    assert by_two["text"] and by_two["boxes"] > 0, by_two
    _send(page, "{cmd: 'text-edit', value: false}")
    _send(page, "{cmd: 'layout-edit', value: false}")
    deck.wait_for_function("() => !document.documentElement.classList.contains('tellr-layout-on')")
    assert deck.evaluate(marks) == {"text": [], "boxes": 0}
    _edit(page, deck, True)
    assert deck.evaluate(marks) == by_two
    assert deck.evaluate(f"document.querySelector('[data-tellr-text=\"{CARD_ID}.0.1\"]') !== null")


# --- the report ------------------------------------------------------------------------------------------------------


def test_tellr_edit_follows_edit_without_a_state_ask_and_goes_false_when_builds_turn_on(server, context):
    page, deck = _host(server, context)
    _goto(page, deck, "big-picture")
    _settle(deck)
    assert _last_state(page)["tellrEdit"] is False

    count = len(_states(page))
    _edit(page, deck, True)
    report = _wait_report(page, count, "tellrEdit", True)
    assert report["builds"] is False and report["edit"] is False, report
    assert _classes(deck) == ON

    count = len(_states(page))
    _edit(page, deck, False)
    _wait_report(page, count, "tellrEdit", False)
    assert _classes(deck) == OFF

    # builds turning on turns editing off in the deck, and the report says so
    _edit(page, deck, True)
    _round_trip(page)
    assert _last_state(page)["tellrEdit"] is True
    count = len(_states(page))
    _send(page, "{cmd: 'builds', value: true}")
    deck.wait_for_function("() => !document.body.classList.contains('builds-off')")
    deck.wait_for_function("() => !document.body.classList.contains('tellr-edit-on')")
    page.wait_for_function(
        "(n) => window.__log.filter(function (m) { return m.type === 'htmlit:host-state'; }).slice(n).some("
        "function (m) { return m.builds === true && m.tellrEdit === false; })", arg=count)
    assert _classes(deck) == OFF
    _round_trip(page)
    last = _last_state(page)
    assert last["builds"] is True and last["tellrEdit"] is False, last


def test_tellr_edit_is_true_while_either_patch_is_on(server, context):
    """The body class is ``tellr-text-on || tellr-layout-on``, set by each patch's setOn, on and off."""
    page, deck = _host(server, context)
    _goto(page, deck, "big-picture")
    _settle(deck)
    steps = [
        ("{cmd: 'text-edit', value: true}", {"text": True, "layout": False, "edit": True}),
        ("{cmd: 'layout-edit', value: true}", {"text": True, "layout": True, "edit": True}),
        ("{cmd: 'text-edit', value: false}", {"text": False, "layout": True, "edit": True}),
        ("{cmd: 'layout-edit', value: false}", {"text": False, "layout": False, "edit": False}),
        ("{cmd: 'layout-edit', value: true}", {"text": False, "layout": True, "edit": True}),
        ("{cmd: 'edit', value: false}", {"text": False, "layout": False, "edit": False}),
    ]
    for message, want in steps:
        _send(page, message)
        _round_trip(page)
        assert _classes(deck) == want, message
        assert _last_state(page)["tellrEdit"] is want["edit"], message


# --- refusals --------------------------------------------------------------------------------------------------------


def test_edit_true_on_a_deck_with_builds_on_is_refused(server, context):
    page, deck = _host(server, context, "?builds=on")
    assert deck.evaluate("document.body.classList.contains('builds-off')") is False, "this frame has builds on"
    _goto(page, deck, "big-picture")
    _settle(deck)
    _send(page, "{cmd: 'edit', value: true}")
    _round_trip(page)
    assert _classes(deck) == OFF
    assert _last_state(page)["tellrEdit"] is False
    # control: builds off, and the same command is heard
    _send(page, "{cmd: 'builds', value: false}")
    deck.wait_for_function("() => document.body.classList.contains('builds-off')")
    _edit(page, deck, True)
    _round_trip(page)
    assert _last_state(page)["tellrEdit"] is True


def test_edit_true_before_the_host_asks_is_refused(server, context):
    page, deck = _host(server, context, "?ask=0", answered=False)
    _send(page, "{cmd: 'edit', value: true}")
    page.wait_for_timeout(300)
    assert _classes(deck) == OFF
    _send(page, "{cmd: 'state'}")
    page.wait_for_function("() => window.__log.some(function (m) { return m.type === 'htmlit:host-state'; })")
    assert _classes(deck) == OFF
    assert _last_state(page)["tellrEdit"] is False
    # control: once asked, it is heard
    _edit(page, deck, True)


def test_an_edit_command_from_another_window_of_another_type_or_not_a_boolean_changes_nothing(server, context):
    page, deck = _host(server, context)
    _goto(page, deck, "big-picture")
    _settle(deck)
    # the deck's own window posting to itself
    deck.evaluate("() => window.postMessage({type: 'htmlit:host-cmd', cmd: 'edit', value: true}, '*')")
    # a sibling frame on the host's origin
    assert page.evaluate(
        "() => { var s = document.createElement('iframe'); s.id = 'mk-sibling'; document.body.appendChild(s);"
        " var w = s.contentWindow, sc = w.document.createElement('script');"
        " sc.textContent = \"parent.document.querySelector('iframe[name=" + FRAME_NAME + "]').contentWindow"
        ".postMessage({type: 'htmlit:host-cmd', cmd: 'edit', value: true}, '*'); window.__posted = true;\";"
        " w.document.body.appendChild(sc); return w.__posted === true; }") is True
    # the parent, with another type, and with values that are not booleans
    _send(page, "{type: 'mk-other', cmd: 'edit', value: true}")
    for bad in ("'true'", "1", "null", "{}"):
        _send(page, "{cmd: 'edit', value: %s}" % bad)
    _send(page, "{cmd: 'edit'}")
    _send(page, "{cmd: 'Edit', value: true}")
    _round_trip(page)
    page.wait_for_timeout(200)
    assert _classes(deck) == OFF
    assert _last_state(page)["tellrEdit"] is False
    # control: the real command is heard
    _edit(page, deck, True)


def test_a_deck_alone_or_as_a_preview_never_turns_editing_on(server, context):
    alone = context.new_page()
    alone.goto(server + f"/api/sessions/{SESSION}/htmlit/deck.html?v=1&builds=off", wait_until="domcontentloaded")
    alone.wait_for_function("() => !!window.HTMLIT_DECK")
    alone.evaluate("() => { window.postMessage({type: 'htmlit:host-cmd', cmd: 'state'}, '*');"
                   " window.postMessage({type: 'htmlit:host-cmd', cmd: 'edit', value: true}, '*'); }")
    alone.wait_for_timeout(300)
    assert _classes(alone) == OFF

    page, deck = _host(server, context, "?embed=1", answered=False)
    assert deck.evaluate("document.documentElement.classList.contains('embed')")
    _send(page, "{cmd: 'state'}")
    _send(page, "{cmd: 'edit', value: true}")
    page.wait_for_timeout(400)
    assert _classes(deck) == OFF
    assert [m for m in page.evaluate("window.__log") if m.get("tellrEdit") is True] == []
    assert deck.evaluate("document.querySelectorAll('[data-tellr-text], [data-tellr-box], .tellr-layout-handle').length") == 0


def test_the_ids_and_fixture_facts_this_file_uses(server, context):
    page, deck = _host(server, context)
    facts = deck.evaluate(
        "([topic]) => { var sec = document.querySelector('section[data-slide-id=\"' + topic + '\"]');"
        " return Array.prototype.map.call(sec.querySelectorAll('[data-inspect]'), function (el) {"
        " return [el.tagName, el.dataset.inspect]; }); }", [INSPECT_TOPIC])
    assert facts == [["BUTTON", "context"], ["BUTTON", "control"], ["BUTTON", "cost"], ["BUTTON", "choice"]], facts
    assert deck.evaluate("(s) => document.querySelector(s).tagName", SIM_OFF) == "BUTTON"
    assert _path_of(deck, CARD) == CARD_ID
