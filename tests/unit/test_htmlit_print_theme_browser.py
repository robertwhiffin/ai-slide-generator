"""The talk track prints readable in dark theme (Task 14): print is always on the light theme.

With Theme on dark, html-it's reading-doc template (which the runbook builder wraps around the talk track) used to
print the dark theme's light ink on a white page. Tellr's kit patch ``reading_doc_print.py`` flips the theme to light
on ``beforeprint``, puts the reader's theme back on ``afterprint``, and whitens ``html`` and ``body`` in print.

What these tests measure is the rendered page, never the CSS text: each colour is the browser's computed value,
resolved through a 1x1 canvas (so ``color-mix`` and ``oklab`` values work), and each background is the element's
ancestors' backgrounds composited over white. The method is the research sweep's (``/tmp/darkprint/sweep.py``).

These tests never start a browser on a developer machine. The whole module skips unless ``SHARED_BROWSER_CDP`` or
``CI`` is set, like test_htmlit_browser.py:

* ``SHARED_BROWSER_CDP`` (the shared headless browser, ``http://127.0.0.1:9555``): attach with ``connect_over_cdp``,
  open one new context per test, and close only that context.
* ``CI``: launch headless Chromium, but only where Playwright's Chromium is installed and starts.

The files are Tellr's own builds: ``htmlit_deck.render(story, ...)`` from the patched vendored kit, for the demo and
POV fixture stories.
"""
from __future__ import annotations

import json
import os
import pathlib

import pytest

from src.services import htmlit_deck

SKIP_REASON = "browser checks run only on the shared browser (SHARED_BROWSER_CDP) or in CI"
CDP = os.environ.get("SHARED_BROWSER_CDP")
_NO_BROWSER = not (CDP or os.environ.get("CI"))
pytestmark = [
    pytest.mark.network,
    pytest.mark.skipif(_NO_BROWSER, reason=SKIP_REASON),
]

FIXTURES = pathlib.Path(__file__).parent / "fixtures/htmlit_stories"
STORIES = ["demo_example.json", "pov_example.json"]
AA = 4.5

# The talk track's text the brief names, each measured on its own computed colour. The title is the h1's own text
# (its colour), not its ``.accent`` span.
RUNBOOK_TEXT = ("h1", ".hdr .sub", ".hdr .eyebrow", ".sec-head .lede", "h2", ".banner", ".card p", ".act .say",
                ".foot")

# The measuring kit, installed once per page: rgba() resolves any CSS colour through a 1x1 canvas, bgOf() composites
# an element's ancestors' backgrounds over white, ratio() is the WCAG contrast ratio.
_KIT = r"""
() => {
  if (window.__t14) return;
  const cv = document.createElement('canvas'); cv.width = cv.height = 1;
  const cx = cv.getContext('2d', {willReadFrequently: true});
  function rgba(c) {
    cx.clearRect(0, 0, 1, 1); cx.fillStyle = '#000'; cx.fillStyle = c; cx.fillRect(0, 0, 1, 1);
    const d = cx.getImageData(0, 0, 1, 1).data; return [d[0], d[1], d[2], d[3] / 255];
  }
  function lum(p) {
    const f = v => { v /= 255; return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4); };
    return 0.2126 * f(p[0]) + 0.7152 * f(p[1]) + 0.0722 * f(p[2]);
  }
  function bgOf(el) {
    const stack = [];
    for (let e = el; e; e = e.parentElement) {
      const c = rgba(getComputedStyle(e).backgroundColor);
      if (c[3] > 0) stack.push(c);
      if (c[3] >= 1) break;
    }
    let out = [255, 255, 255];
    for (let i = stack.length - 1; i >= 0; i--) { const c = stack[i]; out = [0, 1, 2].map(k => c[k] * c[3] + out[k] * (1 - c[3])); }
    return out.map(Math.round);
  }
  function fgOf(el) {
    const fg = rgba(getComputedStyle(el).color), bg = bgOf(el);
    return [0, 1, 2].map(k => Math.round(fg[k] * fg[3] + bg[k] * (1 - fg[3])));
  }
  function ratio(el) {
    const a = lum(fgOf(el)), b = lum(bgOf(el));
    return (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
  }
  function visible(el) {
    for (let e = el; e; e = e.parentElement) {
      const s = getComputedStyle(e);
      if (s.display === 'none' || s.visibility === 'hidden' || parseFloat(s.opacity) === 0) return false;
    }
    return true;
  }
  function path(el) {
    const out = [];
    for (let e = el; e && e !== document.documentElement; e = e.parentElement) {
      out.unshift(e.tagName + ':' + [].indexOf.call(e.parentElement.children, e));
    }
    return out.join('/');
  }
  window.__t14 = {rgba, bgOf, fgOf, ratio, visible, path};
}
"""

# Each element matching a selector, visible and holding text: its contrast against its painted background.
_MEASURE = r"""
(selectors) => {
  const k = window.__t14, out = {};
  for (const sel of selectors) {
    out[sel] = [].slice.call(document.querySelectorAll(sel))
      .filter(el => el.textContent.trim() && k.visible(el))
      .map(el => ({ratio: Math.round(k.ratio(el) * 100) / 100, color: getComputedStyle(el).color,
                   bg: k.bgOf(el).join(','), text: el.textContent.trim().slice(0, 40)}));
  }
  return out;
}
"""

# Every visible element that directly holds text: its painted ink and painted background, keyed by its DOM path.
_EVERY_TEXT = r"""
() => {
  const k = window.__t14, out = {}, seen = new Set();
  const w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  while (w.nextNode()) {
    const t = w.currentNode; if (!t.textContent.trim()) continue;
    const el = t.parentElement; if (seen.has(el)) continue; seen.add(el);
    if (!k.visible(el)) continue;
    out[k.path(el)] = {fg: k.fgOf(el).join(','), bg: k.bgOf(el).join(','), text: t.textContent.trim().slice(0, 30)};
  }
  return out;
}
"""

_SETTLED = "() => !document.getAnimations().some(a => a.playState === 'running' && a instanceof CSSTransition)"


def _story(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def browser():
    from playwright.sync_api import Error as PlaywrightError
    from playwright.sync_api import sync_playwright

    if not CDP:
        from evals.harness import render

        if not render.chromium_available():
            pytest.skip("CI without Playwright's Chromium: the browser checks need it installed")
    with sync_playwright() as p:
        if CDP:
            yield p.chromium.connect_over_cdp(CDP)   # the shared browser: never closed here
            return
        try:
            launched = p.chromium.launch(headless=True)
        except PlaywrightError as exc:
            first_line = exc.message.splitlines()[0]
            pytest.skip(f"CI: Playwright's Chromium cannot start here ({first_line})")
        try:
            yield launched
        finally:
            launched.close()


@pytest.fixture
def context(browser):
    """One new context per test, closed after it (only this context, never the shared browser)."""
    ctx = browser.new_context(viewport={"width": 1400, "height": 900})
    ctx.set_default_timeout(15_000)
    try:
        yield ctx
    finally:
        ctx.close()


def _open(context, which: str, story_name: str):
    htmlit_deck.clear_build_cache()
    try:
        html = htmlit_deck.render(_story(story_name), which)
    finally:
        htmlit_deck.clear_build_cache()
    page = context.new_page()
    page.set_content(html, wait_until="domcontentloaded")
    page.evaluate(_KIT)
    return page


def _theme(page):
    return page.evaluate("() => document.documentElement.dataset.theme")


def _start(page, theme: str) -> None:
    """The screen theme a reader chose, set on screen media."""
    page.emulate_media(media="screen")
    page.evaluate("(t) => { document.documentElement.dataset.theme = t; }", theme)
    page.wait_for_function(_SETTLED)


def _print(page, theme: str, beforeprint: bool = True) -> None:
    """Start on *theme*, then go to print as the browser does: print media, then ``beforeprint``."""
    _start(page, theme)
    page.emulate_media(media="print")
    if beforeprint:
        page.evaluate("() => window.dispatchEvent(new Event('beforeprint'))")
    page.wait_for_function(_SETTLED)


def _afterprint(page) -> None:
    page.evaluate("() => window.dispatchEvent(new Event('afterprint'))")
    page.emulate_media(media="screen")
    page.wait_for_function(_SETTLED)


def _misses(measured: dict) -> list:
    return [(sel, m) for sel, ms in measured.items() for m in ms if m["ratio"] < AA]


# --- 1. dark print is on the light theme, and the talk track's text reads -------------------------------------------


@pytest.mark.parametrize("story_name", STORIES)
def test_a_dark_talk_track_prints_on_the_light_theme_and_its_text_reaches_aa(story_name, context):
    page = _open(context, "runbook.html", story_name)
    _print(page, "dark")
    measured = page.evaluate(_MEASURE, list(RUNBOOK_TEXT))
    for sel in RUNBOOK_TEXT:
        assert measured[sel], f"{story_name}: no visible {sel!r} in the printed talk track"
    misses = _misses(measured)
    assert _theme(page) == "warm", (f"{story_name}: print from dark is still on theme {_theme(page)!r}; "
                                    f"{len(misses)} of the named elements miss {AA}:1, e.g. {misses[:4]}")
    assert not misses, f"{story_name}: below {AA}:1 in dark print: {misses}"


# --- 2. in print, the page is the same whichever theme it started on ------------------------------------------------


@pytest.mark.parametrize("story_name", STORIES)
def test_the_printed_talk_track_is_the_same_whichever_theme_it_started_on(story_name, context):
    page = _open(context, "runbook.html", story_name)
    printed = {}
    for theme in ("warm", "dark"):
        _print(page, theme)
        printed[theme] = page.evaluate(_EVERY_TEXT)
        _afterprint(page)
    light, dark = printed["warm"], printed["dark"]
    assert light, f"{story_name}: no visible text in print"
    assert set(light) == set(dark), f"{story_name}: different text is visible in print by theme"
    differ = [(p, light[p], dark[p]) for p in light if light[p] != dark[p]]
    assert not differ, (f"{story_name}: {len(differ)} of {len(light)} text elements print differently from dark "
                        f"than from light, e.g. {differ[:4]}")


# --- 3. the page is white edge to edge ------------------------------------------------------------------------------


@pytest.mark.parametrize("beforeprint", [True, False], ids=["with-beforeprint", "print-media-only"])
@pytest.mark.parametrize("theme", ["warm", "dark"])
@pytest.mark.parametrize("story_name", STORIES)
def test_html_and_body_print_white_in_either_theme(story_name, theme, beforeprint, context):
    page = _open(context, "runbook.html", story_name)
    _print(page, theme, beforeprint=beforeprint)
    bgs = page.evaluate("() => [getComputedStyle(document.documentElement).backgroundColor,"
                        " getComputedStyle(document.body).backgroundColor]")
    assert bgs == ["rgb(255, 255, 255)", "rgb(255, 255, 255)"], f"{story_name} from {theme}: html, body = {bgs}"


# --- 4. after printing, the screen theme comes back -----------------------------------------------------------------


@pytest.mark.parametrize("story_name", STORIES)
def test_afterprint_puts_the_reader_s_theme_and_the_theme_button_back(story_name, context):
    page = _open(context, "runbook.html", story_name)
    pressed = "() => document.getElementById('btnTheme').getAttribute('aria-pressed')"

    _start(page, "dark")
    assert page.evaluate(pressed) == "true"
    _print(page, "dark")
    assert (_theme(page), page.evaluate(pressed)) == ("warm", "false"), "print from dark is on the light theme"
    _afterprint(page)
    assert (_theme(page), page.evaluate(pressed)) == ("dark", "true"), "dark comes back after print"

    _print(page, "warm")
    assert (_theme(page), page.evaluate(pressed)) == ("warm", "false")
    _afterprint(page)
    assert (_theme(page), page.evaluate(pressed)) == ("warm", "false"), "light stays light after print"


@pytest.mark.parametrize("story_name", STORIES)
def test_a_second_beforeprint_does_not_lose_the_reader_s_dark_theme(story_name, context):
    """A browser may fire beforeprint again before afterprint; the theme saved is still the reader's own."""
    page = _open(context, "runbook.html", story_name)
    _print(page, "dark")
    page.evaluate("() => window.dispatchEvent(new Event('beforeprint'))")
    assert _theme(page) == "warm"
    _afterprint(page)
    assert _theme(page) == "dark"


# --- 5. the real print events ---------------------------------------------------------------------------------------


@pytest.mark.parametrize("story_name", STORIES)
def test_a_real_print_of_a_dark_talk_track_is_light_and_leaves_it_dark(story_name, context, tmp_path):
    """``page.pdf()`` (Chrome's Page.printToPDF) fires the real beforeprint and afterprint. A listener added after the
    page's own records the theme the print is made on."""
    page = _open(context, "runbook.html", story_name)
    _start(page, "dark")
    page.evaluate("""() => {
      window.__seen = {before: 0, after: 0, printedOn: null};
      addEventListener('beforeprint', () => { __seen.before++; __seen.printedOn = document.documentElement.dataset.theme; });
      addEventListener('afterprint', () => { __seen.after++; });
    }""")
    page.pdf(path=str(tmp_path / "talk_track.pdf"))
    seen = page.evaluate("() => window.__seen")
    assert (seen["before"], seen["after"]) == (1, 1), f"page.pdf fires each print event once: {seen}"
    assert seen["printedOn"] == "warm", f"{story_name}: the real print is made on theme {seen['printedOn']!r}"
    assert _theme(page) == "dark", "the reader's dark theme is back after the real print"


# --- 6. guard: the deck and the single file already print readable from dark ---------------------------------------


@pytest.mark.parametrize("which", ["deck.html", "deck_single_file.html"])
@pytest.mark.parametrize("story_name", STORIES)
def test_the_deck_and_the_single_file_print_readable_from_dark(story_name, which, context):
    """Already true before Task 14 (html-it's deck flips to light on beforeprint): it pins that the fix did not need
    them. Each slide's title and eyebrow reach AA, and every slide's text prints the same from dark as from light
    (the deck's own light-theme accents and small labels are what they are on screen, so no threshold copies them)."""
    page = _open(context, which, story_name)
    printed = {}
    for theme in ("warm", "dark"):
        _print(page, theme)
        assert _theme(page) == "warm", f"{which}: print from {theme} is on theme {_theme(page)!r}"
        if theme == "dark":
            measured = page.evaluate(_MEASURE, ["section.slide h1", "section.slide .eyebrow"])
            for sel, ms in measured.items():
                assert ms, f"{which}: no visible {sel!r} in print"
            misses = _misses(measured)
            assert not misses, f"{story_name} {which}: below {AA}:1 in dark print: {misses}"
        printed[theme] = {p: v for p, v in page.evaluate(_EVERY_TEXT).items() if "/SECTION:" in p}
        _afterprint(page)
    assert printed["warm"], f"{which}: no visible slide text in print"
    assert printed["warm"] == printed["dark"], f"{story_name} {which}: slide text prints differently from dark"
