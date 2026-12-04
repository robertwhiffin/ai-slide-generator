"""session_kind's four rules, fail closed, and the four Legacy writers (Task 3).

This module's name contains ``htmlit``, so the autouse fixture in
``tests/conftest.py`` (Ruling R1) leaves the real ``session_kind`` in place here.
"""
from __future__ import annotations

import contextlib
import copy
import logging
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from src.core.database import Base, _run_migrations
from src.database.models import UserSession
from src.database.models.design_system import DesignSystem
from src.database.models.graph_configuration import GraphRelease
from src.database.models.htmlit_deck import HtmlitDeck
from src.database.models.profile import ConfigProfile
from src.database.models.session import SessionSlide
from src.services import htmlit_deck
from tests.unit.conftest import (
    _make_factory,
    _make_fake_db,
    _new_session_id,
)

DEFAULT_STYLE = 5  # what the patched get_default_slide_style_id answers
OWN_STYLE = 9  # a session's own slide style, distinct from the default
_GET_DB_TARGETS = (
    "src.core.database.get_db_session",
    "src.api.services.session_manager.get_db_session",
    "src.api.routes.agent_config.get_db_session",
    "src.api.routes.profiles.get_db_session",
)


# ---------------------------------------------------------------------------
# Fixtures and helpers
# ---------------------------------------------------------------------------
def _make_shared_engine():
    """``_make_in_memory_engine``'s schema (create_all, then _run_migrations, so the
    html-it seed runs) on ONE connection shared across threads.

    The route tests need this: FastAPI runs handlers and their ``asyncio.to_thread``
    calls off the test's thread, and a plain ``sqlite:///:memory:`` engine gives each
    thread its own empty database (SingletonThreadPool)."""
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                           poolclass=StaticPool)
    Base.metadata.create_all(bind=engine)
    _run_migrations(engine)
    return engine


@pytest.fixture
def env(monkeypatch):
    engine = _make_shared_engine()
    factory = _make_factory(engine)
    fake = _make_fake_db(factory)
    for target in _GET_DB_TARGETS:
        monkeypatch.setattr(target, fake, raising=False)
    monkeypatch.setattr("src.core.settings_db.get_default_slide_style_id", lambda: DEFAULT_STYLE)
    with engine.connect() as c:
        ds_id = c.execute(
            text("select id from design_system where created_by = :c"),
            {"c": htmlit_deck.CREATED_BY},
        ).scalar_one()
    # An active Graph Release: an Agent lock pins it, and get_session projects it.
    now = datetime.now(timezone.utc)
    with factory.begin() as db:
        db.add(GraphRelease(id=1, version_number=1, release_note="t3", published_by="unit@x",
                            published_at=now, effective_from=now))
    return engine, factory, ds_id


@pytest.fixture
def route_client(env, monkeypatch):
    """``TestClient(app)`` with the permission gates no-opped; the writers run for real."""
    from fastapi.testclient import TestClient
    from src.api.main import app

    _, factory, _ = env
    monkeypatch.setattr("src.api.routes.agent_config._check_deck_permission_for_session",
                        lambda *a, **k: None)
    monkeypatch.setattr("src.api.routes.profiles._check_deck_permission_for_session",
                        lambda *a, **k: None)
    monkeypatch.setattr("src.api.routes.profiles.get_permission_service",
                        lambda: SimpleNamespace(require_use_profile=lambda db, profile_id: None))
    client = TestClient(app)

    def make_profile(*, agent_config):
        db = factory()
        row = ConfigProfile(name=f"p-{_new_session_id()}", agent_config=agent_config,
                            is_default=False, created_by="u@x")
        db.add(row)
        db.commit()
        pid = row.id
        db.close()
        return pid

    client.make_profile = make_profile
    return client


def _session(factory, *, config=None, deck_mode=None, parent_pk=None):
    db = factory()
    sid = _new_session_id()
    db.add(UserSession(session_id=sid, created_by="u@x", agent_config=config, deck_mode=deck_mode,
                       parent_session_id=parent_pk))
    db.commit()
    pk = db.query(UserSession).filter_by(session_id=sid).one().id
    db.close()
    return sid, pk


def _add(factory, row):
    db = factory()
    db.add(row)
    db.commit()
    db.close()


def _stored(factory, pk):
    db = factory()
    try:
        return db.get(UserSession, pk).agent_config or {}
    finally:
        db.close()


def _deck_mode(factory, pk):
    db = factory()
    try:
        return db.get(UserSession, pk).deck_mode
    finally:
        db.close()


def _assert_stripped(cfg):
    assert cfg.get("design_system_id") is None, cfg
    assert cfg.get("slide_style_id") == DEFAULT_STYLE, cfg


def _raise_on_new_session(monkeypatch):
    """Any attempt to open a second database session fails the test loudly."""

    @contextlib.contextmanager
    def _no(*a, **k):
        raise AssertionError("opened a second database session")
        yield  # pragma: no cover

    for target in ("src.core.database.get_db_session",
                   "src.api.services.session_manager.get_db_session"):
        monkeypatch.setattr(target, _no)


def _look_alike(engine):
    with engine.begin() as c:
        return c.execute(DesignSystem.__table__.insert().values(
            name="Look-alike", manifest_json={"name": "x", "x-tellr-deck-kind": "htmlit"},
            published=True, is_default=False, is_active=True, version=1,
            created_by="admin@x")).inserted_primary_key[0]


def _soft_delete(engine, ds_id):
    with engine.begin() as c:
        c.execute(DesignSystem.__table__.update().where(DesignSystem.id == ds_id)
                  .values(is_active=False))


# ---------------------------------------------------------------------------
# The seeded row is what the in-memory engine carries (sanity, Task 2's seed)
# ---------------------------------------------------------------------------
def test_the_engine_carries_the_seeded_htmlit_row(env):
    engine, _, ds_id = env
    with engine.connect() as c:
        row = c.execute(text("select created_by, is_active, manifest_json from design_system "
                             "where id = :i"), {"i": ds_id}).one()
    assert row.created_by == "system:htmlit" and row.is_active


# ---------------------------------------------------------------------------
# session_kind: the four rules, in order
# ---------------------------------------------------------------------------
def test_rule1_a_story_row_means_htmlit(env):
    _, factory, _ = env
    sid, pk = _session(factory, config={"slide_style_id": 3})
    _add(factory, HtmlitDeck(session_id=pk, story_json="{}", version=1))
    assert htmlit_deck.session_kind(sid) == "htmlit"


def test_rule1_a_story_row_beats_slide_rows(env):
    _, factory, _ = env
    sid, pk = _session(factory, config={"slide_style_id": 3})
    _add(factory, SessionSlide(session_id=pk, position=0, html="<div>1</div>"))
    _add(factory, HtmlitDeck(session_id=pk, story_json="{}", version=1))
    assert htmlit_deck.session_kind(sid) == "htmlit"


def test_rule1_a_story_row_beats_legacy_mode(env):
    _, factory, _ = env
    sid, pk = _session(factory, config={"slide_style_id": 3}, deck_mode="legacy")
    _add(factory, HtmlitDeck(session_id=pk, story_json="{}", version=1))
    assert htmlit_deck.session_kind(sid) == "htmlit"


def test_rule2_slide_rows_mean_slides_even_with_the_htmlit_row_selected(env):
    _, factory, ds_id = env
    sid, pk = _session(factory, config={"design_system_id": ds_id}, deck_mode="agent")
    _add(factory, SessionSlide(session_id=pk, position=0, html="<div>1</div>"))
    assert htmlit_deck.session_kind(sid) == "slides"


def test_rule3_the_active_row_on_agent_or_unlocked_mode_means_htmlit(env):
    _, factory, ds_id = env
    agent_sid, _ = _session(factory, config={"design_system_id": ds_id}, deck_mode="agent")
    unlocked_sid, _ = _session(factory, config={"design_system_id": ds_id})
    assert htmlit_deck.session_kind(agent_sid) == "htmlit"
    assert htmlit_deck.session_kind(unlocked_sid) == "htmlit"


def test_rule3_not_on_a_legacy_deck(env):
    _, factory, ds_id = env
    sid, _ = _session(factory, config={"design_system_id": ds_id}, deck_mode="legacy")
    assert htmlit_deck.session_kind(sid) == "slides"


def test_rule3_needs_an_active_row(env):
    engine, factory, ds_id = env
    sid, _ = _session(factory, config={"design_system_id": ds_id}, deck_mode="agent")
    assert htmlit_deck.session_kind(sid) == "htmlit"  # control: the same session before the delete
    _soft_delete(engine, ds_id)
    assert htmlit_deck.session_kind(sid) == "slides"


def test_an_imported_row_with_the_marker_is_ordinary(env):
    engine, factory, _ = env
    other = _look_alike(engine)
    sid, _ = _session(factory, config={"design_system_id": other}, deck_mode="agent")
    assert htmlit_deck.session_kind(sid) == "slides"


def test_rule4_otherwise_slides(env):
    _, factory, _ = env
    assert htmlit_deck.session_kind(_session(factory, config={"slide_style_id": 1})[0]) == "slides"
    assert htmlit_deck.session_kind(_session(factory, config=None)[0]) == "slides"


def test_a_missing_session_is_slides(env):
    assert htmlit_deck.session_kind("no-such-session") == "slides"


# ---------------------------------------------------------------------------
# Review Focus 3: a contributor's kind is the deck owner's
# ---------------------------------------------------------------------------
def test_contributor_session_reads_the_owner_kind(env):
    """Review Focus 3: the kind is the deck owner's."""
    _, factory, ds_id = env
    owner_sid, owner_pk = _session(factory, config={"design_system_id": ds_id}, deck_mode="agent")
    contrib_sid, _ = _session(factory, config={"slide_style_id": 1}, parent_pk=owner_pk)
    assert htmlit_deck.session_kind(contrib_sid) == htmlit_deck.session_kind(owner_sid) == "htmlit"


def test_contributor_selecting_the_row_does_not_make_the_owner_deck_htmlit(env):
    _, factory, ds_id = env
    owner_sid, owner_pk = _session(factory, config={"slide_style_id": 1}, deck_mode="agent")
    contrib_sid, _ = _session(factory, config={"design_system_id": ds_id}, parent_pk=owner_pk)
    assert htmlit_deck.session_kind(owner_sid) == "slides"
    assert htmlit_deck.session_kind(contrib_sid) == "slides"


def test_contributor_reads_the_owner_story_and_slide_rows(env):
    _, factory, ds_id = env
    _, story_owner_pk = _session(factory, config={"slide_style_id": 1})
    _add(factory, HtmlitDeck(session_id=story_owner_pk, story_json="{}", version=1))
    story_contrib_sid, _ = _session(factory, config={"slide_style_id": 1}, parent_pk=story_owner_pk)
    assert htmlit_deck.session_kind(story_contrib_sid) == "htmlit"

    _, slides_owner_pk = _session(factory, config={"design_system_id": ds_id}, deck_mode="agent")
    _add(factory, SessionSlide(session_id=slides_owner_pk, position=0, html="<div>1</div>"))
    slides_contrib_sid, _ = _session(factory, config={"design_system_id": ds_id},
                                     parent_pk=slides_owner_pk)
    assert htmlit_deck.session_kind(slides_contrib_sid) == "slides"


def test_contributor_reads_the_owner_legacy_mode(env):
    _, factory, ds_id = env
    _, owner_pk = _session(factory, config={"design_system_id": ds_id}, deck_mode="legacy")
    contrib_sid, _ = _session(factory, config={"design_system_id": ds_id}, parent_pk=owner_pk)
    assert htmlit_deck.session_kind(contrib_sid) == "slides"


# ---------------------------------------------------------------------------
# Fail closed, and quietly only where allowed
# ---------------------------------------------------------------------------
def test_the_unavailable_error_and_its_text():
    assert issubclass(htmlit_deck.HtmlitKindUnavailableError, RuntimeError)
    assert htmlit_deck.KIND_UNAVAILABLE_DETAIL == (
        "Tellr couldn't check this deck right now. Try again in a minute.")


def test_lookup_errors_fail_closed_and_quietly_only_where_allowed(env, monkeypatch, caplog):
    def boom(*a, **k):
        raise RuntimeError("database unavailable")

    monkeypatch.setattr(htmlit_deck, "_owner", boom)
    with pytest.raises(htmlit_deck.HtmlitKindUnavailableError):
        htmlit_deck.session_kind("s1")
    with caplog.at_level(logging.WARNING, logger=htmlit_deck.__name__):
        assert htmlit_deck.session_kind_quietly("s1") == "slides"
    warned = [r for r in caplog.records if r.levelno >= logging.WARNING and "html-it" in r.getMessage()]
    assert warned, caplog.text


def test_a_failing_query_fails_closed(env, monkeypatch):
    """The error comes from the database itself: a session on an engine with no tables."""
    bare = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    monkeypatch.setattr("src.core.database.get_db_session",
                        _make_fake_db(sessionmaker(bind=bare, expire_on_commit=False)))
    with pytest.raises(htmlit_deck.HtmlitKindUnavailableError):
        htmlit_deck.session_kind("s1")


def test_a_failing_passed_db_fails_closed(env):
    class _BrokenDb:
        def query(self, *a, **k):
            raise RuntimeError("connection reset")

        def execute(self, *a, **k):
            raise RuntimeError("connection reset")

        def get(self, *a, **k):
            raise RuntimeError("connection reset")

    with pytest.raises(htmlit_deck.HtmlitKindUnavailableError):
        htmlit_deck.session_kind("s1", db=_BrokenDb())


def test_opening_the_session_fails_closed(env, monkeypatch):
    @contextlib.contextmanager
    def _down():
        raise ConnectionError("database unavailable")
        yield  # pragma: no cover

    monkeypatch.setattr("src.core.database.get_db_session", _down)
    with pytest.raises(htmlit_deck.HtmlitKindUnavailableError):
        htmlit_deck.session_kind("s1")


def test_quietly_answers_the_real_kind_when_the_lookup_works(env):
    _, factory, ds_id = env
    sid, _ = _session(factory, config={"design_system_id": ds_id}, deck_mode="agent")
    assert htmlit_deck.session_kind_quietly(sid) == "htmlit"


def test_quietly_with_no_session_makes_no_lookup(monkeypatch):
    calls = []
    monkeypatch.setattr(htmlit_deck, "session_kind",
                        lambda *a, **k: calls.append(a) or "htmlit")
    assert htmlit_deck.session_kind_quietly(None) == "slides"
    assert calls == []


# ---------------------------------------------------------------------------
# The passed db is used; no second session is opened
# ---------------------------------------------------------------------------
def test_session_kind_uses_the_passed_db(env, monkeypatch):
    _, factory, ds_id = env
    htmlit_sid, _ = _session(factory, config={"design_system_id": ds_id}, deck_mode="agent")
    slides_sid, _ = _session(factory, config={"slide_style_id": 1})
    _raise_on_new_session(monkeypatch)
    db = factory()
    try:
        assert htmlit_deck.session_kind(htmlit_sid, db=db) == "htmlit"
        assert htmlit_deck.session_kind(slides_sid, db=db) == "slides"
    finally:
        db.close()


def test_htmlit_design_system_id(env, monkeypatch):
    engine, factory, ds_id = env
    _look_alike(engine)
    assert htmlit_deck.htmlit_design_system_id() == ds_id
    _raise_on_new_session(monkeypatch)
    db = factory()
    try:
        assert htmlit_deck.htmlit_design_system_id(db) == ds_id
        _soft_delete(engine, ds_id)
        db.expire_all()
        assert htmlit_deck.htmlit_design_system_id(db) is None
    finally:
        db.close()


def test_load_deck_kind_reads_through_the_factory(env, monkeypatch):
    _, factory, ds_id = env
    htmlit_sid, _ = _session(factory, config={"design_system_id": ds_id}, deck_mode="agent")
    slides_sid, _ = _session(factory, config={"slide_style_id": 1})
    _raise_on_new_session(monkeypatch)
    assert htmlit_deck.load_deck_kind(factory, htmlit_sid) == "htmlit"
    assert htmlit_deck.load_deck_kind(factory, slides_sid) == "slides"


# ---------------------------------------------------------------------------
# The 503 handler
# ---------------------------------------------------------------------------
def test_the_app_maps_an_unavailable_kind_to_503():
    from fastapi.testclient import TestClient
    from src.api.main import app

    path = "/api/__test_kind_unavailable"

    @app.get(path)
    def _raise():
        raise htmlit_deck.HtmlitKindUnavailableError("db down")

    try:
        r = TestClient(app, raise_server_exceptions=False).get(path)
        assert r.status_code == 503
        assert r.json() == {"detail": htmlit_deck.KIND_UNAVAILABLE_DETAIL}
    finally:
        app.router.routes[:] = [rt for rt in app.router.routes if getattr(rt, "path", "") != path]


# ---------------------------------------------------------------------------
# strip_for_legacy
# ---------------------------------------------------------------------------
def test_strip_for_legacy_clears_the_row_and_seeds_the_default_style(env):
    _, _, ds_id = env
    incoming = {"design_system_id": ds_id, "tools": [1], "deck_prompt_id": 4}
    before = copy.deepcopy(incoming)
    stripped = htmlit_deck.strip_for_legacy(incoming, "legacy")
    assert stripped["design_system_id"] is None
    assert stripped["slide_style_id"] == DEFAULT_STYLE
    assert stripped["tools"] == [1] and stripped["deck_prompt_id"] == 4
    assert incoming == before  # the caller's dict is not edited


def test_strip_for_legacy_keeps_an_existing_slide_style(env):
    _, _, ds_id = env
    incoming = {"design_system_id": ds_id, "slide_style_id": 7}
    before = copy.deepcopy(incoming)
    stripped = htmlit_deck.strip_for_legacy(incoming, "legacy")
    assert stripped["design_system_id"] is None and stripped["slide_style_id"] == 7
    assert incoming == before


@pytest.mark.parametrize("mode", ["agent", None])
def test_strip_for_legacy_leaves_a_non_legacy_mode_alone(env, mode):
    _, _, ds_id = env
    incoming = {"design_system_id": ds_id}
    out = htmlit_deck.strip_for_legacy(incoming, mode)
    assert out == {"design_system_id": ds_id}
    assert incoming == {"design_system_id": ds_id}


def test_strip_for_legacy_leaves_other_design_systems_alone(env):
    engine, _, _ = env
    other = _look_alike(engine)
    for cfg in ({"design_system_id": 999999}, {"design_system_id": other},
                {"design_system_id": None, "slide_style_id": 3}, {"slide_style_id": 3}, {}):
        before = copy.deepcopy(cfg)
        assert htmlit_deck.strip_for_legacy(cfg, "legacy") == before
        assert cfg == before


@pytest.mark.parametrize("value", [None, [1, 2], "design_system_id"])
def test_strip_for_legacy_leaves_a_non_dict_alone(env, value):
    assert htmlit_deck.strip_for_legacy(value, "legacy") == value


def test_strip_for_legacy_uses_the_passed_db(env, monkeypatch):
    _, factory, ds_id = env
    _raise_on_new_session(monkeypatch)
    db = factory()
    try:
        _assert_stripped(htmlit_deck.strip_for_legacy({"design_system_id": ds_id}, "legacy", db))
        assert htmlit_deck.strip_for_legacy({"design_system_id": ds_id}, "agent", db) == {
            "design_system_id": ds_id}
    finally:
        db.close()


# ---------------------------------------------------------------------------
# Writer 1: the lock in add_user_message
# ---------------------------------------------------------------------------
def test_the_lock_strips_the_owner_config(env):
    from src.api.services.session_manager import SessionManager

    _, factory, ds_id = env
    sid, pk = _session(factory, config={"design_system_id": ds_id})
    SessionManager().add_user_message(sid, "first", message_type="user_query",
                                      requested_deck_mode="legacy")
    assert _deck_mode(factory, pk) == "legacy"
    _assert_stripped(_stored(factory, pk))


def test_an_agent_lock_keeps_the_row(env):
    from src.api.services.session_manager import SessionManager

    _, factory, ds_id = env
    sid, pk = _session(factory, config={"design_system_id": ds_id})
    SessionManager().add_user_message(sid, "first", message_type="user_query",
                                      requested_deck_mode="agent")
    assert _deck_mode(factory, pk) == "agent"
    assert _stored(factory, pk).get("design_system_id") == ds_id


def test_a_legacy_lock_leaves_a_slides_config_alone(env):
    from src.api.services.session_manager import SessionManager

    _, factory, _ = env
    sid, pk = _session(factory, config={"slide_style_id": OWN_STYLE})
    SessionManager().add_user_message(sid, "first", message_type="user_query",
                                      requested_deck_mode="legacy")
    assert _stored(factory, pk).get("slide_style_id") == OWN_STYLE


def test_a_contributor_legacy_lock_strips_owner_and_contributor(env):
    from src.api.services.session_manager import SessionManager

    _, factory, ds_id = env
    _, owner_pk = _session(factory, config={"design_system_id": ds_id})
    contrib_sid, contrib_pk = _session(factory, config={"design_system_id": ds_id},
                                       parent_pk=owner_pk)
    SessionManager().add_user_message(contrib_sid, "first", message_type="user_query",
                                      requested_deck_mode="legacy")
    assert _deck_mode(factory, owner_pk) == "legacy"
    _assert_stripped(_stored(factory, owner_pk))
    _assert_stripped(_stored(factory, contrib_pk))


# ---------------------------------------------------------------------------
# Writer 2: the chat sync in _maybe_create_session
# ---------------------------------------------------------------------------
def _chat_sync(sid, agent_config, deck_mode):
    from src.api.routes.chat import _maybe_create_session
    from src.api.schemas.requests import ChatRequest
    from src.api.services.session_manager import SessionManager

    request = ChatRequest(message="hello", session_id=sid, agent_config=agent_config,
                          deck_mode=deck_mode)
    assert _maybe_create_session(request, SessionManager()) is False  # an existing session


def test_the_chat_sync_strips_on_a_legacy_session(env):
    _, factory, ds_id = env
    sid, pk = _session(factory, config={"slide_style_id": OWN_STYLE}, deck_mode="legacy")
    _chat_sync(sid, {"design_system_id": ds_id}, "legacy")
    # slide_style_id 5, not 9: the sync ran (it replaced the stored config) and stripped it.
    _assert_stripped(_stored(factory, pk))


def test_the_chat_sync_reads_the_owner_mode_when_the_request_sends_none(env):
    _, factory, ds_id = env
    sid, pk = _session(factory, config={"slide_style_id": OWN_STYLE}, deck_mode="legacy")
    _chat_sync(sid, {"design_system_id": ds_id}, None)
    _assert_stripped(_stored(factory, pk))


def test_the_chat_sync_treats_an_unlocked_legacy_request_as_legacy(env):
    _, factory, ds_id = env
    sid, pk = _session(factory, config={"slide_style_id": OWN_STYLE})
    _chat_sync(sid, {"design_system_id": ds_id}, "legacy")
    _assert_stripped(_stored(factory, pk))


@pytest.mark.parametrize("owner_mode, request_mode", [("agent", "agent"), (None, None), (None, "agent")])
def test_the_chat_sync_keeps_the_row_off_legacy(env, owner_mode, request_mode):
    _, factory, ds_id = env
    sid, pk = _session(factory, config={"slide_style_id": OWN_STYLE}, deck_mode=owner_mode)
    _chat_sync(sid, {"design_system_id": ds_id}, request_mode)
    assert _stored(factory, pk).get("design_system_id") == ds_id


def test_two_legacy_messages_never_keep_the_row(env):
    """The spec's two-message test: the browser keeps resending the html-it row."""
    from src.api.services.session_manager import SessionManager

    _, factory, ds_id = env
    sid, pk = _session(factory, config={"slide_style_id": OWN_STYLE})
    for n in (1, 2):
        _chat_sync(sid, {"design_system_id": ds_id}, "legacy")
        SessionManager().add_user_message(sid, f"message {n}", message_type="user_query",
                                          requested_deck_mode="legacy")
        assert _deck_mode(factory, pk) == "legacy"
        _assert_stripped(_stored(factory, pk))


# ---------------------------------------------------------------------------
# Writer 3: _save_agent_config (PUT, PATCH /tools, the GET's heal)
# ---------------------------------------------------------------------------
def test_agent_config_put_strips_on_a_legacy_session(env, route_client):
    _, factory, ds_id = env
    sid, pk = _session(factory, config={"slide_style_id": OWN_STYLE}, deck_mode="legacy")
    r = route_client.put(f"/api/sessions/{sid}/agent-config", json={"design_system_id": ds_id})
    assert r.status_code == 200, r.text
    _assert_stripped(r.json())
    _assert_stripped(_stored(factory, pk))


def test_agent_config_put_keeps_the_row_on_an_agent_session(env, route_client):
    _, factory, ds_id = env
    sid, pk = _session(factory, config={"slide_style_id": OWN_STYLE}, deck_mode="agent")
    r = route_client.put(f"/api/sessions/{sid}/agent-config", json={"design_system_id": ds_id})
    assert r.status_code == 200, r.text
    assert r.json()["design_system_id"] == ds_id
    assert _stored(factory, pk).get("design_system_id") == ds_id


def test_agent_config_put_on_a_contributor_reads_the_owner_mode(env, route_client):
    _, factory, ds_id = env
    _, owner_pk = _session(factory, config={"slide_style_id": OWN_STYLE}, deck_mode="legacy")
    contrib_sid, contrib_pk = _session(factory, config={"slide_style_id": OWN_STYLE},
                                       parent_pk=owner_pk)
    r = route_client.put(f"/api/sessions/{contrib_sid}/agent-config",
                         json={"design_system_id": ds_id})
    assert r.status_code == 200, r.text
    _assert_stripped(r.json())
    _assert_stripped(_stored(factory, contrib_pk))


@pytest.mark.parametrize("mode, stripped", [("legacy", True), ("agent", False)])
def test_patch_tools_goes_through_the_same_writer(env, route_client, mode, stripped):
    _, factory, ds_id = env
    # Written straight to the row, as a config from before this change would be.
    sid, pk = _session(factory, config={"design_system_id": ds_id}, deck_mode=mode)
    r = route_client.patch(f"/api/sessions/{sid}/agent-config/tools",
                           json={"action": "add", "tool": {"type": "genie_one"}})
    assert r.status_code == 200, r.text
    stored = _stored(factory, pk)
    assert any(t.get("type") == "genie_one" for t in stored.get("tools", []))  # the write ran
    if stripped:
        _assert_stripped(r.json())
        _assert_stripped(stored)
    else:
        assert r.json()["design_system_id"] == ds_id
        assert stored.get("design_system_id") == ds_id


@pytest.mark.parametrize("mode, stripped", [("legacy", True), ("agent", False)])
def test_the_get_heal_goes_through_the_same_writer(env, route_client, mode, stripped):
    _, factory, ds_id = env
    # A dangling template pin makes the GET heal and persist through _save_agent_config.
    sid, pk = _session(factory, config={"design_system_id": ds_id, "template_id": 424242},
                       deck_mode=mode)
    r = route_client.get(f"/api/sessions/{sid}/agent-config")
    assert r.status_code == 200, r.text
    stored = _stored(factory, pk)
    assert stored.get("template_id") is None  # the heal was persisted
    if stripped:
        _assert_stripped(stored)
    else:
        assert stored.get("design_system_id") == ds_id


# ---------------------------------------------------------------------------
# Writer 4: load_profile_into_session
# ---------------------------------------------------------------------------
def test_load_profile_strips_on_a_legacy_session(env, route_client):
    _, factory, ds_id = env
    sid, pk = _session(factory, config={"slide_style_id": OWN_STYLE}, deck_mode="legacy")
    profile_id = route_client.make_profile(agent_config={"design_system_id": ds_id})
    r = route_client.post(f"/api/sessions/{sid}/load-profile/{profile_id}")
    assert r.status_code == 200, r.text
    _assert_stripped(r.json()["agent_config"])
    _assert_stripped(_stored(factory, pk))


def test_load_profile_keeps_the_row_on_an_agent_session(env, route_client):
    _, factory, ds_id = env
    sid, pk = _session(factory, config={"slide_style_id": OWN_STYLE}, deck_mode="agent")
    profile_id = route_client.make_profile(agent_config={"design_system_id": ds_id})
    r = route_client.post(f"/api/sessions/{sid}/load-profile/{profile_id}")
    assert r.status_code == 200, r.text
    assert r.json()["agent_config"]["design_system_id"] == ds_id
    assert _stored(factory, pk).get("design_system_id") == ds_id


def test_put_then_load_profile_on_a_legacy_session(env, route_client):
    """The brief's combined test: both route writers, one Legacy session."""
    _, factory, ds_id = env
    sid, pk = _session(factory, config={"slide_style_id": OWN_STYLE}, deck_mode="legacy")
    assert route_client.put(f"/api/sessions/{sid}/agent-config",
                            json={"design_system_id": ds_id}).status_code == 200
    _assert_stripped(_stored(factory, pk))
    # Reset the stored style so the second write must seed it again.
    db = factory()
    db.get(UserSession, pk).agent_config = {"slide_style_id": OWN_STYLE}
    db.commit()
    db.close()
    profile_id = route_client.make_profile(agent_config={"design_system_id": ds_id})
    assert route_client.post(f"/api/sessions/{sid}/load-profile/{profile_id}").status_code == 200
    _assert_stripped(_stored(factory, pk))
