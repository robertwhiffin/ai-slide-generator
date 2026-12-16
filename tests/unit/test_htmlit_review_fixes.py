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


# Task 17a (contract C1): every story a turn or a Story view save stores carries its effective deck.builds. A story
# with no field builds as Medium, on big-picture and story.
MEDIUM = {"level": "medium", "topics": ["big-picture", "story"]}


def _medium(story: dict) -> dict:
    """*story* as it is stored after a turn or a Story view save: with exactly the Medium default deck.builds."""
    out = copy.deepcopy(story)
    out.setdefault("deck", {})["builds"] = copy.deepcopy(MEDIUM)
    return out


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


# --- M5: no web fonts in a topic preview ---------------------------------------------------------------------


def _fonted_look(env) -> int:
    fonts = {"families": [_fam("Acme Sans", ["font-sans"], [_variant("400", "normal", "fonts/acme-sans.woff2")])]}
    return _make_ds(env, tokens=BRIEF_TOKENS, fonts=fonts, assets=[
        _asset("font", "acme-sans.woff2", "font/woff2", REG),
        _asset("logo", "logo.png", "image/png", png_bytes()),
    ])


def test_a_topic_preview_has_no_font_face_but_keeps_the_look_s_colours_and_logo(env):
    ds_id = _fonted_look(env)
    story = _with(DEMO, look={"design_system_id": ds_id})
    brand = _brand_of(env, ds_id)
    assert len(brand.font_faces) == 1, "positive control: the look has a web font"
    deck_css = _brand_css(_brand_module().apply_brand(htmlit_deck.render(story, "deck.html"), brand))
    assert len(_faces(deck_css)) == 1

    for tid in (_first(story), htmlit_deck.topics(story)[-1].id):
        preview = htmlit_deck.topic_preview(story, tid)
        assert "@font-face" not in preview
        assert "font/woff2" not in preview
        assert preview.count('id="tellr-brand"') == 1
        css = _brand_css(preview)
        assert _faces(css) == []
        assert _light(css) == _light(deck_css) and _light(css)["--accent"] == "#0055AA"
        assert '<img class="lockup"' in preview


def test_the_deck_and_the_export_keep_the_look_s_web_font(app_client):
    app = app_client
    ds_id = _fonted_look(app.env)
    story = _with(DEMO, look={"design_system_id": ds_id})
    app.store(story)
    r = app.get_file("deck.html")
    assert r.status_code == 200
    assert len(_faces(_brand_css(r.text))) == 1
    for doc in htmlit_deck.export_documents(story):
        assert len(_faces(_brand_css(doc["html"]))) == 1
    tid = _first(story)
    r = app.client.get(f"/api/sessions/{app.sid}/htmlit/topics/{tid}.html")
    assert r.status_code == 200, r.text
    assert "@font-face" not in r.text and r.text.count('id="tellr-brand"') == 1


# --- M6: a Story view PUT cannot add a look or lines ---------------------------------------------------------


def test_a_story_view_put_cannot_add_a_look_when_none_is_stored(app_client):
    app = app_client
    ds_id = _make_ds(app.env, tokens=BRIEF_TOKENS)
    v1 = app.store_via_save_story(DEMO)
    own = _with(DEMO, look={"design_system_id": ds_id})
    r = app.client.put(STORY_URL, json={"session_id": app.sid, "story": own, "expected_version": v1})
    assert r.status_code == 200, r.text
    assert htmlit_deck.load(app.sid)["story"] == _medium(htmlit_deck.with_product_docs(DEMO, keep_from=own))


def test_a_story_view_put_cannot_add_lines_when_none_are_stored(app_client):
    app = app_client
    v1 = app.store_via_save_story(DEMO)
    own = _with(DEMO, lines=MY_LINES)
    assert htmlit_deck.lines(own) == MY_LINES, "positive control: every line id is one the deck has"
    r = app.client.put(STORY_URL, json={"session_id": app.sid, "story": own, "expected_version": v1})
    assert r.status_code == 200, r.text
    assert htmlit_deck.load(app.sid)["story"] == _medium(htmlit_deck.with_product_docs(DEMO, keep_from=own))


# --- M7: a turn keeps the edits stored when it writes ---------------------------------------------------------


def test_an_edit_saved_during_the_turn_survives_it(writer_env, monkeypatch):
    first = htmlit_deck.topics(POV)[0].id
    at_start = {f"{first}/0": {"old": "The slide's words.", "text": "Typed before the turn."}}
    during = {f"{first}/0": {"old": "The slide's words.", "text": "Typed while the model was thinking."},
              f"{first}/1": {"old": "More words.", "text": "A second typed text."}}
    writer_env.store(_with(POV, lines=MY_LINES, text=at_start))

    adapter = writer_env.base.rt.adapter
    real_invoke = adapter.invoke

    def invoke_after_a_save(**kw):
        # The person saves while the model call runs: the stored story now carries newer edits.
        stored = htmlit_deck.load(writer_env.session_id)["story"]
        write_story_row(writer_env.session_id, _with(stored, text=during, look={"design_system_id": 77}))
        return real_invoke(**kw)

    monkeypatch.setattr(adapter, "invoke", invoke_after_a_save)
    # Task 15: a lower-case marker title, because "MK-REVISED" reads as unexpanded acronyms and now retries.
    revised = dict(copy.deepcopy(POV), title="Revised title")
    run = writer_env.run(answers=[{"story": copy.deepcopy(revised)}], intent="edit")
    assert run.model_calls == 1
    assert run.updates == {"htmlit_saved": scoped(run.turn_id, True)}

    stored = htmlit_deck.load(run.session_id)
    expected = _medium(htmlit_deck.with_product_docs(copy.deepcopy(revised)))
    expected["deck"]["lines"] = MY_LINES
    expected["deck"]["text"] = during
    expected["deck"]["look"] = {"design_system_id": 77}
    assert stored["version"] == 3 and stored["story"] == expected
