# ruff: noqa: F811, N812 — fixtures are imported, then requested by name; htmlit_general is G.
"""Task A9: look and logo in a real browser (brief ``task-A9-brief.md`` Step 1, corrections 24, 25 and 28).

A general deck is served as Tellr serves it (its file route, through ``branded``, so ``apply_brand(render(story),
brand)``) to the shared headless browser, in the light and the dark theme, for five looks: no look, and four
``Brand``s built by the production ``htmlit_brand._build`` (correction 28) from design-system rows held by a stand-in
session:

* ``gray-text``: a gray text colour with a brand colour white text passes 4.5:1 on;
* ``failing-brand``: a brand colour white text fails 4.5:1 on;
* ``dark-logo``: a dark-only PNG logo;
* ``light-logo``: a light PNG logo.

The story is the stored general fixture with no agenda (so the renderer-owned map opens it), plus one section topic.
On its title, section, end and map topics, read from the live page (colours parsed and composited by the browser's
own canvas, so ``color-mix`` and alpha count as drawn):

1. The topic's background is not the look's text colour (the look's own, or the theme's computed ``--ink``), and
   not a gray (oklab chroma under 0.02 with lightness
   between 0.2 and 0.8), unless it is html-it navy ``#1B3139``.
2. With a dark-only logo, the ground's relative luminance is over 0.6 (title, section and end; on the map, its
   decide card, the map's one ground), and each logo ``img`` loads and is drawn larger than 0 by 0 (title and end).
3. On every dark ground, the ``h1`` colour against the background is at least 4.5:1.
4. On every light ground, the ``h1`` colour against the background is at least 4.5:1 too.

And (A7 and A8 addenda) the map's decide card: its ``.cap`` and every ``.idec`` read at least 4.5:1 against the
card's own background, on every look and theme (the dark-only logo gives it a light ground).

Attach-only: the whole module is skipped without ``SHARED_BROWSER_CDP``; it never launches a browser.
"""
from __future__ import annotations

import copy
import io
import json
import pathlib
import re
from types import SimpleNamespace

import pytest
from PIL import Image as PILImage

from src.services import htmlit_deck
from src.services import htmlit_general as G
from tests.unit.test_htmlit_box_layout_browser import (
    _goto,
    _host,
    _settle,
    context,  # noqa: F401  (fixture)
    frame_query,  # noqa: F401  (fixture)
    server,  # noqa: F401  (fixture)
)
from tests.unit.test_htmlit_general_browser import (
    CDP,
    DEFAULT_LOOK_ID,
    _active,
    _put,
    _sec,
    browser,  # noqa: F401  (fixture)
    non_databricks_install,  # noqa: F401  (fixture)
)

pytestmark = [
    pytest.mark.network,
    pytest.mark.skipif(not CDP, reason="attach-only: runs only on the shared browser (SHARED_BROWSER_CDP)"),
]

HERE = pathlib.Path(__file__).parent
NAVY = (0x1B, 0x31, 0x39)


def _story() -> dict:
    """The stored general fixture with no agenda, plus a section topic: title, map, five content topics, a section,
    and end."""
    s = json.loads((HERE / "fixtures" / "htmlit_general" / "stored_no_agenda_story.json").read_text(encoding="utf-8"))
    s["topics"].insert(4, {"kind": "section", "id": "part-two", "title": "How we run it"})
    return G.normalize_general(s)


STORY = _story()
_KINDS = dict(re.findall(r'<section[^>]*data-slide-id="([^"]+)"[^>]*data-topic-kind="([^"]+)"',
                         htmlit_deck.render(STORY, "deck.html")))
TOPICS = {kind: next(tid for tid, k in _KINDS.items() if k == kind) for kind in ("title", "map", "section", "end")}
GROUND_TOPICS = ("title", "section", "end")
LOGO_TOPICS = ("title", "end")
THEMES = ("light", "dark")


# --- the four looks, through the production ``_build`` ----------------------------------------------------------------


def _png(fg) -> bytes:
    """A 48 by 24 RGBA PNG: an opaque *fg* block in the middle, a transparent border of the opposite tone."""
    bg = tuple(255 - c for c in fg)
    img = PILImage.new("RGBA", (48, 24), (*bg, 0))
    for x in range(8, 40):
        for y in range(4, 20):
            img.putpixel((x, y), (*fg, 255))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


class _Rows:
    def __init__(self, rows):
        self._rows = rows

    def filter(self, *_a, **_k):
        return self

    def order_by(self, *_a, **_k):
        return self

    def all(self):
        return list(self._rows)


class _LookDb:
    """The two reads ``_build`` makes: the token rows (name, value) in id order, and the asset rows."""

    def __init__(self, tokens, assets):
        self.tokens, self.assets = tokens, assets

    def query(self, *cols):
        from src.database.models.design_system import DesignSystemAsset

        return _Rows(self.assets if cols and cols[0] is DesignSystemAsset else self.tokens)


PURPLE = "#7A3EF0"
LOOKS = {
    "gray-text": {"tokens": [("brand-primary", "#0B6E4F"), ("text-primary", "#6B6B6B"),
                             ("page-background", "#F7F5F0")], "logo": None},
    "failing-brand": {"tokens": [("brand-primary", "#FFC20E"), ("text-primary", "#2B2118"),
                                 ("page-background", "#FFFDF7")], "logo": None},
    "dark-logo": {"tokens": [("brand-primary", PURPLE), ("text-primary", "#2A1B47"),
                             ("page-background", "#F2EEE6")], "logo": _png((0, 0, 0))},
    "light-logo": {"tokens": [("brand-primary", PURPLE), ("text-primary", "#2A1B47"),
                              ("page-background", "#F2EEE6")], "logo": _png((255, 255, 255))},
}
BRANDS = ("no-look", *LOOKS)


def _look(name: str):
    """The ``Brand`` ``_build`` makes for look *name* (None for no look)."""
    if name == "no-look":
        return None
    from src.services import htmlit_brand

    spec = LOOKS[name]
    assets = []
    if spec["logo"] is not None:
        assets.append(SimpleNamespace(kind="logo", filename="mark.png", mime="image/png", data=spec["logo"]))
    row = SimpleNamespace(id=DEFAULT_LOOK_ID, name=f"Acme {name}", font_mapping_json=None)
    return htmlit_brand._build(_LookDb(list(spec["tokens"]), assets), row)


def _hex(rgb) -> str:
    return "#{:02X}{:02X}{:02X}".format(*rgb)


def _tuple(hex_colour: str) -> tuple:
    h = hex_colour.lstrip("#")
    return tuple(int(h[n:n + 2], 16) for n in (0, 2, 4))


def _lin(c: int) -> float:
    x = c / 255
    return x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4


def _luminance(rgb) -> float:
    r, g, b = (_lin(c) for c in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _ratio(a, b) -> float:
    hi, lo = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def _oklab(rgb) -> tuple:
    """(lightness, chroma) in oklab."""
    r, g, b = (_lin(c) for c in rgb)
    lms = (0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b,
           0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b,
           0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b)
    l_, m_, s_ = (x ** (1 / 3) for x in lms)
    lightness = 0.2104542553 * l_ + 0.7936177850 * m_ - 0.0040720468 * s_
    a = 1.9779984951 * l_ - 2.4285922050 * m_ + 0.4505937099 * s_
    bb = 0.0259040371 * l_ + 0.7827717662 * m_ - 0.8086757660 * s_
    return lightness, (a * a + bb * bb) ** 0.5


def _gray(rgb) -> bool:
    lightness, chroma = _oklab(rgb)
    return chroma < 0.02 and 0.2 <= lightness <= 0.8


def test_0_the_looks_are_what_the_tests_assume():
    """Fixture guard: the story opens with the map and has each topic the checks read, and ``_build`` gives each
    look the ground the checks are about (a passing brand colour, navy, a light ground, a light logo)."""
    assert list(_KINDS.values()).count("map") == 1 and TOPICS["map"] == "map"
    assert TOPICS == {"title": "opening", "map": "map", "section": "part-two", "end": "thanks"}
    gray, failing, dark, light = (_look(n) for n in LOOKS)
    assert _gray(_tuple(gray.light["--ink"])) and gray.ground == "#0B6E4F" and gray.ground_tone == "dark"
    assert failing.ground.upper() == _hex(NAVY) and failing.ground_tone == "dark"
    assert dark.logo_tone == "dark" and dark.ground_tone == "light" and dark.logo_data_url
    assert light.logo_tone == "light" and light.ground == PURPLE and light.ground_tone == "dark" and light.logo_data_url


# --- reading the live page --------------------------------------------------------------------------------------------

# Every colour goes through a 1 by 1 canvas: the element's background is the opaque fill of its ancestors with each
# translucent layer drawn over it, and a text colour is drawn over that, so the pixel read is the colour the reader
# sees (color-mix, oklab and alpha included).
_READ_JS = (
    "(s) => { var sec = document.querySelector(s);"
    " var cv = document.createElement('canvas'); cv.width = 1; cv.height = 1;"
    " var cx = cv.getContext('2d', {willReadFrequently: true});"
    " function alpha(c) { cx.clearRect(0, 0, 1, 1); cx.fillStyle = 'rgba(0,0,0,0)'; cx.fillStyle = c;"
    " cx.fillRect(0, 0, 1, 1); return cx.getImageData(0, 0, 1, 1).data[3]; }"
    " function layers(el) { var out = []; for (var e = el; e; e = e.parentElement) {"
    " var c = getComputedStyle(e).backgroundColor; out.push(c); if (alpha(c) === 255) break; } return out.reverse(); }"
    " function paint(list) { cx.clearRect(0, 0, 1, 1); cx.fillStyle = '#ffffff'; cx.fillRect(0, 0, 1, 1);"
    " list.forEach(function (c) { cx.fillStyle = 'rgba(0,0,0,0)'; cx.fillStyle = c; cx.fillRect(0, 0, 1, 1); });"
    " var d = cx.getImageData(0, 0, 1, 1).data; return [d[0], d[1], d[2]]; }"
    " function bg(el) { return paint(layers(el)); }"
    " function fg(el) { return paint(layers(el).concat([getComputedStyle(el).color])); }"
    " var h1 = sec.querySelector('h1'), out = {bg: bg(sec), bgRaw: getComputedStyle(sec).backgroundColor,"
    " h1: h1 ? fg(h1) : null, h1Raw: h1 ? getComputedStyle(h1).color : null,"
    " ink: paint([getComputedStyle(sec).getPropertyValue('--ink').trim() || 'rgba(0,0,0,0)'])};"
    " out.logos = Array.prototype.map.call(sec.querySelectorAll('img.lockup'), function (img) {"
    " var r = img.getBoundingClientRect(); return {complete: img.complete, natural: img.naturalWidth,"
    " w: r.width, h: r.height}; });"
    " var g = sec.querySelector('h1 .g');"
    " if (g && g.textContent.trim()) { var gs = getComputedStyle(g), fill = gs.webkitTextFillColor;"
    " var drawn = fill && alpha(fill) > 0 ? fill : gs.color;"
    " out.g = {text: g.textContent.trim(), rgb: paint(layers(g).concat([drawn])), raw: drawn}; }"
    " var card = sec.querySelector('.icard.decide');"
    " if (card) { out.decide = {bg: bg(card), text: Array.prototype.map.call(card.querySelectorAll('.cap, .idec'),"
    " function (el) { return {cls: el.className, text: el.textContent.trim(), rgb: fg(el),"
    " raw: getComputedStyle(el).color}; })}; }"
    " return out; }")


def _read(server, context, brand_name: str, theme: str, kind: str, look) -> dict:
    """Serve the story with look *brand_name* through Tellr's file route, set *theme*, go to the topic of *kind*,
    and read it."""
    brand = _look(brand_name)
    look.brand = brand
    story = copy.deepcopy(STORY)
    if brand is not None:
        story = htmlit_deck.with_look(story, DEFAULT_LOOK_ID)
    session = _put(f"a9-ground-{brand_name}-{theme}-{kind}", story)
    page, deck = _host(server, context, f"?session={session}")
    assert deck.evaluate("!!document.getElementById('tellr-brand')") is (brand is not None), "the look is worn, or not"
    deck.evaluate("(t) => { var h = document.documentElement; h.setAttribute('data-theme', t);"
                  " h.classList.add('no-shimmer'); }", "dark" if theme == "dark" else "warm")
    tid = TOPICS[kind]
    _goto(page, deck, tid)
    _settle(deck)
    assert _active(deck) == tid
    deck.wait_for_function("(s) => Array.prototype.every.call(document.querySelectorAll(s + ' img.lockup'),"
                           " function (img) { return img.complete; })", arg=_sec(tid))
    got = deck.evaluate(_READ_JS, _sec(tid))
    page.close()
    return {"brand": brand, **got}


CASES = [(b, t, k) for b in BRANDS for t in THEMES for k in ("title", "section", "end", "map")]


@pytest.mark.parametrize("brand_name,theme,kind", CASES, ids=[f"{b}-{t}-{k}" for b, t, k in CASES])
def test_1_to_4_the_ground_is_never_the_text_colour_nor_gray_and_its_headline_reads(
        brand_name, theme, kind, non_databricks_install, server, context):
    """Checks 1 to 4 of the brief on one topic of one look in one theme. Every miss names its check."""
    got = _read(server, context, brand_name, theme, kind, non_databricks_install)
    brand = got["brand"]
    bg = tuple(got["bg"])
    where = f"{brand_name} / {theme} / {kind} (background {_hex(bg)}, computed {got['bgRaw']!r})"
    misses = []

    # 1. not the look's text colour (the look's own, or the theme's computed --ink), not a gray, unless html-it navy
    if bg != NAVY:
        inks = {_tuple(brand.light["--ink"])} if brand is not None and "--ink" in brand.light else set()
        inks.add(tuple(got["ink"]))
        if bg in inks:
            misses.append(f"1: the background is the look's text colour {_hex(bg)}")
        if _gray(bg):
            lightness, chroma = _oklab(bg)
            misses.append(f"1: the background is a gray (oklab lightness {lightness:.3f}, chroma {chroma:.4f})")

    # 2. a dark-only logo: a light ground, and the logo drawn
    if brand_name == "dark-logo" and kind in GROUND_TOPICS and _luminance(bg) <= 0.6:
        misses.append(f"2: a dark-only logo on a ground of relative luminance {_luminance(bg):.3f} (want over 0.6)")
    if brand is not None and brand.logo_data_url and kind in LOGO_TOPICS:
        logos = got["logos"]
        if len(logos) != 1 or not all(x["complete"] and x["natural"] > 0 and x["w"] > 0 and x["h"] > 0 for x in logos):
            misses.append(f"2: the logo is not one loaded img drawn larger than 0 by 0: {logos}")

    # 3 and 4. the headline reads on its ground, dark or light
    assert got["h1"] is not None, f"{where}: fixture drift, no h1"
    h1 = tuple(got["h1"])
    ratio = _ratio(h1, bg)
    tone = "dark" if _luminance(bg) < _luminance(h1) else "light"
    if ratio < 4.5:
        check = "3" if tone == "dark" else "4"
        misses.append(f"{check}: on a {tone} ground the h1 {_hex(h1)} (computed {got['h1Raw']!r}) reads"
                      f" {ratio:.2f}:1 (want at least 4.5)")
    assert misses == [], where + "\n  " + "\n  ".join(misses)


DECIDE_CASES = [(b, t) for b in BRANDS for t in THEMES]


@pytest.mark.parametrize("brand_name,theme", DECIDE_CASES, ids=[f"{b}-{t}-map-decide" for b, t in DECIDE_CASES])
def test_5_the_map_s_decide_card_reads_on_its_ground(brand_name, theme, non_databricks_install, server, context):
    """(A7 and A8 addenda) The map's decide card: its caption and every decision row read at least 4.5:1 against
    the card's own background; with a dark-only logo the card's ground is light (relative luminance over 0.6)."""
    got = _read(server, context, brand_name, theme, "map", non_databricks_install)
    card = got.get("decide")
    assert card is not None and len(card["text"]) >= 2, f"fixture drift: the map has a decide card with rows: {card}"
    bg = tuple(card["bg"])
    where = f"{brand_name} / {theme} / map decide card (background {_hex(bg)})"
    misses = []
    if brand_name == "dark-logo" and _luminance(bg) <= 0.6:
        misses.append(f"2: a dark-only logo look's decide card is dark (relative luminance {_luminance(bg):.3f})")
    for t in card["text"]:
        ratio = _ratio(tuple(t["rgb"]), bg)
        if ratio < 4.5:
            misses.append(f".{t['cls']} {t['text'][:30]!r}: {_hex(t['rgb'])} (computed {t['raw']!r}) reads"
                          f" {ratio:.2f}:1 (want at least 4.5)")
    assert misses == [], where + "\n  " + "\n  ".join(misses)


# Brand topics whose headline carries the accent span, read from the deck as built (only the title, in this story:
# the section and end renderers write no accent span).
ACCENT_TOPICS = [k for k in GROUND_TOPICS
                 if re.search(r'<h1>[^<]*<span class="g">[^<]+</span>',
                              re.search(r'<section[^>]*data-slide-id="' + TOPICS[k] + r'".*?</section>',
                                        htmlit_deck.render(STORY, "deck.html"), re.S).group(0))]
ACCENT_CASES = [(b, t, k) for b in BRANDS for t in THEMES for k in ACCENT_TOPICS]


def test_6_0_some_brand_topic_carries_the_accent_span():
    """Fixture guard: test 6 has a topic to read (the title's ``h1 .g``)."""
    assert ACCENT_TOPICS == ["title"], ACCENT_TOPICS


@pytest.mark.parametrize("brand_name,theme,kind", ACCENT_CASES,
                         ids=[f"{b}-{t}-{k}-accent" for b, t, k in ACCENT_CASES])
def test_6_the_headline_s_accent_words_read_on_the_ground(brand_name, theme, kind, non_databricks_install, server,
                                                          context):
    """(Supervisor ruling, A9) On a brand topic, the accent words of the ``h1`` (``h1 .g``, under ``html.no-shimmer``,
    the solid fallback, as drawn: its text fill colour) reach at least 3.0:1 against the section's background, the
    WCAG bar for large text. The house look (Lava on navy) passes it."""
    got = _read(server, context, brand_name, theme, kind, non_databricks_install)
    g = got.get("g")
    assert g is not None, f"fixture drift: {brand_name} / {theme} / {kind} has no accent span"
    bg, rgb = tuple(got["bg"]), tuple(g["rgb"])
    ratio = _ratio(rgb, bg)
    assert ratio >= 3.0, (f"{brand_name} / {theme} / {kind}: the accent words {g['text']!r} {_hex(rgb)} (computed"
                          f" {g['raw']!r}) read {ratio:.2f}:1 on the ground {_hex(bg)} (want at least 3.0)")
