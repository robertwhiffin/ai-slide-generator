"""Task 12: the per-slide and Tellr-export routes refuse an html-it deck.

What is pinned here:

* ``src/api/routes/_htmlit_guard.py`` exposes ``EDIT_DETAIL``, ``EXPORT_DETAIL`` and
  ``refuse_if_htmlit(session_id, *, export=False) -> None``. It raises
  ``HTTPException(409)`` on an html-it deck, returns None on a slides deck, and does
  no lookup at all for ``None``. It reads the kind through the module attribute
  ``htmlit_deck.session_kind``, so a failed lookup is ``HtmlitKindUnavailableError``
  (the app answers 503 with ``KIND_UNAVAILABLE_DETAIL``), never a quiet pass.
* Each of the four route modules imports the guard by name
  (``from src.api.routes._htmlit_guard import refuse_if_htmlit``), so
  ``src.api.routes.<module>.refuse_if_htmlit`` is the name every route calls.
* The twenty routes below refuse an html-it session with their 409 (the edit text
  for ``slides.py`` and ``verification.py``, the export text for ``export.py`` and
  ``google_slides.py``). The refusal runs AFTER the permission check and BEFORE any
  other work: the handler body never runs, and nothing in the database changes.
* On a slides deck the nine ``slides.py`` routes run their real bodies. The eleven
  export, Google Slides and verification routes never run their bodies here (C16:
  they reach export sidecars with Chromium, the LLM judge, Genie and Google). Their
  guard name is patched with a fake that records ``(session_id, export)`` and answers
  418, which proves each one calls the guard first, with its own flag.
* The two export bodies whose ``session_id`` is optional refuse only when it is given.
* The version routes (``versions/create``, ``GET versions``, ``GET versions/current``)
  keep working on an html-it deck.

Safety: the ``guard_client`` fixture replaces, for every test, each heavy downstream
dependency the export, Google Slides and verification handlers reach with a recorder
that notes "body ran" and raises. So no handler body can start a browser, call a
model, or reach the network, before or after the guard exists. The same recorders
prove the bodies never ran on the html-it sweep.

The database is the rollback suite's real, file-backed SQLite (``env`` from
``tests/unit/test_generation_rollback.py``), as in ``test_htmlit_routes.py``. This
module's name contains ``htmlit``, so Ruling R1's autouse fixture leaves the real
``session_kind`` in place here.
"""

from __future__ import annotations

import importlib
import json
import pathlib
import sys
import types

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from src.api.services.deck_level_writer import write_deck_level_columns
from src.api.services.slide_repository import SlideWriter
from src.database.models.profile_contributor import PermissionLevel
from src.services import htmlit_deck
from tests.unit.test_generation_rollback import (  # noqa: F401  (fixtures)
    OWNER,
    _ctx,
    _no_request_id_in_context,
    env,
)

FIX = pathlib.Path(__file__).parent / "fixtures" / "htmlit_stories"
POV = json.loads((FIX / "pov_example.json").read_text())

#: Global Constraints copy, exact.
EDIT = "This is an html-it deck. Change it through the chat."
EXPORT = "This is an html-it deck. Export it from the deck's Print menu."
UNAVAILABLE = "Tellr couldn't check this deck right now. Try again in a minute."

GUARD_MODULE = "src.api.routes._htmlit_guard"
SLIDE_HTML = "<div class='slide'><h1>MK-SLIDES-DECK</h1></div>"
PNG = "data:image/png;base64,iVBORw0KGgo="


def _guard():
    """The module under test, imported at call time so the route tests run red on
    their own behaviour (a real non-409 status) while it does not exist yet."""
    return importlib.import_module(GUARD_MODULE)


# ---------------------------------------------------------------------------
# The twenty refused routes
# ---------------------------------------------------------------------------
#: (id, route module, method, path, request kwargs builder, refusal detail).
#: Every body passes the route's request model, so a 409 can only come from the guard.
#: The two from-records/from-images bodies carry one slide/image, so without the
#: guard their bodies reach the build (a recorder), not a 400 for an empty list.
_ROUTES = [
    ("insert", "slides", "post", "/api/slides",
     lambda sid: {"json": {"session_id": sid, "position": 0}}, EDIT),
    ("reorder", "slides", "put", "/api/slides/reorder",
     lambda sid: {"json": {"session_id": sid, "new_order": [0]}}, EDIT),
    ("update", "slides", "patch", "/api/slides/0",
     lambda sid: {"json": {"session_id": sid, "html": "<div class='slide'>MK-NEW</div>"}}, EDIT),
    ("notes", "slides", "patch", "/api/slides/0/notes",
     lambda sid: {"json": {"session_id": sid, "speaker_notes": "MK-NOTES"}}, EDIT),
    ("duplicate", "slides", "post", "/api/slides/0/duplicate",
     lambda sid: {"json": {"session_id": sid}}, EDIT),
    ("delete", "slides", "delete", "/api/slides/0",
     lambda sid: {"params": {"session_id": sid}}, EDIT),
    ("slide-verification", "slides", "patch", "/api/slides/0/verification",
     lambda sid: {"json": {"session_id": sid, "verification": None}}, EDIT),
    ("version-verification", "slides", "patch", "/api/slides/versions/1/verification",
     lambda sid: {"json": {"session_id": sid, "verification_map": {}}}, EDIT),
    ("sync-verification", "slides", "post", "/api/slides/versions/sync-verification",
     lambda sid: {"json": {"session_id": sid}}, EDIT),
    ("verify", "verification", "post", "/api/verification/0",
     lambda sid: {"json": {"session_id": sid}}, EDIT),
    ("verify-feedback", "verification", "post", "/api/verification/0/feedback",
     lambda sid: {"json": {"session_id": sid, "slide_index": 0, "is_positive": True}}, EDIT),
    ("pptx", "export", "post", "/api/export/pptx",
     lambda sid: {"json": {"session_id": sid}}, EXPORT),
    ("pptx-async", "export", "post", "/api/export/pptx/async",
     lambda sid: {"json": {"session_id": sid}}, EXPORT),
    ("pptx-from-records", "export", "post", "/api/export/pptx/editable/from-records",
     lambda sid: {"json": {"session_id": sid, "slides": [{"nodes": [], "notes": ""}]}}, EXPORT),
    ("pptx-editable", "export", "post", "/api/export/pptx/editable",
     lambda sid: {"json": {"session_id": sid}}, EXPORT),
    ("pptx-huashu", "export", "post", "/api/export/pptx/editable/huashu/from-html",
     lambda sid: {"json": {"session_id": sid}}, EXPORT),
    ("pptx-from-images", "export", "post", "/api/export/pptx/editable/from-images",
     lambda sid: {"json": {"session_id": sid, "images": [PNG]}}, EXPORT),
    ("google-slides", "google_slides", "post", "/api/export/google-slides",
     lambda sid: {"json": {"session_id": sid}}, EXPORT),
    ("google-from-records", "google_slides", "post", "/api/export/google-slides/from-records",
     lambda sid: {"json": {"session_id": sid, "title": "MK", "slides": [{"nodes": []}]}}, EXPORT),
    ("google-from-huashu", "google_slides", "post", "/api/export/google-slides/from-huashu",
     lambda sid: {"json": {"session_id": sid}}, EXPORT),
]
ROUTE_IDS = [r[0] for r in _ROUTES]
SLIDES_ROUTE_IDS = [r[0] for r in _ROUTES if r[1] == "slides"]
OTHER_ROUTE_IDS = [r[0] for r in _ROUTES if r[1] != "slides"]
_BY_ID = {r[0]: r for r in _ROUTES}

assert len(_ROUTES) == 20 and len(SLIDES_ROUTE_IDS) == 9 and len(OTHER_ROUTE_IDS) == 11


# ---------------------------------------------------------------------------
# The client and its recorders
# ---------------------------------------------------------------------------
class _BodyRan(RuntimeError):
    """Raised by every heavy-dependency fake: a handler body got past the guard."""


class _GuardClient:
    """``TestClient(app)`` on the rollback ``env``, with ``htmlit_sid`` and ``slides_sid``."""

    def __init__(self, env, monkeypatch):
        from src.api.main import app

        self.env = env
        self._monkeypatch = monkeypatch
        self.client = TestClient(app, raise_server_exceptions=False)
        #: Every permission check a route made: ``(module, session_id)``.
        self.permission_calls: list = []
        #: Every handler-body dependency reached: its name, in call order.
        self.body_ran: list = []

        self._patch_permissions()
        self._patch_heavy_dependencies()
        self._wrap_slides_body()

        self.htmlit_sid = env.new_session(created_by=OWNER, title="MK-HTMLIT", pinned=True)
        htmlit_deck.save_story(self.htmlit_sid, POV, graph_release_id=env.release_id)
        self.slides_sid = env.new_session(created_by=OWNER, title="MK-SLIDES", pinned=True)
        self._seed_one_slide(self.slides_sid)
        assert htmlit_deck.session_kind(self.htmlit_sid) == "htmlit"
        assert htmlit_deck.session_kind(self.slides_sid) == "slides"
        # Seeding is not a route call.
        self.body_ran.clear()

    # -- fixture plumbing -----------------------------------------------------
    def _patch_permissions(self):
        mp = self._monkeypatch

        def _recorder(module):
            def _no_op(session_id, *args, **kwargs):
                self.permission_calls.append((module, session_id))
                return PermissionLevel.CAN_MANAGE
            return _no_op

        for module in ("slides", "verification", "export", "google_slides"):
            mp.setattr(f"src.api.routes.{module}._check_deck_permission_for_session",
                       _recorder(module))
        mp.setattr("src.api.routes.slides._require_slide_permission", _recorder("slides"))

    def _raiser(self, name):
        def _fake(*args, **kwargs):
            self.body_ran.append(name)
            raise _BodyRan(name)
        return _fake

    def _patch_heavy_dependencies(self):
        """Every downstream call the eleven export, Google Slides and verification
        handlers reach, replaced by a recorder that raises. Nothing here may start a
        browser (huashu, the editable sidecar, the screenshot converter), call a
        model (the LLM judge), touch MLflow's tracking URI, reach Google, or queue a
        background export job."""
        mp = self._monkeypatch
        import mlflow
        import pptx

        targets = [
            # verification.py
            "src.api.routes.verification.get_session_manager",
            "src.api.routes.verification.get_settings",
            "src.api.routes.verification.evaluate_with_judge",
            # export.py
            "src.api.routes.export.get_chat_service",
            "src.api.routes.export.HtmlToPptxConverterV3",
            "src.services.pptx_from_records.build_pptx",
            "src.services.pptx_from_html_huashu.is_available",
            "src.services.pptx_from_html_huashu.build_pptx_huashu",
            "src.api.services.export_job_queue.enqueue_export_job",
            # google_slides.py
            "src.api.routes.google_slides._get_auth",
            "src.api.routes.google_slides.get_chat_service",
            "src.api.routes.google_slides.build_pptx",
            "src.api.routes.google_slides.upload_pptx_as_slides",
            "src.api.routes.google_slides.replace_presentation",
        ]
        for target in targets:
            mp.setattr(target, self._raiser(target.rsplit(".", 1)[-1]))
        mp.setattr(mlflow, "set_tracking_uri", self._raiser("mlflow.set_tracking_uri"))
        mp.setattr(pptx, "Presentation", self._raiser("pptx.Presentation"))
        # ``POST /pptx/editable`` imports ``src.services.html_editable_exporter``, which
        # the repo does not ship (``test_export_download_names.py`` stubs it the same
        # way). A stub lets that body reach its recorders, so "the body never ran" is
        # observed there too, and a future real exporter (a DOM-walker sidecar) can
        # never start from this file.
        exporter = types.ModuleType("src.services.html_editable_exporter")
        exporter.EditableExportError = type("EditableExportError", (Exception,), {})
        exporter.export = self._raiser("html_editable_exporter.export")
        mp.setitem(sys.modules, "src.services.html_editable_exporter", exporter)

    def _wrap_slides_body(self):
        """``slides.py``'s bodies run for real on a slides deck; these pass-through
        recorders note that a body started (each of the nine reaches one of them first)."""
        from src.api.routes import slides as slides_routes

        mp = self._monkeypatch
        for name in ("get_session_manager", "get_chat_service", "mark_dirty"):
            real = getattr(slides_routes, name)

            def _wrapped(*args, _real=real, _name=f"slides.{name}", **kwargs):
                self.body_ran.append(_name)
                return _real(*args, **kwargs)

            mp.setattr(slides_routes, name, _wrapped)

    def _seed_one_slide(self, sid):
        """One ``session_slides`` row and its deck row, through the real writers."""
        write_deck_level_columns(
            sid, title="MK-SLIDES-DECK", modified_by=OWNER,
            mutation=_ctx(sid, "write_deck_level", "deck"),
        )
        SlideWriter().write_slide(
            sid, 0, SLIDE_HTML, modified_by=OWNER,
            mutation=_ctx(sid, "write_slide", "slide"),
        )
        write_deck_level_columns(
            sid, slide_count=1, modified_by=OWNER,
            mutation=_ctx(sid, "write_deck_level", "deck"),
        )
        assert self.env.slide_htmls(sid) == [SLIDE_HTML]

    # -- calls ----------------------------------------------------------------
    def call(self, route_id, sid):
        _, _, method, path, kwargs, _ = _BY_ID[route_id]
        return getattr(self.client, method)(path, **kwargs(sid))

    def fake_guard(self, module):
        """Patch ``src.api.routes.<module>.refuse_if_htmlit`` with a 418 recorder.

        ``raising=True`` (the default): a module that does not import the guard by
        name fails here, which is the point."""
        calls: list = []

        def _fake(session_id, *, export=False):
            calls.append((session_id, export))
            raise HTTPException(status_code=418, detail="MK-GUARD-FAKE")

        self._monkeypatch.setattr(f"src.api.routes.{module}.refuse_if_htmlit", _fake)
        return calls


@pytest.fixture
def guard_client(env, monkeypatch):
    htmlit_deck.clear_build_cache()
    yield _GuardClient(env, monkeypatch)
    htmlit_deck.clear_build_cache()


#: Request telemetry the middleware writes for every request (fire and forget, so
#: possibly after the response): not the route's work, so not compared.
_TELEMETRY_TABLES = ("request_logs", "usage_events")


def _deck_state(env):
    """Every row of every table except the request telemetry."""
    return {t: rows for t, rows in env.tables().items() if t not in _TELEMETRY_TABLES}


def _detail(r):
    try:
        return r.json().get("detail")
    except ValueError:
        return None


# ---------------------------------------------------------------------------
# The guard on its own
# ---------------------------------------------------------------------------
def test_the_guard_texts_are_exact():
    guard = _guard()
    assert guard.EDIT_DETAIL == EDIT
    assert guard.EXPORT_DETAIL == EXPORT
    assert htmlit_deck.KIND_UNAVAILABLE_DETAIL == UNAVAILABLE


def test_the_guard_refuses_an_htmlit_deck_with_its_flag(guard_client):
    guard = _guard()
    with pytest.raises(HTTPException) as edit:
        guard.refuse_if_htmlit(guard_client.htmlit_sid)
    assert edit.value.status_code == 409 and edit.value.detail == EDIT
    with pytest.raises(HTTPException) as export:
        guard.refuse_if_htmlit(guard_client.htmlit_sid, export=True)
    assert export.value.status_code == 409 and export.value.detail == EXPORT


def test_the_guard_passes_a_slides_deck(guard_client):
    guard = _guard()
    assert guard.refuse_if_htmlit(guard_client.slides_sid) is None
    assert guard.refuse_if_htmlit(guard_client.slides_sid, export=True) is None


def test_the_guard_does_no_lookup_without_a_session(monkeypatch):
    guard = _guard()
    lookups: list = []

    def _boom(*args, **kwargs):
        lookups.append(args)
        raise htmlit_deck.HtmlitKindUnavailableError("MK-must-not-be-called")

    monkeypatch.setattr(htmlit_deck, "session_kind", _boom)
    assert guard.refuse_if_htmlit(None) is None
    assert guard.refuse_if_htmlit(None, export=True) is None
    assert lookups == []


def test_the_guard_reads_the_kind_through_the_module_and_fails_closed(monkeypatch):
    guard = _guard()
    seen: list = []

    def _boom(session_id, db=None):
        seen.append(session_id)
        raise htmlit_deck.HtmlitKindUnavailableError("MK-db-down")

    monkeypatch.setattr(htmlit_deck, "session_kind", _boom)
    with pytest.raises(htmlit_deck.HtmlitKindUnavailableError):
        guard.refuse_if_htmlit("MK-ANY-SESSION")
    assert seen == ["MK-ANY-SESSION"]

    monkeypatch.setattr(htmlit_deck, "session_kind", lambda session_id, db=None: "htmlit")
    with pytest.raises(HTTPException) as refused:
        guard.refuse_if_htmlit("MK-ANY-SESSION", export=True)
    assert refused.value.status_code == 409 and refused.value.detail == EXPORT


# ---------------------------------------------------------------------------
# The html-it sweep: 409 after the permission check, before any other work
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("route_id", ROUTE_IDS)
def test_every_refused_route_returns_its_409(guard_client, route_id):
    gc = guard_client
    _, module, _, path, _, detail = _BY_ID[route_id]
    before = _deck_state(gc.env)

    r = gc.call(route_id, gc.htmlit_sid)

    assert r.status_code == 409, (path, r.status_code, r.text[:300])
    assert _detail(r) == detail
    # Before any other work: no handler-body dependency was reached ...
    assert gc.body_ran == [], (path, gc.body_ran)
    # ... and nothing in the database changed.
    assert _deck_state(gc.env) == before
    # After the permission check: it ran, on this session, in this route's module.
    assert (module, gc.htmlit_sid) in gc.permission_calls, gc.permission_calls


@pytest.mark.parametrize("route_id", ROUTE_IDS)
def test_a_failed_kind_lookup_answers_503(guard_client, monkeypatch, route_id):
    gc = guard_client
    _, module, _, path, _, _ = _BY_ID[route_id]
    lookups: list = []

    def _boom(session_id, db=None):
        lookups.append(session_id)
        raise htmlit_deck.HtmlitKindUnavailableError("MK-db-down")

    monkeypatch.setattr(htmlit_deck, "session_kind", _boom)
    r = gc.call(route_id, gc.htmlit_sid)

    assert r.status_code == 503, (path, r.status_code, r.text[:300])
    assert _detail(r) == htmlit_deck.KIND_UNAVAILABLE_DETAIL
    assert gc.htmlit_sid in lookups
    assert gc.body_ran == [], (path, gc.body_ran)
    assert (module, gc.htmlit_sid) in gc.permission_calls


# ---------------------------------------------------------------------------
# A slides deck
# ---------------------------------------------------------------------------
#: What each ``slides.py`` route answers today on the one-slide slides deck, measured
#: before Task 12 (the guard must not change it). A 400 is the route's own logic.
SLIDES_DECK_TODAY = {
    "insert": (200, None),
    "reorder": (200, None),
    "update": (200, None),
    "notes": (200, None),
    "duplicate": (200, None),
    "delete": (400, "Cannot delete last slide"),
    "slide-verification": (200, None),
    "version-verification": (400, "Version 1 not found"),
    "sync-verification": (200, None),
}
assert sorted(SLIDES_DECK_TODAY) == sorted(SLIDES_ROUTE_IDS)


@pytest.mark.parametrize("route_id", SLIDES_ROUTE_IDS)
def test_a_slides_deck_runs_the_slide_routes(guard_client, route_id):
    """The nine ``slides.py`` routes run their real bodies on a slides deck and
    answer exactly what they answer today; never a refusal."""
    gc = guard_client
    path = _BY_ID[route_id][3]
    r = gc.call(route_id, gc.slides_sid)

    assert r.status_code != 409, (path, r.status_code, r.text[:300])
    assert _detail(r) not in (EDIT, EXPORT)
    status, detail = SLIDES_DECK_TODAY[route_id]
    assert r.status_code == status, (path, r.status_code, r.text[:300])
    if detail is not None:
        assert _detail(r) == detail
    assert any(name.startswith("slides.") for name in gc.body_ran), (path, gc.body_ran)


@pytest.mark.parametrize("route_id", ROUTE_IDS)
def test_each_route_calls_its_guard_first_with_its_flag(guard_client, route_id):
    """The guard name each module imported, faked: every route hands it the
    request's session id and its own ``export`` flag, after the permission check
    and before its body. On a slides deck, so no real guard would refuse."""
    gc = guard_client
    _, module, _, path, _, detail = _BY_ID[route_id]
    calls = gc.fake_guard(module)

    r = gc.call(route_id, gc.slides_sid)

    assert r.status_code == 418, (path, r.status_code, r.text[:300])
    assert calls == [(gc.slides_sid, detail == EXPORT)]
    assert gc.body_ran == [], (path, gc.body_ran)
    assert (module, gc.slides_sid) in gc.permission_calls


def test_the_export_flag_follows_the_module():
    """Sanity of the table itself: export text exactly for export.py and google_slides.py."""
    for route_id, module, *_rest, detail in _ROUTES:
        assert (detail == EXPORT) == (module in ("export", "google_slides")), route_id


# ---------------------------------------------------------------------------
# Optional session ids, and the version routes
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "path,body,reached",
    [
        ("/api/export/pptx/editable/from-images", {"images": [PNG]}, "pptx.Presentation"),
        ("/api/export/pptx/editable/from-images", {"session_id": None, "images": [PNG]},
         "pptx.Presentation"),
        ("/api/export/pptx/editable/from-records", {"slides": [{"nodes": []}]}, "build_pptx"),
        ("/api/export/pptx/editable/from-records", {"session_id": None, "slides": [{"nodes": []}]},
         "build_pptx"),
    ],
)
def test_an_optional_session_id_refuses_only_when_given(guard_client, monkeypatch, path, body, reached):
    gc = guard_client
    lookups: list = []

    def _no_lookup(*args, **kwargs):
        lookups.append(args)
        raise htmlit_deck.HtmlitKindUnavailableError("MK-must-not-be-called")

    monkeypatch.setattr(htmlit_deck, "session_kind", _no_lookup)
    r = gc.client.post(path, json=body)

    assert r.status_code != 409 and _detail(r) not in (EDIT, EXPORT)
    assert r.status_code != 503
    assert lookups == []
    # The body ran (to its first downstream call, a recorder): nothing refused it.
    assert gc.body_ran == [reached], gc.body_ran


def test_the_version_routes_keep_working(guard_client):
    gc = guard_client
    sid, c = gc.htmlit_sid, gc.client

    created = c.post("/api/slides/versions/create", json={"session_id": sid, "description": "MK-SAVE"})
    assert created.status_code == 200, created.text[:300]
    listed = c.get("/api/slides/versions", params={"session_id": sid})
    assert listed.status_code == 200, listed.text[:300]
    current = c.get("/api/slides/versions/current", params={"session_id": sid})
    assert current.status_code == 200, current.text[:300]
    for r in (created, listed, current):
        assert _detail(r) not in (EDIT, EXPORT)
