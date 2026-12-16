"""Task 11: the sandboxed html-it file route, its headers, and the slides read's ``htmlit`` block.

What is pinned here:

* ``GET /api/sessions/{id}/htmlit/{file}`` serves exactly ``deck.html``,
  ``deck_presenter.html`` and ``runbook.html``, built from the deck owner's stored
  story, after a ``CAN_VIEW`` check. Any other name is a 404 refused before any
  lookup or permission call; a session with no story is a 404; neither is a 500
  (Review Focus 4). A failed story read is the 503 with the Global Constraints text,
  and a story the kit no longer builds gets the fallback page, a 200.
* ``SecurityHeadersMiddleware`` gives the three files the sandbox policy (the deck:
  no ``X-Frame-Options``; the presenter and runbook: ``frame-ancestors 'self'`` and
  ``SAMEORIGIN``), ``Referrer-Policy: no-referrer``, and keeps ``nosniff`` and HSTS.
  The route's marker header never reaches the browser. Every other response keeps
  today's headers, and ``DOCUMENT_CSP`` and ``API_CSP`` are unchanged.
* ``GET /api/sessions/{id}/slides`` carries ``htmlit``: ``{version, title, mode,
  updated_at, kit_version}`` or None, and never fails because of html-it.
* The session lists show an html-it deck with its topic count.

The database is the rollback suite's real, file-backed SQLite (``env`` from
``tests/unit/test_generation_rollback.py``). It routes every ``get_db_session`` (and
``get_db``) through ``get_session_local``, and a file-backed engine gives every
``TestClient`` worker thread a connection to the same schema and rows.

This module's name contains ``htmlit``, so Ruling R1's autouse fixture leaves the
real ``session_kind`` in place here.
"""

from __future__ import annotations

import json
import pathlib
from types import SimpleNamespace

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from starlette.responses import HTMLResponse

from src.api.middleware import security_headers as sh
from src.database.models.profile_contributor import PermissionLevel
from src.services import htmlit_deck
from tests.unit.test_generation_rollback import (  # noqa: F401  (fixtures)
    OWNER,
    _no_request_id_in_context,
    env,
)

FIX = pathlib.Path(__file__).parent / "fixtures" / "htmlit_stories"
POV = json.loads((FIX / "pov_example.json").read_text())  # 9 topics
DEMO = json.loads((FIX / "demo_example.json").read_text())  # 10 topics

DECK_CSP = ("sandbox allow-scripts allow-popups allow-popups-to-escape-sandbox allow-modals allow-downloads; "
            "default-src 'none'; script-src 'unsafe-inline' https://cdn.jsdelivr.net; "
            "style-src 'unsafe-inline' https://fonts.googleapis.com; font-src data: https://fonts.gstatic.com; "
            "img-src data: blob:; connect-src https://cdn.jsdelivr.net https://fonts.googleapis.com https://fonts.gstatic.com; "
            "frame-src 'self'; form-action 'none'; base-uri 'none'; object-src 'none'")
PAGE_CSP = DECK_CSP + "; frame-ancestors 'self'"

#: The route's marker, as the brief names it. A literal here, so the tests that
#: guard today's behaviour do not depend on the new constant existing.
MARKER = "x-tellr-htmlit"

#: Global Constraints copy, exact.
FALLBACK = "This deck was made with an earlier html-it. Send any message in the chat to rebuild it."
UNAVAILABLE = "Tellr couldn't check this deck right now. Try again in a minute."

#: Today's policies (security_headers.py before Task 11), exact. Task 11 must not change them.
TODAY_DOCUMENT_CSP = (
    "default-src 'self'; "
    "script-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net https://cdn.tailwindcss.com; "
    "style-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net https://fonts.googleapis.com; "
    "img-src 'self' data:; "
    "font-src 'self' data: https://cdn.jsdelivr.net https://fonts.gstatic.com; "
    "connect-src 'self'; "
    "frame-src 'self'; "
    "frame-ancestors 'none'; "
    "object-src 'none'; "
    "base-uri 'none'"
)
TODAY_API_CSP = "default-src 'none'; frame-ancestors 'none'"
TODAY_STATIC = {
    "X-Frame-Options": "DENY",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "same-origin",
    "Strict-Transport-Security": "max-age=31536000; includeSubDomains",
}
HSTS = TODAY_STATIC["Strict-Transport-Security"]

#: Names that are not one of the three files. Each must be a 404 that never reaches
#: the permission check or the story read. The first group reaches the handler as
#: ``file_name``; the traversal group may be refused by the router instead. A bare
#: ``..`` is left out: the client normalises ``/htmlit/..`` to ``/api/sessions/{id}``,
#: which is the session route, not this one.
UNKNOWN_NAMES = ("deck.htm", "index.html", "secrets.html", "DECK.HTML", "deck.html.bak",
                 "runbook", "deck_presenter.htm", "demo_story.json")
TRAVERSAL_NAMES = ("../secrets.html", "..%2Fsecrets.html", "%2e%2e%2fsecrets.html",
                   "..%2F..%2Fsrc%2Fapi%2Fmain.py")


# ---------------------------------------------------------------------------
# The client
# ---------------------------------------------------------------------------
class _AppClient:
    """``TestClient(app)`` on the rollback ``env``, with one owner session ``sid``."""

    def __init__(self, env, monkeypatch):
        from src.api.main import app

        self.env = env
        self._monkeypatch = monkeypatch
        self.client = TestClient(app, raise_server_exceptions=False)
        self.sid = env.new_session(created_by=OWNER, title="MK-ROUTES", pinned=True)
        #: Every call the (no-op) permission check received: ``(session_id, level)``.
        self.permission_calls: list = []

        def _no_op_check(*args, **kwargs):
            session_id = args[0] if args else kwargs.get("session_id")
            level = args[1] if len(args) > 1 else kwargs.get("min_permission", PermissionLevel.CAN_VIEW)
            self.permission_calls.append((session_id, level))

        monkeypatch.setattr("src.api.routes.sessions._check_deck_permission_for_session", _no_op_check)

    # -- writes -------------------------------------------------------------
    def store(self, story, sid=None):
        """A direct ``_write`` on the owner: the story row only, no deck row, no event."""
        db = self.env.factory()
        try:
            version = htmlit_deck._write(db, self.env.pk(sid or self.sid), story)
            db.commit()
            return version
        finally:
            db.close()

    def store_via_save_story(self, story, sid=None):
        """Task 7's ``save_story`` outside a turn (no request id: the fence lets it through)."""
        return htmlit_deck.save_story(sid or self.sid, story, graph_release_id=self.env.release_id)

    # -- reads --------------------------------------------------------------
    def get_file(self, name, sid=None):
        return self.client.get(f"/api/sessions/{sid or self.sid}/htmlit/{name}")

    def slides(self, sid=None):
        return self.client.get(f"/api/sessions/{sid or self.sid}/slides")

    def list_item(self, sid=None):
        """This session's item from ``GET /api/sessions``, as the owner."""
        self._monkeypatch.setattr("src.api.routes.sessions.get_current_user", lambda: OWNER)
        r = self.client.get("/api/sessions")
        assert r.status_code == 200, r.text
        items = [s for s in r.json()["sessions"] if s["session_id"] == (sid or self.sid)]
        assert len(items) == 1, r.json()
        return items[0]


@pytest.fixture
def app_client(env, monkeypatch):
    htmlit_deck.clear_build_cache()
    yield _AppClient(env, monkeypatch)
    htmlit_deck.clear_build_cache()


def _record_loads(monkeypatch):
    """Wrap ``htmlit_deck.load`` so every story read is recorded; it still reads for real."""
    calls: list = []
    real = htmlit_deck.load

    def _load(session_id):
        calls.append(session_id)
        return real(session_id)

    monkeypatch.setattr(htmlit_deck, "load", _load)
    return calls


def _raise(exc):
    def _f(*args, **kwargs):
        raise exc
    return _f


def _assert_no_marker(r):
    """The route's marker (any ``x-tellr-*`` header) never reaches the browser."""
    leaked = [k for k in r.headers.keys() if k.lower().startswith("x-tellr")]
    assert not leaked, f"marker header leaked: {leaked}"


def _assert_todays_headers(r, csp):
    for name, value in TODAY_STATIC.items():
        assert r.headers.get(name) == value, (name, r.headers.get(name))
    assert r.headers["Content-Security-Policy"] == csp
    _assert_no_marker(r)


def _assert_a_safe_404(r):
    """A 404, never a 500, with no marker; never an unsandboxed HTML document."""
    assert r.status_code == 404, (r.status_code, r.text[:200])
    _assert_no_marker(r)
    assert r.headers.get("X-Content-Type-Options") == "nosniff"
    csp = r.headers.get("Content-Security-Policy", "")
    if r.headers.get("content-type", "").startswith("text/html"):
        assert csp.startswith("sandbox "), csp
    else:
        assert csp == TODAY_API_CSP, csp
    assert FALLBACK not in r.text


# ---------------------------------------------------------------------------
# The policies
# ---------------------------------------------------------------------------
def test_policies_are_exact():
    assert sh.HTMLIT_DECK_CSP == DECK_CSP
    assert sh.HTMLIT_PAGE_CSP == DECK_CSP + "; frame-ancestors 'self'"
    assert "allow-same-origin" not in DECK_CSP and "allow-forms" not in DECK_CSP


def test_the_marker_is_named_as_the_brief_says():
    assert sh.HTMLIT_DECK_MARKER.lower() == MARKER


def test_document_and_api_policies_are_unchanged():
    """Regression guard: Task 11 adds policies; it never edits today's two."""
    assert sh.DOCUMENT_CSP == TODAY_DOCUMENT_CSP
    assert sh.API_CSP == TODAY_API_CSP


# ---------------------------------------------------------------------------
# The middleware on its own
# ---------------------------------------------------------------------------
@pytest.fixture
def bare_client():
    """The middleware on a bare app: marked html-it pages, an SPA page, a JSON API."""
    app = FastAPI()
    app.add_middleware(sh.SecurityHeadersMiddleware)

    @app.get("/marked/{kind}", response_class=HTMLResponse)
    async def marked(kind: str):
        return HTMLResponse("<html><body>MK-MARKED</body></html>",
                            headers={MARKER: kind, "Cache-Control": "no-store"})

    @app.get("/spa", response_class=HTMLResponse)
    async def spa():
        return "<html><body>spa</body></html>"

    @app.get("/api/thing")
    async def api_thing():
        return {"ok": True}

    return TestClient(app)


def test_the_middleware_gives_a_marked_deck_its_headers_and_drops_the_marker(bare_client):
    r = bare_client.get("/marked/deck")
    assert r.headers["Content-Security-Policy"] == DECK_CSP
    assert "X-Frame-Options" not in r.headers
    assert r.headers["Referrer-Policy"] == "no-referrer"
    assert r.headers["X-Content-Type-Options"] == "nosniff"
    assert r.headers["Strict-Transport-Security"] == HSTS
    assert r.headers["Cache-Control"] == "no-store"
    _assert_no_marker(r)


def test_the_middleware_gives_a_marked_page_its_headers_and_drops_the_marker(bare_client):
    r = bare_client.get("/marked/page")
    assert r.headers["Content-Security-Policy"] == PAGE_CSP
    assert r.headers["X-Frame-Options"] == "SAMEORIGIN"
    assert r.headers["Referrer-Policy"] == "no-referrer"
    assert r.headers["X-Content-Type-Options"] == "nosniff"
    assert r.headers["Strict-Transport-Security"] == HSTS
    _assert_no_marker(r)


def test_the_middleware_leaves_unmarked_responses_as_today(bare_client):
    """Regression guard: an unmarked HTML page and a JSON API keep today's headers."""
    _assert_todays_headers(bare_client.get("/spa"), TODAY_DOCUMENT_CSP)
    _assert_todays_headers(bare_client.get("/api/thing"), TODAY_API_CSP)
    _assert_todays_headers(bare_client.get("/no-such-route"), TODAY_API_CSP)


# ---------------------------------------------------------------------------
# The three files
# ---------------------------------------------------------------------------
def test_deck_headers(app_client):
    app_client.store(POV)
    r = app_client.get_file("deck.html")
    assert r.status_code == 200
    assert r.headers["Content-Security-Policy"] == DECK_CSP
    assert "X-Frame-Options" not in r.headers
    assert r.headers["Referrer-Policy"] == "no-referrer"
    assert r.headers["Cache-Control"] == "no-store"
    assert sh.HTMLIT_DECK_MARKER not in r.headers
    assert 'data-notes-url="deck_presenter.html"' in r.text


@pytest.mark.parametrize("name", ["deck_presenter.html", "runbook.html"])
def test_presenter_and_runbook_headers(app_client, name):
    app_client.store(POV)
    r = app_client.get_file(name)
    assert r.headers["Content-Security-Policy"] == DECK_CSP + "; frame-ancestors 'self'"
    assert r.headers["X-Frame-Options"] == "SAMEORIGIN"
    assert r.headers["Referrer-Policy"] == "no-referrer" and r.headers["Cache-Control"] == "no-store"


@pytest.mark.parametrize("name", list(htmlit_deck.FILES))
def test_every_file_keeps_nosniff_and_hsts_and_never_shows_the_marker(app_client, name):
    app_client.store(POV)
    r = app_client.get_file(name)
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/html")
    assert r.headers["X-Content-Type-Options"] == "nosniff"
    assert r.headers["Strict-Transport-Security"] == HSTS
    assert "allow-same-origin" not in r.headers["Content-Security-Policy"]
    _assert_no_marker(r)


def test_each_file_is_its_own_build_of_the_stored_story(app_client):
    """The bodies are html-it's builds of the stored story, each file its own. The fourth is the single file
    Save as HTML downloads (Requirement 1, 2026-12-09)."""
    app_client.store(POV)
    bodies = {name: app_client.get_file(name).text for name in htmlit_deck.FILES}
    for name, body in bodies.items():
        assert body == htmlit_deck.render(POV, name), name
    assert len(set(bodies.values())) == 4
    assert POV["title"] in bodies["deck.html"]
    assert bodies["deck_single_file.html"] == htmlit_deck.render(POV, htmlit_deck.SINGLE_FILE_NAME)


def test_the_file_follows_the_latest_story(app_client):
    """No stale cache: a new story is what the next request serves."""
    app_client.store(POV)
    assert app_client.get_file("deck.html").text == htmlit_deck.render(POV, "deck.html")
    app_client.store(DEMO)
    r = app_client.get_file("deck.html")
    assert r.text == htmlit_deck.render(DEMO, "deck.html")
    assert r.text != htmlit_deck.render(POV, "deck.html")


def test_a_contributor_session_serves_the_owners_deck(app_client):
    app_client.store(POV)
    contrib = app_client.env.contributor(app_client.sid)
    r = app_client.get_file("deck.html", sid=contrib)
    assert r.status_code == 200
    assert r.text == htmlit_deck.render(POV, "deck.html")
    assert r.headers["Content-Security-Policy"] == DECK_CSP


def test_every_other_response_keeps_todays_headers(app_client):
    r = app_client.client.get(f"/api/sessions/{app_client.sid}/slides")
    assert r.headers["X-Frame-Options"] == "DENY" and r.headers["Referrer-Policy"] == "same-origin"


def test_the_slides_read_and_health_keep_todays_headers_exactly(app_client):
    """Regression guard, also with a story stored: only the three files change."""
    app_client.store(POV)
    _assert_todays_headers(app_client.slides(), TODAY_API_CSP)
    _assert_todays_headers(app_client.client.get("/api/health"), TODAY_API_CSP)


# ---------------------------------------------------------------------------
# Refusals: unknown names, no story, no permission (Review Focus 4)
# ---------------------------------------------------------------------------
def test_htmlit_route_404s_without_a_story_or_for_an_unknown_file(app_client):
    """Review Focus 4."""
    assert app_client.get_file("deck.html").status_code == 404
    app_client.store(POV)
    for bad in ("../secrets.html", "deck.htm", "index.html"):
        assert app_client.get_file(bad).status_code == 404
    # The same session serves the real file, so the 404s above are refusals, not a missing route.
    assert app_client.get_file("deck.html").status_code == 200


@pytest.mark.parametrize("name", list(htmlit_deck.FILES))
def test_no_story_is_a_safe_404_for_every_file(app_client, name):
    _assert_a_safe_404(app_client.get_file(name))


@pytest.mark.parametrize("name", UNKNOWN_NAMES + TRAVERSAL_NAMES)
def test_an_unknown_name_is_a_safe_404_refused_before_any_lookup(app_client, monkeypatch, name):
    app_client.store(POV)
    loads = _record_loads(monkeypatch)
    _assert_a_safe_404(app_client.get_file(name))
    assert loads == [], f"{name!r} reached the story read"
    assert app_client.permission_calls == [], f"{name!r} reached the permission check"
    # Positive control: a known name on the same session reaches both, once each.
    assert app_client.get_file("deck.html").status_code == 200
    assert loads == [app_client.sid]
    assert app_client.permission_calls == [(app_client.sid, PermissionLevel.CAN_VIEW)]


def test_a_missing_session_is_a_404_through_the_real_permission_check(app_client, monkeypatch):
    from src.api.routes import _authz

    monkeypatch.setattr("src.api.routes.sessions._check_deck_permission_for_session",
                        _authz._check_deck_permission_for_session)
    for name in htmlit_deck.FILES:
        _assert_a_safe_404(app_client.get_file(name, sid="rb-no-such-session"))


def test_the_permission_check_is_can_view_on_the_requested_session(app_client):
    app_client.store(POV)
    contrib = app_client.env.contributor(app_client.sid)
    assert app_client.get_file("runbook.html").status_code == 200
    assert app_client.get_file("deck.html", sid=contrib).status_code == 200
    assert app_client.permission_calls == [
        (app_client.sid, PermissionLevel.CAN_VIEW),
        (contrib, PermissionLevel.CAN_VIEW),
    ]


def test_view_permission_is_required(app_client, monkeypatch):
    app_client.store(POV)
    def deny(session_id, min_permission):
        raise HTTPException(status_code=403, detail="no")
    monkeypatch.setattr("src.api.routes.sessions._check_deck_permission_for_session", deny)
    assert app_client.get_file("deck.html").status_code == 403


@pytest.mark.parametrize("name", list(htmlit_deck.FILES))
def test_a_refused_viewer_never_reaches_the_story(app_client, monkeypatch, name):
    app_client.store(POV)
    loads = _record_loads(monkeypatch)
    renders: list = []
    real_render = htmlit_deck.render
    monkeypatch.setattr(htmlit_deck, "render",
                        lambda s, w: renders.append(w) or real_render(s, w))
    monkeypatch.setattr("src.api.routes.sessions._check_deck_permission_for_session",
                        _raise(HTTPException(status_code=403, detail="no")))
    r = app_client.get_file(name)
    assert r.status_code == 403
    assert loads == [] and renders == []
    assert POV["title"] not in r.text
    _assert_todays_headers(r, TODAY_API_CSP)


# ---------------------------------------------------------------------------
# A failed story read, and a story the kit no longer builds
# ---------------------------------------------------------------------------
def test_a_failed_story_read_answers_503(app_client, monkeypatch):
    app_client.store(POV)
    monkeypatch.setattr(htmlit_deck, "load", lambda s: (_ for _ in ()).throw(RuntimeError("db")))
    r = app_client.get_file("deck.html")
    assert r.status_code == 503 and r.json()["detail"] == htmlit_deck.KIND_UNAVAILABLE_DETAIL


@pytest.mark.parametrize("name", list(htmlit_deck.FILES))
def test_a_failed_story_read_is_the_503_text_under_todays_headers(app_client, monkeypatch, name):
    app_client.store(POV)
    monkeypatch.setattr(htmlit_deck, "load", _raise(RuntimeError("MK-DB-DOWN")))
    r = app_client.get_file(name)
    assert r.status_code == 503
    assert r.json() == {"detail": UNAVAILABLE}
    assert "MK-DB-DOWN" not in r.text
    _assert_todays_headers(r, TODAY_API_CSP)


def test_a_story_the_kit_no_longer_builds_gets_the_fallback_page(app_client, monkeypatch):
    app_client.store(POV)
    monkeypatch.setattr(htmlit_deck, "render", lambda s, w: (_ for _ in ()).throw(ValueError("old")) if w != "deck_presenter.html" else "")
    r = app_client.get_file("deck.html")
    assert r.status_code == 200
    assert "This deck was made with an earlier html-it. Send any message in the chat to rebuild it." in r.text
    assert r.headers["Content-Security-Policy"] == DECK_CSP


@pytest.mark.parametrize("name,csp,frame", [
    ("deck.html", DECK_CSP, None),
    ("deck_presenter.html", PAGE_CSP, "SAMEORIGIN"),
    ("runbook.html", PAGE_CSP, "SAMEORIGIN"),
], ids=["deck", "presenter", "runbook"])
def test_the_fallback_page_carries_its_files_policy_and_is_self_contained(
    app_client, monkeypatch, name, csp, frame
):
    app_client.store(POV)
    monkeypatch.setattr(htmlit_deck, "render", _raise(ValueError("MK-OLD-KIT-ERROR")))
    r = app_client.get_file(name)
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/html")
    assert FALLBACK in r.text
    assert "MK-OLD-KIT-ERROR" not in r.text
    assert r.headers["Content-Security-Policy"] == csp
    assert r.headers.get("X-Frame-Options") == frame
    assert r.headers["Referrer-Policy"] == "no-referrer"
    assert r.headers["Cache-Control"] == "no-store"
    assert r.headers["X-Content-Type-Options"] == "nosniff"
    _assert_no_marker(r)
    body = r.text.lower()
    assert "<html" in body or "<!doctype html" in body
    for external in ("<script", "<link", " src=", "<iframe", "@import"):
        assert external not in body, f"the fallback page loads something: {external}"


def test_a_stored_story_the_real_kit_rejects_gets_the_fallback_page(app_client):
    """No patching: html-it's own builder refuses this story with a ValueError."""
    old = {"title": "MK-OLD-STORY", "mode": "demo"}
    with pytest.raises(ValueError):
        htmlit_deck.render(old, "deck.html")
    app_client.store(old)
    for name, csp in (("deck.html", DECK_CSP), ("runbook.html", PAGE_CSP)):
        r = app_client.get_file(name)
        assert r.status_code == 200, name
        assert FALLBACK in r.text, name
        assert r.headers["Content-Security-Policy"] == csp
    # The presenter is the vendored template, whatever the story.
    r = app_client.get_file("deck_presenter.html")
    assert r.status_code == 200
    assert r.text == htmlit_deck.render(old, "deck_presenter.html")


def test_only_a_value_error_gets_the_fallback_page(app_client, monkeypatch):
    """Another build error is not a stale story; it must not be dressed up as one."""
    app_client.store(POV)
    monkeypatch.setattr(htmlit_deck, "render", _raise(RuntimeError("MK-NOT-A-STORY-PROBLEM")))
    r = app_client.get_file("deck.html")
    assert r.status_code != 200
    assert FALLBACK not in r.text
    _assert_no_marker(r)


# ---------------------------------------------------------------------------
# The slides read's htmlit block
# ---------------------------------------------------------------------------
def test_slides_read_has_the_htmlit_block_and_never_fails_on_html_it(app_client, monkeypatch):
    app_client.store(POV)
    block = app_client.client.get(f"/api/sessions/{app_client.sid}/slides").json()["htmlit"]
    assert block["version"] == 1 and block["title"] == POV["title"] and block["kit_version"] == "0.5.3"
    monkeypatch.setattr(htmlit_deck, "load", lambda s: (_ for _ in ()).throw(RuntimeError("db")))
    r = app_client.client.get(f"/api/sessions/{app_client.sid}/slides")
    assert r.status_code == 200 and r.json().get("htmlit") is None


def test_the_htmlit_block_has_exactly_its_five_fields_from_the_stored_story(app_client):
    """The block's fields, each from the stored story. Eight now: Task 4 (Robert point 1b, the topic ribbon) adds
    ``topics``, Task 10 (Robert point 6, a design system's look) adds ``look``, and Task 17b adds ``builds_level``.
    The name keeps "five" so the ledger and the PR body name one test (Correction 11)."""
    app_client.store(DEMO)  # carries no "mode"
    app_client.store(POV)  # version 2, a different story, mode "pov"
    r = app_client.slides()
    assert r.status_code == 200
    block = r.json()["htmlit"]
    # Eight fields: the original five plus Task 4's topics, Task 10's look and Task 17b's builds_level.
    assert set(block) == {"version", "title", "mode", "updated_at", "kit_version", "topics", "look", "builds_level"}
    assert block["look"] is None, "a story with no deck.look has no look"
    assert block["builds_level"] == "medium", "a story with no builds level builds at Medium"
    assert block["topics"] == [{"id": t.id, "label": t.label} for t in htmlit_deck.topics(POV)]
    assert block["topics"] != [{"id": t.id, "label": t.label} for t in htmlit_deck.topics(DEMO)]
    stored = htmlit_deck.load(app_client.sid)
    assert block["version"] == 2 == stored["version"]
    assert block["title"] == POV["title"] != DEMO["title"]
    assert block["mode"] == POV["mode"] == "pov"
    assert block["updated_at"] == stored["updated_at"] and block["updated_at"]
    assert block["kit_version"] == htmlit_deck.kit_version()


def test_the_htmlit_block_reads_the_kit_version_and_the_stored_mode_live(app_client, monkeypatch):
    """Review: a hard-coded kit version or mode passed the five-field test above."""
    app_client.store(dict(POV, mode="demo"))
    monkeypatch.setattr(htmlit_deck, "kit_version", lambda: "9.9.9-review")
    block = app_client.slides().json()["htmlit"]
    assert block["kit_version"] == "9.9.9-review"
    assert block["mode"] == "demo"


def test_the_slides_read_survives_a_kit_version_error(app_client, monkeypatch):
    """The slides read falls back quietly on any html-it error, not only a failed load."""
    app_client.store(POV)
    monkeypatch.setattr(htmlit_deck, "kit_version", _raise(FileNotFoundError("PROVENANCE.md")))
    r = app_client.slides()
    assert r.status_code == 200, r.text
    assert r.json()["htmlit"] is None
    _assert_todays_headers(r, TODAY_API_CSP)


def test_the_htmlit_block_is_null_on_a_session_with_no_story(app_client):
    r = app_client.slides()
    assert r.status_code == 200
    body = r.json()
    assert "htmlit" in body and body["htmlit"] is None
    assert body["session_id"] == app_client.sid


def test_a_contributor_reads_the_owners_htmlit_block(app_client):
    app_client.store(POV)
    contrib = app_client.env.contributor(app_client.sid)
    block = app_client.slides(sid=contrib).json()["htmlit"]
    assert block["title"] == POV["title"] and block["version"] == 1


@pytest.mark.parametrize("exc", [RuntimeError("db"), htmlit_deck.HtmlitKindUnavailableError("db")])
def test_the_slides_read_survives_any_html_it_error(app_client, monkeypatch, exc):
    app_client.store_via_save_story(POV)  # the deck row exists too
    monkeypatch.setattr(htmlit_deck, "load", _raise(exc))
    monkeypatch.setattr(htmlit_deck, "session_kind", _raise(htmlit_deck.HtmlitKindUnavailableError("db")))
    r = app_client.slides()
    assert r.status_code == 200, r.text
    body = r.json()
    assert "htmlit" in body and body["htmlit"] is None
    _assert_todays_headers(r, TODAY_API_CSP)


# ---------------------------------------------------------------------------
# The session lists
# ---------------------------------------------------------------------------
def test_session_lists_show_the_topic_count(app_client):
    app_client.store_via_save_story(POV)
    item = app_client.list_item()
    assert item["has_slide_deck"] is True and item["slide_count"] == htmlit_deck.topic_count(POV)


def test_the_shared_list_shows_the_topic_count(app_client, monkeypatch):
    """Regression guard on ``GET /api/sessions/shared`` (``sessions.py`` near :275)."""
    app_client.store_via_save_story(DEMO)
    owner_pk = app_client.env.pk(app_client.sid)
    monkeypatch.setattr(
        "src.api.routes.sessions.get_permission_context",
        lambda: SimpleNamespace(user_id="u-viewer", user_name="viewer@example.com", group_ids=[]),
    )
    monkeypatch.setattr(
        "src.api.routes.sessions.get_permission_service",
        lambda: SimpleNamespace(
            get_shared_session_ids=lambda db, **k: [owner_pk],
            get_deck_permission=lambda db, pk, **k: PermissionLevel.CAN_VIEW,
        ),
    )
    r = app_client.client.get("/api/sessions/shared")
    assert r.status_code == 200, r.text
    items = [p for p in r.json()["presentations"] if p["session_id"] == app_client.sid]
    assert len(items) == 1, r.json()
    assert items[0]["has_slide_deck"] is True
    assert items[0]["slide_count"] == htmlit_deck.topic_count(DEMO) == 10
