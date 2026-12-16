"""The built-in html-it design system: seeded once as the org default, and guarded.

Spec: docs/superpowers/specs/2026-12-04-htmlit-default-deck-design.md, "The html-it
design system" and "The off switch, and admin actions on the row". The built-in row
is identified by ``created_by = "system:htmlit"`` and nothing else.
"""
import json
from contextlib import contextmanager

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from src.core import database as db_mod
from src.core.database import Base, get_db
from src.database.models.design_system import DesignSystem
from src.services import htmlit_deck, workspace_settings

BASE = "/api/settings/design-systems"


def _bare_engine():
    engine = create_engine(
        "sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(bind=engine)
    return engine


def _engine(*, databricks=False):
    """A migrated database. The default is a customer install (no marker). Pass
    ``databricks=True`` for a Databricks deploy's boot, which writes the marker first so
    the seed makes html-it the default."""
    engine = _bare_engine()
    if databricks:
        with engine.begin() as c:
            workspace_settings.record_databricks_install(c)
    db_mod._run_migrations(engine)
    return engine


def _rows(engine):
    with engine.connect() as c:
        return [dict(r) for r in c.execute(text(
            "select id, name, is_default, created_by, is_active from design_system order by id"
        )).mappings()]


def _htmlit(engine):
    return [r for r in _rows(engine) if r["created_by"] == htmlit_deck.CREATED_BY]


def _defaults(engine):
    return [r["name"] for r in _rows(engine) if r["is_default"]]


def _manifest(engine, ds_id):
    with engine.connect() as c:
        raw = c.execute(
            text("select manifest_json from design_system where id = :i"), {"i": ds_id}
        ).scalar_one()
    return json.loads(raw) if isinstance(raw, str) else raw


def _migration_recorded(engine):
    with engine.connect() as c:
        return c.execute(
            text("select 1 from data_migrations where name = :n"),
            {"n": htmlit_deck.SEED_MIGRATION},
        ).first() is not None


def _add_ds(engine, **values):
    row = {"name": "Brand", "manifest_json": {"name": values.get("name", "Brand")},
           "published": True, "is_default": False, "is_active": True, "version": 1,
           "created_by": "admin@x"}
    row.update(values)
    with engine.begin() as c:
        c.execute(DesignSystem.__table__.insert().values(**row))


def _forget_seed(engine):
    with engine.begin() as c:
        c.execute(DesignSystem.__table__.delete().where(
            DesignSystem.created_by == htmlit_deck.CREATED_BY))
        c.execute(text("delete from data_migrations where name = :n"),
                  {"n": htmlit_deck.SEED_MIGRATION})


def _seed_directly(engine):
    """Call the seed the way _run_migrations does, without create_all first."""
    with engine.begin() as c:
        db_mod._seed_htmlit_design_system(c, inspect(c), None, lambda t: f'"{t}"', True)


# --- the seed ---------------------------------------------------------------


def test_the_seed_names_and_migration_key_are_the_planned_values():
    assert htmlit_deck.SEED_MIGRATION == "seed_htmlit_design_system_v1"
    assert htmlit_deck.SEED_NAMES == (
        "html-it deck", "html-it deck (built in)", "html-it deck (built in 2)")


def test_seed_runs_once_and_sets_the_default(monkeypatch):
    engine = _engine(databricks=True)
    [row] = _htmlit(engine)
    assert row["is_default"] and row["is_active"] and row["name"] == "html-it deck"
    assert sum(bool(r["is_default"]) for r in _rows(engine)) == 1
    assert _migration_recorded(engine)

    # The org-default resolver (unchanged logic) now answers the seeded row.
    from src.core import settings_db
    factory = sessionmaker(bind=engine)

    @contextmanager
    def _session():
        s = factory()
        try:
            yield s
        finally:
            s.close()

    monkeypatch.setattr(settings_db, "get_db_session", _session)
    assert settings_db.get_default_design_system_id() == row["id"]

    db_mod._run_migrations(engine)
    assert _htmlit(engine) == [row]


def test_a_databricks_install_replaces_an_admin_default_once():
    # Morgan's decision (2026-12-15): on a marked install html-it replaces the org default
    # one time (_replace_default_with_htmlit_once). Cases: test_htmlit_default_once.py.
    engine = _bare_engine()
    with engine.begin() as c:
        workspace_settings.record_databricks_install(c)
    _add_ds(engine, name="Old default", is_default=True)
    db_mod._run_migrations(engine)
    [seeded] = _htmlit(engine)
    assert seeded["is_active"] and seeded["is_default"]
    assert _defaults(engine) == [seeded["name"]]
    [old] = [r for r in _rows(engine) if r["name"] == "Old default"]
    assert old["is_active"]

    # "Once": an admin who picks the old default again keeps it on the next boot.
    with engine.begin() as c:
        c.execute(text("update design_system set is_default = (name = :n)"), {"n": "Old default"})
    before = _rows(engine)
    db_mod._run_migrations(engine)
    assert _rows(engine) == before
    assert _defaults(engine) == ["Old default"]


def test_the_row_is_published_minimal_and_marks_the_kind():
    engine = _engine()
    with engine.connect() as c:
        published, description = c.execute(
            text("select published, description from design_system where created_by = :c"),
            {"c": htmlit_deck.CREATED_BY},
        ).one()
    assert published
    assert isinstance(description, str) and description.strip() and "\n" not in description
    [row] = _htmlit(engine)
    assert _manifest(engine, row["id"]) == {"name": "html-it deck", "x-tellr-deck-kind": "htmlit"}


@pytest.mark.parametrize("action", ["set_other_default", "clear_default", "soft_delete"])
def test_the_seed_never_undoes_an_admin_choice(action):
    engine = _engine()
    assert len(_htmlit(engine)) == 1          # precondition: the seed ran
    with engine.begin() as c:
        c.execute(text("update design_system set is_default = :f"), {"f": False})
        if action == "soft_delete":
            c.execute(text("update design_system set is_active = :f where created_by = :c"),
                      {"f": False, "c": htmlit_deck.CREATED_BY})
    if action == "set_other_default":
        _add_ds(engine, name="Brand", is_default=True)
    before = _rows(engine)
    db_mod._run_migrations(engine)
    assert _rows(engine) == before
    assert _defaults(engine) == (["Brand"] if action == "set_other_default" else [])


def test_a_soft_deleted_row_blocks_the_seed_even_without_the_migration_record():
    engine = _engine()
    with engine.begin() as c:
        c.execute(text("update design_system set is_active = :f, is_default = :f where created_by = :c"),
                  {"f": False, "c": htmlit_deck.CREATED_BY})
        c.execute(text("delete from data_migrations where name = :n"),
                  {"n": htmlit_deck.SEED_MIGRATION})
    before = _rows(engine)
    db_mod._run_migrations(engine)
    assert _rows(engine) == before
    assert [r["is_active"] for r in _htmlit(engine)] == [False]
    assert _defaults(engine) == []


def test_a_name_clash_takes_a_suffixed_name():
    engine = _engine(databricks=True)
    _forget_seed(engine)
    _add_ds(engine, name="html-it deck", created_by="someone")
    db_mod._run_migrations(engine)
    [row] = _htmlit(engine)
    assert row["name"] == "html-it deck (built in)" and row["is_default"]
    assert _defaults(engine) == ["html-it deck (built in)"]
    assert _manifest(engine, row["id"]) == {
        "name": "html-it deck (built in)", "x-tellr-deck-kind": "htmlit"}


def test_two_clashes_take_the_third_name():
    engine = _engine(databricks=True)
    _forget_seed(engine)
    _add_ds(engine, name="html-it deck", created_by="someone")
    _add_ds(engine, name="html-it deck (built in)", created_by="someone")
    db_mod._run_migrations(engine)
    [row] = _htmlit(engine)
    assert row["name"] == "html-it deck (built in 2)" and row["is_default"]


def test_a_tombstoned_name_does_not_clash():
    engine = _engine(databricks=True)
    _forget_seed(engine)
    _add_ds(engine, name="html-it deck", created_by="someone", is_active=False)
    db_mod._run_migrations(engine)
    [row] = _htmlit(engine)
    assert row["name"] == "html-it deck" and row["is_default"]


def test_a_failed_seed_never_aborts_startup(monkeypatch):
    engine = _engine()
    _forget_seed(engine)
    monkeypatch.setattr(htmlit_deck, "SEED_NAMES", ())        # nothing to try: logged, not raised
    db_mod._run_migrations(engine)
    assert _htmlit(engine) == []
    assert not _migration_recorded(engine)                     # so the next boot tries again
    monkeypatch.undo()
    db_mod._run_migrations(engine)                             # the next boot tries again
    assert len(_htmlit(engine)) == 1
    assert _migration_recorded(engine)


def test_every_name_taken_never_aborts_startup():
    engine = _engine()
    _forget_seed(engine)
    for name in htmlit_deck.SEED_NAMES:
        _add_ds(engine, name=name, created_by="someone", is_default=(name == "html-it deck"))
    before = _rows(engine)
    db_mod._run_migrations(engine)                             # must not raise
    assert _rows(engine) == before                             # nothing seeded, default kept
    assert not _migration_recorded(engine)


def _drop_deck_reviews(engine):
    """A later step in the same migration transaction recreates this table, so
    its return proves the boot carried on and committed after the seed failed."""
    with engine.begin() as c:
        c.execute(text("drop table deck_reviews"))
    assert not inspect(engine).has_table("deck_reviews")


def test_an_unexpected_error_rolls_back_only_the_seed(monkeypatch):
    engine = _engine()
    _forget_seed(engine)
    _drop_deck_reviews(engine)

    class Boom:
        def __iter__(self):
            raise RuntimeError("disk full")

    monkeypatch.setattr(htmlit_deck, "SEED_NAMES", Boom())
    db_mod._run_migrations(engine)                             # must not raise
    assert _htmlit(engine) == []
    assert not _migration_recorded(engine)
    assert inspect(engine).has_table("deck_reviews")


def test_a_failure_after_the_insert_rolls_back_the_row_and_the_default_switch(monkeypatch):
    engine = _engine()
    _forget_seed(engine)
    _add_ds(engine, name="Old default", is_default=True)
    _drop_deck_reviews(engine)

    real_record = db_mod._record_data_migration

    def record(conn, _qual, name):
        if name == htmlit_deck.SEED_MIGRATION:
            raise RuntimeError("disk full")
        return real_record(conn, _qual, name)

    monkeypatch.setattr(db_mod, "_record_data_migration", record)
    db_mod._run_migrations(engine)                             # must not raise
    assert _htmlit(engine) == []                               # the insert is rolled back
    assert _defaults(engine) == ["Old default"]                # and so is the default switch
    assert not _migration_recorded(engine)
    assert inspect(engine).has_table("deck_reviews")


def test_with_data_migrations_a_hard_delete_never_reseeds():
    """The record, not the row, keeps the seed from running again: after an
    admin's hard delete the next boot seeds nothing and leaves the default alone."""
    engine = _engine()
    assert _migration_recorded(engine)
    with engine.begin() as c:
        c.execute(DesignSystem.__table__.delete().where(
            DesignSystem.created_by == htmlit_deck.CREATED_BY))
    _add_ds(engine, name="Brand", is_default=True)
    before = _rows(engine)
    db_mod._run_migrations(engine)
    assert _rows(engine) == before
    assert _htmlit(engine) == []
    assert _defaults(engine) == ["Brand"]


def test_without_data_migrations_a_hard_delete_reseeds():
    engine = _engine()
    with engine.begin() as c:
        c.execute(text("drop table data_migrations"))
    [first] = _htmlit(engine)

    # With the row present, the row check alone keeps it to one row.
    _seed_directly(engine)
    assert _htmlit(engine) == [first]
    assert not inspect(engine).has_table("data_migrations")

    # A HARD delete means the next boot seeds it again, but the admin's active
    # default ("Brand") keeps the org default, so the re-seeded row is not the default.
    with engine.begin() as c:
        c.execute(DesignSystem.__table__.delete().where(
            DesignSystem.created_by == htmlit_deck.CREATED_BY))
    _add_ds(engine, name="Brand", is_default=True)
    _seed_directly(engine)
    [row] = _htmlit(engine)
    assert row["is_active"] and not row["is_default"]
    assert _defaults(engine) == ["Brand"]
    assert not inspect(engine).has_table("data_migrations")


def test_without_data_migrations_a_soft_delete_does_not_reseed():
    engine = _engine()
    with engine.begin() as c:
        c.execute(text("drop table data_migrations"))
        c.execute(text("update design_system set is_active = :f, is_default = :f where created_by = :c"),
                  {"f": False, "c": htmlit_deck.CREATED_BY})
    before = _rows(engine)
    assert len(_htmlit(engine)) == 1
    _seed_directly(engine)
    assert _rows(engine) == before


# --- the routes -------------------------------------------------------------


@pytest.fixture
def client_and_engine(monkeypatch):
    from src.api.main import app
    from src.api.routes import _authz

    engine = _engine(databricks=True)
    # An ordinary row whose manifest merely claims the kind: identity is
    # created_by alone, so this one must report deck_kind None.
    _add_ds(engine, name="Impostor", created_by="someone@x",
            manifest_json={"name": "Impostor", "x-tellr-deck-kind": "htmlit"})
    session = sessionmaker(autocommit=False, autoflush=False, bind=engine)()

    def override_get_db():
        yield session

    app.dependency_overrides[get_db] = override_get_db
    monkeypatch.setattr(_authz, "_is_production", lambda: True)
    monkeypatch.setattr(_authz, "get_current_user", lambda: "admin@test.com")
    monkeypatch.setattr(_authz, "_admin_acl_probe", lambda user: True)
    _authz.reset_admin_cache()
    with TestClient(app, raise_server_exceptions=False) as c:
        yield c, engine, session
    app.dependency_overrides.clear()
    _authz.reset_admin_cache()
    session.close()


def test_the_seeded_row_survives_the_list_endpoint_and_the_compiler(client_and_engine):
    from src.services.design_system_compiler import ensure_compiled_style_content_current

    client, engine, session = client_and_engine
    [seeded] = _htmlit(engine)
    r = client.get(BASE)
    assert r.status_code == 200
    items = r.json()["design_systems"]
    assert len(items) == 2
    [item] = [i for i in items if i["deck_kind"] == "htmlit"]
    assert item["id"] == seeded["id"] and item["is_default"]
    [other] = [i for i in items if i["id"] != item["id"]]
    assert other["name"] == "Impostor" and other["deck_kind"] is None

    detail = client.get(f"{BASE}/{item['id']}")
    assert detail.status_code == 200 and detail.json()["deck_kind"] == "htmlit"
    impostor = client.get(f"{BASE}/{other['id']}")
    assert impostor.status_code == 200 and impostor.json()["deck_kind"] is None

    ds = session.get(DesignSystem, item["id"])
    compiled = ensure_compiled_style_content_current(ds)
    assert isinstance(compiled, str) and compiled


def test_put_on_the_built_in_row_accepts_only_name_and_description(client_and_engine):
    client, engine, _ = client_and_engine
    ds_id = _htmlit(engine)[0]["id"]
    url = f"{BASE}/{ds_id}"

    r = client.put(url, json={"name": "Decks"})
    assert r.status_code == 200 and r.json()["name"] == "Decks"
    assert r.json()["deck_kind"] == "htmlit"                   # a rename keeps the identity
    r = client.put(url, json={"description": "Our decks"})
    assert r.status_code == 200 and r.json()["description"] == "Our decks"
    [row] = _htmlit(engine)
    assert row["name"] == "Decks"
    manifest = _manifest(engine, ds_id)
    assert manifest[htmlit_deck.DECK_KIND_KEY] == htmlit_deck.DECK_KIND

    r = client.put(url, json={"manifest_json": {"name": "x"}})
    assert r.status_code == 409 and r.json()["detail"] == "The html-it design system is built in"
    r = client.put(url, json={"tokens": []})
    assert r.status_code == 409 and r.json()["detail"] == "The html-it design system is built in"
    r = client.put(url, json={"tokens": [{"group": "color", "name": "primary", "value": "#000"}]})
    assert r.status_code == 409
    # A rename bundled with a manifest change is refused whole.
    r = client.put(url, json={"name": "Sneaky", "manifest_json": {"name": "Sneaky"}})
    assert r.status_code == 409

    # The refusals changed nothing.
    assert _manifest(engine, ds_id) == manifest
    assert _htmlit(engine) == [row]
    detail = client.get(url).json()
    assert detail["tokens"] == [] and detail["name"] == "Decks"


def test_put_on_an_ordinary_row_still_replaces_its_manifest(client_and_engine):
    client, engine, _ = client_and_engine
    [impostor] = [r for r in _rows(engine) if r["name"] == "Impostor"]
    r = client.put(f"{BASE}/{impostor['id']}", json={"manifest_json": {"name": "Impostor 2"}})
    assert r.status_code == 200
    assert _manifest(engine, impostor["id"]) == {"name": "Impostor 2"}
