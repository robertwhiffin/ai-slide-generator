"""On a Databricks install, html-it replaces the org default design system ONE time.

Morgan's decision (2026-12-15), PLAN-general-htmlit.md task T5. The fixture copies the
state seen on devloop and prod before this change (devloop-checks/RESULTS-0.7.1.dev3.md):
"Databricks Design System" is id 1 and the active org default, and the html-it row the
earlier seed made is id 6, active, not the default, with the seed already recorded.

The replacement is a one-time data migration (``data_migrations``), so an admin who later
picks another default keeps it. An install without the Databricks-install marker is never
touched.
"""
import logging
from datetime import datetime

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.pool import StaticPool

from src.core import database as db_mod
from src.core.database import Base
from src.database.models.design_system import DesignSystem
from src.database.models.slide_style_library import SlideStyleLibrary
from src.services import htmlit_deck
from src.services import workspace_settings as ws

OLD = "Databricks Design System"
HTMLIT = "html-it deck"
PAST = datetime(2026, 8, 17, 12, 0, 0)


def _ds(conn, ds_id, name, *, is_default=False, is_active=True, created_by="someone@databricks.com",
        manifest=None):
    conn.execute(DesignSystem.__table__.insert().values(
        id=ds_id, name=name, manifest_json=manifest or {"name": name}, published=True,
        is_default=is_default, is_active=is_active, version=1, created_by=created_by,
        updated_by=created_by, created_at=PAST, updated_at=PAST))


def _devloop_db(*, marked=True, htmlit_default=False):
    """The pre-change devloop state: id 1 is the default, the html-it row is id 6."""
    engine = create_engine(
        "sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(bind=engine)
    with engine.begin() as c:
        _ds(c, 1, OLD, is_default=not htmlit_default)
        for i in range(2, 6):
            _ds(c, i, f"Team look {i}")
        _ds(c, 6, HTMLIT, is_default=htmlit_default, created_by=htmlit_deck.CREATED_BY,
            manifest={"name": HTMLIT, htmlit_deck.DECK_KIND_KEY: htmlit_deck.DECK_KIND})
        c.execute(text("insert into data_migrations (name, applied_at) values (:n, :t)"),
                  {"n": htmlit_deck.SEED_MIGRATION, "t": PAST})
        if marked:
            ws.record_databricks_install(c)
    return engine


def _boot(engine):
    db_mod._run_migrations(engine)


def _rows(engine):
    with engine.connect() as c:
        return [dict(r) for r in c.execute(text(
            "select id, name, is_default, is_active, created_by, updated_at "
            "from design_system order by id"
        )).mappings()]


def _defaults(engine):
    return [(r["id"], r["name"]) for r in _rows(engine) if r["is_default"]]


def _recorded(engine):
    with engine.connect() as c:
        return c.execute(text("select 1 from data_migrations where name = :n"),
                         {"n": db_mod._HTMLIT_DEFAULT_ONCE}).first() is not None


def _set_default(engine, ds_id):
    """An admin picks a default through the settings API: one default at a time."""
    with engine.begin() as c:
        c.execute(text("update design_system set is_default = (id = :i)"), {"i": ds_id})


def test_the_migration_has_its_own_name():
    assert db_mod._HTMLIT_DEFAULT_ONCE == "htmlit_default_replace_once_v1"
    assert db_mod._HTMLIT_DEFAULT_ONCE not in (
        htmlit_deck.SEED_MIGRATION, db_mod._DATABRICKS_INSTALL_BACKFILL)


# --- case 1: a marked install with another default -----------------------------


def test_a_marked_install_makes_html_it_the_default_once():
    engine = _devloop_db()
    _boot(engine)
    assert _defaults(engine) == [(6, HTMLIT)]
    [old] = [r for r in _rows(engine) if r["id"] == 1]
    assert old["is_active"] and not old["is_default"]          # kept, so an admin can pick it again
    assert _recorded(engine)

    before = _rows(engine)
    _boot(engine)                                               # the second boot changes nothing
    assert _rows(engine) == before


def test_only_the_default_rows_are_written():
    engine = _devloop_db()
    _boot(engine)
    # A raw select on SQLite returns the stored text, not a datetime.
    touched = {r["id"] for r in _rows(engine) if not str(r["updated_at"]).startswith(str(PAST))}
    assert touched == {1, 6}


def test_the_deploy_flag_boot_also_replaces_the_default(monkeypatch):
    """The real entry point: init_db with the deploy's Databricks flag, no marker yet."""
    engine = _devloop_db(marked=False)
    monkeypatch.setattr(db_mod, "get_engine", lambda: engine)
    db_mod.init_db(databricks_install=True)
    assert _defaults(engine) == [(6, HTMLIT)]


# --- case 2: an admin re-pick survives ----------------------------------------


def test_an_admin_re_pick_after_the_replacement_survives_the_next_boot():
    engine = _devloop_db()
    _boot(engine)
    assert _defaults(engine) == [(6, HTMLIT)]
    _set_default(engine, 1)
    before = _rows(engine)
    _boot(engine)
    assert _rows(engine) == before
    assert _defaults(engine) == [(1, OLD)]


# --- case 3: an unmarked install is never touched ------------------------------


def test_an_unmarked_install_keeps_its_default():
    engine = _devloop_db(marked=False)
    before = _rows(engine)
    _boot(engine)
    assert _rows(engine) == before
    assert _defaults(engine) == [(1, OLD)]
    assert not _recorded(engine)


# --- case 4: html-it is already the default -----------------------------------


def test_an_html_it_default_is_a_no_op(caplog):
    engine = _devloop_db(htmlit_default=True)
    before = _rows(engine)
    with caplog.at_level(logging.INFO, logger=db_mod.logger.name):
        _boot(engine)
    assert _rows(engine) == before                              # not even updated_at moves
    assert _recorded(engine)
    assert not [m for m in caplog.messages if "replaced the org default" in m]


def test_a_fresh_marked_install_records_the_step_without_a_second_write():
    engine = create_engine(
        "sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(bind=engine)
    with engine.begin() as c:
        ws.record_databricks_install(c)
    _boot(engine)
    [(_, name)] = _defaults(engine)
    assert name == HTMLIT
    assert _recorded(engine)


# --- case 5: the marker comes from the Brand back-fill on the same boot ---------


def test_a_marker_from_the_brand_backfill_on_the_same_boot_replaces_the_default():
    engine = _devloop_db(marked=False)
    with engine.begin() as c:
        c.execute(SlideStyleLibrary.__table__.insert().values(
            name="Databricks Brand", style_content="x", is_active=True, is_system=True,
            is_default=False, created_by="system", updated_by="system"))
    _boot(engine)
    with engine.connect() as c:
        assert ws.databricks_install(c) is True
    assert _defaults(engine) == [(6, HTMLIT)]
    assert _recorded(engine)


# --- the admin's own choices about the html-it row ------------------------------


def test_a_soft_deleted_html_it_row_is_not_brought_back():
    engine = _devloop_db()
    with engine.begin() as c:
        c.execute(text("update design_system set is_active = :f where id = 6"), {"f": False})
    before = _rows(engine)
    _boot(engine)
    assert _rows(engine) == before
    assert _defaults(engine) == [(1, OLD)]
    assert _recorded(engine)


def test_no_html_it_row_yet_waits_for_the_next_boot(monkeypatch):
    """A seed that failed this boot leaves no row; the step must try again next boot."""
    engine = _devloop_db()
    with engine.begin() as c:
        c.execute(text("delete from design_system where id = 6"))
        c.execute(text("delete from data_migrations where name = :n"),
                  {"n": htmlit_deck.SEED_MIGRATION})
    monkeypatch.setattr(htmlit_deck, "SEED_NAMES", ())          # the seed fails, logged
    _boot(engine)
    assert _defaults(engine) == [(1, OLD)]
    assert not _recorded(engine)
    monkeypatch.undo()
    _boot(engine)
    [(_, name)] = _defaults(engine)
    assert name == HTMLIT
    assert _recorded(engine)


# --- a failure rolls back only this step, and is logged --------------------------


def test_a_failure_rolls_back_only_this_step_and_logs_it(monkeypatch, caplog):
    engine = _devloop_db()
    with engine.begin() as c:
        c.execute(text("drop table deck_reviews"))              # a later step recreates it

    real_record = db_mod._record_data_migration

    def record(conn, _qual, name):
        if name == db_mod._HTMLIT_DEFAULT_ONCE:
            raise RuntimeError("disk full")
        return real_record(conn, _qual, name)

    monkeypatch.setattr(db_mod, "_record_data_migration", record)
    with caplog.at_level(logging.ERROR, logger=db_mod.logger.name):
        _boot(engine)                                           # must not raise
    assert _defaults(engine) == [(1, OLD)]                      # the default switch is rolled back
    assert not _recorded(engine)
    assert inspect(engine).has_table("deck_reviews")            # the boot carried on
    assert [m for m in caplog.messages if "html-it default replacement failed" in m]

    monkeypatch.undo()
    _boot(engine)                                               # the next boot tries again
    assert _defaults(engine) == [(6, HTMLIT)]
    assert _recorded(engine)
