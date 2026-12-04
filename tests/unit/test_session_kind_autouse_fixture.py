"""Ruling R1: ``tests/conftest.py`` answers "slides" for every kind lookup, unless asked.

This module's name does NOT contain ``htmlit`` on purpose: an unmarked test here
gets the stand-in, and a ``@pytest.mark.htmlit_kind`` test gets the real lookup.
"""
from __future__ import annotations

import pytest
from sqlalchemy import text

from src.database.models import UserSession
from src.services import htmlit_deck
from tests.unit.conftest import (
    _make_factory,
    _make_fake_db,
    _make_in_memory_engine,
    _new_session_id,
)


@pytest.fixture
def htmlit_session(monkeypatch):
    """An Agent session that selects the built-in html-it row: the real lookup says "htmlit"."""
    engine = _make_in_memory_engine()
    factory = _make_factory(engine)
    fake = _make_fake_db(factory)
    for target in ("src.core.database.get_db_session",
                   "src.api.services.session_manager.get_db_session"):
        monkeypatch.setattr(target, fake)
    with engine.connect() as c:
        ds_id = c.execute(text("select id from design_system where created_by = :c"),
                          {"c": "system:htmlit"}).scalar_one()
    sid = _new_session_id()
    db = factory()
    db.add(UserSession(session_id=sid, created_by="u@x", deck_mode="agent",
                       agent_config={"design_system_id": ds_id}))
    db.commit()
    db.close()
    return sid, factory


def test_an_unmarked_test_gets_slides(htmlit_session):
    sid, factory = htmlit_session
    assert htmlit_deck.session_kind(sid) == "slides"
    db = factory()
    try:
        assert htmlit_deck.session_kind(sid, db=db) == "slides"
    finally:
        db.close()
    # It is the stand-in from tests/conftest.py, not the real function.
    assert htmlit_deck.session_kind.__code__.co_filename.endswith("tests/conftest.py")


@pytest.mark.htmlit_kind
def test_a_marked_test_gets_the_real_lookup(htmlit_session):
    sid, _ = htmlit_session
    assert htmlit_deck.session_kind.__code__.co_filename.endswith("htmlit_deck.py")
    assert htmlit_deck.session_kind(sid) == "htmlit"
