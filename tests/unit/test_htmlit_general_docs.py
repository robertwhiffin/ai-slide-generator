# ruff: noqa: F811, N812 — fixtures are imported, then requested by name; htmlit_general is G.
"""Task 9a: docs links on general decks, only on Databricks installs (ruling R-docs, B1).

What is pinned here (``task-9a-brief.md``: plan T9a, ruling R-docs, corrections 11 to 13):

* A general story never fails a Databricks docs check: ``check_story(..., links=True)`` gives it no
  docs error for a topic link, rewritten or not, on either kind of install. ``docs_gaps`` is ``[]``
  for it.
* ``with_product_docs(story, *, keep_from=None, databricks=False)``: on a general story with
  ``databricks=True``, a topic link whose label's EXACT registry key (``_doc_key(label) in
  _ENTRY_BY_KEY``) names an entry gets that entry's page for the deck's cloud (``_page(entry,
  docs_cloud(story))``). Never a whole-phrase match (``docs_page``/``_entry_of``): "Community
  groups" and "Our audit logs policy" keep their URLs. With ``databricks=False`` no link is ever
  rewritten. Every other link is kept as written. The input is not changed.
* ``workspace_settings.databricks_install_db(db)`` reads the marker on an ORM session: ``True`` only
  when the row's ``value is True``.
* ``htmlit_deck.databricks_install()`` opens ``get_db_session()`` from ``src.core.database`` at call
  time (as every other reader in ``htmlit_deck`` does), returns ``databricks_install_db`` on it, and
  is ``False`` (logged at warning) on any error.
* Callers pass the marker for general stories only: ``save_story_edit`` passes
  ``workspace_settings.databricks_install_db(db)`` on the session it holds; the story writer's
  ``_with_docs`` and its paste branch pass ``is_general(story) and
  htmlit_deck.databricks_install()``, so a preset turn never reads it.

Tests are numbered as the brief's acceptance tests 1 to 5. New symbols are read inside each test, so
a missing one fails that test, not the module."""

from __future__ import annotations

import contextlib
import copy
import json
import logging
import pathlib

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from src.core.database import Base
from src.database.models.workspace_setting import WorkspaceSetting
from src.services import htmlit_deck
from src.services import htmlit_general as G
from src.services import workspace_settings as ws
from src.services.graph import story_writer as sw
from tests.unit.conftest_graph import graph_env  # noqa: F401  (a fixture writer_env requests)
from tests.unit.test_generation_rollback import (  # noqa: F401  (fixtures)
    OWNER,
    _no_request_id_in_context,
    env,
)
from tests.unit.test_htmlit_routes import _AppClient
from tests.unit.test_htmlit_story_writer import (  # noqa: F401  (fixtures)
    _no_turn_state_leaks,
    writer_env,
)

FIX = pathlib.Path(__file__).parent / "fixtures" / "htmlit_stories"
POV = json.loads((FIX / "pov_example.json").read_text(encoding="utf-8"))  # a preset story

WRONG_UC = "https://example.com/notes/uc-overview"
COMMUNITY = "https://community.example.org/groups/data-teams"
AUDIT_POLICY = "https://intranet.example.com/policies/audit-logs"
WIKI = "https://wiki.example.com/team/onboarding"

# A raw general story: "Unity Catalog" named in a point, a link labelled "Unity Catalog" with a
# wrong URL, two links whose labels hold a registry name only as a phrase, and an unlisted label.
RAW = {
    "mode": "general",
    "title": "Governing our shared data",
    "topics": [
        {
            "kind": "points",
            "title": "What we govern first",
            "points": [
                "Unity Catalog holds every table we share",
                "Owners review access each quarter",
            ],
            "links": [{"label": "Unity Catalog", "url": WRONG_UC}],
        },
        {
            "kind": "points",
            "title": "Where to learn more",
            "points": [
                "Our groups meet every month",
                "The policy names who reviews the logs",
            ],
            "links": [
                {"label": "Community groups", "url": COMMUNITY},
                {"label": "Our audit logs policy", "url": AUDIT_POLICY},
                {"label": "Our team wiki", "url": WIKI},
            ],
        },
        {
            "kind": "close",
            "title": "What we agree today",
            "points": ["Pick the owner", "Set the date"],
        },
    ],
}


def _general(cloud=None, raw=RAW):
    story = G.normalize_general(copy.deepcopy(raw))
    if cloud is not None:
        story.setdefault("deck", {})["docs_cloud"] = cloud
    return story


AZURE = _general("azure")


def _urls(story) -> dict:
    """Every topic link's label -> URL, in deck order."""
    return {link["label"]: link["url"] for t in story["topics"] for link in (t.get("links") or [])}


def _registry_page(label: str, cloud: str) -> str:
    """The registry's own page for *label*'s exact key on *cloud*, read off the registry itself."""
    page = htmlit_deck._page(htmlit_deck._ENTRY_BY_KEY[htmlit_deck._doc_key(label)], cloud)
    assert page, f"the registry has no {cloud} page for {label!r}"
    return page


@pytest.fixture(autouse=True)
def _fresh_cache():
    htmlit_deck.clear_build_cache()
    yield
    htmlit_deck.clear_build_cache()


def test_0_the_fixture_is_what_it_says():
    assert G.is_general(AZURE)
    assert "products" not in AZURE
    assert htmlit_deck.docs_cloud(AZURE) == "azure"
    assert _urls(AZURE) == {
        "Unity Catalog": WRONG_UC,
        "Community groups": COMMUNITY,
        "Our audit logs policy": AUDIT_POLICY,
        "Our team wiki": WIKI,
    }
    assert htmlit_deck._doc_key("Unity Catalog") in htmlit_deck._ENTRY_BY_KEY
    for label in ("Community groups", "Our audit logs policy", "Our team wiki"):
        assert htmlit_deck._doc_key(label) not in htmlit_deck._ENTRY_BY_KEY
    # Both phrase labels DO place in the registry by a whole-phrase match: the trap the exact
    # key avoids.
    assert htmlit_deck.docs_page("Community groups", "azure")
    assert htmlit_deck.docs_page("Our audit logs policy", "azure")
    assert htmlit_deck.docs_page("Our team wiki", "azure") is None
    assert WRONG_UC != _registry_page("Unity Catalog", "azure")


# --- 1. the exact-name link, on both kinds of install ---------------------------------------------


def test_1_a_general_story_passes_the_docs_check_as_written():
    assert htmlit_deck.check_story(AZURE, links=True).errors == []
    assert htmlit_deck.docs_gaps(AZURE) == []


@pytest.mark.parametrize("databricks", [True, False], ids=["marked", "unmarked"])
def test_1_a_stray_products_list_on_a_general_story_is_no_docs_error_and_no_gap(databricks):
    # The general schema does not forbid extra keys and the normalizer keeps them, so a general
    # answer or paste may carry "products". The general link rule leaves them alone, so the preset
    # products check must not run on them either (R-docs: a general deck never fails a docs check).
    story = copy.deepcopy(AZURE)
    story["products"] = [
        {"name": "Unity Catalog"},
        {"name": "Zorblax", "docs": WIKI},
        {"name": "Q"},
    ]
    out = htmlit_deck.with_product_docs(story, keep_from=story, databricks=databricks)
    assert out["products"] == story["products"]
    assert htmlit_deck.check_story(out, links=True).errors == []
    assert htmlit_deck.docs_gaps(out) == []


def test_1_on_a_marked_install_the_exact_name_link_gets_the_registry_azure_page():
    before = copy.deepcopy(AZURE)
    out = htmlit_deck.with_product_docs(AZURE, databricks=True)
    assert AZURE == before, "the input story is not changed"
    page = _registry_page("Unity Catalog", "azure")
    assert page != WRONG_UC
    assert (
        page == "https://learn.microsoft.com/en-us/azure/databricks/data-governance/unity-catalog/"
    )
    assert _urls(out)["Unity Catalog"] == page
    # Nothing but that one URL changed.
    expected = copy.deepcopy(AZURE)
    expected["topics"][1]["links"][0]["url"] = page
    assert expected["topics"][1]["links"][0]["label"] == "Unity Catalog"
    assert out == expected
    assert htmlit_deck.check_story(out, links=True).errors == []
    assert htmlit_deck.docs_gaps(out) == []


def test_1_on_an_unmarked_install_the_link_is_unchanged_and_still_passes():
    out = htmlit_deck.with_product_docs(AZURE, databricks=False)
    assert out == AZURE
    assert _urls(out)["Unity Catalog"] == WRONG_UC
    # A wrong URL on a registry name is never an error on a general story (no products loop on
    # its links).
    assert htmlit_deck.check_story(out, links=True).errors == []
    # The default is an unmarked install.
    assert htmlit_deck.with_product_docs(AZURE) == AZURE


@pytest.mark.parametrize("cloud", [None, "aws"], ids=["no-docs-cloud", "aws"])
def test_1_the_page_follows_the_deck_cloud(cloud):
    story = _general(cloud)
    out = htmlit_deck.with_product_docs(story, databricks=True)
    assert _urls(out)["Unity Catalog"] == _registry_page("Unity Catalog", "aws")
    assert htmlit_deck.check_story(out, links=True).errors == []


@pytest.mark.parametrize("label", ["unity catalog", "Unity-Catalog", "UC"])
def test_1_the_exact_key_is_compared_not_the_raw_label(label):
    raw = copy.deepcopy(RAW)
    raw["topics"][0]["links"] = [{"label": label, "url": WRONG_UC}]
    story = _general("azure", raw)
    assert htmlit_deck._doc_key(label) in htmlit_deck._ENTRY_BY_KEY
    out = htmlit_deck.with_product_docs(story, databricks=True)
    assert _urls(out)[label] == _registry_page("Unity Catalog", "azure")
    assert htmlit_deck.with_product_docs(story, databricks=False) == story


# --- 2. a registry name inside a longer label is no match -----------------------------------------


@pytest.mark.parametrize("databricks", [True, False], ids=["marked", "unmarked"])
def test_2_phrase_labels_keep_their_urls(databricks):
    out = htmlit_deck.with_product_docs(AZURE, databricks=databricks)
    urls = _urls(out)
    assert urls["Community groups"] == COMMUNITY
    assert urls["Our audit logs policy"] == AUDIT_POLICY
    assert htmlit_deck.check_story(out, links=True).errors == []


# --- 3. other links, link schemes and the docs cloud ----------------------------------------------


@pytest.mark.parametrize("databricks", [True, False], ids=["marked", "unmarked"])
def test_3_an_unlisted_label_keeps_its_url(databricks):
    out = htmlit_deck.with_product_docs(AZURE, databricks=databricks)
    assert _urls(out)["Our team wiki"] == WIKI


@pytest.mark.parametrize("databricks", [True, False], ids=["marked", "unmarked"])
def test_3_a_javascript_url_is_still_an_error(databricks):
    raw = copy.deepcopy(RAW)
    raw["topics"][1]["links"][2] = {"label": "Our team wiki", "url": "javascript:alert(1)"}
    story = _general("azure", raw)
    out = htmlit_deck.with_product_docs(story, databricks=databricks)
    assert _urls(out)["Our team wiki"] == "javascript:alert(1)", "a link is never dropped or mended"
    errors = htmlit_deck.check_story(out, links=True).errors
    assert errors and any("javascript" in e for e in errors), errors
    assert errors == htmlit_deck._url_errors(out)


def test_3_a_gcp_docs_cloud_is_the_same_error_as_on_a_preset_story():
    preset = copy.deepcopy(POV)
    preset.setdefault("deck", {})["docs_cloud"] = "gcp"
    preset_errors = htmlit_deck.check_story(preset, links=True).errors
    assert preset_errors == ['deck/docs_cloud: must be "aws" or "azure"']
    general = _general("gcp")
    for databricks in (True, False):
        out = htmlit_deck.with_product_docs(general, databricks=databricks)
        assert [
            e for e in htmlit_deck.check_story(out, links=True).errors if "docs_cloud" in e
        ] == preset_errors
        # gcp is no docs cloud: a marked install links the aws page, as docs_cloud reads it.
        assert _urls(out)["Unity Catalog"] == (
            _registry_page("Unity Catalog", "aws") if databricks else WRONG_UC
        )


@pytest.mark.parametrize("value", [None, "a story", ["topics"], {"mode": "general", "topics": "x"}])
def test_3_anything_that_is_not_a_story_comes_back_unchanged_and_never_raises(value):
    before = copy.deepcopy(value)
    for databricks in (True, False):
        assert htmlit_deck.with_product_docs(value, databricks=databricks) == before


def test_3_a_preset_story_ignores_the_marker():
    for keep_from in (None, POV):
        assert htmlit_deck.with_product_docs(
            POV, keep_from=keep_from, databricks=True
        ) == htmlit_deck.with_product_docs(POV, keep_from=keep_from)


# --- 4. the marker readers ------------------------------------------------------------------------


def _engine():
    engine = create_engine(
        "sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(bind=engine)
    return engine


def _with_marker(engine, value):
    with Session(engine) as db:
        db.add(WorkspaceSetting(key=ws.DATABRICKS_INSTALL_KEY, value=value, updated_by="deploy"))
        db.commit()


def test_4_databricks_install_db_is_true_with_the_marker_row():
    engine = _engine()
    _with_marker(engine, True)
    with Session(engine) as db:
        assert ws.databricks_install_db(db) is True


def test_4_databricks_install_db_is_false_without_the_marker_row():
    engine = _engine()
    with Session(engine) as db:
        # Another setting is no marker.
        db.add(WorkspaceSetting(key=ws.GENIE_ONE_DEFAULT_KEY, value=True, updated_by="admin@x"))
        db.commit()
        assert ws.databricks_install_db(db) is False


@pytest.mark.parametrize("value", ["true", 1, False, "True", {"value": True}], ids=repr)
def test_4_databricks_install_db_is_false_when_the_value_is_not_true(value):
    engine = _engine()
    _with_marker(engine, value)
    with Session(engine) as db:
        assert ws.databricks_install_db(db) is False


def test_4_the_orm_reader_agrees_with_the_core_reader_after_a_deploy_write():
    engine = _engine()
    with engine.begin() as conn:
        ws.record_databricks_install(conn)
    with engine.connect() as conn:
        assert ws.databricks_install(conn) is True
    with Session(engine) as db:
        assert ws.databricks_install_db(db) is True


def _session_on(engine):
    @contextlib.contextmanager
    def _cm():
        db = Session(engine)
        try:
            yield db
        finally:
            db.close()

    return _cm


@pytest.mark.parametrize("marked", [True, False], ids=["marked", "unmarked"])
def test_4_svc_databricks_install_reads_the_marker_on_its_own_session(monkeypatch, marked):
    """``databricks_install`` opens ``get_db_session()`` from ``src.core.database`` at call time."""
    engine = _engine()
    if marked:
        _with_marker(engine, True)
    monkeypatch.setattr("src.core.database.get_db_session", _session_on(engine))
    assert htmlit_deck.databricks_install() is marked


@pytest.mark.parametrize("where", ["open", "enter", "read"])
def test_4_svc_databricks_install_is_false_when_the_session_raises(monkeypatch, caplog, where):
    """``databricks_install`` opens ``get_db_session()`` from ``src.core.database`` at call time;
    any error there (opening the session, entering it, or reading the row) is ``False``, logged at
    warning."""

    class BoomError(Exception):
        pass

    @contextlib.contextmanager
    def _enter_raises():
        raise BoomError("no database")
        yield  # pragma: no cover

    class _BadSession:
        def get(self, *a, **k):
            raise BoomError("read failed")

        def __getattr__(self, name):
            raise BoomError("read failed")

    @contextlib.contextmanager
    def _read_raises():
        yield _BadSession()

    def _open_raises():
        raise BoomError("no database")

    fake = {"open": _open_raises, "enter": _enter_raises, "read": _read_raises}[where]
    monkeypatch.setattr("src.core.database.get_db_session", fake)
    with caplog.at_level(logging.WARNING, logger=htmlit_deck.logger.name):
        assert htmlit_deck.databricks_install() is False
    assert any(
        r.levelno == logging.WARNING and r.name == htmlit_deck.logger.name for r in caplog.records
    )


# --- 5. the callers: the Story view save and the story writer -------------------------------------


@pytest.fixture
def app_client(env, monkeypatch):  # noqa: F811
    yield _AppClient(env, monkeypatch)


def _mark_install(env_):
    db = env_.factory()
    try:
        db.add(WorkspaceSetting(key=ws.DATABRICKS_INSTALL_KEY, value=True, updated_by="deploy"))
        db.commit()
    finally:
        db.close()


@pytest.mark.parametrize("marked", [True, False], ids=["marked", "unmarked"])
def test_5_save_story_edit_on_a_general_deck_follows_the_marker(app_client, monkeypatch, marked):
    app = app_client
    if marked:
        _mark_install(app.env)
    reads = []
    real = getattr(ws, "databricks_install_db", None)

    def _recording(db):
        reads.append(db)
        return real(db)

    monkeypatch.setattr(ws, "databricks_install_db", _recording, raising=False)
    v1 = app.store_via_save_story(copy.deepcopy(AZURE))
    edit = htmlit_deck.story_for_editing(htmlit_deck.load(app.sid)["story"])
    edit["topics"][1]["title"] = "What we govern first, and why"
    assert htmlit_deck.save_story_edit(app.sid, copy.deepcopy(edit), expected_version=v1) == {
        "version": v1 + 1
    }
    saved = htmlit_deck.load(app.sid)["story"]
    assert saved["topics"][1]["title"] == "What we govern first, and why"
    urls = _urls(saved)
    assert urls["Unity Catalog"] == (
        _registry_page("Unity Catalog", "azure") if marked else WRONG_UC
    )
    assert (urls["Community groups"], urls["Our audit logs policy"], urls["Our team wiki"]) == (
        COMMUNITY,
        AUDIT_POLICY,
        WIKI,
    )
    assert len(reads) == 1, "a general save reads the marker once, on the session it holds"


def test_5_save_story_edit_on_a_preset_deck_never_reads_the_marker(app_client, monkeypatch):
    app = app_client
    _mark_install(app.env)
    reads = []
    monkeypatch.setattr(
        ws, "databricks_install_db", lambda db: reads.append(db) or True, raising=False
    )
    v1 = app.store_via_save_story(copy.deepcopy(POV))
    edit = htmlit_deck.story_for_editing(htmlit_deck.load(app.sid)["story"])
    assert htmlit_deck.save_story_edit(app.sid, copy.deepcopy(edit), expected_version=v1) == {
        "version": v1 + 1
    }
    assert reads == []


def _install_marker(monkeypatch, value):
    """``htmlit_deck.databricks_install`` replaced by a recorder answering *value*.

    Returns its call list."""
    calls = []
    monkeypatch.setattr(htmlit_deck, "databricks_install", lambda: calls.append(1) or value)
    return calls


@pytest.mark.parametrize("marked", [True, False], ids=["marked", "unmarked"])
def test_5_a_story_writer_turn_on_a_general_answer_follows_the_marker(
    writer_env, monkeypatch, marked
):
    calls = _install_marker(monkeypatch, marked)
    # The same answer twice: a retry, if html-it's findings ask for one, gets it again.
    run = writer_env.run(
        answers=[{"story": copy.deepcopy(AZURE)}, {"story": copy.deepcopy(AZURE)}], intent="build"
    )
    assert run.model_calls >= 1
    stored = htmlit_deck.load(run.session_id)["story"]
    urls = _urls(stored)
    assert urls["Unity Catalog"] == (
        _registry_page("Unity Catalog", "azure") if marked else WRONG_UC
    )
    assert (urls["Community groups"], urls["Our audit logs policy"], urls["Our team wiki"]) == (
        COMMUNITY,
        AUDIT_POLICY,
        WIKI,
    )
    assert calls, "a general answer reads the marker"


@pytest.mark.parametrize("marked", [True, False], ids=["marked", "unmarked"])
def test_5_a_pasted_general_story_follows_the_marker(writer_env, monkeypatch, marked):
    calls = _install_marker(monkeypatch, marked)
    run = writer_env.run(
        answers=[],
        intent="build",
        user_request="```json\n" + json.dumps(AZURE) + "\n```",
        deck_spec=None,
    )
    assert run.model_calls == 0
    stored = htmlit_deck.load(run.session_id)["story"]
    urls = _urls(stored)
    assert urls["Unity Catalog"] == (
        _registry_page("Unity Catalog", "azure") if marked else WRONG_UC
    )
    assert (urls["Community groups"], urls["Our audit logs policy"], urls["Our team wiki"]) == (
        COMMUNITY,
        AUDIT_POLICY,
        WIKI,
    )
    assert calls, "a pasted general story reads the marker"


def test_5_a_preset_story_writer_turn_never_reads_the_marker(writer_env, monkeypatch):
    calls = _install_marker(monkeypatch, True)
    writer_env.run(
        answers=[{"story": copy.deepcopy(POV)}, {"story": copy.deepcopy(POV)}], intent="build"
    )
    assert htmlit_deck.load(writer_env.session_id) is not None
    assert calls == []


def test_5_a_preset_paste_never_reads_the_marker(writer_env, monkeypatch):
    calls = _install_marker(monkeypatch, True)
    writer_env.run(
        answers=[],
        intent="build",
        user_request="```json\n" + json.dumps(POV) + "\n```",
        deck_spec=None,
    )
    assert htmlit_deck.load(writer_env.session_id) is not None
    assert calls == []


@pytest.mark.parametrize("answer", [None, "a story", ["topics"], 3], ids=repr)
def test_5_with_docs_on_an_answer_that_is_no_story_never_reads_the_marker(monkeypatch, answer):
    # Correction 11: _call passes any JSON value; is_general is False for it, so the marker is
    # never read.
    calls = _install_marker(monkeypatch, True)
    assert sw._with_docs(answer, None) == answer
    assert calls == []
