# ruff: noqa: F811 — fixtures are imported, then requested by name.
"""The openness heroes in a real browser (deck-quality plan, Task A5, Step 3).

Each fixture of ``tests/unit/fixtures/htmlit_general/openness/`` is served through Tellr's file route and framed by
the hand-layout host of ``test_htmlit_box_layout_browser.py`` at 1360 by 765 with ``&builds=off`` (every topic shows
whole), in the light theme. On the visual topic's settled view:

1. neither the section nor its ``.stage`` overflows (``scrollHeight <= clientHeight``, ``scrollWidth <= clientWidth``);
2. every drawn part of the hero (each node, stack layer, row, group, stack, grid and lane) has a box larger than 0 by 0
   that sits inside the stage, and there are at least as many of them as the tree has parts;
3. the hero's box (``.hero.vis``) covers at least 45% of the stage's area;
4. no two node boxes (``.node``, stack ``.layer``) overlap;
5. no word inside a node box breaks across lines (a word whose text range has line boxes at more than one height),
   so a row's shares and the fit leave every word room on its line.

With ``HTMLIT_OPENNESS_SHOTS`` set to a project folder, each test also saves one screenshot of the 1360 by 765 frame
to disk, at a path from ``<HTMLIT_SHOT_TOOL, default vibe-screenshots.sh> name``, and adds a line to that folder's ``screenshots/MANIFEST.md``.

Attach-only: the module skips unless ``SHARED_BROWSER_CDP`` is set (the ``browser`` fixture of
``test_htmlit_general_browser.py``, never a launch); one new context per test, closed after it. Every CSP violation
and page error in a test's context fails it (the ``context`` fixture).
"""
from __future__ import annotations

import datetime
import os
import pathlib
import subprocess

import pytest

from tests.unit.test_htmlit_box_layout_browser import (
    _goto,
    _host,
    _settle,
    context,  # noqa: F401  (fixture)
    frame_query,  # noqa: F401  (fixture)
    server,  # noqa: F401  (fixture)
)
from tests.unit.test_htmlit_general_browser import (
    _OVERFLOW_JS,
    _at,
    _put,
    _sec,
    browser,  # noqa: F401  (fixture)
)
from tests.unit.test_htmlit_visual_openness import SLUGS, _children, openness_story, visual_topic

CDP = os.environ.get("SHARED_BROWSER_CDP")
pytestmark = [
    pytest.mark.network,
    pytest.mark.skipif(not CDP, reason="attach-only: runs only on the shared browser (SHARED_BROWSER_CDP)"),
]

SHOTS = os.environ.get("HTMLIT_OPENNESS_SHOTS")
SHOT_TOOL = os.environ.get("HTMLIT_SHOT_TOOL", "vibe-screenshots.sh")

PARTS = ".node, .layer, .vrow, .vgroup, .stack, .vgrid, .vtrack, .compare, .vstates"
NODES = ".node, .layer"
HERO_SHARE = 0.45

_GEOMETRY_JS = (
    "([s, parts, nodes]) => { var sec = document.querySelector(s), stage = sec.querySelector(':scope > .stage'),"
    " hero = stage && stage.querySelector(':scope > .hero.vis');"
    " if (!stage || !hero) return {error: 'no .stage > .hero.vis'};"
    " function box(el) { var r = el.getBoundingClientRect();"
    " return {x: r.left, y: r.top, r: r.right, b: r.bottom, w: r.width, h: r.height}; }"
    " function name(el) { var t = (el.textContent || '').replace(/\\s+/g, ' ').trim().slice(0, 40);"
    " return el.tagName.toLowerCase() + '.' + el.className.replace(/\\s+/g, '.') + ' \"' + t + '\"'; }"
    " var st = box(stage), hb = box(hero), out = {parts: 0, empty: [], outside: [], overlaps: [],"
    " share: (hb.w * hb.h) / (st.w * st.h)};"
    " hero.querySelectorAll(parts).forEach(function (el) { var b = box(el); out.parts += 1;"
    " if (!(b.w > 0 && b.h > 0)) out.empty.push(name(el));"
    " else if (b.x < st.x - 1 || b.y < st.y - 1 || b.r > st.r + 1 || b.b > st.b + 1)"
    " out.outside.push(name(el) + ' ' + JSON.stringify([Math.round(b.x - st.x), Math.round(b.y - st.y),"
    " Math.round(st.r - b.r), Math.round(st.b - b.b)])); });"
    " var ns = Array.prototype.slice.call(hero.querySelectorAll(nodes));"
    " for (var i = 0; i < ns.length; i++) for (var j = i + 1; j < ns.length; j++) {"
    " var a = box(ns[i]), c = box(ns[j]);"
    " var dx = Math.min(a.r, c.r) - Math.max(a.x, c.x), dy = Math.min(a.b, c.b) - Math.max(a.y, c.y);"
    " if (dx > 1 && dy > 1) out.overlaps.push(name(ns[i]) + ' x ' + name(ns[j])); }"
    " out.nodes = ns.length; return out; }")

# The words inside the hero's node boxes that wrap mid-word: one Range per word of each shown text node, and a word
# whose client rects sit at more than one height is broken across lines.
_BROKEN_WORDS_JS = (
    "([s, nodes]) => { var hero = document.querySelector(s).querySelector(':scope > .stage > .hero.vis'), out = [];"
    " hero.querySelectorAll(nodes).forEach(function (el) {"
    " var walk = document.createTreeWalker(el, NodeFilter.SHOW_TEXT), t;"
    " while ((t = walk.nextNode())) { var re = /\\S+/g, m;"
    " while ((m = re.exec(t.data))) { var r = document.createRange(); r.setStart(t, m.index);"
    " r.setEnd(t, m.index + m[0].length);"
    " var tops = Array.prototype.filter.call(r.getClientRects(), function (b) { return b.width > 0 && b.height > 0; })"
    ".map(function (b) { return b.top; });"
    " if (tops.length > 1 && Math.max.apply(null, tops) - Math.min.apply(null, tops) > 2) out.push(m[0]); } } });"
    " return out; }")


def _tree_parts(part) -> int:
    return 1 + sum(_tree_parts(c) for c in _children(part))


def _shot(page, slug: str) -> None:
    """One screenshot of the 1360 by 765 frame, to disk only, with its manifest line."""
    if not SHOTS:
        return
    path = subprocess.run([SHOT_TOOL, "name", SHOTS, f"a5-openness-{slug}"], check=True, capture_output=True,
                          text=True).stdout.strip()
    page.locator("iframe").screenshot(path=path)
    manifest = pathlib.Path(SHOTS) / "screenshots" / "MANIFEST.md"
    when = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    with manifest.open("a", encoding="utf-8") as fh:
        fh.write(f"- {path} : Task A5 openness hero `{slug}` (tests/unit/fixtures/htmlit_general/openness/{slug}.json),"
                 f" settled, light theme, 1360x765 frame. Captured {when}.\n")


@pytest.mark.parametrize("slug", SLUGS)
def test_the_hero_fits_the_canvas_settled_in_the_light_theme(slug, server, context):
    story = openness_story(slug)
    t = visual_topic(story)
    tid = t["id"]
    page, deck = _host(server, context, f"?session={_put(f'a5-openness-{slug}', story)}")
    deck.evaluate("() => { document.documentElement.setAttribute('data-theme', 'warm'); }")
    assert deck.evaluate("document.documentElement.getAttribute('data-theme')") != "dark"
    _goto(page, deck, tid)
    _settle(deck)
    assert _at(deck) == (tid, "settled")
    assert deck.evaluate("(s) => document.querySelector(s).dataset.visual", _sec(tid)) not in (None, "none")
    _shot(page, slug)

    fit = deck.evaluate(_OVERFLOW_JS, [_sec(tid), None])
    assert "error" not in fit, fit
    assert fit["over"] == {}, f"{slug}: overflow (CSS px past the box): {fit['over']}"

    got = deck.evaluate(_GEOMETRY_JS, [_sec(tid), PARTS, NODES])
    assert "error" not in got, got
    assert got["parts"] >= _tree_parts(t["visual"]["hero"]), f"{slug}: {got['parts']} drawn parts"
    assert got["empty"] == [], f"{slug}: parts with no box: {got['empty']}"
    assert got["outside"] == [], f"{slug}: parts outside the stage [left, top, right, bottom gap]: {got['outside']}"
    assert got["share"] >= HERO_SHARE, f"{slug}: the hero covers {got['share']:.0%} of the stage"
    assert got["overlaps"] == [], f"{slug}: node boxes overlap: {got['overlaps']}"
    broken = deck.evaluate(_BROKEN_WORDS_JS, [_sec(tid), NODES])
    assert broken == [], f"{slug}: words broken across lines inside a node: {broken}"
