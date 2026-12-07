"""The html-it editable export routes: PowerPoint (``/api/export/pptx/editable/huashu/htmlit``) and Google Slides
(``/api/export/google-slides/from-htmlit``).

Each route refuses a Tellr slides deck (409), answers 503 where the pipeline cannot run, runs the topic builder and
hands its documents to ``build_pptx_huashu`` (with ``target="gslides"`` for Google Slides). The sidecar is stubbed:
no Chromium, no Drive, no network. The existing refused routes are not touched (their tests are separate).
"""

from __future__ import annotations

import copy
import json
import pathlib
from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException

from src.api.routes import export as export_routes
from src.api.routes import google_slides as gs_routes
from src.services import htmlit_deck, pptx_from_html_huashu
from src.services.pptx_from_html_huashu import HuashuBusyError, HuashuTimeoutError, HuashuUnavailableError

FIX = pathlib.Path(__file__).parent / "fixtures" / "htmlit_stories"
DEMO = json.loads((FIX / "demo_example.json").read_text())
PPTX = b"PK-fake-pptx"


class Recorder:
    def __init__(self, error: Exception | None = None, failures=None, data=PPTX):
        self.calls: list[tuple[tuple, dict]] = []
        self.error = error
        self.failures = failures or []
        self.data = data

    def __call__(self, *args, **kwargs):
        self.calls.append((args, kwargs))
        if self.error:
            raise self.error
        return self.data, self.failures


@pytest.fixture
def htmlit_session(monkeypatch: pytest.MonkeyPatch):
    """A permitted html-it session: the kind is htmlit, the story is the demo fixture, the pipeline is up."""
    monkeypatch.setattr(export_routes, "_check_deck_permission_for_session", lambda *_: None)
    monkeypatch.setattr(gs_routes, "_check_deck_permission_for_session", lambda *_: None)
    monkeypatch.setattr(htmlit_deck, "session_kind", lambda *_a, **_k: "htmlit")
    # load()'s real shape: the story sits under "story", beside its version. A bare story here once hid a route
    # that rendered the wrapper and answered 422 on every real deck.
    monkeypatch.setattr(
        htmlit_deck,
        "load",
        lambda *_: {"story": copy.deepcopy(DEMO), "version": 3, "updated_at": "2026-12-07T00:00:00"},
    )
    monkeypatch.setattr(pptx_from_html_huashu, "is_available", lambda: True)


def _pptx(monkeypatch: pytest.MonkeyPatch, recorder: Recorder) -> None:
    monkeypatch.setattr(pptx_from_html_huashu, "build_pptx_huashu", recorder)


def _call_pptx(session: str = "session"):
    return export_routes.export_pptx_huashu_htmlit(export_routes.ExportPPTXEditableRequest(session_id=session))


class TestThePowerPointRoute:
    def test_it_hands_one_document_per_topic_to_the_builder(
        self, monkeypatch: pytest.MonkeyPatch, htmlit_session
    ) -> None:
        recorder = Recorder()
        _pptx(monkeypatch, recorder)
        response = _call_pptx()
        (args, kwargs) = recorder.calls[0]
        documents = args[1]
        assert len(documents) == htmlit_deck.topic_count(DEMO)
        assert all("html" in d and "notes" in d for d in documents)
        assert kwargs == {"bypass_validation": True}
        assert response.body == PPTX
        assert response.headers["X-Huashu-Total-Slides"] == str(len(documents))
        assert response.headers["X-Huashu-Succeeded"] == str(len(documents))
        assert "_htmlit.pptx" in response.headers["content-disposition"]

    def test_a_slides_deck_is_refused_with_409(self, monkeypatch: pytest.MonkeyPatch, htmlit_session) -> None:
        monkeypatch.setattr(htmlit_deck, "session_kind", lambda *_a, **_k: "slides")
        recorder = Recorder()
        _pptx(monkeypatch, recorder)
        with pytest.raises(HTTPException) as raised:
            _call_pptx()
        assert raised.value.status_code == 409
        assert recorder.calls == []

    def test_a_missing_pipeline_is_503_and_no_export_runs(
        self, monkeypatch: pytest.MonkeyPatch, htmlit_session
    ) -> None:
        monkeypatch.setattr(pptx_from_html_huashu, "is_available", lambda: False)
        recorder = Recorder()
        _pptx(monkeypatch, recorder)
        with pytest.raises(HTTPException) as raised:
            _call_pptx()
        assert raised.value.status_code == 503
        assert recorder.calls == []

    def test_no_story_is_404(self, monkeypatch: pytest.MonkeyPatch, htmlit_session) -> None:
        monkeypatch.setattr(htmlit_deck, "load", lambda *_: None)
        with pytest.raises(HTTPException) as raised:
            _call_pptx()
        assert raised.value.status_code == 404

    def test_the_permission_check_is_the_can_view_check(self, monkeypatch: pytest.MonkeyPatch) -> None:
        from src.database.models.profile_contributor import PermissionLevel

        seen = []
        monkeypatch.setattr(export_routes, "_check_deck_permission_for_session", lambda sid, level: seen.append((sid, level)))
        monkeypatch.setattr(htmlit_deck, "session_kind", lambda *_a, **_k: "slides")
        with pytest.raises(HTTPException):
            _call_pptx("abc")
        assert seen == [("abc", PermissionLevel.CAN_VIEW)]

    @pytest.mark.parametrize(
        ("error", "status"),
        [
            (HuashuUnavailableError("not installed"), 503),
            (HuashuTimeoutError("timed out after 180s"), 504),
            (pptx_from_html_huashu.HuashuExportError("sidecar exited 1"), 500),
        ],
        ids=["unavailable", "timed-out", "failed"],
    )
    def test_each_sidecar_failure_keeps_its_status(
        self, monkeypatch: pytest.MonkeyPatch, htmlit_session, error: Exception, status: int
    ) -> None:
        _pptx(monkeypatch, Recorder(error=error))
        with pytest.raises(HTTPException) as raised:
            _call_pptx()
        assert raised.value.status_code == status

    def test_a_busy_sidecar_is_429(self, monkeypatch: pytest.MonkeyPatch, htmlit_session) -> None:
        _pptx(monkeypatch, Recorder(error=HuashuBusyError("all slots taken")))
        with pytest.raises(HTTPException) as raised:
            _call_pptx()
        assert raised.value.status_code == 429


class TestTheGoogleSlidesRoute:
    @pytest.fixture
    def authorized(self, monkeypatch: pytest.MonkeyPatch):
        auth = MagicMock()
        auth.is_authorized.return_value = True
        monkeypatch.setattr(gs_routes, "_get_auth", lambda db: auth)
        uploads = []

        def upload(auth_, session_id, pptx_bytes, title, *, route):
            uploads.append((session_id, pptx_bytes, title, route))
            return "pres-1", "https://docs.google.com/presentation/d/pres-1", False

        monkeypatch.setattr(gs_routes, "_upload_session_deck", upload)
        return uploads

    def test_it_builds_for_google_slides_and_uploads_the_deck(
        self, monkeypatch: pytest.MonkeyPatch, htmlit_session, authorized
    ) -> None:
        recorder = Recorder()
        _pptx(monkeypatch, recorder)
        result = gs_routes.export_google_slides_from_htmlit(
            gs_routes.GoogleSlidesFromHtmlitRequest(session_id="session"), db=MagicMock()
        )
        (_args, kwargs) = recorder.calls[0]
        assert kwargs["target"] == "gslides"
        assert kwargs["bypass_validation"] is True
        assert len(kwargs["slides_html"]) == htmlit_deck.topic_count(DEMO)
        assert authorized[0][1] == PPTX
        assert result.presentation_id == "pres-1"
        assert result.total_slides == htmlit_deck.topic_count(DEMO)

    def test_a_slides_deck_is_refused_with_409(self, monkeypatch: pytest.MonkeyPatch, htmlit_session, authorized) -> None:
        monkeypatch.setattr(htmlit_deck, "session_kind", lambda *_a, **_k: "slides")
        recorder = Recorder()
        _pptx(monkeypatch, recorder)
        with pytest.raises(HTTPException) as raised:
            gs_routes.export_google_slides_from_htmlit(
                gs_routes.GoogleSlidesFromHtmlitRequest(session_id="session"), db=MagicMock()
            )
        assert raised.value.status_code == 409
        assert recorder.calls == [] and authorized == []

    def test_a_missing_pipeline_is_503(self, monkeypatch: pytest.MonkeyPatch, htmlit_session, authorized) -> None:
        _pptx(monkeypatch, Recorder(error=HuashuUnavailableError("not installed")))
        with pytest.raises(HTTPException) as raised:
            gs_routes.export_google_slides_from_htmlit(
                gs_routes.GoogleSlidesFromHtmlitRequest(session_id="session"), db=MagicMock()
            )
        assert raised.value.status_code == 503
        assert authorized == []
