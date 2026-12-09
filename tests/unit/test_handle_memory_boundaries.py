"""The handles a slide's saves dropped stay on the server: readers drop them, storage keeps them.

``update_slide`` remembers, in the stored slide's html, the asset handles a hand save dropped (a
trailing ``<!--tellr-dropped-handles ... -->`` comment), so an undo that sends their ``data:`` URIs
back stores the handles again. The stage compares the html it is served with the html it sent, and
a slide it did not send rebuilds its record and clears the user's undo history, so no reader may
ship the memory: what a reader receives for a slide is byte for byte what it would be without it.

Driven through the same real entry points as the page-number tokens
(``test_slide_number_token_boundaries.py``, whose harness this reuses): the HTTP readers, the read
every export makes, the version preview and the restore response, MCP ``get_deck``, SSE
``slide_ready`` and ``/chat/poll``. The rows, the version snapshots and the cache keep the memory,
since it is the slide's: only outgoing copies lose it.

Every oracle is a literal built here, never a value computed by the code under test.
"""
from __future__ import annotations

import json

import pytest

from src.api.services.slide_repository import SlideWriter
from tests.integration.test_savepoint_e2e import (  # noqa: F401 — pytest fixtures
    client,
    mock_user,
    reset_singletons,
    test_db,
    test_db_engine,
    test_db_factory,
)
from tests.unit.conftest_graph import graph_env  # noqa: F401 — graph_env is a fixture
from tests.unit.test_slide_number_token_boundaries import (  # noqa: F401 — api is a fixture
    MARKERS,
    POLL_SID,
    READERS,
    SPEC_SLIDES,
    _commit,
    _deck_dict,
    _htmls,
    _numbered,
    _poll_world,
    _release,
    _release_state,
    _render_mcp,
    _row_htmls,
    _seeded,
    _slide,
    _spec_json,
    _version_snapshots,
    api,
    mcp_db,
)

#: The memory exactly as ``update_slide`` writes it: brace-less handles, at the end of the html.
MEMORY = "<!--tellr-dropped-handles image:Ab_c-12 ds-asset:7 -->"
MEMORY_PREFIX = "<!--tellr-dropped-handles"


def _remembering(marker: str) -> str:
    return _slide(marker) + MEMORY


@pytest.mark.parametrize("read", READERS)
def test_a_reader_receives_each_slide_without_the_memory(api, test_db_factory, mock_user, read):
    stored = [_remembering(m) for m in MARKERS]
    session_id = _seeded(api, test_db_factory, stored)

    received = read(api, session_id)

    assert received == [
        _slide("MK-ALPHA", _numbered(1, 3)),
        _slide("MK-BRAVO", _numbered(2, 3)),
        _slide("MK-CHARLIE", _numbered(3, 3)),
    ]
    # Storage keeps it: the reader dropped it from its outgoing copy only.
    assert _row_htmls(test_db_factory, session_id) == stored
    for snapshot in _version_snapshots(test_db_factory, session_id):
        assert json.loads(snapshot)["slides"][0]["html"] == stored[0]


def test_get_api_slides_ships_no_memory_anywhere_in_the_response(api, test_db_factory, mock_user):
    """GET /api/slides also carries the knitted ``html_content``, which holds every slide's html."""
    session_id = _seeded(api, test_db_factory, [_remembering(m) for m in MARKERS])

    response = api.get("/api/slides", params={"session_id": session_id})

    assert response.status_code == 200, response.text
    assert "MK-BRAVO" in response.json().get("html_content", ""), "ENTRY: the knitted html is sent"
    assert MEMORY_PREFIX not in response.text


def test_a_chat_response_ships_no_memory_in_its_deck_or_its_knitted_html():
    """A turn's response carries the deck and the knitted ``raw_html`` (ChatService's response
    substitution, which the turn's answer, every slide mutation and GET /api/slides go through)."""
    from src.api.services.chat_service import ChatService

    service = ChatService.__new__(ChatService)
    knitted = "<html><body>" + "".join(_remembering(m) for m in MARKERS) + "</body></html>"
    deck = {"slides": [{"html": _remembering(m)} for m in MARKERS], "html_content": knitted}

    out_deck, out_raw = service._substitute_images_for_response(
        deck, knitted, session_id="no-such-session"
    )

    assert out_raw == "<html><body>" + "".join(_slide(m) for m in MARKERS) + "</body></html>"
    assert MEMORY_PREFIX not in json.dumps(out_deck)
    assert out_deck["slides"][1]["html"] == _slide("MK-BRAVO", _numbered(2, 3))


def test_the_internal_deck_read_and_the_cache_keep_the_memory(api, test_db_factory, mock_user):
    from src.api.services.chat_service import get_chat_service
    from src.api.services.session_manager import get_session_manager

    stored = [_remembering(m) for m in MARKERS]
    session_id = _seeded(api, test_db_factory, stored)
    api.get(f"/api/sessions/{session_id}/slides")

    assert _htmls(get_session_manager().get_slide_deck(session_id)["slides"]) == stored
    cached = get_chat_service()._get_or_load_deck(session_id)
    assert [s.html for s in cached.slides] == stored


def test_the_mcp_preview_carries_no_memory(mcp_db):
    result = _render_mcp(mcp_db, _deck_dict([_remembering(m) for m in MARKERS]))

    preview = result.preview_html
    assert preview is not None
    for position, marker in enumerate(MARKERS, start=1):
        assert _slide(marker, _numbered(position, 3)) in preview
    assert MEMORY_PREFIX not in preview


def test_slide_ready_carries_no_memory(graph_env):
    stored = {p: _remembering(MARKERS[p]) for p in range(3)}
    _commit(graph_env, stored)

    events = _release(graph_env, _release_state(graph_env, covered=range(3), landed=range(3)))

    assert [e.position for e in events] == [0, 1, 2], "ENTRY: three slides released"
    assert [e.html for e in events] == [
        _slide("MK-ALPHA", _numbered(1, 3)),
        _slide("MK-BRAVO", _numbered(2, 3)),
        _slide("MK-CHARLIE", _numbered(3, 3)),
    ]
    assert [r.html for r in graph_env.rows()] == [stored[p] for p in range(3)]


def test_the_poll_ships_no_memory_in_slides_or_revisions(monkeypatch, tmp_path):
    """An edit turn's poll releases every committed row, the slides the turn never touched too."""
    stored = [_remembering(m) for m in MARKERS]
    world = _poll_world(monkeypatch, tmp_path, stored, _spec_json(SPEC_SLIDES))
    try:
        first = world.poll()
        body = first.json()
        assert [s["position"] for s in body["slides"]] == [0, 1, 2], "ENTRY"
        assert _htmls(body["slides"]) == [
            _slide("MK-ALPHA", _numbered(1, SPEC_SLIDES)),
            _slide("MK-BRAVO", _numbered(2, SPEC_SLIDES)),
            _slide("MK-CHARLIE", _numbered(3, SPEC_SLIDES)),
        ]
        assert MEMORY_PREFIX not in first.text

        SlideWriter().write_slide(
            session_id=POLL_SID,
            position=1,
            html=_remembering("MK-BRAVO-EDITED"),
            scripts="",
            modified_by="fix_reviewer",
        )
        second = world.poll(slide_cursor=body["slide_cursor"], mark=body["revision_mark"])
        revisions = second.json()["slide_revisions"]
        assert [r["position"] for r in revisions] == [1], "ENTRY"
        assert revisions[0]["html"] == _slide("MK-BRAVO-EDITED", _numbered(2, SPEC_SLIDES))
        assert MEMORY_PREFIX not in second.text
        assert world.rows()[0] == stored[0]
    finally:
        world.engine.dispose()
