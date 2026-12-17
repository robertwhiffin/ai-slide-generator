# ruff: noqa: F811 — fixtures are imported, then requested by name.
"""Task 10: a Tellr design system gives an html-it deck its look, on the server (Robert point 6, Requirement 7).

What is pinned here (brief ``task-10-brief.md``, rulings ``task-10-constraints.md``, Corrections 1, 16, 17, 18):

* ``htmlit_brand.Brand`` (frozen), ``brand_from_design_system(db, id)`` (None for a missing, inactive or html-it row;
  a 32-entry LRU keyed on ``(id, version, updated_at)``, one small query on a hit), ``apply_brand(html, brand)``,
  ``clear_brand_cache()``, ``FONT_BUDGET_BYTES == 2_000_000``.
* The colour mapping, rows R1 to R7 tried top to bottom per token, first row wins, a taken row drops the token, the
  R7-to-R1 fallback; words split at lower-to-upper humps, then lowercased, then on non-alphanumerics.
* Correction 16: light values only under ``html:not([data-theme="dark"])``, dark only ``--accent`` and ``--red`` under
  ``html[data-theme="dark"]``; no brand variable in a rule that matches a dark document; no empty rule.
* The body font (rules 1, 2, 3, list order breaks ties), ``@font-face`` per matched variant (weight, style, format,
  canonical data URL mime, several files in one ``src``), the 2,000,000-byte budget.
* The logo (kind ``logo`` then ``lockup``, ascending id, four mimes, at most 512 KB) replacing both lockups exactly.
* Review Focus 4: a value that is not a plain colour, or a family name that is not plain, never reaches the output.
* Look storage (``deck.look``, ``look_id``, ``with_look``, ``save_look``, ``PATCH /api/slides/htmlit/look``), and
  ``keep_person_edits`` / ``story_for_editing`` treating ``look`` as a person edit.
* ``htmlit_deck.branded`` and every render path: the deck, single-file and topic routes and ``export_documents`` carry
  the brand for a story with a look; the presenter, runbook and fallback page never do; the build cache never does.
* ``_htmlit_block``'s ``look``: ``{design_system_id, name}`` or None, never nulling the block.

Every new symbol is read inside each test (``_brand_module()`` or an attribute read off ``htmlit_deck``), so a missing
one fails that test, not the module's collection.
"""
from __future__ import annotations

import base64
import copy
import dataclasses
import html as _html
import importlib
import json
import logging
import pathlib
import re
from datetime import datetime, timedelta
from html.parser import HTMLParser

import pytest
from sqlalchemy import event

from src.api.services.session_manager import VersionConflictError, get_session_manager
from src.database.models.profile_contributor import PermissionLevel
from src.services import htmlit_deck
from tests.unit.conftest_design_system import gif_bytes, png_bytes
from tests.unit.test_generation_rollback import (  # noqa: F401  (fixtures)
    OWNER,
    _no_request_id_in_context,
    env,
)
from tests.unit.test_htmlit_routes import _AppClient

FIX = pathlib.Path(__file__).parent / "fixtures" / "htmlit_stories"
DEMO = json.loads((FIX / "demo_example.json").read_text())  # 10 topics
POV = json.loads((FIX / "pov_example.json").read_text())  # 9 topics


# Task 17a (contract C1): every story a turn or a Story view save stores carries its effective deck.builds. A story
# with no field builds as Medium, on big-picture and story.
MEDIUM = {"level": "medium", "topics": ["big-picture", "story"]}


def _medium(story: dict) -> dict:
    """*story* as it is stored after a turn or a Story view save: with exactly the Medium default deck.builds."""
    out = copy.deepcopy(story)
    out.setdefault("deck", {})["builds"] = copy.deepcopy(MEDIUM)
    return out


LOOK_URL = "/api/slides/htmlit/look"
STORY_URL = "/api/slides/htmlit/story"
MAKER = "maker@example.com"

LOCKUP = '<svg class="lockup" role="img" aria-label="Databricks"><use href="#db-lockup"/></svg>'
LOCKUP_USE = '<use href="#db-lockup"/>'
OPENING = '<style id="tellr-brand">'
LIGHT_SEL = 'html:not([data-theme="dark"])'
DARK_SEL = 'html[data-theme="dark"]'
BODY_SEL = "html,body"

# The kit variables each row sets (the brief's table).
R1 = ("--accent-ink", "--accent-fill")
R2 = ("--line", "--line-strong")
R3 = ("--muted", "--ink-2")
R4 = ("--bg",)
R5 = ("--paper",)
R6 = ("--ink", "--navy", "--logo-word")
R7 = ("--accent", "--red", "--chart-1", "--logo-mark")
ALL_BRAND_VARS = frozenset(R1 + R2 + R3 + R4 + R5 + R6 + R7)

MY_LINES = {"title/settled": "Mine.", "close/notes": "Also mine."}


# ---------------------------------------------------------------------------
# Fixtures and helpers
# ---------------------------------------------------------------------------
def _brand_module():
    """``src.services.htmlit_brand``, imported per test so a missing module fails that test only."""
    return importlib.import_module("src.services.htmlit_brand")


def _clear_brand_cache():
    try:
        mod = importlib.import_module("src.services.htmlit_brand")
    except ImportError:
        return
    clear = getattr(mod, "clear_brand_cache", None)
    if clear is not None:
        clear()


@pytest.fixture(autouse=True)
def _fresh_caches():
    htmlit_deck.clear_build_cache()
    _clear_brand_cache()
    yield
    htmlit_deck.clear_build_cache()
    _clear_brand_cache()


@pytest.fixture
def app_client(env, monkeypatch):  # noqa: F811
    app = _AppClient(env, monkeypatch)
    # The look route lives in slides.py, beside the layout route, so the permission check is slides.py's own name.
    import src.api.routes.sessions as sessions_routes

    monkeypatch.setattr(
        "src.api.routes.slides._check_deck_permission_for_session", sessions_routes._check_deck_permission_for_session
    )
    yield app


_GROUPS = ("core", "ink", "brand colours")  # every group counts; the group is never read
_names = iter(range(10**6))


def _make_ds(env, *, name=None, tokens=(), assets=(), fonts=None, is_active=True, created_by=MAKER) -> int:
    """A design system row with its tokens (ascending id in list order) and assets, made with the ORM in the
    rollback ``env`` database the html-it route tests use."""
    from src.database.models.design_system import DesignSystem, DesignSystemAsset, DesignSystemToken

    db = env.factory()
    try:
        ds = DesignSystem(
            name=name if name is not None else f"Acme brand {next(_names)}",
            created_by=created_by,
            is_active=is_active,
            version=1,
            font_mapping_json=fonts,
        )
        db.add(ds)
        db.flush()
        for i, (token_name, value) in enumerate(tokens):
            db.add(DesignSystemToken(design_system_id=ds.id, group=_GROUPS[i % len(_GROUPS)],
                                     name=token_name, value=value))
            db.flush()
        for a in assets:
            db.add(DesignSystemAsset(design_system_id=ds.id, kind=a["kind"], filename=a["filename"],
                                     mime=a["mime"], data=a["data"], size_bytes=len(a["data"])))
            db.flush()
        db.commit()
        return ds.id
    finally:
        db.close()


def _asset(kind, filename, mime, data):
    return {"kind": kind, "filename": filename, "mime": mime, "data": data}


def _set_token(env, ds_id, token_name, value):
    """Edit a token row directly; the design-system row (its version and updated_at) is not touched."""
    from src.database.models.design_system import DesignSystemToken

    db = env.factory()
    try:
        n = (db.query(DesignSystemToken)
             .filter(DesignSystemToken.design_system_id == ds_id, DesignSystemToken.name == token_name)
             .update({"value": value}, synchronize_session=False))
        assert n == 1
        db.commit()
    finally:
        db.close()


def _update_ds(env, ds_id, **values):
    from src.database.models.design_system import DesignSystem

    db = env.factory()
    try:
        row = db.query(DesignSystem).filter(DesignSystem.id == ds_id).one()
        for k, v in values.items():
            setattr(row, k, v)
        db.commit()
    finally:
        db.close()


def _bump(env, ds_id):
    from src.database.models.design_system import DesignSystem

    db = env.factory()
    try:
        row = db.query(DesignSystem).filter(DesignSystem.id == ds_id).one()
        row.version = row.version + 1
        db.commit()
    finally:
        db.close()


def _delete_ds(env, ds_id):
    from src.database.models.design_system import DesignSystem

    db = env.factory()
    try:
        db.delete(db.query(DesignSystem).filter(DesignSystem.id == ds_id).one())
        db.commit()
    finally:
        db.close()


def _brand_of(env, ds_id):
    db = env.factory()
    try:
        return _brand_module().brand_from_design_system(db, ds_id)
    finally:
        db.close()


def _brand(env, **kw):
    """The ``Brand`` of a new design system made from these tokens, assets and fonts."""
    ds_id = _make_ds(env, **kw)
    brand = _brand_of(env, ds_id)
    assert brand is not None
    return brand


def _with(story: dict, **deck_keys) -> dict:
    out = copy.deepcopy(story)
    out.setdefault("deck", {}).update(copy.deepcopy(deck_keys))
    return out


def _without_deck(story: dict) -> dict:
    out = copy.deepcopy(story)
    out.pop("deck", None)
    return out


def _look(ds_id) -> dict:
    return {"design_system_id": ds_id}


_DECK = {}


def _deck() -> str:
    """The demo story's unbranded built deck."""
    if "deck" not in _DECK:
        _DECK["deck"] = htmlit_deck.render(DEMO, "deck.html")
    return _DECK["deck"]


# --- reading the style block back --------------------------------------------------------------------------------
_RULE = re.compile(r"([^{}]+)\{([^{}]*)\}")


def _brand_css(html: str) -> str:
    """The text of the one ``<style id="tellr-brand">`` block."""
    assert html.count('id="tellr-brand"') == 1, "exactly one brand style block"
    assert html.count(OPENING) == 1
    start = html.index(OPENING) + len(OPENING)
    end = html.index("</style>", start)
    return html[start:end]


def _split_decls(body: str) -> list:
    """``prop: value`` pairs split on ``;`` outside quotes and parentheses (a data URL holds ``;base64,``)."""
    out, cur, depth, quote = [], [], 0, None
    for ch in body:
        if quote:
            cur.append(ch)
            if ch == quote:
                quote = None
            continue
        if ch in "\"'":
            quote = ch
        elif ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        elif ch == ";" and depth == 0:
            out.append("".join(cur))
            cur = []
            continue
        cur.append(ch)
    out.append("".join(cur))
    pairs = []
    for decl in out:
        if not decl.strip():
            continue
        assert ":" in decl, f"not a declaration: {decl!r}"
        prop, value = decl.split(":", 1)
        value = re.sub(r"\s*!important\s*$", "", value.strip())
        pairs.append((prop.strip(), value))
    return pairs


def _norm_sel(selector: str) -> str:
    sel = " ".join(selector.split()).replace("'", '"')
    return re.sub(r"\s*,\s*", ",", sel)


def _rules(css: str) -> list:
    """``[(selector, [(prop, value), ...]), ...]``; asserts nothing stands outside a rule."""
    rules, last = [], 0
    for m in _RULE.finditer(css):
        assert css[last:m.start()].strip() == "", f"text outside a rule: {css[last:m.start()]!r}"
        rules.append((_norm_sel(m.group(1)), _split_decls(m.group(2))))
        last = m.end()
    assert css[last:].strip() == "", f"text outside a rule: {css[last:]!r}"
    return rules


def _var_map(css: str) -> dict:
    """selector -> {prop: value} for every rule that is not ``@font-face``."""
    out: dict = {}
    for sel, decls in _rules(css):
        if sel == "@font-face":
            continue
        out.setdefault(sel, {}).update(dict(decls))
    return out


def _light(css: str) -> dict:
    return _var_map(css).get(LIGHT_SEL, {})


def _dark(css: str) -> dict:
    return _var_map(css).get(DARK_SEL, {})


def _faces(css: str) -> list:
    return [dict(decls) for sel, decls in _rules(css) if sel == "@font-face"]


def _assert_dark_keeps_html_it_s_palette(css: str):
    """Correction 16: dark names only ``--accent`` and ``--red``; no brand variable in a rule that matches dark."""
    for sel, decls in _rules(css):
        props = [p for p, _ in decls]
        assert all(props), "no empty property"
        assert decls, f"an empty rule was written: {sel!r}"
        if sel == "@font-face":
            continue
        custom = [p for p in props if p.startswith("--")]
        if sel == DARK_SEL:
            assert set(props) <= {"--accent", "--red"}, props
        elif custom:
            assert sel == LIGHT_SEL, f"a brand variable in a rule that can match dark: {sel!r} {custom}"
        assert ":root" not in sel
        if sel == BODY_SEL:
            assert props == ["font-family"], props


def _css_for(env, **kw) -> str:
    brand = _brand(env, **kw)
    out = _brand_module().apply_brand(_deck(), brand)
    css = _brand_css(out)
    _assert_dark_keeps_html_it_s_palette(css)
    return css


def _vars(value, *rows) -> dict:
    return {v: value for row in rows for v in row}


# --- reading the document back -------------------------------------------------------------------------------------
class _Doc(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.scripts, self.styles, self.imgs = [], [], []
        self._in = None

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self._in = (tag, dict(attrs), [])
        elif tag == "img":
            self.imgs.append(dict(attrs))

    def handle_startendtag(self, tag, attrs):
        if tag == "img":
            self.imgs.append(dict(attrs))

    def handle_data(self, data):
        if self._in:
            self._in[2].append(data)

    def handle_endtag(self, tag):
        if self._in and tag == self._in[0]:
            kind, attrs, data = self._in
            (self.scripts if kind == "script" else self.styles).append((attrs, "".join(data)))
            self._in = None


def _doc(html: str) -> _Doc:
    d = _Doc()
    d.feed(html)
    d.close()
    return d


def _data_url(mime: str, data: bytes) -> str:
    return f"data:{mime};base64,{base64.b64encode(data).decode('ascii')}"


# ---------------------------------------------------------------------------
# The module's shape
# ---------------------------------------------------------------------------
def test_brand_is_a_frozen_dataclass_with_the_brief_s_fields():
    mod = _brand_module()
    assert dataclasses.is_dataclass(mod.Brand)
    assert [f.name for f in dataclasses.fields(mod.Brand)] == [
        "design_system_id", "name", "light", "accent_dark", "font_family", "font_faces", "logo_data_url",
        "logo_tone", "ground", "on_ground", "ground_tone"]
    b = mod.Brand(design_system_id=1, name="Acme", light={}, accent_dark=None, font_family=None, font_faces=(),
                  logo_data_url=None)
    with pytest.raises(dataclasses.FrozenInstanceError):
        b.name = "Other"


def test_the_font_budget_is_two_million_bytes():
    assert _brand_module().FONT_BUDGET_BYTES == 2_000_000


def test_htmlit_deck_does_not_import_htmlit_brand_at_module_top():
    """Correction 17: ``htmlit_brand`` is imported inside ``branded``, so neither module imports the other at load."""
    import ast

    tree = ast.parse(pathlib.Path(htmlit_deck.__file__).read_text(encoding="utf-8"))
    top = [n for n in tree.body if isinstance(n, (ast.Import, ast.ImportFrom))]
    names = [a.name for n in top for a in n.names] + [n.module or "" for n in top if isinstance(n, ast.ImportFrom)]
    assert not any("htmlit_brand" in name for name in names)
    assert callable(htmlit_deck.branded)


# ---------------------------------------------------------------------------
# brand_from_design_system: which rows give a brand
# ---------------------------------------------------------------------------
def test_an_active_design_system_gives_its_brand(env):
    ds_id = _make_ds(env, name="Acme Corp", tokens=[("brand-primary", "#0055AA")])
    brand = _brand_of(env, ds_id)
    assert isinstance(brand, _brand_module().Brand)
    assert brand.design_system_id == ds_id and brand.name == "Acme Corp"


def test_a_missing_inactive_or_html_it_design_system_gives_none(env):
    assert _brand_of(env, 987654) is None
    inactive = _make_ds(env, tokens=[("brand-primary", "#0055AA")], is_active=False)
    assert _brand_of(env, inactive) is None
    htmlit_id = htmlit_deck.htmlit_design_system_id()
    assert htmlit_id is not None, "the migrations seed the built-in html-it design system"
    assert _brand_of(env, htmlit_id) is None
    # Any row made by html-it's own identity is never a look, even a new one.
    own = _make_ds(env, tokens=[("brand-primary", "#0055AA")], created_by=htmlit_deck.CREATED_BY)
    assert _brand_of(env, own) is None
    # Positive control: the same tokens on an ordinary row give a brand.
    assert _brand_of(env, _make_ds(env, tokens=[("brand-primary", "#0055AA")])) is not None


# ---------------------------------------------------------------------------
# The colour mapping
# ---------------------------------------------------------------------------
BRIEF_TOKENS = [
    ("brand-primary", "#0055AA"),
    ("text-primary", "#222222"),
    ("surface", "#FAFAFA"),
    ("page-background", "#F0F0F0"),
    ("border-subtle", "#DDDDDD"),
    ("text-secondary", "#666666"),
    ("primary", "#FF0000"),  # R7 already taken: dropped
]


def test_the_brief_s_tokens_map_exactly_with_the_accent_ink_fallback(env):
    brand = _brand(env, tokens=BRIEF_TOKENS)
    css = _brand_css(_brand_module().apply_brand(_deck(), brand))
    _assert_dark_keeps_html_it_s_palette(css)
    expected = {
        **_vars("#0055AA", R7),        # brand-primary: R7
        **_vars("#222222", R6),        # text-primary: R6 comes before R7, so not on --accent
        **_vars("#FAFAFA", R5),        # surface
        **_vars("#F0F0F0", R4),        # page-background
        **_vars("#DDDDDD", R2),        # border-subtle: R2 comes before R3, so not on --muted
        **_vars("#666666", R3),        # text-secondary: R3 comes before R6
        **_vars("#0055AA", R1),        # R1 unset, R7 set: the fallback
    }
    assert _light(css) == expected
    assert _dark(css) == {"--accent": "#0055AA", "--red": "#0055AA"}
    assert "#FF0000" not in css, "the second R7 token is dropped"
    assert brand.light == expected
    assert brand.accent_dark == "#0055AA"


def test_primary_dark_sets_the_accent_ink_on_its_own(env):
    """The split case: ``primary-dark`` meets R1 (``primary`` and ``dark``), so it sets the accent ink and never the
    accent; with no R7 there is no fallback and no dark rule."""
    css = _css_for(env, tokens=[("primary-dark", "#003366")])
    assert _light(css) == _vars("#003366", R1)
    assert DARK_SEL not in _var_map(css)


@pytest.mark.parametrize("order", ["ink-first", "accent-first"])
def test_primary_dark_beats_the_fallback_beside_an_accent(env, order):
    tokens = [("brand-primary", "#0055AA"), ("primary-dark", "#003366")]
    if order == "ink-first":
        tokens.reverse()
    css = _css_for(env, tokens=tokens)
    assert _light(css) == {**_vars("#0055AA", R7), **_vars("#003366", R1)}
    assert _dark(css) == {"--accent": "#0055AA", "--red": "#0055AA"}


def test_camel_case_text_primary_maps_like_text_primary(env):
    camel = _css_for(env, tokens=[("textPrimary", "#123456")])
    kebab = _css_for(env, tokens=[("text-primary", "#123456")])
    assert _light(camel) == _light(kebab) == _vars("#123456", R6)
    assert DARK_SEL not in _var_map(camel)


# (token name, the rows it sets). Words: split at lower-to-upper humps, lowercase, split on non-alphanumerics.
WORD_CASES = [
    ("textPrimary", (R6,)),
    ("text_primary", (R6,)),
    ("TEXT-PRIMARY", (R6,)),
    ("text primary", (R6,)),
    ("brandPrimaryDark", (R1,)),
    ("accent.ink", (R1,)),
    ("brand-dark-bg", (R1,)),          # R1 before R4
    ("BG", (R4,)),
    ("canvas", (R4,)),
    ("fgColor", (R6,)),
    ("headingColor", (R6,)),
    ("foreground", (R6,)),
    ("color/border", (R2,)),
    ("outline", (R2,)),
    ("divider-strong", (R2,)),
    ("border-primary", (R2,)),         # R2 before R7
    ("surfaceCard", (R5,)),
    ("panel", (R5,)),
    ("tertiary", (R3,)),
    ("text-muted", (R3,)),             # R3 before R6
    ("accent", (R7, R1)),              # R7, and R1 by fallback
    ("primary", (R7, R1)),
    ("--brand", (R7, R1)),
    ("textprimary", ()),               # one word: neither text nor primary
    ("inkwell", ()),
    ("subtext", ()),
    ("backgrounds", ()),
    ("brandish", ()),
    ("spacing-4", ()),
    ("fs-24", ()),
    ("shadow-lg", ()),
]


@pytest.mark.parametrize("name, rows", WORD_CASES, ids=[c[0] for c in WORD_CASES])
def test_a_token_s_words_pick_its_row(env, name, rows):
    css = _css_for(env, tokens=[(name, "#13579B")])
    assert _light(css) == _vars("#13579B", *rows)
    if R7 in rows:
        assert _dark(css) == {"--accent": "#13579B", "--red": "#13579B"}
    else:
        assert DARK_SEL not in _var_map(css)


@pytest.mark.parametrize("name, value", [("spacing-4", "16px"), ("fs-24", "24px"), ("spacing-4", "#123456"),
                                         ("fs-24", "#123456")])
def test_spacing_and_type_scale_tokens_map_to_nothing(env, name, value):
    ds_id = _make_ds(env, tokens=[(name, value)])
    brand = _brand_of(env, ds_id)
    out = _brand_module().apply_brand(_deck(), brand)
    css = _brand_css(out)
    assert _rules(css) == [], "a brand that maps nothing writes an empty block and no empty rule"
    assert brand.light == {} and brand.accent_dark is None


def test_a_brand_that_maps_nothing_still_gets_its_block_once_just_before_head_end(env):
    brand = _brand(env)
    deck = _deck()
    out = _brand_module().apply_brand(deck, brand)
    at = deck.index("</head>")
    assert out == deck[:at] + '<style id="tellr-brand"></style>' + deck[at:]


def test_the_first_row_wins_and_a_taken_row_drops_the_later_token(env):
    css = _css_for(env, tokens=[("text-primary", "#111111"), ("heading", "#222222"), ("foreground", "#333333")])
    assert _light(css) == _vars("#111111", R6)


def test_a_token_whose_first_row_is_taken_is_not_tried_on_a_later_row(env):
    """``card-primary`` meets R5 first (``card``); R5 is taken, so it is dropped and never sets R7."""
    css = _css_for(env, tokens=[("surface", "#AAAAAA"), ("card-primary", "#BBBBBB")])
    assert _light(css) == _vars("#AAAAAA", R5)
    assert DARK_SEL not in _var_map(css)
    assert "#BBBBBB" not in css


def test_a_non_colour_token_never_takes_its_row(env):
    """A token whose value is not a plain colour is dropped before the rows, so a later token gets the row."""
    css = _css_for(env, tokens=[("brand-primary", "16px"), ("accent", "#00AA00"), ("text", "bold"),
                                ("heading", "#101010")])
    assert _light(css) == {**_vars("#00AA00", R7, R1), **_vars("#101010", R6)}


def test_tokens_are_taken_in_ascending_id_order(env):
    """Two R6 tokens: the one made first wins, whatever its name sorts as."""
    css = _css_for(env, tokens=[("z-text", "#000001"), ("a-text", "#000002")])
    assert _light(css) == _vars("#000001", R6)


ACCEPTED_COLOURS = [
    ("#abc", "#abc"), ("#ABCDEF", "#ABCDEF"), ("#abcd", "#abcd"), ("#AABBCCDD", "#AABBCCDD"),
    ("rgb(1, 2, 3)", "rgb(1, 2, 3)"), ("rgba(1,2,3,0.5)", "rgba(1,2,3,0.5)"),
    ("hsl(120, 50%, 50%)", "hsl(120, 50%, 50%)"), ("hsla(120 50% 50% / .5)", "hsla(120 50% 50% / .5)"),
    ("  #abc\t", "#abc"), ("\n rgb(10,20,30) ", "rgb(10,20,30)"),
]


@pytest.mark.parametrize("value, written", ACCEPTED_COLOURS, ids=[c[0].strip() for c in ACCEPTED_COLOURS])
def test_a_plain_colour_is_written_stripped(env, value, written):
    css = _css_for(env, tokens=[("text", value)])
    assert _light(css) == _vars(written, R6)


REFUSED_COLOURS = [
    "#ab", "#abcdefabc", "#ggg", "abc", "red", "transparent", "var(--x)", "currentColor", "",
    "rgb(1,2,3);", "rgb(1,2,3)}", "rgb(a,b,c)", "rgb()", "url(x)", "expression(1)", "#fff;}", "#fff</style>",
    "rgb(1,2,3) url(x)", "#fff\n#000", "#fff !important", "rgb(1,2,3", "linear-gradient(#fff,#000)",
]


@pytest.mark.parametrize("value", REFUSED_COLOURS)
def test_a_value_that_is_not_a_plain_colour_is_dropped(env, value):
    css = _css_for(env, tokens=[("text", value), ("brand", "#0A0B0C")])
    assert _light(css) == _vars("#0A0B0C", R7, R1), "the bad token sets nothing; the good one still maps"


# ---------------------------------------------------------------------------
# Review Focus 4: brand text never breaks out of the style block
# ---------------------------------------------------------------------------
EVIL_VALUES = [
    "red;} body{display:none",
    "#fff</style><script>alert(1)</script>",
    "url(x)",
    "expression(1)",
    "#fff;}body{display:none}",
    "rgb(1,2,3);background:url(x)",
    "#abc expression(1)",
    "#fff\n}",
    "#fff<",
]
EVIL_PIECES = ["display:none", "</style><script>", "alert(1)", "url(x)", "expression(", "background:url"]


def test_evil_values_never_reach_the_output_and_the_document_keeps_every_script(env):
    tokens = [(f"text-{i}" if i else "text", v) for i, v in enumerate(EVIL_VALUES)]
    tokens += [("brand-primary", v) for v in EVIL_VALUES] + [("surface", "#FAFAFA")]
    brand = _brand(env, name='Acme "Co" <b>&', tokens=tokens,
                   assets=[_asset("logo", "logo.png", "image/png", png_bytes())])
    deck = _deck()
    out = _brand_module().apply_brand(deck, brand)
    css = _brand_css(out)
    _assert_dark_keeps_html_it_s_palette(css)
    assert _light(css) == _vars("#FAFAFA", R5), "only the plain colour maps"
    for piece in EVIL_PIECES:
        assert piece not in css, piece
        assert out.count(piece) == deck.count(piece), piece
    before, after = _doc(deck), _doc(out)
    assert after.scripts == before.scripts, "every original <script> survives, unchanged, and none is added"
    assert out.count("<script") == deck.count("<script")
    assert len(after.styles) == len(before.styles) + 1
    assert [a.get("id") for a, _ in after.styles].count("tellr-brand") == 1
    assert out.count("</style>") == deck.count("</style>") + 1
    assert out.count("</head>") == deck.count("</head>")


BAD_FAMILIES = ['Acme"Sans', "Acme;Sans", "Acme</style>", "Acme{Sans}", "Acme'Sans", "A" * 65, "", "Acme\nSans",
                "Acme(Sans)", "Acme,Sans"]


@pytest.mark.parametrize("family", BAD_FAMILIES, ids=[f"bad-{i}" for i in range(len(BAD_FAMILIES))])
def test_a_family_name_that_is_not_plain_is_never_used(env, family):
    fonts = {"families": [{"family": family, "variants": [], "tokens": ["font-body"]}]}
    brand = _brand(env, fonts=fonts)
    css = _brand_css(_brand_module().apply_brand(_deck(), brand))
    assert brand.font_family is None
    assert BODY_SEL not in _var_map(css) and _faces(css) == []
    if family:
        assert family not in css


def test_a_bad_family_does_not_count_so_a_plain_later_one_is_chosen(env):
    fonts = {"families": [
        {"family": 'Acme"Body', "variants": [], "tokens": ["font-body"]},
        {"family": "Good Serif", "variants": [], "tokens": []},
    ]}
    brand = _brand(env, fonts=fonts)
    css = _brand_css(_brand_module().apply_brand(_deck(), brand))
    assert brand.font_family == "Good Serif"
    assert _family_of(css) == "Good Serif"
    assert "Acme" not in css


def test_a_family_name_at_sixty_four_plain_characters_is_used(env):
    family = "Acme Sans_-0" + "x" * 52
    assert len(family) == 64
    brand = _brand(env, fonts={"families": [{"family": family, "variants": [], "tokens": ["font-body"]}]})
    assert brand.font_family == family


# ---------------------------------------------------------------------------
# Where the block goes
# ---------------------------------------------------------------------------
def test_apply_brand_with_none_returns_the_input_byte_for_byte():
    mod = _brand_module()
    deck = _deck()
    assert mod.apply_brand(deck, None) == deck
    odd = "<html><head></head><body>" + LOCKUP + "</body></html>"
    assert mod.apply_brand(odd, None) == odd


def test_the_block_goes_just_before_the_first_head_end_after_the_json_blocks(env):
    card = "big-picture/1.0.1"
    story = _with(DEMO, lines={"title/settled": "Mine."},
                  text={f"{htmlit_deck.topics(DEMO)[0].id}/0": {"old": "Old.", "text": "New."}},
                  layout={card: {"width": "300px"}})
    deck = htmlit_deck.render(story, "deck.html")
    assert deck.count('type="application/json"') == 3
    brand = _brand(env, tokens=[("brand-primary", "#0055AA")])
    out = _brand_module().apply_brand(deck, brand)
    block = OPENING + _brand_css(out) + "</style>"
    at = deck.index("</head>")
    assert out == deck[:at] + block + deck[at:]
    assert out.index('id="tellr-layout"') < out.index(OPENING) < out.index("</head>")
    # The kit's own style sits before the brand block, so the brand wins on equal specificity.
    assert out.rindex("</style>", 0, out.index(OPENING)) > 0


def test_a_document_with_two_head_ends_gets_the_block_before_the_first(env):
    html = "<html><head><title>x</title></head><body><script>var s = '</head>';</script></body></html>"
    out = _brand_module().apply_brand(html, _brand(env, tokens=[("text", "#010203")]))
    at = html.index("</head>")
    assert out == html[:at] + OPENING + _brand_css(out) + "</style>" + html[at:]


def test_a_document_with_no_head_end_is_returned_unchanged(env):
    html = "<html><body>" + LOCKUP + "</body></html>"
    brand = _brand(env, tokens=[("text", "#010203")],
                   assets=[_asset("logo", "logo.png", "image/png", png_bytes())])
    assert _brand_module().apply_brand(html, brand) == html


def test_the_light_rule_never_matches_dark_and_the_dark_rule_names_only_the_accent(env):
    """Correction 16 on the brief's full set: every light variable sits under the light-only selector."""
    css = _css_for(env, tokens=BRIEF_TOKENS + [("primary-dark", "#003366")])
    light, dark = _light(css), _dark(css)
    assert set(light) == ALL_BRAND_VARS
    assert set(dark) == {"--accent", "--red"}
    for sel in _var_map(css):
        assert sel in (LIGHT_SEL, DARK_SEL), sel


# ---------------------------------------------------------------------------
# The body font
# ---------------------------------------------------------------------------
def _family_of(css: str):
    rule = _var_map(css).get(BODY_SEL)
    if rule is None:
        return None
    value = re.sub(r"\s*,\s*", ",", rule["font-family"])
    m = re.fullmatch(r'"([^"]+)","DM Sans",system-ui,sans-serif', value)
    assert m, f"the body font stack is the brief's: {rule['font-family']!r}"
    return m.group(1)


def _fam(family, tokens=(), variants=()):
    return {"family": family, "variants": list(variants), "tokens": list(tokens)}


FONT_CHOICES = [
    ("sans-over-mono", [_fam("Acme Mono", ["font-mono"]), _fam("Acme Sans", ["font-sans"])], "Acme Sans"),
    ("rule-1-beats-rule-2", [_fam("A Head", ["font-heading"]), _fam("B Body", ["font-body"])], "B Body"),
    ("rule-1-base", [_fam("A Serif"), _fam("B Base", ["type-base"])], "B Base"),
    ("rule-1-text", [_fam("A Head", ["font-title"]), _fam("B Text", ["font-text"])], "B Text"),
    ("rule-1-primary", [_fam("A Display", ["font-display"]), _fam("B Primary", ["font-primary"])], "B Primary"),
    ("rule-1-camel", [_fam("A Serif"), _fam("B Camel", ["fontBody"])], "B Camel"),
    ("rule-1-tie-list-order", [_fam("A Sans", ["font-sans"]), _fam("B Text", ["font-text"])], "A Sans"),
    ("heading-only", [_fam("Acme Display", ["font-heading"])], "Acme Display"),
    ("rule-2-beats-rule-3", [_fam("Alpha Serif"), _fam("Beta Display", ["font-heading"])], "Beta Display"),
    ("rule-2-title", [_fam("Alpha Serif"), _fam("Beta Title", ["font-title"])], "Beta Title"),
    ("rule-2-tie-list-order", [_fam("A Display", ["font-display"]), _fam("B Head", ["font-heading"])], "A Display"),
    ("rule-3", [_fam("Acme Code"), _fam("Acme Mono"), _fam("Acme Serif"), _fam("Zed Serif")], "Acme Serif"),
    ("rule-3-case", [_fam("MONOSPACE One"), _fam("SourceCODE Pro"), _fam("Plain")], "Plain"),
    ("only-mono", [_fam("Acme Mono", ["font-mono"])], None),
    ("only-code", [_fam("Acme Code", ["font-code"])], None),
    ("no-families", [], None),
    ("word-not-substring", [_fam("Acme Mono", ["fontbody"]), _fam("Acme Code", ["subtext"])], None),
]


@pytest.mark.parametrize("label, families, chosen", FONT_CHOICES, ids=[c[0] for c in FONT_CHOICES])
def test_the_body_family_follows_rules_one_two_three(env, label, families, chosen):
    brand = _brand(env, fonts={"families": families})
    css = _brand_css(_brand_module().apply_brand(_deck(), brand))
    _assert_dark_keeps_html_it_s_palette(css)
    assert brand.font_family == chosen
    assert _family_of(css) == chosen
    assert _faces(css) == [], "no variant has a file here"


@pytest.mark.parametrize("fonts", [None, "Acme Sans", ["Acme Sans"], {}, {"families": None},
                                   {"families": "Acme Sans"}, {"families": {"family": "Acme Sans"}},
                                   {"families": [None, "x", 3]}],
                         ids=["none", "str", "list", "empty", "families-none", "families-str", "families-dict",
                              "entries-not-dicts"])
def test_a_missing_or_misshapen_font_mapping_changes_no_font(env, fonts):
    brand = _brand(env, fonts=fonts, tokens=[("text", "#010203")])
    css = _brand_css(_brand_module().apply_brand(_deck(), brand))
    assert brand.font_family is None and tuple(brand.font_faces) == ()
    assert BODY_SEL not in _var_map(css) and _faces(css) == []
    assert _light(css) == _vars("#010203", R6)


# ---------------------------------------------------------------------------
# @font-face
# ---------------------------------------------------------------------------
_SRC = re.compile(r"""url\(\s*(["']?)(data:[^"')\s]+)\1\s*\)\s*format\(\s*(["']?)([a-z0-9]+)\3\s*\)""")


def _srcs(face: dict) -> list:
    """``[(data URL, format), ...]`` from one face's ``src``, every piece accounted for."""
    value = face["src"]
    found = list(_SRC.finditer(value))
    rest = _SRC.sub("", value)
    assert rest.replace(",", "").strip() == "", f"src holds something else: {value!r}"
    return [(m.group(2), m.group(4)) for m in found]


def _face(face: dict) -> tuple:
    return (face["font-family"].strip("\"'"), face["font-weight"], face["font-style"], _srcs(face))


def _variant(weight, style, *files):
    return {"weight": weight, "style": style, "files": list(files)}


REG = b"wOF2-regular-" * 10
BOLD = b"wOFF-bold-italic-" * 10


def test_two_matched_variants_give_two_font_faces_with_their_weights_and_styles(env):
    fonts = {"families": [_fam("Acme Sans", ["font-sans"], [
        _variant("400", "normal", "fonts/acme-sans-regular.woff2"),
        _variant("700", "italic", "fonts/acme-sans-bold-italic.woff"),
    ])]}
    brand = _brand(env, fonts=fonts, assets=[
        _asset("font", "acme-sans-regular.woff2", "font/woff2", REG),
        _asset("font", "acme-sans-bold-italic.woff", "font/woff", BOLD),
    ])
    css = _brand_css(_brand_module().apply_brand(_deck(), brand))
    _assert_dark_keeps_html_it_s_palette(css)
    assert [_face(f) for f in _faces(css)] == [
        ("Acme Sans", "400", "normal", [(_data_url("font/woff2", REG), "woff2")]),
        ("Acme Sans", "700", "italic", [(_data_url("font/woff", BOLD), "woff")]),
    ]
    assert len(brand.font_faces) == 2 and all("@font-face" in f for f in brand.font_faces)
    assert _family_of(css) == "Acme Sans"


def test_a_variant_whose_file_has_no_matching_asset_gives_no_rule(env):
    fonts = {"families": [_fam("Acme Sans", ["font-sans"], [
        _variant("400", "normal", "fonts/acme-sans-regular.woff2"),
        _variant("700", "normal", "fonts/acme-sans-bold.woff2"),      # no asset
        _variant("300", "normal", "fonts/acme-sans-light.woff2"),     # only a logo of that name
    ])]}
    brand = _brand(env, fonts=fonts, assets=[
        _asset("font", "acme-sans-regular.woff2", "font/woff2", REG),
        _asset("logo", "acme-sans-light.woff2", "font/woff2", BOLD),
    ])
    css = _brand_css(_brand_module().apply_brand(_deck(), brand))
    assert [_face(f) for f in _faces(css)] == [
        ("Acme Sans", "400", "normal", [(_data_url("font/woff2", REG), "woff2")])]
    assert _family_of(css) == "Acme Sans", "the family name still applies"


def test_a_family_whose_files_match_nothing_still_sets_the_family(env):
    fonts = {"families": [_fam("Acme Sans", ["font-sans"], [_variant("400", "normal", "fonts/missing.woff2")])]}
    brand = _brand(env, fonts=fonts)
    css = _brand_css(_brand_module().apply_brand(_deck(), brand))
    assert _faces(css) == [] and tuple(brand.font_faces) == ()
    assert _family_of(css) == "Acme Sans"


def test_a_variant_with_several_files_gives_one_rule_listing_them_in_files_order(env):
    woff2, woff = b"two" * 40, b"one" * 40
    fonts = {"families": [_fam("Acme Sans", ["font-sans"], [
        _variant("400", "normal", "fonts/a.woff2", "fonts/missing.ttf", "fonts/a.woff")])]}
    brand = _brand(env, fonts=fonts, assets=[
        _asset("font", "a.woff", "font/woff", woff),       # made first: files order wins, not id order
        _asset("font", "a.woff2", "font/woff2", woff2),
    ])
    css = _brand_css(_brand_module().apply_brand(_deck(), brand))
    assert [_face(f) for f in _faces(css)] == [
        ("Acme Sans", "400", "normal", [(_data_url("font/woff2", woff2), "woff2"),
                                        (_data_url("font/woff", woff), "woff")])]


@pytest.mark.parametrize("weight, style, want_weight, want_style", [
    ("400", "normal", "400", "normal"), ("100", "italic", "100", "italic"), ("900", "oblique", "900", "oblique"),
    ("bold", "slanted", "400", "normal"), ("450", "", "400", "normal"), ("", "Italic", "400", "normal"),
    ("1000", "normal", "400", "normal"), ("0", "normal", "400", "normal"), ("400;}", "italic;}", "400", "normal"),
], ids=["400-normal", "100-italic", "900-oblique", "bold", "450", "empty", "1000", "0", "evil"])
def test_a_variant_s_weight_and_style_are_kept_only_when_plain(env, weight, style, want_weight, want_style):
    fonts = {"families": [_fam("Acme Sans", ["font-sans"], [_variant(weight, style, "fonts/a.woff2")])]}
    brand = _brand(env, fonts=fonts, assets=[_asset("font", "a.woff2", "font/woff2", REG)])
    css = _brand_css(_brand_module().apply_brand(_deck(), brand))
    assert [_face(f) for f in _faces(css)] == [
        ("Acme Sans", want_weight, want_style, [(_data_url("font/woff2", REG), "woff2")])]


@pytest.mark.parametrize("filename, mime, data_mime, fmt", [
    ("a.woff2", "font/woff2", "font/woff2", "woff2"),
    ("a.woff", "font/woff", "font/woff", "woff"),
    ("a.ttf", "font/ttf", "font/ttf", "truetype"),
    ("a.otf", "font/otf", "font/otf", "opentype"),
    ("a.bin", "application/font-woff", "font/woff", "woff"),
    ("a.bin", "application/x-font-ttf", "font/ttf", "truetype"),
    ("a.bin", "application/x-font-otf", "font/otf", "opentype"),
    ("a.bin", "application/vnd.ms-opentype", "font/otf", "opentype"),
    ("a.woff", "font/woff2", "font/woff2", "woff2"),                       # the mime wins over the extension
    ("a.ttf", "application/octet-stream", "font/ttf", "truetype"),         # else the extension
    ("a.otf", "application/octet-stream", "font/otf", "opentype"),
    ("a.woff2", "application/octet-stream", "font/woff2", "woff2"),
    ("a.woff", "font/woff;x", "font/woff", "woff"),                         # an odd mime: the extension
], ids=lambda v: v if isinstance(v, str) else None)
def test_the_format_and_the_data_url_mime_follow_the_mime_or_extension(env, filename, mime, data_mime, fmt):
    data = b"font-bytes-" * 20
    fonts = {"families": [_fam("Acme Sans", ["font-sans"], [_variant("400", "normal", f"fonts/{filename}")])]}
    brand = _brand(env, fonts=fonts, assets=[_asset("font", filename, mime, data)])
    css = _brand_css(_brand_module().apply_brand(_deck(), brand))
    assert [_face(f) for f in _faces(css)] == [("Acme Sans", "400", "normal", [(_data_url(data_mime, data), fmt)])]


@pytest.mark.parametrize("filename, mime", [("a.eot", "application/octet-stream"), ("a.svg", "image/svg+xml"),
                                            ("a", "application/octet-stream"), ("a.woff2.exe", "text/plain")])
def test_a_file_that_is_not_a_web_font_is_not_matched(env, filename, mime):
    fonts = {"families": [_fam("Acme Sans", ["font-sans"], [_variant("400", "normal", f"fonts/{filename}")])]}
    brand = _brand(env, fonts=fonts, assets=[_asset("font", filename, mime, b"x" * 50)])
    css = _brand_css(_brand_module().apply_brand(_deck(), brand))
    assert _faces(css) == []
    assert _family_of(css) == "Acme Sans"


def test_one_woff2_asset_under_budget_gives_one_font_face_with_a_woff2_data_url(env):
    data = b"\x00wOF2" * 1000
    fonts = {"families": [_fam("Acme Sans", ["font-sans"], [_variant("400", "normal", "fonts/acme.woff2")])]}
    brand = _brand(env, fonts=fonts, assets=[_asset("font", "acme.woff2", "font/woff2", data)])
    css = _brand_css(_brand_module().apply_brand(_deck(), brand))
    faces = _faces(css)
    assert len(faces) == 1
    assert _srcs(faces[0]) == [("data:font/woff2;base64," + base64.b64encode(data).decode("ascii"), "woff2")]


def test_assets_over_budget_give_the_family_name_with_no_font_face(env):
    big = b"z" * 2_000_001
    fonts = {"families": [_fam("Acme Sans", ["font-sans"], [_variant("400", "normal", "fonts/big.woff2")])]}
    brand = _brand(env, fonts=fonts, assets=[_asset("font", "big.woff2", "font/woff2", big)])
    out = _brand_module().apply_brand(_deck(), brand)
    css = _brand_css(out)
    assert _faces(css) == [] and tuple(brand.font_faces) == ()
    assert _family_of(css) == "Acme Sans"
    assert len(out) < len(_deck()) + 10_000, "the deck does not balloon"


def test_the_budget_stops_at_the_first_variant_that_would_pass_it_and_leaves_out_every_later_one(env):
    a, b, c = b"a" * 1_200_000, b"b" * 900_000, b"c" * 100_000
    fonts = {"families": [_fam("Acme Sans", ["font-sans"], [
        _variant("400", "normal", "fonts/a.woff2"),
        _variant("700", "normal", "fonts/b.woff2"),   # 2,100,000 in all: over
        _variant("300", "normal", "fonts/c.woff2"),   # would fit, but comes after: left out too
    ])]}
    brand = _brand(env, fonts=fonts, assets=[_asset("font", "a.woff2", "font/woff2", a),
                                             _asset("font", "b.woff2", "font/woff2", b),
                                             _asset("font", "c.woff2", "font/woff2", c)])
    css = _brand_css(_brand_module().apply_brand(_deck(), brand))
    assert [(f[0], f[1]) for f in map(_face, _faces(css))] == [("Acme Sans", "400")]
    assert _family_of(css) == "Acme Sans"


def test_variants_exactly_at_the_budget_are_all_kept(env):
    a, b = b"a" * 1_000_000, b"b" * 1_000_000
    fonts = {"families": [_fam("Acme Sans", ["font-sans"], [_variant("400", "normal", "fonts/a.woff2"),
                                                            _variant("700", "normal", "fonts/b.woff2")])]}
    brand = _brand(env, fonts=fonts, assets=[_asset("font", "a.woff2", "font/woff2", a),
                                             _asset("font", "b.woff2", "font/woff2", b)])
    css = _brand_css(_brand_module().apply_brand(_deck(), brand))
    assert [f[1] for f in map(_face, _faces(css))] == ["400", "700"]


def test_a_variant_s_bytes_are_the_sum_of_its_matched_files(env):
    """One variant of two files, 1.5 MB and 0.6 MB: 2.1 MB in all, so it is left out."""
    fonts = {"families": [_fam("Acme Sans", ["font-sans"], [
        _variant("400", "normal", "fonts/a.woff2", "fonts/a.woff")])]}
    brand = _brand(env, fonts=fonts, assets=[_asset("font", "a.woff2", "font/woff2", b"a" * 1_500_000),
                                             _asset("font", "a.woff", "font/woff", b"b" * 600_000)])
    css = _brand_css(_brand_module().apply_brand(_deck(), brand))
    assert _faces(css) == []
    assert _family_of(css) == "Acme Sans"


def test_only_the_chosen_family_s_files_are_embedded(env):
    fonts = {"families": [
        _fam("Acme Mono", ["font-mono"], [_variant("400", "normal", "fonts/mono.woff2")]),
        _fam("Acme Sans", ["font-sans"], [_variant("400", "normal", "fonts/sans.woff2")]),
    ]}
    mono, sans = b"mono" * 30, b"sans" * 30
    brand = _brand(env, fonts=fonts, assets=[_asset("font", "mono.woff2", "font/woff2", mono),
                                             _asset("font", "sans.woff2", "font/woff2", sans)])
    css = _brand_css(_brand_module().apply_brand(_deck(), brand))
    assert [_face(f) for f in _faces(css)] == [
        ("Acme Sans", "400", "normal", [(_data_url("font/woff2", sans), "woff2")])]
    assert base64.b64encode(mono).decode("ascii") not in css


# ---------------------------------------------------------------------------
# The logo
# ---------------------------------------------------------------------------
def _lockup_img(name, mime, data):
    return f'<img class="lockup" alt="{_html.escape(name, quote=True)}" src="{_data_url(mime, data)}">'


def test_a_png_logo_replaces_both_lockups(env):
    logo = png_bytes()
    name = 'Acme & "Co" <b>'
    brand = _brand(env, name=name, assets=[_asset("logo", "logo.png", "image/png", logo)])
    deck = _deck()
    assert deck.count(LOCKUP) == 2
    out = _brand_module().apply_brand(deck, brand)
    assert out.count(LOCKUP) == 0 and out.count(LOCKUP_USE) == 0
    assert out.count(_lockup_img(name, "image/png", logo)) == 2
    imgs = [a for a in _doc(out).imgs if a.get("class") == "lockup"]
    assert len(imgs) == 2
    for a in imgs:
        assert a["alt"] == name
        assert a["src"] == _data_url("image/png", logo)
    assert brand.logo_data_url == _data_url("image/png", logo)
    # Nothing else changed: put the lockups back and drop the block, and it is the deck.
    restored = out.replace(_lockup_img(name, "image/png", logo), LOCKUP)
    restored = restored.replace(OPENING + _brand_css(out) + "</style>", "")
    assert restored == deck


def test_no_logo_leaves_both_lockups(env):
    brand = _brand(env, tokens=[("brand-primary", "#0055AA")])
    out = _brand_module().apply_brand(_deck(), brand)
    assert out.count(LOCKUP) == 2
    assert '<img class="lockup"' not in out
    assert brand.logo_data_url is None


def test_an_oversized_logo_is_skipped_and_one_at_the_limit_is_used(env):
    over, limit = b"\x89PNG" + b"o" * (512 * 1024 - 3), b"\x89PNG" + b"l" * (512 * 1024 - 4)
    assert len(over) == 512 * 1024 + 1 and len(limit) == 512 * 1024
    brand = _brand(env, assets=[_asset("logo", "big.png", "image/png", over)])
    out = _brand_module().apply_brand(_deck(), brand)
    assert out.count(LOCKUP) == 2 and '<img class="lockup"' not in out
    assert brand.logo_data_url is None
    brand = _brand(env, name="At the limit", assets=[_asset("logo", "big.png", "image/png", over),
                                                     _asset("logo", "ok.png", "image/png", limit)])
    out = _brand_module().apply_brand(_deck(), brand)
    assert out.count(_lockup_img("At the limit", "image/png", limit)) == 2


def test_the_logo_is_the_first_logo_then_the_first_lockup_with_an_allowed_mime(env):
    svg = b'<svg xmlns="http://www.w3.org/2000/svg"/>'
    brand = _brand(env, name="Order", assets=[
        _asset("lockup", "lockup.png", "image/png", png_bytes()),       # lowest id, but a lockup
        _asset("icon", "icon.png", "image/png", png_bytes(4, 4)),       # never a logo
        _asset("logo", "logo.gif", "image/gif", gif_bytes()),           # a logo, but GIF
        _asset("logo", "logo.svg", "image/svg+xml", svg),               # the first allowed logo
        _asset("logo", "logo2.png", "image/png", png_bytes(6, 6)),
    ])
    assert brand.logo_data_url == _data_url("image/svg+xml", svg)
    assert _brand_module().apply_brand(_deck(), brand).count(_lockup_img("Order", "image/svg+xml", svg)) == 2


@pytest.mark.parametrize("mime", ["image/png", "image/jpeg", "image/webp", "image/svg+xml"])
def test_each_allowed_mime_is_used_and_a_lockup_is_the_second_choice(env, mime):
    data = b"logo-bytes-" * 5
    brand = _brand(env, name="Mime", assets=[_asset("logo", "x.gif", "image/gif", gif_bytes()),
                                             _asset("lockup", "x", mime, data)])
    assert brand.logo_data_url == _data_url(mime, data)


@pytest.mark.parametrize("mime", ["image/gif", "image/bmp", "text/html", 'image/png"><script>', "image/svg"])
def test_a_logo_with_any_other_mime_is_skipped(env, mime):
    brand = _brand(env, assets=[_asset("logo", "x", mime, b"logo")])
    assert brand.logo_data_url is None
    out = _brand_module().apply_brand(_deck(), brand)
    assert out.count(LOCKUP) == 2 and "<script>" not in _brand_css(out)
    assert _doc(out).scripts == _doc(_deck()).scripts


def test_only_the_exact_lockup_text_is_replaced(env):
    other = '<svg class="lockup" role="img" aria-label="Databricks"><use href="#db-lockup-white"/></svg>'
    html = "<html><head></head><body>" + LOCKUP + other + LOCKUP + "</body></html>"
    logo = png_bytes()
    out = _brand_module().apply_brand(html, _brand(env, name="Exact", assets=[
        _asset("logo", "l.png", "image/png", logo)]))
    img = _lockup_img("Exact", "image/png", logo)
    assert out.endswith("<body>" + img + other + img + "</body></html>")


# ---------------------------------------------------------------------------
# The cache
# ---------------------------------------------------------------------------
class _Statements:
    """Every SQL statement run on the env's engine while ``on``."""

    def __init__(self, engine):
        self.engine, self.seen, self.on = engine, [], False
        event.listen(engine, "before_cursor_execute", self._record)

    def _record(self, conn, cursor, statement, parameters, context, executemany):
        if self.on:
            self.seen.append(" ".join(statement.split()).lower())

    def close(self):
        event.remove(self.engine, "before_cursor_execute", self._record)

    def run(self, fn):
        self.seen, self.on = [], True
        try:
            return fn()
        finally:
            self.on = False

    def touched(self, table):
        return [s for s in self.seen if re.search(rf"\b{table}\b", s)]

    def selects(self):
        return [s for s in self.seen if s.startswith("select")]


@pytest.fixture
def statements(env):
    rec = _Statements(env.engine)
    yield rec
    rec.close()


def test_a_cache_hit_reads_no_tokens_or_assets_and_runs_one_query(env, statements):
    ds_id = _make_ds(env, tokens=[("brand-primary", "#0055AA")],
                     assets=[_asset("logo", "l.png", "image/png", png_bytes())])
    first = statements.run(lambda: _brand_of(env, ds_id))
    assert first.light["--accent"] == "#0055AA"
    assert statements.touched("design_system_token") and statements.touched("design_system_asset"), \
        "a miss reads the tokens and assets"

    _set_token(env, ds_id, "brand-primary", "#FF0000")  # the design-system row is not touched
    again = statements.run(lambda: _brand_of(env, ds_id))
    assert again.light["--accent"] == "#0055AA", "same (id, version, updated_at): the cached brand"
    assert statements.touched("design_system_token") == [] and statements.touched("design_system_asset") == []
    assert len(statements.selects()) == 1, statements.seen

    _bump(env, ds_id)
    fresh = statements.run(lambda: _brand_of(env, ds_id))
    assert fresh.light["--accent"] == "#FF0000", "a new version is a miss"
    assert statements.touched("design_system_token")


def test_a_new_updated_at_alone_is_a_cache_miss(env):
    ds_id = _make_ds(env, tokens=[("brand-primary", "#0055AA")])
    assert _brand_of(env, ds_id).light["--accent"] == "#0055AA"
    _set_token(env, ds_id, "brand-primary", "#00FF00")
    assert _brand_of(env, ds_id).light["--accent"] == "#0055AA"
    _update_ds(env, ds_id, updated_at=datetime.utcnow() + timedelta(seconds=5))
    assert _brand_of(env, ds_id).light["--accent"] == "#00FF00"


def test_a_cached_brand_is_still_refused_once_its_row_is_inactive_or_deleted(env):
    ds_id = _make_ds(env, tokens=[("brand-primary", "#0055AA")])
    assert _brand_of(env, ds_id) is not None
    _update_ds(env, ds_id, is_active=False)
    assert _brand_of(env, ds_id) is None
    other = _make_ds(env, tokens=[("brand-primary", "#0055AA")])
    assert _brand_of(env, other) is not None
    _delete_ds(env, other)
    assert _brand_of(env, other) is None


def test_clear_brand_cache_makes_the_next_call_read_again(env):
    ds_id = _make_ds(env, tokens=[("brand-primary", "#0055AA")])
    assert _brand_of(env, ds_id).light["--accent"] == "#0055AA"
    _set_token(env, ds_id, "brand-primary", "#00FF00")
    assert _brand_of(env, ds_id).light["--accent"] == "#0055AA"
    _brand_module().clear_brand_cache()
    assert _brand_of(env, ds_id).light["--accent"] == "#00FF00"


def test_the_cache_holds_thirty_two_brands_least_recently_used_out_first(env, statements):
    ids = [_make_ds(env, tokens=[("accent", "#%06X" % (i + 1))]) for i in range(33)]
    for ds_id in ids[:32]:
        _brand_of(env, ds_id)
    statements.run(lambda: _brand_of(env, ids[0]))
    assert statements.touched("design_system_token") == [], "32 brands fit"
    statements.run(lambda: _brand_of(env, ids[32]))           # the 33rd: the least recently used (ids[1]) goes
    assert statements.touched("design_system_token")
    statements.run(lambda: _brand_of(env, ids[0]))
    assert statements.touched("design_system_token") == [], "ids[0] was used recently, so it stayed"
    statements.run(lambda: _brand_of(env, ids[1]))
    assert statements.touched("design_system_token"), "ids[1] was the least recently used, so it went"


# ---------------------------------------------------------------------------
# Look storage: look_id, with_look, keep_person_edits
# ---------------------------------------------------------------------------
def test_look_is_a_person_edit_key():
    assert htmlit_deck.PERSON_EDIT_KEYS == ("lines", "text", "layout", "look", "added", "deleted", "builds_level")  # Task 17b


@pytest.mark.parametrize("story, expected", [
    ({"deck": {"look": {"design_system_id": 5}}}, 5),
    ({"deck": {"look": {"design_system_id": 1, "other": "x"}}, "lines": {}}, 1),
    (None, None), ("x", None), ({}, None), ({"deck": None}, None), ({"deck": "x"}, None), ({"deck": {}}, None),
    ({"deck": {"look": None}}, None), ({"deck": {"look": 5}}, None), ({"deck": {"look": [5]}}, None),
    ({"deck": {"look": {}}}, None), ({"deck": {"look": {"design_system_id": "5"}}}, None),
    ({"deck": {"look": {"design_system_id": 5.0}}}, None), ({"deck": {"look": {"design_system_id": True}}}, None),
    ({"deck": {"look": {"design_system_id": 0}}}, None), ({"deck": {"look": {"design_system_id": -3}}}, None),
    ({"deck": {"look": {"design_system_id": None}}}, None), ({"deck": {"look": {"id": 5}}}, None),
], ids=lambda v: None)
def test_look_id_reads_a_positive_int_and_nothing_else(story, expected):
    assert htmlit_deck.look_id(story) == expected


def test_with_look_sets_the_look_on_a_deep_copy():
    stored = _with(DEMO, lines=MY_LINES)
    before = copy.deepcopy(stored)
    out = htmlit_deck.with_look(stored, 7)
    assert out == _with(stored, look={"design_system_id": 7})
    assert stored == before
    out["deck"]["lines"]["title/settled"] = "changed"
    assert stored == before, "the copy is deep"
    assert htmlit_deck.with_look(out, 9)["deck"]["look"] == {"design_system_id": 9}, "a new id replaces the old"


def test_with_look_on_a_story_with_no_deck_adds_one():
    story = _without_deck(DEMO)
    out = htmlit_deck.with_look(story, 3)
    expected = copy.deepcopy(story)
    expected["deck"] = {"look": {"design_system_id": 3}}
    assert out == expected and "deck" not in story


def test_with_look_none_clears_and_never_adds_an_empty_deck():
    looked = _with(DEMO, lines=MY_LINES, look={"design_system_id": 4})
    assert htmlit_deck.with_look(looked, None) == _with(DEMO, lines=MY_LINES)
    assert htmlit_deck.with_look(DEMO, None) == DEMO
    story = _without_deck(DEMO)
    cleared = htmlit_deck.with_look(story, None)
    assert cleared == story and "deck" not in cleared
    assert cleared is not story


@pytest.mark.parametrize("bad", ["5", True, False, 0, -3, 5.5, {}, [5], {"design_system_id": 5}])
def test_with_look_refuses_anything_but_a_positive_int_or_none(bad):
    before = copy.deepcopy(DEMO)
    with pytest.raises(ValueError):
        htmlit_deck.with_look(DEMO, bad)
    assert DEMO == before


def test_with_look_and_look_id_read_no_database(monkeypatch):
    def _no_db(*args, **kwargs):
        raise AssertionError("the database was opened")

    monkeypatch.setattr("src.core.database.get_db_session", _no_db)
    monkeypatch.setattr("src.core.database.get_session_local", _no_db)
    assert htmlit_deck.look_id(htmlit_deck.with_look(DEMO, 12345)) == 12345


def test_keep_person_edits_keeps_the_stored_look():
    stored = _with(DEMO, lines=MY_LINES, look={"design_system_id": 8})
    answer = dict(copy.deepcopy(DEMO), title="A revised title")
    answer0 = copy.deepcopy(answer)
    assert htmlit_deck.keep_person_edits(answer, stored, pasted=False) == _with(
        answer, lines=MY_LINES, look={"design_system_id": 8})
    assert answer == answer0
    # A model's own look is replaced by the stored one, or dropped when none is stored.
    own = _with(DEMO, look={"design_system_id": 99})
    assert htmlit_deck.keep_person_edits(own, stored, pasted=False)["deck"]["look"] == {"design_system_id": 8}
    assert htmlit_deck.keep_person_edits(own, copy.deepcopy(DEMO), pasted=False) == DEMO


def test_a_model_story_with_no_deck_keeps_the_stored_look():
    """Correction 13 for ``look``."""
    answer = _without_deck(DEMO)
    kept = htmlit_deck.keep_person_edits(answer, _with(DEMO, look={"design_system_id": 8}), pasted=False)
    expected = copy.deepcopy(answer)
    expected["deck"] = {"look": {"design_system_id": 8}}
    assert kept == expected


def test_story_for_editing_drops_the_look():
    stored = _with(DEMO, lines=MY_LINES, look={"design_system_id": 8})
    before = copy.deepcopy(stored)
    assert htmlit_deck.story_for_editing(stored) == DEMO
    assert stored == before


# ---------------------------------------------------------------------------
# branded
# ---------------------------------------------------------------------------
class _NoDb:
    def __getattr__(self, name):
        raise AssertionError(f"the caller's db was used: {name}")


def test_branded_without_a_look_returns_the_html_and_touches_no_database(monkeypatch):
    def _no_db(*args, **kwargs):
        raise AssertionError("the database was opened")

    monkeypatch.setattr("src.core.database.get_db_session", _no_db)
    monkeypatch.setattr("src.core.database.get_session_local", _no_db)
    deck = _deck()
    for story in (DEMO, _with(DEMO, lines=MY_LINES), _with(DEMO, look={"design_system_id": "5"}),
                  _with(DEMO, look=None), _without_deck(DEMO)):
        assert htmlit_deck.branded(story, deck) == deck
        assert htmlit_deck.branded(story, deck, db=_NoDb()) == deck


def test_branded_with_a_look_applies_that_brand_through_its_own_session(env):
    ds_id = _make_ds(env, tokens=BRIEF_TOKENS)
    deck = _deck()
    out = htmlit_deck.branded(_with(DEMO, look=_look(ds_id)), deck)
    assert out == _brand_module().apply_brand(deck, _brand_of(env, ds_id))
    assert _light(_brand_css(out))["--accent"] == "#0055AA"


def test_branded_with_a_look_uses_the_caller_s_db(env, monkeypatch):
    ds_id = _make_ds(env, tokens=[("text", "#121212")])
    expected = _brand_module().apply_brand(_deck(), _brand_of(env, ds_id))
    _clear_brand_cache()

    def _no_db(*args, **kwargs):
        raise AssertionError("a second session was opened")

    db = env.factory()
    try:
        monkeypatch.setattr("src.core.database.get_db_session", _no_db)
        assert htmlit_deck.branded(_with(DEMO, look=_look(ds_id)), _deck(), db=db) == expected
    finally:
        db.close()


def test_branded_for_a_deleted_or_inactive_design_system_is_the_plain_html(env):
    gone, off = _make_ds(env, tokens=[("text", "#121212")]), _make_ds(env, tokens=[("text", "#121212")])
    _delete_ds(env, gone)
    _update_ds(env, off, is_active=False)
    deck = _deck()
    for ds_id in (gone, off, htmlit_deck.htmlit_design_system_id()):
        assert htmlit_deck.branded(_with(DEMO, look=_look(ds_id)), deck) == deck


def test_a_database_error_while_reading_the_brand_gives_the_plain_html(env, monkeypatch, caplog):
    from sqlalchemy.exc import OperationalError

    ds_id = _make_ds(env, tokens=[("text", "#121212")])
    story = _with(DEMO, look=_look(ds_id))
    deck = _deck()

    def _broken_session(*args, **kwargs):
        raise OperationalError("SELECT 1", {}, Exception("MK-DB-DOWN"))

    with monkeypatch.context() as m:
        m.setattr("src.core.database.get_db_session", _broken_session)
        with caplog.at_level(logging.WARNING):
            assert htmlit_deck.branded(story, deck) == deck
    assert any(r.levelno >= logging.WARNING for r in caplog.records), "the failure is logged"

    mod = _brand_module()
    with monkeypatch.context() as m:
        m.setattr(mod, "brand_from_design_system", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("MK-DB")))
        assert htmlit_deck.branded(story, deck) == deck
        db = env.factory()
        try:
            assert htmlit_deck.branded(story, deck, db=db) == deck
        finally:
            db.close()
    # Positive control: the same story brands once the database is back.
    assert 'id="tellr-brand"' in htmlit_deck.branded(story, deck)


# ---------------------------------------------------------------------------
# Every render path, through the real routes
# ---------------------------------------------------------------------------
def _store_looked(app, story=DEMO, **kw):
    ds_id = _make_ds(app.env, tokens=kw.pop("tokens", BRIEF_TOKENS), **kw)
    looked = _with(story, look=_look(ds_id))
    app.store(looked)
    return ds_id, looked


def test_the_deck_route_serves_the_branded_deck(app_client):
    app = app_client
    ds_id, story = _store_looked(app, assets=[_asset("logo", "l.png", "image/png", png_bytes())])
    r = app.get_file("deck.html")
    assert r.status_code == 200
    brand = _brand_of(app.env, ds_id)
    assert r.text == _brand_module().apply_brand(htmlit_deck.render(story, "deck.html"), brand)
    assert r.text.count('id="tellr-brand"') == 1
    assert r.text.count('<img class="lockup"') == 2 and LOCKUP_USE not in r.text
    assert 'data-notes-url="deck_presenter.html"' in r.text


def test_the_single_file_route_serves_the_branded_single_file(app_client):
    app = app_client
    ds_id, story = _store_looked(app)
    r = app.get_file(htmlit_deck.SINGLE_FILE_NAME)
    assert r.status_code == 200
    brand = _brand_of(app.env, ds_id)
    assert r.text == _brand_module().apply_brand(htmlit_deck.render(story, htmlit_deck.SINGLE_FILE_NAME), brand)
    assert r.text.count('id="tellr-brand"') == 1
    assert _light(_brand_css(r.text))["--accent"] == "#0055AA"


def test_the_topic_route_serves_the_branded_topic(app_client):
    app = app_client
    ds_id, story = _store_looked(app)
    brand = _brand_of(app.env, ds_id)
    branded_deck = _brand_module().apply_brand(htmlit_deck.render(story, "deck.html"), brand)
    for tid in (htmlit_deck.topics(story)[0].id, "big-picture", htmlit_deck.topics(story)[-1].id):
        r = app.client.get(f"/api/sessions/{app.sid}/htmlit/topics/{tid}.html")
        assert r.status_code == 200, r.text
        assert r.text == htmlit_deck._topic_document(branded_deck, tid)
        assert r.text.count('id="tellr-brand"') == 1


def test_topic_preview_and_export_documents_carry_the_brand(env):
    ds_id = _make_ds(env, tokens=BRIEF_TOKENS)
    story = _with(DEMO, look=_look(ds_id))
    branded_deck = _brand_module().apply_brand(htmlit_deck.render(story, "deck.html"), _brand_of(env, ds_id))
    tid = htmlit_deck.topics(story)[1].id
    assert htmlit_deck.topic_preview(story, tid) == htmlit_deck._topic_document(branded_deck, tid)
    documents = htmlit_deck.export_documents(story)
    assert len(documents) == len(htmlit_deck.topics(story))
    for doc, topic in zip(documents, htmlit_deck.topics(story)):
        assert doc["html"] == htmlit_deck._topic_document(branded_deck, topic.id)
        assert doc["html"].count('id="tellr-brand"') == 1
    assert [d["notes"] for d in documents] == [d["notes"] for d in htmlit_deck.export_documents(DEMO)]


def test_no_render_path_carries_the_brand_without_a_look(app_client):
    app = app_client
    app.store(DEMO)
    for name in ("deck.html", htmlit_deck.SINGLE_FILE_NAME):
        r = app.get_file(name)
        assert r.status_code == 200 and "tellr-brand" not in r.text
        assert r.text == htmlit_deck.render(DEMO, name)
    tid = htmlit_deck.topics(DEMO)[0].id
    r = app.client.get(f"/api/sessions/{app.sid}/htmlit/topics/{tid}.html")
    assert r.status_code == 200 and "tellr-brand" not in r.text
    assert "tellr-brand" not in htmlit_deck.topic_preview(DEMO, tid)
    for doc in htmlit_deck.export_documents(DEMO):
        assert "tellr-brand" not in doc["html"]


@pytest.mark.parametrize("name", [htmlit_deck.PRESENTER_NAME, "runbook.html"])
def test_the_presenter_and_runbook_never_carry_the_brand(app_client, name):
    app = app_client
    _, story = _store_looked(app, assets=[_asset("logo", "l.png", "image/png", png_bytes())])
    r = app.get_file(name)
    assert r.status_code == 200
    assert "tellr-brand" not in r.text
    assert r.text == htmlit_deck.render(story, name)


def test_the_fallback_page_never_carries_the_brand(app_client):
    app = app_client
    ds_id = _make_ds(app.env, tokens=BRIEF_TOKENS)
    old = {"title": "MK-OLD-STORY", "mode": "demo", "deck": {"look": _look(ds_id)}}
    with pytest.raises(ValueError):
        htmlit_deck.render(old, "deck.html")
    app.store(old)
    for name in ("deck.html", htmlit_deck.SINGLE_FILE_NAME):
        r = app.get_file(name)
        assert r.status_code == 200
        assert "This deck was made with an earlier html-it." in r.text
        assert "tellr-brand" not in r.text


def test_a_look_whose_design_system_was_deactivated_serves_the_plain_deck(app_client):
    app = app_client
    ds_id, story = _store_looked(app)
    assert 'id="tellr-brand"' in app.get_file("deck.html").text
    _update_ds(app.env, ds_id, is_active=False)
    r = app.get_file("deck.html")
    assert r.status_code == 200
    assert r.text == htmlit_deck.render(story, "deck.html")


def test_the_build_cache_stays_unbranded(app_client):
    app = app_client
    _, story = _store_looked(app, assets=[_asset("logo", "l.png", "image/png", png_bytes())])
    assert 'id="tellr-brand"' in app.get_file("deck.html").text
    assert 'id="tellr-brand"' in app.get_file(htmlit_deck.SINGLE_FILE_NAME).text
    for name in ("deck.html", "runbook.html", htmlit_deck.SINGLE_FILE_NAME):
        built = htmlit_deck.render(story, name)
        assert "tellr-brand" not in built, name
        assert '<img class="lockup"' not in built
    assert "tellr-brand" not in htmlit_deck.single_file_html(story)
    assert all("tellr-brand" not in body for body in htmlit_deck._built(story).values())
    htmlit_deck.clear_build_cache()
    assert "tellr-brand" not in htmlit_deck.render(story, "deck.html")


@pytest.mark.parametrize("name", ["deck.html", htmlit_deck.SINGLE_FILE_NAME])
def test_a_design_system_edit_shows_on_the_next_serve(app_client, name):
    app = app_client
    ds_id = _make_ds(app.env, tokens=[("brand-primary", "#0055AA"), ("text", "#222222")])
    app.store(_with(DEMO, look=_look(ds_id)))
    first = _brand_css(app.get_file(name).text)
    assert _light(first)["--accent"] == "#0055AA" and _dark(first)["--accent"] == "#0055AA"
    _set_token(app.env, ds_id, "brand-primary", "#AA5500")
    _bump(app.env, ds_id)
    second = _brand_css(app.get_file(name).text)
    assert _light(second)["--accent"] == "#AA5500" and _dark(second)["--red"] == "#AA5500"
    assert "#0055AA" not in second
    assert _light(second)["--ink"] == "#222222"


# ---------------------------------------------------------------------------
# save_look
# ---------------------------------------------------------------------------
def _events(app):
    from src.database.models.session import SharedDeckMutationEvent

    db = app.env.factory()
    try:
        return [
            {"operation": e.operation, "object_type": e.object_type, "object_id": e.object_id,
             "actor_session_id": e.actor_session_id, "root_session_id": e.root_session_id,
             "graph_release_id": e.graph_release_id}
            for e in db.query(SharedDeckMutationEvent).order_by(SharedDeckMutationEvent.id).all()
        ]
    finally:
        db.close()


def _save_points(app):
    from src.database.models.session import SlideDeckVersion

    db = app.env.factory()
    try:
        return db.query(SlideDeckVersion).count()
    finally:
        db.close()


def _story_rows(app):
    from src.database.models import HtmlitDeck

    db = app.env.factory()
    try:
        return [(r.session_id, r.version, json.loads(r.story_json)) for r in db.query(HtmlitDeck).all()]
    finally:
        db.close()


def _everything(app, sid=None):
    return {
        "loaded": htmlit_deck.load(sid or app.sid),
        "rows": _story_rows(app),
        "deck": app.env.deck_row(sid or app.sid),
        "events": _events(app),
        "save_points": _save_points(app),
    }


def _deck_event(app, actor_sid):
    return [{
        "operation": "write_deck_level", "object_type": "deck", "object_id": None,
        "actor_session_id": app.env.pk(actor_sid), "root_session_id": app.env.pk(app.sid),
        "graph_release_id": app.env.session_row(actor_sid)["graph_release_id"],
    }]


def _lock_is_free(sid):
    manager = get_session_manager()
    free = manager.acquire_session_lock(sid)
    if free:
        manager.release_session_lock(sid)
    return free


def test_save_look_stores_the_look_bumps_the_version_and_records_one_deck_level_event(app_client):
    app = app_client
    stored = _with(DEMO, lines=MY_LINES)
    v1 = app.store_via_save_story(stored)
    deck0, events0, points0 = app.env.deck_row(app.sid), _events(app), _save_points(app)
    ds_id = _make_ds(app.env, tokens=BRIEF_TOKENS)

    out = htmlit_deck.save_look(app.sid, ds_id, expected_version=v1)

    assert out == {"design_system_id": ds_id, "version": v1 + 1}
    loaded = htmlit_deck.load(app.sid)
    assert loaded["version"] == v1 + 1
    assert loaded["story"] == _with(stored, look={"design_system_id": ds_id})
    assert _events(app)[len(events0):] == _deck_event(app, app.sid)
    assert _save_points(app) == points0, "a look makes no save point"
    assert app.env.deck_row(app.sid) == deck0


def test_save_look_none_clears_and_answers_none(app_client):
    app = app_client
    ds_id = _make_ds(app.env, tokens=BRIEF_TOKENS)
    v1 = app.store_via_save_story(_with(DEMO, look=_look(ds_id)))
    events0 = _events(app)
    out = htmlit_deck.save_look(app.sid, None, expected_version=v1)
    assert out == {"design_system_id": None, "version": v1 + 1}
    assert htmlit_deck.load(app.sid)["story"] == DEMO
    assert _events(app)[len(events0):] == _deck_event(app, app.sid)


def test_save_look_with_no_expected_version_saves(app_client):
    app = app_client
    v1 = app.store_via_save_story(DEMO)
    ds_id = _make_ds(app.env)
    assert htmlit_deck.save_look(app.sid, ds_id, expected_version=None) == {"design_system_id": ds_id,
                                                                            "version": v1 + 1}


def _refused_ids(app):
    """The html-it row, an inactive row and a missing id."""
    htmlit_id = htmlit_deck.htmlit_design_system_id()
    assert htmlit_id is not None
    inactive = _make_ds(app.env, tokens=BRIEF_TOKENS, is_active=False)
    return {"html-it": htmlit_id, "inactive": inactive, "missing": 987654}


@pytest.mark.parametrize("which", ["html-it", "inactive", "missing"])
def test_save_look_refuses_the_html_it_an_inactive_or_a_missing_design_system(app_client, which):
    app = app_client
    v1 = app.store_via_save_story(_with(DEMO, lines=MY_LINES))
    ds_id = _refused_ids(app)[which]
    before = _everything(app)
    with pytest.raises(ValueError) as info:
        htmlit_deck.save_look(app.sid, ds_id, expected_version=v1)
    assert str(info.value).strip(), "a plain-words message"
    assert _everything(app) == before


def test_save_look_with_a_stale_version_raises_and_writes_nothing(app_client):
    app = app_client
    v1 = app.store_via_save_story(DEMO)
    ds_id = _make_ds(app.env)
    before = _everything(app)
    for stale in (v1 - 1, v1 + 1):
        with pytest.raises(VersionConflictError):
            htmlit_deck.save_look(app.sid, ds_id, expected_version=stale)
    assert _everything(app) == before


def test_save_look_with_no_story_or_no_deck_row_raises_not_built(app_client):
    app = app_client
    ds_id = _make_ds(app.env)
    with pytest.raises(htmlit_deck.HtmlitStoryNotBuiltError):
        htmlit_deck.save_look(app.sid, ds_id, expected_version=None)
    v1 = app.store(DEMO)  # the story row alone
    before = _everything(app)
    with pytest.raises(htmlit_deck.HtmlitStoryNotBuiltError):
        htmlit_deck.save_look(app.sid, ds_id, expected_version=v1)
    assert _everything(app) == before


def test_a_contributor_s_look_writes_the_owner_s_row(app_client):
    app = app_client
    v1 = app.store_via_save_story(DEMO)
    contrib = app.env.contributor(app.sid)
    ds_id = _make_ds(app.env)
    events0 = _events(app)
    assert htmlit_deck.save_look(contrib, ds_id, expected_version=v1) == {"design_system_id": ds_id,
                                                                          "version": v1 + 1}
    rows = _story_rows(app)
    assert [(sid, version) for sid, version, _ in rows] == [(app.env.pk(app.sid), v1 + 1)]
    assert rows[0][2] == _with(DEMO, look=_look(ds_id))
    assert _events(app)[len(events0):] == _deck_event(app, contrib)


# ---------------------------------------------------------------------------
# PATCH /api/slides/htmlit/look
# ---------------------------------------------------------------------------
def _patch(app, body, sid=None):
    return app.client.patch(LOOK_URL, json={"session_id": sid or app.sid, **body})


def _refuse_permission(monkeypatch):
    from fastapi import HTTPException

    def _refuse(*args, **kwargs):
        raise HTTPException(status_code=403, detail="no")

    monkeypatch.setattr("src.api.routes.slides._check_deck_permission_for_session", _refuse)


def _refuse_editing_lock(monkeypatch):
    def _locked(self, session_id):
        raise PermissionError("Session is locked by someone else")

    monkeypatch.setattr("src.api.services.session_manager.SessionManager.require_editing_lock", _locked)


def _make_htmlit_kind_without_story(app):
    from src.database.models import UserSession

    ds_id = htmlit_deck.htmlit_design_system_id()
    assert ds_id is not None
    db = app.env.factory()
    try:
        row = db.query(UserSession).filter(UserSession.session_id == app.sid).one()
        row.agent_config = {"design_system_id": ds_id}
        db.commit()
    finally:
        db.close()
    assert htmlit_deck.session_kind(app.sid) == htmlit_deck.DECK_KIND


def test_the_route_is_save_htmlit_look_on_patch_htmlit_look_after_the_layout_route():
    from src.api.routes import slides

    routes = [r for r in slides.router.routes if getattr(r, "path", "").endswith("/htmlit/look")]
    assert [(sorted(r.methods), r.endpoint.__name__) for r in routes] == [(["PATCH"], "save_htmlit_look")]
    paths = [getattr(r, "path", "") for r in slides.router.routes]
    layout = next(i for i, p in enumerate(paths) if p.endswith("/htmlit/layout"))
    assert paths.index(routes[0].path) > layout


def test_the_route_saves_the_look_and_the_served_deck_carries_it(app_client):
    app = app_client
    v1 = app.store_via_save_story(_with(DEMO, lines=MY_LINES))
    ds_id = _make_ds(app.env, tokens=BRIEF_TOKENS)
    events0, points0 = _events(app), _save_points(app)
    assert "tellr-brand" not in app.get_file("deck.html").text

    r = _patch(app, {"design_system_id": ds_id, "expected_version": v1})
    assert r.status_code == 200, r.text
    assert r.json() == {"design_system_id": ds_id, "version": v1 + 1}
    assert app.permission_calls[-1] == (app.sid, PermissionLevel.CAN_EDIT)
    assert htmlit_deck.load(app.sid)["story"] == _with(DEMO, lines=MY_LINES, look=_look(ds_id))
    assert _events(app)[len(events0):] == _deck_event(app, app.sid)
    assert _save_points(app) == points0
    assert _lock_is_free(app.sid)
    assert _light(_brand_css(app.get_file("deck.html").text))["--accent"] == "#0055AA"


def test_the_route_clears_the_look_on_null(app_client):
    app = app_client
    ds_id = _make_ds(app.env, tokens=BRIEF_TOKENS)
    v1 = app.store_via_save_story(_with(DEMO, look=_look(ds_id)))
    assert 'id="tellr-brand"' in app.get_file("deck.html").text
    r = _patch(app, {"design_system_id": None, "expected_version": v1})
    assert r.status_code == 200, r.text
    assert r.json() == {"design_system_id": None, "version": v1 + 1}
    assert htmlit_deck.load(app.sid)["story"] == DEMO
    assert "tellr-brand" not in app.get_file("deck.html").text


def test_the_route_without_edit_permission_is_a_403_before_anything_else(app_client, monkeypatch):
    app = app_client
    v1 = app.store_via_save_story(DEMO)
    ds_id = _make_ds(app.env)
    before = _everything(app)
    _refuse_permission(monkeypatch)
    _refuse_editing_lock(monkeypatch)
    assert _patch(app, {"design_system_id": ds_id, "expected_version": v1}).status_code == 403
    other = app.env.new_session(created_by=OWNER, title="MK-SLIDES")
    assert _patch(app, {"design_system_id": ds_id}, sid=other).status_code == 403
    assert _everything(app) == before


def test_the_route_on_a_slides_deck_is_a_409_before_the_editing_lock(app_client, monkeypatch):
    app = app_client
    assert htmlit_deck.session_kind(app.sid) == "slides"
    ds_id = _make_ds(app.env)
    events0 = _events(app)
    _refuse_editing_lock(monkeypatch)
    r = _patch(app, {"design_system_id": ds_id})
    assert r.status_code == 409, r.text
    assert htmlit_deck.load(app.sid) is None and _events(app) == events0


def test_the_route_without_the_editing_lock_is_a_423_before_the_session_lock(app_client, monkeypatch):
    app = app_client
    v1 = app.store_via_save_story(DEMO)
    ds_id = _make_ds(app.env)
    before = _everything(app)
    _refuse_editing_lock(monkeypatch)
    manager = get_session_manager()
    assert manager.acquire_session_lock(app.sid) is True
    try:
        r = _patch(app, {"design_system_id": ds_id, "expected_version": v1})
    finally:
        manager.release_session_lock(app.sid)
    assert r.status_code == 423, r.text
    assert _everything(app) == before


def test_the_route_while_the_session_is_busy_is_a_409_and_writes_nothing(app_client):
    app = app_client
    v1 = app.store_via_save_story(DEMO)
    ds_id = _make_ds(app.env)
    before = _everything(app)
    manager = get_session_manager()
    assert manager.acquire_session_lock(app.sid) is True
    try:
        r = _patch(app, {"design_system_id": ds_id, "expected_version": v1})
        assert r.status_code == 409, r.text
        assert manager.acquire_session_lock(app.sid) is False, "the route never released a lock it did not take"
    finally:
        manager.release_session_lock(app.sid)
    assert _everything(app) == before


def test_the_route_with_a_stale_version_is_a_409_and_writes_nothing(app_client):
    app = app_client
    v1 = app.store_via_save_story(DEMO)
    ds_id = _make_ds(app.env)
    before = _everything(app)
    r = _patch(app, {"design_system_id": ds_id, "expected_version": v1 - 1})
    assert r.status_code == 409, r.text
    assert _everything(app) == before
    assert _lock_is_free(app.sid)


def test_the_route_on_an_html_it_deck_with_no_story_is_a_409(app_client):
    app = app_client
    _make_htmlit_kind_without_story(app)
    r = _patch(app, {"design_system_id": _make_ds(app.env)})
    assert r.status_code == 409, r.text
    assert r.json()["detail"] == "This deck has no html-it story yet."
    assert htmlit_deck.load(app.sid) is None
    assert _lock_is_free(app.sid)


@pytest.mark.parametrize("which", ["html-it", "inactive", "missing"])
def test_the_route_answers_a_refused_design_system_with_a_400_and_writes_nothing(app_client, which):
    app = app_client
    v1 = app.store_via_save_story(_with(DEMO, lines=MY_LINES))
    ds_id = _refused_ids(app)[which]
    before = _everything(app)
    with pytest.raises(ValueError) as own:
        htmlit_deck.save_look(app.sid, ds_id, expected_version=v1)
    r = _patch(app, {"design_system_id": ds_id, "expected_version": v1})
    assert r.status_code == 400, r.text
    assert isinstance(r.json()["detail"], str) and r.json()["detail"] == str(own.value)
    assert _everything(app) == before
    assert _lock_is_free(app.sid)


@pytest.mark.parametrize("body", [{}, {"expected_version": 1}, {"design_system_id": [1]},
                                  {"design_system_id": {"id": 1}}, {"design_system_id": "one"}],
                         ids=["no-key", "no-key-with-version", "list", "dict", "word"])
def test_a_missing_or_mistyped_design_system_id_is_a_422_and_writes_nothing(app_client, body):
    app = app_client
    app.store_via_save_story(DEMO)
    before = _everything(app)
    r = _patch(app, body)
    assert r.status_code == 422, r.text
    assert _everything(app) == before


def test_the_story_view_hides_and_keeps_the_look(app_client):
    app = app_client
    ds_id = _make_ds(app.env)
    v1 = app.store_via_save_story(_with(DEMO, lines=MY_LINES, look=_look(ds_id)))
    got = app.client.get(STORY_URL, params={"session_id": app.sid})
    assert got.status_code == 200, got.text
    assert got.json() == {"story": DEMO, "version": v1}
    edit = dict(got.json()["story"], title="MK-STORY-EDIT")
    r = app.client.put(STORY_URL, json={"session_id": app.sid, "story": edit, "expected_version": v1})
    assert r.status_code == 200, r.text
    assert htmlit_deck.load(app.sid)["story"] == _with(_medium(htmlit_deck.with_product_docs(edit, keep_from=edit)), lines=MY_LINES, look=_look(ds_id))


# ---------------------------------------------------------------------------
# The slides read's htmlit block: look
# ---------------------------------------------------------------------------
def test_the_block_names_the_look_s_design_system(app_client):
    app = app_client
    ds_id = _make_ds(app.env, name="Acme Look")
    app.store(_with(POV, look=_look(ds_id)))
    block = app.slides().json()["htmlit"]
    assert block["look"] == {"design_system_id": ds_id, "name": "Acme Look"}
    assert block["title"] == POV["title"] and block["version"] == 1
    _update_ds(app.env, ds_id, name="Acme Renamed")
    assert app.slides().json()["htmlit"]["look"] == {"design_system_id": ds_id, "name": "Acme Renamed"}


def test_the_block_s_look_is_none_without_a_usable_look(app_client):
    app = app_client
    app.store(POV)
    assert app.slides().json()["htmlit"]["look"] is None
    gone, off = _make_ds(app.env), _make_ds(app.env)
    _delete_ds(app.env, gone)
    _update_ds(app.env, off, is_active=False)
    for ds_id in (gone, off, htmlit_deck.htmlit_design_system_id(), 987654):
        app.store(_with(POV, look=_look(ds_id)))
        block = app.slides().json()["htmlit"]
        assert block is not None and block["look"] is None, ds_id
        assert block["title"] == POV["title"]


def test_a_failed_look_read_gives_look_none_and_keeps_the_block(app_client):
    app = app_client
    ds_id = _make_ds(app.env, name="Acme Look")
    app.store(_with(POV, look=_look(ds_id)))
    assert app.slides().json()["htmlit"]["look"] == {"design_system_id": ds_id, "name": "Acme Look"}

    def _fail(conn, cursor, statement, parameters, context, executemany):
        if re.search(r"\bdesign_system\b", statement):
            raise RuntimeError("MK-LOOK-READ")

    event.listen(app.env.engine, "before_cursor_execute", _fail)
    try:
        r = app.slides()
    finally:
        event.remove(app.env.engine, "before_cursor_execute", _fail)
    assert r.status_code == 200, r.text
    block = r.json()["htmlit"]
    assert block is not None, "a failed look read never nulls the block"
    assert block["look"] is None
    assert block["title"] == POV["title"] and block["version"] == 1
    assert block["topics"] == [{"id": t.id, "label": t.label} for t in htmlit_deck.topics(POV)]
