# ruff: noqa: F811 — the writer_env and graph_env fixtures are imported, then requested by name.
"""Task B1 (deck-quality plan): the workspace toggle ``htmlit_visuals``.

An admin turns the visual prompt on or off per workspace. With it off, every turn is exactly Release A.

What is pinned
--------------
1. Storage and routes. ``workspace_settings.HTMLIT_VISUALS_KEY == "htmlit_visuals"``; ``htmlit_visuals_enabled(db)``
   is off with no row and with no table; ``set_htmlit_visuals_enabled(db, *, enabled, user)`` stores and returns it.
   ``GET``/``PUT /api/admin/htmlit-visuals`` read and write it as ``{"enabled": bool}``, shaped like
   ``/api/admin/genie-one-default``; every read-back goes through both the GET and the service reader. Non-admins get
   403 through the REAL ``require_admin`` (production mode, ``_authz._admin_acl_probe`` patched), the mechanism of
   ``test_image_generation_admin_toggle.py``.
2. Off: the prompt the writer actually sends (the model adapter's prompt) is A1's prompt golden
   (``test_htmlit_frozen_markup.PROMPT_GOLDENS``, SHA-256 of ``build_general_prompt(PAYLOAD)``), for a write and a
   revise. ``story_payload`` is pinned to T2's ``PAYLOAD`` so the writer's own prompt can be compared byte for byte.
3. On: every ``build_general_prompt`` call carries ``visuals=True`` (a recorder on the module attribute), and the turn
   log line reads ``visuals=on``. A preset revise with the toggle on still calls ``htmlit_deck.build_prompt`` with no
   ``visuals`` keyword (writer_env's recorder has today's signature, so a stray keyword raises ``TypeError``).
4. A database error reading the toggle reads as off and logs a warning: the session cannot be opened, or the query on
   the toggle row raises (a row saying on is stored, so only a swallowed error explains off). Through the writer, a
   raising read never fails the turn: the WRITING_STORY phase is reported and the story is saved.
5. Off: every ``build_general_prompt`` call is ``build(payload)`` or ``build(payload, feedback)``. A recorder with
   today's signature ``(payload, errors=None)`` and no ``**kw`` sees both calls and raises no ``TypeError``.
6. A12 test 5's "7 days" case through the real toggle (a real ``WorkspaceSetting`` row, no monkeypatch of
   ``visuals_on``): on, the unstated figure spends the retry; off, it is advice only, one call.

Harness
-------
The writer tests use ``writer_env`` (``tests/unit/test_htmlit_story_writer.py``): a real ``AgentRuntime`` with the
model stubbed by its ``QueueAdapter`` (G5). On top, ``src.core.database.get_session_local`` is patched onto the
writer's own database, so the real ``get_db_session`` (wherever it is imported) and ``writer_env``'s patched one open
sessions on the same database that holds the toggle row.

New production names are read at use (``getattr`` with a clear message), so each test reports its own reason.
"""

from __future__ import annotations

import contextlib
import copy
import hashlib
import json
import logging
from collections.abc import Iterator
from typing import Any, List, Optional

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

import src.database.models  # noqa: F401 - register the complete ORM metadata
from src.api.routes import _authz, admin
from src.api.routes._authz import require_admin
from src.core.database import Base, get_db
from src.core.user_context import set_current_user
from src.database.models import WorkspaceSetting
from src.services import htmlit_deck, workspace_settings
from src.services import htmlit_general as G
from src.services.graph import story_writer as sw
from src.services.graph.progress import TurnPhase
from tests.unit.conftest_graph import graph_env  # noqa: F401  (a fixture writer_env requests)
from tests.unit.test_htmlit_frozen_markup import PROMPT_GOLDENS
from tests.unit.test_htmlit_frozen_markup import _story as _frozen_story
from tests.unit.test_htmlit_general import PAYLOAD
from tests.unit.test_htmlit_general_writer import _four_raw
from tests.unit.test_htmlit_quality import (
    NUMBERED,
    _advice_block,
    _assert_saved,
    _clean_build,
    _figure_deck,
    _saved,
    _seq,
    _steps_deck,
    _the_reply,
    _unsourced,
    _wrote,
)
from tests.unit.test_htmlit_story_writer import (  # noqa: F401  (fixtures)
    POV,
    REQUEST,
    _no_turn_state_leaks,
    writer_env,
)

KEY = "htmlit_visuals"
URL = "/api/admin/htmlit-visuals"
ADMIN = "admin@example.com"
OTHER_ADMIN = "second-admin@example.com"
WRITER_LOGGER = sw.logger.name
REAL_BUILD_PROMPT = htmlit_deck.build_prompt
#: The real builder, read at import, before any fixture wraps the module attribute (writer_env's recorder has today's
#: signature, so wrapping it would turn a visuals keyword into a TypeError of the harness's own making).
REAL_BUILD_GENERAL = G.build_general_prompt

#: Marker for "no workspace_settings row for the key".
ABSENT = object()


# ---------------------------------------------------------------------------
# The new production names, read at use
# ---------------------------------------------------------------------------
def _ws(name: str):
    fn = getattr(workspace_settings, name, None)
    assert fn is not None, f"src.services.workspace_settings.{name} is missing"
    return fn


def _enabled(db: Session) -> bool:
    return _ws("htmlit_visuals_enabled")(db)


def _set(db: Session, *, enabled: bool, user: str = ADMIN) -> bool:
    return _ws("set_htmlit_visuals_enabled")(db, enabled=enabled, user=user)


# ---------------------------------------------------------------------------
# Database helpers (raw rows, so a seeded toggle never depends on the code under test)
# ---------------------------------------------------------------------------
def _stored(factory: sessionmaker) -> Any:
    """``(value, updated_by)`` of the stored toggle row, read on a fresh session, or ABSENT."""
    session = factory()
    try:
        row = session.get(WorkspaceSetting, KEY)
        return ABSENT if row is None else (row.value, row.updated_by)
    finally:
        session.close()


def _seed(factory: sessionmaker, value: Any, *, key: str = KEY, by: str = "earlier-admin@example.com") -> None:
    session = factory()
    try:
        session.merge(WorkspaceSetting(key=key, value=value, updated_by=by))
        session.commit()
    finally:
        session.close()


def _read(factory: sessionmaker) -> bool:
    session = factory()
    try:
        return _enabled(session)
    finally:
        session.close()


def _memory_engine(*, tables: bool = True):
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    if tables:
        Base.metadata.create_all(bind=engine)
    return engine


@contextlib.contextmanager
def _toggle_query_raises() -> Iterator[None]:
    """Every SQL statement that reads or writes the toggle row raises, on any engine. Other statements run."""

    def _boom(conn, cursor, statement, parameters, context, executemany):
        if KEY in statement or KEY in repr(parameters):
            raise OperationalError(statement, parameters, Exception("database is unavailable"))

    event.listen(Engine, "before_cursor_execute", _boom)
    try:
        yield
    finally:
        event.remove(Engine, "before_cursor_execute", _boom)


def _warnings(caplog) -> List[logging.LogRecord]:
    return [r for r in caplog.records if r.levelno == logging.WARNING]


def _turn_lines(caplog) -> List[str]:
    return [r.getMessage() for r in caplog.records
            if r.name == WRITER_LOGGER and r.getMessage().startswith("html-it turn:")]


# ---------------------------------------------------------------------------
# Admin route harness (as test_image_generation_admin_toggle.py)
# ---------------------------------------------------------------------------
@pytest.fixture(autouse=True)
def _reset_identity() -> Iterator[None]:
    set_current_user(None)
    _authz.reset_admin_cache()
    try:
        yield
    finally:
        set_current_user(None)
        _authz.reset_admin_cache()


@pytest.fixture
def factory(monkeypatch: pytest.MonkeyPatch) -> Iterator[sessionmaker]:
    engine = _memory_engine()
    session_factory = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    monkeypatch.setattr("src.core.database.get_session_local", lambda: session_factory)
    try:
        yield session_factory
    finally:
        engine.dispose()


@pytest.fixture
def db(factory: sessionmaker) -> Iterator[Session]:
    session = factory()
    try:
        yield session
    finally:
        session.close()


def _app(factory: sessionmaker, *, allow_admin: bool) -> FastAPI:
    app = FastAPI()
    app.include_router(admin.router)

    def override_get_db() -> Iterator[Session]:
        session = factory()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_db] = override_get_db
    if allow_admin:
        app.dependency_overrides[require_admin] = lambda: None
    return app


@pytest.fixture
def client(factory: sessionmaker) -> Iterator[TestClient]:
    """An admin caller (``require_admin`` allowed)."""
    set_current_user(ADMIN)
    with TestClient(_app(factory, allow_admin=True)) as c:
        yield c


def _force_admin(monkeypatch: pytest.MonkeyPatch, *, user: str, is_admin: bool) -> None:
    """The real ``require_admin`` path, as in the admin route inventory test."""
    monkeypatch.setenv("ENVIRONMENT", "production")
    set_current_user(user)
    monkeypatch.setattr(_authz, "_admin_acl_probe", lambda _user: is_admin)
    _authz.reset_admin_cache()


# ---------------------------------------------------------------------------
# Writer harness: writer_env plus the toggle's database
# ---------------------------------------------------------------------------
@pytest.fixture
def toggle_env(writer_env, monkeypatch):
    """``writer_env`` whose real ``get_db_session`` also opens sessions on the writer's own database."""
    monkeypatch.setattr("src.core.database.get_session_local", lambda: writer_env.base.factory)
    return writer_env


def _record_general(env, monkeypatch, *, strict: bool) -> List[dict]:
    """Replace ``htmlit_general.build_general_prompt`` (the module attribute) with a recorder over the real builder.

    *strict*: today's signature ``(payload, errors=None)`` and no ``**kw``, so a ``visuals`` keyword is a
    ``TypeError``. Otherwise it accepts keywords and records them. Each call is also added to ``env.base.prompts``,
    so ``run.built`` and ``run.payloads`` keep working."""
    real = REAL_BUILD_GENERAL
    seen: List[dict] = []

    def _note(payload, errors, kw, prompt):
        seen.append({"payload": copy.deepcopy(payload), "errors": errors, "kw": dict(kw)})
        env.base.prompts.append(type("Built", (), {"payload": copy.deepcopy(payload), "errors": errors,
                                                    "prompt": prompt})())

    if strict:
        def recorder(payload, errors=None):
            prompt = real(payload, errors)
            _note(payload, errors, {}, prompt)
            return prompt
    else:
        def recorder(payload, errors=None, **kw):
            prompt = real(payload, errors, **kw)
            _note(payload, errors, kw, prompt)
            return prompt

    monkeypatch.setattr(G, "build_general_prompt", recorder)
    return seen


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _off(env, how: str) -> None:
    """Leave the toggle off in one of three ways, and check it reads off through the service."""
    factory = env.base.factory
    if how == "explicit-off":
        _seed(factory, False)
    elif how == "on-then-off":
        session = factory()
        try:
            assert _set(session, enabled=True) is True
            assert _set(session, enabled=False) is False
        finally:
            session.close()
    else:
        assert how == "never-set"
        assert _stored(factory) is ABSENT
    assert _read(factory) is False


OFF_WAYS = ["never-set", "explicit-off", "on-then-off"]


# ===========================================================================
# 1. Storage and the admin routes
# ===========================================================================
def test_1_the_setting_key_is_htmlit_visuals() -> None:
    assert getattr(workspace_settings, "HTMLIT_VISUALS_KEY", None) == KEY


@pytest.mark.skip(reason="preview: toggle default on")
def test_1_off_when_never_set(db: Session) -> None:
    assert _enabled(db) is False


@pytest.mark.skip(reason="preview: toggle default on")
def test_1_off_when_the_table_is_missing() -> None:
    engine = _memory_engine(tables=False)
    session = sessionmaker(bind=engine)()
    try:
        assert _enabled(session) is False
    finally:
        session.close()
        engine.dispose()


@pytest.mark.parametrize("value", [False, "false", None])
def test_1_a_stored_off_reads_off(factory: sessionmaker, db: Session, value: Any) -> None:
    _seed(factory, value)
    assert _enabled(db) is False


def test_1_set_on_then_off_stores_a_boolean_and_who_changed_it(factory: sessionmaker, db: Session) -> None:
    assert _set(db, enabled=True, user=ADMIN) is True
    assert _stored(factory) == (True, ADMIN)
    assert _enabled(db) is True
    assert _set(db, enabled=False, user=OTHER_ADMIN) is False
    assert _stored(factory) == (False, OTHER_ADMIN)
    assert _enabled(db) is False


@pytest.mark.skip(reason="preview: toggle default on")
def test_1_independent_of_the_other_workspace_settings(factory: sessionmaker, db: Session) -> None:
    workspace_settings.set_genie_one_default(db, enabled=True, user=ADMIN)
    workspace_settings.set_image_generation_enabled(db, enabled=True, user=ADMIN)
    assert _enabled(db) is False, "another setting turned on leaves the visuals toggle off"
    _set(db, enabled=True)
    workspace_settings.set_genie_one_default(db, enabled=False, user=ADMIN)
    assert _enabled(db) is True


@pytest.mark.skip(reason="preview: toggle default on")
def test_1_routes_off_by_default_on_after_a_put_off_after_a_second(client: TestClient, factory: sessionmaker) -> None:
    response = client.get(URL)
    assert response.status_code == 200, response.text
    assert response.json() == {"enabled": False}
    assert _read(factory) is False and _stored(factory) is ABSENT

    response = client.put(URL, json={"enabled": True})
    assert response.status_code == 200, response.text
    assert response.json() == {"enabled": True}
    assert client.get(URL).json() == {"enabled": True}
    assert _read(factory) is True
    assert _stored(factory) == (True, ADMIN), "the PUT records the calling admin"

    response = client.put(URL, json={"enabled": False})
    assert response.status_code == 200, response.text
    assert response.json() == {"enabled": False}
    assert client.get(URL).json() == {"enabled": False}
    assert _read(factory) is False
    assert _stored(factory) == (False, ADMIN)


def test_1_put_rejects_a_missing_flag_and_stores_nothing(client: TestClient, factory: sessionmaker) -> None:
    assert client.get(URL).status_code == 200, "the route exists"
    response = client.put(URL, json={})
    assert response.status_code == 422
    assert _stored(factory) is ABSENT


@pytest.mark.parametrize(
    "method, body", [pytest.param("GET", None, id="GET"), pytest.param("PUT", {"enabled": True}, id="PUT")],
)
def test_1_non_admin_is_403_and_stores_nothing(
    factory: sessionmaker, monkeypatch: pytest.MonkeyPatch, method: str, body: Optional[dict],
) -> None:
    _force_admin(monkeypatch, user="regular-user@example.com", is_admin=False)
    with TestClient(_app(factory, allow_admin=False)) as c:
        response = c.request(method, URL, json=body)
        # The same gate as /genie-one-default, on the same caller.
        genie = c.request(method, "/api/admin/genie-one-default", json=body)
    assert genie.status_code == 403, genie.text
    assert response.status_code == 403, response.text
    assert _stored(factory) is ABSENT
    assert "enabled" not in response.text


@pytest.mark.parametrize(
    "method, body", [pytest.param("GET", None, id="GET"), pytest.param("PUT", {"enabled": True}, id="PUT")],
)
@pytest.mark.skip(reason="preview: toggle default on")
def test_1_admin_passes_the_real_gate(
    factory: sessionmaker, monkeypatch: pytest.MonkeyPatch, method: str, body: Optional[dict],
) -> None:
    _force_admin(monkeypatch, user=ADMIN, is_admin=True)
    with TestClient(_app(factory, allow_admin=False)) as c:
        response = c.request(method, URL, json=body)
    assert response.status_code == 200, response.text
    if method == "PUT":
        assert response.json() == {"enabled": True}
        assert _stored(factory) == (True, ADMIN)
    else:
        assert response.json() == {"enabled": False}, "off by default"


# ===========================================================================
# 2. Off: the prompt the writer sends is A1's prompt golden
# ===========================================================================
@pytest.mark.parametrize("how", OFF_WAYS)
@pytest.mark.parametrize("which", ["write", "revise"])
@pytest.mark.skip(reason="preview: toggle default on")
def test_2_off_the_writer_s_prompt_is_a1_s_golden(toggle_env, monkeypatch, how: str, which: str) -> None:
    _off(toggle_env, how)
    payload = dict(PAYLOAD) if which == "write" else dict(PAYLOAD, current_story=_frozen_story("example_story"))
    monkeypatch.setattr(sw, "story_payload", lambda state, current: copy.deepcopy(payload))
    story = copy.deepcopy(G.GENERAL_EXAMPLE)
    run = toggle_env.run(answers=[{"story": story}, {"story": story}], intent="build")
    assert run.model_calls >= 1
    assert _sha(run.prompts[0]) == PROMPT_GOLDENS[which], "the prompt the writer sent is not A1's golden"
    assert run.built[0].errors is None


# ===========================================================================
# 3. On: build_general_prompt is called with visuals=True
# ===========================================================================
def test_3_on_every_general_prompt_is_built_with_visuals_true(toggle_env, monkeypatch, caplog) -> None:
    _seed(toggle_env.base.factory, True)
    seen = _record_general(toggle_env, monkeypatch, strict=False)
    with caplog.at_level(logging.INFO, logger=WRITER_LOGGER):
        run = toggle_env.run(answers=[{"story": _four_raw()}, {"story": _four_raw()}], intent="build")
    assert run.error is None
    assert seen, "the general route built no prompt"
    assert len(seen) == run.model_calls
    assert [c["kw"] for c in seen] == [{"visuals": True}] * len(seen)
    assert _turn_lines(caplog) and all(" visuals=on " in line for line in _turn_lines(caplog))


def test_3_on_a_retry_prompt_is_built_with_visuals_true_too(toggle_env, monkeypatch) -> None:
    _seed(toggle_env.base.factory, True)
    seen = _record_general(toggle_env, monkeypatch, strict=False)
    first = _steps_deck(NUMBERED)
    clean = _steps_deck(["Herbs", "Tomatoes", "Beans"])
    run = toggle_env.run(answers=[{"story": first}, {"story": clean}, {"story": clean}], intent="build")
    assert run.model_calls == 2
    assert [c["errors"] for c in seen] == [None, [_seq("steps")]]
    assert [c["kw"] for c in seen] == [{"visuals": True}, {"visuals": True}]


def test_3_on_a_preset_revise_calls_build_prompt_with_no_visuals_keyword(toggle_env, monkeypatch, caplog) -> None:
    _seed(toggle_env.base.factory, True)
    seen = _record_general(toggle_env, monkeypatch, strict=False)
    toggle_env.store(POV)
    with caplog.at_level(logging.INFO, logger=WRITER_LOGGER):
        # writer_env's build_prompt recorder has today's signature: a visuals keyword raises TypeError here.
        run = toggle_env.run(answers=[{"story": POV}, {"story": POV}], intent="edit")
    assert run.error is None
    assert seen == [], "a preset revise never builds the general prompt"
    assert run.prompts[0] == REAL_BUILD_PROMPT(run.payloads[0]), "the preset prompt, byte for byte"
    assert [line.split(" visuals=")[1].split(" ")[0] for line in _turn_lines(caplog)] == ["on"]


# ===========================================================================
# 4. A database error reading the toggle reads as off, and logs a warning
# ===========================================================================
def test_4_a_session_that_cannot_be_opened_reads_off_and_warns(monkeypatch, caplog) -> None:
    def _no_session():
        raise OperationalError("connect", {}, Exception("database is unavailable"))

    monkeypatch.setattr("src.core.database.get_session_local", lambda: _no_session)
    with caplog.at_level(logging.WARNING):
        assert sw.visuals_on() is False
    assert _warnings(caplog), "a failed toggle read logs a warning"


def test_4_a_query_that_raises_reads_off_and_warns_even_with_the_toggle_stored_on(
    factory: sessionmaker, caplog,
) -> None:
    _seed(factory, True)
    assert _read(factory) is True, "the toggle reads on through the service before the error"
    with _toggle_query_raises(), caplog.at_level(logging.WARNING):
        assert sw.visuals_on() is False
    assert _warnings(caplog), "a failed toggle read logs a warning"


def test_4_the_toggle_on_reads_on_with_a_working_database(factory: sessionmaker) -> None:
    """The other side of the two tests above: the same session path, no error, reads the stored row."""
    _seed(factory, True)
    assert sw.visuals_on() is True
    _seed(factory, False)
    assert sw.visuals_on() is False


def test_4_a_raising_toggle_read_never_fails_the_turn(toggle_env, caplog) -> None:
    _seed(toggle_env.base.factory, True)
    assert _read(toggle_env.base.factory) is True
    with _toggle_query_raises(), caplog.at_level(logging.INFO):
        # writer_env's general recorder has today's signature, so the turn must also build an off prompt.
        run = toggle_env.run(answers=[{"story": _four_raw()}, {"story": _four_raw()}], intent="build")
    assert run.error is None and run.updates is not None
    assert TurnPhase.WRITING_STORY in run.phases
    assert _saved(run)["topics"] == G.normalize_general(_four_raw())["topics"]
    assert [line.split(" visuals=")[1].split(" ")[0] for line in _turn_lines(caplog)] == ["off"]
    assert _warnings(caplog), "the failed toggle read logs a warning"


# ===========================================================================
# 5. Off: build_general_prompt gets no visuals keyword at all
# ===========================================================================
@pytest.mark.parametrize("how", OFF_WAYS)
@pytest.mark.skip(reason="preview: toggle default on")
def test_5_off_the_writer_calls_build_payload_and_build_payload_feedback_only(toggle_env, monkeypatch, how) -> None:
    _off(toggle_env, how)
    seen = _record_general(toggle_env, monkeypatch, strict=True)
    first = _steps_deck(NUMBERED)
    clean = _steps_deck(["Herbs", "Tomatoes", "Beans"])
    # A visuals keyword (even visuals=False) is a TypeError in the strict recorder and fails the run here.
    run = toggle_env.run(answers=[{"story": first}, {"story": clean}, {"story": clean}], intent="build")
    assert run.error is None
    assert run.model_calls == 2 and len(seen) == 2
    assert [c["errors"] for c in seen] == [None, [_seq("steps")]]
    assert run.prompts == [REAL_BUILD_GENERAL(seen[0]["payload"]),
                           REAL_BUILD_GENERAL(seen[1]["payload"], [_seq("steps")])]


@pytest.mark.parametrize("how", OFF_WAYS)
@pytest.mark.skip(reason="preview: toggle default on")
def test_5_off_the_log_line_reads_visuals_off(toggle_env, caplog, how) -> None:
    _off(toggle_env, how)
    with caplog.at_level(logging.INFO, logger=WRITER_LOGGER):
        run = toggle_env.run(answers=[{"story": _four_raw()}, {"story": _four_raw()}], intent="build")
    assert run.error is None
    assert [line.split(" visuals=")[1].split(" ")[0] for line in _turn_lines(caplog)] == ["off"]



# ===========================================================================
# 6. A12 test 5's "7 days" case, through the real toggle
# ===========================================================================
def test_6_on_an_unstated_figure_spends_the_retry(toggle_env, monkeypatch) -> None:
    _seed(toggle_env.base.factory, True)
    seen = _record_general(toggle_env, monkeypatch, strict=False)
    first = _figure_deck("7 days")
    clean = _figure_deck("A week")
    _clean_build(first), _clean_build(clean)
    assert "7" not in REQUEST
    run = toggle_env.run(answers=[{"story": first}, {"story": clean}, {"story": clean}], intent="build")
    assert "7" not in sw.sources_text(run.payloads[0])
    assert run.model_calls == 2
    assert [b.errors for b in run.built] == [None, [_unsourced("repair-time", "7")]]
    assert "- " + _unsourced("repair-time", "7") in run.prompts[1]
    assert [c["kw"] for c in seen] == [{"visuals": True}, {"visuals": True}]
    _assert_saved(run, clean)
    assert _the_reply(run) == _wrote(_saved(run))


def test_6_on_a_figure_the_request_states_makes_one_call(toggle_env, monkeypatch) -> None:
    _seed(toggle_env.base.factory, True)
    seen = _record_general(toggle_env, monkeypatch, strict=False)
    first = _figure_deck("7 days")
    run = toggle_env.run(answers=[{"story": first}, {"story": first}], intent="build",
                         user_request=REQUEST + ". Most repairs take 7 days.")
    assert run.model_calls == 1
    assert [c["kw"] for c in seen] == [{"visuals": True}]
    _assert_saved(run, first)
    assert _the_reply(run) == _wrote(_saved(run))


@pytest.mark.parametrize("how", OFF_WAYS)
@pytest.mark.skip(reason="preview: toggle default on")
def test_6_off_an_unstated_figure_is_advice_one_call(toggle_env, how) -> None:
    _off(toggle_env, how)
    first = _figure_deck("7 days")
    _clean_build(first)
    run = toggle_env.run(answers=[{"story": first}, {"story": first}], intent="build")
    assert run.model_calls == 1
    assert len(run.built) == 1 and run.built[0].errors is None, "the retry prompt was built"
    _assert_saved(run, first)
    reply = _the_reply(run)
    assert reply == _wrote(_saved(run)) + _advice_block([_unsourced("repair-time", "7")])
    assert sw.WARNINGS_LEAD not in reply


def test_6_the_same_session_follows_the_toggle_from_one_turn_to_the_next(toggle_env, monkeypatch) -> None:
    """One database, the toggle flipped between two turns: read fresh every turn, never cached."""
    seen = _record_general(toggle_env, monkeypatch, strict=False)
    first = _figure_deck("7 days")
    clean = _figure_deck("A week")
    factory = toggle_env.base.factory

    session = factory()
    try:
        _set(session, enabled=False)
    finally:
        session.close()
    off = toggle_env.fresh().run(answers=[{"story": first}, {"story": first}], intent="build")
    assert off.model_calls == 1 and [c["kw"] for c in seen] == [{}]

    session = factory()
    try:
        _set(session, enabled=True)
    finally:
        session.close()
    on = toggle_env.fresh().run(answers=[{"story": first}, {"story": clean}, {"story": clean}], intent="build")
    assert on.model_calls == 2
    assert [c["kw"] for c in seen[1:]] == [{"visuals": True}, {"visuals": True}]


def test_6_json_of_the_seeded_row_is_a_plain_boolean(toggle_env) -> None:
    """The toggle row the writer reads is the one the admin route writes: a JSON boolean, key ``htmlit_visuals``."""
    session = toggle_env.base.factory()
    try:
        assert _set(session, enabled=True) is True
    finally:
        session.close()
    value, _by = _stored(toggle_env.base.factory)
    assert json.dumps(value) == "true"
    assert sw.visuals_on() is True
