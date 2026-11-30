"""A deck whose title is not ASCII still downloads: its name travels in ``filename*``.

Four export routes answer with a file and name it after the deck in their
``Content-Disposition``. A header value is latin-1 on the wire, so a title in
Japanese (``str.isalnum`` is true of kana and kanji, so the routes' own
clean-up keeps them) made the response itself fail: the deck was built and the
user got a bare 500. The name now follows RFC 6266: an ASCII ``filename`` for
clients that read only that, and the real name in ``filename*`` (RFC 5987,
UTF-8, percent-encoded). An ASCII title's header is the one it always was.
"""

from __future__ import annotations

import base64
import io
import re
import sys
import types
from unittest.mock import MagicMock
from urllib.parse import unquote

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from src.api.routes.export import attachment_disposition
from src.services import pptx_from_html_huashu

JAPANESE_TITLE = "Lakehouseとは"
ALL_JAPANESE_TITLE = "トヨタ向け次期包括契約の位置付け"
ASCII_TITLE = "Lakehouse overview"
DECK_BYTES = b"PK stub deck"


def _png_data_url() -> str:
    buffer = io.BytesIO()
    Image.new("RGB", (4, 4), "white").save(buffer, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buffer.getvalue()).decode("ascii")


def _client() -> TestClient:
    from src.api.main import app

    return TestClient(app, raise_server_exceptions=False)


def _session_deck(monkeypatch: pytest.MonkeyPatch, title: str) -> None:
    """The routes that read a session's deck: its deck titled ``title``, the caller allowed."""
    chat = MagicMock()
    chat.get_slides.return_value = {"title": title, "slides": [{"html": "<p>x</p>"}]}
    monkeypatch.setattr(
        "src.api.routes.export._check_deck_permission_for_session", lambda *a, **k: None
    )
    monkeypatch.setattr("src.api.routes.export.get_chat_service", lambda: chat)


def _huashu(monkeypatch: pytest.MonkeyPatch, title: str):
    _session_deck(monkeypatch, title)
    monkeypatch.setattr(
        "src.api.routes.export.build_slide_html", lambda slide, deck: "<html></html>"
    )
    monkeypatch.setattr(pptx_from_html_huashu, "is_available", lambda: True)
    monkeypatch.setattr(
        pptx_from_html_huashu, "build_pptx_huashu", lambda *a, **k: (DECK_BYTES, [])
    )
    return _client().post(
        "/api/export/pptx/editable/huashu/from-html", json={"session_id": "s1"}
    )


def _editable(monkeypatch: pytest.MonkeyPatch, title: str):
    """``/pptx/editable``, its exporter stood in for.

    The route imports ``src.services.html_editable_exporter``, a module the repo
    does not have, so it cannot serve as it stands. The stand-in lets the route
    reach the header it writes, which is what this file pins.
    """
    _session_deck(monkeypatch, title)
    exporter = types.ModuleType("src.services.html_editable_exporter")
    exporter.export = lambda deck: DECK_BYTES
    exporter.EditableExportError = RuntimeError
    monkeypatch.setitem(sys.modules, "src.services.html_editable_exporter", exporter)
    return _client().post("/api/export/pptx/editable", json={"session_id": "s1"})


def _from_records(monkeypatch: pytest.MonkeyPatch, title: str):
    monkeypatch.setattr(
        "src.services.pptx_from_records.build_pptx", lambda *a, **k: DECK_BYTES
    )
    return _client().post(
        "/api/export/pptx/editable/from-records",
        json={"title": title, "slides": [{"nodes": [], "notes": ""}]},
    )


def _from_images(monkeypatch: pytest.MonkeyPatch, title: str):
    return _client().post(
        "/api/export/pptx/editable/from-images",
        json={"title": title, "images": [_png_data_url()]},
    )


# Each download route: how it is asked, and the suffix it gives its file's name.
ROUTES = {
    "huashu": (_huashu, "_huashu.pptx"),
    "editable": (_editable, "_editable.pptx"),
    "from-records": (_from_records, "_editable.pptx"),
    "from-images": (_from_images, "_screenshot.pptx"),
}


def _names(disposition: str) -> tuple[str, str | None]:
    """The header's ``filename`` and, decoded, its ``filename*`` (None where it has none)."""
    plain = re.search(r'filename="([^"]*)"', disposition)
    assert plain, f"no filename in {disposition!r}"
    extended = re.search(r"filename\*=UTF-8''(\S+)", disposition)
    return plain.group(1), unquote(extended.group(1)) if extended else None


@pytest.mark.parametrize("route", sorted(ROUTES))
@pytest.mark.parametrize("title", [JAPANESE_TITLE, ALL_JAPANESE_TITLE])
def test_a_deck_titled_in_japanese_downloads_under_its_own_name(
    route: str, title: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    ask, suffix = ROUTES[route]

    response = ask(monkeypatch, title)

    assert response.status_code == 200, f"{route}: {response.status_code} {response.text[:200]}"
    assert response.content, f"{route}: the download is empty"
    disposition = response.headers["content-disposition"]
    assert disposition.startswith("attachment; "), disposition
    plain, extended = _names(disposition)
    assert extended == f"{title}{suffix}", f"{route}: filename* names {extended!r}"
    assert plain.isascii() and plain.endswith(".pptx"), f"{route}: filename is {plain!r}"


@pytest.mark.parametrize("route", sorted(ROUTES))
def test_an_ascii_title_keeps_the_header_it_had(
    route: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    ask, suffix = ROUTES[route]

    response = ask(monkeypatch, ASCII_TITLE)

    assert response.status_code == 200, f"{route}: {response.status_code} {response.text[:200]}"
    assert response.headers["content-disposition"] == (
        f'attachment; filename="Lakehouse_overview{suffix}"'
    )


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("Deck_huashu.pptx", 'attachment; filename="Deck_huashu.pptx"'),
        (
            "Lakehouseとは_huashu.pptx",
            "attachment; filename=\"Lakehouse_huashu.pptx\"; "
            "filename*=UTF-8''Lakehouse%E3%81%A8%E3%81%AF_huashu.pptx",
        ),
        (
            "とは_huashu.pptx",
            "attachment; filename=\"huashu.pptx\"; "
            "filename*=UTF-8''%E3%81%A8%E3%81%AF_huashu.pptx",
        ),
        (
            "é.pptx",
            "attachment; filename=\"download.pptx\"; filename*=UTF-8''%C3%A9.pptx",
        ),
        ("とは", "attachment; filename=\"download\"; filename*=UTF-8''%E3%81%A8%E3%81%AF"),
        (
            "deck.とは",
            "attachment; filename=\"deck\"; filename*=UTF-8''deck.%E3%81%A8%E3%81%AF",
        ),
    ],
)
def test_the_header_names_a_file_in_ascii_and_in_full(name: str, expected: str) -> None:
    disposition = attachment_disposition(name)

    assert disposition == expected
    disposition.encode("latin-1")
