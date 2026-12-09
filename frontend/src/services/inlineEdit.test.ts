/**
 * In-place text editing, Task 1: the editing model in `./inlineEdit`.
 *
 * The stage and the iframe edit bridge (Tasks 2-5) build on three functions:
 *   - annotateEditableUnits marks each editable unit with data-tellr-edit="<id>" and
 *     data-tellr-edit-kind="text|list". Ids are "0".."n-1" in document order.
 *   - mergeUnitEdit sanitises one unit's edited innerHTML, writes it into the annotated
 *     copy and keeps every annotation.
 *   - stripEditAnnotations removes both attributes, giving the HTML that is saved.
 *
 * Sources, with later ones overriding earlier ones: the task-1 brief (the unit rule, the
 * sanitiser, the Step 1 cases), then PLAN-CORRECTIONS C7-C12, then supervisor rulings
 * S1-S10. Each test name ends with the source it pins.
 *
 * The assertions read the annotated or saved HTML, either as a DOM or as the exact
 * serialised string. Where a case has one right answer, the test asserts the whole saved
 * slide. The fixture loops run over all 18 real slides in
 * tests/fixtures/export_fidelity/slides plus three synthetic slides: the C11 <section>
 * wrapper, the C7 leading <style>, and the S5 comments and attribute order.
 *
 * Every parse here uses the body-context prefix (C7), as the stage's own document does.
 * A bare DOMParser parse moves a leading <style> into <head>, so a canon() built that way
 * could not see the style being lost.
 *
 * U+00A0 is always written as the escape \u00a0 (C12). The last test fails if a literal
 * U+00A0 ever gets into this file.
 */
import { readdirSync, readFileSync } from 'fs';
import { resolve } from 'path';
import { describe, expect, it } from 'vitest';
import {
  EDIT_ID_ATTR,
  EDIT_KIND_ATTR,
  MAX_UNIT_HTML_LENGTH,
  annotateEditableUnits,
  mergeUnitEdit,
  stripEditAnnotations,
} from './inlineEdit';

// ── fixtures ──────────────────────────────────────────────────────────────────

const FIXTURE_DIR = resolve(__dirname, '../../../tests/fixtures/export_fidelity/slides');

const FIXTURES: Array<[string, string]> = readdirSync(FIXTURE_DIR)
  .filter((name) => name.endsWith('.html'))
  .sort()
  .map((name): [string, string] => [name, readFileSync(resolve(FIXTURE_DIR, name), 'utf8')]);

function fixture(prefix: string): string {
  const found = FIXTURES.find(([name]) => name.startsWith(prefix));
  if (!found) throw new Error(`no fixture starting ${prefix}`);
  return found[1];
}

/** C11: a design-system <section> root and a page-number marker span. No fixture has either. */
const SECTION_SLIDE =
  '<section data-label="Ground"><div class="slide"><h1>Title</h1><p>Body</p>' +
  '<div class="dk-footer">Deck · <span data-tellr-slide="number">3</span></div></div></section>';

/** C7: a leading <style>. Every fixture starts with <div, so none tests this. */
const STYLE_SLIDE = '<style>.x{color:red}</style><div class="slide"><h1>T</h1></div>';

/**
 * S5 shapes the fixtures lack: a comment inside a text unit, a comment and whitespace
 * between list items, and a span whose attributes are NOT in sorted name order.
 */
const S5_SLIDE =
  '<div class="slide"><p>a<!-- keep -->b</p>' +
  '<ul>\n  <li>x</li>\n  <!-- between -->\n  <li>y</li>\n</ul>' +
  '<p>p <span style="color:red" class="a">q</span></p></div>';

const SLIDES: Array<[string, string]> = [
  ...FIXTURES,
  ['synthetic C11 section wrapper', SECTION_SLIDE],
  ['synthetic C7 leading style', STYLE_SLIDE],
  ['synthetic S5 comments and attribute order', S5_SLIDE],
];

const SKIP_SELECTOR =
  'script,style,svg,canvas,img,video,audio,iframe,object,embed,picture,math,template,' +
  'noscript,input,textarea,select,button';

// ── helpers ───────────────────────────────────────────────────────────────────

/** C7: parse in body context, like the stage document (`<body>` then the slide). */
function parse(html: string): Document {
  return new DOMParser().parseFromString('<!DOCTYPE html><body>' + html, 'text/html');
}

/** Brief's canon helper, with C7's body-context parse. */
function canon(html: string): string {
  return parse(html).body.innerHTML;
}

function norm(text: string | null): string {
  return (text ?? '').replace(/\s+/g, ' ').trim();
}

/** Element-child index path from <body>. It only uses elements, so attributes don't change it. */
function elementPath(el: Element): number[] {
  const path: number[] = [];
  let cur: Element = el;
  while (cur !== cur.ownerDocument.body) {
    const parent = cur.parentElement;
    if (!parent) throw new Error('element is not inside <body>');
    path.unshift(Array.prototype.indexOf.call(parent.children, cur));
    cur = parent;
  }
  return path;
}

function atPath(doc: Document, path: number[]): Element {
  let cur: Element = doc.body;
  for (const i of path) {
    const next = cur.children[i];
    if (!next) throw new Error(`no element at path ${path.join('/')}`);
    cur = next;
  }
  return cur;
}

function unitElements(doc: Document): Element[] {
  return Array.from(doc.querySelectorAll('[data-tellr-edit]'));
}

interface UnitDescriptor {
  id: string | null;
  kind: string | null;
  tag: string;
  path: number[];
}

/** Id, kind, tag and position of every annotated unit, in document order. */
function describeUnits(annotatedHtml: string): UnitDescriptor[] {
  return unitElements(parse(annotatedHtml)).map((el) => ({
    id: el.getAttribute('data-tellr-edit'),
    kind: el.getAttribute('data-tellr-edit-kind'),
    tag: el.localName,
    path: elementPath(el),
  }));
}

/**
 * [tag, kind, normalised text] for every unit, in document order. It also checks that the
 * ids run "0".."n-1", so each expected list pins the ids as well.
 */
function unitSummary(annotatedHtml: string): Array<[string, string | null, string]> {
  const els = unitElements(parse(annotatedHtml));
  expect(els.map((el) => el.getAttribute('data-tellr-edit'))).toEqual(
    els.map((_, i) => String(i)),
  );
  return els.map((el): [string, string | null, string] => [
    el.localName,
    el.getAttribute('data-tellr-edit-kind'),
    norm(el.textContent),
  ]);
}

function mustMerge(annotatedHtml: string, id: string, edited: string): { html: string; changed: boolean } {
  const result = mergeUnitEdit(annotatedHtml, id, edited);
  expect(result, `mergeUnitEdit(..., ${JSON.stringify(id)}, ...) returned null`).not.toBeNull();
  return result as { html: string; changed: boolean };
}

/** Annotate `slide`, merge `edited` into unit `id` and return the stripped saved HTML. */
function saveEdit(slide: string, id: string, edited: string) {
  const annotated = annotateEditableUnits(slide);
  const result = mustMerge(annotated.html, id, edited);
  return { annotated, result, saved: stripEditAnnotations(result.html) };
}

const H1_SLIDE = '<div class="slide"><h1>Title</h1></div>';
const P_SLIDE = '<div class="slide"><p>Body</p></div>';
const LIST_SLIDE = '<div class="slide"><ul><li>a</li><li>b</li></ul></div>';

// ── constants ─────────────────────────────────────────────────────────────────

describe('constants', () => {
  it('names the two annotation attributes and caps an edit at 20 000 chars (brief Interfaces)', () => {
    expect(EDIT_ID_ATTR).toBe('data-tellr-edit');
    expect(EDIT_KIND_ATTR).toBe('data-tellr-edit-kind');
    expect(MAX_UNIT_HTML_LENGTH).toBe(20_000);
  });
});

// ── annotate: fixture-wide ────────────────────────────────────────────────────

describe('annotateEditableUnits on every slide (18 fixtures + 3 synthetic)', () => {
  it('loads all 18 export-fidelity fixtures (an empty loop would pass silently)', () => {
    expect(FIXTURES).toHaveLength(18);
  });

  it.each(SLIDES)('%s: annotate then strip is DOM-equivalent (brief Step 1, C9)', (_name, html) => {
    const stripped = stripEditAnnotations(annotateEditableUnits(html).html);
    expect(canon(stripped)).toBe(canon(html));
    expect(stripped).not.toContain('data-tellr-edit');
  });

  it.each(SLIDES)(
    '%s: has a unit, and no unit is, contains, or sits inside svg/canvas/img or any SKIP element (brief Step 1, C8, spec 6.2)',
    (_name, html) => {
      const annotated = annotateEditableUnits(html);
      const doc = parse(annotated.html);
      const units = unitElements(doc);
      expect(annotated.unitCount).toBeGreaterThan(0);
      expect(units).toHaveLength(annotated.unitCount);
      for (const el of units) {
        const where = `${el.localName} "${norm(el.textContent).slice(0, 40)}"`;
        expect(el.querySelector('svg,canvas,img'), where).toBeNull();
        expect(el.closest('svg'), where).toBeNull();
        expect(el.matches(SKIP_SELECTOR), where).toBe(false);
        expect(el.querySelector(SKIP_SELECTOR), where).toBeNull();
        expect(el.parentElement?.closest(SKIP_SELECTOR) ?? null, where).toBeNull();
        // Units never nest: a text unit is inline-only, and nothing inside a list unit is a unit.
        expect(el.querySelector('[data-tellr-edit]'), where).toBeNull();
      }
    },
  );

  it.each(SLIDES)(
    '%s: ids are "0".."n-1" in document order, each unit has its kind, and the slide root is never a unit (brief Step 1, C9, spec 6.2)',
    (_name, html) => {
      const annotated = annotateEditableUnits(html);
      const doc = parse(annotated.html);
      const units = unitElements(doc);
      expect(units.map((el) => el.getAttribute('data-tellr-edit'))).toEqual(
        Array.from({ length: annotated.unitCount }, (_, i) => String(i)),
      );
      for (const el of units) {
        expect(el.getAttribute('data-tellr-edit-kind')).toBe(
          el.localName === 'ul' || el.localName === 'ol' ? 'list' : 'text',
        );
      }
      // No kind attribute without an id.
      expect(doc.querySelectorAll('[data-tellr-edit-kind]')).toHaveLength(annotated.unitCount);
      for (const slide of Array.from(doc.querySelectorAll('.slide'))) {
        expect(slide.hasAttribute('data-tellr-edit')).toBe(false);
      }
      for (const root of Array.from(doc.body.children)) {
        expect(root.hasAttribute('data-tellr-edit'), `<${root.localName}> at body level`).toBe(false);
      }
    },
  );

  it.each(FIXTURES)('%s: its .dk-title heading is a text unit (unit rule)', (_name, html) => {
    const doc = parse(annotateEditableUnits(html).html);
    const title = doc.querySelector('.dk-title');
    expect(title).not.toBeNull();
    expect(title!.getAttribute('data-tellr-edit')).toMatch(/^\d+$/);
    expect(title!.getAttribute('data-tellr-edit-kind')).toBe('text');
  });

  // Counted from the unit rule (brief + C8) element by element. EXPECTED_UNITS below
  // lists the actual units for eight of these fixtures.
  const UNIT_COUNTS: Record<string, number> = {
    '01-cover-gradient-svg-art.html': 4,
    '02-agenda-grid-rules.html': 10,
    '03-svg-combo-chart-legend-callout.html': 12,
    '04-harvey-table-caption.html': 15,
    '05-balance-sheet-two-tables.html': 50,
    '06-delta-pills-table-callout.html': 27,
    '07-timeline-dots-mono-dates.html': 15,
    '08-kpi-cards-grid.html': 21,
    '09-pseudo-bullets-accent-quote.html': 7,
    '10-svg-waterfall.html': 6,
    '11-chartjs-canvas.html': 6,
    '12-progress-bars-icons.html': 2,
    '13-code-gradtext-rotated.html': 10,
    '14-two-col-text-image-overlap.html': 9,
    '15-dense-table-badges-zebra.html': 34,
    '16-closing-cta.html': 2,
    '17-mixed-content-hidden-graphics.html': 5,
    '18-ds-off-stack-kpis-table-legend.html': 35,
  };

  it.each(FIXTURES)('%s: the unit count matches the unit rule (brief unit rule, C8)', (name, html) => {
    expect(Object.keys(UNIT_COUNTS)).toContain(name);
    const annotated = annotateEditableUnits(html);
    expect(annotated.unitCount).toBe(UNIT_COUNTS[name]);
    expect(unitElements(parse(annotated.html))).toHaveLength(UNIT_COUNTS[name]);
  });

  const EXPECTED_UNITS: Array<[string, Array<[string, string, string]>]> = [
    [
      '01',
      [
        // the <img> logo, the accent-bar div and the svg are not units
        ['p', 'text', 'FY2024 Financial Review'],
        ['h1', 'text', 'Meridian ComponentsFY2024 financial review'], // <br> is INLINE
        ['p', 'text', 'Position, performance and cash: a complete view for finance leadership'],
        ['div', 'text', 'Meridian ComponentsIllustrative figures, fictional company'], // span-only footer
      ],
    ],
    [
      '03',
      [
        // svg <text> labels are inside a SKIP element (C8); the legend holds an svg; the
        // footer's brand div holds an <img>; bare spans are INLINE
        ['p', 'text', 'Five-year trend'],
        ['h2', 'text', 'FY2024 delivered the largest margin step-up in five years'],
        ['p', 'text', 'Source: Illustrative (fictional)'],
        ['th', 'text', 'Year'],
        ['th', 'text', 'Revenue'],
        ['td', 'text', 'FY20'],
        ['td', 'text', '905'],
        ['td', 'text', 'FY24'],
        ['td', 'text', '1,240'],
        ['div', 'text', 'So what'],
        ['p', 'text', 'Operating margin rose 2.1 points to 12.0% in FY2024, the largest step-up in five years.'],
        ['p', 'text', 'Earlier years added 0.5 to 0.7 points each.'],
      ],
    ],
    [
      '09',
      [
        ['p', 'text', 'What changed'],
        ['h2', 'text', 'Three drivers explain the margin step-up'],
        [
          'ul',
          'list',
          'Pricing discipline lifted gross margin by 2.0 pts Mix shift toward higher-margin components, ' +
            'with SKU-7 now 31% of revenue Operating leverage: opex grew 10.4%, slower than gross profit1 ' +
            'Interest expense fell as debt was repaid early',
        ],
        ['div', 'text', 'Gross profit grew 17.4% on revenue growth of 10.7%, the clearest sign the pricing actions held.'],
        ['blockquote', 'text', '“The plan is funded from operating cash, not new debt.”'],
        ['p', 'text', '— CFO, board pre-read'],
        ['p', 'text', '1. Excluding one-off restructuring costs.'],
      ],
    ],
    [
      '12',
      [
        // every progress row has an svg icon inside a span, so no row is a unit
        ['p', 'text', 'Delivery'],
        ['h2', 'text', 'Capex programme is 62% complete and on budget'],
      ],
    ],
    [
      '13',
      [
        ['p', 'text', 'Method'],
        ['h2', 'text', 'Margins are computed from the ledger, not estimated'], // gradtext span inside
        ['div', 'text', 'SELECT segment,'],
        ['div', 'text', 'SUM(revenue) AS rev,'],
        ['div', 'text', 'SUM(op_income) / SUM(revenue) AS margin'],
        ['div', 'text', 'FROM finance.gl_fy2024'],
        ['div', 'text', 'GROUP BY segment;'],
        ['p', 'text', 'Every figure in this deck traces to one governed table.'],
        ['p', 'text', 'Restated FY23 figures use the same query.'],
        ['div', 'text', 'Governed data'],
      ],
    ],
    [
      '14',
      [
        ['p', 'text', 'Outlook'],
        ['h2', 'text', 'FY2025 grows revenue 8–10% with margin held at 12%'],
        ['p', 'text', 'Order book is up 14%, with automotive the main source of upside.'],
        ['div', 'text', '8–10%'],
        ['div', 'text', 'Revenue growth'],
        ['div', 'text', '12%'],
        ['div', 'text', 'Operating margin'],
        ['ol', 'list', 'Hold price increases through H1Ramp the new tooling line in Q2Keep capex within the $75M envelope'],
        ['div', 'text', 'Meridian Components · FY2024 review14 / 16'],
      ],
    ],
    [
      '16',
      [
        ['h1', 'text', 'Approve the FY2025 capital plan'],
        ['ul', 'list', '$75M growth capex$40M debt paydownDividend held at $28.8M'],
      ],
    ],
    [
      '17',
      [
        // icon+text divs hold an svg; the "Block child first" container has a block child;
        // the row of svg/canvas graphics is not a unit
        ['p', 'text', 'Mixed content'],
        ['h2', 'text', 'Icons beside bare text, hidden graphics and faded copy'],
        ['div', 'text', 'Block child first'],
        ['p', 'text', 'Half-opacity paragraph that must stay faded in the export.'],
        ['p', 'text', 'transformed and tracked label'],
      ],
    ],
  ];

  it.each(EXPECTED_UNITS)('fixture %s: exactly the expected units, in order (brief unit rule, C8)', (prefix, expected) => {
    expect(unitSummary(annotateEditableUnits(fixture(prefix)).html)).toEqual(expected);
  });
});

// ── annotate: the unit rule ───────────────────────────────────────────────────

describe('annotateEditableUnits: the unit rule', () => {
  it('a list is one unit of kind list; its li are not (brief Step 1)', () => {
    const annotated = annotateEditableUnits(LIST_SLIDE);
    expect(annotated.unitCount).toBe(1);
    const doc = parse(annotated.html);
    const ul = doc.querySelector('ul')!;
    expect(ul.getAttribute('data-tellr-edit')).toBe('0');
    expect(ul.getAttribute('data-tellr-edit-kind')).toBe('list');
    for (const li of Array.from(doc.querySelectorAll('li'))) {
      expect(li.hasAttribute('data-tellr-edit')).toBe(false);
      expect(li.hasAttribute('data-tellr-edit-kind')).toBe(false);
    }
  });

  it('nested lists: the outer list and both li are not units, the inner list is a list unit (brief Step 1, S1)', () => {
    const annotated = annotateEditableUnits('<div class="slide"><ul><li>a<ul><li>b</li></ul></li></ul></div>');
    const doc = parse(annotated.html);
    const [outer, inner] = Array.from(doc.querySelectorAll('ul'));
    expect(outer.hasAttribute('data-tellr-edit')).toBe(false);
    for (const li of Array.from(doc.querySelectorAll('li'))) {
      expect(li.hasAttribute('data-tellr-edit')).toBe(false);
    }
    expect(inner.getAttribute('data-tellr-edit')).toBe('0');
    expect(inner.getAttribute('data-tellr-edit-kind')).toBe('list');
    expect(annotated.unitCount).toBe(1);
  });

  it('a div with a canvas child is not a unit (brief Step 1)', () => {
    const annotated = annotateEditableUnits(
      '<div class="slide"><h1>T</h1><div class="chart">Revenue<canvas></canvas></div></div>',
    );
    expect(unitSummary(annotated.html)).toEqual([['h1', 'text', 'T']]);
    expect(parse(annotated.html).querySelector('.chart')!.hasAttribute('data-tellr-edit')).toBe(false);
  });

  it('a heading containing an accent span is one unit (brief Step 1)', () => {
    const annotated = annotateEditableUnits(
      '<div class="slide"><h1>Revenue up <span class="accent">12%</span></h1></div>',
    );
    expect(unitSummary(annotated.html)).toEqual([['h1', 'text', 'Revenue up 12%']]);
    expect(parse(annotated.html).querySelector('.accent')!.hasAttribute('data-tellr-edit')).toBe(false);
  });

  it('applies each clause of the unit rule (brief unit rule)', () => {
    const slide = [
      '<div class="slide">',
      '<h1>Revenue up <span class="accent">12%</span><br>in Q3</h1>', // INLINE children: unit
      '<p></p><p>   </p>', // blank: not units
      '<div><p>Para in div</p></div>', // div has a block child: not a unit; its p is
      '<div>Text <a href="#">link <b>bold</b></a></div>', // nested INLINE: unit
      '<div>Chart <span><svg><rect></rect></svg></span></div>', // SKIP descendant: not a unit
      '<span>Loose span</span>', // INLINE element: never a unit
      '<div>Lead <span><div>deep</div></span></div>', // span is not inline-only, so neither is the outer div
      '<p>Price <font color="red">$5</font> <time>today</time> <mark>hi</mark></p>',
      '<table><tbody><tr><td>Cell</td><td><span class="ball"></span></td></tr></tbody></table>',
      '<ol><li>One</li><li>Two <em>2</em></li></ol>', // list unit
      '<ul><li>A</li><div>B</div></ul>', // a non-li child: not a list unit, so its children follow the text rule
      '<ul></ul>', // no li: not a unit
      '<ul><li> </li></ul>', // blank list: not a unit
      '<ul><li>x<img src="a.png"></li></ul>', // li not inline-only: neither the list nor the li
      '<div class="slide-note">Not the slide</div>', // class token "slide-note" is not "slide"
      '</div>',
    ].join('');
    expect(unitSummary(annotateEditableUnits(slide).html)).toEqual([
      ['h1', 'text', 'Revenue up 12%in Q3'],
      ['p', 'text', 'Para in div'],
      ['div', 'text', 'Text link bold'],
      ['div', 'text', 'deep'],
      ['p', 'text', 'Price $5 today hi'],
      ['td', 'text', 'Cell'],
      ['ol', 'list', 'OneTwo 2'],
      ['li', 'text', 'A'],
      ['div', 'text', 'B'],
      ['div', 'text', 'Not the slide'],
    ]);
  });

  it('a body child and an element with class slide are never units, even when inline-only (brief unit rule, spec 6.2)', () => {
    const annotated = annotateEditableUnits(
      '<p>Loose <b>text</b></p><section><div class="slide title-only">Only text <b>here</b></div></section>',
    );
    expect(annotated.unitCount).toBe(0);
    expect(annotated.html).not.toContain('data-tellr-edit');
  });

  it('nothing inside a SKIP element is a unit (C8)', () => {
    const slide =
      '<div class="slide"><h1>T</h1>' +
      '<svg><text>Label</text><foreignObject><div>Inside</div></foreignObject></svg>' +
      '<noscript><p>No JS</p></noscript><object><p>Fallback</p></object>' +
      '<canvas><p>Canvas fallback</p></canvas><video><p>Video fallback</p></video>' +
      '<math><mi>x</mi></math><select><option>One</option></select>' +
      '<button><div>Go</div></button><template><p>Tpl</p></template></div>';
    expect(unitSummary(annotateEditableUnits(slide).html)).toEqual([['h1', 'text', 'T']]);
  });

  it('discards stale annotations in its input, so an old id cannot misdirect a merge (S7)', () => {
    const slide = '<div class="slide"><div data-tellr-edit="0"><canvas></canvas></div><h1>T</h1></div>';
    const annotated = annotateEditableUnits(slide);
    expect(annotated.unitCount).toBe(1);
    expect(unitSummary(annotated.html)).toEqual([['h1', 'text', 'T']]);
    const doc = parse(annotated.html);
    expect(doc.querySelector('h1')!.getAttribute('data-tellr-edit')).toBe('0');
    expect(doc.querySelector('canvas')!.parentElement!.hasAttribute('data-tellr-edit')).toBe(false);

    const saved = stripEditAnnotations(mustMerge(annotated.html, '0', 'X').html);
    expect(canon(saved)).toBe(canon('<div class="slide"><div><canvas></canvas></div><h1>X</h1></div>'));
  });

  it('discards a stale kind attribute too (S7, C9)', () => {
    const slide =
      '<div class="slide"><p data-tellr-edit="5" data-tellr-edit-kind="list">P</p>' +
      '<div data-tellr-edit-kind="text"><canvas></canvas></div></div>';
    const annotated = annotateEditableUnits(slide);
    expect(unitSummary(annotated.html)).toEqual([['p', 'text', 'P']]);
    expect(parse(annotated.html).querySelectorAll('[data-tellr-edit-kind]')).toHaveLength(1);
  });

  it('keeps a leading <style> through annotate and strip, as the exact string (C7)', () => {
    const annotated = annotateEditableUnits(STYLE_SLIDE);
    expect(annotated.html).toContain('<style>.x{color:red}</style>');
    expect(stripEditAnnotations(annotated.html)).toBe(STYLE_SLIDE);
  });
});

// ── merge: one unit at a time ─────────────────────────────────────────────────

describe('mergeUnitEdit: editing one unit', () => {
  it.each(SLIDES)(
    '%s: editing unit k changes only unit k, for every k, and keeps every annotation (brief Step 1, S6, Review Focus 5)',
    (name, html) => {
      const annotated = annotateEditableUnits(html);
      const before = describeUnits(annotated.html);
      expect(before.length).toBe(annotated.unitCount);
      for (const unit of before) {
        const where = `${name} unit ${unit.id} <${unit.tag}>`;
        const result = mustMerge(annotated.html, unit.id!, 'Replaced');
        expect(result.changed, where).toBe(true);
        // S6: the returned html is still annotated, with the same ids, kinds and positions.
        expect(describeUnits(result.html), where).toEqual(before);

        const savedHtml = stripEditAnnotations(result.html);
        expect(savedHtml, where).not.toContain('data-tellr-edit');
        const saved = parse(savedHtml);
        const original = parse(html);
        const savedUnit = atPath(saved, unit.path);
        const originalUnit = atPath(original, unit.path);
        expect(savedUnit.localName, where).toBe(originalUnit.localName);
        expect(savedUnit.textContent, where).toBe('Replaced');
        // Loose text at the top level of a list unit is wrapped in a new <li> (brief sanitiser).
        expect(savedUnit.innerHTML, where).toBe(unit.kind === 'list' ? '<li>Replaced</li>' : 'Replaced');

        // Everything else, including unit k's own attributes, charts, canvases, section
        // wrappers, marker spans and accent spans, is unchanged.
        savedUnit.replaceChildren();
        originalUnit.replaceChildren();
        expect(saved.body.innerHTML, where).toBe(original.body.innerHTML);
      }
    },
  );

  it.each(SLIDES)("%s: merging each unit's own content back is a no-op (S5)", (name, html) => {
    const annotated = annotateEditableUnits(html);
    for (const el of unitElements(parse(annotated.html))) {
      const id = el.getAttribute('data-tellr-edit')!;
      const result = mustMerge(annotated.html, id, el.innerHTML);
      expect(result.changed, `${name} unit ${id}`).toBe(false);
      expect(result.html, `${name} unit ${id}`).toBe(annotated.html);
    }
  });

  it.each(SLIDES)(
    "%s: each unit's own content plus an empty pasted <font> is still a no-op, so the sanitiser keeps real content intact (S5)",
    (name, html) => {
      // A string-equality shortcut cannot pass this. The sanitiser itself has to keep text,
      // comments, whitespace between <li>s, <br>, NBSP and signature-matched elements,
      // with their attribute order, unchanged.
      const annotated = annotateEditableUnits(html);
      for (const el of unitElements(parse(annotated.html))) {
        const id = el.getAttribute('data-tellr-edit')!;
        const clone = el.cloneNode(true) as Element;
        const junk = clone.ownerDocument.createElement('font');
        junk.setAttribute('color', 'red');
        const host = el.getAttribute('data-tellr-edit-kind') === 'list' ? clone.lastElementChild! : clone;
        host.append(junk);
        const result = mustMerge(annotated.html, id, clone.innerHTML);
        expect(result.changed, `${name} unit ${id}`).toBe(false);
        expect(result.html, `${name} unit ${id}`).toBe(annotated.html);
      }
    },
  );

  it('editing the h1 of a section-wrapped slide leaves the section, the .slide and the marker span identical (C11)', () => {
    const annotated = annotateEditableUnits(SECTION_SLIDE);
    expect(unitSummary(annotated.html)).toEqual([
      ['h1', 'text', 'Title'],
      ['p', 'text', 'Body'],
      ['div', 'text', 'Deck · 3'],
    ]);
    const doc = parse(annotated.html);
    expect(doc.querySelector('section')!.hasAttribute('data-tellr-edit')).toBe(false);
    expect(doc.querySelector('.slide')!.hasAttribute('data-tellr-edit')).toBe(false);

    const saved = stripEditAnnotations(mustMerge(annotated.html, '0', 'New title').html);
    expect(canon(saved)).toBe(
      canon(
        '<section data-label="Ground"><div class="slide"><h1>New title</h1><p>Body</p>' +
          '<div class="dk-footer">Deck · <span data-tellr-slide="number">3</span></div></div></section>',
      ),
    );
  });

  it('the page-number marker span survives an edit to the footer text (brief sanitiser case, C11)', () => {
    const { saved } = saveEdit(SECTION_SLIDE, '2', 'Board deck · <span data-tellr-slide="number">3</span>');
    expect(canon(saved)).toBe(
      canon(
        '<section data-label="Ground"><div class="slide"><h1>Title</h1><p>Body</p>' +
          '<div class="dk-footer">Board deck · <span data-tellr-slide="number">3</span></div></div></section>',
      ),
    );
  });

  it('successive merges on the returned html all land, and all survive strip (S6)', () => {
    const annotated = annotateEditableUnits('<div class="slide"><h1>T</h1><p>P</p><ul><li>a</li></ul></div>');
    const first = mustMerge(annotated.html, '1', 'Q');
    expect(unitSummary(first.html)).toEqual([
      ['h1', 'text', 'T'],
      ['p', 'text', 'Q'],
      ['ul', 'list', 'a'],
    ]);
    const second = mustMerge(first.html, '0', 'U');
    const third = mustMerge(second.html, '2', '<li>b</li><li>c</li>');
    expect(canon(stripEditAnnotations(third.html))).toBe(
      canon('<div class="slide"><h1>U</h1><p>Q</p><ul><li>b</li><li>c</li></ul></div>'),
    );
  });

  it('keeps a leading <style> through a merge, as the exact string (C7)', () => {
    const annotated = annotateEditableUnits(STYLE_SLIDE);
    const result = mustMerge(annotated.html, '0', 'U');
    expect(result.html).toContain('<style>.x{color:red}</style>');
    expect(stripEditAnnotations(result.html)).toBe(
      '<style>.x{color:red}</style><div class="slide"><h1>U</h1></div>',
    );
  });
});

// ── merge: the sanitiser ──────────────────────────────────────────────────────

describe('mergeUnitEdit: the sanitiser (each case asserts the stripped saved HTML)', () => {
  it('a pasted <span style> is unwrapped: <h1>Titlex</h1> with no style (brief sanitiser case, Review Focus 3)', () => {
    const { saved } = saveEdit(H1_SLIDE, '0', 'Title<span style="font-weight:700">x</span>');
    expect(canon(saved)).toBe(canon('<div class="slide"><h1>Titlex</h1></div>'));
    expect(saved).not.toContain('style');
  });

  it('Google Docs / Word paste markup leaves no <span style>, <font> or <o:p> in the saved html (Review Focus 3)', () => {
    const pasted =
      'Title <span style="font-size:11pt;font-family:Arial,sans-serif;color:#000000;' +
      'font-weight:400;white-space:pre-wrap;">Docs</span> ' +
      '<font face="Calibri" color="#1F497D"><span style="mso-bidi-font-weight:bold">Word</span></font><o:p></o:p>';
    const { saved } = saveEdit(H1_SLIDE, '0', pasted);
    expect(canon(saved)).toBe(canon('<div class="slide"><h1>Title Docs Word</h1></div>'));
    expect(saved).not.toContain('<span');
    expect(saved).not.toContain('<font');
    expect(saved).not.toContain('style=');
  });

  it('a pasted span whose attribute VALUES differ from the original span is unwrapped (C10)', () => {
    const slide = '<div class="slide"><h1>Title <span style="font-weight:700">bold</span></h1></div>';
    const { saved } = saveEdit(
      slide,
      '0',
      'Title <span style="font-weight:700">bold</span> <span style="color:red">red</span>',
    );
    expect(canon(saved)).toBe(
      canon('<div class="slide"><h1>Title <span style="font-weight:700">bold</span> red</h1></div>'),
    );
    expect(saved).not.toContain('color:red');
  });

  it('b, strong, i, em and u are kept with no attributes: <b class="z">B</b> becomes <b>B</b> (brief sanitiser case)', () => {
    const { saved } = saveEdit(H1_SLIDE, '0', 'Title <b class="z">B</b>');
    expect(canon(saved)).toBe(canon('<div class="slide"><h1>Title <b>B</b></h1></div>'));

    const all = saveEdit(
      H1_SLIDE,
      '0',
      '<b class="z">b</b><strong style="color:red">s</strong><i id="q">i</i><em data-x="1">e</em><u class="k">u</u>',
    );
    expect(canon(all.saved)).toBe(
      canon('<div class="slide"><h1><b>b</b><strong>s</strong><i>i</i><em>e</em><u>u</u></h1></div>'),
    );
  });

  it('an accent span already in the title survives a retype of the other words (brief sanitiser case)', () => {
    const slide = '<div class="slide"><h1>Revenue in <span class="accent">Q3</span> grew</h1></div>';
    const { saved } = saveEdit(slide, '0', 'Sales in <span class="accent">Q3</span> rose');
    expect(canon(saved)).toBe(canon('<div class="slide"><h1>Sales in <span class="accent">Q3</span> rose</h1></div>'));
  });

  it("an element kept by signature still has its children sanitised (C10)", () => {
    const slide = '<div class="slide"><h1>Big <span class="accent">Q3</span></h1></div>';
    const { saved } = saveEdit(slide, '0', 'Big <span class="accent">Q3 <span style="color:red">hot</span></span>');
    expect(canon(saved)).toBe(canon('<div class="slide"><h1>Big <span class="accent">Q3 hot</span></h1></div>'));
  });

  it('the signature sorts attributes by name, so the same attributes in another order still match (brief, C10)', () => {
    const slide = '<div class="slide"><p>a <span class="kw" title="t">b</span></p></div>';
    const { saved } = saveEdit(slide, '0', 'a <span title="t" class="kw">c</span>');
    const p = parse(saved).querySelector('p')!;
    expect(p.textContent).toBe('a c');
    const spans = p.querySelectorAll('span');
    expect(spans).toHaveLength(1);
    expect(spans[0].getAttribute('class')).toBe('kw');
    expect(spans[0].getAttribute('title')).toBe('t');
    expect(spans[0].attributes).toHaveLength(2);
    expect(spans[0].textContent).toBe('c');
  });

  it("a pasted copy of the unit's own element is unwrapped, because the signature only matches the unit's descendants (S3)", () => {
    const slide = '<div class="slide"><h1 class="dk-title">T</h1></div>';
    const { saved } = saveEdit(slide, '0', '<h1 class="dk-title">New</h1>');
    expect(canon(saved)).toBe(canon('<div class="slide"><h1 class="dk-title">New</h1></div>'));
  });

  it('Line<div>two</div> in a text unit becomes Line<br>two (brief sanitiser case)', () => {
    const { saved } = saveEdit(P_SLIDE, '0', 'Line<div>two</div>');
    expect(canon(saved)).toBe(canon('<div class="slide"><p>Line<br>two</p></div>'));
  });

  it('an unwrapped div/p gets a <br> only where it separated content (brief sanitiser)', () => {
    expect(canon(saveEdit(P_SLIDE, '0', '<div>one</div><div>two</div>').saved)).toBe(
      canon('<div class="slide"><p>one<br>two</p></div>'),
    );
    expect(canon(saveEdit(P_SLIDE, '0', '<p>one</p>tail').saved)).toBe(
      canon('<div class="slide"><p>one<br>tail</p></div>'),
    );
    expect(canon(saveEdit(P_SLIDE, '0', '<div>solo</div>').saved)).toBe(
      canon('<div class="slide"><p>solo</p></div>'),
    );
  });

  it('a pasted <script> is dropped with its content: T<script>alert(1)</script> saves as <h1>T</h1> (S4)', () => {
    const slide = '<div class="slide"><h1>T</h1></div>';
    const { saved } = saveEdit(slide, '0', 'T<script>alert(1)</script>');
    expect(canon(saved)).toBe(canon('<div class="slide"><h1>T</h1></div>'));
    expect(saved).not.toContain('alert');
    expect(saved).not.toContain('<script');
  });

  it('every SKIP element in pasted html is dropped together with its content, never unwrapped (S4)', () => {
    const pasted =
      'A<script>s()</script>B<style>p{}</style>C<svg><text>sv</text></svg>D<canvas>cv</canvas>' +
      'E<img src="x">F<video>vd</video>G<audio>au</audio>H<iframe src="about:blank"></iframe>' +
      'I<object>ob</object>J<embed src="x">K<picture><source srcset="x"></picture>' +
      'L<math><mi>mm</mi></math>M<template>tp</template>N<noscript>ns</noscript>' +
      'O<input value="in">P<textarea>ta</textarea>Q<select><option>op</option></select>' +
      'R<button>bt</button>S';
    const { saved } = saveEdit(H1_SLIDE, '0', pasted);
    expect(canon(saved)).toBe(canon('<div class="slide"><h1>ABCDEFGHIJKLMNOPQRS</h1></div>'));
  });

  it('event-handler attributes and javascript: links do not survive (brief sanitiser)', () => {
    const { saved } = saveEdit(
      H1_SLIDE,
      '0',
      '<em onmouseover="alert(1)">e</em> <a href="javascript:alert(1)">l</a>',
    );
    expect(canon(saved)).toBe(canon('<div class="slide"><h1><em>e</em> l</h1></div>'));
    expect(saved).not.toContain('alert');
    expect(saved).not.toContain('javascript:');
  });

  it('pasted data-tellr-edit* and contenteditable attributes are removed, so no unit id is duplicated (brief sanitiser, S6)', () => {
    const slide = '<div class="slide"><h1>T</h1><p>P</p></div>';
    const annotated = annotateEditableUnits(slide);
    const result = mustMerge(
      annotated.html,
      '0',
      'New <span data-tellr-edit="1" data-tellr-edit-kind="text" contenteditable="true">dup</span> ' +
        '<b data-tellr-edit="1" data-tellr-edit-kind="list" contenteditable="true">b</b>',
    );
    const doc = parse(result.html);
    expect(doc.querySelectorAll('[data-tellr-edit="1"]')).toHaveLength(1);
    expect(doc.querySelector('[data-tellr-edit="1"]')!.localName).toBe('p');
    expect(doc.querySelectorAll('[contenteditable]')).toHaveLength(0);
    expect(canon(stripEditAnnotations(result.html))).toBe(
      canon('<div class="slide"><h1>New dup <b>b</b></h1><p>P</p></div>'),
    );
  });

  // Final review F2 (W1): un-bolding a word in a heading the deck's CSS makes bold makes Chrome
  // wrap it in <span style="font-weight: normal;">. The allow-list keeps a span whose only
  // attribute is a style made solely of mark resets (spec §6.6 allows the extension), written
  // back in one canonical form. Every other span is unwrapped as before.
  describe('mark-reset spans (final review F2)', () => {
    const BIG = '<div class="slide"><h1>Big title</h1></div>';

    it('un-bolding a word in a CSS-bold heading is saved: <span style="font-weight: normal;"> is kept', () => {
      const { saved, result } = saveEdit(BIG, '0', 'Big <span style="font-weight: normal;">title</span>');
      expect(result.changed).toBe(true);
      expect(saved).toBe('<div class="slide"><h1>Big <span style="font-weight: normal;">title</span></h1></div>');
    });

    it('each reset declaration is kept, re-serialised canonically (lower case, fixed order, "name: value;")', () => {
      const cases: Array<[string, string]> = [
        ['font-weight:400', 'font-weight: 400;'],
        ['FONT-WEIGHT : Normal', 'font-weight: normal;'],
        ['font-style: normal', 'font-style: normal;'],
        ['text-decoration: none;', 'text-decoration: none;'],
        ['text-decoration-line:none', 'text-decoration-line: none;'],
        [
          'text-decoration-line: none; font-style: normal; font-weight: normal;',
          'font-weight: normal; font-style: normal; text-decoration-line: none;',
        ],
      ];
      for (const [style, canonical] of cases) {
        const { saved } = saveEdit(BIG, '0', `Big <span style="${style}">title</span>`);
        expect(saved, style).toBe(`<div class="slide"><h1>Big <span style="${canonical}">title</span></h1></div>`);
      }
    });

    it('a span whose style also sets anything else is still unwrapped: font-weight:400;white-space:pre-wrap', () => {
      const { saved } = saveEdit(BIG, '0', 'Big <span style="font-weight:400;white-space:pre-wrap">title</span>');
      expect(saved).toBe('<div class="slide"><h1>Big title</h1></div>');
    });

    it('a span with style="color:red" is still unwrapped', () => {
      const { saved } = saveEdit(BIG, '0', 'Big <span style="color:red">title</span>');
      expect(saved).toBe('<div class="slide"><h1>Big title</h1></div>');
    });

    it('a reset span with any other attribute, an empty style, a non-reset value or !important is unwrapped', () => {
      for (const span of [
        '<span class="x" style="font-weight: normal;">title</span>',
        '<span style="font-weight: normal;" onclick="steal()">title</span>',
        '<span style="">title</span>',
        '<span style=" ; ">title</span>',
        '<span style="font-weight: bold">title</span>',
        '<span style="font-weight: 300">title</span>',
        '<span style="font-weight: normal !important">title</span>',
        '<span style="font-weight: normal; background: url(https://x.test/a.png)">title</span>',
        '<b style="font-weight: normal;">title</b>',
      ]) {
        const { saved } = saveEdit(BIG, '0', `Big ${span}`);
        const expected = span.startsWith('<b')
          ? '<div class="slide"><h1>Big <b>title</b></h1></div>'
          : '<div class="slide"><h1>Big title</h1></div>';
        expect(saved, span).toBe(expected);
      }
    });

    it('a kept reset span still has its children sanitised', () => {
      const { saved } = saveEdit(
        BIG,
        '0',
        'Big <span style="font-weight: normal;">ti<span style="color:red">t</span>le<script>x()</script></span>',
      );
      expect(saved).toBe('<div class="slide"><h1>Big <span style="font-weight: normal;">title</span></h1></div>');
    });
  });

  // Text colour and font size from the format bar: the bridge writes a span whose style holds
  // only `color` and/or `font-size` (Chrome serialises the colour as rgb()/rgba()). The
  // allow-list keeps such a span when every value is a literal colour or an in-range px size
  // (textStyle.ts), written back canonically: colours as lower-case hex, mark resets first,
  // then color, then font-size. Anything else in the style still unwraps the span.
  describe('text colour and size spans', () => {
    const BIG = '<div class="slide"><h1>Big title</h1></div>';
    const LIST = '<div class="slide"><ul><li>One</li><li>Two</li></ul></div>';

    it('a colour span is kept, its rgb() colour written as hex', () => {
      const { saved, result } = saveEdit(BIG, '0', 'Big <span style="color: rgb(255, 54, 33);">title</span>');
      expect(result.changed).toBe(true);
      expect(saved).toBe('<div class="slide"><h1>Big <span style="color: #ff3621;">title</span></h1></div>');
    });

    it('a font-size span is kept', () => {
      const { saved } = saveEdit(BIG, '0', 'Big <span style="font-size: 40px;">title</span>');
      expect(saved).toBe('<div class="slide"><h1>Big <span style="font-size: 40px;">title</span></h1></div>');
    });

    it('colour, size and a mark reset together are kept in one canonical style', () => {
      const { saved } = saveEdit(
        BIG,
        '0',
        'Big <span style="font-size:40PX; color: rgba(255, 54, 33, 0.5); font-weight: normal">title</span>',
      );
      expect(saved).toBe(
        '<div class="slide"><h1>Big <span style="font-weight: normal; color: #ff362180; font-size: 40px;">title</span></h1></div>',
      );
    });

    it('a span is unwrapped when any colour or size value is not allowed, or anything else rides along', () => {
      for (const style of [
        'color: red',
        'color: var(--accent)',
        'color: currentColor',
        'color: url(https://x.test/a.png)',
        'color: #ff3621 !important',
        'font-size: 11pt',
        'font-size: 2em',
        'font-size: 3px',
        'font-size: 400px',
        'color: #ff3621; position: absolute',
        'font-size: 40px; background: #ff3621',
        'color: #ff3621; color: #00ff00',
      ]) {
        const { saved } = saveEdit(BIG, '0', `Big <span style="${style}">title</span>`);
        expect(saved, style).toBe('<div class="slide"><h1>Big title</h1></div>');
      }
    });

    it("the editor's marker (data-tellr-style) is kept on its spans, in canonical form", () => {
      const { saved } = saveEdit(
        BIG,
        '0',
        'Big <span style="color: rgb(255, 54, 33);" data-tellr-style="">title</span>',
      );
      expect(saved).toBe(
        '<div class="slide"><h1>Big <span data-tellr-style="" style="color: #ff3621;">title</span></h1></div>',
      );
    });

    it('a marker with a value, or beside any other attribute, unwraps the span', () => {
      for (const span of [
        '<span data-tellr-style="x" style="color: #ff3621;">title</span>',
        '<span data-tellr-style="" class="k" style="color: #ff3621;">title</span>',
        '<span data-tellr-style="">title</span>',
      ]) {
        const { saved } = saveEdit(BIG, '0', `Big ${span}`);
        expect(saved, span).toBe('<div class="slide"><h1>Big title</h1></div>');
      }
    });

    it("a deck span the editor wrapped inside is kept whole by signature, with the editor's span inside it", () => {
      const slide = '<div class="slide"><p>Revenue <span style="color:#00a972;font-weight:700">23%</span> growth</p></div>';
      const { saved } = saveEdit(
        slide,
        '0',
        '<span data-tellr-style="" style="color: rgb(255, 54, 33);">Revenue </span>' +
          '<span style="color:#00a972;font-weight:700"><span data-tellr-style="" style="color: rgb(255, 54, 33);">23%</span></span>' +
          '<span data-tellr-style="" style="color: rgb(255, 54, 33);"> growth</span>',
      );
      expect(saved).toBe(
        '<div class="slide"><p><span data-tellr-style="" style="color: #ff3621;">Revenue </span>' +
          '<span style="color:#00a972;font-weight:700"><span data-tellr-style="" style="color: #ff3621;">23%</span></span>' +
          '<span data-tellr-style="" style="color: #ff3621;"> growth</span></p></div>',
      );
    });

    it('a <font color> from execCommand is still unwrapped', () => {
      const { saved } = saveEdit(BIG, '0', 'Big <font color="#ff0000">title</font>');
      expect(saved).toBe('<div class="slide"><h1>Big title</h1></div>');
    });

    it('a colour span inside a bullet is kept', () => {
      const { saved } = saveEdit(LIST, '0', '<li><span style="color: rgb(0, 169, 114);">One</span></li><li>Two</li>');
      expect(saved).toBe(
        '<div class="slide"><ul><li><span style="color: #00a972;">One</span></li><li>Two</li></ul></div>',
      );
    });

    it('a kept colour span still has its children sanitised', () => {
      const { saved } = saveEdit(
        BIG,
        '0',
        'Big <span style="color: #ff3621;">ti<span style="background:red">t</span>le<script>x()</script></span>',
      );
      expect(saved).toBe('<div class="slide"><h1>Big <span style="color: #ff3621;">title</span></h1></div>');
    });
  });

  describe('NBSP (brief sanitiser case, S10, C12)', () => {
    const PLAIN = '<div class="slide"><p>x</p></div>';
    const WITH_NBSP = '<div class="slide"><p>x\u00a0y</p></div>';

    it('a\\u00a0b saves as "a b" when the unit had no NBSP, whether it arrives as a character or as &nbsp;', () => {
      for (const edited of ['a\u00a0b', 'a&nbsp;b']) {
        const { saved } = saveEdit(PLAIN, '0', edited);
        expect(canon(saved), edited).toBe(canon('<div class="slide"><p>a b</p></div>'));
        expect(saved, edited).not.toContain('\u00a0');
        expect(saved, edited).not.toContain('&nbsp;');
      }
    });

    it('NBSP is kept when the unit already contained one', () => {
      for (const edited of ['a\u00a0b', 'a&nbsp;b']) {
        const { saved } = saveEdit(WITH_NBSP, '0', edited);
        expect(canon(saved), edited).toBe(canon('<div class="slide"><p>a\u00a0b</p></div>'));
      }
    });

    it('the rule looks at the CURRENT unit in annotatedHtml, after earlier merges (S10)', () => {
      const annotated = annotateEditableUnits(WITH_NBSP);
      const first = mustMerge(annotated.html, '0', 'plain');
      const second = mustMerge(first.html, '0', 'a&nbsp;b');
      expect(canon(stripEditAnnotations(second.html))).toBe(canon('<div class="slide"><p>a b</p></div>'));
    });

    it('fixture 13: a code line that carries &nbsp; keeps it through an edit; one without NBSP does not gain it (C12)', () => {
      const html = fixture('13');
      const annotated = annotateEditableUnits(html);
      const units = unitElements(parse(annotated.html));
      const codeLine = units.find((el) => el.textContent === '\u00a0\u00a0SUM(revenue) AS rev,');
      const eyebrow = units.find((el) => el.textContent === 'Method');
      expect(codeLine).toBeDefined();
      expect(eyebrow).toBeDefined();

      const codePath = elementPath(codeLine!);
      const codeEdit = mustMerge(
        annotated.html,
        codeLine!.getAttribute('data-tellr-edit')!,
        '&nbsp;&nbsp;SUM(cost) <span class="kw">AS</span> rev,',
      );
      const saved = parse(stripEditAnnotations(codeEdit.html));
      const savedLine = atPath(saved, codePath);
      expect(savedLine.innerHTML).toBe('&nbsp;&nbsp;SUM(cost) <span class="kw">AS</span> rev,');
      expect(savedLine.textContent).toBe('\u00a0\u00a0SUM(cost) AS rev,');
      const original = parse(html);
      atPath(original, codePath).replaceChildren();
      savedLine.replaceChildren();
      expect(saved.body.innerHTML).toBe(original.body.innerHTML);

      const eyebrowEdit = mustMerge(annotated.html, eyebrow!.getAttribute('data-tellr-edit')!, 'New&nbsp;method');
      const savedEyebrow = atPath(parse(stripEditAnnotations(eyebrowEdit.html)), elementPath(eyebrow!));
      expect(savedEyebrow.innerHTML).toBe('New method');
    });
  });

  describe('list units', () => {
    it('<li>a</li><li><br></li>stray saves as <li>a</li><li>stray</li> (brief sanitiser case)', () => {
      const { saved } = saveEdit(LIST_SLIDE, '0', '<li>a</li><li><br></li>stray');
      expect(canon(saved)).toBe(canon('<div class="slide"><ul><li>a</li><li>stray</li></ul></div>'));
    });

    it('a top-level <p> becomes its own <li> (S8)', () => {
      const { saved } = saveEdit(LIST_SLIDE, '0', '<li>a</li><p>b</p>');
      expect(canon(saved)).toBe(canon('<div class="slide"><ul><li>a</li><li>b</li></ul></div>'));
    });

    it('a top-level <br> splits loose content into separate <li>s and is not kept (S8)', () => {
      const { saved } = saveEdit(LIST_SLIDE, '0', '<li>a</li>x<br>y');
      expect(canon(saved)).toBe(canon('<div class="slide"><ul><li>a</li><li>x</li><li>y</li></ul></div>'));
    });

    it('a run of loose inline content goes into one new <li>, its inline markup sanitised as usual (brief sanitiser)', () => {
      const { saved } = saveEdit(LIST_SLIDE, '0', '<li>a</li><b class="z">bold</b> tail');
      expect(canon(saved)).toBe(canon('<div class="slide"><ul><li>a</li><li><b>bold</b> tail</li></ul></div>'));
    });

    it('a div inside an li is unwrapped with a <br>, as in a text unit (S8)', () => {
      const { saved } = saveEdit(LIST_SLIDE, '0', '<li>a<div>b</div></li>');
      expect(canon(saved)).toBe(canon('<div class="slide"><ul><li>a<br>b</li></ul></div>'));
    });

    it("a top-level li keeps its attributes only when they match an original li's signature (brief sanitiser)", () => {
      const slide = '<div class="slide"><ul><li class="hi">a</li><li>b</li></ul></div>';
      const { saved } = saveEdit(slide, '0', '<li class="hi">a</li><li class="hi" style="color:red">c</li>');
      expect(canon(saved)).toBe(canon('<div class="slide"><ul><li class="hi">a</li><li>c</li></ul></div>'));
    });

    it('whitespace-only top-level text is kept as is, neither wrapped in an li nor dropped (S5)', () => {
      const slide = '<div class="slide"><ul>\n  <li>a</li>\n  <li>b</li>\n</ul></div>';
      const { saved } = saveEdit(slide, '0', '\n  <li>a</li>\n  <li>c</li>\n');
      expect(canon(saved)).toBe(canon('<div class="slide"><ul>\n  <li>a</li>\n  <li>c</li>\n</ul></div>'));
    });
  });
});

// ── merge: null and changed ───────────────────────────────────────────────────

describe('mergeUnitEdit: null and changed', () => {
  it('unchanged content gives changed === false and the same html (brief sanitiser case)', () => {
    const annotated = annotateEditableUnits(H1_SLIDE);
    const result = mustMerge(annotated.html, '0', 'Title');
    expect(result.changed).toBe(false);
    expect(result.html).toBe(annotated.html);
  });

  it('content that only differs by markup the sanitiser removes gives changed === false (brief sanitiser)', () => {
    const annotated = annotateEditableUnits(H1_SLIDE);
    const result = mustMerge(annotated.html, '0', 'Title<span style="color:red"></span><font color="red"></font>');
    expect(result.changed).toBe(false);
    expect(result.html).toBe(annotated.html);
  });

  it('a real edit gives changed === true (brief sanitiser)', () => {
    const annotated = annotateEditableUnits(H1_SLIDE);
    expect(mustMerge(annotated.html, '0', 'Title!').changed).toBe(true);
  });

  it('an unknown id gives null, including the id one past the last unit and ids that are not plain numbers (brief sanitiser case)', () => {
    const annotated = annotateEditableUnits('<div class="slide"><h1>T</h1><p>P</p></div>');
    expect(annotated.unitCount).toBe(2);
    for (const id of ['2', '99', '-1', '', 'x"]']) {
      expect(mergeUnitEdit(annotated.html, id, 'x'), JSON.stringify(id)).toBeNull();
    }
  });

  it('exactly MAX_UNIT_HTML_LENGTH chars is accepted; one more gives null (brief sanitiser case, S9)', () => {
    const annotated = annotateEditableUnits(H1_SLIDE);
    const atLimit = 'a'.repeat(MAX_UNIT_HTML_LENGTH);
    const accepted = mustMerge(annotated.html, '0', atLimit);
    expect(accepted.changed).toBe(true);
    expect(parse(stripEditAnnotations(accepted.html)).querySelector('h1')!.innerHTML).toBe(atLimit);

    expect(mergeUnitEdit(annotated.html, '0', 'a'.repeat(MAX_UNIT_HTML_LENGTH + 1))).toBeNull();
  });

  it('the cap applies to the raw editedInnerHtml length, not to the sanitised result (brief sanitiser, S9)', () => {
    const annotated = annotateEditableUnits(H1_SLIDE);
    const junk = '<span></span>'.repeat(1538); // 19 994 chars that sanitise to nothing
    const over = 'x'.repeat(7) + junk;
    const at = 'x'.repeat(6) + junk;
    expect(over).toHaveLength(MAX_UNIT_HTML_LENGTH + 1);
    expect(at).toHaveLength(MAX_UNIT_HTML_LENGTH);
    expect(mergeUnitEdit(annotated.html, '0', over)).toBeNull();
    const accepted = mustMerge(annotated.html, '0', at);
    expect(canon(stripEditAnnotations(accepted.html))).toBe(canon('<div class="slide"><h1>xxxxxx</h1></div>'));
  });
});

// ── hygiene ───────────────────────────────────────────────────────────────────

describe('test source hygiene', () => {
  it('this file contains no literal U+00A0; NBSP is always the \\u00a0 escape (C12)', () => {
    const source = readFileSync(resolve(__dirname, 'inlineEdit.test.ts'), 'utf8');
    expect(source.includes(String.fromCharCode(0xa0))).toBe(false);
  });
});

// ── Ask Tellr (Task 6): point annotations ─────────────────────────────────────
//
// The stage also marks pointable elements with data-tellr-point="<id>" (pointing.ts), and the
// edit bridge outlines pointed ones with data-tellr-pointed-on="". Neither is ever saved:
// stripEditAnnotations removes both, and the sanitiser rejects every data-tellr-point* name,
// which also covers the server's data-tellr-pointed mark. A merge whose only difference from
// the annotated unit is point annotations is no change. Sources: the task-6 brief (Files,
// Step 1), supervisor rulings X2 and X9.
//
// pointing.ts is loaded through import.meta.glob rather than a plain import: while it does not
// exist (Task 6 is written test-first) a plain import would stop this whole file from loading.

const POINTING = Object.values(
  import.meta.glob<typeof import('./pointing')>('./pointing.ts', { eager: true }),
)[0];

describe('point annotations are never saved (Task 6 brief, X2, X9)', () => {
  it('stripEditAnnotations leaves no data-tellr-point or data-tellr-pointed-on, and changes nothing else (brief Step 1, X9)', () => {
    const annotated =
      '<div class="slide" data-tellr-point="9"><h1 data-tellr-edit="0" data-tellr-edit-kind="text" data-tellr-point="0" ' +
      'data-tellr-pointed-on="">T</h1><ul data-tellr-edit="1" data-tellr-edit-kind="list" data-tellr-point="1">' +
      '<li data-tellr-point="2" data-tellr-pointed-on="">a</li><li data-tellr-point="3">b</li></ul>' +
      '<div class="card" data-tellr-point="4"><img src="data:," alt="" data-tellr-point="5"></div></div>';
    const saved = stripEditAnnotations(annotated);
    expect(saved).not.toContain('data-tellr-point');
    expect(saved).not.toContain('data-tellr-pointed-on');
    expect(saved).toBe(
      canon('<div class="slide"><h1>T</h1><ul><li>a</li><li>b</li></ul><div class="card"><img src="data:," alt=""></div></div>'),
    );
  });

  it('pasted data-tellr-point attributes are dropped, even on an li kept because its signature matches (brief Step 1, X9)', () => {
    // A list unit annotated for pointing: each li carries its point id, so a pasted copy of an li
    // matches that li's signature and is kept. Its data-tellr-point* attributes must still go,
    // so no point id is duplicated.
    const annotated =
      '<div class="slide"><ul data-tellr-edit="0" data-tellr-edit-kind="list" data-tellr-point="0">' +
      '<li class="hi" data-tellr-point="1">a</li><li data-tellr-point="2">b</li></ul></div>';
    const result = mustMerge(
      annotated,
      '0',
      '<li class="hi" data-tellr-point="1">a</li><li data-tellr-point="2">b</li><li class="hi" data-tellr-point="1">c</li>',
    );
    expect(result.changed).toBe(true);
    const unit = parse(result.html).querySelector('ul')!;
    expect(unit.querySelectorAll('[data-tellr-point], [data-tellr-pointed-on]')).toHaveLength(0);
    expect(unit.innerHTML).toBe('<li class="hi">a</li><li>b</li><li class="hi">c</li>');
  });

  it('every data-tellr-point* name is rejected, the server mark data-tellr-pointed included (X9)', () => {
    const annotated =
      '<div class="slide"><h1 data-tellr-edit="0" data-tellr-edit-kind="text">A <span class="accent" data-tellr-pointed="">x</span></h1></div>';
    const result = mustMerge(
      annotated,
      '0',
      'A <span class="accent" data-tellr-pointed="">x</span>! <b data-tellr-pointed-on="" data-tellr-point="7">b</b>',
    );
    expect(parse(result.html).querySelector('h1')!.innerHTML).toBe('A <span class="accent">x</span>! <b>b</b>');
  });

  it('merging a unit with its own innerHTML, point ids included, is no change; one changed word is, and saves no point attribute (X2)', () => {
    expect(POINTING, 'pointing.ts exists and exports annotatePointables').toBeDefined();
    const slide = '<div class="slide"><h1>Title</h1><ul><li class="hi">One</li><li>Two</li></ul></div>';
    const annotated = POINTING!.annotatePointables(annotateEditableUnits(slide).html).html;
    const list = parse(annotated).querySelector('ul')!;
    const id = list.getAttribute('data-tellr-edit')!;
    expect(list.getAttribute('data-tellr-edit-kind')).toBe('list');
    expect(Array.from(list.children).every((li) => li.hasAttribute('data-tellr-point'))).toBe(true);
    const inner = list.innerHTML;
    expect(inner).toContain('>Two<');

    expect(mustMerge(annotated, id, inner)).toEqual({ html: annotated, changed: false });

    const real = mustMerge(annotated, id, inner.replace('>Two<', '>Three<'));
    expect(real.changed).toBe(true);
    const saved = stripEditAnnotations(real.html);
    expect(saved).toBe(canon('<div class="slide"><h1>Title</h1><ul><li class="hi">One</li><li>Three</li></ul></div>'));
    expect(saved).not.toContain('data-tellr-point');
  });

  it('whether the base or the edit carries point ids never decides which li are kept (X1, X2: a kept li is never rebuilt bare)', () => {
    // The stage does not reload the frame after a commit (SlideStage canReuse), and the record
    // takes the merged html, whose kept li lost their point ids (isForbiddenAttr). The live frame
    // keeps them, so the next commit on the list carries point ids its base no longer has. The
    // Retry rebase (applyUnitEdits) replays such a commit onto a base that already holds it.
    expect(POINTING, 'pointing.ts exists and exports annotatePointables').toBeDefined();
    const slide = '<div class="slide"><ul class="dk-list"><li class="hi">One</li><li class="hi">Two</li></ul></div>';
    const annotated = POINTING!.annotatePointables(annotateEditableUnits(slide).html).html;
    const list = parse(annotated).querySelector('ul')!;
    const id = list.getAttribute('data-tellr-edit')!;
    const frameInner = list.innerHTML; // what the frame's list holds, point ids included
    expect(frameInner).toContain('data-tellr-point');

    const first = mustMerge(annotated, id, frameInner.replace('>Two<', '>Two!<'));
    expect(first.changed).toBe(true);
    expect(parse(first.html).querySelector('ul')!.innerHTML).not.toContain('data-tellr-point');

    // The second commit from the same frame: every li is still kept, with its class.
    const second = mustMerge(first.html, id, frameInner.replace('>Two<', '>Two!!<'));
    expect(second.changed).toBe(true);
    expect(stripEditAnnotations(second.html)).toBe(
      canon('<div class="slide"><ul class="dk-list"><li class="hi">One</li><li class="hi">Two!!</li></ul></div>'),
    );

    // Replaying the first commit onto a base that already holds it is no change.
    expect(mustMerge(first.html, id, frameInner.replace('>Two<', '>Two!<'))).toEqual({
      html: first.html,
      changed: false,
    });

    // The other way round: a point-annotated base and an edit without point ids.
    const bare = parse(annotateEditableUnits(slide).html).querySelector('ul')!.innerHTML;
    expect(bare).not.toContain('data-tellr-point');
    const reverse = mustMerge(annotated, id, bare.replace('>Two<', '>Two!<'));
    expect(stripEditAnnotations(reverse.html)).toBe(
      canon('<div class="slide"><ul class="dk-list"><li class="hi">One</li><li class="hi">Two!</li></ul></div>'),
    );
  });
});

// ── Hand layout (movable boxes, Task 3): the hand markers ─────────────────────
//
// The stage marks each inline property the user set with data-tellr-hand="<names>" and each
// element the user made with data-tellr-hand-made="text|box|copy|spacer". Both are saved:
// stripEditAnnotations keeps them. Sources: Global Constraints (Markers), spec §7 and §10,
// supervisor ruling R11 (revised: it supersedes the plan's isForbiddenAttr line and C7's red
// test). Task 3 changes nothing in inlineEdit.ts, so every test here is a pin.
//
// Hand edits are untouchable (spec §7), so the marker must survive the sanitiser (§10). An
// element the sanitiser keeps because its signature matches an element already in the unit
// (every attribute equal, markers included) keeps its markers: a moved bullet or a duplicated
// one keeps them through a text edit of its list. A text edit still never introduces a marker:
// an element that matches no original keeps no attribute (only a validated span style and the
// empty data-tellr-style survive), so a pasted marker, or a marker added to an element that had
// none, is dropped. mergeUnitEdit never changes the unit element's own attributes, so a
// hand-made text box keeps its markers. The attribute names are literals, so this file does not
// load handLayout.ts.

/** Elements under the unit at `selector` that carry either hand marker. */
function handMarkerCount(html: string, selector: string): number {
  return parse(html).querySelector(selector)!.querySelectorAll('[data-tellr-hand],[data-tellr-hand-made]').length;
}

describe('hand markers through a text edit (Task 3: R11 revised)', () => {
  it('a moved li whose words are edited keeps its exact style and its data-tellr-hand, from the point-annotated frame (pin, R11)', () => {
    expect(POINTING, 'pointing.ts exists and exports annotatePointables').toBeDefined();
    const moved = '<li class="hi" data-tellr-hand="translate" style="translate: 0px 12px">One</li>';
    const slide = `<div class="slide"><ul class="dk-list">${moved}<li class="hi">Two</li></ul></div>`;
    // The frame shows the stage's annotated copy, so the edit it sends carries the point ids too.
    const annotated = POINTING!.annotatePointables(annotateEditableUnits(slide).html).html;
    const list = parse(annotated).querySelector('ul')!;
    expect(list.getAttribute('data-tellr-edit-kind')).toBe('list');
    const edited = list.innerHTML.replace('>One<', '>One more<');
    expect(edited).toContain('data-tellr-hand="translate"');
    expect(edited).toContain('data-tellr-point');

    const result = mustMerge(annotated, list.getAttribute('data-tellr-edit')!, edited);
    expect(result.changed).toBe(true);
    expect(stripEditAnnotations(result.html)).toBe(
      canon(
        '<div class="slide"><ul class="dk-list">' +
          '<li class="hi" data-tellr-hand="translate" style="translate: 0px 12px">One more</li>' +
          '<li class="hi">Two</li></ul></div>',
      ),
    );
  });

  it('a duplicated li with data-tellr-hand-made="copy" keeps that marker, its data-tellr-hand and its style through a text edit (pin, R11)', () => {
    const copy =
      '<li class="hi" data-tellr-hand-made="copy" data-tellr-hand="position left top" ' +
      'style="position: absolute; left: 40px; top: 8px">';
    const slide = `<div class="slide"><ul class="dk-list"><li class="hi">One</li>${copy}One</li></ul></div>`;
    const annotated = annotateEditableUnits(slide).html;
    const list = parse(annotated).querySelector('ul')!;
    const edited = list.innerHTML.replace(/>One<\/li>$/, '>One, again</li>');
    expect(edited).toContain('data-tellr-hand-made="copy"');

    const result = mustMerge(annotated, list.getAttribute('data-tellr-edit')!, edited);
    expect(result.changed).toBe(true);
    expect(stripEditAnnotations(result.html)).toBe(
      canon(`<div class="slide"><ul class="dk-list"><li class="hi">One</li>${copy}One, again</li></ul></div>`),
    );
    expect(handMarkerCount(result.html, 'ul')).toBe(1);
  });

  it('a span kept by signature in a text unit keeps both markers (pin, R11)', () => {
    const span = '<span class="accent" data-tellr-hand="z-index" data-tellr-hand-made="copy" style="z-index: 2">';
    const slide = `<div class="slide"><p>Card ${span}note</span></p></div>`;
    const annotated = annotateEditableUnits(slide).html;
    const p = parse(annotated).querySelector('p')!;
    expect(p.getAttribute('data-tellr-edit-kind')).toBe('text');
    const edited = p.innerHTML.replace('Card ', 'Card, ');
    expect(edited).toContain('data-tellr-hand="z-index"');

    const saved = stripEditAnnotations(mustMerge(annotated, p.getAttribute('data-tellr-edit')!, edited).html);
    expect(saved).toBe(canon(`<div class="slide"><p>Card, ${span}note</span></p></div>`));
  });

  it('never introduces a marker: a pasted element carrying either marker that matches no original keeps none (pin, R11)', () => {
    const listSlide = '<div class="slide"><ul class="dk-list"><li class="hi">One</li></ul></div>';
    const listAnnotated = annotateEditableUnits(listSlide).html;
    const listResult = mustMerge(
      listAnnotated,
      '0',
      '<li class="hi">One</li>' +
        '<li class="hi" data-tellr-hand="translate" style="translate: 0px 4px">Two</li>' +
        '<li data-tellr-hand-made="copy">Three</li>',
    );
    expect(stripEditAnnotations(listResult.html)).toBe(
      canon('<div class="slide"><ul class="dk-list"><li class="hi">One</li><li>Two</li><li>Three</li></ul></div>'),
    );
    expect(handMarkerCount(listResult.html, 'ul')).toBe(0);

    const textSlide = '<div class="slide"><h1>Title <span class="accent">x</span></h1></div>';
    const textAnnotated = annotateEditableUnits(textSlide).html;
    const textResult = mustMerge(
      textAnnotated,
      '0',
      'Title <span class="accent">x</span> <span class="accent" data-tellr-hand-made="text">y</span> ' +
        '<b data-tellr-hand="translate">z</b> <span data-tellr-hand="z-index" style="color: #ff0000">w</span>',
    );
    expect(stripEditAnnotations(textResult.html)).toBe(
      canon('<div class="slide"><h1>Title <span class="accent">x</span> y <b>z</b> w</h1></div>'),
    );
    expect(handMarkerCount(textResult.html, 'h1')).toBe(0);
  });

  it('never introduces a marker: an existing element returned with a marker added, or with its marker changed, keeps none (pin, R11)', () => {
    const slide =
      '<div class="slide"><ul class="dk-list"><li class="hi">One</li>' +
      '<li class="hi" data-tellr-hand="translate" style="translate: 0px 12px">Two</li></ul>' +
      '<p>Card <span class="accent">note</span></p></div>';
    const annotated = annotateEditableUnits(slide).html;
    expect(handMarkerCount(annotated, 'ul')).toBe(1);
    expect(handMarkerCount(annotated, 'p')).toBe(0);

    // The unmarked li gains a marker; the marked li's marker is widened to claim a property.
    const list = mustMerge(
      annotated,
      '0',
      '<li class="hi" data-tellr-hand="translate">One</li>' +
        '<li class="hi" data-tellr-hand="translate width" style="translate: 0px 12px">Two</li>',
    );
    expect(handMarkerCount(list.html, 'ul')).toBe(0);
    expect(parse(list.html).querySelector('ul')!.innerHTML).toBe('<li>One</li><li>Two</li>');

    const text = mustMerge(annotated, '1', 'Card <span class="accent" data-tellr-hand-made="box">note</span>');
    expect(handMarkerCount(text.html, 'p')).toBe(0);
    expect(parse(text.html).querySelector('p')!.innerHTML).toBe('Card note');
  });

  it('stripEditAnnotations keeps both hand markers, and still removes the edit and point annotations (pin, R11)', () => {
    const annotated =
      '<div class="slide" data-tellr-hand="isolation" style="isolation: isolate">' +
      '<h1 data-tellr-edit="0" data-tellr-edit-kind="text" data-tellr-point="0" data-tellr-hand="translate" style="translate: 0px 20px">T</h1>' +
      '<div class="card" data-tellr-point="1" data-tellr-hand-made="box" data-tellr-hand="position left top width height" ' +
      'style="position: absolute; left: 10px; top: 20px; width: 100px; height: 50px; box-sizing: border-box"></div>' +
      '<li class="x" data-tellr-hand-made="spacer" aria-hidden="true" style="visibility:hidden"></li></div>';
    expect(stripEditAnnotations(annotated)).toBe(
      canon(
        '<div class="slide" data-tellr-hand="isolation" style="isolation: isolate">' +
          '<h1 data-tellr-hand="translate" style="translate: 0px 20px">T</h1>' +
          '<div class="card" data-tellr-hand-made="box" data-tellr-hand="position left top width height" ' +
          'style="position: absolute; left: 10px; top: 20px; width: 100px; height: 50px; box-sizing: border-box"></div>' +
          '<li class="x" data-tellr-hand-made="spacer" aria-hidden="true" style="visibility:hidden"></li></div>',
      ),
    );
  });

  it('a hand-made text box is a text unit and keeps its own markers and style through mergeUnitEdit (pin, R11)', () => {
    const box =
      '<div data-tellr-hand-made="text" data-tellr-hand="position left top width height" ' +
      'style="position: absolute; left: 490px; top: 330px; width: 300px; height: 60px; box-sizing: border-box">';
    const slide = `<div class="slide"><h1>Title</h1>${box}New text</div></div>`;
    const annotated = annotateEditableUnits(slide);
    expect(unitSummary(annotated.html)).toEqual([
      ['h1', 'text', 'Title'],
      ['div', 'text', 'New text'],
    ]);
    const result = mustMerge(annotated.html, '1', 'Hello <b>world</b>');
    expect(result.changed).toBe(true);
    expect(stripEditAnnotations(result.html)).toBe(canon(`<div class="slide"><h1>Title</h1>${box}Hello <b>world</b></div></div>`));
  });
});

// ── Hand layout (movable boxes, Task 4): hand-made units and list spacers ─────
//
// A new text box or box (data-tellr-hand-made="text" / "box") must open for typing even while
// it is empty, so annotateEditableUnits makes it a text unit whenever it is inline-only, as a
// child of <body> too; the loop's own guards (inside a SKIP element, inside another unit) still
// apply. Every other element keeps today's rule: an empty copy or a spacer is not a unit.
//
// A delete leaves a spacer of the deleted element's own tag (C11), so an li spacer sits in a
// list. The sanitiser keeps an li that matched an original li of the unit exactly (its
// signature) and is marked spacer, empty, in its place, so a text edit of another bullet does
// not close the gap. An li that matched no original is built bare, so a pasted spacer li still
// has no marker and is dropped when empty: a text edit never introduces a spacer.
//
// Sources: the task-4 brief (Files, Step 1), PLAN-CORRECTIONS C11 and Addendum (Task 3), then
// supervisor ruling S8. Tests that pass before Task 4 are marked "pin". The attribute names
// are literals, as above.

const HAND_TEXT_BOX =
  '<div class="ad-body" data-tellr-hand-made="text" data-tellr-hand="width height position left top" ' +
  'style="box-sizing: border-box; margin: 0px; width: 400px; height: 64px; position: absolute; left: 440px; top: 328px">';
const HAND_BOX =
  '<div class="ad-card" data-tellr-hand-made="box" data-tellr-hand="width height position left top" ' +
  'style="box-sizing: border-box; margin: 0px; width: 320px; height: 200px; position: absolute; left: 480px; top: 260px">';
const HAND_FALLBACK_BOX =
  '<div data-tellr-hand-made="box" data-tellr-hand="width height background-color border-color border-width border-style position left top" ' +
  'style="box-sizing: border-box; margin: 0px; width: 320px; height: 200px; background-color: #ffffff; border-color: #e5e7eb; ' +
  'border-width: 1px; border-style: solid; position: absolute; left: 480px; top: 260px">';
const SPACER_LI =
  '<li data-tellr-hand-made="spacer" aria-hidden="true" style="visibility: hidden; box-sizing: border-box; ' +
  'margin: 0px 0px 0px 0px; width: 600px; height: 33px; flex: none" data-tellr-hand="width height flex"></li>';

/** positioned_section.html (tests/fixtures/hand_layout) with its second bullet deleted in flow. */
const SPACED_LIST_SLIDE = readFileSync(resolve(__dirname, '../../../tests/fixtures/hand_layout/positioned_section.html'), 'utf8').replace(
  '<li>Median query latency under 400 ms</li>',
  SPACER_LI,
);

describe('hand-made text boxes and list spacers (movable boxes Task 4: S8)', () => {
  it('hand-made text and box are units even when empty (brief Step 1, S8)', () => {
    const slide =
      `<div class="slide"><h1>Title</h1>${HAND_TEXT_BOX}</div>${HAND_BOX}</div>${HAND_FALLBACK_BOX}  \n </div>` +
      `${HAND_TEXT_BOX}Text</div></div>`;
    const annotated = annotateEditableUnits(slide);
    expect(unitSummary(annotated.html)).toEqual([
      ['h1', 'text', 'Title'],
      ['div', 'text', ''],
      ['div', 'text', ''],
      ['div', 'text', ''],
      ['div', 'text', 'Text'],
    ]);
    expect(annotated.unitCount).toBe(5);
    expect(stripEditAnnotations(annotated.html)).toBe(canon(slide));

    // Typing into the empty ones lands, and their own markers and style stay.
    const typed = mustMerge(annotated.html, '1', 'Hello <b>world</b>');
    expect(typed.changed).toBe(true);
    const boxed = mustMerge(typed.html, '2', 'Note');
    expect(stripEditAnnotations(boxed.html)).toBe(
      canon(
        `<div class="slide"><h1>Title</h1>${HAND_TEXT_BOX}Hello <b>world</b></div>${HAND_BOX}Note</div>${HAND_FALLBACK_BOX}  \n </div>` +
          `${HAND_TEXT_BOX}Text</div></div>`,
      ),
    );
  });

  it('a hand-made text box or box is a unit as a child of <body> too, on a slide with no .slide (S8)', () => {
    const slide = `<div class="frame"><p>Body</p></div>${HAND_TEXT_BOX}Text</div>${HAND_BOX}</div>`;
    expect(unitSummary(annotateEditableUnits(slide).html)).toEqual([
      ['p', 'text', 'Body'],
      ['div', 'text', 'Text'],
      ['div', 'text', ''],
    ]);
  });

  it('a hand-made box holding a block is not a unit itself, and the loop guards still apply: inside a SKIP element or another unit (pin, S8)', () => {
    const slide =
      '<div class="slide">' +
      '<div data-tellr-hand-made="box"><p>Inner</p></div>' +
      '<p>Lead <span data-tellr-hand-made="text"></span></p>' +
      '<button><div data-tellr-hand-made="box"></div></button>' +
      '</div>';
    expect(unitSummary(annotateEditableUnits(slide).html)).toEqual([
      ['p', 'text', 'Inner'],
      ['p', 'text', 'Lead'],
    ]);
  });

  it('only the exact values text and box count: other spellings stay under the normal rule (pin, S8)', () => {
    const slide =
      '<div class="slide">' +
      '<div data-tellr-hand-made="Text"></div><div data-tellr-hand-made="box "></div><div data-tellr-hand-made=""></div>' +
      '<div data-tellr-hand-made="textbox"></div><div data-tellr-hand="width"></div>' +
      '</div>';
    expect(unitSummary(annotateEditableUnits(slide).html)).toEqual([]);
  });

  it('an empty copy or a spacer is not a unit; a copy with text is one by the normal rule, never as a child of <body> (pin, S8)', () => {
    const slide =
      '<div class="slide">' +
      '<div data-tellr-hand-made="copy" style="position: absolute"></div>' +
      '<div data-tellr-hand-made="spacer" aria-hidden="true" style="visibility: hidden"></div>' +
      '<div data-tellr-hand-made="copy" style="position: absolute">Copied</div>' +
      '</div>';
    expect(unitSummary(annotateEditableUnits(slide).html)).toEqual([['div', 'text', 'Copied']]);
    const top = '<div class="frame"><p>x</p></div><div data-tellr-hand-made="copy">Copied</div><div data-tellr-hand-made="spacer"></div>';
    expect(unitSummary(annotateEditableUnits(top).html)).toEqual([['p', 'text', 'x']]);
  });

  it('a list holding a spacer li is still one list unit (pin, S8)', () => {
    const list = parse(annotateEditableUnits(SPACED_LIST_SLIDE).html).querySelector('ul')!;
    expect(list.getAttribute('data-tellr-edit-kind')).toBe('list');
    expect(list.querySelectorAll('[data-tellr-edit]')).toHaveLength(0);
  });

  it('a list keeps its spacer li, empty and in place, through a text edit of another bullet (S8)', () => {
    expect(SPACED_LIST_SLIDE).toContain('data-tellr-hand-made="spacer"');
    expect(POINTING, 'pointing.ts exists and exports annotatePointables').toBeDefined();
    // From the point-annotated frame, as the stage sends it, and from the bare annotated copy.
    for (const annotated of [annotateEditableUnits(SPACED_LIST_SLIDE).html, POINTING!.annotatePointables(annotateEditableUnits(SPACED_LIST_SLIDE).html).html]) {
      const list = parse(annotated).querySelector('ul')!;
      const id = list.getAttribute('data-tellr-edit')!;
      for (const [from, to] of [
        ['down by a third', 'down by half'],
        ['above 50k', 'above 60k'],
      ]) {
        const edited = list.innerHTML.replace(from, to);
        expect(edited).toContain('data-tellr-hand-made="spacer"');
        const result = mustMerge(annotated, id, edited);
        expect(result.changed).toBe(true);
        expect(stripEditAnnotations(result.html)).toBe(canon(SPACED_LIST_SLIDE.replace(from, to)));
      }
      // Its own content merged back is no change.
      expect(mustMerge(annotated, id, list.innerHTML).changed).toBe(false);
    }
  });

  it('a list with a spacer keeps that one only: a second spacer li whose attributes match no original is dropped (S8)', () => {
    const annotated = annotateEditableUnits(SPACED_LIST_SLIDE).html;
    const list = parse(annotated).querySelector('ul')!;
    const pasted = SPACER_LI.replace('width: 600px', 'width: 300px');
    const edited = list.innerHTML.replace('<li>Support', `${pasted}<li>Support`);
    expect(edited.split('data-tellr-hand-made="spacer"')).toHaveLength(3);
    const saved = stripEditAnnotations(mustMerge(annotated, list.getAttribute('data-tellr-edit')!, edited).html);
    expect(saved).toBe(canon(SPACED_LIST_SLIDE));
  });

  it('a pasted spacer li that matches no original is still dropped: a text edit cannot introduce one (pin, S8)', () => {
    const slide = '<div class="slide"><ul class="dk-list"><li>One</li><li>Two</li></ul></div>';
    const { saved } = saveEdit(slide, '0', `<li>One</li>${SPACER_LI}<li>Two!</li>`);
    expect(saved).toBe(canon('<div class="slide"><ul class="dk-list"><li>One</li><li>Two!</li></ul></div>'));
    expect(saved).not.toContain('data-tellr-hand-made');
  });

  it('an empty li kept by signature with any other hand-made value is still dropped, as today (pin, S8)', () => {
    const copyLi = '<li class="hi" data-tellr-hand-made="copy" style="position: absolute; left: 4px; top: 4px"></li>';
    const slide = `<div class="slide"><ul class="dk-list"><li class="hi">One</li>${copyLi}<li class="hi">Two</li></ul></div>`;
    const annotated = annotateEditableUnits(slide).html;
    const list = parse(annotated).querySelector('ul')!;
    const saved = stripEditAnnotations(mustMerge(annotated, list.getAttribute('data-tellr-edit')!, list.innerHTML.replace('>Two<', '>Two!<')).html);
    expect(saved).toBe(canon('<div class="slide"><ul class="dk-list"><li class="hi">One</li><li class="hi">Two!</li></ul></div>'));
  });
});
