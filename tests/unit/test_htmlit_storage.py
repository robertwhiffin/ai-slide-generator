"""Task 7: the html-it story save, its generation snapshot, and the Stop rollback.

What is pinned here:

* ``htmlit_deck.save_story(session_id, story, *, graph_release_id) -> int`` writes the
  story row (version + 1), the owner's ``session_slide_decks`` row (title and topic
  count, no slides) and one ``save_deck``/``deck`` mutation event, in ONE fenced
  transaction. A contributor's save lands on the owner's deck and is attributed to
  the contributor (Review Focus 3).
* ``GenerationSnapshot.htmlit_deck_json`` holds the owner's story at Enter
  (``{"story_json", "version"}``) or NULL, and ``_restore_deck`` puts it back first,
  so a Stop undoes the story on a first build and on an edit.
* ``_migrate_generation_snapshot_htmlit`` adds the column to an old table, and
  ``_run_migrations`` calls it.

The tests run on the rollback suite's real, file-backed database (its ``env``
fixture). Several seed or write the story with :func:`write_story_row` (a plain
``htmlit_deck._write`` on the owner: no fence, no deck row, no event), so the snapshot and restore pins fail on the
snapshot and restore code alone, not only on a missing ``save_story``.
"""

from __future__ import annotations

import json
import pathlib

import pytest
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.types import Text

from src.core import database as database_module
from src.core.database import Base, _run_migrations
from src.services import htmlit_deck
from src.services.generation_fence import TurnFencedError
from src.services.generation_rollback import RollbackResult
from tests.unit.test_generation_rollback import (  # noqa: F401  (env and the autouse reset are fixtures)
    _no_request_id_in_context,
    env,
    first_generation_turn,
    in_turn,
    press_enter,
    roll_back,
    seed_earlier_turn,
)

FIX = pathlib.Path(__file__).parent / "fixtures" / "htmlit_stories"
POV = json.loads((FIX / "pov_example.json").read_text())  # 9 topics
DEMO = json.loads((FIX / "demo_example.json").read_text())  # 10 topics


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def write_story_row(session_id: str, story: dict) -> int:
    """The story row alone, on the deck owner: ``htmlit_deck._write`` with no fence,
    no deck row and no mutation event. Test setup only; the one story writer in
    ``src`` is ``save_story``."""
    from src.core.database import get_db_session  # read at call time: the fixtures patch it

    with get_db_session() as db:
        owner = htmlit_deck._owner(db, session_id)
        assert owner is not None, f"no session {session_id!r}"
        return htmlit_deck._write(db, owner.id, story)


def _pin(env, sid):
    return env.session_row(sid)["graph_release_id"]


def _events(env, owner_sid):
    pk = env.pk(owner_sid)
    return [e for e in env.tables()["shared_deck_mutation_event"] if e["root_session_id"] == pk]


def _story_rows(env):
    return env.tables()["session_htmlit_decks"]


def _story_row(env, owner_sid):
    pk = env.pk(owner_sid)
    rows = [r for r in _story_rows(env) if r["session_id"] == pk]
    assert len(rows) <= 1
    return rows[0] if rows else None


def _without(row, *keys):
    return {k: v for k, v in row.items() if k not in keys}


def _first_turn(env, sid, story=POV):
    rid = press_enter(env, sid)
    with in_turn(rid):
        version = htmlit_deck.save_story(sid, story, graph_release_id=_pin(env, sid))
    return rid, version


# ---------------------------------------------------------------------------
# The save transaction
# ---------------------------------------------------------------------------


def test_save_story_writes_story_deck_row_and_mutation_together(env):
    sid = env.new_session(created_by="owner@x", title="t")
    rid, version = _first_turn(env, sid)
    assert version == 1
    assert htmlit_deck.load(sid)["story"] == POV
    deck = env.deck_row(sid)
    assert deck["title"] == POV["title"]
    assert deck["slide_count"] == htmlit_deck.topic_count(POV) == 9
    assert env.slide_htmls(sid) == []
    assert env.tables()["session_slides"] == [], "an html-it save wrote session_slides"
    [event] = _events(env, sid)
    assert {k: event[k] for k in (
        "operation", "object_type", "object_id", "actor_session_id", "root_deck_id",
        "graph_release_id",
    )} == {
        "operation": "save_deck",
        "object_type": "deck",
        "object_id": None,
        "actor_session_id": env.pk(sid),
        "root_deck_id": deck["id"],
        "graph_release_id": env.release_id,
    }


def test_a_second_save_updates_the_one_deck_row_and_bumps_the_version(env):
    sid = env.new_session(created_by="owner@x", title="t")
    assert htmlit_deck.save_story(sid, POV, graph_release_id=_pin(env, sid)) == 1
    first_deck = env.deck_row(sid)
    assert htmlit_deck.save_story(sid, DEMO, graph_release_id=_pin(env, sid)) == 2
    decks = [d for d in env.tables()["session_slide_decks"] if d["session_id"] == env.pk(sid)]
    assert len(decks) == 1, "the second save added a second deck row"
    assert decks[0]["id"] == first_deck["id"]
    assert (decks[0]["title"], decks[0]["slide_count"]) == (DEMO["title"], 10)
    assert len(_story_rows(env)) == 1
    assert htmlit_deck.load(sid)["story"] == DEMO and htmlit_deck.load(sid)["version"] == 2
    assert [e["operation"] for e in _events(env, sid)] == ["save_deck", "save_deck"]
    assert env.tables()["session_slides"] == []


def test_a_refused_attribution_writes_neither_story_nor_deck_row(env):
    """One transaction: when the evidence is refused (an actor pin that does not
    match the persisted one), the story and the deck row roll back with it."""
    sid = env.new_session(created_by="owner@x", title="t")
    assert _pin(env, sid) is None
    before = env.tables()
    with pytest.raises(ValueError, match="pin"):
        htmlit_deck.save_story(sid, POV, graph_release_id=env.release_id)
    assert env.tables() == before
    assert htmlit_deck.load(sid) is None and env.deck_row(sid) is None

    # The same on a deck that already has a story and a deck row.
    htmlit_deck.save_story(sid, POV, graph_release_id=None)
    before = env.tables()
    with pytest.raises(ValueError, match="pin"):
        htmlit_deck.save_story(sid, dict(POV, title="MK-MUST-NOT-LAND"), graph_release_id=env.release_id)
    assert env.tables() == before
    assert htmlit_deck.load(sid)["version"] == 1
    assert env.deck_row(sid)["title"] == POV["title"]


def test_a_stopped_turn_cannot_save(env):
    sid = env.new_session(created_by="owner@x", title="t")
    rid = press_enter(env, sid)
    assert roll_back(rid, "cancelled", None, True) == RollbackResult.ROLLED_BACK
    before = env.tables()
    with in_turn(rid):
        with pytest.raises(TurnFencedError):
            htmlit_deck.save_story(sid, POV, graph_release_id=_pin(env, sid))
    assert env.tables() == before, "a fenced save wrote something"
    assert htmlit_deck.load(sid) is None and env.deck_row(sid) is None
    assert _events(env, sid) == []


def test_contributor_save_lands_on_the_owner_and_is_attributed(env):
    """Review Focus 3. Outside a turn, as the rollback suite's foreign_edit does
    (no request id, no fence)."""
    owner = env.new_session(created_by="owner@x", title="t")
    htmlit_deck.save_story(owner, POV, graph_release_id=_pin(env, owner))
    contrib = env.contributor(owner)
    version = htmlit_deck.save_story(
        contrib, dict(POV, title="Theirs"), graph_release_id=_pin(env, contrib)
    )
    assert version == 2
    # The kind, the story read and the save all resolve to the owner.
    assert htmlit_deck.session_kind(contrib) == "htmlit"
    assert htmlit_deck.load(owner)["version"] == 2
    assert htmlit_deck.load(contrib)["story"]["title"] == "Theirs"
    # Stored once, on the owner; the contributor has no story row and no deck row.
    assert [r["session_id"] for r in _story_rows(env)] == [env.pk(owner)]
    assert env.deck_row(contrib) is None
    owner_deck = env.deck_row(owner)
    assert owner_deck["title"] == "Theirs"
    last = _events(env, owner)[-1]
    assert (last["actor_session_id"], last["root_session_id"], last["root_deck_id"]) == (
        env.pk(contrib), env.pk(owner), owner_deck["id"],
    )
    assert (last["operation"], last["object_type"]) == ("save_deck", "deck")
    assert env.tables()["session_slides"] == []


# ---------------------------------------------------------------------------
# The snapshot
# ---------------------------------------------------------------------------


def test_snapshot_holds_the_owners_story_at_enter(env):
    sid = env.new_session(created_by="owner@x", title="t")
    write_story_row(sid, POV)
    write_story_row(sid, dict(POV, title="MK-SECOND"))  # version 2
    stored = _story_row(env, sid)
    rid = press_enter(env, sid)
    [snap] = env.snapshot_rows(rid)
    assert snap["htmlit_deck_json"] is not None, "the snapshot did not record the story"
    assert json.loads(snap["htmlit_deck_json"]) == {
        "story_json": stored["story_json"],
        "version": 2,
    }


def test_snapshot_of_a_contributors_turn_holds_the_owners_story(env):
    owner = env.new_session(created_by="owner@x", title="t")
    write_story_row(owner, POV)
    contrib = env.contributor(owner)
    rid = press_enter(env, contrib)
    [snap] = env.snapshot_rows(rid)
    assert json.loads(snap["htmlit_deck_json"]) == {
        "story_json": _story_row(env, owner)["story_json"],
        "version": 1,
    }


def test_snapshot_is_null_with_no_story(env):
    empty = env.new_session(created_by="owner@x", title="t")
    slides = env.new_session(created_by="owner@x", title="s")
    seed_earlier_turn(env, slides)  # a Tellr slides deck
    for sid in (empty, slides):
        rid = press_enter(env, sid)
        [snap] = env.snapshot_rows(rid)
        assert snap["htmlit_deck_json"] is None


# ---------------------------------------------------------------------------
# Stop: the restore
# ---------------------------------------------------------------------------


def test_stop_after_save_on_a_first_build_removes_story_and_deck_row(env):
    sid = env.new_session(created_by="owner@x", title="t")
    rid, _ = _first_turn(env, sid)
    assert htmlit_deck.load(sid) is not None and env.deck_row(sid) is not None
    assert roll_back(rid, "cancelled", None, True) == RollbackResult.ROLLED_BACK
    assert htmlit_deck.load(sid) is None
    assert env.deck_row(sid) is None
    assert _story_rows(env) == []


def test_stop_removes_a_story_the_turn_wrote_with_no_deck_row(env):
    """The story restore runs before ``_restore_deck``'s no-deck early return: a
    first build whose turn wrote only the story row still loses it."""
    sid = env.new_session(created_by="owner@x", title="t")
    rid = press_enter(env, sid)
    with in_turn(rid):
        write_story_row(sid, POV)
    assert roll_back(rid, "cancelled", None, True) == RollbackResult.ROLLED_BACK
    assert htmlit_deck.load(sid) is None
    assert _story_rows(env) == []


def test_stop_after_save_on_an_edit_returns_the_previous_story(env):
    sid = env.new_session(created_by="owner@x", title="t")
    htmlit_deck.save_story(sid, POV, graph_release_id=_pin(env, sid))  # an earlier, finished build
    rid = press_enter(env, sid)
    with in_turn(rid):
        htmlit_deck.save_story(sid, dict(DEMO, title="Revised"), graph_release_id=_pin(env, sid))
    assert htmlit_deck.load(sid)["version"] == 2
    assert roll_back(rid, "cancelled", None, True) == RollbackResult.ROLLED_BACK
    back = htmlit_deck.load(sid)
    assert back["story"] == POV and back["version"] == 1
    deck = env.deck_row(sid)
    assert (deck["title"], deck["slide_count"]) == (POV["title"], 9)


def test_stop_puts_back_the_exact_story_row(env):
    """Story JSON and version byte for byte, on the same row (only ``updated_at`` may move)."""
    sid = env.new_session(created_by="owner@x", title="t")
    write_story_row(sid, POV)
    write_story_row(sid, dict(POV, title="MK-AT-ENTER"))  # version 2 at Enter
    at_enter = _story_row(env, sid)
    rid = press_enter(env, sid)
    with in_turn(rid):
        write_story_row(sid, dict(DEMO, title="MK-TURN-1"))
        write_story_row(sid, dict(DEMO, title="MK-TURN-2"))
    assert _story_row(env, sid)["version"] == 4
    assert roll_back(rid, "cancelled", None, True) == RollbackResult.ROLLED_BACK
    after = _story_row(env, sid)
    assert _without(after, "updated_at") == _without(at_enter, "updated_at")
    assert json.loads(after["story_json"])["title"] == "MK-AT-ENTER"


def test_stop_of_a_contributors_turn_restores_the_owners_story(env):
    owner = env.new_session(created_by="owner@x", title="t")
    htmlit_deck.save_story(owner, POV, graph_release_id=_pin(env, owner))
    at_enter = _story_row(env, owner)
    contrib = env.contributor(owner)
    rid = press_enter(env, contrib)
    with in_turn(rid):
        htmlit_deck.save_story(contrib, dict(POV, title="Theirs"), graph_release_id=_pin(env, contrib))
    # The turn's own save is the actor's, so it is not a foreign change.
    assert roll_back(rid, "cancelled", None, True) == RollbackResult.ROLLED_BACK
    assert _without(_story_row(env, owner), "updated_at") == _without(at_enter, "updated_at")
    assert env.deck_row(owner)["title"] == POV["title"]
    assert env.deck_row(contrib) is None


def test_a_foreign_contributor_save_refuses_the_stop(env):
    owner = env.new_session(created_by="owner@x", title="t")
    rid, _ = _first_turn(env, owner)
    contrib = env.contributor(owner)
    htmlit_deck.save_story(contrib, dict(POV, title="Theirs"), graph_release_id=_pin(env, contrib))
    assert roll_back(rid, "cancelled", None, True) == RollbackResult.REFUSED_FOREIGN_CHANGE
    kept = htmlit_deck.load(owner)
    assert kept["story"]["title"] == "Theirs" and kept["version"] == 2


def test_a_slides_first_generation_rollback_leaves_no_story_row(env):
    """A slides deck's Stop is unchanged by the story restore: a NULL story snapshot
    and no story row stay that way (the rollback suite proves the rest exactly)."""
    sid = env.new_session(created_by="owner@x", title="t")
    rid = press_enter(env, sid)
    assert env.snapshot_rows(rid)[0]["htmlit_deck_json"] is None
    first_generation_turn(env, sid, rid)
    assert roll_back(rid, "cancelled", None, True) == RollbackResult.ROLLED_BACK
    assert _story_rows(env) == [] and env.deck_row(sid) is None


# ---------------------------------------------------------------------------
# The migration
# ---------------------------------------------------------------------------

_OLD_SNAPSHOTS_DDL = """
CREATE TABLE generation_snapshots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    request_id VARCHAR(64) NOT NULL UNIQUE,
    actor_session_pk INTEGER NOT NULL,
    owner_session_pk INTEGER NOT NULL,
    deck_present BOOLEAN NOT NULL,
    deck_columns_json TEXT,
    slide_rows_json TEXT NOT NULL,
    session_fields_json TEXT NOT NULL,
    checkpoint_id VARCHAR(255),
    mutation_watermark INTEGER,
    state VARCHAR(20) NOT NULL,
    created_at DATETIME NOT NULL
)
"""

_OLD_ROW = (
    "INSERT INTO generation_snapshots (request_id, actor_session_pk, owner_session_pk,"
    " deck_present, slide_rows_json, session_fields_json, state, created_at)"
    " VALUES ('req-old', 1, 1, 0, '[]', '{}', 'sealed', '2026-01-01 00:00:00')"
)


def _qual(name):
    return f'"{name}"'


def _migrate(engine):
    with engine.begin() as conn:
        database_module._migrate_generation_snapshot_htmlit(conn, inspect(conn), None, _qual, True)


def _snapshot_columns(engine):
    """Column name -> nullable (the reflected type objects do not compare equal)."""
    return {c["name"]: c["nullable"] for c in inspect(engine).get_columns("generation_snapshots")}


def test_the_model_declares_a_nullable_text_column():
    from src.database.models.generation_snapshot import GenerationSnapshot

    column = GenerationSnapshot.__table__.c["htmlit_deck_json"]
    assert isinstance(column.type, Text) and column.nullable


def test_migration_adds_the_column_to_an_old_table_and_is_idempotent(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path}/old.db")
    with engine.begin() as conn:
        conn.execute(text(_OLD_SNAPSHOTS_DDL))
        conn.execute(text(_OLD_ROW))
    assert "htmlit_deck_json" not in _snapshot_columns(engine)

    _migrate(engine)
    cols = _snapshot_columns(engine)
    assert cols.get("htmlit_deck_json") is True, "the column is missing or NOT NULL"
    _migrate(engine)  # a second boot: no error, nothing added
    assert _snapshot_columns(engine) == cols
    with engine.connect() as conn:
        assert conn.execute(
            text("SELECT request_id, htmlit_deck_json FROM generation_snapshots")
        ).all() == [("req-old", None)]
    engine.dispose()


def test_migration_returns_quietly_without_the_table(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path}/none.db")
    _migrate(engine)
    assert "generation_snapshots" not in inspect(engine).get_table_names()
    engine.dispose()


def test_run_migrations_adds_the_column_to_an_old_install(tmp_path):
    """The wiring: a database provisioned before html-it decks gets the column at boot."""
    import src.database.models  # noqa: F401  (registers every model)

    engine = create_engine(f"sqlite:///{tmp_path}/boot.db")
    with engine.begin() as conn:
        conn.execute(text(_OLD_SNAPSHOTS_DDL))
    Base.metadata.create_all(bind=engine)  # skips the existing old table
    assert "htmlit_deck_json" not in _snapshot_columns(engine)
    _run_migrations(engine)
    assert "htmlit_deck_json" in _snapshot_columns(engine)
    engine.dispose()
