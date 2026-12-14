# ruff: noqa: F811 — fixtures are imported, then requested by name.
"""Task 16e, the server half: the typed ids of text runs and of a link's address (task-16e-constraints.md rules 6 to 8,
10 and 11, and rule 18's server tests; brief items 1 to 6 and Morgan's answer 1, approved on 2026-12-14).

What is pinned:

* Rule 7. ``with_text`` accepts three typed ids: ``<topic>/<path>`` (a leaf, as today), ``<topic>/<path>~<k>`` (a
  text run, ``k`` one to three digits) and ``<topic>/<path>@href`` (a link's address). ``_TEXT_ID`` itself is
  unchanged (the layout ids use it): it still refuses ``~`` and ``@``. A layout, hand (added) or deleted id with ``~``
  or ``@`` stays refused. Every other shape (``~`` with no digits, four digits, a sign, letters, two suffixes, ``@``
  with another name or in another case) is refused, as is a run or address id of a topic the deck lacks.
* Rule 10's server check. An ``@href`` text is ``""`` (html-it's own address again) or an ``https:``, ``http:`` (with a
  host) or ``mailto:`` address with no whitespace or control character, at most 2000 characters; anything else
  (``javascript:``, ``data:``, ``ftp:``, ``http:`` with no host, a space inside) is a ValueError, and through
  ``PATCH /api/slides/htmlit/text`` a 400 with nothing written. The id's element is not checked.
* Rules 6 and 11. A run's or an address's entry is stored in ``deck.text`` under its id like any typed text, survives a
  chat turn (``keep_person_edits``) and is carried by every served context (``deck.html``, a topic preview, the single
  file and every export document) in the ``tellr-text`` block. Expected GREEN today where only storage is involved.
* Rule 8. A typed label changes only its own entry: never another topic's text, never the story's own fields.

GAP RULINGS (test author, flagged in the report):
  - ``k`` with a leading zero (``~01``) is not pinned either way; ``~0`` to ``~999`` are accepted.
  - The scheme's case (``HTTPS://``) is not pinned; the tests send lower-case schemes only.
  - A ``mailto:`` with nothing after the colon is not pinned.
  - The refusal message is not pinned; the route's 400 carries ``with_text``'s own message, as today.

SABOTAGE (for the reviewer):
  - widen ``_TEXT_ID`` itself                        -> "_TEXT_ID is unchanged" and the layout/hand refusals RED.
  - accept any ``@href`` text                        -> every address refusal RED.
  - check the run's element on the server            -> nothing here (the deck is the only writer); boot is the guard.
"""
from __future__ import annotations

import copy
import json
import pathlib

import pytest

from src.services import htmlit_deck
from tests.unit.test_generation_rollback import OWNER, env  # noqa: F401  (a fixture)
from tests.unit.test_htmlit_text import (
    _block_map,
    _everything,
    _lock_is_free,
    _patch,
    _with,
    app_client,  # noqa: F401  (a fixture)
)

FIX = pathlib.Path(__file__).parent / "fixtures" / "htmlit_stories"
DEMO = json.loads((FIX / "demo_example.json").read_text())
POV = json.loads((FIX / "governance_pov.json").read_text())

PATH_TITLE = "intro/1.0.0.2.0.1.1.0"          # the first path row's title, "The story" (a leaf in a <button>)
CHECK_RUN = "intro/1.0.0.4.0.1~0"             # the first checklist row's words, beside its check mark
HEAD_RUN = "intro/0.1~0"                      # the intro heading's lead, beside its accent run
DOCS = "platform/1.0.2.0.1.0"                 # the docs link "Genie Ontology"
DOCS_HREF = DOCS + "@href"
OWN_HREF = "https://docs.databricks.com/aws/en/genie/genie-ontology"

GOOD_ADDRESSES = [
    "https://example.com/x",
    "http://example.com",
    "https://example.com/a?b=c#d",
    "mailto:someone@example.com",
    "https://" + "a" * (2000 - len("https://")),          # exactly 2000 characters
]
BAD_ADDRESSES = [
    ("javascript", "javascript:alert(1)"),
    ("javascript-upper", "JavaScript:alert(1)"),
    ("data", "data:text/html,<b>hi</b>"),
    ("ftp", "ftp://example.com/file"),
    ("file", "file:///etc/passwd"),
    ("no-scheme", "example.com/x"),
    ("relative", "/docs/x"),
    ("http-no-host", "http:foo"),
    ("http-empty-host", "http://"),
    ("https-empty-host", "https:///x"),
    ("space-inside", "https://exa mple.com"),
    ("leading-space", " https://example.com"),
    ("tab", "https://example.com/\tx"),
    ("nbsp", "https://example.com/ x"),
    ("too-long", "https://" + "a" * (2001 - len("https://"))),
    ("only-spaces", "   "),
]


@pytest.fixture(autouse=True)
def _fresh_cache():
    htmlit_deck.clear_build_cache()
    yield
    htmlit_deck.clear_build_cache()


# --- rule 7: the three typed ids -------------------------------------------------------------------------------------


@pytest.mark.parametrize("text_id", [CHECK_RUN, HEAD_RUN, "intro/1.0.0.4.0.3~2", "title/0~999", "intro/1.2.3~10"])
def test_with_text_accepts_a_run_id_and_stores_it_in_deck_text(text_id):
    out = htmlit_deck.with_text(DEMO, text_id, "Own words.", "Typed words.")
    assert out["deck"]["text"] == {text_id: {"old": "Own words.", "text": "Typed words."}}
    assert htmlit_deck.texts(out) == {text_id: {"old": "Own words.", "text": "Typed words."}}
    rest = copy.deepcopy(out)
    rest["deck"].pop("text")
    assert rest == DEMO, "nothing else in the story changes"


@pytest.mark.parametrize("address", GOOD_ADDRESSES, ids=["https", "http", "query", "mailto", "2000-chars"])
def test_with_text_accepts_an_address_id_with_a_valid_address(address):
    out = htmlit_deck.with_text(DEMO, DOCS_HREF, OWN_HREF, address)
    assert out["deck"]["text"] == {DOCS_HREF: {"old": OWN_HREF, "text": address}}


def test_an_empty_address_puts_back_html_it_s_own_by_deleting_the_entry():
    stored = htmlit_deck.with_text(DEMO, DOCS_HREF, OWN_HREF, "https://example.com/mine")
    assert htmlit_deck.with_text(stored, DOCS_HREF, "https://example.com/mine", "") == DEMO


def test_a_leaf_id_still_works_as_today():
    out = htmlit_deck.with_text(DEMO, PATH_TITLE, "The story", "Our story")
    assert out["deck"]["text"] == {PATH_TITLE: {"old": "The story", "text": "Our story"}}


@pytest.mark.parametrize("text_id", [
    "intro/1.0~", "intro/1.0~1000", "intro/1.0~-1", "intro/1.0~a", "intro/1.0~0~1", "intro/1.0~0@href",
    "intro/1.0@href~0", "intro/1.0@HREF", "intro/1.0@src", "intro/1.0@", "intro/1.0@href@href", "intro/~0", "intro~0",
    "intro/1.0 ~0", "intro/1.0~0\n", "intro/1.0@href\n", "nope/1.0~0", "nope/1.0@href", "intro/1.0#0",
])
def test_with_text_refuses_every_other_id_shape_and_an_unknown_topic(text_id):
    before = copy.deepcopy(DEMO)
    with pytest.raises(ValueError):
        htmlit_deck.with_text(DEMO, text_id, "Own.", "Typed.")
    assert DEMO == before


def test_text_id_itself_is_unchanged_and_still_refuses_runs_and_addresses():
    assert htmlit_deck._TEXT_ID.pattern == r"^([A-Za-z0-9][A-Za-z0-9_-]{0,79})/(\d{1,3}(?:\.\d{1,3}){0,15})$"
    for text_id in (CHECK_RUN, DOCS_HREF):
        assert htmlit_deck._TEXT_ID.fullmatch(text_id) is None, text_id
    assert htmlit_deck._TEXT_ID.fullmatch(PATH_TITLE) is not None


@pytest.mark.parametrize("suffix", ["~0", "@href"])
def test_a_layout_hand_or_deleted_id_with_a_run_or_address_suffix_stays_refused(suffix):
    with pytest.raises(ValueError):
        htmlit_deck.with_layout(DEMO, "intro/1.0.0.4.0.1" + suffix, {"translate": "4px 0px"})
    with pytest.raises(ValueError):
        htmlit_deck.with_layout(DEMO, "intro/h1" + suffix, {"translate": "4px 0px"})
    with pytest.raises(ValueError):
        htmlit_deck.with_deleted(DEMO, "intro/1.0.0.4.0.1" + suffix, {"tag": "div"})
    with pytest.raises(ValueError):
        htmlit_deck.with_added(DEMO, "intro/h1" + suffix, {"kind": "text", "text": "Text"})


# --- rule 10's server check ------------------------------------------------------------------------------------------


@pytest.mark.parametrize("label, address", BAD_ADDRESSES, ids=[b[0] for b in BAD_ADDRESSES])
def test_with_text_refuses_an_address_that_is_not_empty_or_valid(label, address):
    before = copy.deepcopy(DEMO)
    with pytest.raises(ValueError):
        htmlit_deck.with_text(DEMO, DOCS_HREF, OWN_HREF, address)
    assert DEMO == before


def test_the_address_check_applies_only_to_address_ids():
    """A run or a leaf takes any one-line text (Task 8's rule), even one that looks like a script address."""
    for text_id in (PATH_TITLE, CHECK_RUN):
        out = htmlit_deck.with_text(DEMO, text_id, "Own.", "javascript:alert(1)")
        assert out["deck"]["text"][text_id]["text"] == "javascript:alert(1)"


def test_the_address_id_s_element_is_not_checked_against_the_markup():
    """Rule 10: the id's element is not checked (the deck is the only writer; boot apply is the guard)."""
    out = htmlit_deck.with_text(DEMO, "platform/9.9.9@href", "https://example.com/own", "https://example.com/new")
    assert out["deck"]["text"] == {"platform/9.9.9@href": {"old": "https://example.com/own",
                                                            "text": "https://example.com/new"}}


@pytest.mark.parametrize("label, address", [b for b in BAD_ADDRESSES if b[0] in ("javascript", "data", "ftp",
                                                                                   "http-no-host", "space-inside")],
                         ids=["javascript", "data", "ftp", "http-no-host", "space-inside"])
def test_the_text_route_answers_a_refused_address_with_a_400_and_writes_nothing(app_client, label, address):
    app = app_client
    v1 = app.store_via_save_story(DEMO)
    before = _everything(app)
    with pytest.raises(ValueError) as own:
        htmlit_deck.with_text(copy.deepcopy(DEMO), DOCS_HREF, OWN_HREF, address)
    r = _patch(app, {"id": DOCS_HREF, "old": OWN_HREF, "text": address, "expected_version": v1})
    assert r.status_code == 400, r.text
    assert r.json()["detail"] == str(own.value)
    assert _everything(app) == before
    assert _lock_is_free(app.sid)


@pytest.mark.parametrize("text_id, old, text", [
    (CHECK_RUN, "A first use case", "MK first use case"),
    (HEAD_RUN, "Today's session,", "MK Today's session,"),
    (DOCS_HREF, OWN_HREF, "https://example.com/mine"),
])
def test_the_text_route_saves_a_run_and_an_address_and_the_served_deck_carries_it(app_client, text_id, old, text):
    app = app_client
    v1 = app.store_via_save_story(DEMO)
    r = _patch(app, {"id": text_id, "old": old, "text": text, "expected_version": v1})
    assert r.status_code == 200, r.text
    assert r.json() == {"id": text_id, "text": text, "version": v1 + 1}
    assert htmlit_deck.load(app.sid)["story"] == _with(DEMO, text={text_id: {"old": old, "text": text}})
    served = app.get_file("deck.html")
    assert served.status_code == 200
    assert _block_map(served.text) == {text_id: {"old": old, "text": text}}
    # a blank text puts back html-it's own
    r = _patch(app, {"id": text_id, "old": text, "text": "", "expected_version": v1 + 1})
    assert r.status_code == 200, r.text
    assert htmlit_deck.load(app.sid)["story"] == DEMO


# --- rules 6, 8 and 11: stored like any typed text -------------------------------------------------------------------

TYPED = {
    PATH_TITLE: {"old": "The story", "text": "MK story"},
    "intro/1.0.0.2.0.1.1.1": {"old": "A hospital, one morning", "text": "MK subtitle"},
    CHECK_RUN: {"old": "A first use case", "text": "MK first use case"},
    HEAD_RUN: {"old": "Today's session,", "text": "MK session,"},
    DOCS: {"old": "Genie Ontology", "text": "MK Ontology"},
    DOCS_HREF: {"old": OWN_HREF, "text": "https://example.com/mine"},
}


def _typed_story(base=DEMO) -> dict:
    story = base
    for text_id, entry in TYPED.items():
        story = htmlit_deck.with_text(story, text_id, entry["old"], entry["text"])
    return story


@pytest.mark.parametrize("base", [DEMO, POV], ids=["demo", "pov"])
def test_every_typed_id_kind_lives_side_by_side_in_deck_text(base):
    story = _typed_story(base) if base is DEMO else base
    if base is POV:
        story = htmlit_deck.with_text(POV, CHECK_RUN, "A first use case", "MK first")
        story = htmlit_deck.with_text(story, DOCS_HREF, OWN_HREF, "mailto:team@example.com")
        assert htmlit_deck.texts(story) == {CHECK_RUN: {"old": "A first use case", "text": "MK first"},
                                            DOCS_HREF: {"old": OWN_HREF, "text": "mailto:team@example.com"}}
    else:
        assert htmlit_deck.texts(story) == TYPED


def test_a_chat_turn_keeps_every_run_and_address_entry():
    stored = _typed_story()
    model = copy.deepcopy(DEMO)
    model["deck"]["intro"] = {**model["deck"].get("intro", {}), "decide": ["Model row one", "Model row two"]}
    kept = htmlit_deck.keep_person_edits(model, stored, pasted=False)
    assert htmlit_deck.texts(kept) == TYPED
    assert kept["deck"]["intro"]["decide"] == ["Model row one", "Model row two"], "the model's own fields stay its own"


def test_the_story_view_drops_the_typed_entries_and_keeps_html_it_s_fields():
    out = htmlit_deck.story_for_editing(_typed_story())
    assert "text" not in out.get("deck", {})


def test_every_served_context_carries_runs_and_addresses_in_the_text_block():
    story = _typed_story()
    assert _block_map(htmlit_deck.render(story, "deck.html")) == TYPED
    for tid in ("intro", "platform"):
        assert _block_map(htmlit_deck.topic_preview(story, tid)) == TYPED
    assert _block_map(htmlit_deck.single_file_html(story)) == TYPED
    docs = htmlit_deck.export_documents(story)
    assert docs and all(_block_map(d["html"]) == TYPED for d in docs)


def test_a_typed_label_changes_only_its_own_entry_never_another_topic_or_the_story_fields():
    """Rule 8: the path-row title repeats the story topic's name, but typing it changes only its own entry."""
    story = htmlit_deck.with_text(DEMO, PATH_TITLE, "The story", "Our story")
    assert story["deck"]["text"] == {PATH_TITLE: {"old": "The story", "text": "Our story"}}
    rest = copy.deepcopy(story)
    rest["deck"].pop("text")
    assert rest == DEMO, "no story field (intro.decide, intro.demo_label, a topic's title) changes"
    plain = htmlit_deck.render(DEMO, "deck.html")
    typed = htmlit_deck.render(story, "deck.html")
    at = typed.index('id="tellr-text"')
    start = typed.rindex("<script", 0, at)
    end = typed.index("</script>", at) + len("</script>")
    assert typed[:start] + typed[end:] == plain, "the built deck is html-it's own plus the block alone"
