"""Task 15 rework, ruling R-a: the slides read always carries ``slides``.

The defect: reopening an html-it deck crashed the editor (``Cannot read properties of
undefined (reading 'length')``). Task 7's ``save_story`` writes a ``session_slide_decks``
row with no ``deck_json`` and no ``session_slides`` rows, so
``SessionManager.get_slide_deck`` takes its third path ("basic info without slides
array") and returns a dict with NO ``slides`` key. ``GET /api/sessions/{id}/slides``
handed that dict to the browser as ``slide_deck``, whose ``SlideDeck`` type declares
``slides`` non-optional, and the first reader of ``slideDeck.slides.length`` threw.

Pinned here:

* The slides read for an html-it deck (deck row, no deck_json, no slide rows) answers
  ``slide_deck["slides"] == []`` beside its ``htmlit`` block.
* The same holds for a slides deck on the same third path (deck row, no rows, no blob,
  no story): a deck read between its architecture turn and its first slide.
* ``SessionManager.get_slide_deck`` itself is unchanged: its third path still has no
  ``slides`` key (existing tests pin that key set; these tests assert it too, so they
  prove they exercise that path rather than some other one).
* The rest of the deck dict is what it was: the third path's keys stay, and
  ``html_content`` is still dropped for the browser.

Arrange: ``app_client`` from ``tests/unit/test_htmlit_routes.py`` (the rollback suite's
real file-backed SQLite behind ``TestClient(app)``, the permission check a no-op) and
its ``store_via_save_story``. This module's name contains ``htmlit``, so Ruling R1's
autouse fixture leaves the real ``session_kind`` in place.

SABOTAGE (for the reviewer):
  * no ``slides`` default in ``get_session_slides``            -> every "carries slides" test RED.
  * the default added only when an ``htmlit`` block exists     -> the slides-deck test RED.
  * the default added inside ``SessionManager.get_slide_deck`` -> the "unchanged" guards RED
    (and the existing ``test_deck_read_path_keys.py`` pins).
"""

from __future__ import annotations

import pytest

from src.api.services.session_manager import SessionManager
from src.database.models import SessionSlideDeck
from src.services import htmlit_deck
from tests.unit.test_generation_rollback import (  # noqa: F401  (fixtures)
    OWNER,
    _no_request_id_in_context,
    env,
)
from tests.unit.test_htmlit_routes import (  # noqa: F401  (fixture)
    POV,
    app_client,
)

#: The third path's key set as the defect report lists it, after the slides read
#: drops ``html_content``. ``slides`` is the one key R-a adds.
THIRD_PATH_KEYS = {
    "title",
    "scripts_content",
    "slide_count",
    "created_by",
    "created_at",
    "modified_by",
    "modified_at",
    "version",
    "deck_spec",
    "findings",
}


def _add_bare_deck_row(app_client, *, title: str) -> None:
    """A slides deck between its architecture turn and its first slide: a deck row with no
    ``deck_json``, no ``session_slides`` rows and no html-it story (the pre-fan-out write)."""
    db = app_client.env.factory()
    try:
        db.add(
            SessionSlideDeck(
                session_id=app_client.env.pk(app_client.sid),
                title=title,
                html_content="",
                slide_count=0,
                version=1,
            )
        )
        db.commit()
    finally:
        db.close()


def _assert_on_the_third_path(sid: str) -> None:
    """``get_slide_deck`` itself still returns the slides-less third-path dict (unchanged)."""
    deck = SessionManager().get_slide_deck(sid)
    assert deck is not None, "precondition: the session has a deck row"
    assert "slides" not in deck, "precondition: this must exercise the no-rows, no-blob path"


# ---------------------------------------------------------------------------
# An html-it deck
# ---------------------------------------------------------------------------
def test_an_html_it_deck_s_slides_read_carries_an_empty_slides_list_beside_its_block(app_client):
    app_client.store_via_save_story(POV)
    _assert_on_the_third_path(app_client.sid)

    r = app_client.slides()
    assert r.status_code == 200, r.text
    body = r.json()
    deck = body["slide_deck"]
    assert deck is not None, "the html-it deck row is returned as slide_deck"
    assert "slides" in deck, f"slide_deck has no 'slides' key: {sorted(deck)}"
    assert deck["slides"] == []

    block = body["htmlit"]
    assert block is not None, "the html-it block is still there"
    assert block["version"] == 1 and block["title"] == POV["title"]


def test_an_html_it_deck_keeps_its_other_keys_and_still_drops_the_knitted_html(app_client):
    app_client.store_via_save_story(POV)
    deck = app_client.slides().json()["slide_deck"]
    assert set(deck) == THIRD_PATH_KEYS | {"slides"}, sorted(deck)
    assert deck["slide_count"] == htmlit_deck.topic_count(POV)
    assert deck["title"] == POV["title"]


def test_a_contributor_reading_the_owner_s_html_it_deck_gets_the_slides_list_too(app_client):
    app_client.store_via_save_story(POV)
    contrib = app_client.env.contributor(app_client.sid)
    body = app_client.slides(sid=contrib).json()
    assert body["slide_deck"]["slides"] == []
    assert body["htmlit"]["title"] == POV["title"]


# ---------------------------------------------------------------------------
# A slides deck on the same third path (no html-it story)
# ---------------------------------------------------------------------------
def test_a_slides_deck_with_a_row_and_no_slides_yet_carries_an_empty_slides_list(app_client):
    _add_bare_deck_row(app_client, title="Architecture only")
    _assert_on_the_third_path(app_client.sid)

    r = app_client.slides()
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["htmlit"] is None, "precondition: no html-it story, so this is a slides deck"
    deck = body["slide_deck"]
    assert deck is not None
    assert "slides" in deck, f"slide_deck has no 'slides' key: {sorted(deck)}"
    assert deck["slides"] == []
    assert set(deck) == THIRD_PATH_KEYS | {"slides"}, sorted(deck)
    assert deck["title"] == "Architecture only"


# ---------------------------------------------------------------------------
# Controls: what R-a must not change (green today)
# ---------------------------------------------------------------------------
def test_a_session_with_no_deck_row_still_answers_a_null_deck(app_client):
    body = app_client.slides().json()
    assert body["slide_deck"] is None
    assert body["htmlit"] is None


@pytest.mark.parametrize("story_writer", ["save_story", "none"])
def test_the_session_manager_s_third_path_is_unchanged(app_client, story_writer):
    """R-a lives in the route, never in ``get_slide_deck`` (its key set is pinned elsewhere)."""
    if story_writer == "save_story":
        app_client.store_via_save_story(POV)
    else:
        _add_bare_deck_row(app_client, title="Architecture only")
    app_client.slides()  # the read itself must not write a ``slides`` key back anywhere
    deck = SessionManager().get_slide_deck(app_client.sid)
    assert "slides" not in deck
    assert set(deck) == THIRD_PATH_KEYS | {"html_content"}, sorted(deck)
