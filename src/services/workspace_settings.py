"""Workspace-wide admin settings, stored in ``workspace_settings``."""

from __future__ import annotations

from typing import Final

from sqlalchemy.orm import Session

from sqlalchemy import delete, insert, inspect, select

from src.database.models.workspace_setting import WorkspaceSetting

#: Add the Genie One tool to every new deck. Off until an admin turns it on.
GENIE_ONE_DEFAULT_KEY: Final = "genie_one_default"

#: Written by a Databricks deploy (``init_database(seed_databricks_defaults=True)``). It
#: is the only thing that lets the built-in html-it design system become the org default.
#: Absent on customer installs, which therefore never get html-it as the default.
DATABRICKS_INSTALL_KEY: Final = "databricks_install"


def _settings_table(schema: str | None):
    table = WorkspaceSetting.__table__
    if schema and table.schema is None:
        table.schema = schema
    return table


def databricks_install(conn, schema: str | None = None) -> bool:
    """Is the Databricks-install marker set? Reads on a Core connection, so the migrations
    can ask before any ORM session exists. A missing table reads as not set."""
    if not inspect(conn).has_table(WorkspaceSetting.__tablename__, schema=schema):
        return False
    table = _settings_table(schema)
    value = conn.execute(
        select(table.c.value).where(table.c.key == DATABRICKS_INSTALL_KEY)
    ).scalar()
    return value is True


def record_databricks_install(conn, schema: str | None = None) -> None:
    """Set the Databricks-install marker, replacing any earlier row. Core connection,
    in the caller's transaction."""
    table = _settings_table(schema)
    conn.execute(delete(table).where(table.c.key == DATABRICKS_INSTALL_KEY))
    conn.execute(insert(table).values(
        key=DATABRICKS_INSTALL_KEY, value=True, updated_by="deploy"))


def databricks_install_db(db: Session) -> bool:
    """Is the Databricks-install marker set? The ORM reader, for code that already holds a session. A missing
    table reads as not set, as in :func:`databricks_install`."""
    table = WorkspaceSetting.__table__
    if not inspect(db.connection()).has_table(table.name, schema=table.schema):
        return False
    row = db.get(WorkspaceSetting, DATABRICKS_INSTALL_KEY)
    return row is not None and row.value is True


def genie_one_default(db: Session) -> bool:
    row = db.get(WorkspaceSetting, GENIE_ONE_DEFAULT_KEY)
    return row is not None and row.value is True


def set_genie_one_default(db: Session, *, enabled: bool, user: str) -> bool:
    row = db.get(WorkspaceSetting, GENIE_ONE_DEFAULT_KEY)
    if row is None:
        row = WorkspaceSetting(key=GENIE_ONE_DEFAULT_KEY)
        db.add(row)
    row.value = enabled
    row.updated_by = user
    db.commit()
    return genie_one_default(db)


#: Let users generate and edit images with AI. On by default; an admin can turn it off (and the
#: deployment can opt out with TELLR_IMAGE_GENERATION_ENABLED=0).
IMAGE_GENERATION_KEY: Final = "image_generation_enabled"
_OFF_VALUES: Final = (False, 0, "0", "false", "no", "off")


def image_generation_enabled(db: Session) -> bool:
    row = db.get(WorkspaceSetting, IMAGE_GENERATION_KEY)
    if row is None:
        return True
    value = row.value.strip().lower() if isinstance(row.value, str) else row.value
    return not any(value is off or (type(value) is type(off) and value == off) for off in _OFF_VALUES)


def set_image_generation_enabled(db: Session, *, enabled: bool, user: str) -> bool:
    row = db.get(WorkspaceSetting, IMAGE_GENERATION_KEY)
    if row is None:
        row = WorkspaceSetting(key=IMAGE_GENERATION_KEY)
        db.add(row)
    row.value = enabled
    row.updated_by = user
    db.commit()
    return image_generation_enabled(db)


#: Let the html-it writer add visuals (figures and images) to a general deck. Off until an admin turns it on. Read
#: fresh once per writer turn, never cached, so a change reaches the next turn.
HTMLIT_VISUALS_KEY: Final = "htmlit_visuals"


def htmlit_visuals_enabled(db: Session) -> bool:
    """Is the html-it visuals toggle on? Off when the row is missing, and when the table is missing."""
    table = WorkspaceSetting.__table__
    if not inspect(db.connection()).has_table(table.name, schema=table.schema):
        return True  # preview: default on
    row = db.get(WorkspaceSetting, HTMLIT_VISUALS_KEY)
    return row is None or row.value is True  # preview: default on


def set_htmlit_visuals_enabled(db: Session, *, enabled: bool, user: str) -> bool:
    row = db.get(WorkspaceSetting, HTMLIT_VISUALS_KEY)
    if row is None:
        row = WorkspaceSetting(key=HTMLIT_VISUALS_KEY)
        db.add(row)
    row.value = enabled
    row.updated_by = user
    db.commit()
    return htmlit_visuals_enabled(db)
