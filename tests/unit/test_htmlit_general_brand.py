# ruff: noqa: F811, N812 — fixtures are imported, then requested by name; htmlit_general is G.
"""Task 9b: the look on general decks, the logo slot and the default look (ruling R-look).

What is pinned here (brief ``task-9b-brief.md``, ruling R-look, correction 14):

* ``apply_brand`` swaps the kit's ``GENERAL_LOGO_SLOT`` (``<span class="tellr-logo-slot" hidden></span>``, on the
  general title and end topics only) for the look's ``<img class="lockup">``, in the slot's own place, exactly as it
  swaps html-it's ``_LOCKUP`` on a preset deck. With no logo, or no look, the slot stays and stays hidden.
* ``branded`` (R-look): a general story with no ``deck.look``, on an install not marked ``databricks_install``, wears
  the org default design system (``is_default`` and ``is_active``, lowest id) when that is not the html-it row. It
  never writes ``deck.look``. A marked install, an html-it default, an inactive default or no default leaves the deck
  unbranded; a story's own ``deck.look`` wins over the default. A preset story with no look touches no database.
* ``branded`` swallows every exception, so each test asserts the presence of the block and the logo (or the exact
  output), never "no error".

Session patching (correction 14): ``branded`` imports ``get_db_session`` from ``src.core.database`` inside the
function, so the recorder patches that module attribute (and ``src.core.settings_db``'s own imported name, so a
second session opened through the settings helper is recorded too).
"""
from __future__ import annotations

import copy
import json
import pathlib
import re
from html.parser import HTMLParser

import pytest

from src.services import htmlit_deck
from src.services import htmlit_general as G
from tests.unit.conftest_design_system import png_bytes
from tests.unit.test_generation_rollback import (  # noqa: F401  (fixtures)
    _no_request_id_in_context,
    env,
)
from tests.unit.test_htmlit_brand import (
    BRIEF_TOKENS,
    DEMO,
    LOCKUP,
    OPENING,
    _asset,
    _brand_css,
    _brand_module,
    _brand_of,
    _light,
    _look,
    _make_ds,
    _update_ds,
    _with,
)

HERE = pathlib.Path(__file__).parent
GENERAL = json.loads((HERE / "fixtures" / "htmlit_general" / "example_story.json").read_text(encoding="utf-8"))

SLOT = '<span class="tellr-logo-slot" hidden></span>'
LOGO_KINDS = ("title", "end")

# A second palette, so "the look wins over the default" can tell the two apart.
OTHER_TOKENS = [("brand-primary", "#AA1100"), ("text-primary", "#101010")]


# ---------------------------------------------------------------------------
# Fixtures and helpers
# ---------------------------------------------------------------------------
@pytest.fixture(autouse=True)
def _fresh_caches():
    htmlit_deck.clear_build_cache()
    _brand_module().clear_brand_cache()
    yield
    htmlit_deck.clear_build_cache()
    _brand_module().clear_brand_cache()


_DECKS: dict = {}


def _general_deck() -> str:
    """The general example story's unbranded built deck."""
    if "general" not in _DECKS:
        _DECKS["general"] = htmlit_deck.render(GENERAL, "deck.html")
    return _DECKS["general"]


def _preset_deck() -> str:
    if "preset" not in _DECKS:
        _DECKS["preset"] = htmlit_deck.render(DEMO, "deck.html")
    return _DECKS["preset"]


def _mark_install(env, value=True):
    from src.database.models.workspace_setting import WorkspaceSetting
    from src.services import workspace_settings as ws

    db = env.factory()
    try:
        db.add(WorkspaceSetting(key=ws.DATABRICKS_INSTALL_KEY, value=value, updated_by="deploy"))
        db.commit()
    finally:
        db.close()


def _htmlit_row(env) -> int:
    ds_id = htmlit_deck.htmlit_design_system_id()
    assert ds_id is not None, "the rollback env seeds the html-it row"
    return ds_id


def _customer_default(env, *, tokens=BRIEF_TOKENS, assets=(), name=None) -> int:
    """An active customer design system made the org default; the html-it row is not a default."""
    _update_ds(env, _htmlit_row(env), is_default=False)
    ds_id = _make_ds(env, tokens=tokens, assets=assets, name=name)
    _update_ds(env, ds_id, is_default=True)
    return ds_id


def _recorder(monkeypatch):
    """Patch ``get_db_session`` (``src.core.database`` and settings_db's own name) with a recorder that appends to
    a list and returns the real session. A raising patch would be swallowed by ``branded``'s ``try``."""
    import src.core.database as database
    import src.core.settings_db as settings_db

    calls: list = []
    real = database.get_db_session

    def _record(*args, **kwargs):
        calls.append("get_db_session")
        return real(*args, **kwargs)

    monkeypatch.setattr("src.core.database.get_db_session", _record)
    monkeypatch.setattr(settings_db, "get_db_session", _record)
    return calls


class _RecordingDb:
    """A caller's session that records every attribute read, then hands back the real session's attribute."""

    def __init__(self, real):
        self._real, self.reads = real, []

    def __getattr__(self, name):
        self.reads.append(name)
        return getattr(self._real, name)


_VOID = frozenset("area base br col embed hr img input link meta source track wbr".split())


class _Node:
    __slots__ = ("tag", "attrs", "children")

    def __init__(self, tag, attrs):
        self.tag, self.attrs, self.children = tag, attrs, []


class _Tree(HTMLParser):
    """Elements only, nested as the markup nests them (void and self-closed elements never open)."""

    def __init__(self, html: str):
        super().__init__(convert_charrefs=True)
        self.root = _Node("#root", {})
        self._stack = [self.root]
        self.feed(html)
        self.close()

    def handle_starttag(self, tag, attrs):
        node = _Node(tag, dict(attrs))
        self._stack[-1].children.append(node)
        if tag not in _VOID:
            self._stack.append(node)

    def handle_startendtag(self, tag, attrs):
        self._stack[-1].children.append(_Node(tag, dict(attrs)))

    def handle_endtag(self, tag):
        if any(n.tag == tag for n in self._stack[1:]):
            while self._stack[-1].tag != tag:
                self._stack.pop()
            self._stack.pop()


def _walk(node, path=()):
    yield path, node
    for i, child in enumerate(node.children):
        yield from _walk(child, path + (i,))


def _classes(node) -> set:
    return set((node.attrs.get("class") or "").split())


def _is_slot(node) -> bool:
    return node.tag == "span" and "tellr-logo-slot" in _classes(node)


def _is_logo(node) -> bool:
    return node.tag == "img" and "lockup" in _classes(node)


def _sections(html: str) -> dict:
    """``data-slide-id`` -> (``data-topic-kind``, section node), in deck order."""
    out = {}
    for _, node in _walk(_Tree(html).root):
        if node.tag == "section" and node.attrs.get("data-slide-id"):
            out[node.attrs["data-slide-id"]] = (node.attrs.get("data-topic-kind"), node)
    return out


def _paths(section, pred) -> list:
    """Where, as child indices from the section, every element matching *pred* sits."""
    return [path for path, node in _walk(section) if node is not section and pred(node)]


def _hidden_on_path(section, path) -> bool:
    """Is the element at *path*, or any ancestor up to the section, ``hidden``?"""
    node = section
    for i in path:
        node = node.children[i]
        if "hidden" in node.attrs:
            return True
    return False


def _all_logos(html: str) -> list:
    return [node for _, node in _walk(_Tree(html).root) if _is_logo(node)]


_IMG = re.compile(r'<img class="lockup"[^>]*>')


def _unswapped(out: str) -> str:
    """*out* with every logo ``<img>`` put back as the slot and the brand block dropped."""
    restored = _IMG.sub(SLOT, out)
    return restored.replace(OPENING + _brand_css(out) + "</style>", "")


def _assert_logo_in_the_slot_s_place(plain: str, out: str, *, name: str, src: str):
    """The behavioural check for acceptance test 1, section by section."""
    before, after = _sections(plain), _sections(out)
    assert list(before) == list(after), "branding never adds, drops or reorders a topic"
    logo_topics = [sid for sid, (kind, _) in before.items() if kind in LOGO_KINDS]
    assert len(logo_topics) == 2, "the fixture has one title and one end topic"
    for sid, (kind, plain_sec) in before.items():
        sec = after[sid][1]
        if kind in LOGO_KINDS:
            slot_paths = _paths(plain_sec, _is_slot)
            assert len(slot_paths) == 1, f"the unbranded {kind} topic carries one slot"
            assert _paths(sec, _is_slot) == [], f"the {kind} topic's slot is gone"
            assert _paths(sec, _is_logo) == slot_paths, f"the {kind} topic's logo sits where its slot was"
            assert not _hidden_on_path(sec, slot_paths[0]), "the logo is visible"
            (img,) = [n for p, n in _walk(sec) if p == slot_paths[0]]
            assert img.attrs.get("src") == src
            assert img.attrs.get("alt") == name
        else:
            assert _paths(sec, _is_logo) == [], f"no logo on the {kind} topic {sid!r}"
            assert _paths(sec, _is_slot) == []
    # Nowhere else in the document either: exactly one logo per title and end topic.
    assert len(_all_logos(out)) == len(logo_topics)


# ---------------------------------------------------------------------------
# 0. The fixture is what the tests assume
# ---------------------------------------------------------------------------
def test_0_the_general_fixture_has_the_slot_on_title_and_end_only():
    assert G.is_general(GENERAL) and htmlit_deck.look_id(GENERAL) is None
    kit = htmlit_deck.kit()["deck"]
    assert kit.GENERAL_LOGO_SLOT == SLOT, "the tests spell the kit's one slot"
    deck = _general_deck()
    assert deck.count(SLOT) == 2
    assert LOCKUP not in deck, "a general deck carries no html-it lockup"
    for sid, (kind, sec) in _sections(deck).items():
        assert len(_paths(sec, _is_slot)) == (1 if kind in LOGO_KINDS else 0), sid
    assert {kind for kind, _ in _sections(deck).values()} - set(LOGO_KINDS), "the deck has content topics too"


# ---------------------------------------------------------------------------
# 1. The logo slot
# ---------------------------------------------------------------------------
def test_1_apply_brand_puts_the_logo_on_the_general_title_and_end_in_the_slot_s_place(env):
    logo = png_bytes()
    name = 'Acme & "Co"'
    ds_id = _make_ds(env, name=name, tokens=BRIEF_TOKENS, assets=[_asset("logo", "logo.png", "image/png", logo)])
    brand = _brand_of(env, ds_id)
    assert brand is not None and brand.logo_data_url
    plain = _general_deck()
    out = _brand_module().apply_brand(plain, brand)
    _assert_logo_in_the_slot_s_place(plain, out, name=name, src=brand.logo_data_url)
    # Nothing else changed: put the slots back, drop the block, and it is the unbranded deck.
    assert _unswapped(out) == plain


def test_1_branded_with_a_look_puts_the_logo_on_the_general_title_and_end(env):
    logo = png_bytes(6, 6)
    ds_id = _make_ds(env, name="Acme", tokens=BRIEF_TOKENS, assets=[_asset("logo", "l.png", "image/png", logo)])
    brand = _brand_of(env, ds_id)
    plain = _general_deck()
    story = _with(GENERAL, look=_look(ds_id))
    out = htmlit_deck.branded(story, plain)
    assert OPENING in out
    _assert_logo_in_the_slot_s_place(plain, out, name="Acme", src=brand.logo_data_url)
    db = env.factory()
    try:
        assert htmlit_deck.branded(story, plain, db=db) == out
    finally:
        db.close()


def test_1_the_logo_reaches_the_title_and_end_topic_previews(env):
    ds_id = _make_ds(env, name="Acme", tokens=BRIEF_TOKENS,
                     assets=[_asset("logo", "l.png", "image/png", png_bytes())])
    story = _with(GENERAL, look=_look(ds_id))
    kinds = {sid: kind for sid, (kind, _) in _sections(_general_deck()).items()}
    for sid, kind in kinds.items():
        page = htmlit_deck.topic_preview(story, sid)
        sec = _sections(page)[sid][1]
        assert len(_paths(sec, _is_logo)) == (1 if kind in LOGO_KINDS else 0), sid


def test_1_a_look_with_no_logo_leaves_the_slot_hidden(env):
    ds_id = _make_ds(env, tokens=BRIEF_TOKENS)
    out = htmlit_deck.branded(_with(GENERAL, look=_look(ds_id)), _general_deck())
    assert OPENING in out, "positive control: the look's colours arrive"
    assert out.count(SLOT) == 2 and _all_logos(out) == []


def test_1_without_a_look_the_general_deck_shows_no_logo(env):
    """A guard: with no look and no customer default, the slot stays, hidden, and no logo shows."""
    plain = _general_deck()
    assert _all_logos(plain) == []
    out = htmlit_deck.branded(GENERAL, plain)
    assert out == plain
    for sid, (kind, sec) in _sections(out).items():
        for path in _paths(sec, _is_slot):
            assert _hidden_on_path(sec, path), f"the slot on {sid!r} stays hidden"


def test_1_the_preset_lockup_swap_still_works(env):
    logo = png_bytes()
    ds_id = _make_ds(env, name="Acme", tokens=BRIEF_TOKENS, assets=[_asset("logo", "l.png", "image/png", logo)])
    plain = _preset_deck()
    assert plain.count(LOCKUP) == 2 and SLOT not in plain
    out = htmlit_deck.branded(_with(DEMO, look=_look(ds_id)), plain)
    assert out.count(LOCKUP) == 0
    assert len(_all_logos(out)) == 2
    assert out == _brand_module().apply_brand(plain, _brand_of(env, ds_id))


# ---------------------------------------------------------------------------
# 2. The default look on an unmarked install
# ---------------------------------------------------------------------------
def test_2_a_general_story_with_no_look_wears_the_org_default_through_its_own_session(env, monkeypatch):
    ds_id = _customer_default(env)
    story = copy.deepcopy(GENERAL)
    before = copy.deepcopy(story)
    plain = _general_deck()
    calls = _recorder(monkeypatch)
    out = htmlit_deck.branded(story, plain)
    assert OPENING in out, "the org default's style block is on the deck"
    light = _light(_brand_css(out))
    assert light["--accent"] == "#0055AA"
    assert light["--ink"] == "#222222"
    assert light["--paper"] == "#FAFAFA"
    assert light["--bg"] == "#F0F0F0"
    assert out == _brand_module().apply_brand(plain, _brand_of(env, ds_id)), "exactly the default's look"
    assert len(calls) == 1, "the default is read in the one session branded opens"
    # The stored story is unchanged: the fallback never writes deck.look.
    assert story == before
    assert "look" not in story.get("deck", {})
    assert htmlit_deck.look_id(story) is None


def test_2_with_the_caller_s_db_the_default_is_read_on_that_session(env, monkeypatch):
    ds_id = _customer_default(env)
    story = copy.deepcopy(GENERAL)
    before = copy.deepcopy(story)
    plain = _general_deck()
    calls = _recorder(monkeypatch)
    db = env.factory()
    try:
        out = htmlit_deck.branded(story, plain, db=db)
    finally:
        db.close()
    assert OPENING in out
    assert _light(_brand_css(out))["--accent"] == "#0055AA"
    assert out == _brand_module().apply_brand(plain, _brand_of(env, ds_id))
    assert calls == [], "no second session is opened"
    assert story == before and "look" not in story.get("deck", {})


def test_2_the_default_s_logo_lands_in_the_general_slot(env):
    ds_id = _customer_default(env, name="Acme default", assets=[_asset("logo", "l.png", "image/png", png_bytes())])
    plain = _general_deck()
    out = htmlit_deck.branded(copy.deepcopy(GENERAL), plain)
    _assert_logo_in_the_slot_s_place(plain, out, name="Acme default", src=_brand_of(env, ds_id).logo_data_url)


def test_2_a_general_story_with_no_deck_at_all_wears_the_default(env):
    _customer_default(env)
    story = copy.deepcopy(GENERAL)
    story.pop("deck", None)
    before = copy.deepcopy(story)
    out = htmlit_deck.branded(story, _general_deck())
    assert _light(_brand_css(out))["--accent"] == "#0055AA"
    assert story == before and "deck" not in story


def test_2_the_general_topic_preview_wears_the_default(env):
    _customer_default(env)
    page = htmlit_deck.topic_preview(copy.deepcopy(GENERAL), "options")
    assert _light(_brand_css(page))["--accent"] == "#0055AA"


def test_2_the_lowest_active_default_wins(env):
    _update_ds(env, _htmlit_row(env), is_default=False)
    off = _make_ds(env, tokens=OTHER_TOKENS)
    _update_ds(env, off, is_default=True, is_active=False)  # lowest default, but inactive: skipped
    first = _make_ds(env, tokens=BRIEF_TOKENS)
    second = _make_ds(env, tokens=[("brand-primary", "#00AA55")])
    _update_ds(env, first, is_default=True)
    _update_ds(env, second, is_default=True)
    out = htmlit_deck.branded(copy.deepcopy(GENERAL), _general_deck())
    assert _light(_brand_css(out))["--accent"] == "#0055AA"


# ---------------------------------------------------------------------------
# 3. When the default does not apply, and when the look wins
# ---------------------------------------------------------------------------
def test_3_a_marked_install_gets_no_default(env):
    """Decision 4: on a databricks_install install a general deck in html-it's own look shows the light lockup on
    its title and end slides. The customer default still does not apply."""
    _customer_default(env)
    _mark_install(env)
    plain = _general_deck()
    want = _brand_module().with_house_lockup(plain)
    out = htmlit_deck.branded(copy.deepcopy(GENERAL), plain)
    assert 'id="tellr-brand"' not in out
    assert out == want
    assert SLOT not in out and out.count(LOCKUP) == 2

    def is_lockup(node):
        return node.tag == "svg" and "lockup" in _classes(node)

    for sid, (kind, plain_sec) in _sections(plain).items():
        sec = _sections(out)[sid][1]
        want_paths = _paths(plain_sec, _is_slot) if kind in LOGO_KINDS else []
        assert _paths(sec, is_lockup) == want_paths, f"the lockup sits only in the {kind} slot ({sid!r})"
    db = env.factory()
    try:
        assert htmlit_deck.branded(copy.deepcopy(GENERAL), plain, db=db) == want
    finally:
        db.close()


@pytest.mark.parametrize("value", ["true", 1, False], ids=repr)
def test_3_a_marker_that_is_not_true_is_an_unmarked_install(env, value):
    _customer_default(env)
    _mark_install(env, value)
    out = htmlit_deck.branded(copy.deepcopy(GENERAL), _general_deck())
    assert _light(_brand_css(out))["--accent"] == "#0055AA"


def test_3_the_html_it_row_as_default_gives_no_brand(env):
    hid = _htmlit_row(env)
    _update_ds(env, hid, is_default=True)
    _make_ds(env, tokens=BRIEF_TOKENS)  # a customer row exists, but it is not the default
    plain = _general_deck()
    out = htmlit_deck.branded(copy.deepcopy(GENERAL), plain)
    assert 'id="tellr-brand"' not in out and out == plain


def test_3_an_inactive_default_gives_no_brand(env):
    ds_id = _customer_default(env)
    _update_ds(env, ds_id, is_active=False)
    plain = _general_deck()
    out = htmlit_deck.branded(copy.deepcopy(GENERAL), plain)
    assert 'id="tellr-brand"' not in out and out == plain


def test_3_no_default_gives_no_brand(env):
    _update_ds(env, _htmlit_row(env), is_default=False)
    _make_ds(env, tokens=BRIEF_TOKENS)
    plain = _general_deck()
    assert htmlit_deck.branded(copy.deepcopy(GENERAL), plain) == plain


def test_3_the_story_s_look_wins_over_the_default(env):
    default_id = _customer_default(env, tokens=OTHER_TOKENS)
    look = _make_ds(env, tokens=BRIEF_TOKENS)
    plain = _general_deck()
    out = htmlit_deck.branded(_with(GENERAL, look=_look(look)), plain)
    light = _light(_brand_css(out))
    assert light["--accent"] == "#0055AA" and light["--ink"] == "#222222"
    assert "#AA1100" not in _brand_css(out) and "#101010" not in _brand_css(out)
    assert out == _brand_module().apply_brand(plain, _brand_of(env, look))
    # Positive control: with no look, the same install wears the default's colours.
    alone = htmlit_deck.branded(copy.deepcopy(GENERAL), plain)
    assert _light(_brand_css(alone))["--accent"] == "#AA1100"
    assert alone == _brand_module().apply_brand(plain, _brand_of(env, default_id))


# ---------------------------------------------------------------------------
# 4. A preset story with no look reads no database
# ---------------------------------------------------------------------------
def test_4_a_preset_story_with_no_look_is_unchanged_and_opens_no_session(env, monkeypatch):
    _customer_default(env, assets=[_asset("logo", "l.png", "image/png", png_bytes())])
    plain = _preset_deck()
    story = copy.deepcopy(DEMO)
    before = copy.deepcopy(story)
    calls = _recorder(monkeypatch)
    assert htmlit_deck.branded(story, plain) == plain
    assert calls == [], "a preset story with no look opens no session"
    assert story == before


def test_4_a_preset_story_with_no_look_never_reads_the_caller_s_db(env, monkeypatch):
    _customer_default(env)
    plain = _preset_deck()
    calls = _recorder(monkeypatch)
    real = env.factory()
    try:
        db = _RecordingDb(real)
        assert htmlit_deck.branded(copy.deepcopy(DEMO), plain, db=db) == plain
    finally:
        real.close()
    assert db.reads == [], "the caller's session is never read"
    assert calls == []


def test_4_positive_control_the_same_install_brands_a_general_story(env, monkeypatch):
    """The install of test 4 does carry a default a general story wears: test 4's silence is the preset rule."""
    _customer_default(env)
    calls = _recorder(monkeypatch)
    out = htmlit_deck.branded(copy.deepcopy(GENERAL), _general_deck())
    assert _light(_brand_css(out))["--accent"] == "#0055AA"
    assert calls, "a general story with no look does open a session"
