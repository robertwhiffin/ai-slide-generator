"""A hand edit stores the slide's image handles, not the base64 the browser was served.

``GET /api/sessions/{id}/slides`` resolves every ``{{image:ID}}`` and ``{{ds-asset:ID}}``
handle of a slide to a ``data:<mime>;base64,...`` URI (``sessions._substitute_deck_images``).
The in-place text editor saves the whole slide it was served through
``ChatService.update_slide``, so the PATCH carries those URIs. Before storing, ``update_slide``
turns each URI that one of the ORIGINAL slide's handles resolves to back into that handle
(final review F1). It also restores its cached slide when the persist fails (F17).

Real pieces: the SQLite deck fixture, seeded ``design_system_asset`` and ``image_assets`` rows,
the session's ``agent_config`` naming the design system, and the GET's own substitution
(``_substitute_deck_images``) to build what the browser holds. Only ``create_save_point`` is
patched (its own machinery is not under test here) and, for F17, ``save_slide_deck`` raises.
"""
from __future__ import annotations

import base64
import contextlib
import threading
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from src.api.routes.sessions import _substitute_deck_images
from src.api.services.chat_service import ChatService
from src.api.services.session_manager import SessionManager
from src.database.models.design_system import DesignSystem, DesignSystemAsset
from src.database.models.graph_configuration import GraphRelease
from src.database.models.image import ImageAsset
from src.database.models.session import UserSession
from tests.unit.conftest import _make_fake_db

EDITOR = "asset-handle-editor@example.com"

LOGO_BYTES = b"<svg xmlns='http://www.w3.org/2000/svg'><rect width='4' height='4'/></svg>"
PHOTO_BYTES = b"\x89PNG\r\n\x1a\n" + bytes(range(256)) * 4
STRAY_BYTES = b"GIF89a-a-pasted-image-with-no-handle"


def _worker() -> ChatService:
    """A ChatService with its own deck cache (as ``make_worker()`` builds one)."""
    worker = ChatService.__new__(ChatService)
    worker.agent = MagicMock()
    worker._deck_cache = {}
    worker._cache_lock = threading.Lock()
    return worker


def _seed(fixture) -> SimpleNamespace:
    """One design system with a logo, two library images, and the session pinned to the system.

    The session read behind ``resolve_active_design_system_id`` needs an active Graph Release,
    which the deck fixture does not seed.
    """
    db = fixture._factory()
    try:
        release = GraphRelease(
            version_number=1,
            release_note="asset handle fixture",
            published_by="test",
            published_at=datetime(2026, 12, 1, 9, 0, 0),
            effective_from=datetime(2026, 12, 1, 9, 0, 0),
            effective_to=None,
        )
        db.add(release)
        ds = DesignSystem(name="Handle DS")
        ds.assets.append(
            DesignSystemAsset(
                kind="logo",
                filename="logo.svg",
                mime="image/svg+xml",
                data=LOGO_BYTES,
                size_bytes=len(LOGO_BYTES),
            )
        )
        db.add(ds)
        photo = ImageAsset(
            filename="photo.png",
            original_filename="photo.png",
            mime_type="image/png",
            size_bytes=len(PHOTO_BYTES),
            image_data=PHOTO_BYTES,
            category="content",
            uploaded_by=EDITOR,
        )
        stray = ImageAsset(
            filename="stray.gif",
            original_filename="stray.gif",
            mime_type="image/gif",
            size_bytes=len(STRAY_BYTES),
            image_data=STRAY_BYTES,
            category="content",
            uploaded_by=EDITOR,
        )
        db.add_all([photo, stray])
        db.flush()
        session = (
            db.query(UserSession).filter(UserSession.session_id == fixture.session_id).one()
        )
        session.agent_config = {"design_system_id": ds.id}
        session.graph_release_id = release.id
        db.commit()
        return SimpleNamespace(
            ds_id=ds.id,
            asset_id=ds.assets[0].id,
            photo_token=photo.token,
            stray_token=stray.token,
        )
    finally:
        db.close()


@pytest.fixture
def env(deck_with_verdicts):
    fixture = deck_with_verdicts
    sm = SessionManager()
    fake_db = _make_fake_db(fixture._factory)
    with contextlib.ExitStack() as stack:
        stack.enter_context(fixture._patched())
        stack.enter_context(
            patch("src.api.services.chat_service.get_session_manager", return_value=sm)
        )
        # resolve_active_design_system_id reads the session through this one.
        stack.enter_context(
            patch("src.api.services.session_manager.get_session_manager", return_value=sm)
        )
        stack.enter_context(
            patch("src.api.services.chat_service.get_current_username", return_value=EDITOR)
        )
        stack.enter_context(patch("src.api.services.slide_repository.get_db_session", fake_db))
        # The asset reads (GET substitution and update_slide's restore) open their own session.
        stack.enter_context(patch("src.core.database.get_db_session", fake_db))
        service = _worker()
        stack.enter_context(patch.object(service, "create_save_point"))
        yield SimpleNamespace(
            fixture=fixture, sid=fixture.session_id, service=service, sm=sm, seed=_seed(fixture)
        )


def _served(env, html: str) -> str:
    """The slide html as GET /slides hands it to the browser (the route's own substitution)."""
    deck_dict = {"slides": [{"html": html}]}
    _substitute_deck_images(deck_dict, env.sid)
    return deck_dict["slides"][0]["html"]


def _data_uri(mime: str, data: bytes) -> str:
    return f"data:{mime};base64,{base64.b64encode(data).decode()}"


def test_a_hand_edit_stores_the_handles_the_slide_held_not_base64(env):
    seed = env.seed
    logo = f"{{{{ds-asset:{seed.asset_id}}}}}"
    photo = f"{{{{image:{seed.photo_token}}}}}"
    missing = "{{ds-asset:987654}}"  # resolves to nothing, so the browser gets the handle itself
    original = (
        "<div class='slide'><h1>Original title</h1>"
        f"<img src=\"{photo}\" alt=\"photo\">"
        f"<div class='dk-footer' style=\"background:url('{logo}')\"><img src=\"{logo}\"></div>"
        f"<img src=\"{missing}\"></div>"
    )
    env.service.update_slide(env.sid, 0, original)
    assert env.fixture.row_snapshot()[0]["html"] == original

    served = _served(env, original)
    # Not vacuous: the browser really holds base64 for both resolved handles.
    assert _data_uri("image/svg+xml", LOGO_BYTES) in served
    assert _data_uri("image/png", PHOTO_BYTES) in served
    assert logo not in served and photo not in served
    assert missing in served

    retyped = served.replace("Original title", "Retyped title")
    env.service.update_slide(env.sid, 0, retyped)

    expected = original.replace("Original title", "Retyped title")
    stored_row = env.fixture.row_snapshot()[0]["html"]
    cached = env.service._get_or_load_deck(env.sid).slides[0].html
    for stored in (stored_row, cached):
        assert "data:" not in stored
        assert stored.count(logo) == 2
        assert photo in stored
        assert missing in stored
        assert stored == expected


def test_only_the_original_slides_handles_are_restored(env):
    seed = env.seed
    logo = f"{{{{ds-asset:{seed.asset_id}}}}}"
    original = f"<div class='slide'><h1>Title</h1><img src=\"{logo}\"></div>"
    env.service.update_slide(env.sid, 0, original)

    # A pasted data URI whose bytes ARE a library image, but whose handle the slide never held,
    # stays a data URI: only the slide's own handles come back.
    stray_uri = _data_uri("image/gif", STRAY_BYTES)
    served = _served(env, original)
    incoming = served.replace("</div>", f"<img src=\"{stray_uri}\"></div>")
    env.service.update_slide(env.sid, 0, incoming)

    stored = env.fixture.row_snapshot()[0]["html"]
    assert logo in stored
    assert _data_uri("image/svg+xml", LOGO_BYTES) not in stored
    assert stray_uri in stored
    assert f"{{{{image:{seed.stray_token}}}}}" not in stored


def test_a_failed_persist_leaves_the_cached_slide_as_it_was(env):
    before_rows = env.fixture.row_snapshot()
    original = env.service._get_or_load_deck(env.sid).slides[1]
    original_html = original.html

    with patch.object(env.sm, "save_slide_deck", side_effect=RuntimeError("database down")):
        with pytest.raises(RuntimeError, match="database down"):
            env.service.update_slide(
                env.sid, 1, "<div class='slide'><h1>Never stored</h1></div>"
            )

    cached = env.service._get_or_load_deck(env.sid).slides[1]
    assert cached is original
    assert cached.html == original_html
    assert "Never stored" not in cached.html
    assert env.fixture.row_snapshot() == before_rows
    # A later save through the same worker writes every slide from that cache: the refused html
    # must not ride along with it.
    env.service.update_slide(env.sid, 0, "<div class='slide'><h1>Slide one, edited</h1></div>")
    assert "Never stored" not in env.fixture.row_snapshot()[1]["html"]
