# ruff: noqa: F811 — fixtures are imported, then requested by name.
"""The whole-branch review's server findings for the html-it work (final-review.md, 2026-12-11).

What is pinned here:

* M5. A topic preview (a ribbon thumbnail) carries the look's colours and logo but no ``@font-face``: a 134 px
  thumbnail needs no web font, and every thumbnail is the whole deck. The deck itself keeps the fonts.
* M6. A Story view PUT cannot add ``deck.look`` or ``deck.lines`` when none is stored (``save_story_edit`` keeps the
  person edits with ``pasted=False``). The text and layout cases are in ``test_htmlit_text.py`` and
  ``test_htmlit_layout.py``.
* M7. A chat turn puts back the person edits stored when it WRITES, not the ones it read when it started: an edit
  saved while the model was thinking survives the turn.

SABOTAGE (for the reviewer):
  - ``topic_preview`` brands with the fonts                         -> "a topic preview has no font-face" RED.
  - ``save_story_edit`` with ``pasted=True``                         -> both "cannot add" tests RED.
  - the story writer keeps the edits from the story read at its start -> "an edit saved during the turn" RED.
"""
from __future__ import annotations

import copy
import json
import pathlib

import pytest

from src.services import htmlit_deck
from src.services.graph.state import scoped
from tests.unit.conftest_design_system import png_bytes
from tests.unit.conftest_graph import graph_env  # noqa: F401 (a fixture)
from tests.unit.test_generation_rollback import (  # noqa: F401  (fixtures)
    OWNER,
    _no_request_id_in_context,
    env,
)
from tests.unit.test_htmlit_brand import (
    BRIEF_TOKENS,
    REG,
    _asset,
    _brand_css,
    _brand_module,
    _brand_of,
    _clear_brand_cache,
    _faces,
    _fam,
    _light,
    _make_ds,
    _variant,
)
from tests.unit.test_htmlit_routes import _AppClient
from tests.unit.test_htmlit_storage import write_story_row
from tests.unit.test_htmlit_story_writer import writer_env  # noqa: F401 (a fixture)

FIX = pathlib.Path(__file__).parent / "fixtures" / "htmlit_stories"
DEMO = json.loads((FIX / "demo_example.json").read_text())  # 10 topics
POV = json.loads((FIX / "pov_example.json").read_text())  # 9 topics

STORY_URL = "/api/slides/htmlit/story"
MY_LINES = {"title/settled": "Mine.", "close/notes": "Also mine."}


@pytest.fixture(autouse=True)
def _fresh_caches():
    htmlit_deck.clear_build_cache()
    _clear_brand_cache()
    yield
    htmlit_deck.clear_build_cache()
    _clear_brand_cache()


@pytest.fixture
def app_client(env, monkeypatch):
    app = _AppClient(env, monkeypatch)
    # The story route lives in slides.py, so the permission check is slides.py's own name.
    import src.api.routes.sessions as sessions_routes

    monkeypatch.setattr(
        "src.api.routes.slides._check_deck_permission_for_session", sessions_routes._check_deck_permission_for_session
    )
    yield app


def _with(story: dict, **deck_keys) -> dict:
    out = copy.deepcopy(story)
    out.setdefault("deck", {}).update(copy.deepcopy(deck_keys))
    return out


def _first(story=DEMO) -> str:
    return htmlit_deck.topics(story)[0].id


# --- M6: a Story view PUT cannot add a look or lines ---------------------------------------------------------


def test_a_story_view_put_cannot_add_a_look_when_none_is_stored(app_client):
    app = app_client
    ds_id = _make_ds(app.env, tokens=BRIEF_TOKENS)
    v1 = app.store_via_save_story(DEMO)
    own = _with(DEMO, look={"design_system_id": ds_id})
    r = app.client.put(STORY_URL, json={"session_id": app.sid, "story": own, "expected_version": v1})
    assert r.status_code == 200, r.text
    assert htmlit_deck.load(app.sid)["story"] == DEMO


def test_a_story_view_put_cannot_add_lines_when_none_are_stored(app_client):
    app = app_client
    v1 = app.store_via_save_story(DEMO)
    own = _with(DEMO, lines=MY_LINES)
    assert htmlit_deck.lines(own) == MY_LINES, "positive control: every line id is one the deck has"
    r = app.client.put(STORY_URL, json={"session_id": app.sid, "story": own, "expected_version": v1})
    assert r.status_code == 200, r.text
    assert htmlit_deck.load(app.sid)["story"] == DEMO
