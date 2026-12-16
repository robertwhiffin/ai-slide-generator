"""Undo and redo of hand edits on html-it slides (Task 16d), in a real browser: box_layout.py's and text_edit.py's kit
patches, grown.

What is pinned (task-16d-constraints.md rules 1 to 10 and 13; the brief's Task 16d items 1 to 3, approved by Morgan on
2026-12-11). Gestures and keys are real, trusted mouse and keyboard input through Playwright; the selection bar's and
the deck bar's buttons are the host's ``{cmd:'hand', op, value?}`` command, which is what Tellr's frame posts.
Everything is measured from the rendered page.

* Rule 1, the keys (#406's ``handCommand``): Meta or Ctrl held and Alt not held, the key compared lower-case: ``z`` is
  undo, ``z`` with Shift is redo, ``y`` with Ctrl is redo. Alt held, ⌘Y, and a bare or Shift-only ``z`` are not.
* Rule 2: with Edit on, builds off, no typing and no live drag or resize, undo and redo are the deck's even with
  nothing to undo: the key is stopped before html-it's own handler (it never reaches ``document``) and its default is
  prevented. With Edit off (and builds on, ``?embed=1``, the deck alone, ``file://``) the key is never acted on, never
  stopped, never prevented. While typing the deck does not act and the browser's own undo of the text works. During a
  live drag or resize the key is not acted on and not stopped.
* Rules 3 and 4: one undo and one redo stack per topic, in the deck document, kept across Edit off and on, builds on
  and off, and topic changes, empty whenever the document loads, no cap. One step per message the deck posts for a
  person's gesture (``htmlit:layout-edit`` / ``htmlit:layout-edits``: move, resize, a nudge burst, fill, border, front,
  back; ``htmlit:hand-edit``: add text box, add box, duplicate, delete, a typed commit in an added element;
  ``htmlit:text-edit``: a typed commit on built text, including one made by a topic change or Edit off). A gesture that
  posts nothing pushes nothing; a new step clears the topic's redo stack; an undo's or redo's own post, and a put-back
  command, push nothing.
* Rule 5: any ``{cmd:'layout'|'added'|'deleted'|'text'}`` the deck hears clears the undo AND redo stacks of the topic
  its id names, and no other topic's.
* Rule 6 (#406 C22): a step applies only to the state it left; when an item no longer shows the step's after (for a
  redo, its before), the topic's stacks are cleared and nothing is applied or posted.
* Rules 7 and 8: an undo posts ONE message of the step's type with every item's before and after swapped in the step's
  item order (a text edit: ``before`` the text shown after the step, ``text`` the step's before or ``""`` when that is
  html-it's own), and the rendered slide is back where it was before the step (position, size, fill, border, stacking,
  isolation, present or gone, visible text); a redo re-posts the original message exactly and the slide shows it again.
  A pending nudge burst is posted at once first (so it is the step undone; before a redo it empties the redo stack).
* Rule 9: the selection keeps its elements still on the topic and selectable (an element the step removed drops out),
  its arming unchanged; handles follow the restored geometry; ``htmlit:selection`` follows. An undo or redo never pages,
  never types, never changes topic.

The one oracle for rule 7's inverse, ``undo_of``, lives in test_htmlit_undo_roundtrip.py, which also pins that saving a
gesture and then its undo (and redo) through Tellr's routes leaves the story and every served context as before (rule
11).

PROBES (test author, on the shared headless browser, recorded in the report): a trusted ``Meta+z``, ``Control+z``,
``Meta+Shift+z``, ``Control+Shift+z``, ``Control+y``, ``Meta+y`` and ``Alt+Meta+z`` through Playwright reach the deck
frame's window keydown listeners with Edit on, ``isTrusted`` true, ``key`` lower-case ``z``/``y`` (``Z`` only when the
test names it), the modifier flags set; a listener added by ``context.add_init_script`` runs before every kit patch's,
so it reads ``defaultPrevented`` after the dispatch; while typing in built text ``Meta+z`` is the browser's own undo of
the typed characters (macOS editing command) and ``Control+z`` does nothing to the text. Posts to ``window.parent`` are
recorded by the host page's ``window.__log`` (test_htmlit_box_layout_browser.py).

GAP RULINGS (test author, flagged in the report):
  - "Stopped before html-it's own key handler" is checked as: the key never reaches a ``document`` capture listener the
    test adds after load (html-it's handlers are on ``document``; the kit patches' on ``window``).
  - The keys that are not undo or redo (Alt held, ⌘Y, bare ``z``) are pinned as not prevented and not stopped, as
    #406's ``handKey`` leaves them (it answers false, so the stage does not prevent them).
  - Rule 6's guard is reached by an outside change to a typed element's shown text (a stand-in for html-it or another
    script rewriting it): no Tellr path reaches it, because every host put-back clears the topic first (rule 5). Only
    the shown-text item is pinned; whether a layout, added or deleted item is compared from the DOM or the patch's own
    records is the implementer's.
  - Rule 5's clearing is pinned with put-backs that leave the state as it is (the same value, or another element of the
    topic), so rule 6's guard cannot be what stops the undo.
  - The rendered result is compared as a whole view of the topic's elements (rects within 0.6 screen px; computed fill,
    border, z-index, position, visibility, isolation, the delete marks and the text exact) with the pointer moved off
    the deck, so no hover look counts.
  - After a redo of an Add or a Duplicate the re-added element is not selected (rule 9 keeps the selection's own
    elements and adds none).
  - Several steps deep is 5 gestures of 5 kinds; "no cap" is 25 steps undone back to the start.

Same rules as test_htmlit_hand_layout_browser.py, whose host page, server and helpers this file uses: the module skips
unless ``SHARED_BROWSER_CDP`` (attach to the shared headless browser, one new context per test, closed after it) or
``CI`` is set; every CSP violation and page error in a test's context fails that test.

SABOTAGE (for the reviewer):
  - no undo, or no redo                                      -> every gesture row RED.
  - the undo posts the step's before but keeps the after     -> the posted-message checks RED.
  - an undo that reorders items                              -> the two-element and hand-edit rows RED.
  - a built text's undo posts its before even when it is old -> the first-edit row RED ("" expected).
  - the key only with a selection, or not prevented          -> "nothing to undo is consumed" RED.
  - the key acted on with Edit off, while typing, in a drag  -> those tests RED.
  - Ctrl+Y missing, or ⌘Y / Alt accepted                     -> the key tables RED.
  - one stack for the deck                                    -> the per-topic test RED.
  - redo kept after a new gesture                            -> the redo-cleared test RED.
  - a put-back that leaves the history, or clears every topic -> the put-back table RED.
  - no C22 guard                                             -> the guard tests RED.
  - the pending nudge not flushed first                       -> the nudge tests RED.
  - history in sessionStorage, or kept across a reload        -> the reload test RED.
  - a cap                                                     -> the 25-step test RED.
"""
from __future__ import annotations

import os
import time

import pytest

from tests.unit.test_htmlit_add_elements_browser import (
    NEW_BOX,
    NEW_TEXT,
    TEXT_SIZE,
    _clear_typing,
    _place,
    _start_typing,
)
from tests.unit.test_htmlit_box_layout_browser import (
    CARD,
    CARD_ID,
    FRAME_NAME,
    SESSION,
    _at,
    _goto,
    _host,
    _round_trip,
    _settle,
    _where,
    context,  # noqa: F401  (fixture)
    frame_query,  # noqa: F401  (fixture)
    server,  # noqa: F401  (fixture)
)
from tests.unit.test_htmlit_browser import browser  # noqa: F401  (fixture)
from tests.unit.test_htmlit_hand_layout_browser import (
    GOAL,
    ROW,
    ROW2,
    ROW2_ID,
    ROW3,
    ROW3_ID,
    ROW_ID,
    ROW_TEXT,
    ROW_TEXT_ID,
    _arm,
    _assert_handles_on,
    _click,
    _drag,
    _edit_off,
    _edit_on,
    _editable,
    _handle_point,
    _handles,
    _open,
    _own_point,
    _text_point,
)
from tests.unit.test_htmlit_selection_bar_browser import (
    GREEN,
    GREEN_RGB,
    HAND_EDIT,
    INTRO_SEC,
    NAVY,
    RED,
    RED_RGB,
    ROW3_TEXT,
    ROW3_TEXT_ID,
    _copy_sel,
    _hand,
    _sel_ids,
    _selections,
)
from tests.unit.test_htmlit_undo_roundtrip import undo_of

CDP = os.environ.get("SHARED_BROWSER_CDP")
pytestmark = [
    pytest.mark.network,
    pytest.mark.skipif(
        not (CDP or os.environ.get("CI")),
        reason="browser checks run only on the shared browser (SHARED_BROWSER_CDP) or in CI",
    ),
]

LAYOUT_EDIT, LAYOUT_EDITS, TEXT_EDIT = "htmlit:layout-edit", "htmlit:layout-edits", "htmlit:text-edit"
EDIT_TYPES = [LAYOUT_EDIT, LAYOUT_EDITS, HAND_EDIT, TEXT_EDIT]
OWN = "Cause in minutes"                     # ROW_TEXT as html-it built it
H1, H2 = _copy_sel("intro/h1"), _copy_sel("intro/h2")
H1_PART = H1 + " > .qt"                      # a copy of ROW: its "Cause in minutes" part
UNDO, REDO = "Meta+z", "Meta+Shift+z"
VIEW = [INTRO_SEC, GOAL, ROW, ROW2, ROW3, ROW_TEXT, ROW3_TEXT, H1, H1_PART, H2]
BP_VIEW = ['section[data-slide-id="big-picture"]', CARD]

# Runs in every document of the context before any of the deck's own scripts, so its window capture listener is the
# first: it keeps each keydown, and the test reads defaultPrevented (and the mark a document listener sets) afterwards.
EARLY = ("(() => { window.__kd = []; window.addEventListener('keydown', function (e) { window.__kd.push(e); }, true);"
         " })()")
_RECORD_DOC = ("() => { document.addEventListener('keydown', function (e) { e.__tellrDoc = true; }, true); }")


# --- helpers ---------------------------------------------------------------------------------------------------------


def _kopen(server, context, topic: str, params: str = "", *, edit: bool = True):
    """``_open`` with the early key recorder in every document and a ``document`` listener that marks what reaches
    html-it's own handlers."""
    context.add_init_script(EARLY)
    page, deck = _open(server, context, topic, params, edit=edit)
    deck.evaluate(_RECORD_DOC)
    return page, deck


def _key(target) -> dict:
    """The last keydown that was not a modifier alone: its key, whether it was prevented, whether it reached
    ``document``."""
    return target.evaluate(
        "() => { var l = window.__kd.filter(function (e) { return !/^(Meta|Control|Shift|Alt)$/.test(e.key); });"
        " var e = l[l.length - 1]; return e ? {key: e.key, trusted: e.isTrusted, prevented: e.defaultPrevented,"
        " reached: !!e.__tellrDoc} : null; }")


def _press(page, deck, key: str) -> dict:
    n = deck.evaluate("window.__kd.length")
    page.keyboard.press(key)
    deck.wait_for_function("(n) => window.__kd.length > n", arg=n)
    got = _key(deck)
    assert got and got["trusted"], got
    return got


def _consumed(got: dict) -> None:
    assert got["prevented"] and not got["reached"], f"rule 2: the deck's key, stopped and prevented: {got}"


def _untouched(got: dict) -> None:
    assert not got["prevented"] and got["reached"], f"not the deck's: neither stopped nor prevented: {got}"


def _edits(page) -> list:
    return page.evaluate("(ts) => window.__log.filter(function (m) { return ts.indexOf(m.type) >= 0; })", EDIT_TYPES)


def _wait_edits(page, n: int, timeout: int = 4000) -> list:
    page.wait_for_function("([ts, n]) => window.__log.filter(function (m) { return ts.indexOf(m.type) >= 0; })"
                           ".length >= n", arg=[EDIT_TYPES, n], timeout=timeout)
    return _edits(page)


def _quiet(page, n: int) -> None:
    """Nothing more than ``n`` edit posts, once every message sent before has landed."""
    _round_trip(page)
    got = _edits(page)
    assert len(got) == n, f"expected {n} edit posts, got {len(got)}: {got[n:]}"


def _rest(page, deck) -> None:
    """The pointer off the deck (no hover look), then every finite transition done."""
    page.mouse.move(1395, 855)
    _settle(deck)


_VIEW_JS = (
    "(sels) => { var out = {}; sels.forEach(function (s) { var el = document.querySelector(s);"
    " if (!el) { out[s] = null; return; } var cs = getComputedStyle(el), r = el.getBoundingClientRect();"
    " out[s] = {n: document.querySelectorAll(s).length, left: r.left, top: r.top, w: r.width, h: r.height,"
    " bg: cs.backgroundColor, bs: cs.borderTopStyle, bc: cs.borderTopColor, bw: cs.borderTopWidth, z: cs.zIndex,"
    " pos: cs.position, vis: cs.visibility, iso: cs.isolation, deleted: el.hasAttribute('data-tellr-deleted'),"
    " hidden: el.getAttribute('aria-hidden'), text: el.textContent.replace(/\\s+/g, ' ').trim()}; }); return out; }")
_RECT = ("left", "top", "w", "h")


def _view(page, deck, sels=VIEW) -> dict:
    _rest(page, deck)
    return deck.evaluate(_VIEW_JS, list(sels))


def _diff(a: dict, b: dict, tol: float = 0.6) -> list:
    out = []
    for s in a:
        if (a[s] is None) != (b[s] is None):
            out.append(f"{s}: {'gone' if a[s] is None else 'present'} vs {'gone' if b[s] is None else 'present'}")
            continue
        if a[s] is None:
            continue
        for k in a[s]:
            same = abs(a[s][k] - b[s][k]) <= tol if k in _RECT else a[s][k] == b[s][k]
            if not same:
                out.append(f"{s} {k}: {a[s][k]!r} vs {b[s][k]!r}")
    return out


def _assert_view(page, deck, want: dict, what: str) -> None:
    got = _view(page, deck, list(want))
    diff = _diff(got, want)
    assert not diff, f"{what}: the slide is not as it was: {diff}"


def _reload(page, deck) -> None:
    """Load the deck's document again in Tellr's frame (as the frame does for a version that is not its own save)."""
    deck.evaluate("() => { window.__old = true; }")
    n = page.evaluate("window.__log.filter(function (m) { return m.type === 'htmlit:host-state'; }).length")
    page.evaluate("(name) => { var f = document.querySelector('iframe[name=\"' + name + '\"]'); f.src = f.src; }",
                  FRAME_NAME)
    deadline = time.monotonic() + 15
    while True:
        try:
            if deck.evaluate("() => !window.__old && !!window.HTMLIT_DECK"):
                break
        except Exception:   # the old document went while it was asked
            pass
        if time.monotonic() > deadline:
            pytest.fail("the deck did not load again")
        page.wait_for_timeout(50)
    page.wait_for_function("(n) => window.__log.filter(function (m) { return m.type === 'htmlit:host-state'; })"
                           ".length > n", arg=n)
    deck.evaluate(_RECORD_DOC)


def _type_end(page, deck, selector: str, text: str) -> None:
    _start_typing(page, deck, selector)
    page.keyboard.press("End")
    page.keyboard.type(text)
    page.keyboard.press("Enter")


# --- the gestures (rule 4), each from a fresh intro -----------------------------------------------------------------


def _g_move(page, deck):
    _drag(page, _own_point(page, deck, ROW), (30, 12), keys=("Alt",))


def _g_resize(page, deck):
    _arm(page, deck, ROW)
    _drag(page, _handle_point(page, deck, "se"), (40, 10), keys=("Alt",))


def _g_nudge(page, deck):
    _arm(page, deck, ROW)
    for key in ("ArrowRight", "ArrowRight", "Shift+ArrowDown", "ArrowRight"):
        page.keyboard.press(key)


def _g_fill(page, deck):
    _arm(page, deck, ROW)
    _hand(page, "fill", RED)


def _g_fill_two(page, deck):
    _arm(page, deck, ROW2)
    _click(page, _own_point(page, deck, ROW), ("Shift",))
    _hand(page, "fill", GREEN)


def _g_border(page, deck):
    _arm(page, deck, ROW)
    _hand(page, "border", NAVY)


def _g_front(page, deck):
    _arm(page, deck, ROW)
    _hand(page, "front")


def _g_back(page, deck):
    _arm(page, deck, ROW)
    _hand(page, "back")


def _g_add_text(page, deck):
    _hand(page, "add-text")


def _g_add_box(page, deck):
    _hand(page, "add-box")


def _g_duplicate(page, deck):
    _arm(page, deck, ROW)
    _hand(page, "duplicate")


def _g_delete(page, deck):
    _arm(page, deck, ROW)
    page.keyboard.press("Delete")


def _s_duplicate(page, deck):
    _g_duplicate(page, deck)


def _g_delete_copy(page, deck):
    page.keyboard.press("Delete")   # the selection is the copy, armed


def _s_add_text(page, deck):
    _hand(page, "add-text")


def _g_type_text_box(page, deck):
    page.keyboard.press("Escape")
    _type_end(page, deck, H1, " MK")


def _g_type_copy_part(page, deck):
    page.keyboard.press("Escape")
    _type_end(page, deck, H1_PART, " MK")


def _g_type_built(page, deck):
    _type_end(page, deck, ROW_TEXT, " MK")


def _g_type_built_again(page, deck):
    _type_end(page, deck, ROW_TEXT, " two")


def _g_type_built_cleared(page, deck):
    _start_typing(page, deck, ROW_TEXT)
    _clear_typing(page, deck, ROW_TEXT)
    page.keyboard.press("Enter")


# (label, the setup gesture or None, its posts, the gesture, the message type it posts)
GESTURES = [
    ("move", None, 0, _g_move, LAYOUT_EDIT),
    ("resize", None, 0, _g_resize, LAYOUT_EDIT),
    ("nudge-burst", None, 0, _g_nudge, LAYOUT_EDIT),
    ("fill", None, 0, _g_fill, LAYOUT_EDIT),
    ("fill-two", None, 0, _g_fill_two, LAYOUT_EDITS),
    ("border", None, 0, _g_border, LAYOUT_EDIT),
    ("front", None, 0, _g_front, LAYOUT_EDIT),
    ("back", None, 0, _g_back, LAYOUT_EDIT),
    ("add-text-box", None, 0, _g_add_text, HAND_EDIT),
    ("add-box", None, 0, _g_add_box, HAND_EDIT),
    ("duplicate", None, 0, _g_duplicate, HAND_EDIT),
    ("delete-built", None, 0, _g_delete, HAND_EDIT),
    ("delete-copy", _s_duplicate, 1, _g_delete_copy, HAND_EDIT),
    ("type-in-a-text-box", _s_add_text, 1, _g_type_text_box, HAND_EDIT),
    ("type-in-a-copy-part", _s_duplicate, 1, _g_type_copy_part, HAND_EDIT),
    ("type-built-first", None, 0, _g_type_built, TEXT_EDIT),
    ("type-built-later", _g_type_built, 1, _g_type_built_again, TEXT_EDIT),
    ("type-built-cleared", _g_type_built, 1, _g_type_built_cleared, TEXT_EDIT),
]


@pytest.mark.parametrize("label, setup, n_setup, gesture, kind", GESTURES, ids=[g[0] for g in GESTURES])
def test_undo_puts_the_slide_back_with_one_swapped_post_and_redo_puts_it_forward_with_the_original_post(
        label, setup, n_setup, gesture, kind, server, context):
    page, deck = _kopen(server, context, "intro")
    at = _where(deck)
    if setup:
        setup(page, deck)
        _wait_edits(page, n_setup)
        _quiet(page, n_setup)
    v0 = _view(page, deck)
    gesture(page, deck)
    post = _wait_edits(page, n_setup + 1)[n_setup]
    _quiet(page, n_setup + 1)
    assert post["type"] == kind, f"fixture drift: {label} posts {post}"
    v1 = _view(page, deck)
    assert _diff(v1, v0), f"fixture drift: {label} changes nothing on screen"
    # undo: one message, the step's own type, before and after swapped in the step's item order
    _consumed(_press(page, deck, UNDO))
    posts = _wait_edits(page, n_setup + 2)
    assert posts[n_setup + 1] == undo_of(post), f"{label}: the undo's post"
    _quiet(page, n_setup + 2)
    _assert_view(page, deck, v0, f"{label}, after the undo")
    assert _editable(deck) == 0, "an undo never types"
    # redo: the original message exactly, and the slide as after the gesture
    _consumed(_press(page, deck, REDO))
    posts = _wait_edits(page, n_setup + 3)
    assert posts[n_setup + 2] == post, f"{label}: the redo re-posts the original"
    _quiet(page, n_setup + 3)
    _assert_view(page, deck, v1, f"{label}, after the redo")
    # and once more each way: an undo's or redo's own post pushed no step
    _consumed(_press(page, deck, UNDO))
    assert _wait_edits(page, n_setup + 4)[n_setup + 3] == undo_of(post)
    _assert_view(page, deck, v0, f"{label}, after a second undo")
    assert _editable(deck) == 0 and _where(deck) == at, "an undo or redo never types or pages"


def test_the_exact_inverse_of_a_fill_a_first_typed_edit_and_an_add(server, context):
    """Rule 7 in literal values (the oracle aside): a fill's undo clears it, a first typed edit's undo posts ``""``
    (html-it's own text) and the slide shows html-it's text, an Add's undo posts both its entries back to null."""
    page, deck = _kopen(server, context, "intro")
    _g_fill(page, deck)
    assert _wait_edits(page, 1)[0] == {"type": LAYOUT_EDIT, "version": 1, "id": ROW_ID, "before": None,
                                       "styles": {"background-color": RED}}
    _consumed(_press(page, deck, UNDO))
    assert _wait_edits(page, 2)[1] == {"type": LAYOUT_EDIT, "version": 1, "id": ROW_ID,
                                       "before": {"background-color": RED}, "styles": None}
    _g_type_built(page, deck)
    typed = OWN + " MK"
    assert _wait_edits(page, 3)[2] == {"type": TEXT_EDIT, "version": 1, "id": ROW_TEXT_ID, "old": OWN, "before": OWN,
                                       "text": typed}
    _consumed(_press(page, deck, UNDO))
    assert _wait_edits(page, 4)[3] == {"type": TEXT_EDIT, "version": 1, "id": ROW_TEXT_ID, "old": OWN,
                                       "before": typed, "text": ""}
    assert deck.evaluate("(s) => document.querySelector(s).textContent", ROW_TEXT) == OWN
    styles = _place(deck, "intro", TEXT_SIZE)
    _hand(page, "add-text")
    assert _wait_edits(page, 5)[4] == {"type": HAND_EDIT, "version": 1,
                                       "layout": [{"id": "intro/h1", "before": None, "styles": styles}],
                                       "added": [{"id": "intro/h1", "before": None, "entry": NEW_TEXT}], "deleted": []}
    _consumed(_press(page, deck, UNDO))
    assert _wait_edits(page, 6)[5] == {"type": HAND_EDIT, "version": 1,
                                       "layout": [{"id": "intro/h1", "before": styles, "styles": None}],
                                       "added": [{"id": "intro/h1", "before": NEW_TEXT, "entry": None}], "deleted": []}
    assert deck.evaluate("(s) => !document.querySelector(s)", H1), "the text box is gone"
    _quiet(page, 6)


def test_a_redone_add_box_comes_back_as_the_same_empty_box_in_the_same_place(server, context):
    page, deck = _kopen(server, context, "intro")
    _hand(page, "add-box")
    [add] = _wait_edits(page, 1)
    assert add["added"] == [{"id": "intro/h1", "before": None, "entry": NEW_BOX}]
    v1 = _view(page, deck)
    _press(page, deck, UNDO)
    _wait_edits(page, 2)
    _press(page, deck, REDO)
    assert _wait_edits(page, 3)[2] == add
    _assert_view(page, deck, v1, "the redone box")
    assert deck.evaluate("(s) => document.querySelector(s).className", H1) == "icard"


# --- several steps deep, and redo cleared by a new gesture -----------------------------------------------------------


def test_five_undos_in_a_row_walk_back_through_every_state_and_five_redos_walk_forward(server, context):
    page, deck = _kopen(server, context, "intro")
    at = _where(deck)
    views = [_view(page, deck)]
    steps = (_g_move,
             lambda p, d: (_click(p, _own_point(p, d, ROW2)), _hand(p, "fill", GREEN)),
             lambda p, d: _type_end(p, d, ROW3_TEXT, " MK"),
             lambda p, d: (_arm(p, d, ROW), p.keyboard.press("Delete")),
             _g_add_box)
    for i, step in enumerate(steps):
        step(page, deck)
        _wait_edits(page, i + 1)
        _quiet(page, i + 1)
        views.append(_view(page, deck))
    posts = _edits(page)
    assert [p["type"] for p in posts] == [LAYOUT_EDIT, LAYOUT_EDIT, TEXT_EDIT, HAND_EDIT, HAND_EDIT], posts
    for i in range(5):
        _consumed(_press(page, deck, UNDO))
        got = _wait_edits(page, 6 + i)[5 + i]
        assert got == undo_of(posts[4 - i]), f"undo {i + 1} is the inverse of step {5 - i}"
        _assert_view(page, deck, views[4 - i], f"after undo {i + 1}")
    _consumed(_press(page, deck, UNDO))
    _quiet(page, 10)   # nothing left to undo
    for i in range(5):
        _consumed(_press(page, deck, REDO))
        assert _wait_edits(page, 11 + i)[10 + i] == posts[i], f"redo {i + 1} re-posts step {i + 1}"
        _assert_view(page, deck, views[i + 1], f"after redo {i + 1}")
    _consumed(_press(page, deck, REDO))
    _quiet(page, 15)   # nothing left to redo
    assert _where(deck) == at and _editable(deck) == 0


def test_a_new_gesture_after_an_undo_clears_redo_and_undo_then_reaches_the_steps_before(server, context):
    page, deck = _kopen(server, context, "intro")
    v0 = _view(page, deck)
    _arm(page, deck, ROW)
    _hand(page, "fill", RED)                         # step A
    _hand(page, "fill", GREEN)                       # step B
    a, b = _wait_edits(page, 2)
    _press(page, deck, UNDO)                         # B undone: redo holds B
    assert _wait_edits(page, 3)[2] == undo_of(b)
    _hand(page, "front")                             # step C clears redo
    c = _wait_edits(page, 4)[3]
    _consumed(_press(page, deck, REDO))
    _quiet(page, 4)
    _press(page, deck, UNDO)
    assert _wait_edits(page, 5)[4] == undo_of(c)
    _press(page, deck, UNDO)
    assert _wait_edits(page, 6)[5] == undo_of(a)
    _consumed(_press(page, deck, UNDO))
    _quiet(page, 6)
    _assert_view(page, deck, v0, "after every step is undone")


def test_twenty_five_steps_undo_back_to_the_start_no_cap(server, context):
    page, deck = _kopen(server, context, "intro")
    v0 = _view(page, deck)
    _arm(page, deck, ROW)
    for i in range(25):
        _hand(page, "fill", f"#ff36{i:02x}")
        _wait_edits(page, i + 1)
    posts = _edits(page)
    for i in range(25):
        _press(page, deck, UNDO)
        assert _wait_edits(page, 26 + i)[25 + i] == undo_of(posts[24 - i]), f"undo {i + 1}"
    _assert_view(page, deck, v0, "after 25 undos")


def test_a_gesture_that_posts_nothing_pushes_no_step(server, context):
    page, deck = _kopen(server, context, "intro")
    _arm(page, deck, ROW)
    _hand(page, "fill", RED)
    [fill] = _wait_edits(page, 1)
    # a drag back to where it started, an Escaped drag, an unchanged typed commit, a selection, an Escape: no posts
    start = _own_point(page, deck, ROW2)
    page.mouse.move(*start)
    page.mouse.down()
    page.mouse.move(start[0] + 30, start[1], steps=6)
    page.mouse.move(*start, steps=6)
    page.mouse.up()
    page.mouse.move(*start)
    page.mouse.down()
    page.mouse.move(start[0] + 30, start[1] + 8, steps=6)
    page.keyboard.press("Escape")
    page.mouse.up()
    _start_typing(page, deck, ROW3_TEXT)
    page.keyboard.press("Enter")
    _click(page, _own_point(page, deck, ROW3))
    page.keyboard.press("Escape")
    _quiet(page, 1)
    _consumed(_press(page, deck, UNDO))
    assert _wait_edits(page, 2)[1] == undo_of(fill), "the undo reaches the fill: nothing else was a step"


# --- rules 1 and 2: the keys ------------------------------------------------------------------------------------------


@pytest.mark.parametrize("key", ["Meta+z", "Control+z", "Meta+Shift+z", "Meta+Shift+Z", "Control+Shift+z",
                                 "Control+y", "Control+Shift+y"])
def test_undo_and_redo_with_nothing_to_undo_are_consumed_and_post_nothing(key, server, context):
    """Rule 2: the deck's even with nothing to undo, and with nothing selected: stopped before html-it's handlers,
    default prevented, nothing posted, no page turn."""
    page, deck = _kopen(server, context, "intro")
    at = _where(deck)
    assert _sel_ids(deck) == []
    got = _press(page, deck, key)
    _consumed(got)
    _quiet(page, 0)
    assert _where(deck) == at


@pytest.mark.parametrize("undo_key, redo_key", [
    ("Meta+z", "Meta+Shift+z"), ("Meta+z", "Meta+Shift+Z"), ("Control+z", "Control+Shift+z"), ("Control+z", "Control+y"),
    ("Meta+z", "Control+y"), ("Control+z", "Control+Shift+y"),
], ids=lambda v: v)
def test_every_undo_and_redo_key_of_406_s_handcommand_undoes_and_redoes(undo_key, redo_key, server, context):
    page, deck = _kopen(server, context, "intro")
    _g_fill(page, deck)
    [fill] = _wait_edits(page, 1)
    _consumed(_press(page, deck, undo_key))
    assert _wait_edits(page, 2)[1] == undo_of(fill)
    assert deck.evaluate("(s) => document.querySelector(s).style.backgroundColor", ROW) == ""
    _consumed(_press(page, deck, redo_key))
    assert _wait_edits(page, 3)[2] == fill
    assert deck.evaluate("(s) => getComputedStyle(document.querySelector(s)).backgroundColor", ROW) == RED_RGB
    _quiet(page, 3)


@pytest.mark.parametrize("key", ["Alt+Meta+z", "Alt+Control+z", "Alt+Meta+Shift+z", "Alt+Control+y", "Meta+y", "z",
                                 "Shift+z"])
def test_alt_held_cmd_y_and_a_bare_z_are_not_undo_or_redo(key, server, context):
    page, deck = _kopen(server, context, "intro")
    _g_fill(page, deck)
    [fill] = _wait_edits(page, 1)
    _press(page, deck, UNDO)
    _wait_edits(page, 2)                               # a redo is waiting, so a wrong redo would show too
    _arm(page, deck, ROW2)
    _untouched(_press(page, deck, key))
    _quiet(page, 2)
    assert deck.evaluate("(s) => document.querySelector(s).style.backgroundColor", ROW) == ""
    _press(page, deck, REDO)                           # the history is intact
    assert _wait_edits(page, 3)[2] == fill


def test_with_edit_off_or_builds_on_the_keys_are_left_alone_and_the_history_waits(server, context):
    page, deck = _kopen(server, context, "intro")
    _g_fill(page, deck)
    [fill] = _wait_edits(page, 1)
    _edit_off(page, deck)
    for key in ("Meta+z", "Control+z", "Meta+Shift+z", "Control+y"):
        _untouched(_press(page, deck, key))
    _quiet(page, 1)
    assert deck.evaluate("(s) => getComputedStyle(document.querySelector(s)).backgroundColor", ROW) == RED_RGB
    _edit_on(page, deck)
    deck.evaluate("() => window.focus()")
    _consumed(_press(page, deck, UNDO))
    assert _wait_edits(page, 2)[1] == undo_of(fill), "Edit off and on keep the history"
    # builds on turns editing off: the keys are left alone; builds off and Edit on, and the redo is still there
    page.evaluate("window.__cmd({cmd: 'builds', value: true})")
    deck.wait_for_function("() => !document.body.classList.contains('builds-off')")
    _untouched(_press(page, deck, REDO))
    _quiet(page, 2)
    page.evaluate("window.__cmd({cmd: 'builds', value: false})")
    deck.wait_for_function("() => document.body.classList.contains('builds-off')")
    _goto(page, deck, "intro")
    _settle(deck)
    _edit_on(page, deck)
    deck.evaluate("() => window.focus()")
    _consumed(_press(page, deck, REDO))
    assert _wait_edits(page, 3)[2] == fill, "builds on and off keep the history"


@pytest.mark.parametrize("where", ["alone", "embed", "single-file"])
def test_outside_tellr_s_editing_frame_the_keys_are_never_stopped_or_prevented(where, server, context, tmp_path):
    from src.services import htmlit_deck
    from tests.unit.test_htmlit_box_layout_browser import STORY

    context.add_init_script(EARLY)
    if where == "embed":
        page, target = _host(server, context, "?embed=1", answered=False)
    elif where == "alone":
        target = page = context.new_page()
        target.goto(server + f"/api/sessions/{SESSION}/htmlit/deck.html?v=1", wait_until="domcontentloaded")
    else:
        htmlit_deck.clear_build_cache()
        try:
            body = htmlit_deck.render(STORY, htmlit_deck.SINGLE_FILE_NAME)
        finally:
            htmlit_deck.clear_build_cache()
        path = tmp_path / "Readmissions.html"
        path.write_text(body, encoding="utf-8")
        target = page = context.new_page()
        target.goto(path.resolve().as_uri())
    target.wait_for_function("() => !!window.HTMLIT_DECK")
    target.evaluate(_RECORD_DOC)
    target.evaluate("() => window.focus()")
    for key in ("Meta+z", "Control+z", "Meta+Shift+z", "Control+y"):
        _untouched(_press(page, target, key))


def test_while_typing_the_deck_does_not_act_and_cmd_z_is_the_browser_s_own_undo_of_the_text(server, context):
    page, deck = _kopen(server, context, "intro")
    _arm(page, deck, ROW2)
    _hand(page, "fill", GREEN)
    [fill] = _wait_edits(page, 1)
    _start_typing(page, deck, ROW_TEXT)
    page.keyboard.press("End")
    page.keyboard.type(" MK")
    assert deck.evaluate("(s) => document.querySelector(s).textContent", ROW_TEXT) == OWN + " MK"
    got = _press(page, deck, "Meta+z")
    assert not got["prevented"], f"the browser's own undo: {got}"
    deck.wait_for_function("([s, t]) => document.querySelector(s).textContent === t", arg=[ROW_TEXT, OWN])
    page.keyboard.type("Q")
    assert not _press(page, deck, "Control+z")["prevented"]
    assert not _press(page, deck, "Meta+Shift+z")["prevented"]
    assert not _press(page, deck, "Control+y")["prevented"]
    _quiet(page, 1)
    assert deck.evaluate("(s) => getComputedStyle(document.querySelector(s)).backgroundColor", ROW2) == GREEN_RGB, \
        "the fill was not undone while typing"
    assert deck.evaluate("(s) => document.querySelector(s).isContentEditable", ROW_TEXT), "still typing"
    page.keyboard.press("Enter")
    typed = _wait_edits(page, 2)[1]
    assert typed["type"] == TEXT_EDIT and typed["text"] == deck.evaluate(
        "(s) => document.querySelector(s).textContent", ROW_TEXT), typed
    # typing over: the commit is the step undone, then the fill
    _consumed(_press(page, deck, UNDO))
    assert _wait_edits(page, 3)[2] == undo_of(typed)
    _press(page, deck, UNDO)
    assert _wait_edits(page, 4)[3] == undo_of(fill)


@pytest.mark.parametrize("live", ["move", "resize"])
def test_during_a_live_drag_or_resize_the_keys_are_not_acted_on_and_not_stopped(live, server, context):
    page, deck = _kopen(server, context, "intro")
    _arm(page, deck, ROW2)
    _hand(page, "fill", GREEN)
    [fill] = _wait_edits(page, 1)
    if live == "move":
        start = _own_point(page, deck, ROW)
    else:
        _arm(page, deck, ROW)
        start = _handle_point(page, deck, "se")
    page.keyboard.down("Alt")
    page.mouse.move(*start)
    page.mouse.down()
    page.mouse.move(start[0] + 30, start[1] + 10, steps=8)
    page.keyboard.up("Alt")
    for key in (UNDO, REDO, "Control+y"):
        got = _press(page, deck, key)
        assert got["reached"], f"not stopped during a live {live}: {got}"
    _quiet(page, 1)
    page.mouse.up()
    gesture = _wait_edits(page, 2)[1]
    assert gesture["type"] == LAYOUT_EDIT and gesture["id"] == ROW_ID, gesture
    _consumed(_press(page, deck, UNDO))
    assert _wait_edits(page, 3)[2] == undo_of(gesture), "the gesture is the step undone, then the fill"
    _press(page, deck, UNDO)
    assert _wait_edits(page, 4)[3] == undo_of(fill)


# --- rule 7 and 8: a pending nudge ------------------------------------------------------------------------------------


def test_a_pending_nudge_burst_is_posted_at_once_and_is_the_step_undone(server, context):
    page, deck = _kopen(server, context, "intro")
    v0 = _view(page, deck)
    _arm(page, deck, ROW)
    for key in ("ArrowRight", "ArrowRight", "ArrowDown"):
        page.keyboard.press(key)
    _consumed(_press(page, deck, UNDO))                 # well inside the 600 ms burst
    nudge, undo = _wait_edits(page, 2, timeout=500)
    assert nudge == {"type": LAYOUT_EDIT, "version": 1, "id": ROW_ID, "before": None,
                     "styles": {"translate": "2px 1px"}}, nudge
    assert undo == undo_of(nudge)
    page.wait_for_timeout(800)
    _quiet(page, 2)                                     # the burst's own timer posts nothing more
    _assert_view(page, deck, v0, "the nudges undone")


def test_a_pending_nudge_before_a_redo_is_posted_and_empties_the_redo_stack(server, context):
    page, deck = _kopen(server, context, "intro")
    _g_fill(page, deck)
    [fill] = _wait_edits(page, 1)
    _press(page, deck, UNDO)
    _wait_edits(page, 2)
    page.keyboard.press("ArrowLeft")
    _consumed(_press(page, deck, REDO))
    nudge = _wait_edits(page, 3, timeout=500)[2]
    assert nudge == {"type": LAYOUT_EDIT, "version": 1, "id": ROW_ID, "before": None, "styles": {"translate": "-1px 0px"}}
    page.wait_for_timeout(800)
    _quiet(page, 3)                                     # no redo of the fill
    assert deck.evaluate("(s) => document.querySelector(s).style.backgroundColor", ROW) == ""
    _press(page, deck, UNDO)
    assert _wait_edits(page, 4)[3] == undo_of(nudge)
    _consumed(_press(page, deck, UNDO))
    _quiet(page, 4)                                     # the fill went to redo, and that is gone


# --- rule 3: per topic, kept, and empty on every load -------------------------------------------------------------


def test_each_topic_has_its_own_undo_and_redo_and_a_topic_change_keeps_both(server, context):
    page, deck = _kopen(server, context, "intro")
    at_intro = _where(deck)
    _g_fill(page, deck)
    [row_fill] = _wait_edits(page, 1)
    _goto(page, deck, "big-picture")
    _settle(deck)
    at_bp = _where(deck)
    _click(page, _at(page, deck, CARD))
    _hand(page, "fill", GREEN)
    card_fill = _wait_edits(page, 2)[1]
    assert card_fill["id"] == CARD_ID
    _consumed(_press(page, deck, UNDO))
    assert _wait_edits(page, 3)[2] == undo_of(card_fill)
    _consumed(_press(page, deck, UNDO))
    _quiet(page, 3)                                     # big-picture has nothing left; intro's fill is not touched
    assert deck.evaluate("(s) => document.querySelector(s).style.backgroundColor", ROW) != ""
    assert _where(deck) == at_bp
    _goto(page, deck, "intro")
    _settle(deck)
    _consumed(_press(page, deck, UNDO))
    assert _wait_edits(page, 4)[3] == undo_of(row_fill)
    _consumed(_press(page, deck, REDO))
    assert _wait_edits(page, 5)[4] == row_fill
    assert _where(deck) == at_intro, "an undo never changes topic"
    _goto(page, deck, "big-picture")
    _settle(deck)
    _consumed(_press(page, deck, REDO))
    assert _wait_edits(page, 6)[5] == card_fill, "big-picture's redo waited through the topic changes"


def test_a_commit_made_by_a_topic_change_or_edit_off_is_a_step_of_its_own_topic(server, context):
    page, deck = _kopen(server, context, "intro")
    _start_typing(page, deck, ROW_TEXT)
    page.keyboard.press("End")
    page.keyboard.type(" MK")
    _goto(page, deck, "big-picture")
    first = _wait_edits(page, 1)[0]
    assert first["type"] == TEXT_EDIT and first["text"] == OWN + " MK", first
    _settle(deck)
    _consumed(_press(page, deck, UNDO))
    _quiet(page, 1)                                     # the commit is intro's
    _goto(page, deck, "intro")
    _settle(deck)
    _consumed(_press(page, deck, UNDO))
    assert _wait_edits(page, 2)[1] == undo_of(first)
    assert deck.evaluate("(s) => document.querySelector(s).textContent", ROW_TEXT) == OWN
    _start_typing(page, deck, ROW_TEXT)
    page.keyboard.press("End")
    page.keyboard.type(" Q")
    _edit_off(page, deck)
    second = _wait_edits(page, 3)[2]
    assert second["type"] == TEXT_EDIT and second["before"] == OWN, second
    _edit_on(page, deck)
    deck.evaluate("() => window.focus()")
    _consumed(_press(page, deck, UNDO))
    assert _wait_edits(page, 4)[3] == undo_of(second)
    assert deck.evaluate("(s) => document.querySelector(s).textContent", ROW_TEXT) == OWN


def test_a_reload_starts_with_no_undo_and_no_redo(server, context):
    page, deck = _kopen(server, context, "intro")
    _g_fill(page, deck)
    _hand(page, "front")
    _wait_edits(page, 2)
    _press(page, deck, UNDO)
    _wait_edits(page, 3)                                # both stacks hold a step
    _reload(page, deck)
    _goto(page, deck, "intro")
    _settle(deck)
    _edit_on(page, deck)
    deck.evaluate("() => window.focus()")
    for key in (UNDO, REDO, "Control+y"):
        _consumed(_press(page, deck, key))
    _quiet(page, 3)


# --- rule 5: a put-back clears its topic, and only it --------------------------------------------------------------


PUT_BACKS = [
    ("layout-same-value", {"cmd": "layout", "id": ROW_ID, "styles": {"background-color": RED}}),
    ("layout-other-element", {"cmd": "layout", "id": ROW3_ID, "styles": None}),
    ("added", {"cmd": "added", "id": "intro/h9", "entry": None}),
    ("deleted", {"cmd": "deleted", "id": ROW3_ID, "entry": None}),
    ("text", {"cmd": "text", "id": ROW3_TEXT_ID, "text": ""}),
]


@pytest.mark.parametrize("label, put_back", PUT_BACKS, ids=[p[0] for p in PUT_BACKS])
def test_a_put_back_command_clears_its_topic_s_undo_and_redo_and_not_another_topic_s(label, put_back, server,
                                                                                    context):
    page, deck = _kopen(server, context, "big-picture")
    _click(page, _at(page, deck, CARD))
    _hand(page, "fill", GREEN)
    [card_fill] = _wait_edits(page, 1)
    _goto(page, deck, "intro")
    _settle(deck)
    _arm(page, deck, ROW)
    _hand(page, "fill", RED)                            # intro step A (ROW red)
    _arm(page, deck, ROW2)
    _hand(page, "fill", GREEN)                          # intro step B
    _wait_edits(page, 3)
    _press(page, deck, UNDO)                            # B undone: intro holds A to undo and B to redo
    _wait_edits(page, 4)
    view = _view(page, deck)
    page.evaluate("(m) => window.__cmd(m)", put_back)
    _quiet(page, 4)                                     # a put-back posts nothing
    _assert_view(page, deck, view, f"the {label} put-back changes nothing on screen")
    _consumed(_press(page, deck, UNDO))
    _consumed(_press(page, deck, REDO))
    _quiet(page, 4)                                     # intro's undo and redo are gone
    assert deck.evaluate("(s) => getComputedStyle(document.querySelector(s)).backgroundColor", ROW) == RED_RGB
    _goto(page, deck, "big-picture")
    _settle(deck)
    _consumed(_press(page, deck, UNDO))
    assert _wait_edits(page, 5)[4] == undo_of(card_fill), "big-picture keeps its own history"


def test_a_put_back_of_a_refused_undo_clears_the_topic(server, context):
    """The frame puts a refused undo back with the undo post's ``before`` (the slide as after the step); that clears the
    topic, so the next ⌘Z does not try the same step again."""
    page, deck = _kopen(server, context, "intro")
    _g_fill(page, deck)
    _hand(page, "front")
    first, second = _wait_edits(page, 2)
    _press(page, deck, UNDO)
    undo = _wait_edits(page, 3)[2]
    assert undo == undo_of(second)
    page.evaluate("(m) => window.__cmd(m)", {"cmd": "layout", "id": undo["id"], "styles": undo["before"]})
    _round_trip(page)
    assert deck.evaluate("(s) => getComputedStyle(document.querySelector(s)).zIndex", ROW) == "1"
    _consumed(_press(page, deck, UNDO))
    _consumed(_press(page, deck, REDO))
    _quiet(page, 3)


# --- rule 6: a step applies only to the state it left -------------------------------------------------------------


def test_an_undo_whose_text_was_changed_from_outside_applies_nothing_and_clears_the_topic(server, context):
    page, deck = _kopen(server, context, "intro")
    _g_fill(page, deck)
    _type_end(page, deck, ROW_TEXT, " MK")
    _wait_edits(page, 2)
    deck.evaluate("(s) => { document.querySelector(s).textContent = 'MK-OUTSIDE'; }", ROW_TEXT)
    _consumed(_press(page, deck, UNDO))
    _quiet(page, 2)
    assert deck.evaluate("(s) => document.querySelector(s).textContent", ROW_TEXT) == "MK-OUTSIDE", "nothing applied"
    deck.evaluate("([s, t]) => { document.querySelector(s).textContent = t; }", [ROW_TEXT, OWN + " MK"])
    _consumed(_press(page, deck, UNDO))
    _quiet(page, 2)                                     # the whole topic was cleared: the fill is not undone either
    assert deck.evaluate("(s) => getComputedStyle(document.querySelector(s)).backgroundColor", ROW) == RED_RGB


def test_a_redo_whose_text_was_changed_from_outside_applies_nothing_and_clears_the_topic(server, context):
    page, deck = _kopen(server, context, "intro")
    _type_end(page, deck, ROW_TEXT, " MK")
    _wait_edits(page, 1)
    _press(page, deck, UNDO)
    _wait_edits(page, 2)
    assert deck.evaluate("(s) => document.querySelector(s).textContent", ROW_TEXT) == OWN
    deck.evaluate("(s) => { document.querySelector(s).textContent = 'MK-OUTSIDE'; }", ROW_TEXT)
    _consumed(_press(page, deck, REDO))
    _quiet(page, 2)
    assert deck.evaluate("(s) => document.querySelector(s).textContent", ROW_TEXT) == "MK-OUTSIDE"
    deck.evaluate("([s, t]) => { document.querySelector(s).textContent = t; }", [ROW_TEXT, OWN])
    _consumed(_press(page, deck, REDO))
    _quiet(page, 2)


# --- rule 9: the selection -------------------------------------------------------------------------------------------


def test_after_an_undo_or_redo_of_a_move_the_selection_stays_armed_and_its_handles_follow(server, context):
    page, deck = _kopen(server, context, "intro")
    at = _where(deck)
    _arm(page, deck, ROW)
    _drag(page, _own_point(page, deck, ROW), (30, 12), keys=("Alt",))
    [move] = _wait_edits(page, 1)
    _press(page, deck, UNDO)
    _wait_edits(page, 2)
    _settle(deck)
    assert _sel_ids(deck) == [ROW_ID]
    _assert_handles_on(deck, ROW)
    _press(page, deck, REDO)
    _wait_edits(page, 3)
    _settle(deck)
    assert _sel_ids(deck) == [ROW_ID]
    _assert_handles_on(deck, ROW)
    page.keyboard.press("ArrowRight")                   # still armed: an arrow nudges, never pages
    nudge = _wait_edits(page, 4)[3]
    assert nudge["id"] == ROW_ID and nudge["before"] == move["styles"], nudge
    assert _where(deck) == at


def test_after_an_undo_of_a_fill_the_selection_message_follows_the_fill(server, context):
    page, deck = _kopen(server, context, "intro")
    _g_fill(page, deck)
    _wait_edits(page, 1)
    _round_trip(page)
    assert _selections(page)[-1]["fill"] == RED
    _press(page, deck, UNDO)
    _wait_edits(page, 2)
    _round_trip(page)
    last = _selections(page)[-1]
    assert (last["count"], last["fill"]) == (1, None), last
    _press(page, deck, REDO)
    _wait_edits(page, 3)
    _round_trip(page)
    assert _selections(page)[-1]["fill"] == RED


def test_an_undo_of_a_duplicate_drops_the_copy_from_the_selection_and_a_redo_does_not_select_it(server, context):
    page, deck = _kopen(server, context, "intro")
    _g_duplicate(page, deck)
    _wait_edits(page, 1)
    assert _sel_ids(deck) == ["intro/h1"]
    _press(page, deck, UNDO)
    _wait_edits(page, 2)
    _round_trip(page)
    assert _sel_ids(deck) == [] and _handles(deck) == []
    assert _selections(page)[-1]["count"] == 0, "the selection message follows"
    _press(page, deck, REDO)
    _wait_edits(page, 3)
    _round_trip(page)
    assert deck.evaluate("(s) => !!document.querySelector(s)", H1)
    assert _sel_ids(deck) == [] and _selections(page)[-1]["count"] == 0


def test_an_undo_of_a_delete_shows_the_element_again_unselected(server, context):
    page, deck = _kopen(server, context, "intro")
    _g_delete(page, deck)
    _wait_edits(page, 1)
    assert _sel_ids(deck) == []
    _press(page, deck, UNDO)
    _wait_edits(page, 2)
    assert _sel_ids(deck) == [] and _handles(deck) == []
    assert deck.evaluate("(s) => getComputedStyle(document.querySelector(s)).visibility", ROW) == "visible"
    _press(page, deck, REDO)
    _wait_edits(page, 3)
    assert deck.evaluate("(s) => getComputedStyle(document.querySelector(s)).visibility", ROW) == "hidden"
    assert _sel_ids(deck) == []


def test_an_unarmed_selection_stays_unarmed_and_a_multi_selection_stays_whole(server, context):
    page, deck = _kopen(server, context, "intro")
    _g_fill(page, deck)
    _wait_edits(page, 1)
    _click(page, _text_point(page, deck, ROW3_TEXT))    # a click on text types: the selection is ROW3, unarmed
    deck.wait_for_function("(s) => document.querySelector(s).isContentEditable", arg=ROW3_TEXT)
    page.keyboard.press("Escape")
    deck.wait_for_function("(s) => !document.querySelector(s).isContentEditable", arg=ROW3_TEXT)
    assert _sel_ids(deck) == [ROW3_ID] and _handles(deck) == []
    _consumed(_press(page, deck, UNDO))
    _wait_edits(page, 2)
    assert _sel_ids(deck) == [ROW3_ID] and _handles(deck) == [], "still unarmed"
    assert _editable(deck) == 0
    # two selected, both filled, undone: both stay selected, armed (an arrow nudges both)
    _g_fill_two(page, deck)
    two = _wait_edits(page, 3)[2]
    assert two["type"] == LAYOUT_EDITS
    _press(page, deck, UNDO)
    assert _wait_edits(page, 4)[3] == undo_of(two)
    assert _sel_ids(deck) == sorted([ROW_ID, ROW2_ID])
    page.keyboard.press("ArrowDown")
    nudge = _wait_edits(page, 5)[4]
    assert nudge["type"] == LAYOUT_EDITS and sorted(i["id"] for i in nudge["items"]) == sorted([ROW_ID, ROW2_ID])


# --- supervisor ruling (16d review of the test report, concern 1): a put-back keeps an existing element's place ---------
# The {cmd:'added', id, entry} put-back of an added element that is on the slide (a text box, a box, a copy) replaces its
# entry and keeps its place and look: its hand layout styles stay applied (a 16c defect: the element was rebuilt with
# none). An undo of a typed commit inside an added element sets the entry the same way, so it keeps its place too.

_PLACE_JS = ("(s) => { var el = document.querySelector(s), cs = getComputedStyle(el), r = el.getBoundingClientRect();"
             " return {left: r.left, top: r.top, w: r.width, h: r.height, pos: cs.position, cl: cs.left, ct: cs.top,"
             " cw: cs.width, ch: cs.height, bg: cs.backgroundColor, text: el.textContent}; }")


def _placed(page, deck, selector: str) -> dict:
    _rest(page, deck)
    return deck.evaluate(_PLACE_JS, selector)


def _assert_same_place(got: dict, want: dict, what: str) -> None:
    for k in ("left", "top", "w", "h"):
        assert abs(got[k] - want[k]) <= 0.6, f"{what}: {k} {got[k]} vs {want[k]}"
    for k in ("pos", "cl", "ct", "cw", "ch", "bg"):
        assert got[k] == want[k], f"{what}: computed {k} {got[k]!r} vs {want[k]!r}"


def _move_added(page, deck, selector: str, n: int) -> dict:
    """Drag the added element by (40, 24) screen px with Alt (no snapping); answer its layout post (the n-th edit)."""
    from tests.unit.test_htmlit_add_elements_browser import _hit_point

    _drag(page, _hit_point(page, deck, selector), (40, 24), keys=("Alt",))
    post = _wait_edits(page, n)[n - 1]
    assert post["type"] == LAYOUT_EDIT and post["styles"]["position"] == "absolute", post
    assert post["styles"].get("translate") and post["styles"]["translate"] != (post["before"] or {}).get("translate"), \
        f"fixture drift: the move moved nothing {post}"
    return post


@pytest.mark.parametrize("kind", ["text-box", "box", "copy"])
def test_an_added_put_back_of_an_element_on_the_slide_keeps_its_place_and_look(kind, server, context):
    page, deck = _kopen(server, context, "intro")
    if kind == "copy":
        _g_duplicate(page, deck)
        entry = _wait_edits(page, 1)[0]["added"][0]["entry"]
    else:
        _hand(page, "add-text" if kind == "text-box" else "add-box")
        entry = _wait_edits(page, 1)[0]["added"][0]["entry"]
    n = 1
    if kind == "box":
        _hand(page, "fill", RED)                         # a look of its own, beside its place
        n += 1
        _wait_edits(page, n)
    n += 1
    _move_added(page, deck, H1, n)
    want = _placed(page, deck, H1)
    page.evaluate("(e) => window.__cmd({cmd: 'added', id: 'intro/h1', entry: e})", entry)
    _quiet(page, n)
    got = _placed(page, deck, H1)
    assert deck.evaluate("(s) => document.querySelectorAll(s).length", H1) == 1
    _assert_same_place(got, want, f"the {kind} after its put-back")
    assert got["text"] == want["text"]


def test_a_refused_typed_commit_in_a_moved_text_box_is_put_back_in_its_place_with_its_old_text(server, context):
    """The frame puts a refused typed commit back with ``{cmd:'added', id, entry: before}`` alone: the text goes back,
    the place stays."""
    page, deck = _kopen(server, context, "intro")
    _hand(page, "add-text")
    _wait_edits(page, 1)
    _move_added(page, deck, H1, 2)
    page.keyboard.press("Escape")
    _type_end(page, deck, H1, " MK")
    typed = _wait_edits(page, 3)[2]
    assert typed["added"] == [{"id": "intro/h1", "before": NEW_TEXT, "entry": {"kind": "text", "text": "Text MK"}}]
    want = _placed(page, deck, H1)
    page.evaluate("(e) => window.__cmd({cmd: 'added', id: 'intro/h1', entry: e})", NEW_TEXT)
    _quiet(page, 3)
    got = _placed(page, deck, H1)
    _assert_same_place(got, want, "the text box after the put-back")
    assert got["text"] == "Text", "the refused text is put back"


def test_an_undo_and_redo_of_a_typed_commit_in_a_moved_text_box_and_copy_part_keep_their_place(server, context):
    page, deck = _kopen(server, context, "intro")
    _hand(page, "add-text")
    _wait_edits(page, 1)
    _move_added(page, deck, H1, 2)
    page.keyboard.press("Escape")
    _type_end(page, deck, H1, " MK")
    typed = _wait_edits(page, 3)[2]
    want = _placed(page, deck, H1)
    _consumed(_press(page, deck, UNDO))
    assert _wait_edits(page, 4)[3] == undo_of(typed)
    got = _placed(page, deck, H1)
    _assert_same_place(got, want, "the text box after the undo")
    assert got["text"] == "Text"
    _consumed(_press(page, deck, REDO))
    assert _wait_edits(page, 5)[4] == typed
    got = _placed(page, deck, H1)
    _assert_same_place(got, want, "the text box after the redo")
    assert got["text"] == "Text MK"
    # a copy, moved, then typed in one of its parts
    _arm(page, deck, ROW)
    _hand(page, "duplicate")
    _wait_edits(page, 6)
    _move_added(page, deck, H2, 7)
    page.keyboard.press("Escape")
    _type_end(page, deck, H2 + " > .qt", " MK")
    typed = _wait_edits(page, 8)[7]
    want = _placed(page, deck, H2)
    _consumed(_press(page, deck, UNDO))
    assert _wait_edits(page, 9)[8] == undo_of(typed)
    got = _placed(page, deck, H2)
    _assert_same_place(got, want, "the copy after the undo")
    assert deck.evaluate("(s) => document.querySelector(s).textContent", H2 + " > .qt") == OWN


def test_an_element_an_undo_or_put_back_rebuilds_stays_selected_with_its_arming(server, context):
    """Rule 9: an undo of a typed commit in an added element (and the ``{cmd:'added'}`` put-back it reuses) rebuilds the
    element under the same id; it is still on the topic, so it stays in the selection with its arming unchanged, and
    ``htmlit:selection`` still counts it."""
    page, deck = _kopen(server, context, "intro")
    _hand(page, "add-text")
    _wait_edits(page, 1)
    _settle(deck)
    assert _sel_ids(deck) == ["intro/h1"]
    _assert_handles_on(deck, H1)                        # Add selects and arms
    page.evaluate("(e) => window.__cmd({cmd: 'added', id: 'intro/h1', entry: e})", NEW_TEXT)
    _quiet(page, 1)
    _settle(deck)
    assert _sel_ids(deck) == ["intro/h1"], "the put-back keeps the rebuilt element selected"
    _assert_handles_on(deck, H1)
    _type_end(page, deck, H1, " MK")                    # a click on its text types: the selection stays, unarmed
    typed = _wait_edits(page, 2)[1]
    _settle(deck)
    assert _sel_ids(deck) == ["intro/h1"] and _handles(deck) == []
    _consumed(_press(page, deck, UNDO))
    assert _wait_edits(page, 3)[2] == undo_of(typed)
    _round_trip(page)
    _settle(deck)
    assert _sel_ids(deck) == ["intro/h1"] and _handles(deck) == [], "still selected, still unarmed"
    assert _selections(page)[-1]["count"] == 1
    _consumed(_press(page, deck, REDO))
    assert _wait_edits(page, 4)[3] == typed
    _round_trip(page)
    _settle(deck)
    assert _sel_ids(deck) == ["intro/h1"] and _handles(deck) == []
    assert _selections(page)[-1]["count"] == 1
