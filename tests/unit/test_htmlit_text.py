# ruff: noqa: F811 — fixtures are imported, then requested by name.
"""Task 7: a person's typed text on an html-it deck, stored on the server (``deck.text``).

What is pinned here (brief ``task-7-brief.md``, rulings ``task-7-constraints.md``, Corrections 5 and 13):

* ``PERSON_EDIT_KEYS == ("lines", "text")``; ``TEXT_MAX == 2000``; ``TEXT_BLOCK_ID == "tellr-text"``; ``_TEXT_ID``
  is the brief's pattern, matched with ``fullmatch`` (a trailing newline is refused).
* ``texts(story)``: ``deck.text`` keeping only ``{"old": str, "text": str}`` entries, as fresh dicts.
* ``with_text(story, text_id, old, text)``: sets, replaces keeping the first ``old``, deletes on a blank text and
  drops the map when it empties, stores the text as sent; each refusal of the constraints' ordered list is a
  ``ValueError`` and leaves the input story as it was; refusals 1 to 4 come before the deck is built.
* The built ``deck.html`` carries ``<script type="application/json" id="tellr-text">`` once, just before
  ``</head>``, escaped as the lines block is, so ``</script>``, ``<!--`` and ``<`` in a value cannot close it; no
  map, no block; the runbook never carries it; the topic preview, the export documents and the single file do.
* ``keep_person_edits`` keeps a stored ``deck.text`` through a model-written story (with or without a ``deck``),
  and a real turn keeps it too; the Story view neither shows nor writes it.
* ``save_text`` and ``PATCH /api/slides/htmlit/text``: one ``update_slide`` event on the topic, the version up by
  one, no save point, the returned text as stored; 403, 409 (slides deck), 423, 409 (busy), 409 (stale), 409 (no
  story), 400 (a refusal, ``detail`` the refusal's own message), 422 (a missing or over-long field), each refusal
  changing nothing.

Review Focus 2 (plan header): a turn keeps ``deck.text`` (this file, beside Task 5's), and the server stores an
override keyed by its structural path without checking the path against the markup (Task 8 skips a stale one).

New symbols are read off ``htmlit_deck`` inside each test, so a missing one fails that test, not the module.
"""
from __future__ import annotations

import copy
import json
import pathlib

import pytest

from src.api.services.session_manager import VersionConflictError, get_session_manager
from src.database.models.profile_contributor import PermissionLevel
from src.services import htmlit_deck
from src.services.graph.state import scoped
from tests.unit.conftest_graph import graph_env  # noqa: F401 (a fixture)
from tests.unit.test_generation_rollback import (  # noqa: F401  (fixtures)
    OWNER,
    _no_request_id_in_context,
    env,
)
from tests.unit.test_htmlit_routes import _AppClient
from tests.unit.test_htmlit_story_writer import writer_env  # noqa: F401 (a fixture)

FIX = pathlib.Path(__file__).parent / "fixtures" / "htmlit_stories"
DEMO = json.loads((FIX / "demo_example.json").read_text())  # 10 topics
POV = json.loads((FIX / "pov_example.json").read_text())  # 9 topics


# Task 17a (contract C1): every story a turn or a Story view save stores carries its effective deck.builds. A story
# with no field builds as Medium, on big-picture and story.
MEDIUM = {"level": "medium", "topics": ["big-picture", "story"]}


def _medium(story: dict) -> dict:
    """*story* as it is stored after a turn or a Story view save: with exactly the Medium default deck.builds."""
    out = copy.deepcopy(story)
    out.setdefault("deck", {})["builds"] = copy.deepcopy(MEDIUM)
    return out


OPENING = '<script type="application/json" id="tellr-text">'
URL = "/api/slides/htmlit/text"
STORY_URL = "/api/slides/htmlit/story"
MY_LINES = {"title/settled": "Mine.", "close/notes": "Also mine."}


@pytest.fixture(autouse=True)
def _fresh_cache():
    htmlit_deck.clear_build_cache()
    yield
    htmlit_deck.clear_build_cache()


def _topic_ids(story=DEMO) -> list:
    return [t.id for t in htmlit_deck.topics(story)]


def _first(story=DEMO) -> str:
    return _topic_ids(story)[0]


def _last(story=DEMO) -> str:
    return _topic_ids(story)[-1]


def _with(story: dict, **deck_keys) -> dict:
    """A copy of *story* with these keys set under ``deck``."""
    out = copy.deepcopy(story)
    out.setdefault("deck", {}).update(copy.deepcopy(deck_keys))
    return out


def _without_deck(story: dict) -> dict:
    out = copy.deepcopy(story)
    out.pop("deck", None)
    return out


def _escaped(found: dict) -> str:
    """The block body the constraints fix: sorted, non-ASCII kept, ``<``, ``>``, ``&`` escaped as in the lines block."""
    return (json.dumps(found, ensure_ascii=False, sort_keys=True)
            .replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026"))


def _block_body(html: str) -> str:
    """The raw text of the one ``tellr-text`` block, which must sit immediately before the first ``</head>``."""
    assert html.count('id="tellr-text"') == 1, "exactly one text block"
    assert html.count(OPENING) == 1
    start = html.index(OPENING) + len(OPENING)
    end = html.index("</script>", start)
    assert html[end + len("</script>"):].startswith("</head>"), "the block sits immediately before </head>"
    assert html.index(OPENING) < html.index("</head>")
    return html[start:end]


def _block_map(html: str) -> dict:
    body = _block_body(html)
    assert "<" not in body and ">" not in body and "&" not in body
    return json.loads(body)


# --- the constants ----------------------------------------------------------------------


def test_text_is_a_person_edit_key_and_the_text_constants_are_the_brief_s():
    assert htmlit_deck.PERSON_EDIT_KEYS == ("lines", "text", "layout", "look", "added", "deleted", "builds_level")  # Task 17b
    assert type(htmlit_deck.PERSON_EDIT_KEYS) is tuple
    assert htmlit_deck.TEXT_MAX == 2000
    assert htmlit_deck.TEXT_BLOCK_ID == "tellr-text"
    assert htmlit_deck._TEXT_ID.pattern == r"^([A-Za-z0-9][A-Za-z0-9_-]{0,79})/(\d{1,3}(?:\.\d{1,3}){0,15})$"


# --- texts ---------------------------------------------------------------------------------


@pytest.mark.parametrize("story", [
    None, "a string", [1, 2], {}, {"deck": None}, {"deck": "x"}, {"deck": {}}, {"deck": {"text": None}},
    {"deck": {"text": ["title/0"]}}, {"deck": {"text": "title/0"}},
], ids=["none", "str", "list", "empty", "deck-none", "deck-str", "no-text", "text-none", "text-list", "text-str"])
def test_texts_is_empty_when_there_is_no_text_map(story):
    assert htmlit_deck.texts(story) == {}


def test_texts_keeps_only_old_and_text_string_entries_as_fresh_dicts():
    story = {"deck": {"text": {
        "title/0": {"old": "Old.", "text": "New."},
        "title/1": {"old": "Old.", "text": "New.", "extra": 1, "before": "x"},
        "title/2": {"old": 1, "text": "New."},
        "title/3": {"old": "Old.", "text": None},
        "title/4": {"text": "New."},
        "title/5": {"old": "Old."},
        "title/6": "New.",
        "title/7": ["Old.", "New."],
        7: {"old": "Old.", "text": "New."},
        "not an id": {"old": "", "text": "Kept: ids are not re-checked here."},
    }}}
    before = copy.deepcopy(story)
    found = htmlit_deck.texts(story)
    assert found == {
        "title/0": {"old": "Old.", "text": "New."},
        "title/1": {"old": "Old.", "text": "New."},
        "not an id": {"old": "", "text": "Kept: ids are not re-checked here."},
    }
    found["title/0"]["text"] = "changed"
    found["title/1"]["old"] = "changed"
    assert story == before, "texts returns fresh entries"


# --- with_text: what it stores --------------------------------------------------------------


def test_with_text_sets_one_override_and_leaves_the_rest_of_the_story():
    tid = f"{_first()}/0"
    before = copy.deepcopy(DEMO)
    out = htmlit_deck.with_text(DEMO, tid, "The old words.", "My new words.")
    assert out == _with(DEMO, text={tid: {"old": "The old words.", "text": "My new words."}})
    assert DEMO == before, "the input story is not changed"
    assert htmlit_deck.check_story(out).ok
    out["deck"]["eyebrow"] = "changed"
    out["deck"]["text"][tid]["text"] = "changed"
    assert DEMO == before, "the copy is deep"


def test_with_text_keeps_the_other_deck_keys_including_lines():
    tid = f"{_last()}/2.0.1"
    stored = _with(DEMO, lines=MY_LINES)
    out = htmlit_deck.with_text(stored, tid, "Old.", "New.")
    assert out == _with(DEMO, lines=MY_LINES, text={tid: {"old": "Old.", "text": "New."}})


def test_a_second_save_replaces_the_text_and_keeps_the_first_old():
    tid = f"{_first()}/0.1"
    one = htmlit_deck.with_text(DEMO, tid, "What the slide held.", "First try.")
    one0 = copy.deepcopy(one)
    two = htmlit_deck.with_text(one, tid, "First try.", "Second try.")
    assert two == _with(DEMO, text={tid: {"old": "What the slide held.", "text": "Second try."}})
    assert one == one0, "the input story is not changed"


def test_two_overrides_live_side_by_side_and_each_blank_deletes_its_own():
    a, b = f"{_first()}/0", f"{_last()}/1.2"
    both = htmlit_deck.with_text(htmlit_deck.with_text(DEMO, a, "A old.", "A new."), b, "B old.", "B new.")
    assert both == _with(DEMO, text={a: {"old": "A old.", "text": "A new."}, b: {"old": "B old.", "text": "B new."}})
    one_left = htmlit_deck.with_text(both, a, "anything", "")
    assert one_left == _with(DEMO, text={b: {"old": "B old.", "text": "B new."}})
    none_left = htmlit_deck.with_text(one_left, b, "B new.", "   ")
    assert "text" not in none_left["deck"], "the last delete drops the map"
    assert none_left == DEMO


def test_a_blank_text_for_an_absent_override_changes_nothing():
    tid = f"{_first()}/3"
    assert htmlit_deck.with_text(DEMO, tid, "Old.", "") == DEMO
    stored = _with(DEMO, lines=MY_LINES)
    assert htmlit_deck.with_text(stored, tid, "Old.", " ") == stored


def test_the_text_is_stored_exactly_as_sent_and_old_may_hold_anything():
    tid = f"{_first()}/0"
    text = "  Two spaces each side, é and ü, < & >  "
    old = "Line one\nline two\t\x00 </script>"
    out = htmlit_deck.with_text(DEMO, tid, old, text)
    assert out["deck"]["text"] == {tid: {"old": old, "text": text}}


def test_text_at_the_limits_is_accepted():
    tid = f"{_first()}/" + ".".join(["999"] * 16)
    out = htmlit_deck.with_text(DEMO, tid, "o" * 2000, "t" * 2000)
    assert out["deck"]["text"] == {tid: {"old": "o" * 2000, "text": "t" * 2000}}
    out = htmlit_deck.with_text(DEMO, f"{_first()}/0", "", "x")
    assert out["deck"]["text"] == {f"{_first()}/0": {"old": "", "text": "x"}}


def test_with_text_on_a_story_with_no_deck_adds_one():
    story = _without_deck(DEMO)
    tid = f"{_first(story)}/0"
    out = htmlit_deck.with_text(story, tid, "Old.", "New.")
    expected = copy.deepcopy(story)
    expected["deck"] = {"text": {tid: {"old": "Old.", "text": "New."}}}
    assert out == expected
    assert "deck" not in story


def test_the_path_is_not_checked_against_the_markup():
    """Review Focus 2: the server keys an override by its structural path only; the deck skips a stale one."""
    tid = f"{_first()}/999.999.999"
    out = htmlit_deck.with_text(DEMO, tid, "Whatever it held.", "Mine.")
    assert out["deck"]["text"] == {tid: {"old": "Whatever it held.", "text": "Mine."}}


# --- with_text: every refusal ------------------------------------------------------------------

_OK_OLD, _OK_TEXT = "Old.", "New."

# (label, text_id, old, text); refusals 1 to 4 of the constraints' ordered list. ``{T}`` is the first topic id.
REFUSED_BEFORE_THE_BUILD = [
    ("1-id-none", None, _OK_OLD, _OK_TEXT),
    ("1-id-int", 7, _OK_OLD, _OK_TEXT),
    ("1-id-empty", "", _OK_OLD, _OK_TEXT),
    ("1-id-topic-only", "{T}", _OK_OLD, _OK_TEXT),
    ("1-id-no-path", "{T}/", _OK_OLD, _OK_TEXT),
    ("1-id-no-topic", "/0", _OK_OLD, _OK_TEXT),
    ("1-id-word-path", "{T}/settled", _OK_OLD, _OK_TEXT),
    ("1-id-trailing-dot", "{T}/0.", _OK_OLD, _OK_TEXT),
    ("1-id-double-dot", "{T}/0..1", _OK_OLD, _OK_TEXT),
    ("1-id-four-digits", "{T}/1000", _OK_OLD, _OK_TEXT),
    ("1-id-negative", "{T}/-1", _OK_OLD, _OK_TEXT),
    ("1-id-seventeen-steps", "{T}/" + ".".join(["0"] * 17), _OK_OLD, _OK_TEXT),
    ("1-id-trailing-newline", "{T}/0\n", _OK_OLD, _OK_TEXT),
    ("1-id-leading-newline", "\n{T}/0", _OK_OLD, _OK_TEXT),
    ("1-id-two-slashes", "{T}/0/1", _OK_OLD, _OK_TEXT),
    ("1-id-dot-dot", "../0", _OK_OLD, _OK_TEXT),
    ("1-id-topic-starts-with-dash", "-x/0", _OK_OLD, _OK_TEXT),
    ("1-id-topic-81-chars", "a" * 81 + "/0", _OK_OLD, _OK_TEXT),
    ("2-old-none", "{T}/0", None, _OK_TEXT),
    ("2-old-int", "{T}/0", 1, _OK_TEXT),
    ("2-text-none", "{T}/0", _OK_OLD, None),
    ("2-text-list", "{T}/0", _OK_OLD, ["New."]),
    ("2-text-dict", "{T}/0", _OK_OLD, {"text": "New."}),
    ("3-old-too-long", "{T}/0", "o" * 2001, _OK_TEXT),
    ("3-text-too-long", "{T}/0", _OK_OLD, "t" * 2001),
    ("4-newline", "{T}/0", _OK_OLD, "one\ntwo"),
    ("4-carriage-return", "{T}/0", _OK_OLD, "one\rtwo"),
    ("4-crlf", "{T}/0", _OK_OLD, "one\r\ntwo"),
    ("4-tab", "{T}/0", _OK_OLD, "one\ttwo"),
    ("4-nul", "{T}/0", _OK_OLD, "one\x00two"),
    ("4-del", "{T}/0", _OK_OLD, "one\x7ftwo"),
    ("4-escape", "{T}/0", _OK_OLD, "one\x1btwo"),
    ("4-next-line-c1", "{T}/0", _OK_OLD, "one\x85two"),
    ("4-line-separator", "{T}/0", _OK_OLD, "one two"),
    ("4-paragraph-separator", "{T}/0", _OK_OLD, "one two"),
    ("4-only-a-newline", "{T}/0", _OK_OLD, "\n"),
]
# Refusal 5: a well-formed id whose topic the deck lacks.
REFUSED_BY_THE_DECK = [
    ("5-unknown-topic", "nope/0", _OK_OLD, _OK_TEXT),
    ("5-unknown-topic-deep", "not-a-topic/1.2.3", _OK_OLD, _OK_TEXT),
    ("5-topic-case-differs", "{T_UPPER}/0", _OK_OLD, _OK_TEXT),
]


def _fill(value, story=DEMO):
    if isinstance(value, str):
        first = _first(story)
        return value.replace("{T_UPPER}", first.upper()).replace("{T}", first)
    return value


@pytest.mark.parametrize("label, text_id, old, text", REFUSED_BEFORE_THE_BUILD + REFUSED_BY_THE_DECK,
                         ids=[c[0] for c in REFUSED_BEFORE_THE_BUILD + REFUSED_BY_THE_DECK])
@pytest.mark.parametrize("base", ["plain", "with-edits"])
def test_with_text_refuses_and_leaves_the_input_story_unchanged(label, text_id, old, text, base):
    first = _first()
    assert first.upper() != first, "the case test needs a lower-case topic id"
    story = DEMO if base == "plain" else _with(
        DEMO, lines=MY_LINES, text={f"{first}/0": {"old": "Stored old.", "text": "Stored text."}})
    before = copy.deepcopy(story)
    with pytest.raises(ValueError):
        htmlit_deck.with_text(story, _fill(text_id), old, text)
    assert story == before


@pytest.mark.parametrize("label, text_id, old, text", REFUSED_BEFORE_THE_BUILD,
                         ids=[c[0] for c in REFUSED_BEFORE_THE_BUILD])
def test_a_refused_id_or_value_is_refused_before_the_deck_is_built(monkeypatch, label, text_id, old, text):
    """The constraints' order: the id's shape and the values (1 to 4) are checked before the topic (5)."""
    tid = _fill(text_id)

    def _no_build(*args, **kwargs):
        raise AssertionError("the deck was built before the value was checked")

    monkeypatch.setattr(htmlit_deck, "render", _no_build)
    monkeypatch.setattr(htmlit_deck, "topics", _no_build)
    with pytest.raises(ValueError):
        htmlit_deck.with_text(DEMO, tid, old, text)


def test_the_brief_s_id_pattern_refuses_a_trailing_newline_through_fullmatch():
    """Task 4's deferred minor: ``$`` alone accepts one trailing ``\\n``; every use matches with ``fullmatch``."""
    pattern = htmlit_deck._TEXT_ID
    assert pattern.match("title/0\n"), "the pattern text alone lets a trailing newline through"
    assert pattern.fullmatch("title/0\n") is None
    with pytest.raises(ValueError):
        htmlit_deck.with_text(DEMO, f"{_first()}/0\n", "Old.", "New.")


# --- the built deck carries the block ----------------------------------------------------------


def test_a_story_with_no_text_builds_no_block():
    for story in (DEMO, _with(DEMO, lines=MY_LINES), _with(DEMO, text={}),
                  _with(DEMO, text={"title/0": {"old": 1, "text": None}})):
        assert 'id="tellr-text"' not in htmlit_deck.render(story, "deck.html"), story.get("deck", {}).keys()


def test_the_built_deck_is_the_plain_deck_with_the_block_just_before_head_end():
    plain = htmlit_deck.render(DEMO, "deck.html")
    found = {f"{_first()}/0": {"old": "Old é.", "text": "New ü."}, f"{_last()}/1.2": {"old": "", "text": "x"}}
    built = htmlit_deck.render(_with(DEMO, text=found), "deck.html")
    at = plain.index("</head>")
    assert built == plain[:at] + OPENING + _escaped(found) + "</script>" + plain[at:]
    assert _block_map(built) == found


def test_the_block_carries_what_texts_keeps_not_the_raw_map():
    tid = f"{_first()}/0"
    raw = {tid: {"old": "Old.", "text": "New.", "extra": "dropped"}, "x/1": {"old": 1, "text": "y"}}
    built = htmlit_deck.render(_with(DEMO, text=raw), "deck.html")
    assert _block_map(built) == {tid: {"old": "Old.", "text": "New."}}


def test_the_lines_block_and_the_text_block_both_sit_in_head_lines_first():
    lines_found = {"title/settled": "Mine."}
    text_found = {f"{_first()}/0": {"old": "Old.", "text": "New."}}
    plain = htmlit_deck.render(DEMO, "deck.html")
    built = htmlit_deck.render(_with(DEMO, lines=lines_found, text=text_found), "deck.html")
    # Task 17b S10: the title topic is whole at every level, so its one line is both its settled and whole line.
    lines_block = (f'<script type="application/json" id="tellr-lines">'
                   f'{_escaped({"title/settled": "Mine.", "title/whole": "Mine."})}</script>')
    text_block = OPENING + _escaped(text_found) + "</script>"
    at = plain.index("</head>")
    assert built == plain[:at] + lines_block + text_block + plain[at:]


@pytest.mark.parametrize("value", [
    "</script><script>alert(1)</script>",
    "<!-- <script>",
    "</SCRIPT><img src=x onerror=alert(1)> & done",
    "a < b && c > d",
])
def test_markup_in_a_value_cannot_close_the_block(value):
    tid = f"{_first()}/0"
    found = {tid: {"old": value + " (old) <!--", "text": value}}
    built = htmlit_deck.render(_with(DEMO, text=found), "deck.html")
    body = _block_body(built)
    assert "<" not in body and ">" not in body and "&" not in body
    assert "\\u003c" in body, "the raw HTML holds the escaped <"
    assert json.loads(body) == found
    assert built.count("<script>alert(1)</script>") == 0
    assert htmlit_deck.render(DEMO, "deck.html").count("<script") == built.count("<script") - 1


def test_a_value_with_script_and_comment_markup_is_still_one_script_element():
    """Constraints' extra: ``</script><script>alert(1)</script>`` and ``<!--`` in one value."""
    tid = f"{_first()}/0"
    evil = "</script><script>alert(1)</script> <!--"
    stored = htmlit_deck.with_text(DEMO, tid, evil, evil)
    built = htmlit_deck.render(stored, "deck.html")
    assert built.count('id="tellr-text"') == 1
    start = built.index(OPENING) + len(OPENING)
    raw = built[start:built.index("</script>", start)]
    assert "<" not in raw
    assert json.loads(raw) == htmlit_deck.texts(stored) == {tid: {"old": evil, "text": evil}}


def test_the_runbook_never_carries_the_block():
    stored = _with(DEMO, text={f"{_first()}/0": {"old": "Old.", "text": "New."}})
    runbook = htmlit_deck.render(stored, "runbook.html")
    assert "tellr-text" not in runbook
    assert runbook == htmlit_deck.render(DEMO, "runbook.html")


def test_with_text_block_inserts_before_the_first_head_end_and_needs_one():
    found = {"a/0": {"old": "o", "text": "t é <"}}
    html = "<html><head><title>x</title></head><body></head></body></html>"
    assert htmlit_deck._with_text_block(html, {}) == html
    assert htmlit_deck._with_text_block(html, found) == (
        "<html><head><title>x</title>" + OPENING + _escaped(found) + "</script></head><body></head></body></html>"
    )
    with pytest.raises(ValueError):
        htmlit_deck._with_text_block("<html><body>no head end</body></html>", found)
    assert htmlit_deck._with_text_block("<html><body>no head end</body></html>", {}) == (
        "<html><body>no head end</body></html>")


# --- the files built from the deck carry the block ------------------------------------------------


def _stored_with_text():
    found = {f"{_first()}/0": {"old": "Old </script>.", "text": "New <!-- words."},
             f"{_last()}/1.0": {"old": "x", "text": "y"}}
    return _with(DEMO, text=found), found


def test_the_topic_preview_carries_the_block():
    story, found = _stored_with_text()
    for tid in (_first(), _last()):
        assert _block_map(htmlit_deck.topic_preview(story, tid)) == found
    assert 'id="tellr-text"' not in htmlit_deck.topic_preview(DEMO, _first())


def test_every_export_document_carries_the_block():
    story, found = _stored_with_text()
    documents = htmlit_deck.export_documents(story)
    assert len(documents) == len(_topic_ids())
    for doc in documents:
        assert _block_map(doc["html"]) == found
    for doc in htmlit_deck.export_documents(DEMO):
        assert 'id="tellr-text"' not in doc["html"]


def test_the_single_file_carries_the_block():
    story, found = _stored_with_text()
    assert _block_map(htmlit_deck.single_file_html(story)) == found
    assert _block_map(htmlit_deck.render(story, htmlit_deck.SINGLE_FILE_NAME)) == found
    assert 'id="tellr-text"' not in htmlit_deck.single_file_html(DEMO)


# --- a model never changes a person's typed text ----------------------------------------------------

MY_TEXT = {f"{[t.id for t in htmlit_deck.topics(DEMO)][0]}/0": {"old": "The slide's words.", "text": "My own words."}}


def test_keep_person_edits_puts_the_stored_text_back_over_a_model_story_that_drops_it():
    stored = _with(DEMO, lines=MY_LINES, text=MY_TEXT)
    answer = dict(copy.deepcopy(DEMO), title="A revised title")
    answer0 = copy.deepcopy(answer)
    kept = htmlit_deck.keep_person_edits(answer, stored, pasted=False)
    assert kept == _with(answer, lines=MY_LINES, text=MY_TEXT)
    assert answer == answer0


def test_a_model_story_s_own_text_is_replaced_by_the_stored_one():
    stored = _with(DEMO, text=MY_TEXT)
    answer = _with(DEMO, text={f"{_first()}/0": {"old": "x", "text": "The model's words."},
                               f"{_last()}/1": {"old": "y", "text": "More model words."}})
    assert htmlit_deck.keep_person_edits(answer, stored, pasted=False) == _with(DEMO, text=MY_TEXT)
    # Nothing stored: a written story's own text goes.
    assert htmlit_deck.keep_person_edits(answer, copy.deepcopy(DEMO), pasted=False) == DEMO
    assert htmlit_deck.keep_person_edits(answer, None, pasted=False) == DEMO


def test_a_model_story_with_no_deck_keeps_the_stored_text():
    """Correction 13, once Task 7 lands: a story with no ``deck`` keeps the stored ``deck.text``."""
    answer = _without_deck(DEMO)
    kept = htmlit_deck.keep_person_edits(answer, _with(DEMO, text=MY_TEXT), pasted=False)
    expected = copy.deepcopy(answer)
    expected["deck"] = {"text": MY_TEXT}
    assert kept == expected
    kept = htmlit_deck.keep_person_edits(answer, _with(DEMO, lines=MY_LINES, text=MY_TEXT), pasted=False)
    expected["deck"] = {"lines": MY_LINES, "text": MY_TEXT}
    assert kept == expected


def test_story_for_editing_drops_the_text():
    stored = _with(DEMO, lines=MY_LINES, text=MY_TEXT)
    before = copy.deepcopy(stored)
    assert htmlit_deck.story_for_editing(stored) == DEMO
    assert stored == before


def test_a_turn_keeps_the_stored_text_over_the_model_s_and_when_the_model_leaves_it_out(writer_env):
    """Review Focus 2: a chat turn rewrites the story; the person's typed text survives it (no monkeypatch)."""
    text = {f"{_first(POV)}/0": {"old": "The slide's words.", "text": "My own words."}}
    writer_env.store(_with(POV, lines=MY_LINES, text=text))
    # Task 15: lower-case marker titles, because "MK-REVISED" reads as unexpanded acronyms and now retries.
    revised = _with(dict(copy.deepcopy(POV), title="Revised title"),
                    text={f"{_first(POV)}/0": {"old": "x", "text": "The model's words."}})
    run = writer_env.run(answers=[{"story": copy.deepcopy(revised)}], intent="edit")
    assert run.model_calls == 1
    assert run.updates == {"htmlit_saved": scoped(run.turn_id, True)}
    stored = htmlit_deck.load(run.session_id)
    expected = _medium(htmlit_deck.with_product_docs(copy.deepcopy(revised)))
    expected["deck"]["text"] = text
    expected["deck"]["lines"] = MY_LINES
    assert stored["version"] == 2 and stored["story"] == expected

    left_out = dict(copy.deepcopy(POV), title="Revised title again")
    run = writer_env.run(answers=[{"story": copy.deepcopy(left_out)}], intent="edit")
    assert run.model_calls == 1
    stored = htmlit_deck.load(run.session_id)
    expected = _medium(htmlit_deck.with_product_docs(copy.deepcopy(left_out)))
    expected["deck"]["text"] = text
    expected["deck"]["lines"] = MY_LINES
    assert stored["version"] == 3 and stored["story"] == expected


# --- save_text ---------------------------------------------------------------------------------------


@pytest.fixture
def app_client(env, monkeypatch):  # noqa: F811
    app = _AppClient(env, monkeypatch)
    # The text route lives in slides.py, beside the lines route, so the permission check is slides.py's own name.
    import src.api.routes.sessions as sessions_routes

    monkeypatch.setattr(
        "src.api.routes.slides._check_deck_permission_for_session", sessions_routes._check_deck_permission_for_session
    )
    yield app


def _events(app):
    from src.database.models.session import SharedDeckMutationEvent

    db = app.env.factory()
    try:
        return [
            {
                "operation": e.operation,
                "object_type": e.object_type,
                "object_id": e.object_id,
                "actor_session_id": e.actor_session_id,
                "root_session_id": e.root_session_id,
                "graph_release_id": e.graph_release_id,
            }
            for e in db.query(SharedDeckMutationEvent).order_by(SharedDeckMutationEvent.id).all()
        ]
    finally:
        db.close()


def _save_points(app):
    from src.database.models.session import SlideDeckVersion

    db = app.env.factory()
    try:
        return db.query(SlideDeckVersion).count()
    finally:
        db.close()


def _story_rows(app):
    from src.database.models import HtmlitDeck

    db = app.env.factory()
    try:
        return [(r.session_id, r.version, json.loads(r.story_json)) for r in db.query(HtmlitDeck).all()]
    finally:
        db.close()


def _set_deck_row(app, **values):
    from src.database.models import SessionSlideDeck

    db = app.env.factory()
    try:
        row = db.query(SessionSlideDeck).filter(SessionSlideDeck.session_id == app.env.pk(app.sid)).one()
        for k, v in values.items():
            setattr(row, k, v)
        db.commit()
    finally:
        db.close()


def _everything(app, sid=None):
    """What a refused or stale write must leave alone: the story, its version, the deck row, events, save points."""
    return {
        "loaded": htmlit_deck.load(sid or app.sid),
        "rows": _story_rows(app),
        "deck": app.env.deck_row(sid or app.sid),
        "events": _events(app),
        "save_points": _save_points(app),
    }


def _one_event(app, actor_sid, topic):
    return [{
        "operation": "update_slide", "object_type": "deck", "object_id": topic,
        "actor_session_id": app.env.pk(actor_sid), "root_session_id": app.env.pk(app.sid),
        "graph_release_id": app.env.session_row(actor_sid)["graph_release_id"],
    }]


def _lock_is_free(sid):
    manager = get_session_manager()
    free = manager.acquire_session_lock(sid)
    if free:
        manager.release_session_lock(sid)
    return free


def test_save_text_stores_the_override_bumps_the_version_and_records_one_event(app_client):
    app = app_client
    stored = _with(DEMO, lines=MY_LINES)
    v1 = app.store_via_save_story(stored)
    _set_deck_row(app, title="MK-DECK-ROW-TITLE", slide_count=99, deck_json=json.dumps({"keep": True}))
    deck0, events0, points0 = app.env.deck_row(app.sid), _events(app), _save_points(app)

    tid = f"{_last()}/1.0.2"
    out = htmlit_deck.save_text(app.sid, tid, "The old words.", "  My words as sent  ", expected_version=v1)

    assert out == {"id": tid, "text": "  My words as sent  ", "version": v1 + 1}
    loaded = htmlit_deck.load(app.sid)
    assert loaded["version"] == v1 + 1
    assert loaded["story"] == _with(stored, text={tid: {"old": "The old words.", "text": "  My words as sent  "}})
    assert _events(app)[len(events0):] == _one_event(app, app.sid, _last())
    assert _save_points(app) == points0, "a typed text makes no save point"
    assert app.env.deck_row(app.sid) == deck0, "the deck row's title, count and blob are not touched"


def test_a_second_save_keeps_the_first_old_and_a_blank_deletes_it(app_client):
    app = app_client
    v1 = app.store_via_save_story(DEMO)
    tid = f"{_first()}/0"
    htmlit_deck.save_text(app.sid, tid, "First old.", "One.", expected_version=v1)
    out = htmlit_deck.save_text(app.sid, tid, "One.", "Two.", expected_version=v1 + 1)
    assert out == {"id": tid, "text": "Two.", "version": v1 + 2}
    assert htmlit_deck.load(app.sid)["story"] == _with(DEMO, text={tid: {"old": "First old.", "text": "Two."}})

    events0 = _events(app)
    out = htmlit_deck.save_text(app.sid, tid, "Two.", "", expected_version=v1 + 2)
    assert out == {"id": tid, "text": "", "version": v1 + 3}
    assert htmlit_deck.load(app.sid)["story"] == DEMO
    assert _events(app)[len(events0):] == _one_event(app, app.sid, _first())


def test_save_text_with_no_expected_version_saves(app_client):
    app = app_client
    v1 = app.store_via_save_story(DEMO)
    tid = f"{_first()}/0"
    assert htmlit_deck.save_text(app.sid, tid, "Old.", "New.", expected_version=None) == {
        "id": tid, "text": "New.", "version": v1 + 1}


def test_save_text_with_a_stale_version_raises_and_writes_nothing(app_client):
    app = app_client
    v1 = app.store_via_save_story(_with(DEMO, text=MY_TEXT))
    before = _everything(app)
    for stale in (v1 - 1, v1 + 1):
        with pytest.raises(VersionConflictError):
            htmlit_deck.save_text(app.sid, f"{_first()}/0", "Old.", "New.", expected_version=stale)
    assert _everything(app) == before


@pytest.mark.parametrize("label, text_id, old, text", REFUSED_BEFORE_THE_BUILD + REFUSED_BY_THE_DECK,
                         ids=[c[0] for c in REFUSED_BEFORE_THE_BUILD + REFUSED_BY_THE_DECK])
def test_save_text_passes_on_with_text_s_refusal_and_writes_nothing(app_client, label, text_id, old, text):
    app = app_client
    stored = _with(DEMO, lines=MY_LINES, text=MY_TEXT)
    v1 = app.store_via_save_story(stored)
    before = _everything(app)
    tid = _fill(text_id)
    with pytest.raises(ValueError) as own:
        htmlit_deck.with_text(copy.deepcopy(stored), tid, old, text)
    with pytest.raises(ValueError) as info:
        htmlit_deck.save_text(app.sid, tid, old, text, expected_version=v1)
    assert str(info.value) == str(own.value), "with_text's own message"
    assert _everything(app) == before


def test_a_text_the_story_check_refuses_raises_the_fixed_message_and_writes_nothing(app_client, monkeypatch):
    app = app_client
    v1 = app.store_via_save_story(DEMO)
    before = _everything(app)
    monkeypatch.setattr(htmlit_deck, "check_story",
                        lambda story: htmlit_deck.StoryCheck(errors=["refused"], gaps=[]))
    with pytest.raises(ValueError) as info:
        htmlit_deck.save_text(app.sid, f"{_first()}/0", "Old.", "New.", expected_version=v1)
    assert str(info.value) == "The deck could not be built with that text."
    assert _everything(app) == before


def test_save_text_on_a_session_with_no_story_or_no_deck_row_raises_not_built(app_client):
    app = app_client
    with pytest.raises(htmlit_deck.HtmlitStoryNotBuiltError):
        htmlit_deck.save_text(app.sid, f"{_first()}/0", "Old.", "New.", expected_version=None)
    assert htmlit_deck.load(app.sid) is None and app.env.deck_row(app.sid) is None

    v1 = app.store(DEMO)  # the story row alone, no deck row
    before = _everything(app)
    with pytest.raises(htmlit_deck.HtmlitStoryNotBuiltError):
        htmlit_deck.save_text(app.sid, f"{_first()}/0", "Old.", "New.", expected_version=v1)
    assert _everything(app) == before


def test_a_contributor_s_text_writes_the_owner_s_row_and_is_attributed_to_the_contributor(app_client):
    app = app_client
    v1 = app.store_via_save_story(DEMO)
    contrib = app.env.contributor(app.sid)
    events0 = _events(app)
    tid = f"{_first()}/0"
    out = htmlit_deck.save_text(contrib, tid, "Old.", "Contributor's words.", expected_version=v1)
    assert out == {"id": tid, "text": "Contributor's words.", "version": v1 + 1}
    rows = _story_rows(app)
    assert [(sid, version) for sid, version, _ in rows] == [(app.env.pk(app.sid), v1 + 1)], "one row, the owner's"
    assert rows[0][2] == _with(DEMO, text={tid: {"old": "Old.", "text": "Contributor's words."}})
    assert app.env.deck_row(contrib) is None
    assert _events(app)[len(events0):] == _one_event(app, contrib, _first())


# --- PATCH /api/slides/htmlit/text --------------------------------------------------------------------


def _patch(app, body, sid=None):
    return app.client.patch(URL, json={"session_id": sid or app.sid, **body})


def _make_htmlit_kind_without_story(app):
    """The owner selects the active built-in html-it design system, so the deck is html-it before any story."""
    from src.database.models import UserSession

    ds_id = htmlit_deck.htmlit_design_system_id()
    assert ds_id is not None, "the migrations seed the built-in html-it design system"
    db = app.env.factory()
    try:
        row = db.query(UserSession).filter(UserSession.session_id == app.sid).one()
        row.agent_config = {"design_system_id": ds_id}
        db.commit()
    finally:
        db.close()
    assert htmlit_deck.session_kind(app.sid) == htmlit_deck.DECK_KIND


def _refuse_permission(monkeypatch):
    from fastapi import HTTPException

    def _refuse(*args, **kwargs):
        raise HTTPException(status_code=403, detail="no")

    monkeypatch.setattr("src.api.routes.slides._check_deck_permission_for_session", _refuse)


def _refuse_editing_lock(monkeypatch):
    def _locked(self, session_id):
        raise PermissionError("Session is locked by someone else")

    monkeypatch.setattr("src.api.services.session_manager.SessionManager.require_editing_lock", _locked)


def test_the_route_saves_the_text_and_the_served_deck_carries_it(app_client):
    app = app_client
    v1 = app.store_via_save_story(_with(DEMO, lines=MY_LINES))
    events0, points0 = _events(app), _save_points(app)
    tid = f"{_first()}/0.1"

    r = _patch(app, {"id": tid, "old": "Old words.", "text": " New words ", "expected_version": v1})
    assert r.status_code == 200, r.text
    assert r.json() == {"id": tid, "text": " New words ", "version": v1 + 1}
    assert app.permission_calls[-1] == (app.sid, PermissionLevel.CAN_EDIT)
    found = {tid: {"old": "Old words.", "text": " New words "}}
    loaded = htmlit_deck.load(app.sid)
    assert loaded["version"] == v1 + 1
    assert loaded["story"] == _with(DEMO, lines=MY_LINES, text=found)
    assert _events(app)[len(events0):] == _one_event(app, app.sid, _first())
    assert _save_points(app) == points0
    assert _lock_is_free(app.sid), "the session lock was released"

    served = app.get_file("deck.html")
    assert served.status_code == 200
    assert _block_map(served.text) == found


def test_the_route_deletes_on_a_blank_text_and_answers_an_empty_text(app_client):
    app = app_client
    tid = f"{_first()}/0"
    v1 = app.store_via_save_story(_with(DEMO, text={tid: {"old": "Old.", "text": "Mine."}}))
    r = _patch(app, {"id": tid, "old": "Mine.", "text": "", "expected_version": v1})
    assert r.status_code == 200, r.text
    assert r.json() == {"id": tid, "text": "", "version": v1 + 1}
    assert htmlit_deck.load(app.sid)["story"] == DEMO
    assert 'id="tellr-text"' not in app.get_file("deck.html").text


def test_the_route_without_edit_permission_is_a_403_before_anything_else(app_client, monkeypatch):
    app = app_client
    v1 = app.store_via_save_story(DEMO)
    before = _everything(app)
    _refuse_permission(monkeypatch)
    _refuse_editing_lock(monkeypatch)
    r = _patch(app, {"id": f"{_first()}/0", "old": "Old.", "text": "New.", "expected_version": v1})
    assert r.status_code == 403, r.text
    other = app.env.new_session(created_by=OWNER, title="MK-SLIDES")
    assert _patch(app, {"id": f"{_first()}/0", "old": "Old.", "text": "New."}, sid=other).status_code == 403
    assert _everything(app) == before


def test_the_route_on_a_slides_deck_is_a_409_before_the_editing_lock(app_client, monkeypatch):
    app = app_client
    assert htmlit_deck.session_kind(app.sid) == "slides"
    events0 = _events(app)
    _refuse_editing_lock(monkeypatch)
    r = _patch(app, {"id": f"{_first()}/0", "old": "Old.", "text": "New."})
    assert r.status_code == 409, r.text
    assert htmlit_deck.load(app.sid) is None and app.env.deck_row(app.sid) is None
    assert _events(app) == events0


def test_the_route_without_the_editing_lock_is_a_423_before_the_session_lock(app_client, monkeypatch):
    app = app_client
    v1 = app.store_via_save_story(DEMO)
    before = _everything(app)
    _refuse_editing_lock(monkeypatch)
    manager = get_session_manager()
    assert manager.acquire_session_lock(app.sid) is True  # someone else's turn is running
    try:
        r = _patch(app, {"id": f"{_first()}/0", "old": "Old.", "text": "New.", "expected_version": v1})
    finally:
        manager.release_session_lock(app.sid)
    assert r.status_code == 423, r.text
    assert _everything(app) == before


def test_the_route_while_the_session_is_busy_is_a_409_and_writes_nothing(app_client):
    app = app_client
    v1 = app.store_via_save_story(DEMO)
    before = _everything(app)
    manager = get_session_manager()
    assert manager.acquire_session_lock(app.sid) is True  # someone else's turn is running
    try:
        r = _patch(app, {"id": f"{_first()}/0", "old": "Old.", "text": "New.", "expected_version": v1})
        assert r.status_code == 409, r.text
        assert manager.acquire_session_lock(app.sid) is False, "the route never released a lock it did not take"
    finally:
        manager.release_session_lock(app.sid)
    assert _everything(app) == before


def test_the_route_with_a_stale_version_is_a_409_and_writes_nothing(app_client):
    app = app_client
    v1 = app.store_via_save_story(DEMO)
    before = _everything(app)
    r = _patch(app, {"id": f"{_first()}/0", "old": "Old.", "text": "New.", "expected_version": v1 - 1})
    assert r.status_code == 409, r.text
    assert _everything(app) == before
    assert _lock_is_free(app.sid), "the lock is released after a conflict"


def test_the_route_on_an_html_it_deck_with_no_story_is_a_409(app_client):
    app = app_client
    _make_htmlit_kind_without_story(app)
    r = _patch(app, {"id": f"{_first()}/0", "old": "Old.", "text": "New."})
    assert r.status_code == 409, r.text
    assert r.json()["detail"] == "This deck has no html-it story yet."
    assert htmlit_deck.load(app.sid) is None and app.env.deck_row(app.sid) is None
    assert _lock_is_free(app.sid)


# Refusals the route's body model lets through to ``with_text`` (strings within the field caps).
_ROUTE_REFUSALS = [c for c in REFUSED_BEFORE_THE_BUILD + REFUSED_BY_THE_DECK
                   if all(isinstance(v, str) for v in c[1:]) and len(c[1]) <= 200
                   and len(c[2]) <= 2000 and len(c[3]) <= 2000]


@pytest.mark.parametrize("label, text_id, old, text", _ROUTE_REFUSALS, ids=[c[0] for c in _ROUTE_REFUSALS])
def test_the_route_answers_a_refusal_with_a_400_and_its_message_and_writes_nothing(
    app_client, label, text_id, old, text
):
    app = app_client
    stored = _with(DEMO, lines=MY_LINES, text=MY_TEXT)
    v1 = app.store_via_save_story(stored)
    before = _everything(app)
    tid = _fill(text_id)
    with pytest.raises(ValueError) as own:
        htmlit_deck.with_text(copy.deepcopy(stored), tid, old, text)
    r = _patch(app, {"id": tid, "old": old, "text": text, "expected_version": v1})
    assert r.status_code == 400, r.text
    assert r.json()["detail"] == str(own.value)
    assert _everything(app) == before
    assert _lock_is_free(app.sid), "the lock is released after a refusal"


def test_an_id_of_exactly_200_characters_reaches_the_refusal_not_the_body_check(app_client):
    app = app_client
    v1 = app.store_via_save_story(DEMO)
    before = _everything(app)
    r = _patch(app, {"id": "a" * 200, "old": "Old.", "text": "New.", "expected_version": v1})
    assert r.status_code == 400, r.text
    assert isinstance(r.json()["detail"], str)
    assert _everything(app) == before


@pytest.mark.parametrize("body", [
    {"id": "{T}/0", "text": "New."},
    {"id": "{T}/0", "old": "Old."},
    {"old": "Old.", "text": "New."},
    {"id": "a" * 201, "old": "Old.", "text": "New."},
    {"id": "{T}/0", "old": "o" * 2001, "text": "New."},
    {"id": "{T}/0", "old": "Old.", "text": "t" * 2001},
    {"id": "{T}/0", "old": "Old.", "text": 5},
    {"id": "{T}/0", "old": None, "text": "New."},
], ids=["no-old", "no-text", "no-id", "id-201", "old-2001", "text-2001", "text-int", "old-null"])
def test_a_missing_or_over_long_field_is_a_422_and_writes_nothing(app_client, body):
    app = app_client
    v1 = app.store_via_save_story(DEMO)
    before = _everything(app)
    body = {k: _fill(v) for k, v in body.items()}
    r = _patch(app, {**body, "expected_version": v1})
    assert r.status_code == 422, r.text
    assert _everything(app) == before


def test_the_route_accepts_old_and_text_at_exactly_the_limit(app_client):
    app = app_client
    v1 = app.store_via_save_story(DEMO)
    tid = f"{_first()}/0"
    r = _patch(app, {"id": tid, "old": "o" * 2000, "text": "t" * 2000, "expected_version": v1})
    assert r.status_code == 200, r.text
    assert r.json() == {"id": tid, "text": "t" * 2000, "version": v1 + 1}
    assert htmlit_deck.load(app.sid)["story"] == _with(DEMO, text={tid: {"old": "o" * 2000, "text": "t" * 2000}})


# --- the Story view hides and keeps typed text ----------------------------------------------------------


def test_the_story_view_get_omits_the_typed_text(app_client):
    app = app_client
    v1 = app.store_via_save_story(_with(DEMO, lines=MY_LINES, text=MY_TEXT))
    r = app.client.get(STORY_URL, params={"session_id": app.sid})
    assert r.status_code == 200, r.text
    assert r.json() == {"story": DEMO, "version": v1}


def test_a_story_view_put_keeps_the_stored_text_and_never_writes_its_own(app_client):
    app = app_client
    app.store_via_save_story(_with(DEMO, lines=MY_LINES, text=MY_TEXT))
    got = app.client.get(STORY_URL, params={"session_id": app.sid}).json()
    edit = dict(got["story"], title="MK-STORY-EDIT")
    r = app.client.put(STORY_URL, json={"session_id": app.sid, "story": edit, "expected_version": got["version"]})
    assert r.status_code == 200, r.text
    assert htmlit_deck.load(app.sid)["story"] == _with(_medium(htmlit_deck.with_product_docs(edit, keep_from=edit)), lines=MY_LINES, text=MY_TEXT)

    # An edit that carries its own deck.text: the stored text wins.
    version = htmlit_deck.load(app.sid)["version"]
    own = _with(edit, text={f"{_first()}/0": {"old": "x", "text": "Written through the Story view."}})
    r = app.client.put(STORY_URL, json={"session_id": app.sid, "story": own, "expected_version": version})
    assert r.status_code == 200, r.text
    assert htmlit_deck.load(app.sid)["story"] == _with(_medium(htmlit_deck.with_product_docs(edit, keep_from=edit)), lines=MY_LINES, text=MY_TEXT)


def test_a_story_view_put_cannot_add_text_when_none_is_stored(app_client):
    app = app_client
    v1 = app.store_via_save_story(DEMO)
    own = _with(DEMO, text={f"{_first()}/0": {"old": "x", "text": "Written through the Story view."}})
    r = app.client.put(STORY_URL, json={"session_id": app.sid, "story": own, "expected_version": v1})
    assert r.status_code == 200, r.text
    assert htmlit_deck.load(app.sid)["story"] == _medium(htmlit_deck.with_product_docs(DEMO, keep_from=own))
