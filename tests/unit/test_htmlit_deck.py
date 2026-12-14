"""html-it decks in Tellr: the vendored kit, the story table, the build, the topic parse, and the story check.

Task 1 of the html-it default-deck build. The deck page policy and the session-kind tests live with
Tasks 11 and 3.
"""

import ast
import copy
import fnmatch
import hashlib
import html
import json
import pathlib
import re
import tomllib
from datetime import datetime
from html.parser import HTMLParser

import pytest

from src.services import htmlit_deck

FIX = pathlib.Path(__file__).parent / "fixtures" / "htmlit_stories"
REPO = pathlib.Path(__file__).resolve().parents[2]
FIXTURES = ["demo_example.json", "pov_example.json", "prototype_tested.json", "no_whole_say.json"]


def _load(name):
    return json.loads((FIX / name).read_text(encoding="utf-8"))


@pytest.fixture(autouse=True)
def _fresh_cache():
    htmlit_deck.clear_build_cache()
    yield
    htmlit_deck.clear_build_cache()


@pytest.fixture(scope="module")
def example_story():
    path = htmlit_deck.KIT / "examples" / "demo-package" / "demo_story.json"
    return json.loads(path.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def pov_story():
    path = htmlit_deck.KIT / "examples" / "pov-package" / "pov_story.json"
    return json.loads(path.read_text(encoding="utf-8"))


def _provenance_files():
    text = (htmlit_deck.KIT / "PROVENANCE.md").read_text(encoding="utf-8")
    return re.findall(r"^\| `([^`]+)` \| `([0-9a-f]{64})` \|$", text, re.M)


# --- an independent oracle for a deck's topics ------------------------------------
# The service parses the deck with its own code. This reads it with the standard library's
# HTML parser instead, so a test compares two different readings of the same file.


class _TopicOracle(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.topics = []  # dicts: id, aria, whole, settled, h1
        self._cur = None
        self._h1_depth = 0
        self._h1_buf = None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "section":
            self._cur = {"id": a.get("data-slide-id"), "aria": a.get("aria-label"),
                         "whole": a.get("data-whole-say"), "settled": a.get("data-settled-say"),
                         "h1": None}
        elif tag == "h1" and self._cur is not None and self._cur["h1"] is None:
            self._h1_depth += 1
            self._h1_buf = []

    def handle_endtag(self, tag):
        if tag == "h1" and self._h1_depth:
            self._h1_depth -= 1
            if not self._h1_depth and self._cur is not None:
                self._cur["h1"] = re.sub(r"\s+", " ", "".join(self._h1_buf)).strip()
                self._h1_buf = None
        elif tag == "section" and self._cur is not None:
            if self._cur["id"]:
                self.topics.append(self._cur)
            self._cur = None

    def handle_data(self, data):
        if self._h1_buf is not None:
            self._h1_buf.append(data)


def _oracle_topics(deck_html):
    p = _TopicOracle()
    p.feed(deck_html)
    p.close()
    return [htmlit_deck.Topic(id=t["id"], label=t["h1"] or t["aria"] or t["id"],
                              whole_say=t["whole"], settled_say=t["settled"]) for t in p.topics]


# --- constants and the error type -----------------------------------------------


def test_constants_have_their_exact_values():
    assert isinstance(htmlit_deck.KIT, pathlib.Path)
    assert htmlit_deck.KIT.resolve() == (REPO / "src" / "vendor" / "html_it").resolve()
    assert htmlit_deck.CREATED_BY == "system:htmlit"
    assert htmlit_deck.DECK_KIND == "htmlit"
    assert htmlit_deck.DECK_KIND_KEY == "x-tellr-deck-kind"
    # Save as HTML is one file with the presenter inside (Requirement 1, 2026-12-09): FILES gains the single file.
    assert htmlit_deck.FILES == ("deck.html", "deck_presenter.html", "runbook.html", "deck_single_file.html")
    assert htmlit_deck.PRESENTER_NAME == "deck_presenter.html"
    assert htmlit_deck.STORY_KEY == "htmlit_story"
    assert htmlit_deck.MAX_FAIL_ERRORS == 8
    assert htmlit_deck.MAX_ERROR_CHARS == 300


def test_failure_message_caps_count_and_length():
    err = htmlit_deck.HtmlitStoryNotBuiltError([f"e{i} " + "x" * 400 for i in range(12)])
    text = str(err)
    assert text.startswith("html-it's builder reported:")
    assert text.count("e") >= 8 and "e8 " not in text
    assert all(len(part) <= 300 for part in text.split(": ", 1)[1].split("; "))


def test_failure_message_is_exactly_the_first_eight_errors_each_cut_to_300():
    errors = [f"e{i} " + "x" * 400 for i in range(12)]
    errors[1] = "short one"
    err = htmlit_deck.HtmlitStoryNotBuiltError(errors)
    assert isinstance(err, Exception)
    cut = [e[:300] for e in errors[:8]]
    assert str(err) == "html-it's builder reported: " + "; ".join(cut)
    assert err.errors == cut


def test_a_single_short_failure_reads_plainly():
    err = htmlit_deck.HtmlitStoryNotBuiltError(["acts: is a required property"])
    assert str(err) == "html-it's builder reported: acts: is a required property"
    assert err.errors == ["acts: is a required property"]


# --- the vendored kit ---------------------------------------------------------


def test_every_vendored_file_matches_its_provenance_hash():
    """The kit is copied unchanged: each file's SHA-256 is the one sync recorded."""
    rows = _provenance_files()
    assert rows, "PROVENANCE.md lists no files"
    for name, digest in rows:
        data = (htmlit_deck.KIT / name).read_bytes()
        assert hashlib.sha256(data).hexdigest() == digest, f"{name} was edited after sync"


def test_provenance_lists_every_file_the_builders_need():
    names = {name for name, _ in _provenance_files()}
    assert {"build_demo_deck.py", "build_demo_runbook.py", "prose_lint.py", "demo_story.schema.json",
            "template-present-notes.html", "examples/demo-package/demo_story.json",
            "examples/pov-package/pov_story.json"} <= names


def test_kit_version_reads_provenance():
    assert re.fullmatch(r"\d+\.\d+\.\d+", htmlit_deck.kit_version())


def test_provenance_records_053_and_its_commit():
    text = (htmlit_deck.KIT / "PROVENANCE.md").read_text(encoding="utf-8")
    assert htmlit_deck.kit_version() == "0.5.3"
    assert "32c31cf" in text


def test_kit_loads_the_vendored_builders():
    k = htmlit_deck.kit()
    assert set(k) == {"deck", "runbook", "lint"}
    expect = {"deck": "build_demo_deck.py", "runbook": "build_demo_runbook.py", "lint": "prose_lint.py"}
    for key, filename in expect.items():
        assert pathlib.Path(k[key].__file__).resolve() == (htmlit_deck.KIT / filename).resolve()
    assert callable(k["deck"].build) and callable(k["deck"].whole_say_gaps)
    assert htmlit_deck.kit()["deck"] is k["deck"]   # loaded once per process


def test_the_app_wheel_ships_every_vendored_file():
    """C3: setup.py's package_data for "src" must cover every kit file, or a deployed app has no kit."""
    tree = ast.parse((REPO / "packages" / "databricks-tellr-app" / "setup.py").read_text(encoding="utf-8"))
    calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call)
             and getattr(n.func, "id", getattr(n.func, "attr", None)) == "setup"]
    assert len(calls) == 1
    kw = {k.arg: k.value for k in calls[0].keywords}
    package_data = ast.literal_eval(kw["package_data"])
    patterns = package_data.get("src")
    assert patterns, 'setup.py package_data has no "src" entry'

    def matches(rel, pattern):
        # setuptools globs per path segment: "*" never crosses "/"; "**" spans any number of segments.
        r, p = rel.split("/"), pattern.split("/")

        def go(i, j):
            if j == len(p):
                return i == len(r)
            if p[j] == "**":
                return any(go(k, j + 1) for k in range(i, len(r) + 1))
            return i < len(r) and fnmatch.fnmatchcase(r[i], p[j]) and go(i + 1, j + 1)

        return go(0, 0)

    wanted = [f"vendor/html_it/{name}" for name, _ in _provenance_files()] + ["vendor/html_it/PROVENANCE.md"]
    assert len(wanted) > 10
    missing = [w for w in wanted if not any(matches(w, pat) for pat in patterns)]
    assert missing == [], f"not shipped in the wheel: {missing}"


def test_both_pyprojects_depend_on_jsonschema_at_a_version_the_lock_admits():
    from packaging.requirements import Requirement

    locked = re.search(r'\[\[package\]\]\nname = "jsonschema"\nversion = "([^"]+)"',
                       (REPO / "uv.lock").read_text(encoding="utf-8"))
    assert locked, "jsonschema is not in uv.lock"
    for path in (REPO / "pyproject.toml", REPO / "packages" / "databricks-tellr-app" / "pyproject.toml"):
        deps = tomllib.loads(path.read_text(encoding="utf-8"))["project"]["dependencies"]
        reqs = [Requirement(d) for d in deps]
        js = [r for r in reqs if r.name.lower() == "jsonschema"]
        assert len(js) == 1, f"{path} must list jsonschema once in [project].dependencies"
        assert js[0].specifier.contains(locked.group(1)), (path, str(js[0].specifier), locked.group(1))


# --- the story table ---------------------------------------------------------------


def test_htmlit_deck_model_is_exported_and_shaped():
    from sqlalchemy import Integer, Text

    from src.database.models import HtmlitDeck
    from src.database.models.htmlit_deck import HtmlitDeck as Direct

    assert HtmlitDeck is Direct
    table = HtmlitDeck.__table__
    assert table.name == "session_htmlit_decks"
    assert set(table.columns.keys()) == {"id", "session_id", "story_json", "version", "created_at", "updated_at"}
    assert "kit_version" not in table.columns
    assert table.c.id.primary_key
    sid = table.c.session_id
    fks = list(sid.foreign_keys)
    assert len(fks) == 1
    assert fks[0].target_fullname == "user_sessions.id"
    assert (fks[0].ondelete or "").upper() == "CASCADE"
    unique_by_constraint = any(
        {c.name for c in getattr(con, "columns", [])} == {"session_id"}
        for con in table.constraints if con.__class__.__name__ == "UniqueConstraint")
    unique_by_index = any(ix.unique and {c.name for c in ix.columns} == {"session_id"} for ix in table.indexes)
    assert sid.unique or unique_by_constraint or unique_by_index
    assert isinstance(table.c.story_json.type, Text)
    assert isinstance(table.c.version.type, Integer)
    assert table.c.version.nullable is False


def test_the_table_refuses_a_second_story_for_one_session():
    """One story per deck owner session: the unique key is real DDL, not only model metadata."""
    from sqlalchemy.exc import IntegrityError
    from sqlalchemy.orm import Session

    from src.database.models import HtmlitDeck
    from tests.unit.conftest import _make_in_memory_engine

    engine = _make_in_memory_engine()
    now = datetime(2026, 12, 4)
    with Session(engine) as s:
        s.add(HtmlitDeck(session_id=1, story_json="{}", version=1, created_at=now, updated_at=now))
        s.commit()   # the first row is fine
        s.add(HtmlitDeck(session_id=1, story_json="{}", version=1, created_at=now, updated_at=now))
        with pytest.raises(IntegrityError):
            s.commit()


def test_the_migration_creates_the_table_on_an_install_that_predates_it():
    """create_all makes the table on a fresh install, so drop it first: only the migration brings it back."""
    from sqlalchemy import inspect, text

    from src.core import database as db_mod
    from tests.unit.conftest import _make_in_memory_engine

    engine = _make_in_memory_engine()
    with engine.begin() as c:
        c.execute(text("DROP TABLE session_htmlit_decks"))
    assert "session_htmlit_decks" not in inspect(engine).get_table_names()
    with engine.begin() as c:
        db_mod._migrate_session_htmlit_decks(c, None)
    insp = inspect(engine)
    cols = {c["name"] for c in insp.get_columns("session_htmlit_decks")}
    assert {"session_id", "story_json", "version"} <= cols and "kit_version" not in cols
    fks = insp.get_foreign_keys("session_htmlit_decks")
    assert any(fk["referred_table"] == "user_sessions" and fk["constrained_columns"] == ["session_id"]
               and fk["referred_columns"] == ["id"]
               and (fk.get("options") or {}).get("ondelete", "").upper() == "CASCADE" for fk in fks), fks
    uniques = [u["column_names"] for u in insp.get_unique_constraints("session_htmlit_decks")]
    uniques += [ix["column_names"] for ix in insp.get_indexes("session_htmlit_decks") if ix.get("unique")]
    assert ["session_id"] in uniques


def test_the_migration_is_idempotent():
    from sqlalchemy import inspect

    from src.core import database as db_mod
    from tests.unit.conftest import _make_in_memory_engine

    engine = _make_in_memory_engine()
    for _ in range(2):
        with engine.begin() as c:
            db_mod._migrate_session_htmlit_decks(c, None)
    assert "session_htmlit_decks" in inspect(engine).get_table_names()


def test_run_migrations_brings_the_table_back():
    """The migration is wired into _run_migrations, so startup repairs an older database."""
    from sqlalchemy import inspect, text

    from src.core import database as db_mod
    from tests.unit.conftest import _make_in_memory_engine

    engine = _make_in_memory_engine()
    with engine.begin() as c:
        c.execute(text("DROP TABLE session_htmlit_decks"))
    db_mod._run_migrations(engine)
    assert "session_htmlit_decks" in inspect(engine).get_table_names()


# --- the build ------------------------------------------------------------------


def test_example_story_passes_schema_and_builds(example_story):
    check = htmlit_deck.check_story(example_story)
    assert check.ok, check.errors
    assert check.errors == []
    assert htmlit_deck.topic_count(example_story) > 0


@pytest.mark.parametrize("name", FIXTURES)
def test_kit_compatibility_fixtures_build(name):
    """Every re-vendor must still build every stored-story fixture."""
    check = htmlit_deck.check_story(_load(name))
    assert check.ok, check.errors
    assert htmlit_deck.topic_count(_load(name)) == len(htmlit_deck.topics(_load(name))) > 0


def test_deck_names_its_presenter_by_the_served_file_name(example_story):
    deck = htmlit_deck.render(example_story, "deck.html")
    assert f'data-notes-url="{htmlit_deck.PRESENTER_NAME}"' in deck


def test_deck_is_the_vendored_builders_output(example_story):
    """render is html-it's own build, not a Tellr imitation of it."""
    expected = htmlit_deck.kit()["deck"].build(copy.deepcopy(example_story), htmlit_deck.PRESENTER_NAME)
    assert htmlit_deck.render(example_story, "deck.html") == expected


def test_presenter_is_htmlit_template_unchanged(example_story):
    page = htmlit_deck.render(example_story, htmlit_deck.PRESENTER_NAME)
    assert page == (htmlit_deck.KIT / "template-present-notes.html").read_text(encoding="utf-8")


def test_runbook_links_the_deck(example_story):
    assert "deck.html" in htmlit_deck.render(example_story, "runbook.html")


def test_every_served_file_renders(example_story):
    for name in htmlit_deck.FILES:
        page = htmlit_deck.render(example_story, name)
        assert page.lstrip().lower().startswith("<!doctype html"), name


@pytest.mark.parametrize("which", ["../secrets.html", "DEMO_DECK.html", "deck", ""])
def test_unknown_file_is_refused(example_story, which):
    with pytest.raises(ValueError):
        htmlit_deck.render(example_story, which)


def test_render_turns_a_builder_refusal_into_value_error():
    """html-it's builder exits (SystemExit) on a demo story with no acts; Tellr must see a ValueError."""
    story = _load("demo_example.json")
    del story["acts"]
    with pytest.raises(ValueError):
        htmlit_deck.render(story, "deck.html")
    with pytest.raises(ValueError):
        htmlit_deck.render({"title": "x"}, "deck.html")


def test_a_story_missing_its_required_fields_reports_errors():
    check = htmlit_deck.check_story({"title": "x"})
    assert not check.ok
    assert any("required" in e for e in check.errors), check.errors
    assert htmlit_deck.check_story(["not", "an", "object"]).errors == ["the story must be one JSON object"]
    assert not htmlit_deck.check_story(None).ok


def test_story_check_ok_is_exactly_no_errors():
    assert htmlit_deck.StoryCheck([], ["a gap"]).ok is True
    assert htmlit_deck.StoryCheck(["an error"], []).ok is False


def test_a_schema_valid_story_the_builder_refuses_is_an_error():
    """The check runs both builds: passing the schema is not enough."""
    story = _load("demo_example.json")
    del story["acts"]
    check = htmlit_deck.check_story(story)
    assert not check.ok and check.errors


def test_the_build_cache_builds_once_and_is_bounded(monkeypatch):
    calls = []
    real = htmlit_deck.kit()["deck"].build
    monkeypatch.setattr(htmlit_deck.kit()["deck"], "build", lambda s, p: calls.append(1) or real(s, p))
    story = _load("pov_example.json")
    for _ in range(3):
        htmlit_deck.render(story, "deck.html")
    assert len(calls) == 1
    for i in range(65):
        s = copy.deepcopy(story)
        s["title"] = f"Deck {i}"
        htmlit_deck.render(s, "deck.html")
    htmlit_deck.render(story, "deck.html")   # evicted: built again
    assert len(calls) == 67


def test_an_edited_story_builds_a_new_deck():
    story = _load("pov_example.json")
    first = htmlit_deck.render(story, "deck.html")
    story["deck"]["title_accent"] = "a different accent line"
    second = htmlit_deck.render(story, "deck.html")
    assert first != second and "a different accent line" in second


def test_clear_build_cache_forces_a_rebuild(monkeypatch):
    calls = []
    real = htmlit_deck.kit()["deck"].build
    monkeypatch.setattr(htmlit_deck.kit()["deck"], "build", lambda s, p: calls.append(1) or real(s, p))
    story = _load("pov_example.json")
    htmlit_deck.render(story, "deck.html")
    htmlit_deck.clear_build_cache()
    htmlit_deck.render(story, "deck.html")
    assert len(calls) == 2


# --- topics: ids, headlines, and scripts ------------------------------------------


@pytest.mark.parametrize("name", FIXTURES)
def test_topics_match_an_independent_reading_of_the_built_deck(name):
    story = _load(name)
    deck = htmlit_deck.render(story, "deck.html")
    expected = _oracle_topics(deck)
    assert expected, "the oracle found no topics"
    assert htmlit_deck.topics(story) == expected
    assert htmlit_deck.topic_count(story) == len(expected)


@pytest.mark.parametrize("name", FIXTURES)
def test_topics_is_topics_from_deck_on_the_built_deck(name):
    story = _load(name)
    assert htmlit_deck.topics(story) == htmlit_deck.topics_from_deck(htmlit_deck.render(story, "deck.html"))


def test_topic_label_is_the_headline_not_the_section_name():
    """C1: the label is the topic's <h1>, which the spec calls its headline."""
    by_id = {t.id: t for t in htmlit_deck.topics(_load("pov_example.json"))}
    assert [t.id for t in htmlit_deck.topics(_load("pov_example.json"))] == [
        "title", "big-picture", "intro", "story", "one-decision", "platform", "phases", "close", "end"]
    assert by_id["big-picture"].label == "Where the story starts"
    assert by_id["big-picture"].label != "The big picture"          # that is the aria-label
    assert by_id["title"].label == "Leakage: from network data to the next repair"
    # the kit writes Today&#x27;s; the label is plain text with the entity read
    assert by_id["intro"].label == "Today's conversation, from target to plan"
    assert by_id["close"].label == "Start with one use case"
    # html-it 0.5.3's closing logo topic has no <h1>: the label falls back to its aria-label
    assert by_id["end"].label == "Databricks"


def test_topic_scripts_are_read_from_the_deck():
    topics = htmlit_deck.topics(_load("pov_example.json"))
    assert all(t.settled_say for t in topics if t.id != "end")
    assert any(t.whole_say for t in topics)
    no_ws = htmlit_deck.topics(_load("no_whole_say.json"))
    assert all(t.whole_say is None for t in no_ws)


def test_topics_from_deck_falls_back_to_aria_label_then_id():
    deck = (
        '<html><body>\n'
        '<section class="slide" data-slide-id="a" aria-label="Alpha &amp; co" data-settled-say="Say &quot;a&quot;">'
        '<p>no headline here</p></section>\n'
        '<section class="slide" data-slide-id="b"><p>neither</p></section>\n'
        '<section class="slide" data-slide-id="c" aria-label="Section C" data-whole-say="All of c.">'
        '<header class="hd"><div class="eyebrow">E</div>'
        '<h1>Big  <span class="g">head&amp;line</span>\n   here</h1></header>'
        '<h1>a second headline</h1></section>\n'
        '<section aria-label="no id"><h1>not a topic</h1></section>\n'
        '</body></html>'
    )
    topics = htmlit_deck.topics_from_deck(deck)
    assert topics == [
        htmlit_deck.Topic(id="a", label="Alpha & co", whole_say=None, settled_say='Say "a"'),
        htmlit_deck.Topic(id="b", label="b", whole_say=None, settled_say=None),
        htmlit_deck.Topic(id="c", label="Big head&line here", whole_say="All of c.", settled_say=None),
    ]


def test_topic_is_a_frozen_dataclass():
    t = htmlit_deck.Topic(id="x", label="X", whole_say=None, settled_say=None)
    with pytest.raises(Exception):
        t.label = "Y"


# --- story checks: gaps and URLs ----------------------------------------------------


def test_worked_examples_have_no_whole_say_gaps():
    for name in ("demo_example.json", "pov_example.json"):
        assert htmlit_deck.check_story(_load(name)).gaps == []


def test_a_story_without_whole_say_reports_gaps_but_passes():
    check = htmlit_deck.check_story(_load("no_whole_say.json"))
    assert check.ok and check.gaps
    ids = {t.id for t in htmlit_deck.topics(_load("no_whole_say.json"))}
    assert all(g.split(":")[0].strip() in ids or g.startswith("whole_say") for g in check.gaps)


def test_whole_say_gaps_are_the_kits_own_gaps():
    story = _load("no_whole_say.json")
    # Task 17a (C4): the gaps are the kit's own gaps in the On deck, html-it's full builds, at every builds level.
    kit_gaps = htmlit_deck.kit()["deck"].whole_say_gaps(htmlit_deck.on_deck(story))
    assert kit_gaps == ["big-picture", "intro", "story", "one-decision", "platform", "phases", "close"]
    reported = [g.split(":")[0].strip() for g in htmlit_deck.check_story(story).gaps]
    assert reported == kit_gaps


def test_a_stray_whole_say_key_is_a_gap_not_an_error():
    story = _load("pov_example.json")
    story["deck"]["whole_say"]["no-such-topic"] = "A script for nothing."
    check = htmlit_deck.check_story(story)
    assert check.ok
    assert any("no-such-topic" in g for g in check.gaps)


@pytest.mark.parametrize("path,value", [
    (("products", 0, "docs"), "javascript:alert(1)"),
    (("resources", 0, "url"), "data:text/html,<b>x</b>"),
    (("title",), "javascript:alert(1)"),            # not a link field: still refused
    (("products", 0, "docs"), "ftp://example.com/x"),
    (("products", 0, "docs"), "mailto:someone@example.com"),
])
def test_non_http_urls_are_errors_anywhere_in_the_story(path, value):
    story = _load("demo_example.json")
    node = story
    for key in path[:-1]:
        node = node[key]
    node[path[-1]] = value
    check = htmlit_deck.check_story(story)
    assert not check.ok
    assert any("/".join(map(str, path)) in e for e in check.errors)


def test_an_acts_url_with_a_bad_scheme_is_refused():
    story = _load("demo_example.json")
    story["acts"][0]["url"] = "vbscript:msgbox"
    assert not htmlit_deck.check_story(story).ok


def test_https_and_http_and_plain_text_with_colons_pass():
    story = _load("demo_example.json")
    story["products"][0]["docs"] = "http://docs.databricks.com/aws/en/"
    story["decision"] = "Ratio: 3 to 1, see note"   # a colon after a space is not a scheme
    assert htmlit_deck.check_story(story).ok


def test_a_tab_or_newline_inside_a_scheme_is_still_refused():
    """Browsers drop tab, newline and carriage return inside a URL, so java<TAB>script: runs as javascript:."""
    for value in ("java\tscript:alert(1)", "java\nscript:alert(1)", "\x01javascript:alert(1)", " JaVaScRiPt:alert(1)"):
        story = _load("demo_example.json")
        story["products"][0]["docs"] = value
        assert not htmlit_deck.check_story(story).ok, repr(value)


def test_words_ending_in_a_colon_are_not_links():
    story = _load("pov_example.json")
    story["decision"] = "Leakage:"          # the POV example's own deck.title_lead ends this way
    story["next_step"] = "Readmissions: from a spike to a plan"
    assert htmlit_deck.check_story(story).ok


@pytest.mark.parametrize("item", [
    '<b>Note.</b> See <a href="javascript:alert(1)" target="_blank">this</a>.',
    '<a href="javascript: alert(1)">a space after the colon still runs</a>',
    "<a href='java&#x09;script:alert(1)'>an entity tab inside the scheme</a>",
    "<a href=javascript&colon;alert(1)>unquoted, with an entity colon</a>",
    '<img src="data:text/html,x">',
    '<a href="https:no-host">not absolute</a>',
])
def test_a_link_inside_story_markup_is_checked_too(item):
    """The kit writes keep_straight items into the runbook as raw markup, so a link inside one
    would escape the sandbox unchecked. The check reads each href and src as the browser will."""
    for name in ("demo_example.json", "pov_example.json"):
        story = _load(name)
        story["keep_straight"] = [item]
        check = htmlit_deck.check_story(story)
        assert not check.ok, (name, item)
        assert any(e.startswith("keep_straight/0:") for e in check.errors), check.errors


def test_markup_with_https_and_in_page_links_passes():
    story = _load("demo_example.json")
    story["keep_straight"] = [
        '<b>Check.</b> See the <a href="https://docs.databricks.com/aws/en/" target="_blank" rel="noopener">docs</a>.',
        '<a href="#s1">back to the start</a>, and a plain 3 < 4 comparison: fine.',
    ]
    assert htmlit_deck.check_story(story).ok


def test_script_markup_is_escaped_and_reads_back_as_text():
    """Review Focus 1 for the scripts: a topic's whole-slide script lands in an attribute."""
    story = _load("pov_example.json")
    ids_before = [t.id for t in htmlit_deck.topics(story)]
    bad = 'Say <script>alert("x")</script> & </section> "quoted"'
    topic_id = next(iter(story["deck"]["whole_say"]))
    story["deck"]["whole_say"][topic_id] = bad
    assert htmlit_deck.check_story(story).ok
    deck = htmlit_deck.render(story, "deck.html")
    assert '<script>alert("x")</script>' not in deck
    assert [t.id for t in htmlit_deck.topics(story)] == ids_before
    assert next(t for t in htmlit_deck.topics(story) if t.id == topic_id).whole_say == bad


def test_story_markup_is_escaped_and_never_splits_a_topic():
    """Review Focus 1."""
    story = _load("pov_example.json")
    before = htmlit_deck.topic_count(story)
    ids_before = [t.id for t in htmlit_deck.topics(story)]
    bad = 'Churn <script>alert("x")</script> & </section> "quoted"'
    story["title"] = bad
    story["deck"]["title_accent"] = bad   # this one lands inside the title topic's <h1>
    assert htmlit_deck.check_story(story).ok
    deck = htmlit_deck.render(story, "deck.html")
    assert '<script>alert("x")</script>' not in deck
    assert "</section> &quot;quoted" not in deck and '</section> "quoted' not in deck
    assert html.escape(bad, quote=True) in deck          # it arrives, escaped
    assert htmlit_deck.topic_count(story) == before
    assert [t.id for t in htmlit_deck.topics(story)] == ids_before
    title = next(t for t in htmlit_deck.topics(story) if t.id == "title")
    assert title.label == "Leakage: " + bad              # the headline reads back as the plain text


# --- a story inside a chat message ------------------------------------------


def test_story_in_message_reads_a_fenced_story(example_story):
    message = "Here it is:\n```json\n" + json.dumps(example_story) + "\n```"
    assert htmlit_deck.story_in_message(message) == example_story


def test_story_in_message_ignores_ordinary_text_and_other_json():
    assert htmlit_deck.story_in_message("Make me a deck about churn") is None
    assert htmlit_deck.story_in_message('{"title": "no story key"}') is None


# --- fail safe: html-it never breaks a Tellr deck ---------------------------


def test_load_quietly_turns_a_read_error_into_no_deck(monkeypatch):
    def boom(_session_id):
        raise RuntimeError("database unavailable")

    monkeypatch.setattr(htmlit_deck, "load", boom)
    assert htmlit_deck.load_quietly("s1") is None


# --- POV mode: a deck with no live demo ---------------------------------------


def test_pov_story_builds_with_no_demo_material(pov_story):
    assert pov_story["mode"] == "pov"
    assert htmlit_deck.check_story(pov_story).ok
    runbook = htmlit_deck.render(pov_story, "runbook.html")
    assert "link appears after the build" not in runbook.lower()
    assert "no link yet" not in runbook.lower()


def test_story_writer_shows_the_pov_example_first():
    prompt = htmlit_deck.build_prompt({"request": "A point of view on leakage for a water utility"})
    assert prompt.index("POV MODE") < prompt.index("DEMO MODE")
