"""A topic ribbon beside the html-it deck (Robert point 1b, Requirement 4, Task 4): the backend half.

What is pinned here:

* ``htmlit_deck.topic_preview(story, topic_id)`` is the deck opened on that one topic settled, the export's own capture
  view: exactly ``_topic_document(render(story, "deck.html"), topic_id)``. A topic the deck lacks (an unknown id or one
  that is not a plain id) is a ``ValueError``, and so is a story the kit rejects.
* ``GET /api/sessions/{session_id}/htmlit/topics/{topic_id}.html`` serves that preview of the deck owner's stored story,
  after a ``CAN_VIEW`` check on the requested session, with the page policy (marker ``"page"``: ``frame-ancestors
  'self'``, ``SAMEORIGIN``, ``no-referrer``) and ``Cache-Control: no-store``. No story, an unknown topic, or an id that
  fails ``_TOPIC_ID`` is a 404; a malformed id is refused before any story read. A story the kit rejects gets the
  existing ``_FALLBACK_PAGE`` (Review Focus 5).
* The slides read's ``htmlit`` block gains ``topics``: ``[{"id", "label"}, ...]`` in deck order, from
  ``htmlit_deck.topics(story)``. A story the kit rejects still gets a block, with ``topics == []``, so the ribbon hides.

The fixtures are ``tests/unit/test_htmlit_routes.py``'s (Correction 5): the rollback suite's file-backed SQLite and
``_AppClient`` over ``TestClient(src.api.main.app)``, whose permission check records each ``(session, level)`` call.
The topics come from the real, vendored kit, never from a stand-in.

SABOTAGE (for the reviewer):
  - ``topics`` hard-coded, sorted, or read from the story's raw JSON  -> the two multi-topic block tests RED.
  - ``topics`` only from ``topic_count`` or ids without labels        -> the block tests RED (whole-list compare).
  - the block dropped (None) when the kit rejects the story           -> "rejected story still gets a block" RED.
  - ``topic_preview`` without the capture head, or on the wrong topic  -> the preview equality tests RED.
  - the route served with the deck marker (no frame-ancestors)        -> the headers test RED.
  - the id checked after ``htmlit_deck.load``                          -> the malformed-id tests RED (load fails them).
  - a topic the deck lacks answered with the fallback page or a 200   -> "unknown topic" RED.
  - the permission check on the owner instead of the requested id    -> the CAN_VIEW test RED.
  - a rejected story answered 404 or 500                               -> the fallback test RED.
"""
from __future__ import annotations

import json
import pathlib

import pytest
from fastapi import HTTPException

from src.api.routes import sessions as sessions_routes
from src.database.models.profile_contributor import PermissionLevel
from src.services import htmlit_deck
from tests.unit.test_generation_rollback import (  # noqa: F401  (fixtures)
    OWNER,
    _no_request_id_in_context,
    env,
)
from tests.unit.test_htmlit_routes import (
    FALLBACK,
    HSTS,
    PAGE_CSP,
    _AppClient,
    _assert_a_safe_404,
    _assert_no_marker,
    _raise,
)

FIX = pathlib.Path(__file__).parent / "fixtures" / "htmlit_stories"
POV = json.loads((FIX / "pov_example.json").read_text())  # 9 topics
DEMO = json.loads((FIX / "demo_example.json").read_text())  # 10 topics, one of them "live-demo"

#: The story html-it's own builder refuses (test_htmlit_routes.py's
#: test_a_stored_story_the_real_kit_rejects_gets_the_fallback_page; Correction 9).
OLD_STORY = {"title": "MK-OLD-STORY", "mode": "demo"}

#: Path tails after ``/htmlit/topics/`` that never name a plain topic id. Each must be a 404 before any story read.
#: Some reach the handler with an id that fails ``_TOPIC_ID``; the ones with a slash (raw or encoded) or no ``.html``
#: may be refused by the router instead. Either way no story is read.
MALFORMED_TAILS = (
    'ti"tle.html',          # a double quote
    "ti'tle.html",          # a single quote
    "ti%22tle.html",        # an encoded double quote
    "ti tle.html",          # a space
    "ti<tle.html",          # markup
    "-title.html",          # must start with a letter or digit
    "_title.html",
    "ti.tle.html",          # a dot inside the id
    "title%2Fsettled.html",  # an encoded slash
    "title/settled.html",   # a raw slash
    "..%2Fdeck.html",       # traversal (a raw "../" is normalised away by the client, so it is left out)
    ("t" * 81) + ".html",   # longer than _TOPIC_ID's 80
    ".html",                # empty id
    "title",                # no .html
    "title.htm",
)


@pytest.fixture
def app_client(env, monkeypatch):  # noqa: F811
    htmlit_deck.clear_build_cache()
    yield _AppClient(env, monkeypatch)
    htmlit_deck.clear_build_cache()


def _ids_and_labels(story) -> list:
    return [{"id": t.id, "label": t.label} for t in htmlit_deck.topics(story)]


def _topic(client: _AppClient, tail: str, sid=None):
    return client.client.get(f"/api/sessions/{sid or client.sid}/htmlit/topics/{tail}")


def _forbid_loads(monkeypatch):
    """Any story read fails the test."""
    def _load(session_id):
        pytest.fail(f"the story was read ({session_id!r}) for an id that is not a plain topic id")
    monkeypatch.setattr(htmlit_deck, "load", _load)


def _record_loads(monkeypatch):
    calls: list = []
    real = htmlit_deck.load

    def _load(session_id):
        calls.append(session_id)
        return real(session_id)

    monkeypatch.setattr(htmlit_deck, "load", _load)
    return calls


def _assert_page_policy(r):
    assert r.status_code == 200, (r.status_code, r.text[:200])
    assert r.headers["content-type"].startswith("text/html")
    assert r.headers["Content-Security-Policy"] == PAGE_CSP
    assert r.headers["X-Frame-Options"] == "SAMEORIGIN"
    assert r.headers["Referrer-Policy"] == "no-referrer"
    assert r.headers["Cache-Control"] == "no-store"
    assert r.headers["X-Content-Type-Options"] == "nosniff"
    assert r.headers["Strict-Transport-Security"] == HSTS
    assert "allow-same-origin" not in r.headers["Content-Security-Policy"]
    _assert_no_marker(r)


# ---------------------------------------------------------------------------
# topic_preview
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("story", [POV, DEMO], ids=["pov", "demo"])
def test_topic_preview_is_the_deck_opened_on_that_topic_settled(story):
    deck_html = htmlit_deck.render(story, "deck.html")
    tids = [t.id for t in htmlit_deck.topics(story)]
    assert len(tids) >= 9
    previews = {tid: htmlit_deck.topic_preview(story, tid) for tid in tids}
    for tid, preview in previews.items():
        assert preview == htmlit_deck._topic_document(deck_html, tid), tid
        assert f"history.replaceState(null,'',{json.dumps('#' + tid + '/settled')});" in preview
        assert "classList.add('htmlit-capture')" in preview
    # each topic its own document
    assert len(set(previews.values())) == len(tids)


@pytest.mark.parametrize("tid", ["no-such-topic", "live-demo", 'ti"tle', "title/settled", "", "../deck"])
def test_topic_preview_refuses_a_topic_the_deck_lacks(tid):
    # "live-demo" is DEMO's, not POV's
    assert "live-demo" in [t.id for t in htmlit_deck.topics(DEMO)]
    with pytest.raises(ValueError):
        htmlit_deck.topic_preview(POV, tid)


def test_topic_preview_of_a_story_the_kit_rejects_is_a_value_error():
    with pytest.raises(ValueError):
        htmlit_deck.topic_preview(OLD_STORY, "title")


# ---------------------------------------------------------------------------
# The slides read's htmlit block: topics
# ---------------------------------------------------------------------------
def test_the_block_lists_every_topic_with_its_label_in_deck_order(app_client):
    app_client.store(POV)
    block = app_client.slides().json()["htmlit"]
    expected = _ids_and_labels(POV)
    assert len(expected) == 9
    assert block["topics"] == expected
    assert [t["id"] for t in block["topics"]][:3] == ["title", "big-picture", "intro"]


def test_the_block_s_topics_follow_the_latest_story(app_client):
    app_client.store(POV)
    assert app_client.slides().json()["htmlit"]["topics"] == _ids_and_labels(POV)
    app_client.store(DEMO)
    topics = app_client.slides().json()["htmlit"]["topics"]
    assert topics == _ids_and_labels(DEMO) != _ids_and_labels(POV)
    assert len(topics) == 10


def test_a_contributor_reads_the_owner_s_topics(app_client):
    app_client.store(DEMO)
    contrib = app_client.env.contributor(app_client.sid)
    assert app_client.slides(sid=contrib).json()["htmlit"]["topics"] == _ids_and_labels(DEMO)


def test_a_story_the_real_kit_rejects_still_gets_a_block_with_no_topics(app_client):
    """Review Focus 5: no patching, html-it's own builder refuses this story."""
    with pytest.raises(ValueError):
        htmlit_deck.render(OLD_STORY, "deck.html")
    app_client.store(OLD_STORY)
    r = app_client.slides()
    assert r.status_code == 200, r.text
    block = r.json()["htmlit"]
    assert block is not None
    assert block["topics"] == []
    assert block["title"] == "MK-OLD-STORY" and block["version"] == 1 and block["mode"] == "demo"
    assert block["kit_version"] == htmlit_deck.kit_version()


def test_any_value_error_from_the_build_gives_no_topics_not_a_failed_block(app_client, monkeypatch):
    app_client.store(POV)
    monkeypatch.setattr(htmlit_deck, "topics", _raise(ValueError("MK-BUILD")))
    monkeypatch.setattr(htmlit_deck, "render", _raise(ValueError("MK-BUILD")))
    r = app_client.slides()
    assert r.status_code == 200, r.text
    block = r.json()["htmlit"]
    assert block is not None and block["topics"] == []
    assert block["title"] == POV["title"]


# ---------------------------------------------------------------------------
# The topic route
# ---------------------------------------------------------------------------
def test_the_topic_route_serves_each_topic_s_preview_under_the_page_policy(app_client):
    app_client.store(POV)
    for t in htmlit_deck.topics(POV):
        r = _topic(app_client, f"{t.id}.html?v=1")
        _assert_page_policy(r)
        assert r.text == htmlit_deck.topic_preview(POV, t.id), t.id
        assert json.dumps(f"#{t.id}/settled") in r.text
        assert "htmlit-capture" in r.text
        assert f'data-slide-id="{t.id}"' in r.text


def test_the_topic_route_follows_the_latest_story(app_client):
    app_client.store(POV)
    _assert_a_safe_404(_topic(app_client, "live-demo.html"))     # POV has no live-demo
    app_client.store(DEMO)
    r = _topic(app_client, "live-demo.html")
    _assert_page_policy(r)
    assert r.text == htmlit_deck.topic_preview(DEMO, "live-demo")
    r = _topic(app_client, "title.html")
    assert r.text == htmlit_deck.topic_preview(DEMO, "title") != htmlit_deck.topic_preview(POV, "title")


def test_the_topic_route_404s_without_a_story(app_client):
    _assert_a_safe_404(_topic(app_client, "title.html"))


@pytest.mark.parametrize("tid", ["no-such-topic", "Title", "title2", "big_picture"])
def test_a_topic_the_deck_lacks_is_a_safe_404_not_the_fallback(app_client, tid):
    app_client.store(POV)
    _assert_a_safe_404(_topic(app_client, f"{tid}.html"))
    # positive control: the same session serves a real topic
    _assert_page_policy(_topic(app_client, "title.html"))


@pytest.mark.parametrize("tail", MALFORMED_TAILS)
def test_a_malformed_topic_id_is_a_404_before_any_story_read(app_client, monkeypatch, tail):
    app_client.store(POV)
    _forbid_loads(monkeypatch)
    renders: list = []
    real_render = htmlit_deck.render
    monkeypatch.setattr(htmlit_deck, "render", lambda s, w: renders.append(w) or real_render(s, w))
    _assert_a_safe_404(_topic(app_client, tail))
    assert renders == [], f"{tail!r} reached a build"


def test_the_positive_control_for_the_malformed_ids_reads_the_story_once(app_client, monkeypatch):
    """The malformed-id tests above forbid any read; a plain id on the same session does read, once."""
    app_client.store(POV)
    loads = _record_loads(monkeypatch)
    _assert_page_policy(_topic(app_client, "title.html"))
    assert loads == [app_client.sid]


def test_the_permission_check_is_can_view_on_the_requested_session(app_client):
    app_client.store(POV)
    contrib = app_client.env.contributor(app_client.sid)
    assert _topic(app_client, "title.html").status_code == 200
    assert _topic(app_client, "intro.html", sid=contrib).status_code == 200
    assert app_client.permission_calls == [
        (app_client.sid, PermissionLevel.CAN_VIEW),
        (contrib, PermissionLevel.CAN_VIEW),
    ]


def test_a_contributor_session_serves_the_owner_s_topics(app_client):
    app_client.store(POV)
    contrib = app_client.env.contributor(app_client.sid)
    for tid in ("title", "story", "end"):
        r = _topic(app_client, f"{tid}.html", sid=contrib)
        _assert_page_policy(r)
        assert r.text == htmlit_deck.topic_preview(POV, tid)


def test_a_refused_viewer_never_reaches_the_story(app_client, monkeypatch):
    app_client.store(POV)
    loads = _record_loads(monkeypatch)
    monkeypatch.setattr("src.api.routes.sessions._check_deck_permission_for_session",
                        _raise(HTTPException(status_code=403, detail="no")))
    r = _topic(app_client, "title.html")
    assert r.status_code == 403
    assert loads == []
    assert POV["title"] not in r.text
    _assert_no_marker(r)


def test_a_missing_session_is_a_404_through_the_real_permission_check(app_client, monkeypatch):
    from src.api.routes import _authz

    monkeypatch.setattr("src.api.routes.sessions._check_deck_permission_for_session",
                        _authz._check_deck_permission_for_session)
    _assert_a_safe_404(_topic(app_client, "title.html", sid="rb-no-such-session"))


def test_a_stored_story_the_real_kit_rejects_gets_the_fallback_page(app_client):
    """Review Focus 5: no patching; the thumbnail route serves the existing fallback page, not a 404 or a 500."""
    with pytest.raises(ValueError):
        htmlit_deck.render(OLD_STORY, "deck.html")
    app_client.store(OLD_STORY)
    r = _topic(app_client, "title.html")
    _assert_page_policy(r)
    assert r.text == sessions_routes._FALLBACK_PAGE
    assert FALLBACK in r.text
