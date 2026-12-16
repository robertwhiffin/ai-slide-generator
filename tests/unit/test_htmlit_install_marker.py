"""The Databricks-install marker: written by a Databricks deploy, back-filled once, and
the only thing that makes the built-in html-it design system the org default.

Spec: tellr_conversation/egm_htmlit_general/SLIDE-STYLE-DESIGN.md, section 2 (S1 to S3)
and phase 1.1 to 1.3. No marker means a customer install: html-it is listed but is not
the default, and an admin default is never replaced.
"""
import importlib.util
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.pool import StaticPool

from src.core import database as db_mod
from src.core.database import Base
from src.database.models.design_system import DesignSystem
from src.database.models.slide_style_library import SlideStyleLibrary
from src.services import htmlit_deck
from src.services import workspace_settings as ws

_RUN = Path(__file__).resolve().parents[2] / "packages/databricks-tellr-app/databricks_tellr_app/run.py"


def _engine():
    engine = create_engine(
        "sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(bind=engine)
    return engine


def _boot(monkeypatch, engine, **kwargs):
    """Run the real init_db against this engine, as a deploy boot does."""
    monkeypatch.setattr(db_mod, "get_engine", lambda: engine)
    db_mod.init_db(**kwargs)


def _marker(engine):
    with engine.connect() as c:
        return ws.databricks_install(c)


def _rows(engine):
    with engine.connect() as c:
        return [dict(r) for r in c.execute(text(
            "select name, is_default, is_active, created_by from design_system order by id"
        )).mappings()]


def _htmlit(engine):
    return [r for r in _rows(engine) if r["created_by"] == htmlit_deck.CREATED_BY]


def _defaults(engine):
    return [r["name"] for r in _rows(engine) if r["is_default"]]


def _add_ds(engine, **values):
    row = {"name": "Brand", "manifest_json": {"name": values.get("name", "Brand")},
           "published": True, "is_default": False, "is_active": True, "version": 1,
           "created_by": "admin@x"}
    row.update(values)
    with engine.begin() as c:
        c.execute(DesignSystem.__table__.insert().values(**row))


def _add_style(engine, name):
    with engine.begin() as c:
        c.execute(SlideStyleLibrary.__table__.insert().values(
            name=name, style_content="x", is_active=True, is_system=True,
            is_default=False, created_by="system", updated_by="system"))


def _load_run_module():
    spec = importlib.util.spec_from_file_location("tellr_app_run", _RUN)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# --- the marker, written by a Databricks boot --------------------------------


def test_a_databricks_boot_records_the_marker(monkeypatch):
    engine = _engine()
    _boot(monkeypatch, engine, databricks_install=True)
    assert _marker(engine) is True


def test_a_customer_boot_records_no_marker(monkeypatch):
    engine = _engine()
    _boot(monkeypatch, engine)
    assert _marker(engine) is False
    with engine.connect() as c:
        assert c.execute(text("select 1 from workspace_settings where key = :k"),
                         {"k": ws.DATABRICKS_INSTALL_KEY}).first() is None


# --- the seed: the default follows the marker --------------------------------


def test_a_databricks_boot_makes_html_it_the_default(monkeypatch):
    engine = _engine()
    _boot(monkeypatch, engine, databricks_install=True)
    [row] = _htmlit(engine)
    assert row["is_default"] and row["is_active"]
    assert _defaults(engine) == [row["name"]]


def test_a_customer_boot_lists_html_it_but_not_as_the_default(monkeypatch):
    engine = _engine()
    _boot(monkeypatch, engine)
    [row] = _htmlit(engine)
    assert row["is_active"] and not row["is_default"]
    assert _defaults(engine) == []


def test_a_customer_boot_never_replaces_an_admin_default(monkeypatch):
    engine = _engine()
    _add_ds(engine, name="Brand", is_default=True)
    _boot(monkeypatch, engine)
    assert _defaults(engine) == ["Brand"]


def test_a_databricks_boot_replaces_an_existing_active_default_once(monkeypatch):
    engine = _engine()
    _add_ds(engine, name="Brand", is_default=True)
    _boot(monkeypatch, engine, databricks_install=True)
    assert _defaults(engine) == [_htmlit(engine)[0]["name"]]


def test_a_databricks_boot_takes_the_default_from_a_soft_deleted_one(monkeypatch):
    engine = _engine()
    _add_ds(engine, name="Old", is_default=True, is_active=False)
    _boot(monkeypatch, engine, databricks_install=True)
    assert _defaults(engine) == [_htmlit(engine)[0]["name"]]


# --- the back-fill: an existing internal install gets the marker once ---------


def test_the_backfill_sets_the_marker_from_the_databricks_brand_style(monkeypatch):
    engine = _engine()
    _add_style(engine, "Databricks Brand")
    db_mod._run_migrations(engine)
    assert _marker(engine) is True


def test_the_backfill_sets_nothing_without_the_databricks_brand_style(monkeypatch):
    engine = _engine()
    _add_style(engine, "System Default")
    db_mod._run_migrations(engine)
    assert _marker(engine) is False


def test_the_backfill_runs_once(monkeypatch):
    engine = _engine()
    _add_style(engine, "Databricks Brand")
    db_mod._run_migrations(engine)
    assert _marker(engine) is True
    # An admin's later removal of the marker is not undone by the next boot.
    with engine.begin() as c:
        c.execute(text("delete from workspace_settings where key = :k"),
                  {"k": ws.DATABRICKS_INSTALL_KEY})
    db_mod._run_migrations(engine)
    assert _marker(engine) is False


def _backfill_recorded(engine):
    with engine.connect() as c:
        return c.execute(text("select 1 from data_migrations where name = :n"),
                         {"n": db_mod._DATABRICKS_INSTALL_BACKFILL}).first() is not None


def test_a_brand_style_boot_without_the_flag_makes_html_it_the_default(monkeypatch):
    """The devloop chain: a database that already has the Databricks Brand style, booted
    with no deploy flag. The back-fill sets the marker, then the seed makes html-it the
    default. Covers run.py's init_database with seed_databricks_defaults=False."""
    engine = _engine()
    _add_style(engine, "Databricks Brand")
    _boot(monkeypatch, engine)
    assert _marker(engine) is True
    [row] = _htmlit(engine)
    assert row["is_default"] and row["is_active"]
    assert _defaults(engine) == [row["name"]]


def _admin_style(engine, name):
    """A style an admin created through the settings API: created_by is the admin."""
    with engine.begin() as c:
        c.execute(SlideStyleLibrary.__table__.insert().values(
            name=name, style_content="x", is_active=True, is_system=False,
            is_default=False, created_by="admin@customer", updated_by="admin@customer"))


def test_an_admin_made_databricks_brand_style_does_not_mark_a_customer_install(monkeypatch):
    """C1: only the seeded row (created_by 'system') is Databricks content. A customer
    admin's own style with the same name must not set the marker or make html-it the
    default."""
    engine = _engine()
    _admin_style(engine, "Databricks Brand")
    _boot(monkeypatch, engine)
    assert _marker(engine) is False
    assert _defaults(engine) == []
    [row] = _htmlit(engine)
    assert row["is_active"] and not row["is_default"]


def test_an_admin_made_databricks_brand_style_keeps_the_customer_default(monkeypatch):
    engine = _engine()
    _admin_style(engine, "Databricks Brand")
    _add_ds(engine, name="Customer Default", is_default=True)
    _boot(monkeypatch, engine)
    assert _marker(engine) is False
    assert _defaults(engine) == ["Customer Default"]


def test_the_backfill_rechecks_each_boot_until_the_style_row_exists(monkeypatch):
    """A boot with no Databricks Brand row must not record the back-fill, so the next
    boot checks again and sets the marker once the row appears."""
    engine = _engine()
    _boot(monkeypatch, engine)
    assert _marker(engine) is False
    assert not _backfill_recorded(engine)

    _add_style(engine, "Databricks Brand")
    _boot(monkeypatch, engine)
    assert _marker(engine) is True
    assert _backfill_recorded(engine)


# --- the entrypoint passes the deploy flag to init_db -------------------------


@pytest.mark.parametrize("flag", [True, False])
def test_init_database_passes_the_flag_to_init_db(monkeypatch, flag):
    run = _load_run_module()
    seen = {}

    def fake_init_db(**kwargs):
        seen.update(kwargs)
        raise RuntimeError("stop after the call")

    monkeypatch.setattr("src.core.database.init_db", fake_init_db)
    with pytest.raises(SystemExit):
        run.init_database(seed_databricks_defaults=flag)
    assert seen == {"databricks_install": flag}


def test_both_marker_readers_read_a_missing_table_as_not_set():
    """Final review M-c: the ORM reader agrees with the Core reader when ``workspace_settings`` is missing."""
    from sqlalchemy.orm import Session

    engine = _engine()
    with engine.begin() as c:
        c.execute(text("drop table workspace_settings"))
    assert _marker(engine) is False
    with Session(engine) as db:
        assert ws.databricks_install_db(db) is False
