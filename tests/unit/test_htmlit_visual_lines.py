# ruff: noqa: F811 — fixtures are imported, then requested by name.
"""Stable line keys for visual topics, and no hand layout on a reshaped topic (deck-quality plan, Task A10).

R-lines. The wire keeps ``<tid>/<n>``: the deck's script, the presenter, the lines drawer and ``host_toolbar.py`` all
send it. For a topic whose section carries ``data-visual``, ``with_line`` stores a build's line as
``<tid>/@<build id>``: the ``data-build-id`` of the first step of build ``n`` that carries ``data-say``, else the first
step of build ``n``. ``deck_lines(deck_html, found)`` turns stored ``@`` keys back into ``<tid>/<n>`` for the deck as
built, then applies ``whole_topic_lines``. ``_build_all`` (the ``tellr-lines`` block), ``export_documents``,
``single_file_html`` and ``save_line``'s read-back all go through it. ``keep_lines`` keeps an ``@`` key while the On
deck still has that build id in that topic. A kind topic (no ``data-visual``) keeps ``<tid>/<n>`` keys, and the
``settled``, ``whole`` and ``notes`` keys never change form.

R-layout (with the supervisor's ruling a). A revise that changes a visual topic's structure drops that topic's
``deck.layout``, ``deck.added`` and ``deck.deleted`` entries in ``keep_person_edits``; a words-only revise keeps them.
Structure is ``GEN.visual_signature(topic)`` plus each ``sides`` side's point count and each ``states`` part's option
count. ``visual_signature`` itself is unchanged, so the counts are a private helper's job in ``htmlit_deck``.

Tests are numbered by the brief's list. Every new name (``_BUILD_LINE_ID``, ``deck_lines``, ``build_id_for``) is read
inside its test (``_svc``), so a missing name fails that test by name. Lines are read from what a person gets: the
deck's ``tellr-lines`` block, the single file's markup and the export's speaker notes. Guards (tests marked
``guard``) pass today and keep the stories honest.

Every general content topic carries a settled script (``data-settled-say``), which the export's notes read first. So
the export tests strip that topic's settled and whole scripts from the built deck (``_render_without_settled``); the
export then reads each build's line, the path ``deck_lines`` must feed.
"""
from __future__ import annotations

import copy
import json
import re

import lxml.html
import pytest

from src.services import htmlit_deck
from src.services import htmlit_general as GEN
from tests.unit.test_generation_rollback import (  # noqa: F401  (fixtures)
    OWNER,
    _no_request_id_in_context,
    env,
)
from tests.unit.test_htmlit_routes import app_client  # noqa: F401  (a fixture)


@pytest.fixture(autouse=True)
def _fresh_cache():
    htmlit_deck.clear_build_cache()
    yield
    htmlit_deck.clear_build_cache()


# =====================================================================================================================
# Helpers
# =====================================================================================================================
def _svc(name):
    """A name Task A10 adds to ``src/services/htmlit_deck.py``; a missing one fails this test by name."""
    if not hasattr(htmlit_deck, name):
        pytest.fail(f"src/services/htmlit_deck.py has no {name!r} yet (Task A10)")
    return getattr(htmlit_deck, name)


def N(value, **kw):
    return {"part": "node", "value": value, **kw}


#: The row on the ``borrow`` topic: four nodes with their own ids, so each build id is known.
BORROW_ROW = [N("Ask at the desk", id="ask"), N("Pick a tool", id="pick"), N("Use it at home", id="use"),
              N("Bring it back", id="back")]
# The default say of each node, as the renderer writes it on its step.
SAY = {"ask": "Ask at the desk.", "pick": "Pick a tool.", "use": "Use it at home.", "back": "Bring it back.",
       "sign": "Sign up first."}

SIDES = {"part": "sides", "id": "swap",
         "left": {"label": "Today", "title": "Every home buys its own", "points": ["Each home buys a drill",
                                                                                   "Most tools sit unused"]},
         "change": "Share, do not buy",
         "right": {"label": "Next", "title": "Members share", "points": ["One drill serves many homes",
                                                                         "Tools get used every week"]}}
STATES = {"part": "states", "id": "size", "label": "Shift size", "default": "medium",
          "options": [{"key": "small", "label": "Small", "value": "2 volunteers"},
                      {"key": "medium", "label": "Medium", "value": "3 volunteers"}]}
STEADY_ROW = [N("Open the doors", id="doors"), N("Greet each visitor", id="greet")]


def _story():
    """A normalized general story: a title, four visual topics (a row, a sides, a states and a second row), one plain
    points topic and an end."""
    raw = {"mode": "general", "title": "Plan the tool library", "topics": [
        {"kind": "title", "id": "opening", "title": "Plan the tool library"},
        {"id": "borrow", "title": "How a member borrows", "visual": {"hero": {"part": "row",
                                                                             "parts": copy.deepcopy(BORROW_ROW)}}},
        {"kind": "points", "id": "rules", "title": "The house rules",
         "points": ["Borrow up to three", "Return in a week", "Wipe it clean"]},
        {"id": "lending", "title": "Share, do not buy", "visual": {"hero": copy.deepcopy(SIDES)}},
        {"id": "shift", "title": "How big a shift is", "visual": {"hero": copy.deepcopy(STATES)}},
        {"id": "steady", "title": "Opening each morning", "visual": {"hero": {"part": "row",
                                                                             "parts": copy.deepcopy(STEADY_ROW)}}},
        {"kind": "end", "id": "thanks"}]}
    return GEN.normalize_general(raw)


def _topic(story, tid):
    return next(t for t in story["topics"] if t.get("id") == tid)


def _revise(stored, change):
    """What a revise turn saves: a copy of the stored story without its person edits (the model never sees them),
    changed by *change*, normalized, then with the stored person edits put back (``keep_person_edits``)."""
    raw = htmlit_deck.story_for_editing(stored)
    change(raw)
    new = GEN.normalize_general(raw)
    assert htmlit_deck.check_story(new).errors == [], "the revised story is a valid story"
    return htmlit_deck.keep_person_edits(new, stored, pasted=False)


def _borrow_parts(story):
    return _topic(story, "borrow")["visual"]["hero"]["parts"]


def _insert_sign(story):
    _borrow_parts(story).insert(0, N("Sign up first", id="sign"))


def _remove_use(story):
    parts = _borrow_parts(story)
    parts[:] = [p for p in parts if p.get("id") != "use"]


def _swap_pick_and_use(story):
    parts = _borrow_parts(story)
    i, j = [k for k, p in enumerate(parts) if p.get("id") in ("pick", "use")]
    parts[i], parts[j] = parts[j], parts[i]


def _stored_lines(story):
    deck = story.get("deck") if isinstance(story, dict) else None
    found = deck.get("lines") if isinstance(deck, dict) else None
    return dict(found) if isinstance(found, dict) else {}


def json_block(deck_html, block_id):
    """The parsed JSON of ``<script type="application/json" id="block_id">`` in the deck's head, or None."""
    m = re.search(r'<script type="application/json" id="' + re.escape(block_id) + r'">(.*?)</script>', deck_html,
                  re.S)
    if not m:
        return None
    assert m.start() < deck_html.find("</head>"), f"{block_id} sits in <head>"
    return json.loads(m.group(1))


def _lines_block(story):
    return json_block(htmlit_deck.render(story, "deck.html"), htmlit_deck.LINES_BLOCK_ID) or {}


def _section(deck_html, tid):
    root = lxml.html.fragment_fromstring(htmlit_deck.topic_sections(deck_html)[tid])
    assert root.tag == "section"
    return root


def _steps(section_el):
    """``(data-b, data-build-id, data-say)`` of every ``.step`` with a ``data-b`` in the section, in order."""
    return [(int(el.get("data-b")), el.get("data-build-id"), el.get("data-say"))
            for el in section_el.iter() if isinstance(el.tag, str)
            and "step" in (el.get("class") or "").split() and el.get("data-b") is not None]


def _say_by_build_id(deck_html, tid):
    return {bid: (b, say) for b, bid, say in _steps(_section(deck_html, tid))}


_SPOKEN = ("data-settled-say", "data-settled-caption", "data-whole-say")


def _render_without_settled(monkeypatch, tid):
    """``htmlit_deck.render`` with topic *tid*'s settled and whole scripts taken off its section's opening tag, so the
    export's notes read each build's line in order (see the module docstring)."""
    real = htmlit_deck.render

    def fake(story, which):
        out = real(story, which)
        if which != "deck.html":
            return out
        m = re.search(r'<section\b[^>]*\sdata-slide-id="' + re.escape(tid) + r'"[^>]*>', out)
        assert m, f"the deck has a {tid} section"
        tag = m.group(0)
        for name in _SPOKEN:
            tag = re.sub(r'\s' + name + r'="[^"]*"', "", tag)
        return out[:m.start()] + tag + out[m.end():]

    monkeypatch.setattr(htmlit_deck, "render", fake)
    monkeypatch.setattr(htmlit_deck, "branded", lambda story, html, **kw: html)


def _export_notes(story, tid):
    docs = htmlit_deck.export_documents(story)
    ids = [t.id for t in htmlit_deck.topics_from_deck(htmlit_deck.render(story, "deck.html"))]
    return dict(zip(ids, (d["notes"] for d in docs)))[tid]


def _note_paragraphs(notes):
    return [p.strip() for p in notes.split("\n\n") if p.strip()]


def _wire_ok(key):
    return htmlit_deck._LINE_ID.match(key) is not None


# =====================================================================================================================
# 0. Guards: the story is what this file says it is (pass today)
# =====================================================================================================================
def test_0_guard_the_story_passes_check_story_and_its_visual_topics_carry_data_visual():
    story = _story()
    assert htmlit_deck.check_story(story).errors == []
    on = htmlit_deck.on_deck(story)
    for tid in ("borrow", "lending", "shift", "steady"):
        assert _section(on, tid).get("data-visual"), f"{tid} is a visual topic"
    assert _section(on, "rules").get("data-visual") is None, "rules is a kind topic"


def test_0_guard_borrow_builds_its_four_nodes_in_order_in_the_on_deck_and_the_deck_as_built():
    story = _story()
    for deck_html in (htmlit_deck.on_deck(story), htmlit_deck.render(story, "deck.html")):
        assert _steps(_section(deck_html, "borrow")) == [
            (n, bid, SAY[bid]) for n, bid in enumerate(("ask", "pick", "use", "back"))]


def test_0_guard_an_inserted_node_moves_use_to_build_3():
    story = _revise(_story(), _insert_sign)
    assert [bid for _, bid, _ in _steps(_section(htmlit_deck.render(story, "deck.html"), "borrow"))] == [
        "sign", "ask", "pick", "use", "back"]


# =====================================================================================================================
# The new names
# =====================================================================================================================
def test_build_line_id_parses_a_stored_build_key_and_nothing_else():
    rx = _svc("_BUILD_LINE_ID")
    m = rx.match("borrow/@use")
    assert m and m.groups() == ("borrow", "use")
    assert rx.match("first-weeks/@swap-left").groups() == ("first-weeks", "swap-left")
    for bad in ("borrow/2", "borrow/@", "borrow/@Use", "borrow/@-use", "borrow/@use/", "/@use", "borrow@use",
                "borrow/settled", "borrow/@" + "a" * 41):
        assert rx.match(bad) is None, bad
    assert htmlit_deck._LINE_ID.match("borrow/@use") is None, "the wire id never takes an @ key"


def test_build_id_for_names_the_first_step_of_a_build_and_none_past_the_last():
    build_id_for = _svc("build_id_for")
    story = _story()
    on = htmlit_deck.on_deck(story)
    assert [build_id_for(on, "borrow", n) for n in range(4)] == ["ask", "pick", "use", "back"]
    assert build_id_for(on, "borrow", 4) is None
    assert build_id_for(on, "no-such-topic", 0) is None


def test_build_id_for_takes_the_first_step_when_two_steps_share_a_build():
    build_id_for = _svc("build_id_for")
    raw = {"mode": "general", "title": "Plan the tool library", "topics": [
        {"kind": "title", "id": "opening", "title": "Plan the tool library"},
        {"id": "pairs", "title": "Two then one", "visual": {"hero": {"part": "row", "parts": [
            N("Ask", id="ask", step=0), N("Wait", id="wait", step=0), N("Borrow", id="lend", step=1)]}}},
        {"kind": "end", "id": "thanks"}]}
    story = GEN.normalize_general(raw)
    on = htmlit_deck.on_deck(story)
    assert [(b, bid) for b, bid, _ in _steps(_section(on, "pairs"))] == [(0, "ask"), (0, "wait"), (1, "lend")]
    assert build_id_for(on, "pairs", 0) == "ask"
    assert build_id_for(on, "pairs", 1) == "lend"
    out = htmlit_deck.with_line(story, "pairs/0", "Ask, then wait.")
    assert _stored_lines(out) == {"pairs/@ask": "Ask, then wait."}


def test_deck_lines_turns_stored_build_keys_into_wire_keys_for_the_deck_as_built():
    deck_lines = _svc("deck_lines")
    story = _story()
    deck_html = htmlit_deck.render(story, "deck.html")
    found = {"borrow/@use": "U", "borrow/@ask": "A", "borrow/notes": "N", "borrow/settled": "S", "rules/1": "R"}
    assert deck_lines(deck_html, found) == {"borrow/2": "U", "borrow/0": "A", "borrow/notes": "N",
                                            "borrow/settled": "S", "rules/1": "R"}
    moved = htmlit_deck.render(_revise(_story(), _insert_sign), "deck.html")
    assert deck_lines(moved, {"borrow/@use": "U"}) == {"borrow/3": "U"}, "the key follows its part"


def test_deck_lines_ends_with_whole_topic_lines():
    deck_lines = _svc("deck_lines")
    deck_html = htmlit_deck.render(_story(), "deck.html")
    # rules shows whole at Medium (not a diagram), so its settled line is its whole line too.
    found = {"rules/settled": "One line for the rules."}
    assert deck_lines(deck_html, found) == htmlit_deck.whole_topic_lines(deck_html, found)
    assert deck_lines(deck_html, found)["rules/whole"] == "One line for the rules."


# =====================================================================================================================
# 1. with_line stores a visual topic's build line under its build id, and a kind topic's under its number
# =====================================================================================================================
def test_1_with_line_on_a_visual_topic_stores_the_build_id_of_build_2():
    out = htmlit_deck.with_line(_story(), "borrow/2", "My line for using it.")
    assert _stored_lines(out) == {"borrow/@use": "My line for using it."}


def test_1_with_line_on_a_kind_topic_stores_tid_slash_n_as_today():
    out = htmlit_deck.with_line(_story(), "rules/2", "Wipe each tool.")
    assert _stored_lines(out) == {"rules/2": "Wipe each tool."}


def test_1_a_blank_line_on_a_visual_topic_deletes_its_build_key():
    story = htmlit_deck.with_line(_story(), "borrow/2", "My line.")
    story = htmlit_deck.with_line(story, "borrow/1", "Another.")
    out = htmlit_deck.with_line(story, "borrow/2", "  ")
    assert _stored_lines(out) == {"borrow/@pick": "Another."}
    out = htmlit_deck.with_line(out, "borrow/1", "")
    assert "lines" not in out["deck"], "the last delete removes the map"


def test_1_with_line_still_refuses_a_build_the_on_deck_lacks():
    with pytest.raises(ValueError):
        htmlit_deck.with_line(_story(), "borrow/4", "No such build.")


# =====================================================================================================================
# 2. The line shows on build 2 in the deck's tellr-lines block, the single file and the export's notes
# =====================================================================================================================
def _with_build_lines():
    story = htmlit_deck.with_line(_story(), "borrow/2", "U line.")
    return htmlit_deck.with_line(story, "rules/1", "R line.")


def test_2_the_tellr_lines_block_shows_the_line_on_build_2_under_wire_keys_only():
    block = _lines_block(_with_build_lines())
    assert block == {"borrow/2": "U line.", "rules/1": "R line."}
    assert all(_wire_ok(k) for k in block), f"the browser sees only wire keys: {sorted(block)}"


def test_2_the_single_file_carries_the_line_on_build_2s_step():
    single = htmlit_deck.single_file_html(_with_build_lines())
    says = _say_by_build_id(single, "borrow")
    assert says["use"] == (2, "U line.")
    assert says["pick"] == (1, SAY["pick"]) and says["back"] == (3, SAY["back"]), "other builds keep their own say"


def test_2_the_export_notes_read_the_line_on_build_2(env, monkeypatch):
    _render_without_settled(monkeypatch, "borrow")
    notes = _note_paragraphs(_export_notes(_with_build_lines(), "borrow"))
    assert notes[:4] == [SAY["ask"], SAY["pick"], "U line.", SAY["back"]], notes


# =====================================================================================================================
# 3. A revise that reshapes the topic moves the line with its part, or drops it with its part (Review Focus 1)
# =====================================================================================================================
def _two_lines():
    story = htmlit_deck.with_line(_story(), "borrow/1", "P line.")
    story = htmlit_deck.with_line(story, "borrow/2", "U line.")
    return htmlit_deck.with_line(story, "rules/1", "R line.")


def test_3_after_an_insert_the_line_shows_on_build_3_in_the_tellr_lines_block():
    revised = _revise(_two_lines(), _insert_sign)
    assert _lines_block(revised) == {"borrow/2": "P line.", "borrow/3": "U line.", "rules/1": "R line."}


def test_3_after_an_insert_the_single_file_carries_the_line_on_the_use_step_at_build_3():
    single = htmlit_deck.single_file_html(_revise(_two_lines(), _insert_sign))
    says = _say_by_build_id(single, "borrow")
    assert says["use"] == (3, "U line.") and says["pick"] == (2, "P line.")
    assert says["sign"] == (0, SAY["sign"]) and says["ask"] == (1, SAY["ask"]), "the new part says its own words"


def test_3_after_an_insert_the_export_notes_read_the_line_on_build_3(env, monkeypatch):
    _render_without_settled(monkeypatch, "borrow")
    notes = _note_paragraphs(_export_notes(_revise(_two_lines(), _insert_sign), "borrow"))
    assert notes[:5] == [SAY["sign"], SAY["ask"], "P line.", "U line.", SAY["back"]], notes


def test_3_after_a_reorder_each_line_follows_its_part():
    revised = _revise(_two_lines(), _swap_pick_and_use)
    assert _lines_block(revised) == {"borrow/1": "U line.", "borrow/2": "P line.", "rules/1": "R line."}
    says = _say_by_build_id(htmlit_deck.single_file_html(revised), "borrow")
    assert says["use"] == (1, "U line.") and says["pick"] == (2, "P line.")


def test_3_a_revise_that_removes_the_part_drops_its_line_in_keep_lines():
    revised = _revise(_two_lines(), _remove_use)
    assert _lines_block(revised) == {"borrow/1": "P line.", "rules/1": "R line."}
    says = _say_by_build_id(htmlit_deck.single_file_html(revised), "borrow")
    assert "U line." not in [say for _, say in says.values()], "the gone part's line lands on no other part"
    assert says["back"] == (2, SAY["back"])


def test_3_keep_lines_itself_drops_a_build_key_whose_build_id_the_on_deck_lost():
    stored = _two_lines()
    raw = htmlit_deck.story_for_editing(stored)
    _remove_use(raw)
    new = GEN.normalize_general(raw)
    new["deck"] = {}
    out = htmlit_deck.keep_lines(new, stored, pasted=False)
    kept = _stored_lines(out)
    assert set(kept) == {"borrow/@pick", "rules/1"}, kept


def test_3_keep_lines_keeps_build_keys_by_build_id_across_an_insert():
    stored = _two_lines()
    assert _stored_lines(stored) == {"borrow/@pick": "P line.", "borrow/@use": "U line.", "rules/1": "R line."}
    revised = _revise(stored, _insert_sign)
    assert _stored_lines(revised) == _stored_lines(stored), "the stored keys need no rewrite when a part moves"


# =====================================================================================================================
# 4. settled, whole and notes keys on visual topics keep their form
# =====================================================================================================================
def test_4_settled_whole_and_notes_keys_on_a_visual_topic_are_stored_as_sent():
    story = _story()
    assert _stored_lines(htmlit_deck.with_line(story, "borrow/settled", "S.")) == {"borrow/settled": "S."}
    assert _stored_lines(htmlit_deck.with_line(story, "borrow/whole", "W.")) == {"borrow/whole": "W."}
    assert _stored_lines(htmlit_deck.with_line(story, "borrow/notes", "N.")) == {"borrow/notes": "N."}


def test_4_settled_whole_and_notes_lines_survive_a_reshape_and_reach_the_deck_unchanged():
    story = htmlit_deck.with_line(_story(), "borrow/settled", "S.")
    story = htmlit_deck.with_line(story, "borrow/whole", "W.")
    story = htmlit_deck.with_line(story, "borrow/notes", "N.")
    revised = _revise(story, _insert_sign)
    want = {"borrow/settled": "S.", "borrow/whole": "W.", "borrow/notes": "N."}
    assert _stored_lines(revised) == want
    assert _lines_block(revised) == want
    single = htmlit_deck.single_file_html(revised)
    assert _section(single, "borrow").get("data-settled-say") == "S."


# =====================================================================================================================
# 5. save_line answers with the stored text when read back with the wire id
# =====================================================================================================================
def test_5_save_line_returns_the_stored_text_for_the_wire_id(app_client):
    app = app_client
    version = app.store_via_save_story(_story())
    out = htmlit_deck.save_line(app.sid, "borrow/2", "U line.", expected_version=version)
    assert out["id"] == "borrow/2" and out["text"] == "U line."
    loaded = htmlit_deck.load(app.sid)["story"]
    assert htmlit_deck.lines(loaded) == {"borrow/@use": "U line."}, "stored under the build id"
    r = app.get_file("deck.html")
    assert r.status_code == 200, r.text
    assert json_block(r.text, htmlit_deck.LINES_BLOCK_ID) == {"borrow/2": "U line."}
    cleared = htmlit_deck.save_line(app.sid, "borrow/2", "", expected_version=out["version"])
    assert cleared["text"] == ""
    assert htmlit_deck.lines(htmlit_deck.load(app.sid)["story"]) == {}


def test_5_save_line_on_a_kind_topic_reads_back_as_today(app_client):
    app = app_client
    version = app.store_via_save_story(_story())
    out = htmlit_deck.save_line(app.sid, "rules/1", "R line.", expected_version=version)
    assert out["text"] == "R line."
    assert htmlit_deck.lines(htmlit_deck.load(app.sid)["story"]) == {"rules/1": "R line."}


# =====================================================================================================================
# 6. Hand layout on a reshaped visual topic is dropped; a words-only revise keeps it (Review Focus 1)
# =====================================================================================================================
_TOPICS_WITH_HAND_EDITS = ("borrow", "lending", "shift", "steady", "rules")
_TYPED = {"borrow/1.0.0.0.1": {"old": "Ask at the desk", "text": "Ask first"}}


def _with_hand_edits():
    """The story with, on each of five topics, a moved box, a copy (with its own layout) and a deleted element; and
    one typed text on borrow."""
    story = _story()
    for tid in _TOPICS_WITH_HAND_EDITS:
        story = htmlit_deck.with_layout(story, f"{tid}/1.0.0", {"translate": "10px 20px"})
        story = htmlit_deck.with_added(story, f"{tid}/h1", {"kind": "text", "text": f"A note on {tid}"})
        story = htmlit_deck.with_layout(story, f"{tid}/h1", {"translate": "0px 40px"})
        story = htmlit_deck.with_deleted(story, f"{tid}/1.0.1", {"tag": "div"})
    story["deck"]["text"] = copy.deepcopy(_TYPED)
    return story


def _hand_keys(story, tid):
    deck = story.get("deck") or {}
    return {name: sorted(k for k in (deck.get(name) or {}) if k.split("/", 1)[0] == tid)
            for name in ("layout", "added", "deleted")}


def _assert_kept(stored, revised, tid):
    got = _hand_keys(revised, tid)
    assert got == _hand_keys(stored, tid), f"{tid}'s hand edits are kept: {got}"
    deck, old = revised["deck"], stored["deck"]
    for name in ("layout", "added", "deleted"):
        for key in got[name]:
            assert deck[name][key] == old[name][key], f"{name} {key} is kept as stored"


def _assert_dropped(revised, tid):
    assert _hand_keys(revised, tid) == {"layout": [], "added": [], "deleted": []}, \
        f"{tid}'s hand layout, copies and deletions go with its old shape: {_hand_keys(revised, tid)}"


def test_6_guard_the_stored_story_holds_three_hand_edits_on_each_topic():
    story = _with_hand_edits()
    for tid in _TOPICS_WITH_HAND_EDITS:
        assert _hand_keys(story, tid) == {"layout": [f"{tid}/1.0.0", f"{tid}/h1"], "added": [f"{tid}/h1"],
                                          "deleted": [f"{tid}/1.0.1"]}, tid
    assert htmlit_deck.check_story(story).errors == []


def test_6_an_inserted_part_drops_that_topic_s_hand_edits_and_keeps_the_others():
    stored = _with_hand_edits()
    revised = _revise(stored, _insert_sign)
    assert GEN.visual_signature(_topic(revised, "borrow")) != GEN.visual_signature(_topic(stored, "borrow"))
    _assert_dropped(revised, "borrow")
    for tid in ("lending", "shift", "steady", "rules"):
        _assert_kept(stored, revised, tid)
    assert revised["deck"]["text"] == _TYPED, "typed text keeps its own old guard"


def test_6_a_removed_part_drops_that_topic_s_hand_edits():
    stored = _with_hand_edits()
    revised = _revise(stored, _remove_use)
    _assert_dropped(revised, "borrow")
    for tid in ("lending", "shift", "steady", "rules"):
        _assert_kept(stored, revised, tid)


def test_6_a_words_only_revise_keeps_every_topic_s_hand_edits():
    stored = _with_hand_edits()

    def words(story):
        for p in _borrow_parts(story):
            p["value"] = p["value"] + " today"
        _topic(story, "borrow")["title"] = "How a member borrows a tool"
        hero = _topic(story, "lending")["visual"]["hero"]
        hero["left"]["points"][0] = "Each home buys its own drill"
        hero["right"]["title"] = "Members share tools"
        hero["change"] = "Share tools"
        opts = _topic(story, "shift")["visual"]["hero"]["options"]
        opts[0]["label"], opts[1]["value"] = "Smaller", "Three volunteers"
        _topic(story, "rules")["points"][0] = "Borrow up to three tools"

    revised = _revise(stored, words)
    for tid in _TOPICS_WITH_HAND_EDITS:
        assert GEN.visual_signature(_topic(revised, tid)) == GEN.visual_signature(_topic(stored, tid)), tid
        _assert_kept(stored, revised, tid)
    assert revised["deck"]["text"] == _TYPED


def test_6_a_sides_side_with_one_more_point_drops_that_topic_s_hand_edits():
    stored = _with_hand_edits()

    def more_points(story):
        _topic(story, "lending")["visual"]["hero"]["left"]["points"].append("Drills cost a lot")

    revised = _revise(stored, more_points)
    # visual_signature itself does not count points (ruling a): the count is the private helper's job.
    assert GEN.visual_signature(_topic(revised, "lending")) == GEN.visual_signature(_topic(stored, "lending"))
    _assert_dropped(revised, "lending")
    for tid in ("borrow", "shift", "steady", "rules"):
        _assert_kept(stored, revised, tid)


def test_6_a_sides_side_with_one_fewer_point_drops_that_topic_s_hand_edits():
    stored = _with_hand_edits()

    def fewer_points(story):
        _topic(story, "lending")["visual"]["hero"]["right"]["points"].pop()

    revised = _revise(stored, fewer_points)
    _assert_dropped(revised, "lending")
    _assert_kept(stored, revised, "borrow")


def test_6_a_states_part_with_one_more_option_drops_that_topic_s_hand_edits():
    stored = _with_hand_edits()

    def more_options(story):
        _topic(story, "shift")["visual"]["hero"]["options"].append(
            {"key": "large", "label": "Large", "value": "4 volunteers"})

    revised = _revise(stored, more_options)
    assert GEN.visual_signature(_topic(revised, "shift")) == GEN.visual_signature(_topic(stored, "shift"))
    _assert_dropped(revised, "shift")
    for tid in ("borrow", "lending", "steady", "rules"):
        _assert_kept(stored, revised, tid)


def test_6_guard_a_revise_with_no_change_keeps_everything():
    stored = _with_hand_edits()
    revised = _revise(stored, lambda story: None)
    for tid in _TOPICS_WITH_HAND_EDITS:
        _assert_kept(stored, revised, tid)


# =====================================================================================================================
# Review additions: the branches the tests above leave open (each one was green under a sabotage of its line)
# =====================================================================================================================
def test_review_with_line_refuses_a_build_key_sent_on_the_wire():
    story = htmlit_deck.with_line(_story(), "borrow/2", "U line.")
    for wire in ("borrow/@use", "borrow/@ask", "rules/@point-1"):
        with pytest.raises(ValueError):
            htmlit_deck.with_line(story, wire, "A stored key is never a wire id.")


def test_review_with_line_on_a_visual_build_drops_the_older_index_key_for_that_build():
    story = _story()
    story.setdefault("deck", {})["lines"] = {"borrow/2": "Old line, stored by number.", "borrow/1": "Pick line."}
    out = htmlit_deck.with_line(story, "borrow/2", "New line for using it.")
    assert _stored_lines(out) == {"borrow/@use": "New line for using it.", "borrow/1": "Pick line."}


def test_review_deck_lines_a_build_key_wins_over_an_index_key_for_the_same_build():
    deck_html = htmlit_deck.render(_story(), "deck.html")
    found = {"borrow/2": "Old line, stored by number.", "borrow/@use": "U line."}
    assert htmlit_deck.deck_lines(deck_html, found)["borrow/2"] == "U line."


def test_review_build_id_for_prefers_the_first_step_of_a_build_that_holds_a_data_say():
    raw = {"mode": "general", "title": "Plan the tool library", "topics": [
        {"kind": "title", "id": "opening", "title": "Plan the tool library"},
        {"id": "pairs", "title": "Two then one", "visual": {"hero": {"part": "row", "parts": [
            N("Ask", id="ask", step=0), N("Wait", id="wait", step=0), N("Borrow", id="lend", step=1)]}}},
        {"kind": "end", "id": "thanks"}]}
    on = htmlit_deck.on_deck(GEN.normalize_general(raw))
    # The first step of build 0 loses its data-say, so the line belongs on the second (as _bake_build writes it).
    tag = re.search(r'<[a-z]+\b[^>]*\bdata-build-id="ask"[^>]*>', on).group(0)
    bare = re.sub(r'\sdata-say="[^"]*"', "", tag)
    assert bare != tag, "the ask step carries a data-say to strip"
    deck_html = on.replace(tag, bare, 1)
    assert htmlit_deck.build_id_for(deck_html, "pairs", 0) == "wait"
    assert htmlit_deck.build_id_for(on, "pairs", 0) == "ask"
