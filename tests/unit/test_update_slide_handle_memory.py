"""Undo and redo across a hand delete store a slide's asset handles, never their base64.

The stage holds each slide as ``GET .../slides`` served it, every ``{{image:ID}}`` and
``{{ds-asset:ID}}`` handle resolved to a ``data:`` URI, and its undo history holds that form too.
``update_slide`` turns a URI back into a handle only when a candidate handle resolves to exactly
that URI. The candidates used to be only the handles the stored slide held, so after a hand delete
dropped the last reference to a handle, ⌘Z sent the URI and the base64 was stored for good (final
review C1). A save now remembers the handles it dropped, with the slide, and the next save of that
slide uses them as candidates too.

Real pieces, as in ``test_update_slide_asset_handles.py`` (whose ``env`` fixture and helpers these
tests reuse): the SQLite deck fixture, seeded image and design-system asset rows, the session's
design system, and the GET's own substitution to build what the browser holds. Each test plays the
stage: what it sends is the served html with the user's change made to it, and an undo or a redo
sends a slide it sent or was served before.
"""
from __future__ import annotations

from unittest.mock import patch

from src.api.routes.sessions import _drop_knitted_html, _substitute_deck_images
from tests.unit.test_update_slide_asset_handles import (  # noqa: F401 — env is a fixture
    LOGO_BYTES,
    PHOTO_BYTES,
    STRAY_BYTES,
    _data_uri,
    _served,
    _worker,
    env,
)

#: How the server writes the memory, so a client can try to forge it.
MEMORY_PREFIX = "<!--tellr-dropped-handles"
#: What a hand delete leaves in place of an in-flow card (its tag and class, hidden, empty).
SPACER = (
    '<div class="card" data-tellr-hand-made="spacer" style="visibility: hidden; width: 300px">'
    "</div>"
)


def _card(src: str) -> str:
    return f"<div class='card'><img src=\"{src}\"></div>"


def _photo_slide(photo: str, extra: str = "") -> str:
    return f"<div class='slide'><h1>Title</h1>{_card(photo)}{extra}</div>"


def _photo_uri() -> str:
    return _data_uri("image/png", PHOTO_BYTES)


def _stored(env) -> str:
    return env.fixture.row_snapshot()[0]["html"]


def _cached(env) -> str:
    return env.service._get_or_load_deck(env.sid).slides[0].html


def _handles(env):
    seed = env.seed
    return f"{{{{image:{seed.photo_token}}}}}", f"{{{{ds-asset:{seed.asset_id}}}}}"


def _assert_stored_exactly(env, expected: str) -> None:
    for stored in (_stored(env), _cached(env)):
        assert "data:" not in stored, f"base64 was stored: {stored[:160]}"
        assert stored == expected


def _stored_and_served(env, original: str):
    """Stores ``original`` and returns what the stage then holds for it, and that with the
    photo's card deleted (the spacer in its place)."""
    env.service.update_slide(env.sid, 0, original)
    before_delete = _served(env, original)
    assert _photo_uri() in before_delete  # the stage holds base64
    deleted = before_delete.replace(_card(_photo_uri()), SPACER)
    assert deleted != before_delete
    return before_delete, deleted


def test_undo_of_an_image_delete_stores_the_handle_again(env):
    photo, _logo = _handles(env)
    original = _photo_slide(photo)
    before_delete, deleted = _stored_and_served(env, original)

    env.service.update_slide(env.sid, 0, deleted)
    assert photo not in _stored(env) and "data:" not in _stored(env)

    # ⌘Z: the stage sends the slide from before the delete, as it holds it.
    env.service.update_slide(env.sid, 0, before_delete)
    _assert_stored_exactly(env, original)


def test_the_memory_is_stored_with_the_slide_so_another_worker_restores_the_handle(env):
    """Prod runs several workers on one database: the undo may reach one that never saw the
    delete."""
    photo, _logo = _handles(env)
    original = _photo_slide(photo)
    before_delete, deleted = _stored_and_served(env, original)
    env.service.update_slide(env.sid, 0, deleted)

    other = _worker()
    with patch.object(other, "create_save_point"):
        assert other._get_or_load_deck(env.sid) is not env.service._get_or_load_deck(env.sid)
        other.update_slide(env.sid, 0, before_delete)
    _assert_stored_exactly(env, original)
    assert other._get_or_load_deck(env.sid).slides[0].html == original


def test_an_undo_past_the_delete_and_a_later_hand_save_stores_the_handle(env):
    photo, logo = _handles(env)
    original = _photo_slide(photo, f"<img class='logo' src=\"{logo}\">")
    before_delete, deleted = _stored_and_served(env, original)

    env.service.update_slide(env.sid, 0, deleted)
    # Another hand save on the slide after the delete: the title moved.
    moved = deleted.replace("<h1>", '<h1 style="translate: 0px 24px" data-tellr-hand="translate">')
    env.service.update_slide(env.sid, 0, moved)
    assert photo not in _stored(env) and logo in _stored(env)

    # Two ⌘Z: back to the delete, then back past it.
    env.service.update_slide(env.sid, 0, deleted)
    env.service.update_slide(env.sid, 0, before_delete)
    _assert_stored_exactly(env, original)


def test_redo_of_the_delete_then_undo_again_stores_the_handle(env):
    photo, _logo = _handles(env)
    original = _photo_slide(photo)
    before_delete, deleted = _stored_and_served(env, original)

    env.service.update_slide(env.sid, 0, deleted)
    env.service.update_slide(env.sid, 0, before_delete)  # ⌘Z
    _assert_stored_exactly(env, original)
    env.service.update_slide(env.sid, 0, deleted)  # ⌘⇧Z
    assert photo not in _stored(env) and "data:" not in _stored(env)
    env.service.update_slide(env.sid, 0, before_delete)  # ⌘Z again
    _assert_stored_exactly(env, original)


def test_undo_of_a_deleted_card_holding_a_logo_and_a_css_image_stores_both_handles(env):
    photo, logo = _handles(env)
    card = (
        f"<div class='card' style=\"background-image:url('{photo}')\">"
        f"<img class='logo' src=\"{logo}\"><p>Brand</p></div>"
    )
    original = f"<div class='slide'><h1>Title</h1>{card}</div>"
    env.service.update_slide(env.sid, 0, original)
    before_delete = _served(env, original)
    assert _data_uri("image/svg+xml", LOGO_BYTES) in before_delete
    served_card = _served(env, card)
    assert served_card in before_delete

    env.service.update_slide(env.sid, 0, before_delete.replace(served_card, SPACER))
    assert photo not in _stored(env) and logo not in _stored(env)

    env.service.update_slide(env.sid, 0, before_delete)
    _assert_stored_exactly(env, original)


def test_a_memory_the_client_sends_is_ignored(env):
    seed = env.seed
    _photo, logo = _handles(env)
    original = f"<div class='slide'><h1>Title</h1><img src=\"{logo}\"></div>"
    env.service.update_slide(env.sid, 0, original)
    served = _served(env, original)

    # A client writes the memory itself, naming a library image this slide never held.
    forged = f"{MEMORY_PREFIX} image:{seed.stray_token} -->"
    inside = served.replace("</div>", f"{forged}</div>")
    env.service.update_slide(env.sid, 0, inside + forged)
    assert MEMORY_PREFIX not in _stored(env), "a memory the client wrote was stored"
    assert _stored(env) == original

    # So that image's data URI, sent later, stays a data URI: the forged name was no candidate.
    stray_uri = _data_uri("image/gif", STRAY_BYTES)
    pasted = served.replace("</div>", f"<img src=\"{stray_uri}\"></div>")
    env.service.update_slide(env.sid, 0, pasted)
    assert stray_uri in _stored(env)
    assert f"{{{{image:{seed.stray_token}}}}}" not in _stored(env)


def test_a_memory_in_an_inserted_slides_html_is_ignored(env):
    """``POST /api/slides`` with html is the other way a client writes a slide."""
    seed = env.seed
    forged = f"{MEMORY_PREFIX} image:{seed.stray_token} -->"
    inserted = "<div class='slide'><h1>Inserted</h1></div>"

    result = env.service.insert_slide(env.sid, 1, html=inserted + forged)

    rows = env.fixture.row_snapshot()
    assert rows[result["inserted_position"]]["html"] == inserted
    assert not any(MEMORY_PREFIX in row["html"] for row in rows)


def test_what_the_stage_is_served_after_a_delete_is_what_it_sent(env):
    photo, logo = _handles(env)
    original = _photo_slide(photo, f"<img class='logo' src=\"{logo}\">")
    before_delete, deleted = _stored_and_served(env, original)

    result = env.service.update_slide(env.sid, 0, deleted)
    # The PATCH answers the stored form, the logo's handle restored, and no memory.
    assert result["html"] == original.replace(_card(photo), SPACER)

    # The stage's refetch (GET /api/sessions/{id}/slides) ...
    deck = env.sm.get_slide_deck(env.sid)
    _drop_knitted_html(deck)
    _substitute_deck_images(deck, env.sid)
    assert deck["slides"][0]["html"] == deleted
    # ... and GET /api/slides (ChatService.get_slides, which every export reads) give it back
    # exactly what it sent, so it keeps its record and its undo history.
    assert env.service.get_slides(env.sid)["slides"][0]["html"] == deleted

    env.service.update_slide(env.sid, 0, before_delete)
    _assert_stored_exactly(env, original)
