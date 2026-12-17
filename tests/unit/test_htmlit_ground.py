# ruff: noqa: F811, N812 — fixtures are imported, then requested by name; htmlit_general is G.
"""Task A8: look and logo, the logo decides the ground (decisions 1 to 4, ruling R-ground, corrections 23 to 27).

What is pinned here (brief ``task-A8-brief.md`` Step 1 tests 1 to 6):

* A look's text colour never paints a ground. On a general deck the brand style block writes ``--ground`` and
  ``--on-ground`` only on ``section[data-topic-kind]:is(.title-topic,.section-topic,.end-topic)`` and on
  ``section[data-topic-kind] .icard.decide``, each under both theme prefixes, never on a bare
  ``section[data-topic-kind]`` and never on anything that holds the agenda and map number chip (``.iact .in``).
* The ground is the look's darkest brand colour when white text passes 4.5:1 on it, else html-it navy ``#1B3139``.
  When the look's only logo is dark, the ground is light: the look's background (else ``#F9F7F4``), with the look's
  text colour on it when that passes 4.5:1, else ``#1B3139``.
* ``logo_tone(asset)``: name words first (pairs ``on``/``for`` + ``dark``/``light``/``white`` before single words),
  then brightness (PNG: mean relative luminance of pixels with alpha over 0.5, threshold 0.6; SVG: fill and stroke).
  A look with a light and a dark logo serves the light one.
* ``branded`` on a ``databricks_install`` install with no look returns ``with_house_lockup(html)``: html-it's light
  lockup in the title and end slots and nowhere else.
* A preset deck's style block is byte-identical to the one ``_style_block(brand)`` gave at chain base ``c3cf2bbc``
  (stored below as goldens): ``apply_brand`` calls ``_style_block(brand, general=False)`` there.
* Correction 24: a hand-built ``Brand`` with ``ground=None`` still gets the prefixed general rules, ``#1B3139`` and
  ``#FFFFFF``.

Every new symbol is read inside each test, so a missing one fails that test, not the module's collection.
"""
from __future__ import annotations

import base64
import copy
import dataclasses
import html as _html
import io
import json
import pathlib
import re
from types import SimpleNamespace

import bs4
import pytest
from PIL import Image as PILImage

from src.services import htmlit_deck
from src.services import htmlit_general as G
from tests.unit.test_generation_rollback import (  # noqa: F401  (fixtures)
    _no_request_id_in_context,
    env,
)
from tests.unit.test_htmlit_brand import (
    DARK_SEL,
    DEMO,
    LIGHT_SEL,
    LOCKUP,
    LOCKUP_USE,
    OPENING,
    _asset,
    _brand_css,
    _brand_module,
    _brand_of,
    _data_url,
    _delete_ds,
    _look,
    _make_ds,
    _norm_sel,
    _rules,
    _update_ds,
    _with,
)
from tests.unit.test_htmlit_general_brand import (
    GENERAL,
    LOGO_KINDS,
    SLOT,
    _all_logos,
    _classes,
    _customer_default,
    _hidden_on_path,
    _htmlit_row,
    _is_slot,
    _mark_install,
    _paths,
    _sections,
)

HERE = pathlib.Path(__file__).parent
MAP_STORY = G.normalize_general(json.loads(
    (HERE / "fixtures" / "htmlit_general" / "stored_no_agenda_story.json").read_text(encoding="utf-8")))

BRAND_TOPIC = "section[data-topic-kind]:is(.title-topic,.section-topic,.end-topic)"
DECIDE = "section[data-topic-kind] .icard.decide"
GROUND_SELECTORS = (BRAND_TOPIC, DECIDE)
PREFIXES = (LIGHT_SEL, DARK_SEL)
GROUND_VARS = ("--ground", "--on-ground")

NAVY = "#1B3139"
WHITE = "#FFFFFF"
OAT = "#F9F7F4"

# Test 1: a dark text colour and a dark brand colour that passes white text.
TEXT_DARK = "#3A3838"
BRAND_BLUE = "#0B3D91"
LOOK_1_TOKENS = [("brand-primary", BRAND_BLUE), ("text-primary", TEXT_DARK)]

# The golden look (test 6): the colour rows, the dark accent and a font family with no files.
GOLDEN_TOKENS = [
    ("brand-primary", "#0B3D91"),
    ("text-primary", "#3A3838"),
    ("page-background", "#FAF7F0"),
    ("surface", "#FFFFFF"),
    ("border-subtle", "#D0D0D0"),
    ("text-secondary", "#5A5A5A"),
]
GOLDEN_FONTS = {"families": [{"family": "Inter", "tokens": ["body"]}]}
# ``_style_block(brand)`` for GOLDEN_TOKENS and GOLDEN_FONTS, as returned at chain base c3cf2bbc
# (``src/services/htmlit_brand.py`` is unchanged between c3cf2bbc and 9d03bf1a, where it was computed).
GOLDEN_BLOCK = (
    '<style id="tellr-brand">html:not([data-theme="dark"]){--accent:#0B3D91;--red:#0B3D91;--chart-1:#0B3D91;'
    "--logo-mark:#0B3D91;--ink:#3A3838;--navy:#3A3838;--logo-word:#3A3838;--bg:#FAF7F0;--paper:#FFFFFF;"
    "--line:#D0D0D0;--line-strong:#D0D0D0;--muted:#5A5A5A;--ink-2:#5A5A5A;--accent-ink:#0B3D91;"
    "--accent-fill:#0B3D91}\n"
    'html[data-theme="dark"]{--accent:#0B3D91;--red:#0B3D91}\n'
    'html,body{font-family:"Inter", "DM Sans", system-ui, sans-serif}</style>'
)
# A hand-built Brand with a font face (the seven existing keywords only), and its c3cf2bbc block.
HAND_FACE = ('@font-face{font-family:"Inter";src:url("data:font/woff2;base64,AAAA") format("woff2");'
             "font-weight:400;font-style:normal}")
HAND_KW = dict(design_system_id=7, name="Hand", light={"--accent": "#0B3D91", "--navy": "#3A3838"},
               accent_dark="#0B3D91", font_family="Inter", font_faces=(HAND_FACE,), logo_data_url=None)
HAND_GOLDEN = (
    '<style id="tellr-brand">' + HAND_FACE + "\n"
    'html:not([data-theme="dark"]){--accent:#0B3D91;--navy:#3A3838}\n'
    'html[data-theme="dark"]{--accent:#0B3D91;--red:#0B3D91}\n'
    'html,body{font-family:"Inter", "DM Sans", system-ui, sans-serif}</style>'
)

DARK_SVG = b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10"><rect width="10" height="10"/></svg>'
LIGHT_SVG = (b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10">'
             b'<rect width="10" height="10" fill="#fff"/></svg>')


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


def _map_deck() -> str:
    """The unbranded deck of a general story with a title, the opening map (its decide card and number chips) and
    an end topic."""
    if "map" not in _DECKS:
        _DECKS["map"] = htmlit_deck.render(MAP_STORY, "deck.html")
    return _DECKS["map"]


def _general_deck() -> str:
    """The unbranded deck of the general example story (title, section and end topics, an agenda)."""
    if "general" not in _DECKS:
        _DECKS["general"] = htmlit_deck.render(GENERAL, "deck.html")
    return _DECKS["general"]


def _preset_deck() -> str:
    if "preset" not in _DECKS:
        _DECKS["preset"] = htmlit_deck.render(DEMO, "deck.html")
    return _DECKS["preset"]


def _png(fg, *, bg=(0, 0, 0), size=8) -> bytes:
    """An RGBA PNG: a fully opaque *fg* square in the middle, every other pixel *bg* at alpha 0."""
    img = PILImage.new("RGBA", (size, size), (*bg, 0))
    q = size // 4
    for x in range(q, size - q):
        for y in range(q, size - q):
            img.putpixel((x, y), (*fg, 255))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


BLACK_PNG = _png((0, 0, 0), bg=(255, 255, 255))   # black ink; its transparent pixels are white
WHITE_PNG = _png((255, 255, 255), bg=(0, 0, 0))   # white ink; its transparent pixels are black


def _a(filename, data, mime=None, kind="logo"):
    mime = mime or ("image/svg+xml" if filename.endswith(".svg") else "image/png")
    return SimpleNamespace(kind=kind, filename=filename, mime=mime, data=data)


def _lum(hex_colour: str) -> float:
    h = hex_colour.lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    out = []
    for i in (0, 2, 4):
        c = int(h[i:i + 2], 16) / 255
        out.append(c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4)
    r, g, b = out
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _ratio(a: str, b: str) -> float:
    la, lb = sorted((_lum(a), _lum(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def _split_list(selector: str) -> list:
    """A selector list split at its top-level commas (never inside ``:is(...)``), each part normalised."""
    parts, cur, depth = [], [], 0
    for ch in selector:
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        elif ch == "," and depth == 0:
            parts.append("".join(cur))
            cur = []
            continue
        cur.append(ch)
    parts.append("".join(cur))
    return [_norm_sel(p) for p in parts if p.strip()]


def _complex_rules(css: str) -> list:
    """``[(complex selector, {prop: value}), ...]`` in source order, one entry per selector of each list."""
    out = []
    for sel, decls in _rules(css):
        if sel == "@font-face":
            continue
        for part in _split_list(sel):
            out.append((part, dict(decls)))
    return out


def _ground_rules(css: str) -> list:
    """The complex selectors of the block that declare ``--ground`` or ``--on-ground``, with those values."""
    return [(sel, {k: v for k, v in d.items() if k in GROUND_VARS})
            for sel, d in _complex_rules(css) if any(k in d for k in GROUND_VARS)]


def _base(sel: str):
    """(prefix, selector after it) for a theme-prefixed selector, else (None, sel)."""
    for p in PREFIXES:
        if sel.startswith(p + " "):
            return p, sel[len(p) + 1:]
    return None, sel


def _assert_ground_rules(css: str, *, ground: str, on_ground: str):
    """The R-ground shape: both variables, both theme prefixes, the brand topics and the decide card only."""
    rules = _ground_rules(css)
    assert rules, "the general deck's brand block writes the ground variables"
    seen: dict = {}
    for sel, decls in rules:
        prefix, base = _base(sel)
        assert prefix is not None, f"a ground rule with no theme prefix: {sel!r}"
        assert base in GROUND_SELECTORS, f"a ground rule on {base!r}, not on the brand topics or the decide card"
        seen.setdefault((prefix, base), {}).update(decls)
    for prefix in PREFIXES:
        for base in GROUND_SELECTORS:
            decls = seen.get((prefix, base))
            assert decls is not None, f"no rule for {prefix} {base}"
            assert decls.get("--ground", "").upper() == ground.upper(), (prefix, base, decls)
            assert decls.get("--on-ground", "").upper() == on_ground.upper(), (prefix, base, decls)


def _with_theme(deck_html: str, theme: str) -> bs4.BeautifulSoup:
    soup = bs4.BeautifulSoup(deck_html, "html.parser")
    soup.find("html")["data-theme"] = theme
    return soup


def _assert_chip_untouched(out: str):
    """No rule of the brand block that sets a ground variable matches a ``.iact .in`` chip or anything around it,
    in either theme, and no rule of the block selects the chip itself."""
    css = _brand_css(out)
    for theme in ("warm", "dark"):
        soup = _with_theme(out, theme)
        chips = soup.select(".iact .in")
        assert chips, "positive control: the deck has agenda or map number chips"
        around = set()
        for chip in chips:
            around.add(id(chip))
            around.update(id(p) for p in chip.parents)
        for sel, decls in _complex_rules(css):
            hit = [el for el in soup.select(sel) if id(el) in around]
            if any(k in decls for k in GROUND_VARS):
                assert not hit, f"{sel!r} sets a ground variable on a number chip or its ancestor ({theme})"
            assert not [el for el in soup.select(sel) if id(el) in {id(c) for c in chips}], (sel, theme)


def _assert_selectors_reach_the_deck(out: str):
    """Positive control: in the built deck the brand-topic selector picks the title and end topics, the decide
    selector picks the map's decide card, under the light prefix."""
    soup = _with_theme(out, "warm")
    topics = soup.select(f"{LIGHT_SEL} {BRAND_TOPIC}")
    assert sorted(t.get("data-topic-kind") for t in topics) == ["end", "title"]
    assert len(soup.select(f"{LIGHT_SEL} {DECIDE}")) == 1
    dark = _with_theme(out, "dark")
    assert len(dark.select(f"{DARK_SEL} {BRAND_TOPIC}")) == 2
    assert len(dark.select(f"{DARK_SEL} {DECIDE}")) == 1


def _brand(env, **kw):
    ds_id = _make_ds(env, **kw)
    b = _brand_of(env, ds_id)
    assert b is not None
    return b


def _is_house_lockup(node) -> bool:
    return (node.tag == "svg" and "lockup" in _classes(node)
            and [c.attrs.get("href") for c in node.children if c.tag == "use"] == ["#db-lockup"])


def _assert_lockup_in_the_slots_only(plain: str, out: str):
    """``_LOCKUP`` sits where each title and end slot was, and nowhere else in the document."""
    before, after = _sections(plain), _sections(out)
    assert list(before) == list(after)
    seen = 0
    for sid, (kind, plain_sec) in before.items():
        sec = after[sid][1]
        if kind in LOGO_KINDS:
            slots = _paths(plain_sec, _is_slot)
            assert len(slots) == 1
            assert _paths(sec, _is_slot) == [], f"the {kind} slot is gone"
            assert _paths(sec, _is_house_lockup) == slots, f"the {kind} lockup sits where its slot was"
            assert not _hidden_on_path(sec, slots[0]), "the lockup is visible"
            seen += 1
        else:
            assert _paths(sec, _is_house_lockup) == [], f"no lockup on {kind} topic {sid!r}"
    assert seen == 2
    assert out.count(LOCKUP) == 2 and out.count(LOCKUP_USE) == 2, "exactly twice in the whole document"
    assert SLOT not in out


# ---------------------------------------------------------------------------
# The shape: Brand's new fields, contrast, with_house_lockup
# ---------------------------------------------------------------------------
def test_0_brand_s_four_ground_fields_default_to_none():
    mod = _brand_module()
    names = [f.name for f in dataclasses.fields(mod.Brand)]
    assert names[names.index("logo_data_url") + 1:] == ["logo_tone", "ground", "on_ground", "ground_tone"]
    b = mod.Brand(**HAND_KW)
    assert (b.logo_tone, b.ground, b.on_ground, b.ground_tone) == (None, None, None, None)


@pytest.mark.parametrize("a,b,want", [
    ("#FFFFFF", "#000000", 21.0),
    ("#000000", "#FFFFFF", 21.0),
    ("#FFFFFF", "#FFFFFF", 1.0),
    ("#fff", "#000", 21.0),
    ("#767676", "#FFFFFF", 4.54),
    ("#FFFFFF", BRAND_BLUE, _ratio("#FFFFFF", BRAND_BLUE)),
    ("#FFC107", "#FFFFFF", _ratio("#FFC107", "#FFFFFF")),
], ids=lambda v: f"{v:.2f}" if isinstance(v, float) else str(v))
def test_0_contrast_is_the_wcag_ratio(a, b, want):
    assert _brand_module().contrast(a, b) == pytest.approx(want, abs=0.01)


def test_0_the_fixtures_sit_where_the_tests_assume():
    assert _ratio(WHITE, BRAND_BLUE) >= 4.5, "white passes on the test-1 brand colour"
    assert _lum(TEXT_DARK) < _lum(BRAND_BLUE), "the text colour is darker, so using it would pick it"
    assert _ratio(WHITE, "#FFC107") < 4.5, "white fails on the test-2 brand colour"
    deck = _map_deck()
    assert 'data-topic-kind="map"' in deck and deck.count(SLOT) == 2
    assert 'data-topic-kind="' not in _preset_deck()


def test_0_with_house_lockup_swaps_every_slot_for_the_lockup():
    plain = _map_deck()
    out = _brand_module().with_house_lockup(plain)
    assert out == plain.replace(SLOT, LOCKUP)
    _assert_lockup_in_the_slots_only(plain, out)
    assert 'id="db-lockup"' in out, "the lockup's symbol is in the deck, so it draws"


# ---------------------------------------------------------------------------
# 1. A dark brand colour that passes white: the ground, never the text colour
# ---------------------------------------------------------------------------
def test_1_the_darkest_passing_brand_colour_is_the_ground_never_the_text_colour(env):
    brand = _brand(env, tokens=LOOK_1_TOKENS)
    assert brand.ground == BRAND_BLUE
    assert brand.ground_tone == "dark"
    assert brand.on_ground.upper() == WHITE
    assert _brand_module().contrast(WHITE, brand.ground) >= 4.5
    out = _brand_module().apply_brand(_map_deck(), brand)
    css = _brand_css(out)
    _assert_ground_rules(css, ground=BRAND_BLUE, on_ground=WHITE)
    assert all(d.get("--ground", "").upper() != TEXT_DARK for _, d in _ground_rules(css)), \
        "the text colour is never the ground"
    _assert_selectors_reach_the_deck(out)
    _assert_chip_untouched(out)


def test_1_the_darkest_of_several_brand_colours_wins_and_non_brand_tokens_never_count(env):
    brand = _brand(env, tokens=[
        ("brand-primary", "#2E6BD9"),
        ("accent-secondary", BRAND_BLUE),   # the darkest brand colour
        ("text-primary", "#111111"),        # darker, but text
        ("surface-primary", "#000000"),     # primary, but a surface
        ("border-brand", "#000000"),        # brand, but a border
        ("heading-accent", "#050505"),      # accent, but a heading
    ])
    assert brand.ground == BRAND_BLUE and brand.ground_tone == "dark"
    _assert_ground_rules(_brand_css(_brand_module().apply_brand(_map_deck(), brand)),
                         ground=BRAND_BLUE, on_ground=WHITE)


@pytest.mark.parametrize("value,accepted", [
    ("#039", {"#039", "#003399"}),
    ("rgb(11, 61, 145)", {"rgb(11, 61, 145)", "#0b3d91"}),
], ids=["three-digit-hex", "rgb"])
def test_1_a_short_hex_or_rgb_brand_colour_is_read(env, value, accepted):
    brand = _brand(env, tokens=[("brand-primary", "#FFC107"), ("brand-secondary", value)])
    assert brand.ground is not None and brand.ground.lower() in accepted
    assert brand.ground_tone == "dark"


def test_1_the_ground_rules_reach_the_section_topic_too(env):
    """The example story has a section topic: the brand-topic selector picks title, section and end."""
    out = _brand_module().apply_brand(_general_deck(), _brand(env, tokens=LOOK_1_TOKENS))
    soup = _with_theme(out, "warm")
    kinds = sorted(t.get("data-topic-kind") for t in soup.select(f"{LIGHT_SEL} {BRAND_TOPIC}"))
    assert kinds == ["end", "section", "title"]
    _assert_ground_rules(_brand_css(out), ground=BRAND_BLUE, on_ground=WHITE)
    _assert_chip_untouched(out)


# ---------------------------------------------------------------------------
# 2. A brand colour that fails white: html-it navy
# ---------------------------------------------------------------------------
def test_2_a_brand_colour_that_fails_white_gives_html_it_navy(env):
    brand = _brand(env, tokens=[("brand-primary", "#FFC107")])
    assert brand.ground.upper() == NAVY
    assert brand.ground_tone == "dark"
    out = _brand_module().apply_brand(_map_deck(), brand)
    _assert_ground_rules(_brand_css(out), ground=NAVY, on_ground=WHITE)
    _assert_chip_untouched(out)


def test_2_a_look_with_no_brand_colour_gives_html_it_navy(env):
    brand = _brand(env, tokens=[("text-primary", TEXT_DARK)])
    assert brand.ground.upper() == NAVY and brand.ground_tone == "dark"


def test_2_correction_24_a_hand_built_brand_still_gets_the_prefixed_navy_rules():
    mod = _brand_module()
    brand = mod.Brand(**HAND_KW)
    assert brand.ground is None and brand.on_ground is None
    block = mod._style_block(brand, general=True)
    assert block.startswith(OPENING) and block.endswith("</style>")
    _assert_ground_rules(block[len(OPENING):-len("</style>")], ground=NAVY, on_ground=WHITE)
    out = mod.apply_brand(_map_deck(), brand)
    _assert_ground_rules(_brand_css(out), ground=NAVY, on_ground=WHITE)
    _assert_chip_untouched(out)


# ---------------------------------------------------------------------------
# 3. The only logo is dark: a light ground, for both themes
# ---------------------------------------------------------------------------
def test_3_a_dark_only_logo_gives_the_look_s_background_and_text_colour(env):
    brand = _brand(env, tokens=[("brand-primary", BRAND_BLUE), ("text-primary", "#2A2A2A"),
                                ("page-background", "#FAF7F0")],
                   assets=[_asset("logo", "mark.png", "image/png", BLACK_PNG)])
    assert brand.logo_tone == "dark"
    assert brand.ground_tone == "light"
    assert brand.ground == "#FAF7F0"
    assert brand.on_ground == "#2A2A2A"
    out = _brand_module().apply_brand(_map_deck(), brand)
    _assert_ground_rules(_brand_css(out), ground="#FAF7F0", on_ground="#2A2A2A")
    _assert_selectors_reach_the_deck(out)
    _assert_chip_untouched(out)


def test_3_with_no_background_and_a_failing_text_colour_the_light_ground_is_oat_with_navy_text(env):
    brand = _brand(env, tokens=[("brand-primary", BRAND_BLUE), ("text-primary", "#9A9A9A")],
                   assets=[_asset("logo", "logo-black.svg", "image/svg+xml", DARK_SVG)])
    assert _ratio("#9A9A9A", OAT) < 4.5
    assert brand.ground_tone == "light"
    assert brand.ground.upper() == OAT
    assert brand.on_ground.upper() == NAVY
    out = _brand_module().apply_brand(_map_deck(), brand)
    _assert_ground_rules(_brand_css(out), ground=OAT, on_ground=NAVY)
    _assert_chip_untouched(out)


def test_3_the_exact_theme_prefixed_selectors_are_written(env):
    brand = _brand(env, tokens=[("text-primary", "#2A2A2A")],
                   assets=[_asset("logo", "mark.png", "image/png", BLACK_PNG)])
    sels = {sel for sel, _ in _ground_rules(_brand_css(_brand_module().apply_brand(_map_deck(), brand)))}
    assert sels == {
        'html:not([data-theme="dark"]) section[data-topic-kind]:is(.title-topic,.section-topic,.end-topic)',
        'html[data-theme="dark"] section[data-topic-kind]:is(.title-topic,.section-topic,.end-topic)',
        'html:not([data-theme="dark"]) section[data-topic-kind] .icard.decide',
        'html[data-theme="dark"] section[data-topic-kind] .icard.decide',
    }


def test_3_a_look_with_no_logo_keeps_a_dark_ground(env):
    brand = _brand(env, tokens=LOOK_1_TOKENS)
    assert brand.logo_tone is None and brand.ground_tone == "dark"


# ---------------------------------------------------------------------------
# 4. Logo tone: name words first, then brightness
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("filename,data,tone", [
    # Name words beat the pixels.
    ("logo-white.svg", DARK_SVG, "light"),
    ("logo_on_dark.png", BLACK_PNG, "light"),
    ("mark-reverse.png", BLACK_PNG, "light"),
    ("LogoInverse.png", BLACK_PNG, "light"),
    ("logo-knockout.svg", DARK_SVG, "light"),
    ("logo-for-dark.png", BLACK_PNG, "light"),
    ("logo-black.svg", LIGHT_SVG, "dark"),
    ("logo-dark.png", WHITE_PNG, "dark"),
    # The pairs come before the single words ("light" and "white" alone read light).
    ("logo-on-light.png", WHITE_PNG, "dark"),
    ("logo-for-white.svg", LIGHT_SVG, "dark"),
    ("logo-on-white.png", WHITE_PNG, "dark"),
    # No tone word: brightness.
    ("mark.png", BLACK_PNG, "dark"),
    ("mark.png", WHITE_PNG, "light"),
    ("mark.svg", DARK_SVG, "dark"),
    ("mark.svg", LIGHT_SVG, "light"),
], ids=lambda v: v if isinstance(v, str) else ("light-art" if v in (LIGHT_SVG, WHITE_PNG) else "dark-art"))
def test_4_logo_tone_reads_the_name_then_the_brightness(filename, data, tone):
    assert _brand_module().logo_tone(_a(filename, data)) == tone


@pytest.mark.parametrize("grey,tone", [(200, "dark"), (215, "light")])
def test_4_a_png_s_tone_is_mean_relative_luminance_against_point_six(grey, tone):
    """200 is about 0.58 relative luminance, 215 about 0.68 (their plain 0 to 1 values are 0.78 and 0.84)."""
    assert _brand_module().logo_tone(_a("mark.png", _png((grey, grey, grey)))) == tone


def test_4_only_pixels_with_alpha_over_one_half_count():
    """A black mark on white transparent pixels is dark; a white mark on black transparent pixels is light."""
    mod = _brand_module()
    mostly_clear_white = _png((0, 0, 0), bg=(255, 255, 255), size=16)  # an 8 x 8 black mark on 16 x 16
    assert mod.logo_tone(_a("mark.png", mostly_clear_white)) == "dark"
    assert mod.logo_tone(_a("mark.png", _png((255, 255, 255), bg=(0, 0, 0), size=16))) == "light"


def test_4_an_unreadable_logo_still_has_a_tone():
    assert _brand_module().logo_tone(_a("mark.png", b"\x89PNG" + b"x" * 40)) in ("light", "dark")
    assert _brand_module().logo_tone(_a("mark.svg", b"<svg")) in ("light", "dark")


def test_4_a_look_with_a_dark_and_a_light_logo_serves_the_light_one_on_a_dark_ground(env):
    brand = _brand(env, name="Two logos", tokens=LOOK_1_TOKENS, assets=[
        _asset("logo", "logo-black.svg", "image/svg+xml", DARK_SVG),   # lower id
        _asset("logo", "logo-white.svg", "image/svg+xml", LIGHT_SVG),
    ])
    assert brand.logo_data_url == _data_url("image/svg+xml", LIGHT_SVG)
    assert brand.logo_tone == "light"
    assert brand.ground_tone == "dark" and brand.ground == BRAND_BLUE
    out = _brand_module().apply_brand(_map_deck(), brand)
    logos = _all_logos(out)
    assert len(logos) == 2 and {n.attrs["src"] for n in logos} == {_data_url("image/svg+xml", LIGHT_SVG)}
    _assert_ground_rules(_brand_css(out), ground=BRAND_BLUE, on_ground=WHITE)


def test_4_a_light_only_logo_keeps_the_dark_ground(env):
    brand = _brand(env, tokens=LOOK_1_TOKENS, assets=[_asset("logo", "mark.png", "image/png", WHITE_PNG)])
    assert brand.logo_tone == "light" and brand.ground_tone == "dark" and brand.ground == BRAND_BLUE


# ---------------------------------------------------------------------------
# 5. No look: the house lockup on a databricks_install install, nothing on a customer install, else the default
# ---------------------------------------------------------------------------
def test_5_no_look_on_a_databricks_install_puts_the_lockup_in_the_title_and_end_slots_only(env):
    _mark_install(env)
    plain = _map_deck()
    story = copy.deepcopy(MAP_STORY)
    out = htmlit_deck.branded(story, plain)
    assert out == _brand_module().with_house_lockup(plain)
    _assert_lockup_in_the_slots_only(plain, out)
    assert 'id="tellr-brand"' not in out and _all_logos(out) == []
    db = env.factory()
    try:
        assert htmlit_deck.branded(copy.deepcopy(MAP_STORY), plain, db=db) == out
    finally:
        db.close()
    assert story == MAP_STORY, "the lockup never writes the story"


def test_5_the_marked_install_s_lockup_reaches_the_topic_previews(env):
    _mark_install(env)
    for sid, (kind, _) in _sections(_map_deck()).items():
        sec = _sections(htmlit_deck.topic_preview(copy.deepcopy(MAP_STORY), sid))[sid][1]
        assert len(_paths(sec, _is_house_lockup)) == (1 if kind in LOGO_KINDS else 0), sid


def test_5_a_story_s_look_on_a_databricks_install_wears_the_look_not_the_lockup(env):
    _mark_install(env)
    ds_id = _make_ds(env, name="Own look", tokens=LOOK_1_TOKENS,
                     assets=[_asset("logo", "mark.png", "image/png", WHITE_PNG)])
    plain = _map_deck()
    out = htmlit_deck.branded(_with(MAP_STORY, look=_look(ds_id)), plain)
    assert out == _brand_module().apply_brand(plain, _brand_of(env, ds_id))
    assert LOCKUP not in out and len(_all_logos(out)) == 2


def test_5_a_story_whose_look_is_gone_keeps_today_s_output_on_a_databricks_install(env):
    """Correction 26: the lockup applies only in the no-look branch."""
    _mark_install(env)
    ds_id = _make_ds(env, tokens=LOOK_1_TOKENS)
    _delete_ds(env, ds_id)
    plain = _map_deck()
    assert htmlit_deck.branded(_with(MAP_STORY, look=_look(ds_id)), plain) == plain


def test_5_no_look_on_a_customer_install_with_no_default_shows_no_logo_on_navy(env):
    _update_ds(env, _htmlit_row(env), is_default=False)
    plain = _map_deck()
    out = htmlit_deck.branded(copy.deepcopy(MAP_STORY), plain)
    assert out == plain
    assert LOCKUP not in out and _all_logos(out) == [] and out.count(SLOT) == 2
    assert 'id="tellr-brand"' not in out, "no ground variable, so the grounds read the kit's navy"


def test_5_with_the_org_default_the_brand_applies_with_its_ground(env):
    ds_id = _customer_default(env, tokens=LOOK_1_TOKENS, assets=[_asset("logo", "mark.png", "image/png", WHITE_PNG)])
    plain = _map_deck()
    out = htmlit_deck.branded(copy.deepcopy(MAP_STORY), plain)
    assert out == _brand_module().apply_brand(plain, _brand_of(env, ds_id))
    assert LOCKUP not in out and len(_all_logos(out)) == 2
    _assert_ground_rules(_brand_css(out), ground=BRAND_BLUE, on_ground=WHITE)


# ---------------------------------------------------------------------------
# 6. The preset deck: byte-identical style block, the logo still swapped
# ---------------------------------------------------------------------------
def test_6_a_preset_deck_s_style_block_is_byte_identical_to_c3cf2bbc(env):
    mod = _brand_module()
    logo = WHITE_PNG
    brand = _brand(env, name='Preset & "Co"', tokens=GOLDEN_TOKENS, fonts=GOLDEN_FONTS,
                   assets=[_asset("logo", "mark.png", "image/png", logo)])
    assert mod._style_block(brand, general=False) == GOLDEN_BLOCK
    plain = _preset_deck()
    assert 'data-topic-kind="' not in plain and plain.count(LOCKUP) == 2
    out = mod.apply_brand(plain, brand)
    at = plain.find("</head>")
    img = (f'<img class="lockup" alt="{_html.escape(brand.name, quote=True)}" '
           f'src="data:image/png;base64,{base64.b64encode(logo).decode("ascii")}">')
    assert out == (plain[:at] + GOLDEN_BLOCK + plain[at:]).replace(LOCKUP, img)
    css = _brand_css(out)
    assert "--ground" not in css and "--on-ground" not in css
    assert _rules(css)[0][0] == LIGHT_SEL and dict(_rules(css)[0][1])["--navy"] == "#3A3838", \
        "the preset keeps --navy mapped (ruling R-ground)"


def test_6_a_hand_built_brand_s_preset_block_is_byte_identical_to_c3cf2bbc():
    mod = _brand_module()
    brand = mod.Brand(**HAND_KW)
    assert mod._style_block(brand, general=False) == HAND_GOLDEN
    plain = _preset_deck()
    at = plain.find("</head>")
    assert mod.apply_brand(plain, brand) == plain[:at] + HAND_GOLDEN + plain[at:]


def test_6_the_same_brand_on_a_general_deck_adds_the_ground_rules(env):
    """Positive control for test 6: the switch is the deck, not the brand."""
    mod = _brand_module()
    brand = _brand(env, tokens=GOLDEN_TOKENS, fonts=GOLDEN_FONTS)
    assert mod._style_block(brand, general=True) != GOLDEN_BLOCK
    _assert_ground_rules(_brand_css(mod.apply_brand(_map_deck(), brand)), ground=BRAND_BLUE, on_ground=WHITE)


def test_6_a_branded_preset_story_still_swaps_the_lockup_for_the_logo(env):
    ds_id = _make_ds(env, name="Preset", tokens=GOLDEN_TOKENS,
                     assets=[_asset("logo", "mark.png", "image/png", WHITE_PNG)])
    plain = _preset_deck()
    out = htmlit_deck.branded(_with(DEMO, look=_look(ds_id)), plain)
    assert out.count(LOCKUP) == 0
    assert len(_all_logos(out)) == 2, "both html-it lockups became the look's logo"
    assert out == _brand_module().apply_brand(plain, _brand_of(env, ds_id))
    assert "--ground" not in _brand_css(out)


# ---------------------------------------------------------------------------
# Review additions (A8 quality review)
# ---------------------------------------------------------------------------
STYLED_LIGHT_SVG = (b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10"><defs><style>'
                    b'.cls-1{fill:#fff;}.cls-2{stroke:#FFFFFF}</style></defs>'
                    b'<path class="cls-1" d="M0 0h10v10H0z"/><path class="cls-2" d="M0 0L10 10"/></svg>')
STYLED_DARK_SVG = (b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10"><style>.a { fill: #000 }</style>'
                   b'<path class="a" d="M0 0h10v10H0z"/></svg>')


@pytest.mark.parametrize("data,tone", [(STYLED_LIGHT_SVG, "light"), (STYLED_DARK_SVG, "dark")],
                         ids=["style-block-white", "style-block-black"])
def test_4_an_svg_s_style_block_fill_and_stroke_count(data, tone):
    """An SVG that sets its colours in a ``<style>`` block (a common editor export) is read by those colours."""
    assert _brand_module().logo_tone(_a("mark.svg", data, "image/svg+xml")) == tone


_CSS_RULE = re.compile(r"([^{}@]+)\{([^{}]*)\}")


def test_1_general_css_paints_the_brand_topics_with_the_ground_variable():
    """The style block's ``--ground`` reaches the title, section and end grounds: every GENERAL_CSS rule that sets
    a background on one of them reads ``var(--ground, var(--navy))``."""
    css = htmlit_deck.kit()["deck"].GENERAL_CSS
    soup = bs4.BeautifulSoup(_general_deck(), "html.parser")
    kinds = ("title-topic", "section-topic", "end-topic")
    topics = [s for s in soup.select("section[data-topic-kind]") if set(kinds) & set(s.get("class") or [])]
    assert {k for t in topics for k in kinds if k in (t.get("class") or [])} == {
        "title-topic", "section-topic", "end-topic"}, "positive control: the deck has all three brand topics"
    seen = {id(t): [] for t in topics}
    for m in _CSS_RULE.finditer(css):
        decls = dict((k.strip(), v.strip()) for k, _, v in (d.partition(":") for d in m.group(2).split(";"))
                     if k.strip())
        bg = decls.get("background", decls.get("background-color"))
        if bg is None:
            continue
        for part in _split_list(m.group(1)):
            for el in soup.select(part):
                if id(el) in seen:
                    seen[id(el)].append(" ".join(bg.split()))
    for t in topics:
        assert seen[id(t)], f"GENERAL_CSS paints the {t.get('data-topic-kind')} ground"
        assert set(seen[id(t)]) == {"var(--ground, var(--navy))"}, (t.get("data-topic-kind"), seen[id(t)])
