/**
 * Ask Tellr, Task 6: the pointing model in `./pointing`.
 *
 * The stage marks every pointable element of the slide with data-tellr-point="<id>" (ids are
 * "0".."n-1" in document order over pointables only), and describes a pointed element as
 * { path, tag, label, text }. The path is the dot-joined 0-based element-child indices from
 * <body> of a body-context DOMParser parse; the server resolves the same path with html5lib
 * (Task 4), so both sides are tested against one shared fixture, tests/fixtures/pointer_paths.json.
 *
 * Sources, with later ones overriding earlier ones: the task-6 brief (the pointable rule, the
 * label table, chipLabel, Step 1), then PLAN-CORRECTIONS C28 and C32 and the Task 4 addendum's
 * "Task 6" bullet, then supervisor rulings X5-X8, X10 and X11. Each test name ends with the
 * source it pins.
 *
 * The pointable rule (brief): an element under <body> is pointable unless it is a direct child
 * of <body> or carries class `slide`; its tag is in inlineEdit.ts's INLINE set; its tag is one
 * of script style template noscript br; or it has an <svg> ancestor (the <svg> itself is
 * pointable). The fixture has no `pointable` field, so POINTABLE below states what that rule
 * gives for each fixture case (C32), including the two parser-parity probes (X11).
 *
 * Every parse here uses the body-context prefix, as the stage document and the server do. The
 * attribute names are written as literals, so a wrong exported constant cannot hide itself.
 */
import { readdirSync, readFileSync } from 'fs';
import { resolve } from 'path';
import { describe, expect, it } from 'vitest';
import pointerPaths from '../../../tests/fixtures/pointer_paths.json';
import { annotateEditableUnits, stripEditAnnotations } from './inlineEdit';
import {
  POINTED_ON_ATTR,
  POINT_ID_ATTR,
  annotatePointables,
  askPlaceholder,
  chipLabel,
  chipTooltip,
  describePoint,
  pointIdAt,
  type PointLabel,
  type PointedElement,
} from './pointing';

// ── fixtures ──────────────────────────────────────────────────────────────────

interface PathCase {
  name: string;
  html: string;
  path: string;
  tag: string;
}

const CASES = pointerPaths as PathCase[];

/**
 * What the brief's pointable rule gives for the element at each fixture case's path (C32).
 * The non-obvious entries:
 *   - footer-logo (img), chartjs-canvas (canvas): neither tag is in INLINE nor in the
 *     excluded five, so both are pointable.
 *   - legend-swatch-svg: the svg sits inside an inline <span>. The span is not pointable, but
 *     the rule only looks at the svg's own tag and at svg ancestors, so the svg is.
 *   - cover-svg-centre-circle, combo-chart-highlight-bar: inside an <svg>, so not pointable.
 *   - cover-title-line-break (br), footer-page and handles-text-span (span): INLINE.
 *   - leading-style-element: a direct child of <body> (and a <style>).
 *   - table-without-tbody-implied-tbody (tbody) and p-holding-div-stray-end-tag-p (an empty
 *     <p>): the rule excludes neither, so both are pointable (X11 overrides the Task 4
 *     addendum's suggestion).
 *   - comments-and-whitespace-list-item: an <li> inside a list unit is still pointable (only
 *     the list is an edit unit; pointing is a separate rule).
 *   - handles-asset-background: an empty <div> with a background image; nothing excludes it.
 */
const POINTABLE: Record<string, boolean> = {
  'kpi-cards-grid-title': true,
  'kpi-cards-grid-card-value': true,
  'kpi-cards-grid-footer-logo': true,
  'kpi-cards-grid-footer-page': false,
  'cover-svg': true,
  'cover-svg-centre-circle': false,
  'cover-title': true,
  'cover-title-line-break': false,
  'combo-chart-highlight-bar': false,
  'combo-chart-legend-swatch-svg': true,
  'combo-chart-table-implied-tbody-cell': true,
  'combo-chart-callout-paragraph': true,
  'chartjs-canvas': true,
  'chartjs-card-value': true,
  'table-without-tbody-cell': true,
  'table-without-tbody-implied-tbody': true,
  'p-holding-div-block': true,
  'p-holding-div-stray-end-tag-p': true,
  'p-holding-div-following-heading': true,
  'leading-style-element': false,
  'leading-style-title': true,
  'leading-style-paragraph': true,
  'comments-and-whitespace-title': true,
  'comments-and-whitespace-list-item': true,
  'foster-parented-div': true,
  'foster-parented-table-cell': true,
  'auto-closed-list-item': true,
  'auto-closed-paragraph': true,
  'handles-text-span': false,
  'handles-asset-background': true,
};

const CASE_ROWS: Array<[string, PathCase]> = CASES.map((c): [string, PathCase] => [c.name, c]);
const POINTABLE_ROWS = CASE_ROWS.filter(([name]) => POINTABLE[name] === true);
const NOT_POINTABLE_ROWS = CASE_ROWS.filter(([name]) => POINTABLE[name] === false);

const EXPORT_DIR = resolve(__dirname, '../../../tests/fixtures/export_fidelity/slides');
const EXPORT_SLIDES: Array<[string, string]> = readdirSync(EXPORT_DIR)
  .filter((name) => name.endsWith('.html'))
  .sort()
  .map((name): [string, string] => [name, readFileSync(resolve(EXPORT_DIR, name), 'utf8')]);

/** Each distinct slide in pointer_paths.json (several cases share one), then the 18 real slides. */
const SLIDES: Array<[string, string]> = [
  ...CASES.filter((c, i) => CASES.findIndex((d) => d.html === c.html) === i).map(
    (c): [string, string] => [`pointer_paths ${c.name}`, c.html],
  ),
  ...EXPORT_SLIDES,
];

// ── helpers ───────────────────────────────────────────────────────────────────

/** Body-context parse, as the stage document and Global Constraints do. */
function parse(html: string): Document {
  return new DOMParser().parseFromString('<!DOCTYPE html><body>' + html, 'text/html');
}

/** Walks element children from <body> along a dot-joined path; null when a step is missing. */
function walk(doc: Document, path: string): Element | null {
  let cur: Element = doc.body;
  for (const step of path.split('.')) {
    const next: Element | undefined = cur.children[Number(step)];
    if (!next) return null;
    cur = next;
  }
  return cur;
}

/** The dot-joined element-child index path of `el` from <body>. */
function elementPath(el: Element): string {
  const steps: number[] = [];
  let cur: Element = el;
  while (cur !== cur.ownerDocument.body) {
    const parent = cur.parentElement!;
    steps.unshift(Array.prototype.indexOf.call(parent.children, cur));
    cur = parent;
  }
  return steps.join('.');
}

/** The stage's order (X15): edit units first, then pointables. */
function annotate(html: string): { html: string; pointCount: number } {
  return annotatePointables(annotateEditableUnits(html).html);
}

/** The elements that carry data-tellr-point, in document order. */
function pointables(annotatedHtml: string): Element[] {
  return Array.from(parse(annotatedHtml).body.querySelectorAll('[data-tellr-point]'));
}

/**
 * Every element under <body>, as "path|tag|name=value|…" with its attributes sorted. With
 * `dropPoint`, the two point attributes are left out, so only everything else is compared.
 */
function attrMap(html: string, dropPoint = false): string[] {
  return Array.from(parse(html).body.querySelectorAll('*')).map((el) => {
    const attrs = Array.from(el.attributes)
      .filter((a) => !dropPoint || (a.name !== 'data-tellr-point' && a.name !== 'data-tellr-pointed-on'))
      .map((a) => `${a.name}=${a.value}`)
      .sort();
    return [elementPath(el), el.localName, ...attrs].join('|');
  });
}

/** Annotates `slide` and describes the element `selector` finds, which must be pointable. */
function described(slide: string, selector: string): PointedElement {
  const { html } = annotate(slide);
  const el = parse(html).querySelector(selector);
  expect(el, `no element ${selector}`).not.toBeNull();
  const id = el!.getAttribute('data-tellr-point');
  expect(id, `${selector} should be pointable`).not.toBeNull();
  const result = describePoint(html, id!);
  expect(result, `describePoint(…, ${JSON.stringify(id)})`).not.toBeNull();
  return result!;
}

/** The label of each selector's element, keyed by selector, so a failure shows every label. */
function labelsOf(slide: string, selectors: string[]): Record<string, PointLabel> {
  return Object.fromEntries(selectors.map((s) => [s, described(slide, s).label]));
}

// ── constants ─────────────────────────────────────────────────────────────────

describe('constants', () => {
  it('names the point id and the live outline attributes (brief Interfaces, X9)', () => {
    expect(POINT_ID_ATTR).toBe('data-tellr-point');
    expect(POINTED_ON_ATTR).toBe('data-tellr-pointed-on');
  });
});

// ── the shared fixture: browser and html5lib tree parity ──────────────────────

describe('tests/fixtures/pointer_paths.json (Review Focus 3, C32)', () => {
  it('loads all 30 cases, each exactly {name, html, path, tag} (Task 4 addendum)', () => {
    expect(CASES).toHaveLength(30);
    for (const c of CASES) expect(Object.keys(c).sort()).toEqual(['html', 'name', 'path', 'tag']);
    expect(new Set(CASES.map((c) => c.name)).size).toBe(30);
  });

  it('the name → pointable map covers every fixture name, and only those (C32)', () => {
    expect(Object.keys(POINTABLE).sort()).toEqual(CASES.map((c) => c.name).sort());
    // Both kinds occur, so neither loop below can pass vacuously.
    expect(POINTABLE_ROWS.length).toBeGreaterThan(0);
    expect(NOT_POINTABLE_ROWS.length).toBeGreaterThan(0);
  });

  it.each(CASE_ROWS)('%s: the path reaches its tag in a body-context DOMParser parse (Global Constraints)', (_name, c) => {
    const el = walk(parse(c.html), c.path);
    expect(el, `no element at ${c.path}`).not.toBeNull();
    expect(el!.localName.toLowerCase()).toBe(c.tag);
  });

  it.each(CASE_ROWS)(
    '%s: after annotatePointables the element at the path carries data-tellr-point iff the rule makes it pointable (brief pointable rule, X11)',
    (name, c) => {
      const { html } = annotate(c.html);
      const el = walk(parse(html), c.path);
      expect(el, `no element at ${c.path} in the annotated html`).not.toBeNull();
      expect(el!.localName.toLowerCase()).toBe(c.tag); // annotating moved nothing
      expect(el!.hasAttribute('data-tellr-point')).toBe(POINTABLE[name]);
    },
  );

  it.each(POINTABLE_ROWS)(
    '%s: describePoint gives back the fixture path and tag, and pointIdAt(path, tag) gives back the id (brief Step 1 round trip)',
    (_name, c) => {
      const { html } = annotate(c.html);
      const id = walk(parse(html), c.path)!.getAttribute('data-tellr-point');
      expect(id).toMatch(/^\d+$/);
      const result = describePoint(html, id!);
      expect(result).not.toBeNull();
      expect(result!.path).toBe(c.path);
      expect(result!.tag).toBe(c.tag);
      expect(pointIdAt(html, c.path, c.tag)).toBe(id);
    },
  );

  it.each(POINTABLE_ROWS)('%s: pointIdAt gives null for a wrong tag or a missing path (brief Step 1)', (_name, c) => {
    const { html } = annotate(c.html);
    expect(pointIdAt(html, c.path, c.tag === 'div' ? 'span' : 'div')).toBeNull();
    expect(pointIdAt(html, `${c.path}.999`, c.tag)).toBeNull();
    expect(pointIdAt(html, '999', c.tag)).toBeNull();
  });

  it.each(NOT_POINTABLE_ROWS)('%s: pointIdAt gives null at the path of an element that is not pointable', (_name, c) => {
    const { html } = annotate(c.html);
    expect(pointIdAt(html, c.path, c.tag)).toBeNull();
  });
});

// ── the pointable rule ────────────────────────────────────────────────────────

/**
 * Each clause of the rule once: a <section> body child (no class slide), the .slide root, a
 * nested element with class slide, inline marks, the five excluded tags, svg descendants (an
 * svg inside an inline span is still pointable), a list, a table with an implied tbody, an
 * img and a canvas.
 */
const RULE_SLIDE =
  '<section data-label="Ground"><div class="slide">' +
  '<h1 id="h">Title <span class="accent">accent</span></h1>' +
  '<div class="slide" id="nested-slide"><p id="p">Lead <b>bold</b><br>next <a href="#x">link</a></p></div>' +
  '<script>var x = 1;</script><style>.y { color: red; }</style><noscript>No script</noscript>' +
  '<template><p>In a template</p></template>' +
  '<svg id="art" width="10" height="10"><g><circle r="2"></circle></g></svg>' +
  '<p id="swatch">Swatch <span><svg id="sw" width="4" height="4"><rect width="4" height="4"></rect></svg></span></p>' +
  '<ul id="ul"><li id="li1">One</li><li id="li2">Two</li></ul>' +
  '<table id="tbl"><tr id="tr"><td id="td">1</td></tr></table>' +
  '<div id="card"><img id="img" src="data:," alt=""><canvas id="cv"></canvas></div>' +
  '</div></section>';

describe('annotatePointables: the pointable rule (brief)', () => {
  it('marks exactly the pointables, numbered "0".."n-1" in document order, and counts them', () => {
    const { html, pointCount } = annotate(RULE_SLIDE);
    const els = pointables(html);
    expect(els.map((el) => el.localName + (el.id ? `#${el.id}` : ''))).toEqual([
      'h1#h',
      'p#p',
      'svg#art',
      'p#swatch',
      'svg#sw',
      'ul#ul',
      'li#li1',
      'li#li2',
      'table#tbl',
      'tbody',
      'tr#tr',
      'td#td',
      'div#card',
      'img#img',
      'canvas#cv',
    ]);
    expect(els.map((el) => el.getAttribute('data-tellr-point'))).toEqual(els.map((_, i) => String(i)));
    expect(pointCount).toBe(15);
  });

  it('never marks a body child, an element with class slide, an inline tag, script/style/template/noscript/br, or anything inside an svg', () => {
    const doc = parse(annotate(RULE_SLIDE).html);
    for (const selector of [
      'body > section',
      'body > section > .slide',
      '#nested-slide',
      'span',
      'b',
      'br',
      'a',
      'script',
      'style',
      'noscript',
      'template',
      'g',
      'circle',
      'rect',
    ]) {
      const found = Array.from(doc.querySelectorAll(selector));
      expect(found.length, `${selector} is in the slide`).toBeGreaterThan(0);
      for (const el of found) expect(el.hasAttribute('data-tellr-point'), selector).toBe(false);
    }
  });
});

// ── labels ────────────────────────────────────────────────────────────────────

describe('describePoint labels: one test per label, the first match wins (brief label table, X7)', () => {
  it('Title: h1, h2, and any class token containing "title" in any case; before List, Chart and Box', () => {
    const slide =
      '<div class="slide"><h1 id="h1">Main title</h1><h2 id="h2">Section</h2><H2 id="upper">Upper-case tag</H2>' +
      '<p id="dk" class="dk-title">Deck title class</p><div id="camel" class="hero slideTitle">Camel case</div>' +
      '<p id="sub" class="lead SUBTITLE">Upper-case class</p>' +
      '<ul id="ul" class="dk-title"><li>Listed</li></ul><canvas id="cv" class="chart-title"></canvas>' +
      '<h2 id="h2box"><div>Block inside</div></h2>' +
      '<h3 id="h3">Third level</h3><p id="attr" title="Tooltip" data-title="x">An attribute, not a class</p></div>';
    expect(
      labelsOf(slide, ['#h1', '#h2', '#upper', '#dk', '#camel', '#sub', '#ul', '#cv', '#h2box', '#h3', '#attr']),
    ).toEqual({
      '#h1': 'Title',
      '#h2': 'Title',
      '#upper': 'Title',
      '#dk': 'Title',
      '#camel': 'Title',
      '#sub': 'Title',
      '#ul': 'Title',
      '#cv': 'Title',
      '#h2box': 'Title',
      '#h3': 'Text',
      '#attr': 'Text',
    });
  });

  it('List: ul and ol, nested or not; an li is not a List', () => {
    const slide =
      '<div class="slide"><ul id="ul"><li id="li">One</li><li>Two</li></ul><ol id="ol"><li>First</li></ol>' +
      '<ul id="outer"><li>Outer<ul id="inner"><li>Inner</li></ul></li></ul></div>';
    expect(labelsOf(slide, ['#ul', '#ol', '#outer', '#inner', '#li'])).toEqual({
      '#ul': 'List',
      '#ol': 'List',
      '#outer': 'List',
      '#inner': 'List',
      '#li': 'Text',
    });
  });

  it('Table: table, thead, tbody, tr, td and th, even when they hold text; a caption is not', () => {
    const slide =
      '<div class="slide"><table id="table"><caption id="cap">Caption</caption>' +
      '<thead id="thead"><tr id="tr1"><th id="th">Metric</th></tr></thead>' +
      '<tbody id="tbody"><tr id="tr2"><td id="td">1,240</td></tr></tbody></table></div>';
    expect(labelsOf(slide, ['#table', '#thead', '#tbody', '#tr1', '#th', '#tr2', '#td', '#cap'])).toEqual({
      '#table': 'Table',
      '#thead': 'Table',
      '#tbody': 'Table',
      '#tr1': 'Table',
      '#th': 'Table',
      '#tr2': 'Table',
      '#td': 'Table',
      '#cap': 'Text',
    });
  });

  it('Chart: a canvas, or an element whose only element descendant is one canvas', () => {
    const slide =
      '<div class="slide"><canvas id="cv"></canvas><div id="wrap" class="chart"><canvas></canvas></div>' +
      '<div id="spaced">\n  <canvas></canvas>\n</div>' +
      '<div id="outer"><div id="mid"><canvas></canvas></div></div>' +
      '<div id="legend"><canvas></canvas><p>Legend</p></div></div>';
    expect(labelsOf(slide, ['#cv', '#wrap', '#spaced', '#mid', '#outer', '#legend'])).toEqual({
      '#cv': 'Chart',
      '#wrap': 'Chart',
      '#spaced': 'Chart',
      '#mid': 'Chart',
      '#outer': 'Box', // two element descendants: the div and the canvas
      '#legend': 'Box',
    });
  });

  it('Image: an img; a box holding only an img is not', () => {
    const slide =
      '<div class="slide"><img id="img" src="data:," alt="Logo"><div id="frame"><img src="data:," alt=""></div></div>';
    expect(labelsOf(slide, ['#img', '#frame'])).toEqual({ '#img': 'Image', '#frame': 'Box' });
  });

  it('Shape: an svg, including one inside an inline span; a box holding only an svg is not', () => {
    const slide =
      '<div class="slide"><svg id="svg" width="20" height="20"><circle cx="10" cy="10" r="5"></circle></svg>' +
      '<div id="holder"><svg width="4" height="4"></svg></div>' +
      '<p id="swatch">Swatch <span><svg id="sw" width="4" height="4"></svg></span></p></div>';
    expect(labelsOf(slide, ['#svg', '#sw', '#holder', '#swatch'])).toEqual({
      '#svg': 'Shape',
      '#sw': 'Shape',
      '#holder': 'Box',
      '#swatch': 'Box', // text, but the svg is not inline, so it has a block child
    });
  });

  it('Text: an element whose subtree holds text and only inline elements (C28 isInlineOnly)', () => {
    const slide =
      '<div class="slide"><p id="p">Body <b>bold</b>, <i>lean</i> and <a href="#n">a link</a><br>next line</p>' +
      '<h3 id="h3">Heading three</h3><div id="k" class="k">Revenue</div>' +
      '<ul><li id="li">Bullet <span class="accent">text</span></li></ul><blockquote id="q">A quote</blockquote></div>';
    expect(labelsOf(slide, ['#p', '#h3', '#k', '#li', '#q'])).toEqual({
      '#p': 'Text',
      '#h3': 'Text',
      '#k': 'Text',
      '#li': 'Text',
      '#q': 'Text',
    });
  });

  it('Box: everything else (a card of blocks, an empty or blank element, text beside an img)', () => {
    const slide =
      '<div class="slide"><div id="card" class="card"><div class="k">Revenue</div><div class="v">$1,240M</div></div>' +
      '<div id="empty" class="logo" style="background-image:url(data:,)"></div><p id="emptyp"></p>' +
      '<div id="blank">   </div><p id="withimg">Logo <img src="data:," alt=""></p></div>';
    expect(labelsOf(slide, ['#card', '#empty', '#emptyp', '#blank', '#withimg'])).toEqual({
      '#card': 'Box',
      '#empty': 'Box',
      '#emptyp': 'Box',
      '#blank': 'Box',
      '#withimg': 'Box',
    });
  });
});

// ── describePoint: shape and text ─────────────────────────────────────────────

describe('describePoint: the description and its text (brief, X5, X6)', () => {
  it('returns exactly { path, tag, label, text, name } for a pointable id, and null for an unknown one', () => {
    const slide = '<div class="slide"><h1>Old title</h1><div class="card"><p>Card <b>note</b></p></div></div>';
    const { html } = annotate(slide);
    expect(describePoint(html, '0')).toEqual({ path: '0.0', tag: 'h1', label: 'Title', text: 'Old title', name: 'Old title' });
    expect(describePoint(html, '1')).toEqual({ path: '0.1', tag: 'div', label: 'Box', text: 'Card note', name: 'Card note' });
    expect(describePoint(html, '2')).toEqual({ path: '0.1.0', tag: 'p', label: 'Text', text: 'Card note', name: 'Card note' });
    for (const id of ['3', '99', '-1', '', 'x"]']) expect(describePoint(html, id), JSON.stringify(id)).toBeNull();
  });

  it('is the rendered text: text inside script, style, template and noscript is skipped (X5)', () => {
    const slide =
      '<div class="slide"><div id="card" class="chart-card"><p>Revenue</p> ' +
      '<script>new Chart(document.getElementById("c"), { type: "bar", data: secret });</script> ' +
      '<style>.chart-card { color: red; }</style> <noscript>Enable JavaScript</noscript> ' +
      '<template><p>Template text</p></template> <p>grew 12%</p></div></div>';
    expect(described(slide, '#card').text).toBe('Revenue grew 12%');
  });

  const textOf = (inner: string) => described(`<div class="slide"><p id="t">${inner}</p></div>`, '#t').text;

  it('collapses every run of whitespace to one space and trims (X6)', () => {
    expect(textOf('  Revenue \n\t grew   12%  ')).toBe('Revenue grew 12%');
    expect(textOf('Line one<br>\n   Line <b> two </b>')).toBe('Line one Line two');
  });

  it('80 code points or fewer are unchanged; more are cut to the first 80 plus "…" (brief, X6)', () => {
    expect(textOf('a'.repeat(80))).toBe('a'.repeat(80));
    expect(textOf('a'.repeat(81))).toBe('a'.repeat(80) + '…');
    expect(textOf('b'.repeat(200))).toBe('b'.repeat(80) + '…');
    expect(Array.from(textOf('b'.repeat(200)))).toHaveLength(81);
  });

  it('collapses before it counts, so whitespace never causes a cut (X6)', () => {
    const collapsedTo80 = 'a'.repeat(40) + ' \n\n      ' + 'b'.repeat(39);
    expect(textOf(collapsedTo80)).toBe('a'.repeat(40) + ' ' + 'b'.repeat(39));
  });

  it('counts and cuts by code point, so a surrogate pair is never split (X6)', () => {
    const emoji = '\u{1F600}'; // two UTF-16 units, one code point
    // 80 code points (81 UTF-16 units): not cut.
    expect(textOf('a'.repeat(79) + emoji)).toBe('a'.repeat(79) + emoji);
    // 81 code points: the emoji is the 80th and is kept whole.
    expect(textOf('a'.repeat(79) + emoji + 'b')).toBe('a'.repeat(79) + emoji + '…');
    const cut = textOf(emoji.repeat(81));
    expect(cut).toBe(emoji.repeat(80) + '…');
    expect(/[\uD800-\uDBFF](?![\uDC00-\uDFFF])|(?<![\uD800-\uDBFF])[\uDC00-\uDFFF]/.test(cut)).toBe(false);
  });
});

// ── describePoint: the name (what the chip shows) ─────────────────────────────

describe('describePoint name: the first line of the element\'s own words, for the chip', () => {
  const nameOf = (slide: string, selector: string) => described(slide, selector).name;

  it('a card names itself by its first block of text, not its whole text', () => {
    const card =
      '<div class="slide"><div id="card" class="card"><div class="row"><div class="name">Drukhari</div>' +
      '<span class="tag">PARTIAL</span></div><p>The Webway, ruled from Commorragh.</p></div></div>';
    expect(nameOf(card, '#card')).toBe('Drukhari');
    expect(described(card, '#card').text).toBe('Drukhari PARTIAL The Webway, ruled from Commorragh.');
  });

  it('a list names itself by its first item, and a column by its heading', () => {
    const column =
      '<div class="slide"><div id="col"><p class="head">IMPERIUM: A NECESSARY DANGER</p>' +
      '<ul id="l"><li>Astropaths carry messages</li><li>Second</li></ul></div></div>';
    expect(nameOf(column, '#l')).toBe('Astropaths carry messages');
    expect(nameOf(column, '#col')).toBe('IMPERIUM: A NECESSARY DANGER');
  });

  it('inline runs inside the first block stay together, and blank blocks are skipped', () => {
    const slide = '<div class="slide"><div id="b"><p>   </p><p>Profitable <b>growth</b> ahead</p></div></div>';
    expect(nameOf(slide, '#b')).toBe('Profitable growth ahead');
  });

  it('more than 32 code points are cut at the last space and end with "…"', () => {
    const slide =
      '<div class="slide"><h1 id="t">The Imperium endures the warp; Chaos lives in it</h1>' +
      '<p id="p">Navigators guide every warp drive through the Immaterium</p>' +
      `<p id="long">${'x'.repeat(40)}</p></div>`;
    expect(nameOf(slide, '#t')).toBe('The Imperium endures the warp;…');
    expect(nameOf(slide, '#p')).toBe('Navigators guide every warp…');
    expect(nameOf(slide, '#long')).toBe('x'.repeat(32) + '…'); // no space to cut at: a hard cut
    expect(nameOf('<div class="slide"><p id="e">' + 'y'.repeat(32) + '</p></div>', '#e')).toBe('y'.repeat(32));
  });

  it('charts, images, shapes and boxes with no words have no name', () => {
    const slide =
      '<div class="slide"><canvas id="c"></canvas><img id="i" src="data:," alt="Logo">' +
      '<svg id="s"><text>Arrow label</text></svg><div id="e" class="logo"></div></div>';
    for (const sel of ['#c', '#i', '#s', '#e']) expect(nameOf(slide, sel), sel).toBe('');
  });
});

// ── pointIdAt ─────────────────────────────────────────────────────────────────

describe('pointIdAt (brief)', () => {
  const SLIDE = '<div class="slide"><h1>T</h1><p>Body <span>x</span></p></div>';

  it('finds a pointable by path and tag, and gives null for a wrong tag, a missing path or a non-pointable', () => {
    const { html } = annotate(SLIDE);
    expect(pointIdAt(html, '0.0', 'h1')).toBe('0');
    expect(pointIdAt(html, '0.1', 'p')).toBe('1');
    expect(pointIdAt(html, '0.0', 'p')).toBeNull();
    expect(pointIdAt(html, '0.2', 'p')).toBeNull();
    expect(pointIdAt(html, '0.0.0', 'h1')).toBeNull();
    expect(pointIdAt(html, '0.1.0', 'span')).toBeNull(); // inline: not pointable
    expect(pointIdAt(html, '0', 'div')).toBeNull(); // the .slide root
  });

  it('gives null for a malformed path, as the server resolver does for a malformed step (Task 4 addendum parity)', () => {
    const { html } = annotate(SLIDE);
    // '.0', '0.' and '0. 0' would reach the h1 if an empty or padded step were read as 0.
    for (const path of ['', '.0', '0.', '0..0', '0.-1', '0.x', '0. 0']) {
      expect(pointIdAt(html, path, 'h1'), JSON.stringify(path)).toBeNull();
    }
  });
});

// ── chipLabel ─────────────────────────────────────────────────────────────────

describe('chipLabel: the exact chip copy (brief, Global Constraints, X10)', () => {
  const el = (label: PointLabel, name = ''): PointedElement => ({ path: '0.1', tag: 'div', label, text: name, name });
  const DOT = '·'; // the middle dot of "Slide 3 · Title"

  it('one element with a name: "Slide n · “<name>”"', () => {
    expect(chipLabel(4, [el('Box', 'Drukhari')])).toBe(`Slide 4 ${DOT} “Drukhari”`);
    expect(chipLabel(3, [el('Title', 'Profitable growth')])).toBe(`Slide 3 ${DOT} “Profitable growth”`);
  });

  it('one element with no name: "Slide n · <label>"', () => {
    expect(chipLabel(12, [el('Chart')])).toBe(`Slide 12 ${DOT} Chart`);
    expect(chipLabel(1, [el('Box')])).toBe(`Slide 1 ${DOT} Box`);
  });

  it('accepts the stored chat shape, where an old message has no name', () => {
    expect(chipLabel(2, [{ label: 'Title' }])).toBe(`Slide 2 ${DOT} Title`);
    expect(chipLabel(2, [{ label: 'Text', name: 'Hello' }])).toBe(`Slide 2 ${DOT} “Hello”`);
  });

  it('three elements: "Slide n · 3 items" (and two: "2 items")', () => {
    expect(chipLabel(3, [el('Title'), el('Text'), el('Chart')])).toBe(`Slide 3 ${DOT} 3 items`);
    expect(chipLabel(7, [el('Table'), el('Table')])).toBe(`Slide 7 ${DOT} 2 items`);
  });

  it('no elements: "Slide n", never "0 items" (X10)', () => {
    expect(chipLabel(4, [])).toBe('Slide 4');
  });
});

describe('chipTooltip and askPlaceholder: the same words in the hover text and the input', () => {
  it('the tooltip lists each element by its name, or its label when it has none', () => {
    expect(chipTooltip([{ label: 'Box', name: 'Drukhari' }, { label: 'Chart' }, { label: 'Box', name: 'Necrons' }]))
      .toBe('“Drukhari”, Chart, “Necrons”');
    expect(chipTooltip([])).toBe('');
  });

  it('the placeholder names one element, or says "this <label>" when it has no name', () => {
    expect(askPlaceholder([{ label: 'Box', name: 'Drukhari' }])).toBe('Ask Tellr about “Drukhari”…');
    expect(askPlaceholder([{ label: 'Chart' }])).toBe('Ask Tellr about this chart…');
    expect(askPlaceholder([{ label: 'Box' }, { label: 'Box', name: 'x' }])).toBe('Ask Tellr about these 2 items…');
  });
});

// ── stale marks, idempotence and the strip identity ───────────────────────────

describe('annotatePointables discards stale marks and changes nothing else (X8)', () => {
  it('a stale id or outline in its input cannot misdirect a point', () => {
    const clean = '<div class="slide"><h1>Title</h1><p>Body <span>x</span></p><ul><li>a</li></ul></div>';
    const edited = annotateEditableUnits(clean).html;
    const doc = parse(edited);
    doc.querySelector('.slide')!.setAttribute('data-tellr-point', '9'); // not pointable
    doc.querySelector('span')!.setAttribute('data-tellr-point', '0'); // not pointable, a duplicate id
    doc.querySelector('h1')!.setAttribute('data-tellr-point', '5'); // pointable, the wrong id
    doc.querySelector('li')!.setAttribute('data-tellr-pointed-on', '');
    doc.querySelector('p')!.setAttribute('data-tellr-pointed-on', '');
    const stale = doc.body.innerHTML;

    const fresh = annotatePointables(edited);
    const got = annotatePointables(stale);
    expect(fresh.pointCount).toBe(4); // h1, p, ul, li
    expect(got.pointCount).toBe(4);
    expect(attrMap(got.html)).toEqual(attrMap(fresh.html));
    expect(got.html).not.toContain('data-tellr-pointed-on');
    const out = parse(got.html);
    expect(out.querySelector('.slide')!.hasAttribute('data-tellr-point')).toBe(false);
    expect(out.querySelector('span')!.hasAttribute('data-tellr-point')).toBe(false);
    expect(out.querySelector('h1')!.getAttribute('data-tellr-point')).toBe('0');
  });

  it.each(SLIDES)('%s: ids run "0".."n-1" in document order and pointCount is n', (_name, html) => {
    const { html: annotated, pointCount } = annotate(html);
    const els = pointables(annotated);
    expect(pointCount).toBeGreaterThan(0);
    expect(els).toHaveLength(pointCount);
    expect(els.map((el) => el.getAttribute('data-tellr-point'))).toEqual(els.map((_, i) => String(i)));
    expect(annotated).not.toContain('data-tellr-pointed-on');
  });

  it.each(SLIDES)('%s: the edit annotations, every other attribute and the tree are left as they were', (_name, html) => {
    const edited = annotateEditableUnits(html).html;
    expect(attrMap(annotatePointables(edited).html, true)).toEqual(attrMap(edited));
  });

  it.each(SLIDES)('%s: stripEditAnnotations(annotatePointables(a).html) === stripEditAnnotations(a)', (_name, html) => {
    const edited = annotateEditableUnits(html).html;
    expect(stripEditAnnotations(annotatePointables(edited).html)).toBe(stripEditAnnotations(edited));
  });

  it.each(SLIDES)('%s: annotating twice gives the same marks as annotating once', (_name, html) => {
    const once = annotate(html);
    const twice = annotatePointables(once.html);
    expect(twice.pointCount).toBe(once.pointCount);
    expect(attrMap(twice.html)).toEqual(attrMap(once.html));
  });

  it.each(SLIDES)(
    '%s: every pointable round-trips: its path walks back to it in the saved html, and pointIdAt(path, tag) gives its id',
    (_name, html) => {
      const { html: annotated } = annotate(html);
      const saved = parse(stripEditAnnotations(annotated));
      for (const el of pointables(annotated)) {
        const id = el.getAttribute('data-tellr-point')!;
        const result = describePoint(annotated, id);
        expect(result, `describePoint(${id})`).not.toBeNull();
        expect(result!.path, `id ${id}`).toBe(elementPath(el));
        expect(result!.tag, `id ${id}`).toBe(el.localName.toLowerCase());
        expect(walk(saved, result!.path)?.localName.toLowerCase(), `id ${id} in the saved html`).toBe(result!.tag);
        expect(pointIdAt(annotated, result!.path, result!.tag), `id ${id}`).toBe(id);
      }
    },
  );
});

// ── Hand layout (movable boxes, Task 3): spacers ──────────────────────────────
//
// Deleting an element in flow leaves a spacer with its footprint, so its neighbours keep their
// places (spec §6.8). C11: the spacer keeps the deleted element's own tag and class, carries
// data-tellr-hand-made="spacer", aria-hidden="true" and a hidden inline style, and has no
// children. It renders nothing and must not be selectable, so it is not pointable (R12). Every
// other hand-made kind (text, box, copy) stays pointable. Sources: spec §6.8, PLAN-CORRECTIONS
// C11, supervisor ruling R12.

describe('hand-made spacers (Task 3: R12, C11)', () => {
  const SPACER_STYLE = 'visibility:hidden;box-sizing:border-box;flex:none;width:212px;height:96px;margin:0px 0px 0px 0px';
  const spacer = (tagName: string, cls: string) =>
    `<${tagName} class="${cls}" data-tellr-hand-made="spacer" aria-hidden="true" style="${SPACER_STYLE}"></${tagName}>`;
  const SLIDE =
    '<div class="slide"><h2 class="title">Flow</h2>' +
    `<div class="ad-row"><div class="ad-card">Ingest</div>${spacer('div', 'ad-card')}<div class="ad-card">Train</div></div>` +
    `<ul class="dk-list"><li class="hi">One</li>${spacer('li', 'hi')}<li class="hi">Three</li></ul>` +
    `<table><tbody><tr><td>a</td>${spacer('td', 'cell')}<td>c</td></tr></tbody></table>` +
    '</div>';

  it('a spacer is not pointable: no point id, the rest number "0".."n-1" in document order, pointIdAt at its path is null', () => {
    const { html, pointCount } = annotate(SLIDE);
    const doc = parse(html);
    const spacers = Array.from(doc.querySelectorAll('[data-tellr-hand-made="spacer"]'));
    expect(spacers.map((el) => el.localName)).toEqual(['div', 'li', 'td']);
    for (const el of spacers) {
      expect(el.hasAttribute('data-tellr-point'), el.localName).toBe(false);
      expect(pointIdAt(html, elementPath(el), el.localName), el.localName).toBeNull();
    }
    const marked = pointables(html).map((el) => [el.getAttribute('data-tellr-point'), el.localName, el.textContent]);
    expect(marked).toEqual([
      ['0', 'h2', 'Flow'],
      ['1', 'div', 'IngestTrain'],
      ['2', 'div', 'Ingest'],
      ['3', 'div', 'Train'],
      ['4', 'ul', 'OneThree'],
      ['5', 'li', 'One'],
      ['6', 'li', 'Three'],
      ['7', 'table', 'ac'],
      ['8', 'tbody', 'ac'],
      ['9', 'tr', 'ac'],
      ['10', 'td', 'a'],
      ['11', 'td', 'c'],
    ]);
    expect(pointCount).toBe(12);
    // Its neighbours still point by path: the spacer keeps its slot in the element-child indices.
    const train = doc.querySelectorAll('.ad-card')[2];
    expect(pointIdAt(html, elementPath(train), 'div')).toBe('3');
  });

  it('a hand-made box, text box or copy is still pointable (R12)', () => {
    const slide =
      '<div class="slide"><h2>T</h2>' +
      '<div data-tellr-hand-made="box" data-tellr-hand="position left top width height" style="position: absolute; left: 10px; top: 10px; width: 100px; height: 50px"></div>' +
      '<div data-tellr-hand-made="text" style="position: absolute; left: 10px; top: 80px">Note</div>' +
      '<div class="ad-card" data-tellr-hand-made="copy" style="position: absolute; left: 30px; top: 30px">Copy</div>' +
      '</div>';
    const { html, pointCount } = annotate(slide);
    expect(pointCount).toBe(4);
    const made = Array.from(parse(html).querySelectorAll('[data-tellr-hand-made]'));
    expect(made.map((el) => [el.getAttribute('data-tellr-hand-made'), el.getAttribute('data-tellr-point')])).toEqual([
      ['box', '1'],
      ['text', '2'],
      ['copy', '3'],
    ]);
  });
});
