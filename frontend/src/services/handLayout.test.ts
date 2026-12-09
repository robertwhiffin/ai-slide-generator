/**
 * Hand layout on the slide stage, Task 3: the hand layout model in `./handLayout`.
 *
 * The stage saves a move, resize, fill, border or front/back change by re-deriving the slide's
 * stored HTML: setHandStyles writes the validated inline properties onto one element, named by
 * Ask Tellr's addressing ({ path, tag }), and keeps the element's data-tellr-hand marker equal
 * to the hand properties now set. Nothing else in the slide may change.
 *
 * Sources, with later ones overriding earlier ones: the task-3 brief (Interfaces, Step 1), the
 * Global Constraints (markers, value rules), PLAN-CORRECTIONS C5, C6, C8, C9, then supervisor
 * rulings R1-R10. Each test name ends with the source it pins.
 *
 * C5: styles are read from the raw `style` attribute, never through the CSSOM (`el.style`):
 * jsdom rewrites values and drops properties it does not know, so a CSSOM read here would
 * disagree with Chrome. The declaration splitter below is the test's own.
 *
 * Every parse uses the body-context prefix, as the stage document does. The fixtures are
 * tests/fixtures/hand_layout/* (synthetic, shared with Tasks 4, 10, 11, 12) and the Meridian
 * gold slides, evals/fixtures/meridian/gold/*.html, used as they are.
 */
import { existsSync, readFileSync, readdirSync } from 'fs';
import { createRequire } from 'module';
import { resolve } from 'path';
import type * as TS from 'typescript';
import { describe, expect, it } from 'vitest';
import { annotateEditableUnits, stripEditAnnotations } from './inlineEdit';
import { annotatePointables, describePoint } from './pointing';
import { findSlideRoot } from './slideDocument';
import {
  HAND_ATTR,
  HAND_EDIT_PREFIX,
  HAND_MADE_ATTR,
  HAND_PROPERTIES,
  addHandElement,
  chartScriptGuarded,
  deckLook,
  deleteElements,
  duplicateElements,
  handAttrOf,
  holdsChart,
  readHandStyles,
  setHandStyles,
  slideRootRef,
  stackingStyles,
  styleAttrOf,
  validateHandStyles,
  type DeckLook,
  type ElementRef,
  type HandStyles,
  type Measured,
  type RootMeasured,
} from './handLayout';

// ── fixtures ──────────────────────────────────────────────────────────────────

const REPO = resolve(__dirname, '../../..');
const HAND_DIR = resolve(REPO, 'tests/fixtures/hand_layout');
const GOLD_DIR = resolve(REPO, 'evals/fixtures/meridian/gold');

function handFile(name: string): string {
  return readFileSync(resolve(HAND_DIR, name), 'utf8');
}

const FLOW_ROW = handFile('flow_row.html');
const GANTT = handFile('gantt.html');
const TWO_CHARTS = handFile('two_charts.html');
const UNGUARDED = handFile('unguarded_chart.html');
const POSITIONED = handFile('positioned_section.html');

const HAND_SLIDES: Array<[string, string]> = [
  ['flow_row.html', FLOW_ROW],
  ['gantt.html', GANTT],
  ['two_charts.html', TWO_CHARTS],
  ['unguarded_chart.html', UNGUARDED],
  ['positioned_section.html', POSITIONED],
];

const GOLD: Array<[string, string]> = readdirSync(GOLD_DIR)
  .filter((name) => name.endsWith('.html'))
  .sort((a, b) => parseInt(a, 10) - parseInt(b, 10))
  .map((name): [string, string] => [`gold ${name}`, readFileSync(resolve(GOLD_DIR, name), 'utf8')]);

/** R3: a leading <style> stays in <body> in a body-context parse, and must survive. */
const LEADING_STYLE_SLIDE =
  '<style>.a{color:red}</style><div class="slide"><p class="a" style="margin:0">x</p><div class="box">y</div></div>';

const ALL_SLIDES: Array<[string, string]> = [
  ...HAND_SLIDES,
  ...GOLD,
  ['synthetic leading <style>', LEADING_STYLE_SLIDE],
];

/** The Global Constraints list, in its order. Written out here so a wrong export cannot hide. */
const EXPECTED_PROPERTIES = [
  'translate',
  'width',
  'height',
  'margin-right',
  'margin-bottom',
  'flex',
  'max-width',
  'background-color',
  'border-color',
  'border-width',
  'border-style',
  'position',
  'left',
  'top',
  'z-index',
  'isolation',
] as const;

const HAND = 'data-tellr-hand';
const HAND_MADE = 'data-tellr-hand-made';

// ── helpers ───────────────────────────────────────────────────────────────────

/** Body-context parse, as the stage document does. */
function parse(html: string): Document {
  return new DOMParser().parseFromString('<!DOCTYPE html><body>' + html, 'text/html');
}

/** The dot-joined element-child index path of `el` from <body> ('' for <body> itself). */
function pathOf(el: Element): string {
  const steps: number[] = [];
  let cur: Element = el;
  while (cur !== cur.ownerDocument.body) {
    const parent = cur.parentElement;
    if (!parent) throw new Error('element is not inside <body>');
    steps.unshift(Array.prototype.indexOf.call(parent.children, cur));
    cur = parent;
  }
  return steps.join('.');
}

function refOf(el: Element): ElementRef {
  return { path: pathOf(el), tag: el.localName.toLowerCase() };
}

/** The ref of the `index`th element `selector` matches in a body-context parse of `html`. */
function refIn(html: string, selector: string, index = 0): ElementRef {
  const el = parse(html).body.querySelectorAll(selector)[index];
  if (!el) throw new Error(`no element ${selector} [${index}]`);
  return refOf(el);
}

/** R2's resolution, written independently: digits-only steps, in range, matching tag. */
function resolveIn(body: HTMLElement, ref: ElementRef): Element | null {
  let cur: Element = body;
  if (ref.path !== '') {
    for (const step of ref.path.split('.')) {
      if (!/^[0-9]+$/.test(step)) return null;
      const next = cur.children.item(Number(step));
      if (!next) return null;
      cur = next;
    }
  }
  return cur.localName.toLowerCase() === ref.tag ? cur : null;
}

function elementAt(html: string, ref: ElementRef): Element {
  const el = resolveIn(parse(html).body, ref);
  if (!el) throw new Error(`no element at ${JSON.stringify(ref)}`);
  return el;
}

/** Splits a style attribute into trimmed, non-empty declarations, on `;` outside () and quotes. */
function declarations(style: string | null): string[] {
  const out: string[] = [];
  let cur = '';
  let depth = 0;
  let quote: string | null = null;
  for (const ch of style ?? '') {
    if (quote) {
      cur += ch;
      if (ch === quote) quote = null;
      continue;
    }
    if (ch === '"' || ch === "'") quote = ch;
    else if (ch === '(') depth += 1;
    else if (ch === ')') depth = Math.max(0, depth - 1);
    else if (ch === ';' && depth === 0) {
      out.push(cur);
      cur = '';
      continue;
    }
    cur += ch;
  }
  out.push(cur);
  return out.map((d) => d.trim()).filter((d) => d !== '');
}

function propName(decl: string): string {
  const colon = decl.indexOf(':');
  return (colon < 0 ? decl : decl.slice(0, colon)).trim().toLowerCase();
}

/**
 * R4, as a model: the original declarations minus every one of a key of `styles`, then
 * `name: value` for each non-null key in HAND_PROPERTIES order, joined with '; '. Null when
 * nothing is left. `styles` must already hold canonical values.
 */
function expectedStyle(original: string | null, styles: HandStyles): string | null {
  const keys = Object.keys(styles);
  const kept = declarations(original).filter((d) => !keys.includes(propName(d)));
  const added = EXPECTED_PROPERTIES.filter((p) => typeof styles[p] === 'string').map((p) => `${p}: ${styles[p]}`);
  const all = [...kept, ...added];
  return all.length > 0 ? all.join('; ') : null;
}

function attrList(el: Element, skip: readonly string[] = []): string[] {
  return Array.from(el.attributes)
    .filter((a) => !skip.includes(a.name))
    .map((a) => `${a.name}=${JSON.stringify(a.value)}`)
    .sort();
}

/**
 * One line per node, in document order: where it is, its type, and for an element its tag and
 * every attribute (sorted). The target's style and data-tellr-hand are left out, so two trees
 * whose lines match are equal everywhere but those two attributes of the target.
 */
function treeLines(body: HTMLElement, target: Element | null): string[] {
  const lines: string[] = [];
  const visit = (node: Node, where: string) => {
    if (node.nodeType === Node.ELEMENT_NODE) {
      const el = node as Element;
      const isTarget = el === target;
      const attrs = attrList(el, isTarget ? ['style', HAND] : []);
      lines.push(`${where} <${el.localName}>${isTarget ? ' TARGET' : ''} ${attrs.join(' ')}`);
    } else {
      lines.push(`${where} #${node.nodeType} ${JSON.stringify(node.nodeValue)}`);
    }
    node.childNodes.forEach((child, i) => visit(child, `${where}/${i}`));
  };
  visit(body, 'body');
  return lines;
}

/**
 * Asserts `after` equals `before` everywhere but the target's style and data-tellr-hand
 * (same tree shape, tags, text, comments and attribute sets), and returns the target in each.
 */
function onlyTargetChanged(before: string, after: string, ref: ElementRef): { was: Element; now: Element } {
  const a = parse(before).body;
  const b = parse(after).body;
  const was = resolveIn(a, ref);
  expect(was, `the input has an element at ${JSON.stringify(ref)}`).not.toBeNull();
  const now = resolveIn(b, ref);
  expect(treeLines(b, now)).toEqual(treeLines(a, was));
  return { was: was!, now: now! };
}

function mustSet(html: string, ref: ElementRef, styles: HandStyles): string {
  const out = setHandStyles(html, ref, styles);
  expect(out, `setHandStyles(…, ${JSON.stringify(ref)}, ${JSON.stringify(styles)}) returned null`).not.toBeNull();
  return out as string;
}

/** The target's raw style and marker attributes in `html`. */
function attrsAt(html: string, ref: ElementRef): { style: string | null; hand: string | null; made: string | null } {
  const el = elementAt(html, ref);
  return { style: el.getAttribute('style'), hand: el.getAttribute(HAND), made: el.getAttribute(HAND_MADE) };
}

/** A one-element slide whose element carries the given attributes, for the style-text cases. */
function oneBox(attrs: string): { html: string; ref: ElementRef } {
  const html = `<div class="slide"><div class="box" ${attrs}>x</div></div>`;
  return { html, ref: { path: '0.0', tag: 'div' } };
}

/** Every annotation attribute, by element path, so a test can tell they all survive. */
function annotationMap(html: string): string[] {
  return Array.from(parse(html).body.querySelectorAll('*'))
    .map((el) => {
      const kept = Array.from(el.attributes)
        .filter((a) => a.name.startsWith('data-tellr-edit') || a.name.startsWith('data-tellr-point'))
        .map((a) => `${a.name}=${a.value}`)
        .sort();
      return kept.length ? `${pathOf(el)} ${kept.join(' ')}` : '';
    })
    .filter(Boolean);
}

/** The gold-slide target: the first element under the root with an inline style, else its first child. */
function goldTarget(html: string): ElementRef {
  const doc = parse(html);
  const root = findSlideRoot(doc);
  const el = root.querySelector('[style]') ?? root.firstElementChild;
  if (!el) throw new Error('gold slide has no element under its root');
  return refOf(el);
}

const SLIDE_HANDLES = ['{{image:abc123}}', '{{slide:number}}'];

// ── constants and module shape ────────────────────────────────────────────────

describe('constants (brief Interfaces, Global Constraints)', () => {
  it('names the two markers and the hand-edit finding prefix exactly', () => {
    expect(HAND_ATTR).toBe('data-tellr-hand');
    expect(HAND_MADE_ATTR).toBe('data-tellr-hand-made');
    expect(HAND_EDIT_PREFIX).toBe('Hand edit: ');
  });

  it('HAND_PROPERTIES is exactly the Global Constraints list, in its order', () => {
    expect([...HAND_PROPERTIES]).toEqual([...EXPECTED_PROPERTIES]);
  });
});

describe('handLayout.ts source (C6, R1: Task 10 reads it with a regex; no import cycle)', () => {
  const source = () => readFileSync(resolve(__dirname, 'handLayout.ts'), 'utf8');

  it('HAND_PROPERTIES is one literal array of string literals, readable with a regex', () => {
    const found = [...source().matchAll(/export const HAND_PROPERTIES\b[^=]*=\s*\[([^\]]*)\]/g)];
    expect(found, 'exactly one `export const HAND_PROPERTIES … = [ … ]`').toHaveLength(1);
    const items = found[0][1]
      .split(',')
      .map((s) => s.trim())
      .filter((s) => s !== '');
    for (const item of items) expect(item, 'each entry is a quoted name').toMatch(/^(['"])[a-z-]+\1$/);
    expect(items.map((s) => s.slice(1, -1))).toEqual([...EXPECTED_PROPERTIES]);
  });

  it('HAND_ATTR, HAND_MADE_ATTR and HAND_EDIT_PREFIX are string-literal export consts', () => {
    const src = source();
    expect(src).toMatch(/export const HAND_ATTR\b(?:\s*:[^=]+)?\s*=\s*(['"])data-tellr-hand\1/);
    expect(src).toMatch(/export const HAND_MADE_ATTR\b(?:\s*:[^=]+)?\s*=\s*(['"])data-tellr-hand-made\1/);
    expect(src).toMatch(/export const HAND_EDIT_PREFIX\b(?:\s*:[^=]+)?\s*=\s*(['"])Hand edit: \1/);
  });

  it('imports at run time from ./textStyle only (type-only imports aside), and textStyle.ts imports nothing', () => {
    // A plain require: typescript is CommonJS, and its named exports are not statically visible.
    const ts = createRequire(import.meta.url)('typescript') as typeof TS;
    const runtime = (file: string): string[] => {
      const text = readFileSync(resolve(__dirname, file), 'utf8');
      const sf = ts.createSourceFile(file, text, ts.ScriptTarget.Latest, true);
      const specs: string[] = [];
      const visit = (node: TS.Node) => {
        if (ts.isImportDeclaration(node)) {
          // `import type { … }` is erased. `import { type X }` is not: under verbatimModuleSyntax
          // the statement stays, so it still loads the module.
          if (!node.importClause?.isTypeOnly) specs.push((node.moduleSpecifier as TS.StringLiteral).text);
        } else if (ts.isExportDeclaration(node) && node.moduleSpecifier) {
          if (!node.isTypeOnly) specs.push((node.moduleSpecifier as TS.StringLiteral).text);
        } else if (
          ts.isCallExpression(node) &&
          (node.expression.kind === ts.SyntaxKind.ImportKeyword ||
            (ts.isIdentifier(node.expression) && node.expression.text === 'require'))
        ) {
          specs.push('<dynamic import or require>');
        }
        ts.forEachChild(node, visit);
      };
      visit(sf);
      return specs;
    };
    const specs = runtime('handLayout.ts');
    expect(specs.length, 'handLayout.ts uses normaliseColor from ./textStyle').toBeGreaterThan(0);
    for (const spec of specs) expect(['./textStyle', './textStyle.ts']).toContain(spec);
    expect(runtime('textStyle.ts')).toEqual([]);
  });
});

// ── fixtures (C8, C9; Tasks 4, 10, 11, 12 rely on these shapes) ───────────────

describe('tests/fixtures/hand_layout (brief Files, C8, C9)', () => {
  const css = (name: string) => handFile(name.replace(/\.html$/, '.css'));
  /** The declarations of the first rule whose selector is exactly `selector`. */
  const rule = (sheet: string, selector: string): string[] => {
    const escaped = selector.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
    const m = new RegExp(`(?:^|\\})\\s*${escaped}\\s*\\{([^}]*)\\}`, 'm').exec(sheet);
    expect(m, `a ${selector} rule`).not.toBeNull();
    return declarations(m![1]);
  };
  const luminance = (hex: string): number => {
    const [r, g, b] = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255).map((v) =>
      v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4,
    );
    return 0.2126 * r + 0.7152 * g + 0.0722 * b;
  };

  it('loads the 10 gold slides (an empty loop would pass silently)', () => {
    expect(GOLD).toHaveLength(10);
  });

  it.each(HAND_SLIDES)('%s: has its .css beside it, and no <style> of its own', (name, html) => {
    expect(existsSync(resolve(HAND_DIR, name.replace(/\.html$/, '.css')))).toBe(true);
    expect(html).not.toMatch(/<style/i);
    expect(findSlideRoot(parse(html)).classList.contains('slide')).toBe(true);
  });

  it('flow_row: a .slide root of the brief shape, four .ad-card boxes in one flex row with → and one .ad-darrow between them', () => {
    const sheet = css('flow_row.html');
    expect(rule(sheet, '.slide')).toEqual(
      expect.arrayContaining(['position:absolute', 'inset:0', 'padding:72px 88px', 'display:flex', 'flex-direction:column']),
    );
    const doc = parse(FLOW_ROW);
    const root = findSlideRoot(doc);
    expect(root.parentElement).toBe(doc.body);
    const cards = Array.from(root.querySelectorAll('.ad-card'));
    expect(cards).toHaveLength(4);
    const row = cards[0].parentElement!;
    expect(cards.every((c) => c.parentElement === row)).toBe(true);
    expect(rule(sheet, `.${row.classList[0]}`)).toContain('display:flex');
    const between = Array.from(row.children).filter((c) => !c.classList.contains('ad-card'));
    expect(between.filter((c) => c.textContent?.trim() === '→').length).toBeGreaterThanOrEqual(2);
    expect(between.filter((c) => c.classList.contains('ad-darrow'))).toHaveLength(1);
    const darrow = rule(sheet, '.ad-darrow');
    expect(darrow).toContain('flex:1');
    expect(darrow.some((d) => /^border-top:.*dashed/.test(d))).toBe(true);
    expect(sheet).toMatch(/\.ad-darrow::after\s*\{/);
  });

  it('flow_row: a navy callout with a label and an .ad-body sentence, a note, and an absolute .footer holding {{slide:number}}', () => {
    const sheet = css('flow_row.html');
    const doc = parse(FLOW_ROW);
    const callout = doc.querySelector('.ad-callout')!;
    expect(callout).not.toBeNull();
    expect(callout.querySelector('.ad-callout-label')?.textContent?.trim()).toBeTruthy();
    expect(callout.querySelector('.ad-body')?.textContent?.trim()).toMatch(/\.$/);
    expect(rule(sheet, '.ad-body').length).toBeGreaterThan(0);
    expect(rule(sheet, '.ad-callout').some((d) => /^background:#1b3139$/.test(d))).toBe(true);
    expect(doc.querySelector('.ad-note')).not.toBeNull();
    expect(rule(sheet, '.footer')).toContain('position:absolute');
    expect(doc.querySelector('.footer')!.innerHTML).toContain('{{slide:number}}');
  });

  it('flow_row: one <img src="{{image:abc123}}">, one box with the deck inline style padding:12px, and a light line colour that is not #e5e7eb (C8)', () => {
    const doc = parse(FLOW_ROW);
    const imgs = Array.from(doc.querySelectorAll('img'));
    expect(imgs.map((i) => i.getAttribute('src'))).toEqual(['{{image:abc123}}']);
    const styled = Array.from(doc.querySelectorAll('.ad-card[style]'));
    expect(styled.map((c) => c.getAttribute('style'))).toEqual(['padding:12px']);
    const cardBorder = rule(css('flow_row.html'), '.ad-card').find((d) => d.startsWith('border:'));
    const hex = /#[0-9a-f]{6}\b/i.exec(cardBorder ?? '')?.[0].toLowerCase();
    expect(hex, 'the .ad-card border is a #rrggbb literal').toBeDefined();
    expect(hex).not.toBe('#e5e7eb');
    expect(luminance(hex!)).toBeGreaterThan(0.8);
    expect(luminance(hex!)).toBeLessThan(1);
  });

  it('gantt: .gantt-bar is absolute, top:50%, transform:translateY(-50%), and gantt.css defines no card class (C8)', () => {
    const sheet = css('gantt.html');
    expect(rule(sheet, '.gantt-bar')).toEqual(
      expect.arrayContaining(['position:absolute', 'top:50%', 'transform:translateY(-50%)']),
    );
    expect(parse(GANTT).querySelectorAll('.gantt-track > .gantt-bar').length).toBeGreaterThanOrEqual(2);
    expect(sheet).not.toMatch(/card/i);
  });

  it('two_charts: two canvases with ids, one guarded `// Canvas: <id>` block each in two_charts.js', () => {
    const ids = Array.from(parse(TWO_CHARTS).querySelectorAll('canvas')).map((c) => c.id);
    expect(ids).toHaveLength(2);
    expect(ids.every(Boolean)).toBe(true);
    const js = handFile('two_charts.js');
    const blocks = js.split(/(?=\/\/\s*Canvas:)/).filter((b) => /\/\/\s*Canvas:/.test(b));
    expect(blocks).toHaveLength(2);
    blocks.forEach((block, i) => {
      expect(block).toMatch(new RegExp(`^//\\s*Canvas:\\s*${ids[i]}\\b`));
      const v = new RegExp(`const (\\w+) = document\\.getElementById\\('${ids[i]}'\\);`).exec(block)?.[1];
      expect(v, `block ${i} binds its canvas by id`).toBeDefined();
      expect(block).toMatch(new RegExp(`if \\(${v}\\) \\{\\s*new Chart\\(${v},`));
    });
  });

  it('unguarded_chart: a canvas with id x and an unguarded new Chart(document.getElementById(\'x\').getContext(\'2d\'), …)', () => {
    expect(Array.from(parse(UNGUARDED).querySelectorAll('canvas')).map((c) => c.id)).toEqual(['x']);
    const js = handFile('unguarded_chart.js');
    expect(js).toMatch(/^\/\/\s*Canvas:\s*x\b/);
    expect(js).toContain("new Chart(document.getElementById('x').getContext('2d'), {");
    expect(js).not.toMatch(/\bif\s*\(/);
  });

  it('positioned_section: body > div.slide with no position of its own, content in a child section{position:relative;padding:40px} (C9)', () => {
    const sheet = css('positioned_section.html');
    const doc = parse(POSITIONED);
    const root = findSlideRoot(doc);
    expect(root.localName).toBe('div');
    expect(root.parentElement).toBe(doc.body);
    expect(root.hasAttribute('style')).toBe(false);
    expect(rule(sheet, '.slide').some((d) => propName(d) === 'position')).toBe(false);
    expect(Array.from(root.children).map((c) => c.localName)).toEqual(['section']);
    expect(rule(sheet, 'section')).toEqual(['position:relative', 'padding:40px']);
  });
});

// ── validateHandStyles ────────────────────────────────────────────────────────

describe('validateHandStyles: the Global Constraints value rules (R10)', () => {
  it('accepts {translate: "12.6px -3px"} as "13px -3px" and {background-color: "#FF0000"} as "#ff0000" (brief Step 1)', () => {
    expect(validateHandStyles({ translate: '12.6px -3px' })).toEqual({ translate: '13px -3px' });
    expect(validateHandStyles({ 'background-color': '#FF0000' })).toEqual({ 'background-color': '#ff0000' });
  });

  it.each<[string, unknown]>([
    ['translate 2000px 0px', { translate: '2000px 0px' }],
    ['top calc(1px)', { top: 'calc(1px)' }],
    ['position fixed', { position: 'fixed' }],
    ['background-color url(x)', { 'background-color': 'url(x)' }],
    ['an unknown property (color)', { color: '#ffffff' }],
    ['an unknown property (box-sizing)', { 'box-sizing': 'border-box' }],
    ['an unknown property (transform)', { transform: 'translateY(-50%)' }],
    ['a property in another case (Translate)', { Translate: '1px 2px' }],
    ['a number value', { width: 12 }],
    ['a boolean value', { width: true }],
    ['an object value', { width: { value: '12px' } }],
    ['an array value', { width: ['12px'] }],
    ['an undefined value', { width: undefined }],
  ])('rejects %s (brief Step 1, R10)', (_name, styles) => {
    expect(validateHandStyles(styles)).toBeNull();
  });

  it.each<[string, unknown]>([
    ['null', null],
    ['undefined', undefined],
    ['a string', 'translate: 1px 2px'],
    ['a number', 42],
    ['an array', [['translate', '1px 2px']]],
    ['an empty array', []],
  ])('rejects %s as the whole input (R10)', (_name, styles) => {
    expect(validateHandStyles(styles)).toBeNull();
  });

  it('one bad key rejects the whole object (Global Constraints, R10)', () => {
    expect(validateHandStyles({ translate: '1px 2px', position: 'fixed' })).toBeNull();
    expect(validateHandStyles({ translate: '1px 2px', color: '#ffffff' })).toBeNull();
    expect(validateHandStyles({ width: '10px', height: '0px' })).toBeNull();
  });

  it('{} is valid and gives {}; null is accepted for every property (removal) and kept as null (R10)', () => {
    expect(validateHandStyles({})).toEqual({});
    const allNull = Object.fromEntries(EXPECTED_PROPERTIES.map((p) => [p, null]));
    expect(validateHandStyles(allNull)).toEqual(allNull);
    expect(validateHandStyles({ translate: null, width: '10px' })).toEqual({ translate: null, width: '10px' });
  });

  it.each<[string, string, string | null]>([
    // [input, expected canonical or null]
    ['translate', '0px 0px', '0px 0px'],
    ['translate', '-1280px 720px', '-1280px 720px'],
    ['translate', '1280px -720px', '1280px -720px'],
    ['translate', '1280.4px -720.4px', '1280px -720px'],
    ['translate', '1280.5px 0px', null],
    ['translate', '0px 720.5px', null],
    ['translate', '-1280.5px -720.5px', '-1280px -720px'],
    ['translate', '-1280.6px 0px', null],
    ['translate', '0px -721px', null],
    ['translate', '2.5px -2.5px', '3px -2px'],
    ['translate', '-0.4px 0.4px', '0px 0px'],
    ['translate', '-0.5px -0px', '0px 0px'],
    ['translate', '1PX 2Px', '1px 2px'],
    ['translate', '  4px   5px  ', '4px 5px'],
    ['translate', '4px\t5px', '4px 5px'],
    ['translate', '12px', null],
    ['translate', '1px 2px 3px', null],
    ['translate', '1px,2px', null],
    ['translate', '0 0', null],
    ['translate', '+1px 2px', null],
    ['translate', '1e1px 2px', null],
    ['translate', '.5px 2px', null],
    ['translate', '5.px 2px', null],
    ['translate', '1 px 2px', null],
    ['translate', 'calc(1px) 0px', null],
    ['width', '1px', '1px'],
    ['width', '0.5px', '1px'],
    ['width', '0.4px', null],
    ['width', '0px', null],
    ['width', '1280px', '1280px'],
    ['width', '1280.49px', '1280px'],
    ['width', '1280.5px', null],
    ['width', '-5px', null],
    ['width', '50%', null],
    ['width', 'auto', null],
    ['width', '12', null],
    ['width', ' 10.2PX ', '10px'],
    ['height', '1px', '1px'],
    ['height', '720px', '720px'],
    ['height', '720.5px', null],
    ['height', '721px', null],
    ['height', '0px', null],
    ['left', '-1280px', '-1280px'],
    ['left', '1280px', '1280px'],
    ['left', '1281px', null],
    ['left', '-0.4px', '0px'],
    ['left', '-0px', '0px'],
    ['left', '0px', '0px'],
    ['left', '0', null],
    ['top', '-1280.5px', '-1280px'],
    ['top', '-1281px', null],
    ['top', '50%', null],
    ['margin-right', '-1280px', '-1280px'],
    ['margin-right', '1280px', '1280px'],
    ['margin-right', '-1281px', null],
    ['margin-bottom', '-12.5px', '-12px'],
    ['margin-bottom', '1281px', null],
    ['margin-bottom', 'auto', null],
    ['flex', 'none', 'none'],
    ['flex', 'NONE', 'none'],
    ['flex', ' None ', 'none'],
    ['flex', '1', null],
    ['flex', '0 0 auto', null],
    ['max-width', 'none', 'none'],
    ['max-width', 'None', 'none'],
    ['max-width', '100px', null],
    ['position', 'relative', 'relative'],
    ['position', 'absolute', 'absolute'],
    ['position', 'Absolute', 'absolute'],
    ['position', 'fixed', null],
    ['position', 'static', null],
    ['position', 'sticky', null],
    ['isolation', 'isolate', 'isolate'],
    ['isolation', 'ISOLATE', 'isolate'],
    ['isolation', 'auto', null],
    ['z-index', '5', '5'],
    ['z-index', ' 7 ', '7'],
    ['z-index', '-1000', '-1000'],
    ['z-index', '1000', '1000'],
    ['z-index', '1001', null],
    ['z-index', '-1001', null],
    ['z-index', '5.4', null],
    ['z-index', '5.0', null],
    ['z-index', '+5', null],
    ['z-index', 'auto', null],
    ['z-index', '05', '5'],
    ['z-index', '-0', '0'],
    ['background-color', '#FF0000', '#ff0000'],
    ['background-color', '#abc', '#aabbcc'],
    ['background-color', 'rgb(0, 128, 255)', '#0080ff'],
    ['background-color', 'rgba(255, 0, 0, .5)', '#ff000080'],
    ['background-color', 'transparent', 'transparent'],
    ['background-color', 'Transparent', 'transparent'],
    ['background-color', 'red', null],
    ['background-color', 'url(x)', null],
    ['background-color', 'var(--brand)', null],
    ['border-color', '#E8EEED', '#e8eeed'],
    ['border-color', 'rgba(0,0,0,0.25)', '#00000040'],
    ['border-color', 'TRANSPARENT', 'transparent'],
    ['border-color', 'currentcolor', null],
    ['border-width', '0px', '0px'],
    ['border-width', '1px', '1px'],
    ['border-width', '20px', '20px'],
    ['border-width', '20.4px', '20px'],
    ['border-width', '20.5px', null],
    ['border-width', '21px', null],
    ['border-width', '-1px', null],
    ['border-width', 'thin', null],
    ['border-style', 'solid', 'solid'],
    ['border-style', 'SOLID', 'solid'],
    ['border-style', 'none', 'none'],
    ['border-style', 'dashed', null],
  ])('%s %j → %j (Global Constraints, R10)', (prop, value, expected) => {
    expect(validateHandStyles({ [prop]: value })).toEqual(expected === null ? null : { [prop]: expected });
  });

  it('reads only own enumerable string keys: an inherited, non-enumerable or symbol key is ignored (R10)', () => {
    const inherited = Object.create({ position: 'fixed' }) as Record<string, unknown>;
    inherited.translate = '1px 2px';
    expect(validateHandStyles(inherited)).toEqual({ translate: '1px 2px' });

    const hidden: Record<string, unknown> = { width: '10px' };
    Object.defineProperty(hidden, 'color', { value: 'red', enumerable: false });
    expect(validateHandStyles(hidden)).toEqual({ width: '10px' });

    expect(validateHandStyles({ [Symbol('x')]: 1, height: '20px' })).toEqual({ height: '20px' });
  });

  it('returns a fresh object holding only the canonical values; the input is not changed (R10)', () => {
    const input = { width: ' 10.2PX ', 'background-color': '#FF0000', translate: null };
    const snapshot = JSON.stringify(input);
    const out = validateHandStyles(input);
    expect(out).toEqual({ width: '10px', 'background-color': '#ff0000', translate: null });
    expect(out).not.toBe(input);
    expect(JSON.stringify(input)).toBe(snapshot);
    const same = { width: '10px' };
    expect(validateHandStyles(same)).not.toBe(same);
  });
});

// ── setHandStyles: nothing but the target changes ─────────────────────────────

describe('setHandStyles changes only the target (brief Step 1, Interfaces)', () => {
  it('flow_row: translate 0px 48px on the second box; parsed, the result equals the input everywhere but that element; handles intact', () => {
    const ref = refIn(FLOW_ROW, '.ad-card', 1);
    const out = mustSet(FLOW_ROW, ref, { translate: '0px 48px' });
    const { was, now } = onlyTargetChanged(FLOW_ROW, out, ref);
    expect(was.getAttribute('style')).toBe('padding:12px');
    expect(now.getAttribute('style')).toBe('padding:12px; translate: 0px 48px');
    expect(now.getAttribute(HAND)).toBe('translate');
    for (const handle of SLIDE_HANDLES) expect(out).toContain(handle);
    expect(out).toContain('src="{{image:abc123}}"');
  });

  it('R4 example: gold 0\'s title style="font-size:56px;" + translate gives "font-size:56px; translate: 0px 48px"', () => {
    const [, gold0] = GOLD[0];
    const ref = goldTarget(gold0);
    expect(elementAt(gold0, ref).getAttribute('style')).toBe('font-size:56px;');
    const out = mustSet(gold0, ref, { translate: '0px 48px' });
    onlyTargetChanged(gold0, out, ref);
    expect(attrsAt(out, ref)).toEqual({ style: 'font-size:56px; translate: 0px 48px', hand: 'translate', made: null });
  });

  it.each(GOLD)('%s: one element (the first with an inline style) gets translate; the deck declarations stay byte for byte', (_name, html) => {
    const ref = goldTarget(html);
    const before = elementAt(html, ref).getAttribute('style');
    const out = mustSet(html, ref, { translate: '0px 48px' });
    const { now } = onlyTargetChanged(html, out, ref);
    expect(now.getAttribute('style')).toBe(expectedStyle(before, { translate: '0px 48px' }));
    expect(now.getAttribute(HAND)).toBe('translate');
  });

  it.each(ALL_SLIDES)('%s: every element in turn — only it changes, and its style is the deck declarations plus the hand one', (name, html) => {
    // Script, style and template elements are never a hand target, so they are left out here.
    const els = Array.from(parse(html).body.querySelectorAll('*')).filter(
      (el) => !['script', 'style', 'template'].includes(el.localName),
    );
    expect(els.length).toBeGreaterThanOrEqual(3);
    for (const el of els) {
      const ref = refOf(el);
      const where = `${name} ${JSON.stringify(ref)}`;
      const out = setHandStyles(html, ref, { translate: '-8px 16px' });
      expect(out, where).not.toBeNull();
      const { now } = onlyTargetChanged(html, out!, ref);
      expect(now.getAttribute('style'), where).toBe(expectedStyle(el.getAttribute('style'), { translate: '-8px 16px' }));
      expect(now.getAttribute(HAND), where).toBe('translate');
      for (const handle of SLIDE_HANDLES) {
        expect(out!.split(handle).length, `${where} ${handle}`).toBe(html.split(handle).length);
      }
    }
  });

  it('the output is body.innerHTML of a body-context parse: a leading <style> stays, and re-serialising changes nothing (R3)', () => {
    const ref = refIn(LEADING_STYLE_SLIDE, '.box');
    expect(ref).toEqual({ path: '1.1', tag: 'div' });
    const out = mustSet(LEADING_STYLE_SLIDE, ref, { width: '200px' });
    expect(out.startsWith('<style>.a{color:red}</style>')).toBe(true);
    expect(parse(out).body.innerHTML).toBe(out);
  });

  it('gantt bar keeps its class transform: only translate is added to the inline style (brief Step 1, RF1)', () => {
    const ref = refIn(GANTT, '.gantt-bar', 1);
    const before = elementAt(GANTT, ref).getAttribute('style');
    expect(before).toBe('left:30%;width:45%;background:#15846e');
    const out = mustSet(GANTT, ref, { translate: '12px -6px' });
    const { was, now } = onlyTargetChanged(GANTT, out, ref);
    expect(declarations(now.getAttribute('style'))).toEqual([...declarations(was.getAttribute('style')), 'translate: 12px -6px']);
    expect(now.getAttribute('style')).toBe('left:30%; width:45%; background:#15846e; translate: 12px -6px');
    expect(now.getAttribute('style')).not.toMatch(/transform/);
    expect(now.getAttribute(HAND)).toBe('translate');
  });

  it('works on the stored, edit-annotated and point-annotated variants alike, with the same ref (brief Interfaces, R3)', () => {
    const stored = FLOW_ROW;
    const edited = annotateEditableUnits(stored).html;
    const pointed = annotatePointables(edited).html;
    const styles: HandStyles = { translate: '0px 48px', 'background-color': '#ff3621', width: '180px' };
    const els = Array.from(parse(stored).body.querySelectorAll('*'));
    for (const el of els) {
      const ref = refOf(el);
      const where = JSON.stringify(ref);
      const fromStored = setHandStyles(stored, ref, styles);
      const fromEdited = setHandStyles(edited, ref, styles);
      const fromPointed = setHandStyles(pointed, ref, styles);
      expect(fromStored, where).not.toBeNull();
      expect(fromEdited, where).not.toBeNull();
      expect(fromPointed, where).not.toBeNull();
      // Same result once stripped.
      expect(stripEditAnnotations(fromEdited!), where).toBe(stripEditAnnotations(fromStored!));
      expect(stripEditAnnotations(fromPointed!), where).toBe(stripEditAnnotations(fromStored!));
      // The annotations are all still there: it never adds or strips them.
      expect(annotationMap(fromStored!), where).toEqual([]);
      expect(annotationMap(fromEdited!), where).toEqual(annotationMap(edited));
      expect(annotationMap(fromPointed!), where).toEqual(annotationMap(pointed));
      expect(attrsAt(fromPointed!, ref), where).toEqual(attrsAt(fromStored!, ref));
    }
  });

  it('the ref Ask Tellr gives a pointed element (describePoint) addresses it on every variant (brief Interfaces)', () => {
    const pointed = annotatePointables(annotateEditableUnits(FLOW_ROW).html).html;
    const card = parse(pointed).querySelectorAll('.ad-card')[1];
    const described = describePoint(pointed, card.getAttribute('data-tellr-point')!);
    expect(described).not.toBeNull();
    const ref: ElementRef = { path: described!.path, tag: described!.tag };
    expect(ref).toEqual(refIn(FLOW_ROW, '.ad-card', 1));
    const out = mustSet(pointed, ref, { 'border-color': '#e8eeed', 'border-width': '2px', 'border-style': 'solid' });
    expect(attrsAt(out, ref)).toEqual({
      style: 'padding:12px; border-color: #e8eeed; border-width: 2px; border-style: solid',
      hand: 'border-color border-width border-style',
      made: null,
    });
    expect(elementAt(out, ref).getAttribute('data-tellr-point')).toBe(card.getAttribute('data-tellr-point'));
  });
});

// ── setHandStyles: the style text ─────────────────────────────────────────────

describe('setHandStyles: the style text, never through the CSSOM (C5, R3, R4)', () => {
  it("keeps the deck's own inline declarations: the box with padding:12px keeps it, byte for byte (brief Step 1)", () => {
    const ref = refIn(FLOW_ROW, '.ad-card', 1);
    const out = mustSet(FLOW_ROW, ref, { translate: '4px 4px', width: '210px', height: '96px', 'margin-right': '-30px' });
    const style = elementAt(out, ref).getAttribute('style');
    expect(declarations(style)[0]).toBe('padding:12px');
    expect(style).toBe('padding:12px; translate: 4px 4px; width: 210px; height: 96px; margin-right: -30px');
  });

  it('writes the canonical values validateHandStyles returns, not the input text (R3)', () => {
    const { html, ref } = oneBox('');
    const out = mustSet(html, ref, {
      'background-color': '#FF0000',
      flex: 'NONE',
      translate: '12.6px -3px',
      'border-color': 'rgba(255, 0, 0, .5)',
      position: 'Relative',
    });
    expect(attrsAt(out, ref).style).toBe(
      'translate: 13px -3px; flex: none; background-color: #ff0000; border-color: #ff000080; position: relative',
    );
  });

  it('writes the declarations in HAND_PROPERTIES order, whatever order the keys come in (R4)', () => {
    const { html, ref } = oneBox('style="color:red"');
    const out = mustSet(html, ref, { 'z-index': '3', isolation: 'isolate', translate: '1px 2px', 'max-width': 'none', width: '100px' });
    expect(attrsAt(out, ref)).toEqual({
      style: 'color:red; translate: 1px 2px; width: 100px; max-width: none; z-index: 3; isolation: isolate',
      hand: 'translate width max-width z-index isolation',
      made: null,
    });
  });

  it("replaces a deck-written declaration of a hand property: removed, re-appended, and marked (R4, R5)", () => {
    // Gold 3: the chart's holder is style="position:relative;height:300px" (both hand names).
    const [, gold3] = GOLD[3];
    const ref = refIn(gold3, 'div[style]');
    expect(elementAt(gold3, ref).getAttribute('style')).toBe('position:relative;height:300px');
    const out = mustSet(gold3, ref, { height: '400px' });
    onlyTargetChanged(gold3, out, ref);
    expect(attrsAt(out, ref)).toEqual({ style: 'position:relative; height: 400px', hand: 'height', made: null });

    // Gold 9: the card grid is style="flex: 0 0 auto;".
    const [, gold9] = GOLD[9];
    const grid = refIn(gold9, '.grid-3');
    expect(elementAt(gold9, grid).getAttribute('style')).toBe('flex: 0 0 auto;');
    expect(attrsAt(mustSet(gold9, grid, { flex: 'none' }), grid)).toEqual({ style: 'flex: none', hand: 'flex', made: null });
  });

  it('replaces a hand declaration it wrote earlier, and moves it after the kept declarations (R4)', () => {
    const ref = refIn(FLOW_ROW, '.ad-card', 1);
    const once = mustSet(FLOW_ROW, ref, { translate: '0px 48px' });
    const twice = mustSet(once, ref, { translate: '10px 20px' });
    expect(attrsAt(twice, ref)).toEqual({ style: 'padding:12px; translate: 10px 20px', hand: 'translate', made: null });

    const { html, ref: box } = oneBox(`${HAND}="translate" style="translate: 0px 4px; color:red"`);
    expect(attrsAt(mustSet(html, box, { translate: '1px 1px' }), box)).toEqual({
      style: 'color:red; translate: 1px 1px',
      hand: 'translate',
      made: null,
    });
  });

  it('removes every declaration of a key, repeated or in another case, deck-written or not (R4)', () => {
    const { html, ref } = oneBox('style="width:10px;color:red;WIDTH : 20px;Width:30px"');
    expect(attrsAt(mustSet(html, ref, { width: '40px' }), ref)).toEqual({ style: 'color:red; width: 40px', hand: 'width', made: null });
    expect(attrsAt(mustSet(html, ref, { width: null }), ref)).toEqual({ style: 'color:red', hand: null, made: null });
  });

  it('a hand longhand is written after a deck shorthand, so it wins the cascade (R4)', () => {
    const ref = refIn(GANTT, '.gantt-bar', 0);
    const out = mustSet(GANTT, ref, { 'background-color': '#ff3621', 'border-color': '#ffffff', 'border-width': '1px', 'border-style': 'solid' });
    expect(attrsAt(out, ref).style).toBe(
      'left:0%; width:38%; background:#1b3139; background-color: #ff3621; border-color: #ffffff; border-width: 1px; border-style: solid',
    );
  });

  it('a ; inside url(data:…;base64,…) or a quoted string does not split a deck declaration (R4)', () => {
    const decks = [
      'background-image:url(data:image/png;base64,iVBORw0KGgo=);padding:4px',
      'font-family:"Inter;Bold", serif;padding:4px',
      "content:'a;b';padding:4px",
      'background:url("a;b.png") no-repeat;padding:4px',
      'mask:url(\'x;y.svg\');padding:4px',
    ];
    for (const deck of decks) {
      const { html, ref } = oneBox(`style="${deck.replace(/"/g, '&quot;')}"`);
      expect(attrsAt(html, ref).style, 'the fixture parses as written').toBe(deck);
      const out = mustSet(html, ref, { translate: '1px 2px' });
      const kept = deck.slice(0, deck.lastIndexOf(';padding'));
      expect(attrsAt(out, ref).style, deck).toBe(`${kept}; padding:4px; translate: 1px 2px`);
    }
  });

  it('drops empty and whitespace-only pieces, and never writes a trailing ; (R4)', () => {
    const { html, ref } = oneBox('style=";; color:red ;  ;"');
    expect(attrsAt(mustSet(html, ref, { translate: '1px 2px' }), ref).style).toBe('color:red; translate: 1px 2px');
    const blank = oneBox('style="   "');
    expect(attrsAt(mustSet(blank.html, blank.ref, { translate: '1px 2px' }), blank.ref).style).toBe('translate: 1px 2px');
  });

  it('an element with no style gets one; removing the last declaration removes the style attribute (R4)', () => {
    const ref = refIn(FLOW_ROW, '.ad-card', 0);
    expect(elementAt(FLOW_ROW, ref).hasAttribute('style')).toBe(false);
    const set = mustSet(FLOW_ROW, ref, { translate: '0px 48px' });
    expect(attrsAt(set, ref)).toEqual({ style: 'translate: 0px 48px', hand: 'translate', made: null });
    const cleared = mustSet(set, ref, { translate: null });
    const el = elementAt(cleared, ref);
    expect(el.hasAttribute('style')).toBe(false);
    expect(el.hasAttribute(HAND)).toBe(false);
  });

  it('set then null gives back the original element: no style when it had none, the same declarations when it had some (R4, R5)', () => {
    const cases: Array<[string, string, ElementRef]> = [
      ['flow_row first box (no style)', FLOW_ROW, refIn(FLOW_ROW, '.ad-card', 0)],
      ['flow_row second box (padding:12px)', FLOW_ROW, refIn(FLOW_ROW, '.ad-card', 1)],
      ['gantt bar', GANTT, refIn(GANTT, '.gantt-bar', 2)],
      ['gold 0 title (trailing ;)', GOLD[0][1], goldTarget(GOLD[0][1])],
      ['gold 8 first styled element', GOLD[8][1], goldTarget(GOLD[8][1])],
    ];
    const all: HandStyles = { translate: '5px 6px', width: '300px', height: '100px', 'background-color': '#123456', 'z-index': '2' };
    const none: HandStyles = Object.fromEntries(Object.keys(all).map((k) => [k, null]));
    for (const [name, html, ref] of cases) {
      // A key the deck already declares is removed for good (R4), so the round trip only uses
      // properties the element does not declare (the gantt bar declares width).
      const own = declarations(elementAt(html, ref).getAttribute('style')).map(propName);
      const set: HandStyles = Object.fromEntries(Object.entries(all).filter(([k]) => !own.includes(k)));
      const unset: HandStyles = Object.fromEntries(Object.keys(set).map((k) => [k, null]));
      expect(Object.keys(set).length, name).toBeGreaterThanOrEqual(4);
      const back = mustSet(mustSet(html, ref, set), ref, unset);
      const { was, now } = onlyTargetChanged(html, back, ref);
      expect(now.hasAttribute(HAND), name).toBe(false);
      expect(now.hasAttribute('style'), name).toBe(was.hasAttribute('style'));
      expect(declarations(now.getAttribute('style')), name).toEqual(declarations(was.getAttribute('style')));
    }
    // With no trailing ; to normalise away, the round trip is exact.
    const ref = refIn(FLOW_ROW, '.ad-card', 1);
    expect(stripEditAnnotations(mustSet(mustSet(FLOW_ROW, ref, all), ref, none))).toBe(parse(FLOW_ROW).body.innerHTML);
  });

  it('{} changes no declaration and no marker (R4, R5)', () => {
    const ref = refIn(FLOW_ROW, '.ad-card', 1);
    const marked = mustSet(FLOW_ROW, ref, { translate: '0px 48px' });
    const out = mustSet(marked, ref, {});
    const { was, now } = onlyTargetChanged(marked, out, ref);
    expect(declarations(now.getAttribute('style'))).toEqual(declarations(was.getAttribute('style')));
    expect(now.getAttribute(HAND)).toBe('translate');
  });
});

// ── the marker ────────────────────────────────────────────────────────────────

describe('setHandStyles: the data-tellr-hand marker (brief Step 1, R5)', () => {
  it('marker lists exactly the hand properties: set translate and background-color, remove translate → "background-color"; remove both → no attribute (brief Step 1)', () => {
    const ref = refIn(FLOW_ROW, '.ad-card', 1);
    const both = mustSet(FLOW_ROW, ref, { translate: '0px 48px', 'background-color': '#ff3621' });
    expect(attrsAt(both, ref)).toEqual({
      style: 'padding:12px; translate: 0px 48px; background-color: #ff3621',
      hand: 'translate background-color',
      made: null,
    });
    const oneLeft = mustSet(both, ref, { translate: null });
    expect(attrsAt(oneLeft, ref)).toEqual({ style: 'padding:12px; background-color: #ff3621', hand: 'background-color', made: null });
    const none = mustSet(oneLeft, ref, { 'background-color': null });
    expect(attrsAt(none, ref)).toEqual({ style: 'padding:12px', hand: null, made: null });
    expect(elementAt(none, ref).hasAttribute(HAND)).toBe(false);

    // Both removed in one call, too.
    expect(elementAt(mustSet(both, ref, { translate: null, 'background-color': null }), ref).hasAttribute(HAND)).toBe(false);
  });

  it('lists the names in HAND_PROPERTIES order across calls, not in the order they were set (R5)', () => {
    const ref = refIn(FLOW_ROW, '.ad-card', 2);
    const first = mustSet(FLOW_ROW, ref, { 'z-index': '4' });
    const second = mustSet(first, ref, { translate: '3px 3px' });
    const third = mustSet(second, ref, { 'border-style': 'solid', width: '150px' });
    expect(attrsAt(third, ref).hand).toBe('translate width border-style z-index');
    expect(attrsAt(third, ref).style).toBe('z-index: 4; translate: 3px 3px; width: 150px; border-style: solid');
  });

  it("a deck's own inline declaration of a hand property the user never set is not added to the marker (R5)", () => {
    const ref = refIn(GANTT, '.gantt-bar', 0); // style="left:0%;width:38%;background:#1b3139"
    const out = mustSet(GANTT, ref, { translate: '10px 0px' });
    expect(attrsAt(out, ref)).toEqual({ style: 'left:0%; width:38%; background:#1b3139; translate: 10px 0px', hand: 'translate', made: null });
    const more = mustSet(out, ref, { height: '30px' });
    expect(attrsAt(more, ref).hand).toBe('translate height');
  });

  it('keeps a listed name only while it is a hand property with a declaration; drops the rest (R5)', () => {
    const { html, ref } = oneBox(`${HAND}="color  translate translate top width" style="color:red; translate: 1px 1px; width: 10px"`);
    expect(attrsAt(mustSet(html, ref, { height: '5px' }), ref)).toEqual({
      style: 'color:red; translate: 1px 1px; width: 10px; height: 5px',
      hand: 'translate width height',
      made: null,
    });
    // Nothing left to list: the attribute goes.
    const stale = oneBox(`${HAND}="translate" style="color:red"`);
    const out = mustSet(stale.html, stale.ref, { width: null });
    expect(elementAt(out, stale.ref).hasAttribute(HAND)).toBe(false);
  });

  it('never touches data-tellr-hand-made (R5)', () => {
    const made =
      `${HAND_MADE}="box" ${HAND}="width height position left top" ` +
      'style="position: absolute; left: 490px; top: 300px; width: 300px; height: 120px; box-sizing: border-box"';
    const { html, ref } = oneBox(made);
    const moved = mustSet(html, ref, { translate: '8px 8px', left: '500px' });
    expect(attrsAt(moved, ref)).toEqual({
      style: 'position: absolute; top: 300px; width: 300px; height: 120px; box-sizing: border-box; translate: 8px 8px; left: 500px',
      hand: 'translate width height position left top',
      made: 'box',
    });
    const cleared = mustSet(moved, ref, { translate: null, left: null, top: null, width: null, height: null, position: null });
    expect(attrsAt(cleared, ref)).toEqual({ style: 'box-sizing: border-box', hand: null, made: 'box' });
  });
});

// ── setHandStyles: not found and invalid ──────────────────────────────────────

describe('setHandStyles: null when the target is not found or the styles are invalid (R2, R3)', () => {
  const card = () => refIn(FLOW_ROW, '.ad-card', 1);

  it('a path out of range, a tag mismatch, or the body ref gives null', () => {
    expect(card()).toEqual({ path: '0.2.2', tag: 'div' });
    expect(setHandStyles(FLOW_ROW, { path: '0.2.99', tag: 'div' }, { translate: '1px 1px' })).toBeNull();
    expect(setHandStyles(FLOW_ROW, { path: '7', tag: 'div' }, { translate: '1px 1px' })).toBeNull();
    expect(setHandStyles(FLOW_ROW, { path: '0.2.2', tag: 'p' }, { translate: '1px 1px' })).toBeNull();
    expect(setHandStyles(FLOW_ROW, { path: '0.2.2.0.0', tag: 'div' }, { translate: '1px 1px' })).toBeNull();
    expect(setHandStyles(FLOW_ROW, { path: '', tag: 'body' }, { translate: '1px 1px' })).toBeNull();
    expect(setHandStyles(FLOW_ROW, { path: '', tag: 'div' }, { translate: '1px 1px' })).toBeNull();
  });

  it('a malformed step gives null, even where a lenient reading would reach an element', () => {
    const body = parse(FLOW_ROW).body;
    const lenient = (path: string, toIndex: (s: string) => number): Element | null => {
      let cur: Element | null = body;
      for (const step of path.split('.')) {
        const i = toIndex(step);
        cur = Number.isInteger(i) && i >= 0 ? (cur?.children.item(i) ?? null) : null;
        if (!cur) return null;
      }
      return cur;
    };
    for (const path of ['.0', '0.', '0..2', '0.-1', '0.x', '0. 2', ' 0.2', '0.2 ', '0.+2', '0.2e0', '0.0x2', '0.2.2.']) {
      const tags = new Set(['div']);
      for (const toIndex of [Number, (s: string) => parseInt(s, 10)]) {
        const reached = lenient(path, toIndex);
        if (reached) tags.add(reached.localName);
      }
      for (const tag of tags) {
        expect(setHandStyles(FLOW_ROW, { path, tag }, { translate: '1px 1px' }), `${JSON.stringify(path)} ${tag}`).toBeNull();
      }
    }
  });

  it('invalid styles give null, with a valid target (R3)', () => {
    const bad: unknown[] = [
      { position: 'fixed' },
      { translate: '2000px 0px' },
      { color: '#ffffff' },
      { translate: '1px 1px', 'background-color': 'url(x)' },
      { width: 12 },
      null,
      'translate: 1px 1px',
    ];
    for (const styles of bad) {
      expect(setHandStyles(FLOW_ROW, card(), styles as HandStyles), JSON.stringify(styles)).toBeNull();
    }
  });
});

// ── readHandStyles and styleAttrOf ────────────────────────────────────────────

describe('readHandStyles: the hand-marked declarations, as written (R6)', () => {
  it('returns what setHandStyles wrote, and none of the deck declarations', () => {
    const ref = refIn(GANTT, '.gantt-bar', 1);
    expect(readHandStyles(GANTT, ref)).toEqual({});
    const out = mustSet(GANTT, ref, { translate: '0px 12px', 'background-color': '#FF3621', 'z-index': '2' });
    expect(readHandStyles(out, ref)).toEqual({ translate: '0px 12px', 'background-color': '#ff3621', 'z-index': '2' });
  });

  it('on every annotation variant alike', () => {
    const ref = refIn(FLOW_ROW, '.ad-body');
    const out = mustSet(FLOW_ROW, ref, { width: '600px' });
    const pointed = annotatePointables(annotateEditableUnits(out).html).html;
    expect(readHandStyles(pointed, ref)).toEqual({ width: '600px' });
  });

  it('skips listed names with no declaration and names that are not hand properties; takes the last of a repeat, trimmed', () => {
    const { html, ref } = oneBox(
      `${HAND}="color width translate z-index" style="color:red; WIDTH: 10px ; width:  20px  ; z-index:3; height: 9px"`,
    );
    expect(readHandStyles(html, ref)).toEqual({ width: '20px', 'z-index': '3' });
  });

  it('reads a value whose declaration sits after a ; inside parentheses', () => {
    const { html, ref } = oneBox(`${HAND}="background-color" style="background-image:url(data:a;b); background-color: #ff0000"`);
    expect(readHandStyles(html, ref)).toEqual({ 'background-color': '#ff0000' });
  });

  it('not found gives {}', () => {
    const marked = mustSet(FLOW_ROW, refIn(FLOW_ROW, '.ad-card', 1), { translate: '1px 1px' });
    expect(readHandStyles(marked, { path: '0.2.2', tag: 'p' })).toEqual({});
    expect(readHandStyles(marked, { path: '0.2.99', tag: 'div' })).toEqual({});
    expect(readHandStyles(marked, { path: '0.x', tag: 'div' })).toEqual({});
    expect(readHandStyles(marked, { path: '', tag: 'body' })).toEqual({});
  });
});

describe('styleAttrOf: the whole style attribute exactly as stored (R7)', () => {
  it('returns the raw text, trailing ; and spacing included', () => {
    expect(styleAttrOf(GOLD[0][1], goldTarget(GOLD[0][1]))).toBe('font-size:56px;');
    expect(styleAttrOf(FLOW_ROW, refIn(FLOW_ROW, '.ad-card', 1))).toBe('padding:12px');
    const { html, ref } = oneBox('style="  Color : red ;;"');
    expect(styleAttrOf(html, ref)).toBe('  Color : red ;;');
    const marked = mustSet(FLOW_ROW, refIn(FLOW_ROW, '.ad-card', 1), { translate: '0px 48px' });
    expect(styleAttrOf(marked, refIn(FLOW_ROW, '.ad-card', 1))).toBe('padding:12px; translate: 0px 48px');
  });

  it("'' when the element has no style or is not found; the same on annotated variants", () => {
    expect(styleAttrOf(FLOW_ROW, refIn(FLOW_ROW, '.ad-card', 0))).toBe('');
    expect(styleAttrOf(FLOW_ROW, { path: '0.2.2', tag: 'p' })).toBe('');
    expect(styleAttrOf(FLOW_ROW, { path: '0.2.99', tag: 'div' })).toBe('');
    expect(styleAttrOf(FLOW_ROW, { path: '', tag: 'body' })).toBe('');
    const pointed = annotatePointables(annotateEditableUnits(GANTT).html).html;
    expect(styleAttrOf(pointed, refIn(GANTT, '.gantt-bar', 2))).toBe('left:72%;width:28%;background:#ff3621');
  });
});

describe('handAttrOf: the data-tellr-hand marker exactly as stored (Task 7, G5)', () => {
  it('returns the raw marker text, as setHandStyles wrote it or as the slide carries it', () => {
    const ref = refIn(FLOW_ROW, '.ad-card', 1);
    const marked = mustSet(FLOW_ROW, ref, { translate: '0px 48px', width: '200px' });
    expect(handAttrOf(marked, ref)).toBe('translate width');
    const { html, ref: box } = oneBox('data-tellr-hand="  width\ttranslate "');
    expect(handAttrOf(html, box)).toBe('  width\ttranslate ');
    // The marker only: data-tellr-hand-made is another attribute.
    const made = oneBox('data-tellr-hand-made="box" data-tellr-hand="width"');
    expect(handAttrOf(made.html, made.ref)).toBe('width');
  });

  it("'' when the element has no marker, an empty one, or is not found; the same on annotated variants", () => {
    expect(handAttrOf(FLOW_ROW, refIn(FLOW_ROW, '.ad-card', 1))).toBe('');
    const made = oneBox('data-tellr-hand-made="box"');
    expect(handAttrOf(made.html, made.ref)).toBe('');
    const empty = oneBox('data-tellr-hand=""');
    expect(handAttrOf(empty.html, empty.ref)).toBe('');
    expect(handAttrOf(FLOW_ROW, { path: '0.2.99', tag: 'div' })).toBe('');
    expect(handAttrOf(FLOW_ROW, { path: '0.x', tag: 'div' })).toBe('');
    expect(handAttrOf(FLOW_ROW, { path: '', tag: 'body' })).toBe('');
    const ref = refIn(FLOW_ROW, '.ad-card', 2);
    const marked = mustSet(FLOW_ROW, ref, { 'background-color': '#ff0000' });
    // The wrong tag at the right path is not found.
    expect(handAttrOf(marked, { path: ref.path, tag: 'span' })).toBe('');
    const pointed = annotatePointables(annotateEditableUnits(marked).html).html;
    expect(handAttrOf(pointed, ref)).toBe('background-color');
  });
});

// ── slideRootRef ──────────────────────────────────────────────────────────────

describe("slideRootRef: the element findSlideRoot picks (R8, C6)", () => {
  const cases: Array<[string, string, ElementRef]> = [
    ['flow_row', FLOW_ROW, { path: '0', tag: 'div' }],
    ['positioned_section (the static div.slide, not the section)', POSITIONED, { path: '0', tag: 'div' }],
    ...GOLD.map(([name, html]): [string, string, ElementRef] => [`${name} (section.slide)`, html, { path: '0', tag: 'section' }]),
    [
      'a .slide nested in a wrapper',
      '<div class="frame"><div class="inner"><div class="slide"><p>x</p></div></div></div>',
      { path: '0', tag: 'div' },
    ],
    ['a leading <style> before the root', '<style>.slide{color:red}</style><div class="slide"><p>x</p></div>', { path: '1', tag: 'div' }],
    [
      'leading elements, then a section wrapping the .slide',
      '<div class="bg"></div><script>1</script><section data-label="Ground"><div class="cover slide"><h1>T</h1></div></section>',
      { path: '2', tag: 'section' },
    ],
    [
      'the first .slide in document order wins',
      '<div class="a"><p class="slides">x</p></div><div class="b"><div class="slide">1</div></div><div class="slide">2</div>',
      { path: '1', tag: 'div' },
    ],
    ['no .slide gives the body', '<div class="frame"><div class="box">a</div></div>', { path: '', tag: 'body' }],
    ['an empty slide gives the body', '', { path: '', tag: 'body' }],
  ];

  it.each(cases)('%s', (_name, html, expected) => {
    expect(slideRootRef(html)).toEqual(expected);
    expect(refOf(findSlideRoot(parse(html)))).toEqual(expected);
  });

  it('on every annotation variant alike', () => {
    const pointed = annotatePointables(annotateEditableUnits(POSITIONED).html).html;
    expect(slideRootRef(pointed)).toEqual({ path: '0', tag: 'div' });
  });
});

// ── stackingStyles ────────────────────────────────────────────────────────────

describe('stackingStyles front and back (brief Step 1, R9)', () => {
  const footer = () => refIn(FLOW_ROW, '.footer');
  const card = (i: number, html = FLOW_ROW) => refIn(html, '.ad-card', i);
  /** flow_row with hand z-index values on the arrows (marked, so they count). */
  const withHandZ = (...values: string[]) => {
    let html = FLOW_ROW;
    for (const v of values) {
      html = html.replace('<div class="ad-chev">', `<div class="ad-chev" ${HAND}="z-index" style="z-index: ${v}">`);
    }
    return html;
  };

  it('front with no hand z-index: z-index "1"; position relative only for the static card, none for the absolute footer', () => {
    expect(stackingStyles(FLOW_ROW, [footer(), card(1)], 'front', ['absolute', 'static'])).toEqual([
      { target: footer(), styles: { 'z-index': '1' } },
      { target: card(1), styles: { 'z-index': '1', position: 'relative' } },
    ]);
  });

  it('back with no hand z-index: z-index "-1" on each target, then isolation: isolate on the slide root', () => {
    expect(stackingStyles(FLOW_ROW, [card(0), footer()], 'back', ['static', 'absolute'])).toEqual([
      { target: card(0), styles: { 'z-index': '-1', position: 'relative' } },
      { target: footer(), styles: { 'z-index': '-1' } },
      { target: { path: '0', tag: 'div' }, styles: { isolation: 'isolate' } },
    ]);
  });

  it('a hand z-index of 5 elsewhere: front gives "6"; back gives "-1"', () => {
    const html = withHandZ('5');
    expect(stackingStyles(html, [card(1, html)], 'front', ['static'])).toEqual([
      { target: card(1, html), styles: { 'z-index': '6', position: 'relative' } },
    ]);
    expect(stackingStyles(html, [card(1, html)], 'back', ['relative'])).toEqual([
      { target: card(1, html), styles: { 'z-index': '-1' } },
      { target: { path: '0', tag: 'div' }, styles: { isolation: 'isolate' } },
    ]);
  });

  it('takes the max and the min over every hand z-index on the slide, targets included', () => {
    const html = withHandZ('5', '-3');
    expect(stackingStyles(html, [card(3, html)], 'front', ['absolute'])[0].styles).toEqual({ 'z-index': '6' });
    expect(stackingStyles(html, [card(3, html)], 'back', ['absolute'])[0].styles).toEqual({ 'z-index': '-4' });
    // The target's own hand z-index counts too.
    const own = mustSet(FLOW_ROW, card(2), { 'z-index': '9' });
    expect(stackingStyles(own, [card(2)], 'front', ['relative'])[0].styles).toEqual({ 'z-index': '10' });
    const ownLow = mustSet(FLOW_ROW, card(2), { 'z-index': '-7' });
    expect(stackingStyles(ownLow, [card(2)], 'back', ['relative'])[0].styles).toEqual({ 'z-index': '-8' });
    // The 0 floor and ceiling: only negative hand values still put front at 1, only positive put back at -1.
    const allLow = withHandZ('-5', '-2');
    expect(stackingStyles(allLow, [card(1, allLow)], 'front', ['relative'])[0].styles).toEqual({ 'z-index': '1' });
    const allHigh = withHandZ('4', '2');
    expect(stackingStyles(allHigh, [card(1, allHigh)], 'back', ['relative'])[0].styles).toEqual({ 'z-index': '-1' });
  });

  it("ignores the deck's z-index: unmarked inline, marked for something else, or in a <style>; and an unparsable hand value", () => {
    const decks = [
      FLOW_ROW.replace('<div class="ad-chev">', '<div class="ad-chev" style="z-index: 50">'),
      FLOW_ROW.replace('<div class="ad-chev">', `<div class="ad-chev" ${HAND}="translate" style="translate: 1px 1px; z-index: 50">`),
      FLOW_ROW.replace('<div class="ad-chev">', `<div class="ad-chev" ${HAND}="z-index" style="z-index: auto">`),
      FLOW_ROW.replace('<div class="ad-chev">', `<div class="ad-chev" ${HAND}="z-index" style="z-index: 2.5">`),
    ];
    decks.forEach((html, i) => {
      expect(stackingStyles(html, [card(1, html)], 'front', ['absolute'])[0].styles, `case ${i}`).toEqual({ 'z-index': '1' });
      expect(stackingStyles(html, [card(1, html)], 'back', ['absolute'])[0].styles, `case ${i}`).toEqual({ 'z-index': '-1' });
    });
    const styled = '<style>.ad-card{z-index:99}</style>' + FLOW_ROW;
    const ref = card(1, styled);
    expect(stackingStyles(styled, [ref], 'back', ['static'])).toEqual([
      { target: ref, styles: { 'z-index': '-1', position: 'relative' } },
      { target: { path: '1', tag: 'div' }, styles: { isolation: 'isolate' } },
    ]);
  });

  it('several targets get the same value, in target order; position is added only where computed position is static', () => {
    const html = withHandZ('2');
    const targets = [card(3, html), card(0, html), refIn(html, '.ad-body'), refIn(html, 'img'), footer()];
    const positions = ['static', 'relative', 'fixed', 'sticky', 'absolute'] as const;
    expect(stackingStyles(html, targets, 'front', [...positions])).toEqual([
      { target: targets[0], styles: { 'z-index': '3', position: 'relative' } },
      { target: targets[1], styles: { 'z-index': '3' } },
      { target: targets[2], styles: { 'z-index': '3' } },
      { target: targets[3], styles: { 'z-index': '3' } },
      { target: targets[4], styles: { 'z-index': '3' } },
    ]);
  });

  it('clamps to [-1000, 1000]: front at a hand 1000 stays "1000", back at -1000 stays "-1000", and every value passes validateHandStyles (R9)', () => {
    const cases: Array<[string[], 'front' | 'back', string]> = [
      [['1000'], 'front', '1000'],
      [['999'], 'front', '1000'],
      [['998'], 'front', '999'],
      [['-1000'], 'back', '-1000'],
      [['-999'], 'back', '-1000'],
      [['-998'], 'back', '-999'],
      [['1000', '-1000'], 'front', '1000'],
      [['1000', '-1000'], 'back', '-1000'],
    ];
    for (const [values, to, expected] of cases) {
      const html = withHandZ(...values);
      const entries = stackingStyles(html, [card(1, html), footer()], to, ['static', 'absolute']);
      const where = `${values.join(',')} ${to}`;
      expect(entries[0].styles, where).toEqual({ 'z-index': expected, position: 'relative' });
      expect(entries[1].styles, where).toEqual({ 'z-index': expected });
      for (const { styles } of entries) expect(validateHandStyles(styles), where).toEqual(styles);
      // So the caller's setHandStyles always succeeds on a target that exists.
      expect(setHandStyles(html, entries[0].target, entries[0].styles), where).not.toBeNull();
    }
  });

  it('a target that is not found still gets its entry, in its place (R9)', () => {
    const missing: ElementRef = { path: '0.2.99', tag: 'div' };
    const wrongTag: ElementRef = { path: '0.2.2', tag: 'p' };
    expect(stackingStyles(FLOW_ROW, [missing, card(1), wrongTag], 'front', ['static', 'static', 'absolute'])).toEqual([
      { target: missing, styles: { 'z-index': '1', position: 'relative' } },
      { target: card(1), styles: { 'z-index': '1', position: 'relative' } },
      { target: wrongTag, styles: { 'z-index': '1' } },
    ]);
    expect(stackingStyles(FLOW_ROW, [missing], 'back', ['relative'])).toEqual([
      { target: missing, styles: { 'z-index': '-1' } },
      { target: { path: '0', tag: 'div' }, styles: { isolation: 'isolate' } },
    ]);
  });

  it('back on a slide with no .slide root adds no root entry', () => {
    const html = '<div class="frame"><div class="box">a</div><div class="box">b</div></div>';
    const a = refIn(html, '.box', 0);
    const b = refIn(html, '.box', 1);
    expect(stackingStyles(html, [a, b], 'back', ['static', 'static'])).toEqual([
      { target: a, styles: { 'z-index': '-1', position: 'relative' } },
      { target: b, styles: { 'z-index': '-1', position: 'relative' } },
    ]);
  });

  it('every entry is valid hand styles, and applying them marks z-index (and position) as the user\'s', () => {
    const html = withHandZ('5', '-3');
    const targets = [card(1, html), footer()];
    for (const to of ['front', 'back'] as const) {
      let out = html;
      for (const { target, styles } of stackingStyles(html, targets, to, ['static', 'absolute'])) {
        expect(validateHandStyles(styles)).toEqual(styles);
        out = mustSet(out, target, styles);
      }
      expect(readHandStyles(out, targets[0])).toEqual({ 'z-index': to === 'front' ? '6' : '-4', position: 'relative' });
      expect(readHandStyles(out, targets[1])).toEqual({ 'z-index': to === 'front' ? '6' : '-4' });
      expect(readHandStyles(out, { path: '0', tag: 'div' })).toEqual(to === 'back' ? { isolation: 'isolate' } : {});
    }
  });
});

// ══════════════════════════════════════════════════════════════════════════════
// Task 4: hand-made elements, duplicate and delete as stored-HTML operations
// ══════════════════════════════════════════════════════════════════════════════
//
// Sources, with later ones overriding earlier ones: the task-4 brief (Interfaces, Step 1), the
// Global Constraints (markers, numbers, value rules), PLAN-CORRECTIONS C8-C14 and its
// Addendum (Task 3), then supervisor rulings S1-S9. Each test name ends with the source it pins.
//
// The assertions compare whole slides. expectSameSlide parses both sides in body context and
// compares every node, text and attribute (attribute order aside, which no ruling pins), so a
// result that is right on the target but changes anything else fails. The expected slide is
// built from the input with plain DOM steps (append this literal element, replace that element
// with this literal), never with the function under test. Styles are compared as attribute
// text, never through the CSSOM (C5).

const FLOW_CSS = handFile('flow_row.css');
const GANTT_CSS = handFile('gantt.css');
const POSITIONED_CSS = handFile('positioned_section.css');
const TWO_CHARTS_CSS = handFile('two_charts.css');
const UNGUARDED_CSS = handFile('unguarded_chart.css');
const TWO_CHARTS_JS = handFile('two_charts.js');
const UNGUARDED_JS = handFile('unguarded_chart.js');
const GOLD3 = GOLD[3][1];
const GOLD6 = GOLD[6][1];
const GOLD3_JS = readFileSync(resolve(GOLD_DIR, '3.js'), 'utf8');
const GOLD6_JS = readFileSync(resolve(GOLD_DIR, '6.js'), 'utf8');

/** The chart scripts that belong to a slide in ALL_SLIDES, by its name there. */
const SLIDE_SCRIPTS: Record<string, string> = {
  'two_charts.html': TWO_CHARTS_JS,
  'unguarded_chart.html': UNGUARDED_JS,
  'gold 3.html': GOLD3_JS,
  'gold 6.html': GOLD6_JS,
};

const SVG_NS = 'http://www.w3.org/2000/svg';
const FALLBACK_LINE = '#e5e7eb';
/** The marker of a new text box, a new card-class box and every copy with no other hand marks. */
const PLACED = 'width height position left top';
/** The marker of a new box with no card class. */
const FALLBACK_MARKED = 'width height background-color border-color border-width border-style position left top';
const SPACER_MARKED = 'width height flex';

// ── helpers (Task 4) ──────────────────────────────────────────────────────────

/** Every node of the slide, attributes and all (sorted), in document order. */
function fullTree(html: string): string[] {
  return treeLines(parse(html).body, null);
}

/** `actual` and `expected` are the same slide: same nodes, text, comments and attributes. */
function expectSameSlide(actual: string, expected: string, where?: string): void {
  expect(fullTree(actual), where).toEqual(fullTree(expected));
}

function attrMap(el: Element): Record<string, string> {
  return Object.fromEntries(Array.from(el.attributes).map((a) => [a.name, a.value]));
}

/** An element as markup, attributes in the given order, values escaped. */
function markup(tag: string, attrs: Array<[string, string]>, inner = ''): string {
  const text = attrs.map(([k, v]) => ` ${k}="${v.replace(/&/g, '&amp;').replace(/"/g, '&quot;')}"`).join('');
  return `<${tag}${text}>${inner}</${tag}>`;
}

/** `html` with `added` parsed in place and appended after every child of the element at `parent`. */
function appendInto(html: string, parent: ElementRef, added: string): string {
  const body = parse(html).body;
  const el = resolveIn(body, parent);
  if (!el) throw new Error(`no parent at ${JSON.stringify(parent)}`);
  el.insertAdjacentHTML('beforeend', added);
  return body.innerHTML;
}

/** `html` with the element at `ref` replaced by `replacement` ('' removes it). */
function replaceAt(html: string, ref: ElementRef, replacement: string): string {
  const body = parse(html).body;
  const el = resolveIn(body, ref);
  if (!el) throw new Error(`no element at ${JSON.stringify(ref)}`);
  el.insertAdjacentHTML('afterend', replacement);
  el.remove();
  return body.innerHTML;
}

function measured(over: Partial<Measured> = {}): Measured {
  return {
    pointId: '0',
    rect: { x: 0, y: 0, width: 100, height: 50 },
    offset: { left: 0, top: 0 },
    size: { width: 100, height: 50 },
    margin: { top: 0, right: 0, bottom: 0, left: 0 },
    border: { width: 0, style: 'none' },
    position: 'static',
    inFlow: true,
    translate: [0, 0],
    ...over,
  };
}

function rootAt(x: number, y: number, positioned: boolean): RootMeasured {
  return { rect: { x, y, width: 1280 - 2 * x, height: 720 - 2 * y }, positioned };
}

type Duplicated = { html: string; copies: ElementRef[] };

function mustDuplicate(html: string, items: Array<{ target: ElementRef; measured: Measured }>): Duplicated {
  const result = duplicateElements(html, items);
  expect(result, 'duplicateElements returned null').not.toBeNull();
  expect(result, 'duplicateElements refused').not.toHaveProperty('refused');
  return result as Duplicated;
}

function mustDelete(html: string, items: Array<{ target: ElementRef; measured: Measured }>, scripts: string): string {
  const result = deleteElements(html, items, scripts);
  expect(result, 'deleteElements returned null').not.toBeNull();
  expect(result, 'deleteElements refused').not.toHaveProperty('refused');
  return (result as { html: string }).html;
}

function handleCounts(html: string): number[] {
  return ['{{image:abc123}}', '{{slide:number}}', '{{slide:count}}', '{{ds-asset:'].map((h) => html.split(h).length);
}

/** S3's number rule, for the model below: Math.round, then clamp; -0 is written 0. */
function pxIn(n: number, lo: number, hi: number): string {
  return `${Math.min(hi, Math.max(lo, Math.round(n))) + 0}px`;
}

/** S6's copy, built independently: the stored element cloned, ids and annotations gone, re-placed. */
function modelCopy(el: Element, m: Measured): Element {
  const copy = el.cloneNode(true) as Element;
  for (const node of [copy, ...Array.from(copy.querySelectorAll('*'))]) {
    for (const name of node.getAttributeNames()) {
      if (name === 'id' || name.startsWith('data-tellr-edit') || name.startsWith('data-tellr-point') || name === 'contenteditable') {
        node.removeAttribute(name);
      }
    }
  }
  const made = el.getAttribute(HAND_MADE);
  copy.setAttribute(HAND_MADE, made === 'text' || made === 'box' ? made : 'copy');
  const dropped = /^(?:translate|margin|margin-.*|flex|width|height|left|top|position|box-sizing)$/;
  const kept = declarations(el.getAttribute('style')).filter((d) => !dropped.test(propName(d)));
  const placed = ['width', 'height', 'position', 'left', 'top'];
  copy.setAttribute(
    'style',
    [
      ...kept,
      'box-sizing: border-box',
      'margin: 0px',
      `width: ${pxIn(m.size.width, 1, 1280)}`,
      `height: ${pxIn(m.size.height, 1, 720)}`,
      'position: absolute',
      `left: ${pxIn(m.offset.left + m.translate[0] + 16, -1280, 1280)}`,
      `top: ${pxIn(m.offset.top + m.translate[1] + 16, -1280, 1280)}`,
    ].join('; '),
  );
  const listed = (el.getAttribute(HAND) ?? '').split(/[\t\n\f\r ]+/);
  const declared = new Set(kept.map(propName));
  copy.setAttribute(
    HAND,
    EXPECTED_PROPERTIES.filter((p) => placed.includes(p) || (listed.includes(p) && declared.has(p))).join(' '),
  );
  return copy;
}

/**
 * S7a: what a spacer keeps of the deleted element's attributes. The class, plus colspan and rowspan on
 * a td or th and value on an li, because without them the cells after it shift or the items after
 * it are renumbered.
 */
function spacerKeeps(el: Element, name: string): boolean {
  if (name === 'class') return true;
  const tag = el.localName;
  if (tag === 'td' || tag === 'th') return name === 'colspan' || name === 'rowspan';
  return tag === 'li' && name === 'value';
}

/** S7's spacer, built independently: the element's own tag and the attributes S7a keeps, nothing else of it. */
function modelSpacer(el: Element, m: Measured): Element {
  const spacer = el.cloneNode(false) as Element;
  for (const name of spacer.getAttributeNames()) if (!spacerKeeps(el, name)) spacer.removeAttribute(name);
  spacer.setAttribute(HAND_MADE, 'spacer');
  spacer.setAttribute('aria-hidden', 'true');
  const g = m.margin;
  const r = (n: number) => `${Math.round(n) + 0}px`;
  spacer.setAttribute(
    'style',
    `visibility: hidden; box-sizing: border-box; margin: ${r(g.top)} ${r(g.right)} ${r(g.bottom)} ${r(g.left)}; ` +
      `width: ${r(m.size.width)}; height: ${r(m.size.height)}; flex: none`,
  );
  spacer.setAttribute(HAND, SPACER_MARKED);
  return spacer;
}

/**
 * Every cell of every row group, as "<group>:<text>@<row>:<first column>". Positions follow the HTML
 * table model: a cell takes the first column its row has free, colspan widens it, and rowspan reserves
 * its columns in the rows below. An empty cell (a spacer) is written "(spacer)".
 */
function cellColumns(html: string): string[] {
  const out: string[] = [];
  for (const group of Array.from(parse(html).querySelectorAll('thead, tbody, tfoot'))) {
    const taken: boolean[][] = [];
    Array.from(group.children).forEach((row, r) => {
      let col = 0;
      for (const cell of Array.from(row.children) as HTMLTableCellElement[]) {
        while (taken[r]?.[col]) col += 1;
        for (let dr = 0; dr < Math.max(1, cell.rowSpan); dr += 1) {
          for (let dc = 0; dc < cell.colSpan; dc += 1) (taken[r + dr] ??= [])[col + dc] = true;
        }
        out.push(`${group.localName}:${cell.textContent || '(spacer)'}@${r}:${col}`);
        col += cell.colSpan;
      }
    });
  }
  return out;
}

/**
 * The first ol's items as "<text>=<number>", numbered as HTML numbers them: counting from `start`
 * (default 1), where a value attribute sets that item's number and the count goes on from it.
 */
function itemNumbers(html: string): string[] {
  const ol = parse(html).querySelector('ol')!;
  const start = ol.getAttribute('start');
  let n = (start !== null && /^\s*-?\d/.test(start) ? parseInt(start, 10) : 1) - 1;
  return Array.from(ol.children).map((li) => {
    const value = li.getAttribute('value');
    n = value !== null && /^\s*-?\d/.test(value) ? parseInt(value, 10) : n + 1;
    return `${li.textContent || '(spacer)'}=${n}`;
  });
}

function hasCanvas(el: Element): boolean {
  return el.localName === 'canvas' || el.querySelector('canvas') !== null;
}

/** Every element a hand tool could name: all but <body>'s own children (C9, S5). */
function targetsOf(html: string): Element[] {
  const body = parse(html).body;
  return Array.from(body.querySelectorAll('*')).filter((el) => el.parentElement !== body);
}

// ── deckLook ──────────────────────────────────────────────────────────────────

describe('deckLook: the deck classes and line colour a new element takes (brief Interfaces, S1, S2, C8)', () => {
  it('flow_row: card class ad-card, text class ad-body, line #e8eeed (S2, C8)', () => {
    expect(deckLook(FLOW_CSS, FLOW_ROW)).toEqual({ cardClass: 'ad-card', textClass: 'ad-body', line: '#e8eeed' });
  });

  it('gantt: no card class, no text class, and the fallback line #e5e7eb, since #d5dedc is too dark (S2, C8)', () => {
    expect(deckLook(GANTT_CSS, GANTT)).toEqual({ cardClass: null, textClass: null, line: FALLBACK_LINE });
  });

  it.each<[string, string, string, ReturnType<typeof deckLook>]>([
    ['positioned_section', POSITIONED_CSS, POSITIONED, { cardClass: null, textClass: null, line: '#f4f7f6' }],
    ['two_charts', TWO_CHARTS_CSS, TWO_CHARTS, { cardClass: null, textClass: null, line: FALLBACK_LINE }],
    ['unguarded_chart', UNGUARDED_CSS, UNGUARDED, { cardClass: null, textClass: null, line: FALLBACK_LINE }],
    ['no css and no slide', '', '', { cardClass: null, textClass: null, line: FALLBACK_LINE }],
  ])('%s gives its exact look (S2)', (_name, css, html, expected) => {
    expect(deckLook(css, html)).toEqual(expected);
  });

  it('reads class names from selector preludes only: comments, @-statements and declaration blocks never count, @media rules do (S2)', () => {
    const css = [
      '@charset "utf-8";',
      '@import url(theme.card.css);',
      '@import url(a.body);',
      '/* .old-card and .old-text are gone */',
      '.hero{background:url(img/hero.card) no-repeat;font:12px/1.5 x.body}',
      '.hero::after{content:".x-card"}',
      '@media (min-width: 600px){.wide{padding:1.5px}.wide-card{border:1px solid #333333;color:#000000}}',
      '.lead-text{font-size:20px}',
    ].join('\n');
    expect(deckLook(css, '')).toEqual({ cardClass: 'wide-card', textClass: 'lead-text', line: FALLBACK_LINE });
  });

  it('the first matching class wins, in source order and left to right; the name must match exactly, case-sensitively (S2)', () => {
    const css =
      '.Ad-Card,.ad-card-title,.meridian-ds-card,.x_card,.cards{color:#000000}\n' +
      '.grid .b-card > .a-card{color:#000000}\n' +
      '.card{color:#000000}\n' +
      '.ad-text-lg, .ad-BODY, .Body, .bodytext{color:#000000}\n' +
      '.q-text, .p-body{color:#000000}\n' +
      '.text{color:#000000}';
    expect(deckLook(css, '')).toEqual({ cardClass: 'b-card', textClass: 'q-text', line: FALLBACK_LINE });
    // A bare name and a one-word prefix both match.
    expect(deckLook('.card{a:b}.body{a:b}', '')).toEqual({ cardClass: 'card', textClass: 'body', line: FALLBACK_LINE });
    expect(deckLook('.k2-card{a:b}.dk-text{a:b}', '')).toEqual({ cardClass: 'k2-card', textClass: 'dk-text', line: FALLBACK_LINE });
  });

  it('classes come from the CSS only: a class used in the slide but not in the CSS does not count (brief Interfaces)', () => {
    expect(deckLook(GANTT_CSS, FLOW_ROW)).toMatchObject({ cardClass: null, textClass: null });
  });

  it('line: the first deckSwatches colour with WCAG luminance strictly inside (0.8, 1), in swatch order (S1, S2)', () => {
    // #e7e7e7 is 0.7991 (out), #e8e8e8 is 0.807 (in), #fefefe is lighter still but comes later.
    const css = '.a{color:#e7e7e7}.b{color:#e7e7e7}.c{color:#e7e7e7}.d{color:#e8e8e8}.e{color:#e8e8e8}.f{color:#fefefe}';
    expect(deckLook(css, '').line).toBe('#e8e8e8');
    // White (1) never qualifies, however often it is used.
    expect(deckLook('.a{color:#ffffff}.b{color:#ffffff}.c{color:#f0f0f0}', '').line).toBe('#f0f0f0');
    expect(deckLook('.a{color:#ffffff}.b{color:#1b3139}', '').line).toBe(FALLBACK_LINE);
    // The slide's own colours count too (deckSwatches reads both).
    expect(deckLook('.a{color:#1b3139}', '<div class="slide"><p style="border:1px solid #e8eeed">x</p></div>').line).toBe('#e8eeed');
    // rgb() colours are read as deckSwatches writes them; alpha is ignored for the luminance.
    expect(deckLook('.a{border-color:rgb(232, 238, 237)}', '').line).toBe('#e8eeed');
    expect(deckLook('.a{border-color:rgba(232, 238, 237, 0.5)}', '').line).toBe('#e8eeed80');
  });

  it('line: only the swatches deckSwatches gives at its default size count (S2)', () => {
    // Ten darker colours used twice each fill the swatch list; the light one used once is not in it.
    const dark = ['#100000', '#200000', '#300000', '#400000', '#500000', '#600000', '#700000', '#800000', '#900000', '#a00000'];
    const css = dark.map((c, i) => `.d${i}{color:${c}}.e${i}{color:${c}}`).join('') + '.light{border-color:#e8eeed}';
    expect(deckLook(css, '').line).toBe(FALLBACK_LINE);
    // With fewer darker colours, the same light one is in the list and wins.
    const fewer = dark.slice(0, 5).map((c, i) => `.d${i}{color:${c}}.e${i}{color:${c}}`).join('') + '.light{border-color:#e8eeed}';
    expect(deckLook(fewer, '').line).toBe('#e8eeed');
  });
});

// ── addHandElement ────────────────────────────────────────────────────────────

describe('addHandElement: a new text box or box, from a trusted template (brief Step 1, S3, S4, C9, C10, C13)', () => {
  const FLOW_LOOK: DeckLook = { textClass: 'ad-body', cardClass: 'ad-card', line: '#e8eeed' };
  const AT_ORIGIN: RootMeasured = { rect: { x: 0, y: 0, width: 1280, height: 720 }, positioned: true };
  const textStyle = (left: number, top: number) =>
    `box-sizing: border-box; margin: 0px; width: 400px; height: 64px; position: absolute; left: ${left}px; top: ${top}px`;
  const cardBoxStyle = (left: number, top: number) =>
    `box-sizing: border-box; margin: 0px; width: 320px; height: 200px; position: absolute; left: ${left}px; top: ${top}px`;
  const fallbackBoxStyle = (left: number, top: number, line: string) =>
    'box-sizing: border-box; margin: 0px; width: 320px; height: 200px; background-color: #ffffff; ' +
    `border-color: ${line}; border-width: 1px; border-style: solid; position: absolute; left: ${left}px; top: ${top}px`;

  /** The input with the root made position: relative as setHandStyles writes it (when asked), then `added` appended to it. */
  function expectedAdd(html: string, positionRoot: boolean, added: string): string {
    const rootRef = slideRootRef(html);
    const base = positionRoot && rootRef.tag !== 'body' ? mustSet(html, rootRef, { position: 'relative' }) : html;
    return appendInto(base, rootRef, added);
  }

  it('adds a text box at the centre (brief Step 1)', () => {
    const look = deckLook(FLOW_CSS, FLOW_ROW);
    expect(look.textClass, 'flow_row.css defines a body class').toBe('ad-body');
    const { html, added } = addHandElement(FLOW_ROW, 'text', look, AT_ORIGIN);
    expect(added).toEqual({ path: '0.6', tag: 'div' });
    const el = elementAt(html, added);
    expect(attrMap(el)).toEqual({
      class: 'ad-body',
      [HAND_MADE]: 'text',
      style: 'box-sizing: border-box; margin: 0px; width: 400px; height: 64px; position: absolute; left: 440px; top: 328px',
      [HAND]: PLACED,
    });
    expect(Array.from(el.childNodes).map((n) => [n.nodeType, n.nodeValue])).toEqual([[Node.TEXT_NODE, 'Text']]);
    expect(el.parentElement).toBe(findSlideRoot(el.ownerDocument));
    expect(el.parentElement!.lastChild, 'the last child of the root').toBe(el);
    expect(readHandStyles(html, added)).toEqual({ width: '400px', height: '64px', position: 'absolute', left: '440px', top: '328px' });
    expectSameSlide(
      html,
      expectedAdd(FLOW_ROW, false, markup('div', [['class', 'ad-body'], [HAND_MADE, 'text'], ['style', textStyle(440, 328)], [HAND, PLACED]], 'Text')),
    );
    expect(handleCounts(html)).toEqual(handleCounts(FLOW_ROW));
  });

  it('adds at the centre of a padded positioned section: on the static root, which gains a hand-marked position: relative; left/top from the root rect (brief Step 1, C9, C13)', () => {
    const look: DeckLook = { textClass: null, cardClass: null, line: '#f4f7f6' };
    const root: RootMeasured = { rect: { x: 40, y: 24, width: 1200, height: 672 }, positioned: false };

    const text = addHandElement(POSITIONED, 'text', look, root);
    expect(text.added).toEqual({ path: '0.1', tag: 'div' });
    const doc = parse(text.html);
    const rootEl = resolveIn(doc.body, { path: '0', tag: 'div' })!;
    expect(attrMap(rootEl)).toEqual({ class: 'slide', style: 'position: relative', [HAND]: 'position' });
    const el = resolveIn(doc.body, text.added)!;
    expect(el.parentElement, 'appended to the root, not to the positioned section').toBe(rootEl);
    expect(attrMap(el)).toEqual({ [HAND_MADE]: 'text', style: textStyle(400, 304), [HAND]: PLACED });
    expect(el.textContent).toBe('Text');
    expectSameSlide(
      text.html,
      expectedAdd(POSITIONED, true, markup('div', [[HAND_MADE, 'text'], ['style', textStyle(400, 304)], [HAND, PLACED]], 'Text')),
    );

    const box = addHandElement(POSITIONED, 'box', look, root);
    expect(box.added).toEqual({ path: '0.1', tag: 'div' });
    expect(attrMap(elementAt(box.html, box.added))).toEqual({
      [HAND_MADE]: 'box',
      style: fallbackBoxStyle(440, 236, '#f4f7f6'),
      [HAND]: FALLBACK_MARKED,
    });
    expectSameSlide(
      box.html,
      expectedAdd(POSITIONED, true, markup('div', [[HAND_MADE, 'box'], ['style', fallbackBoxStyle(440, 236, '#f4f7f6')], [HAND, FALLBACK_MARKED]])),
    );
  });

  it('a box with no card class gets the fallback look (brief Step 1, S4)', () => {
    const look: DeckLook = { textClass: null, cardClass: null, line: FALLBACK_LINE };
    const { html, added } = addHandElement(GANTT, 'box', look, AT_ORIGIN);
    expect(added).toEqual({ path: '0.4', tag: 'div' });
    const el = elementAt(html, added);
    expect(attrMap(el)).toEqual({
      [HAND_MADE]: 'box',
      style:
        'box-sizing: border-box; margin: 0px; width: 320px; height: 200px; background-color: #ffffff; ' +
        'border-color: #e5e7eb; border-width: 1px; border-style: solid; position: absolute; left: 480px; top: 260px',
      [HAND]: FALLBACK_MARKED,
    });
    expect(el.childNodes).toHaveLength(0);
    expect(readHandStyles(html, added)).toEqual({
      width: '320px',
      height: '200px',
      'background-color': '#ffffff',
      'border-color': '#e5e7eb',
      'border-width': '1px',
      'border-style': 'solid',
      position: 'absolute',
      left: '480px',
      top: '260px',
    });
    expectSameSlide(html, expectedAdd(GANTT, false, markup('div', [[HAND_MADE, 'box'], ['style', fallbackBoxStyle(480, 260, FALLBACK_LINE)], [HAND, FALLBACK_MARKED]])));

    // The border colour is the look's line, whatever it is.
    const lined = addHandElement(GANTT, 'box', { textClass: 'x-body', cardClass: null, line: '#e8eeed' }, AT_ORIGIN);
    expect(attrMap(elementAt(lined.html, lined.added))).toEqual({
      [HAND_MADE]: 'box',
      style: fallbackBoxStyle(480, 260, '#e8eeed'),
      [HAND]: FALLBACK_MARKED,
    });
  });

  it('a box with a card class takes that class and no fill or border of its own (S4)', () => {
    const { html, added } = addHandElement(FLOW_ROW, 'box', FLOW_LOOK, AT_ORIGIN);
    expect(added).toEqual({ path: '0.6', tag: 'div' });
    const el = elementAt(html, added);
    expect(attrMap(el)).toEqual({ class: 'ad-card', [HAND_MADE]: 'box', style: cardBoxStyle(480, 260), [HAND]: PLACED });
    expect(el.childNodes).toHaveLength(0);
    expectSameSlide(html, expectedAdd(FLOW_ROW, false, markup('div', [['class', 'ad-card'], [HAND_MADE, 'box'], ['style', cardBoxStyle(480, 260)], [HAND, PLACED]])));
  });

  it('a text box takes the text class only: never the card class or the line; with no text class it has no class attribute (S4)', () => {
    const { html, added } = addHandElement(FLOW_ROW, 'text', { textClass: null, cardClass: 'ad-card', line: '#e8eeed' }, AT_ORIGIN);
    expect(attrMap(elementAt(html, added))).toEqual({ [HAND_MADE]: 'text', style: textStyle(440, 328), [HAND]: PLACED });
    expectSameSlide(html, expectedAdd(FLOW_ROW, false, markup('div', [[HAND_MADE, 'text'], ['style', textStyle(440, 328)], [HAND, PLACED]], 'Text')));
  });

  it("positioned: true leaves the root untouched; false gives it position: relative exactly as setHandStyles writes it, keeping its declarations and marker (S4)", () => {
    const slide =
      '<div class="slide" data-x="keep" style="padding:8px;position:static; isolation: isolate" data-tellr-hand="isolation">' +
      '<p class="k-body">Hello</p></div>';
    const look: DeckLook = { textClass: 'k-body', cardClass: null, line: '#e8eeed' };
    const rootRef: ElementRef = { path: '0', tag: 'div' };

    const kept = addHandElement(slide, 'text', look, { rect: { x: 0, y: 0, width: 1280, height: 720 }, positioned: true });
    expect(attrMap(elementAt(kept.html, rootRef))).toEqual(attrMap(elementAt(slide, rootRef)));
    expectSameSlide(kept.html, appendInto(slide, rootRef, markup('div', [['class', 'k-body'], [HAND_MADE, 'text'], ['style', textStyle(440, 328)], [HAND, PLACED]], 'Text')));

    const moved = addHandElement(slide, 'text', look, { rect: { x: 0, y: 0, width: 1280, height: 720 }, positioned: false });
    expect(attrMap(elementAt(moved.html, rootRef))).toEqual({
      class: 'slide',
      'data-x': 'keep',
      style: 'padding:8px; isolation: isolate; position: relative',
      [HAND]: 'position isolation',
    });
    expect(attrMap(elementAt(moved.html, rootRef))).toEqual(attrMap(elementAt(mustSet(slide, rootRef, { position: 'relative' }), rootRef)));
    expectSameSlide(moved.html, expectedAdd(slide, true, markup('div', [['class', 'k-body'], [HAND_MADE, 'text'], ['style', textStyle(440, 328)], [HAND, PLACED]], 'Text')));
  });

  it("the root is slideRootRef's element: with a .slide inside a wrapper, the wrapper takes the new element and the position (S4, C6)", () => {
    const slide =
      '<section data-label="Ground"><div class="slide"><h1>Title</h1><p>Body</p></div></section>';
    expect(slideRootRef(slide)).toEqual({ path: '0', tag: 'section' });
    const { html, added } = addHandElement(slide, 'text', { textClass: null, cardClass: null, line: FALLBACK_LINE }, rootAt(0, 0, false));
    expect(added).toEqual({ path: '0.1', tag: 'div' });
    expect(attrMap(elementAt(html, { path: '0', tag: 'section' }))).toEqual({ 'data-label': 'Ground', style: 'position: relative', [HAND]: 'position' });
    expectSameSlide(
      html,
      '<section data-label="Ground" style="position: relative" data-tellr-hand="position"><div class="slide"><h1>Title</h1><p>Body</p></div>' +
        markup('div', [[HAND_MADE, 'text'], ['style', textStyle(440, 328)], [HAND, PLACED]], 'Text') +
        '</section>',
    );
  });

  it('a slide with no .slide: the new element is the last child of <body>, and nothing else changes even when positioned is false (S4)', () => {
    const slide = '<div class="frame" style="padding:4px"><p class="t-body">a</p></div>\n';
    const look: DeckLook = { textClass: 't-body', cardClass: 't-card', line: '#e8eeed' };
    const text = addHandElement(slide, 'text', look, rootAt(10, 20, false));
    expect(text.added).toEqual({ path: '1', tag: 'div' });
    expectSameSlide(text.html, slide + markup('div', [['class', 't-body'], [HAND_MADE, 'text'], ['style', textStyle(430, 308)], [HAND, PLACED]], 'Text'));
    const body = parse(text.html).body;
    expect(body.lastChild, 'the last child of <body>').toBe(resolveIn(body, text.added));

    const box = addHandElement(slide, 'box', look, rootAt(10, 20, false));
    expect(box.added).toEqual({ path: '1', tag: 'div' });
    expectSameSlide(box.html, slide + markup('div', [['class', 't-card'], [HAND_MADE, 'box'], ['style', cardBoxStyle(470, 240)], [HAND, PLACED]]));
  });

  it('left and top are rounded with Math.round, -0 is 0px, and both are clamped to [-1280, 1280], so they pass validateHandStyles (S3)', () => {
    const look: DeckLook = { textClass: null, cardClass: 'ad-card', line: '#e8eeed' };
    const cases: Array<['text' | 'box', number, number, string, string]> = [
      // 640 - 200 - 13.5 = 426.5 → 427 (half up); 360 - 32 - 3.5 = 324.5 → 325.
      ['text', 13.5, 3.5, '427px', '325px'],
      // 640 - 200 - 442.5 = -2.5 → -2 (Math.round, not half away from zero).
      ['text', 442.5, 330.5, '-2px', '-2px'],
      ['text', 440.4, 328.4, '0px', '0px'],
      ['text', -5000, 5000, '1280px', '-1280px'],
      ['box', 5000, -5000, '-1280px', '1280px'],
      ['box', 0.5, 0.5, '480px', '260px'],
    ];
    for (const [kind, x, y, left, top] of cases) {
      const where = `${kind} at (${x}, ${y})`;
      const { html, added } = addHandElement(FLOW_ROW, kind, look, { rect: { x, y, width: 100, height: 100 }, positioned: true });
      const hand = readHandStyles(html, added);
      expect({ left: hand.left, top: hand.top }, where).toEqual({ left, top });
      expect(validateHandStyles(hand), where).toEqual(hand);
      const size = kind === 'text' ? 'width: 400px; height: 64px' : 'width: 320px; height: 200px';
      expect(elementAt(html, added).getAttribute('style'), where).toBe(
        `box-sizing: border-box; margin: 0px; ${size}; position: absolute; left: ${left}; top: ${top}`,
      );
    }
  });

  it('on the edit- and point-annotated slide: the annotations stay where they were and the new element carries none (S4)', () => {
    const pointed = annotatePointables(annotateEditableUnits(FLOW_ROW).html).html;
    const { html, added } = addHandElement(pointed, 'text', FLOW_LOOK, AT_ORIGIN);
    expect(added).toEqual({ path: '0.6', tag: 'div' });
    expectSameSlide(html, appendInto(pointed, { path: '0', tag: 'div' }, markup('div', [['class', 'ad-body'], [HAND_MADE, 'text'], ['style', textStyle(440, 328)], [HAND, PLACED]], 'Text')));
    expect(annotationMap(html)).toEqual(annotationMap(pointed));
    expect(stripEditAnnotations(html)).toBe(stripEditAnnotations(addHandElement(FLOW_ROW, 'text', FLOW_LOOK, AT_ORIGIN).html));
  });

  it.each(ALL_SLIDES)('%s: text and box, positioned or not, only the new element (and the root position) change (S4)', (_name, html) => {
    const look: DeckLook = { textClass: 'k-body', cardClass: null, line: '#e8eeed' };
    const rootRef = slideRootRef(html);
    const rootEl = resolveIn(parse(html).body, rootRef)!;
    const expectedRef: ElementRef = {
      path: rootRef.path === '' ? String(rootEl.children.length) : `${rootRef.path}.${rootEl.children.length}`,
      tag: 'div',
    };
    for (const positioned of [true, false]) {
      const root = rootAt(24, 16, positioned);
      const text = addHandElement(html, 'text', look, root);
      expect(text.added).toEqual(expectedRef);
      expectSameSlide(
        text.html,
        expectedAdd(html, !positioned, markup('div', [['class', 'k-body'], [HAND_MADE, 'text'], ['style', textStyle(416, 312)], [HAND, PLACED]], 'Text')),
        `text, positioned ${positioned}`,
      );
      const box = addHandElement(html, 'box', look, root);
      expect(box.added).toEqual(expectedRef);
      expectSameSlide(
        box.html,
        expectedAdd(html, !positioned, markup('div', [[HAND_MADE, 'box'], ['style', fallbackBoxStyle(456, 244, '#e8eeed')], [HAND, FALLBACK_MARKED]])),
        `box, positioned ${positioned}`,
      );
      expect(handleCounts(text.html)).toEqual(handleCounts(html));
    }
  });
});

// ── duplicateElements ─────────────────────────────────────────────────────────

describe('duplicateElements: copies from the stored HTML (brief Step 1, S3, S5, S6, C12)', () => {
  /** flow_row with ids on the third card and on its title. */
  const FLOW_IDS = FLOW_ROW.replace('<div class="ad-card">\n      <img', '<div class="ad-card" id="c3">\n      <img').replace(
    '<div class="ad-card-title">Train</div>',
    '<div class="ad-card-title" id="t3">Train</div>',
  );
  const ROW: ElementRef = { path: '0.2', tag: 'div' };
  const ROOT: ElementRef = { path: '0', tag: 'div' };
  const card = (i: number, html = FLOW_ROW) => refIn(html, '.ad-card', i);

  it('the test slide has its two ids, on the third card and its title (fixture check, brief Step 1)', () => {
    expect(FLOW_IDS.match(/ id="/g)).toHaveLength(2);
    expect(card(2, FLOW_IDS)).toEqual({ path: '0.2.4', tag: 'div' });
  });

  it('duplicate copies a card, strips ids, offsets 16 px and appends it to the parent (brief Step 1)', () => {
    const target = card(2, FLOW_IDS);
    const m = measured({ offset: { left: 520, top: 180 }, size: { width: 200.4, height: 159.6 } });
    const { html, copies } = mustDuplicate(FLOW_IDS, [{ target, measured: m }]);
    expect(copies).toEqual([{ path: '0.2.7', tag: 'div' }]);
    const style = 'box-sizing: border-box; margin: 0px; width: 200px; height: 160px; position: absolute; left: 536px; top: 196px';
    const copy =
      `<div class="ad-card" data-tellr-hand-made="copy" style="${style}" data-tellr-hand="${PLACED}">\n` +
      '      <img class="ad-icon" src="{{image:abc123}}" alt="Training cluster">\n' +
      '      <div class="ad-card-title">Train</div>\n' +
      '      <div class="ad-cap">Every run is tracked with its data</div>\n' +
      '    </div>';
    expectSameSlide(html, appendInto(FLOW_IDS, ROW, copy));

    const el = elementAt(html, copies[0]);
    expect(attrMap(el)).toEqual({ class: 'ad-card', [HAND_MADE]: 'copy', style, [HAND]: PLACED });
    expect(el.querySelectorAll('[id]')).toHaveLength(0);
    expect(el.parentElement!.lastChild, 'the last child of the original parent').toBe(el);
    expect(el.querySelector('img')!.getAttribute('src')).toBe('{{image:abc123}}');
    expect(html.split('src="{{image:abc123}}"')).toHaveLength(3);
    const original = elementAt(html, target);
    expect(original.getAttribute('id')).toBe('c3');
    expect(original.querySelector('#t3')).not.toBeNull();
  });

  it("the copy keeps every other attribute, the descendants' hand markers and data-tellr-style included; annotations go from the copy only (S6)", () => {
    const slide =
      '<div class="slide"><div class="row">' +
      '<div class="card" id="k" data-tellr-point="4" data-tellr-pointed-on="" data-x="1" aria-label="Card">' +
      '<h3 class="t" data-tellr-edit="0" data-tellr-edit-kind="text" data-tellr-point="5" contenteditable="true" ' +
      'data-tellr-hand="translate" style="translate: 0px 4px">Title <span data-tellr-style="" style="color: #ff0000;">red</span></h3>' +
      '<p data-tellr-pointed="" id="p1" data-tellr-hand-made="copy" data-tellr-hand="position left top" ' +
      'style="position: absolute; left: 4px; top: 4px">Page <span data-tellr-slide="number">{{slide:number}}</span> of {{slide:count}}</p>' +
      '<img src="{{ds-asset:logo1}}" alt="" data-tellr-point="6">' +
      '</div></div></div>';
    const target = refIn(slide, '.card');
    expect(target).toEqual({ path: '0.0.0', tag: 'div' });
    const { html, copies } = mustDuplicate(slide, [{ target, measured: measured({ offset: { left: 10, top: 20 }, size: { width: 300, height: 150 } }) }]);
    expect(copies).toEqual([{ path: '0.0.1', tag: 'div' }]);
    const copy =
      '<div class="card" data-x="1" aria-label="Card" data-tellr-hand-made="copy" ' +
      `style="box-sizing: border-box; margin: 0px; width: 300px; height: 150px; position: absolute; left: 26px; top: 36px" data-tellr-hand="${PLACED}">` +
      '<h3 class="t" data-tellr-hand="translate" style="translate: 0px 4px">Title <span data-tellr-style="" style="color: #ff0000;">red</span></h3>' +
      '<p data-tellr-hand-made="copy" data-tellr-hand="position left top" style="position: absolute; left: 4px; top: 4px">' +
      'Page <span data-tellr-slide="number">{{slide:number}}</span> of {{slide:count}}</p>' +
      '<img src="{{ds-asset:logo1}}" alt="">' +
      '</div>';
    expectSameSlide(html, appendInto(slide, { path: '0.0', tag: 'div' }, copy));
    // Every handle is inside the card, so each now appears twice.
    expect(handleCounts(html)).toEqual(handleCounts(slide + slide));
  });

  it("the copy's style: the original's declarations minus translate, margin and margin-*, flex, width, height, left, top, position and box-sizing (any case), byte for byte and in order; then the fixed and the hand ones (S3, S6)", () => {
    const style =
      '  Color : red ;MARGIN-left : 4px;translate: 3px 4px; font-family:"A;B", serif;Flex:1 1 0;WIDTH:50%;height: 10px;' +
      'Left:1px; top:2px;position:relative;Box-Sizing:content-box;margin:0 auto;' +
      'background:url(data:image/png;base64,AAA=) no-repeat;max-width: none;z-index: 3;margin-block-start: 2px;;';
    const { html, ref } = oneBox(`data-tellr-hand="translate max-width z-index color width margin-right" style='${style}'`);
    expect(attrsAt(html, ref).style, 'the fixture parses as written').toBe(style);
    const m = measured({ offset: { left: 100.5, top: 20.4 }, size: { width: 239.6, height: 90.4 }, translate: [0, 0.2] });
    const { html: out, copies } = mustDuplicate(html, [{ target: ref, measured: m }]);
    expect(copies).toEqual([{ path: '0.1', tag: 'div' }]);
    expect(attrsAt(out, copies[0])).toEqual({
      style:
        'Color : red; font-family:"A;B", serif; background:url(data:image/png;base64,AAA=) no-repeat; max-width: none; z-index: 3; ' +
        'box-sizing: border-box; margin: 0px; width: 240px; height: 90px; position: absolute; left: 117px; top: 37px',
      hand: 'width height max-width position left top z-index',
      made: 'copy',
    });
    // The original is untouched, its odd style text included.
    expectSameSlide(out, appendInto(html, ROOT, elementAt(out, copies[0]).outerHTML));
    expect(attrsAt(out, ref).style).toBe(style);
  });

  it('a moved element is copied where it shows: left/top add the measured translate and 16 px, and translate is not copied (S6)', () => {
    const moved = mustSet(FLOW_ROW, card(1), { translate: '0px 48px', 'background-color': '#ff3621' });
    const m = measured({ offset: { left: 300, top: 200 }, size: { width: 180, height: 140 }, translate: [0, 48] });
    const { html, copies } = mustDuplicate(moved, [{ target: card(1), measured: m }]);
    expect(copies).toEqual([{ path: '0.2.7', tag: 'div' }]);
    expect(attrsAt(html, copies[0])).toEqual({
      style:
        'padding:12px; background-color: #ff3621; box-sizing: border-box; margin: 0px; width: 180px; height: 140px; ' +
        'position: absolute; left: 316px; top: 264px',
      hand: 'width height background-color position left top',
      made: 'copy',
    });
    expectSameSlide(html, appendInto(moved, ROW, modelCopy(elementAt(moved, card(1)), m).outerHTML));

    // A gantt bar's own left/width percentages give way to the measured place and size.
    const bar = refIn(GANTT, '.gantt-bar', 1);
    const barM = measured({ offset: { left: 210, top: 15 }, size: { width: 412.7, height: 22 }, translate: [-4, 0] });
    const dup = mustDuplicate(GANTT, [{ target: bar, measured: barM }]);
    expect(attrsAt(dup.html, dup.copies[0])).toEqual({
      style: 'background:#15846e; box-sizing: border-box; margin: 0px; width: 413px; height: 22px; position: absolute; left: 222px; top: 31px',
      hand: PLACED,
      made: 'copy',
    });
  });

  it('a copy of a hand-made text box or box keeps its kind (so it stays a text unit), its kept hand marks, and its content (S6, S8)', () => {
    const textBox =
      '<div class="ad-body" data-tellr-hand-made="text" data-tellr-hand="translate width height position left top" ' +
      'style="box-sizing: border-box; margin: 0px; width: 400px; height: 64px; position: absolute; left: 440px; top: 328px; translate: 12px -8px">Text</div>';
    const box =
      '<div data-tellr-hand-made="box" data-tellr-hand="width height background-color border-color border-width border-style position left top z-index" ' +
      'style="box-sizing: border-box; margin: 0px; width: 320px; height: 200px; background-color: #ffffff; border-color: #e5e7eb; ' +
      'border-width: 1px; border-style: solid; position: absolute; left: 480px; top: 260px; z-index: 2"></div>';
    const slide = appendInto(FLOW_ROW, ROOT, textBox + box);
    const { html, copies } = mustDuplicate(slide, [
      { target: { path: '0.6', tag: 'div' }, measured: measured({ offset: { left: 440, top: 328 }, size: { width: 400, height: 64 }, translate: [12, -8] }) },
      { target: { path: '0.7', tag: 'div' }, measured: measured({ offset: { left: 480, top: 260 }, size: { width: 320, height: 200 } }) },
    ]);
    expect(copies).toEqual([
      { path: '0.8', tag: 'div' },
      { path: '0.9', tag: 'div' },
    ]);
    const textCopy = markup(
      'div',
      [
        ['class', 'ad-body'],
        [HAND_MADE, 'text'],
        [HAND, PLACED],
        ['style', 'box-sizing: border-box; margin: 0px; width: 400px; height: 64px; position: absolute; left: 468px; top: 336px'],
      ],
      'Text',
    );
    const boxCopy = markup('div', [
      [HAND_MADE, 'box'],
      [HAND, 'width height background-color border-color border-width border-style position left top z-index'],
      [
        'style',
        'background-color: #ffffff; border-color: #e5e7eb; border-width: 1px; border-style: solid; z-index: 2; ' +
          'box-sizing: border-box; margin: 0px; width: 320px; height: 200px; position: absolute; left: 496px; top: 276px',
      ],
    ]);
    expectSameSlide(html, appendInto(slide, ROOT, textCopy + boxCopy));
  });

  it('a copy of anything else is marked copy: a copy, a spacer, or an unknown kind (S6)', () => {
    const slide =
      '<div class="slide"><div class="row">' +
      '<div class="a" data-tellr-hand-made="copy">A</div>' +
      '<div class="b" data-tellr-hand-made="spacer" aria-hidden="true" style="visibility: hidden"></div>' +
      '<div class="c" data-tellr-hand-made="TEXT">C</div>' +
      '</div></div>';
    const m = measured();
    const { copies, html } = mustDuplicate(slide, [0, 1, 2].map((i) => ({ target: { path: `0.0.${i}`, tag: 'div' }, measured: m })));
    expect(copies.map((ref) => attrsAt(html, ref).made)).toEqual(['copy', 'copy', 'copy']);
  });

  it('an inline <svg> is copied as SVG, its ids removed from the whole subtree (C12, S6)', () => {
    const slide =
      '<div class="slide"><div class="icons">' +
      '<svg class="ic" id="s1" viewBox="0 0 24 24" width="24" height="24" data-tellr-point="3"><path id="p1" d="M0 0h24v24H0z" fill="#ff3621"></path></svg>' +
      '<span>Label</span></div></div>';
    const target = refIn(slide, 'svg');
    expect(target).toEqual({ path: '0.0.0', tag: 'svg' });
    const { html, copies } = mustDuplicate(slide, [{ target, measured: measured({ offset: { left: 40, top: 12 }, size: { width: 24, height: 24 } }) }]);
    expect(copies).toEqual([{ path: '0.0.2', tag: 'svg' }]);
    const copy =
      `<svg class="ic" viewBox="0 0 24 24" width="24" height="24" data-tellr-hand-made="copy" ` +
      `style="box-sizing: border-box; margin: 0px; width: 24px; height: 24px; position: absolute; left: 56px; top: 28px" data-tellr-hand="${PLACED}">` +
      '<path d="M0 0h24v24H0z" fill="#ff3621"></path></svg>';
    expectSameSlide(html, appendInto(slide, { path: '0.0', tag: 'div' }, copy));
    const el = elementAt(html, copies[0]);
    expect(el.namespaceURI).toBe(SVG_NS);
    expect(el.firstElementChild!.namespaceURI).toBe(SVG_NS);
    expect(el.getAttribute('viewBox')).toBe('0 0 24 24');
  });

  it('duplicate refuses a chart: the canvas, a box holding one at any depth, or a selection with one in it (brief Step 1, S5)', () => {
    const m = measured();
    const refused = { refused: 'chart' };
    const one = (html: string, ...refs: ElementRef[]) => duplicateElements(html, refs.map((target) => ({ target, measured: m })));
    expect(one(TWO_CHARTS, refIn(TWO_CHARTS, 'canvas', 0))).toEqual(refused);
    expect(one(TWO_CHARTS, refIn(TWO_CHARTS, '.tc-chart', 1))).toEqual(refused);
    expect(one(TWO_CHARTS, refIn(TWO_CHARTS, '.tc-panel', 0))).toEqual(refused);
    expect(one(TWO_CHARTS, refIn(TWO_CHARTS, '.tc-grid'))).toEqual(refused);
    expect(one(TWO_CHARTS, refIn(TWO_CHARTS, '.tc-label', 0), refIn(TWO_CHARTS, '.tc-chart', 0))).toEqual(refused);
    expect(one(TWO_CHARTS, refIn(TWO_CHARTS, '.tc-chart', 0), refIn(TWO_CHARTS, '.tc-label', 1))).toEqual(refused);
    expect(one(GOLD3, refIn(GOLD3, 'div[style]'))).toEqual(refused);
    expect(one(GOLD3, refIn(GOLD3, '.grid-2'))).toEqual(refused);
    expect(one(GOLD6, refIn(GOLD6, 'canvas'))).toEqual(refused);
    // Without a chart in the selection, the same slides duplicate as usual.
    expect(mustDuplicate(TWO_CHARTS, [{ target: refIn(TWO_CHARTS, '.tc-label', 0), measured: m }]).copies).toHaveLength(1);
    expect(mustDuplicate(GOLD3, [{ target: refIn(GOLD3, '.content'), measured: m }]).copies).toHaveLength(1);
  });

  it('every target is resolved against the input first: one that is not found gives null, even beside a chart or after an earlier copy (S5)', () => {
    const m = measured();
    expect(duplicateElements(TWO_CHARTS, [{ target: refIn(TWO_CHARTS, 'canvas'), measured: m }, { target: { path: '0.2.9', tag: 'div' }, measured: m }])).toBeNull();
    // 0.2.7 is where the first copy would land: it does not exist in the input.
    expect(duplicateElements(FLOW_ROW, [{ target: card(0), measured: m }, { target: { path: '0.2.7', tag: 'div' }, measured: m }])).toBeNull();
  });

  it('null for no items, a target not found, the body, the slide root or another direct child of <body> (S5)', () => {
    const m = measured();
    const dup = (html: string, ...refs: ElementRef[]) => duplicateElements(html, refs.map((target) => ({ target, measured: m })));
    expect(duplicateElements(FLOW_ROW, [])).toBeNull();
    expect(dup(FLOW_ROW, { path: '0.2.99', tag: 'div' })).toBeNull();
    expect(dup(FLOW_ROW, { path: '0.2.2', tag: 'p' })).toBeNull();
    expect(dup(FLOW_ROW, { path: '0..2', tag: 'div' })).toBeNull();
    expect(dup(FLOW_ROW, { path: '', tag: 'body' })).toBeNull();
    expect(dup(FLOW_ROW, { path: '0', tag: 'div' })).toBeNull();
    expect(dup(LEADING_STYLE_SLIDE, { path: '0', tag: 'style' })).toBeNull();
    expect(dup(LEADING_STYLE_SLIDE, { path: '1', tag: 'div' })).toBeNull();
    const frame = '<div class="frame"><div class="box">a</div></div><p>top</p>';
    expect(dup(frame, { path: '0', tag: 'div' })).toBeNull();
    expect(dup(frame, { path: '1', tag: 'p' })).toBeNull();
    // One bad target spoils the whole call.
    expect(dup(FLOW_ROW, card(0), { path: '0', tag: 'div' })).toBeNull();
    expect(dup(FLOW_ROW, card(0), { path: '0.2.99', tag: 'div' })).toBeNull();
    // A child of the root, or of a non-.slide top-level element, is fine.
    expect(mustDuplicate(frame, [{ target: { path: '0.0', tag: 'div' }, measured: m }]).copies).toEqual([{ path: '0.1', tag: 'div' }]);
  });

  it('a target inside another is covered by it, and a repeated target counts once; the rest are copied in item order (S5, S6)', () => {
    const m = (left: number) => measured({ offset: { left, top: 100 }, size: { width: 200, height: 160 } });
    const body = parse(FLOW_ROW).body;
    const el = (ref: ElementRef) => resolveIn(body, ref)!;

    // The image and the title are inside the third card: one copy, of the card.
    const nested = mustDuplicate(FLOW_ROW, [
      { target: refIn(FLOW_ROW, 'img'), measured: m(1) },
      { target: card(2), measured: m(2) },
      { target: refIn(FLOW_ROW, '.ad-card-title', 2), measured: m(3) },
    ]);
    expect(nested.copies).toEqual([{ path: '0.2.7', tag: 'div' }]);
    expectSameSlide(nested.html, appendInto(FLOW_ROW, ROW, modelCopy(el(card(2)), m(2)).outerHTML));

    // Repeats count once; order is item order.
    const repeated = mustDuplicate(FLOW_ROW, [
      { target: card(3), measured: m(4) },
      { target: card(0), measured: m(5) },
      { target: card(3), measured: m(4) },
    ]);
    expect(repeated.copies).toEqual([
      { path: '0.2.7', tag: 'div' },
      { path: '0.2.8', tag: 'div' },
    ]);
    expectSameSlide(repeated.html, appendInto(FLOW_ROW, ROW, modelCopy(el(card(3)), m(4)).outerHTML + modelCopy(el(card(0)), m(5)).outerHTML));
    expect(elementAt(repeated.html, repeated.copies[0]).textContent).toContain('Serve');
    expect(elementAt(repeated.html, repeated.copies[1]).textContent).toContain('Ingest');

    // Different parents: each copy goes to its own original's parent, and copies[i] follows the items.
    const note = refIn(FLOW_ROW, '.ad-note');
    const apart = mustDuplicate(FLOW_ROW, [
      { target: note, measured: m(6) },
      { target: card(1), measured: m(7) },
    ]);
    expect(apart.copies).toEqual([
      { path: '0.6', tag: 'p' },
      { path: '0.2.7', tag: 'div' },
    ]);
    const expected = appendInto(appendInto(FLOW_ROW, ROOT, modelCopy(el(note), m(6)).outerHTML), ROW, modelCopy(el(card(1)), m(7)).outerHTML);
    expectSameSlide(apart.html, expected);
  });

  it("the copy's hand values are rounded with Math.round and clamped, so they pass validateHandStyles (S3)", () => {
    const cases: Array<[Partial<Measured>, string]> = [
      [{ offset: { left: -18.5, top: -18.5 }, size: { width: 0.3, height: 900 } }, 'width: 1px; height: 720px; position: absolute; left: -2px; top: -2px'],
      [{ offset: { left: 5000, top: -5000 }, size: { width: 2000, height: 0.6 } }, 'width: 1280px; height: 1px; position: absolute; left: 1280px; top: -1280px'],
      [{ offset: { left: -16.4, top: 0 }, size: { width: 10.5, height: 10.5 }, translate: [0, -16] }, 'width: 11px; height: 11px; position: absolute; left: 0px; top: 0px'],
    ];
    for (const [over, hand] of cases) {
      const { html, copies } = mustDuplicate(FLOW_ROW, [{ target: card(0), measured: measured(over) }]);
      const where = JSON.stringify(over);
      expect(attrsAt(html, copies[0]).style, where).toBe(`box-sizing: border-box; margin: 0px; ${hand}`);
      const styles = readHandStyles(html, copies[0]);
      expect(validateHandStyles(styles), where).toEqual(styles);
    }
  });

  it.each(ALL_SLIDES)('%s: every element in turn: a chart is refused, anything else gets one copy at the end of its parent and nothing else changes (S5, S6)', (name, html) => {
    const els = targetsOf(html);
    expect(els.length).toBeGreaterThanOrEqual(2);
    const m = measured({ offset: { left: 100, top: 50 }, size: { width: 200, height: 80 }, translate: [3, -2] });
    for (const el of els) {
      const ref = refOf(el);
      const where = `${name} ${JSON.stringify(ref)}`;
      const result = duplicateElements(html, [{ target: ref, measured: m }]);
      if (hasCanvas(el)) {
        expect(result, where).toEqual({ refused: 'chart' });
        continue;
      }
      expect(result, where).not.toBeNull();
      expect(result, where).not.toHaveProperty('refused');
      const { html: out, copies } = result as Duplicated;
      const parentRef = refOf(el.parentElement!);
      expectSameSlide(out, appendInto(html, parentRef, modelCopy(el, m).outerHTML), where);
      expect(copies, where).toEqual([{ path: `${parentRef.path}.${el.parentElement!.children.length}`, tag: el.localName.toLowerCase() }]);
    }
  });
});

// ── deleteElements ────────────────────────────────────────────────────────────

describe('deleteElements: the gap stays (brief Step 1, S3, S5, S7, C11)', () => {
  const spacerStyle = (margin: string, width: number, height: number) =>
    `visibility: hidden; box-sizing: border-box; margin: ${margin}; width: ${width}px; height: ${height}px; flex: none`;
  const card = (i: number, html = FLOW_ROW) => refIn(html, '.ad-card', i);
  const inFlow = (over: Partial<Measured> = {}) => measured({ size: { width: 200, height: 80 }, ...over });
  const outOfFlow = (over: Partial<Measured> = {}) => measured({ position: 'absolute', inFlow: false, ...over });

  it('delete leaves a spacer with the footprint (brief Step 1, S7)', () => {
    const slide = FLOW_ROW.replace('<div class="ad-card" style="padding:12px">', '<div class="ad-card" id="c2" style="padding:12px">');
    const target = card(1, slide);
    expect(target).toEqual({ path: '0.2.2', tag: 'div' });
    expect(elementAt(slide, target).getAttribute('id')).toBe('c2');
    const html = mustDelete(slide, [{ target, measured: inFlow({ size: { width: 200, height: 80 }, margin: { top: 0, right: 8, bottom: 0, left: 0 } }) }], '');
    const spacer = elementAt(html, target);
    expect(attrMap(spacer)).toEqual({
      class: 'ad-card',
      [HAND_MADE]: 'spacer',
      'aria-hidden': 'true',
      style: 'visibility: hidden; box-sizing: border-box; margin: 0px 8px 0px 0px; width: 200px; height: 80px; flex: none',
      [HAND]: 'width height flex',
    });
    expect(spacer.childNodes).toHaveLength(0);
    expectSameSlide(
      html,
      replaceAt(
        slide,
        target,
        '<div class="ad-card" data-tellr-hand-made="spacer" aria-hidden="true" style="visibility: hidden; box-sizing: border-box; ' +
          'margin: 0px 8px 0px 0px; width: 200px; height: 80px; flex: none" data-tellr-hand="width height flex"></div>',
      ),
    );
    expect(readHandStyles(html, target)).toEqual({ width: '200px', height: '80px', flex: 'none' });
  });

  it("the spacer is the deleted element's own tag, keeping its class: an li with no class, an li with one, a td, an inline svg (S7, C11)", () => {
    const m = inFlow({ size: { width: 600.2, height: 33 } });
    const SPACED = (tag: string, cls: string | null, inner = '') =>
      markup(
        tag,
        [...(cls === null ? [] : ([['class', cls]] as Array<[string, string]>)), [HAND_MADE, 'spacer'], ['aria-hidden', 'true'], ['style', spacerStyle('0px 0px 0px 0px', 600, 33)], [HAND, SPACER_MARKED]],
        inner,
      );

    // positioned_section's second bullet (no class): the list keeps three items.
    const li = refIn(POSITIONED, 'li', 1);
    const liOut = mustDelete(POSITIONED, [{ target: li, measured: m }], '');
    expectSameSlide(liOut, replaceAt(POSITIONED, li, SPACED('li', null)));
    expect(attrMap(elementAt(liOut, li))).toEqual({ [HAND_MADE]: 'spacer', 'aria-hidden': 'true', style: spacerStyle('0px 0px 0px 0px', 600, 33), [HAND]: SPACER_MARKED });

    // An ol item with a class, an id, a data attribute and a style: only the class stays, and it stays an li.
    const ol = '<div class="slide"><ol class="steps"><li class="hi" id="s1" style="color:red" data-x="1">One</li><li>Two</li></ol></div>';
    const olOut = mustDelete(ol, [{ target: refIn(ol, 'li', 0), measured: m }], '');
    expectSameSlide(olOut, replaceAt(ol, refIn(ol, 'li', 0), SPACED('li', 'hi')));

    // A td stays a td (a div would be moved out of the table when the slide is parsed again).
    const table = '<div class="slide"><table class="t"><tbody><tr><td class="num" id="a" style="color:red" data-x="1">1</td><td>2</td></tr></tbody></table></div>';
    const td = refIn(table, 'td', 0);
    const tdOut = mustDelete(table, [{ target: td, measured: m }], '');
    expectSameSlide(tdOut, replaceAt(table, td, SPACED('td', 'num')));
    expect(elementAt(tdOut, td).parentElement!.localName).toBe('tr');
    expect(refIn(tdOut, 'td', 1)).toEqual({ path: '0.0.0.0.1', tag: 'td' });

    // An svg inside a paragraph stays an svg (a div would close the paragraph).
    const para = '<div class="slide"><p class="lead">Go <svg class="ic" id="s1" viewBox="0 0 24 24" width="24"><path d="M0 0h24"></path></svg> now</p></div>';
    const svg = refIn(para, 'svg');
    const svgOut = mustDelete(para, [{ target: svg, measured: m }], '');
    expectSameSlide(svgOut, replaceAt(para, svg, SPACED('svg', 'ic')));
    const svgSpacer = elementAt(svgOut, svg);
    expect(svgSpacer.namespaceURI).toBe(SVG_NS);
    expect(svgSpacer.parentElement!.localName).toBe('p');
    expect(svgSpacer.childNodes).toHaveLength(0);
  });

  /** The attributes every spacer carries in the S7a cases below (size 400 × 40, no margin). */
  const SPACER_OWN: Array<[string, string]> = [
    [HAND_MADE, 'spacer'],
    ['aria-hidden', 'true'],
    ['style', 'visibility: hidden; box-sizing: border-box; margin: 0px 0px 0px 0px; width: 400px; height: 40px; flex: none'],
    [HAND, SPACER_MARKED],
  ];
  const spanM = () => inFlow({ size: { width: 400, height: 40 } });

  it('a td or th spacer keeps its colspan and rowspan exactly as written, so the cells after it keep their columns (S7a, C11)', () => {
    const table =
      '<div class="slide"><table class="t">' +
      '<thead><tr><th class="h" colspan="2" id="h1" data-x="1">Head</th><th>C</th></tr></thead>' +
      '<tbody><tr><td class="wide" colspan="2" rowspan="2" id="a" style="color:red" data-x="1">1</td><td>2</td></tr>' +
      '<tr><td>3</td></tr><tr><td>4</td><td>5</td><td>6</td></tr></tbody>' +
      '</table></div>';
    expect(cellColumns(table)).toEqual([
      'thead:Head@0:0',
      'thead:C@0:2',
      'tbody:1@0:0',
      'tbody:2@0:2',
      'tbody:3@1:2',
      'tbody:4@2:0',
      'tbody:5@2:1',
      'tbody:6@2:2',
    ]);

    // The td: colspan and rowspan stay, so "2" stays in column 2 and "3" (under the rowspan) too.
    const td = refIn(table, 'td', 0);
    const tdOut = mustDelete(table, [{ target: td, measured: spanM() }], '');
    expect(attrMap(elementAt(tdOut, td))).toEqual(Object.fromEntries([['class', 'wide'], ['colspan', '2'], ['rowspan', '2'], ...SPACER_OWN]));
    expectSameSlide(tdOut, replaceAt(table, td, markup('td', [['class', 'wide'], ['colspan', '2'], ['rowspan', '2'], ...SPACER_OWN])));
    expect(cellColumns(tdOut)).toEqual(cellColumns(table).map((c) => c.replace(/^tbody:1@/, 'tbody:(spacer)@')));

    // The th: its colspan stays, so "C" stays in column 2.
    const th = refIn(table, 'th', 0);
    const thOut = mustDelete(table, [{ target: th, measured: spanM() }], '');
    expect(attrMap(elementAt(thOut, th))).toEqual(Object.fromEntries([['class', 'h'], ['colspan', '2'], ...SPACER_OWN]));
    expectSameSlide(thOut, replaceAt(table, th, markup('th', [['class', 'h'], ['colspan', '2'], ...SPACER_OWN])));
    expect(cellColumns(thOut)).toEqual(cellColumns(table).map((c) => c.replace(/^thead:Head@/, 'thead:(spacer)@')));

    // Exactly as written: the text of the attribute, not the number it parses to.
    const odd = '<div class="slide"><table><tbody><tr><td colspan="02">1</td><td>2</td></tr></tbody></table></div>';
    const oddOut = mustDelete(odd, [{ target: refIn(odd, 'td', 0), measured: spanM() }], '');
    expect(attrMap(elementAt(oddOut, refIn(odd, 'td', 0)))).toEqual(Object.fromEntries([['colspan', '02'], ...SPACER_OWN]));
  });

  it('an li spacer keeps its value exactly as written, so the items after it keep their numbers (S7a, C11)', () => {
    const ol =
      '<div class="slide"><ol class="steps" start="3"><li>Three</li>' +
      '<li class="hi" value="05" id="s5" data-x="1" style="color:red">Five</li><li>Six</li><li>Seven</li></ol></div>';
    expect(itemNumbers(ol)).toEqual(['Three=3', 'Five=5', 'Six=6', 'Seven=7']);
    const target = refIn(ol, 'li', 1);
    const out = mustDelete(ol, [{ target, measured: spanM() }], '');
    expect(attrMap(elementAt(out, target))).toEqual(Object.fromEntries([['class', 'hi'], ['value', '05'], ...SPACER_OWN]));
    expectSameSlide(out, replaceAt(ol, target, markup('li', [['class', 'hi'], ['value', '05'], ...SPACER_OWN])));
    expect(itemNumbers(out)).toEqual(['Three=3', '(spacer)=5', 'Six=6', 'Seven=7']);
  });

  it('every other attribute is still dropped from the spacer: id, data-*, style, title, aria-*, headers, scope and the rest (S7a)', () => {
    const slide =
      '<div class="slide"><table><tbody><tr>' +
      '<th scope="row" id="r1" headers="h" abbr="R" title="t" aria-label="row" data-x="1" style="color:red" lang="fr" tabindex="0" hidden="">R</th>' +
      '<td class="v" colspan="1" rowspan="1" id="c1" data-n="2" headers="r1" title="t" aria-describedby="r1" style="color:blue" dir="rtl">9</td>' +
      '</tr></tbody></table>' +
      '<ol><li class="b" value="2" id="l1" data-x="1" title="t" aria-label="item" style="color:red" lang="fr">A</li><li>B</li></ol></div>';
    const th = refIn(slide, 'th');
    const td = refIn(slide, 'td');
    const li = refIn(slide, 'li', 0);
    const out = mustDelete(slide, [th, td, li].map((target) => ({ target, measured: spanM() })), '');
    expect(attrMap(elementAt(out, th))).toEqual(Object.fromEntries(SPACER_OWN));
    expect(attrMap(elementAt(out, td))).toEqual(Object.fromEntries([['class', 'v'], ['colspan', '1'], ['rowspan', '1'], ...SPACER_OWN]));
    expect(attrMap(elementAt(out, li))).toEqual(Object.fromEntries([['class', 'b'], ['value', '2'], ...SPACER_OWN]));
    for (const ref of [th, td, li]) expect(elementAt(out, ref).childNodes, JSON.stringify(ref)).toHaveLength(0);
  });

  it('delete removes an absolute footer without a spacer (brief Step 1, S7)', () => {
    const footer = refIn(FLOW_ROW, '.footer');
    expect(footer).toEqual({ path: '0.5', tag: 'div' });
    const html = mustDelete(FLOW_ROW, [{ target: footer, measured: outOfFlow() }], '');
    expectSameSlide(html, replaceAt(FLOW_ROW, footer, ''));
    expect(html).not.toContain(HAND_MADE);
    expect(parse(html).querySelector('.footer')).toBeNull();

    // A hand-made box takes no space in the flow either: it goes with no spacer.
    const withBox = appendInto(FLOW_ROW, { path: '0', tag: 'div' }, '<div data-tellr-hand-made="box" style="position: absolute; left: 4px; top: 4px; width: 40px; height: 40px"></div>');
    const boxGone = mustDelete(withBox, [{ target: { path: '0.6', tag: 'div' }, measured: outOfFlow() }], '');
    expectSameSlide(boxGone, FLOW_ROW);
  });

  it('measured.inFlow decides, not the position: a relative box in flow leaves a spacer, a hidden static one leaves none (S7)', () => {
    const note = refIn(FLOW_ROW, '.ad-note');
    const relative = inFlow({ position: 'relative', size: { width: 900, height: 18 } });
    expectSameSlide(mustDelete(FLOW_ROW, [{ target: note, measured: relative }], ''), replaceAt(FLOW_ROW, note, modelSpacer(elementAt(FLOW_ROW, note), relative).outerHTML));
    expectSameSlide(mustDelete(FLOW_ROW, [{ target: note, measured: measured({ position: 'static', inFlow: false }) }], ''), replaceAt(FLOW_ROW, note, ''));
  });

  it('several targets are all resolved first, so a removal never shifts which element a later item names (S5, S7)', () => {
    const chev = refIn(FLOW_ROW, '.ad-chev', 0); // 0.2.1, just before card 1 (0.2.2)
    expect([chev, card(1)]).toEqual([
      { path: '0.2.1', tag: 'div' },
      { path: '0.2.2', tag: 'div' },
    ]);
    const m = inFlow({ size: { width: 180, height: 120 }, margin: { top: 0, right: 0, bottom: 0, left: 0 } });
    const body = parse(FLOW_ROW).body;
    const cardEl = resolveIn(body, card(1))!;
    cardEl.replaceWith(modelSpacer(cardEl, m));
    resolveIn(body, chev)!.remove();
    const expected = body.innerHTML;
    for (const order of [
      [
        { target: chev, measured: outOfFlow() },
        { target: card(1), measured: m },
      ],
      [
        { target: card(1), measured: m },
        { target: chev, measured: outOfFlow() },
      ],
    ]) {
      expectSameSlide(mustDelete(FLOW_ROW, order, ''), expected);
    }
    // Spacers for three cards at once: every one in its own place.
    const three = mustDelete(FLOW_ROW, [0, 2, 3].map((i) => ({ target: card(i), measured: m })), '');
    const all = parse(FLOW_ROW).body;
    for (const i of [0, 2, 3]) {
      const el = resolveIn(all, card(i))!;
      el.replaceWith(modelSpacer(el, m));
    }
    expectSameSlide(three, all.innerHTML);
  });

  it('delete refuses an unguarded chart (brief Step 1, S5, S9)', () => {
    const refused = { refused: 'unguarded-chart' };
    const holder = refIn(UNGUARDED, '.uc-chart');
    const canvas = refIn(UNGUARDED, 'canvas');
    const note = refIn(UNGUARDED, '.uc-note');
    expect(deleteElements(UNGUARDED, [{ target: holder, measured: inFlow() }], UNGUARDED_JS)).toEqual(refused);
    expect(deleteElements(UNGUARDED, [{ target: canvas, measured: inFlow() }], UNGUARDED_JS)).toEqual(refused);
    expect(deleteElements(UNGUARDED, [{ target: note, measured: inFlow() }, { target: holder, measured: inFlow() }], UNGUARDED_JS)).toEqual(refused);
    expect(deleteElements(UNGUARDED, [{ target: holder, measured: inFlow() }, { target: canvas, measured: inFlow() }], UNGUARDED_JS)).toEqual(refused);
    expect(deleteElements(UNGUARDED, [{ target: refIn(UNGUARDED, '.uc-chart'), measured: outOfFlow() }], UNGUARDED_JS)).toEqual(refused);
    // The refusal comes from the script: with no script naming x, the chart goes like anything else.
    const free = mustDelete(UNGUARDED, [{ target: holder, measured: inFlow() }], '');
    expectSameSlide(free, replaceAt(UNGUARDED, holder, modelSpacer(elementAt(UNGUARDED, holder), inFlow()).outerHTML));
    // The rest of the slide deletes as usual.
    expect(mustDelete(UNGUARDED, [{ target: note, measured: inFlow() }], UNGUARDED_JS)).toContain('id="x"');
  });

  it('allows a guarded one (brief Step 1, S7, S9)', () => {
    const m = inFlow({ size: { width: 420, height: 340 } });
    // The revenue chart's holder: one spacer, and the margin chart and its id stay.
    const holder = refIn(TWO_CHARTS, '.tc-chart', 0);
    const html = mustDelete(TWO_CHARTS, [{ target: holder, measured: m }], TWO_CHARTS_JS);
    expectSameSlide(html, replaceAt(TWO_CHARTS, holder, markup('div', [['class', 'tc-chart'], [HAND_MADE, 'spacer'], ['aria-hidden', 'true'], ['style', spacerStyle('0px 0px 0px 0px', 420, 340)], [HAND, SPACER_MARKED]])));
    expect(Array.from(parse(html).querySelectorAll('canvas')).map((c) => c.id)).toEqual(['marginChart']);

    // The canvas itself: its spacer is a canvas with no id, so the guarded script skips it (C11).
    const canvas = refIn(TWO_CHARTS, 'canvas', 1);
    const byCanvas = mustDelete(TWO_CHARTS, [{ target: canvas, measured: m }], TWO_CHARTS_JS);
    expectSameSlide(byCanvas, replaceAt(TWO_CHARTS, canvas, markup('canvas', [[HAND_MADE, 'spacer'], ['aria-hidden', 'true'], ['style', spacerStyle('0px 0px 0px 0px', 420, 340)], [HAND, SPACER_MARKED]])));
    expect(Array.from(parse(byCanvas).querySelectorAll('canvas')).map((c) => c.id)).toEqual(['revenueChart', '']);

    // Both charts at once.
    const both = mustDelete(TWO_CHARTS, [0, 1].map((i) => ({ target: refIn(TWO_CHARTS, '.tc-chart', i), measured: m })), TWO_CHARTS_JS);
    expect(parse(both).querySelectorAll('canvas')).toHaveLength(0);

    // Gold 3's holder (an inline-styled div with no class) with gold 3.js, and gold 6's canvas with 6.js.
    const gold = refIn(GOLD3, 'div[style]');
    const gold3 = mustDelete(GOLD3, [{ target: gold, measured: m }], GOLD3_JS);
    expectSameSlide(gold3, replaceAt(GOLD3, gold, markup('div', [[HAND_MADE, 'spacer'], ['aria-hidden', 'true'], ['style', spacerStyle('0px 0px 0px 0px', 420, 340)], [HAND, SPACER_MARKED]])));
    expect(mustDelete(GOLD6, [{ target: refIn(GOLD6, 'canvas'), measured: m }], GOLD6_JS)).not.toContain('wcagCompareChart');
  });

  it('a canvas with no id, or an empty one, is deleted whatever the scripts hold (S5)', () => {
    const slide = '<div class="slide"><div class="c"><canvas></canvas></div><div class="c"><canvas id=""></canvas></div><p>x</p></div>';
    // These scripts reference the empty id (and '#') with no block for it, and hold an unguarded block.
    const scripts = "const label = '';\nconst hash = '#';\n" + UNGUARDED_JS;
    const m = inFlow({ size: { width: 300, height: 150 } });
    const targets = [refIn(slide, '.c', 0), refIn(slide, '.c', 1)];
    const html = mustDelete(slide, targets.map((target) => ({ target, measured: m })), scripts);
    const body = parse(slide).body;
    for (const t of targets) {
      const el = resolveIn(body, t)!;
      el.replaceWith(modelSpacer(el, m));
    }
    expectSameSlide(html, body.innerHTML);
    expectSameSlide(mustDelete(slide, [{ target: refIn(slide, 'canvas', 1), measured: m }], scripts), replaceAt(slide, refIn(slide, 'canvas', 1), modelSpacer(elementAt(slide, refIn(slide, 'canvas', 1)), m).outerHTML));
  });

  it('null for no items, a target not found, the body, the slide root or another direct child of <body>; resolution comes before the chart check (S5)', () => {
    const del = (html: string, scripts: string, ...refs: ElementRef[]) => deleteElements(html, refs.map((target) => ({ target, measured: inFlow() })), scripts);
    expect(deleteElements(FLOW_ROW, [], '')).toBeNull();
    expect(del(FLOW_ROW, '', { path: '0.2.99', tag: 'div' })).toBeNull();
    expect(del(FLOW_ROW, '', { path: '0.2.2', tag: 'p' })).toBeNull();
    expect(del(FLOW_ROW, '', { path: '0.x', tag: 'div' })).toBeNull();
    expect(del(FLOW_ROW, '', { path: '', tag: 'body' })).toBeNull();
    expect(del(FLOW_ROW, '', { path: '0', tag: 'div' })).toBeNull();
    expect(del(LEADING_STYLE_SLIDE, '', { path: '0', tag: 'style' })).toBeNull();
    expect(del('<div class="frame"><p>a</p></div><p>top</p>', '', { path: '1', tag: 'p' })).toBeNull();
    expect(del(FLOW_ROW, '', card(0), { path: '0', tag: 'div' })).toBeNull();
    expect(del(UNGUARDED, UNGUARDED_JS, refIn(UNGUARDED, 'canvas'), { path: '0.9', tag: 'div' })).toBeNull();
  });

  it('nested and repeated targets: the outer one is handled once, and an inner one not on its own (S5, S7)', () => {
    const m = inFlow({ size: { width: 420, height: 340 } });
    const holder = refIn(TWO_CHARTS, '.tc-chart', 0);
    const canvas = refIn(TWO_CHARTS, 'canvas', 0);
    const expected = replaceAt(TWO_CHARTS, holder, modelSpacer(elementAt(TWO_CHARTS, holder), m).outerHTML);
    expectSameSlide(mustDelete(TWO_CHARTS, [{ target: holder, measured: m }, { target: canvas, measured: m }], TWO_CHARTS_JS), expected);
    expectSameSlide(mustDelete(TWO_CHARTS, [{ target: canvas, measured: m }, { target: holder, measured: m }], TWO_CHARTS_JS), expected);
    expectSameSlide(mustDelete(TWO_CHARTS, [{ target: holder, measured: m }, { target: holder, measured: m }], TWO_CHARTS_JS), expected);
    // An out-of-flow outer target goes whole; its in-flow child leaves no spacer behind.
    const cardTitle = refIn(FLOW_ROW, '.ad-card-title', 1);
    expectSameSlide(
      mustDelete(FLOW_ROW, [{ target: cardTitle, measured: m }, { target: card(1), measured: outOfFlow() }], ''),
      replaceAt(FLOW_ROW, card(1), ''),
    );
  });

  it('the spacer numbers: margins rounded with Math.round, negatives kept, -0 as 0px; width and height rounded (S3, S7)', () => {
    const m = inFlow({ size: { width: 200.5, height: 79.5 }, margin: { top: -4.5, right: 8.4, bottom: 2.5, left: -0.2 } });
    const html = mustDelete(FLOW_ROW, [{ target: card(0), measured: m }], '');
    expect(attrsAt(html, card(0))).toEqual({
      style: 'visibility: hidden; box-sizing: border-box; margin: -4px 8px 3px 0px; width: 201px; height: 80px; flex: none',
      hand: SPACER_MARKED,
      made: 'spacer',
    });
  });

  it('a zero-size in-flow element leaves a 0px spacer: never below 0px (S7; S3 would clamp to 1px, see the report)', () => {
    const slide = '<div class="slide"><div class="gap"></div><p>x</p></div>';
    const html = mustDelete(slide, [{ target: refIn(slide, '.gap'), measured: inFlow({ size: { width: 0.4, height: 0 } }) }], '');
    expect(attrsAt(html, refIn(slide, '.gap')).style).toBe(spacerStyle('0px 0px 0px 0px', 0, 0));
  });

  it("a spacer's width and height are clamped to 1280 and 720 (S3)", () => {
    const html = mustDelete(FLOW_ROW, [{ target: card(0), measured: inFlow({ size: { width: 1500.6, height: 900 } }) }], '');
    expect(attrsAt(html, card(0)).style).toBe(spacerStyle('0px 0px 0px 0px', 1280, 720));
  });

  it.each(ALL_SLIDES)('%s: every element in turn: an unguarded chart is refused, an in-flow one leaves its spacer, an out-of-flow one leaves nothing (S5, S7)', (name, html) => {
    const scripts = SLIDE_SCRIPTS[name] ?? '';
    const els = targetsOf(html);
    expect(els.length).toBeGreaterThanOrEqual(2);
    const flowing = inFlow({ size: { width: 210, height: 90 }, margin: { top: 4, right: 0, bottom: 12, left: 0 } });
    els.forEach((el, i) => {
      const ref = refOf(el);
      const where = `${name} ${JSON.stringify(ref)}`;
      const unguarded = name === 'unguarded_chart.html' && hasCanvas(el);
      const m = i % 2 === 0 ? flowing : outOfFlow();
      const result = deleteElements(html, [{ target: ref, measured: m }], scripts);
      if (unguarded) {
        expect(result, where).toEqual({ refused: 'unguarded-chart' });
        return;
      }
      expect(result, where).not.toBeNull();
      expect(result, where).not.toHaveProperty('refused');
      const expected = replaceAt(html, ref, m.inFlow ? modelSpacer(el, m).outerHTML : '');
      expectSameSlide((result as { html: string }).html, expected, where);
    });
  });
});

// ── chartScriptGuarded ────────────────────────────────────────────────────────

describe('chartScriptGuarded: may a canvas go without breaking the other charts (brief Interfaces, S9, C14)', () => {
  const lines = (...ls: string[]) => ls.join('\n');

  it('the fixtures: two_charts.js guards both charts, unguarded_chart.js does not guard x, gold 3.js and 6.js guard theirs (brief Step 1, S9, C14)', () => {
    expect(chartScriptGuarded(TWO_CHARTS_JS, 'revenueChart')).toBe(true);
    expect(chartScriptGuarded(TWO_CHARTS_JS, 'marginChart')).toBe(true);
    expect(chartScriptGuarded(UNGUARDED_JS, 'x')).toBe(false);
    expect(chartScriptGuarded(GOLD3_JS, 'deviceRenderChart')).toBe(true);
    expect(chartScriptGuarded(GOLD6_JS, 'wcagCompareChart')).toBe(true);
    // All the slide's scripts together, as Slide.scripts holds them.
    expect(chartScriptGuarded(`${TWO_CHARTS_JS}\n${UNGUARDED_JS}`, 'revenueChart')).toBe(true);
    expect(chartScriptGuarded(`${TWO_CHARTS_JS}\n${UNGUARDED_JS}`, 'x')).toBe(false);
  });

  it('true when no script references the id, even one that is only part of a longer string (brief Step 1, S9)', () => {
    for (const scripts of ['', TWO_CHARTS_JS, UNGUARDED_JS, GOLD3_JS, GOLD6_JS]) {
      for (const id of ['nope', 'Chart', 'revenue', 'xy', 'deviceRender']) {
        expect(chartScriptGuarded(scripts, id), `${id} in ${scripts.slice(0, 30)}`).toBe(true);
      }
    }
  });

  it('a block starts only at "// Canvas: <id>" followed by whitespace or the end of the line, anywhere on it: x is not xy (S9, C14)', () => {
    const xyFirst = lines(
      '// Canvas: xy',
      "new Chart(document.getElementById('xy').getContext('2d'), {});",
      '// Canvas: x',
      "const a = document.getElementById('x');",
      'if (a) { new Chart(a, {}); }',
    );
    expect(chartScriptGuarded(xyFirst, 'x')).toBe(true);
    expect(chartScriptGuarded(xyFirst, 'xy')).toBe(false);
    expect(chartScriptGuarded(xyFirst.replace(/\n/g, '\r\n'), 'x')).toBe(true);
    expect(chartScriptGuarded(xyFirst.replace(/\n/g, '\r\n'), 'xy')).toBe(false);
    const xFirst = lines(
      '// Canvas: x',
      "new Chart(document.getElementById('x').getContext('2d'), {});",
      '// Canvas: xy',
      "const b = document.getElementById('xy');",
      'if (b) { new Chart(b, {}); }',
    );
    expect(chartScriptGuarded(xFirst, 'x')).toBe(false);
    expect(chartScriptGuarded(xFirst, 'xy')).toBe(true);
    // Text after a space still starts the block; a dash does not.
    expect(chartScriptGuarded(lines('// Canvas: x (weekly users)', "const a = document.getElementById('x');", 'if (a) { new Chart(a, {}); }'), 'x')).toBe(true);
    expect(chartScriptGuarded(lines('// Canvas: x-old', "const a = document.getElementById('x');", 'if (a) { new Chart(a, {}); }'), 'x')).toBe(false);
    // Indented inside a wrapper (the gold shape), with no space after the colon.
    expect(chartScriptGuarded(lines('(function() {', '          //Canvas:x', "const a = document.getElementById('x');", 'if (a) { new Chart(a, {}); }', '        })();'), 'x')).toBe(true);
    // The id is matched literally: a.b's block is not aXb's.
    const dotted = lines(
      '// Canvas: aXb',
      "new Chart(document.getElementById('aXb').getContext('2d'), {});",
      '// Canvas: a.b',
      "const c = document.getElementById('a.b');",
      'if (c) { new Chart(c, {}); }',
    );
    expect(chartScriptGuarded(dotted, 'a.b')).toBe(true);
    expect(chartScriptGuarded(dotted, 'aXb')).toBe(false);
  });

  it('a reference outside the block, or no block at all, gives false (S9)', () => {
    expect(chartScriptGuarded(lines("const early = document.getElementById('x');", '// Canvas: x', 'if (early) { new Chart(early, {}); }'), 'x')).toBe(false);
    expect(
      chartScriptGuarded(
        lines(
          '// Canvas: x',
          "const a = document.getElementById('x');",
          'if (a) { new Chart(a, {}); }',
          '// Canvas: y',
          "const b = document.getElementById('y');",
          'if (b) { new Chart(b, {}); }',
          "document.querySelector('#x').style.opacity = '1';",
        ),
        'x',
      ),
    ).toBe(false);
    expect(chartScriptGuarded(lines("const a = document.getElementById('x');", 'if (a) { new Chart(a, {}); }'), 'x')).toBe(false);
    expect(chartScriptGuarded("const ids = ['x'];", 'x')).toBe(false);
  });

  it('the block ends at the next "// Canvas:" line: an if in the next block does not guard this id (S9)', () => {
    const split = lines('// Canvas: x', "const a = document.getElementById('x');", '// Canvas: y', 'if (a) { new Chart(a, {}); }');
    expect(chartScriptGuarded(split, 'x')).toBe(false);
    // The same lines with no second comment are one block, and guarded.
    expect(chartScriptGuarded(lines('// Canvas: x', "const a = document.getElementById('x');", 'if (a) { new Chart(a, {}); }'), 'x')).toBe(true);
  });

  it('guarded by an if on the variable before the block\'s first new Chart: const, let or var; any quotes; #id; spaces in the if (S9)', () => {
    const block = (decl: string, test: string) => lines('// Canvas: x', decl, `${test} { new Chart(a, {}); }`);
    expect(chartScriptGuarded(block("const a = document.getElementById('x');", 'if (a)'), 'x')).toBe(true);
    expect(chartScriptGuarded(block('let a = document.getElementById("x");', 'if ( a )'), 'x')).toBe(true);
    expect(chartScriptGuarded(block('var a = document.querySelector(`#x`);', 'if (a && window.Chart)'), 'x')).toBe(true);
    expect(chartScriptGuarded(block("const a = document.querySelector('#x');", 'if (a)'), 'x')).toBe(true);
    // A block with no new Chart: the if must come before the block's end.
    expect(chartScriptGuarded(lines('// Canvas: x', "const a = document.getElementById('x');", 'if (a) { a.width = 10; }'), 'x')).toBe(true);
  });

  it('if (!v), an if on another name, an if after new Chart or before the lookup, or a second bare reference does not guard (S9)', () => {
    expect(chartScriptGuarded(lines('// Canvas: x', "const a = document.getElementById('x');", "if (!a) console.log('missing');", 'new Chart(a, {});'), 'x')).toBe(false);
    expect(chartScriptGuarded(lines('// Canvas: x', "const a = document.getElementById('x');", 'if (ab) { new Chart(a, {}); }'), 'x')).toBe(false);
    expect(chartScriptGuarded(lines('// Canvas: x', "const a = document.getElementById('x');", 'new Chart(a, {});', 'if (a) { a.width = 1; }'), 'x')).toBe(false);
    expect(chartScriptGuarded(lines('// Canvas: x', 'if (a) {}', "const a = document.getElementById('x');", 'new Chart(a, {});'), 'x')).toBe(false);
    expect(
      chartScriptGuarded(
        lines('// Canvas: x', "const a = document.getElementById('x');", 'if (a) { new Chart(a, {}); }', "document.getElementById('x').style.border = '0';"),
        'x',
      ),
    ).toBe(false);
  });

  it('a lookup that is chained before its variable is tested is not guarded: it throws first (S9 "when in doubt, false"; see the report)', () => {
    expect(chartScriptGuarded(lines('// Canvas: x', "const ctx = document.getElementById('x').getContext('2d');", 'if (ctx) { new Chart(ctx, {}); }'), 'x')).toBe(false);
  });

  it('a lookup followed directly by ?. guards itself (S9)', () => {
    expect(chartScriptGuarded(lines('// Canvas: x', "new Chart(document.getElementById('x')?.getContext('2d'), {});"), 'x')).toBe(true);
    expect(chartScriptGuarded(lines('// Canvas: x', "const ctx = document.querySelector('#x')?.getContext('2d');", 'new Chart(ctx, {});'), 'x')).toBe(true);
    expect(
      chartScriptGuarded(lines('(function() {', '          // Canvas: x', 'new Chart(document.getElementById("x")?.getContext("2d"), {});', '        })();'), 'x'),
    ).toBe(true);
    // Without the ?. the same call is unguarded.
    expect(chartScriptGuarded(lines('// Canvas: x', "new Chart(document.getElementById('x').getContext('2d'), {});"), 'x')).toBe(false);
  });

  it('only an element lookup (getElementById, querySelector) counts: the id passed to any other call is not guarded, even when its result is tested or ?.-chained (S9, S9a)', () => {
    // A helper can look the canvas up and chain on it out of sight, so the block cannot show it is guarded.
    expect(chartScriptGuarded(lines('// Canvas: x', "const c = makeChart('x');", 'if (c) { c.update(); }'), 'x')).toBe(false);
    expect(chartScriptGuarded(lines('// Canvas: x', "const ctx = ctxFor('x');", 'if (ctx) { new Chart(ctx, {}); }'), 'x')).toBe(false);
    expect(chartScriptGuarded(lines('// Canvas: x', "drawInto('x')?.update();"), 'x')).toBe(false);
    expect(chartScriptGuarded(lines('// Canvas: x', "const a = document.querySelectorAll('#x');", 'if (a) { new Chart(a[0], {}); }'), 'x')).toBe(false);
    // A lookup on any receiver is a lookup.
    expect(chartScriptGuarded(lines('// Canvas: x', "const a = root.querySelector('#x');", 'if (a) { new Chart(a, {}); }'), 'x')).toBe(true);
    expect(chartScriptGuarded(lines('// Canvas: x', "new Chart(slideEl.querySelector('#x')?.getContext('2d'), {});"), 'x')).toBe(true);
    expect(chartScriptGuarded(lines('// Canvas: x', "const a = getElementById('x');", 'if (a) { new Chart(a, {}); }'), 'x')).toBe(true);
  });

  it('only a plain test of the variable guards: if (v) or if (v && …); a member read, a comparison, || or ?: does not (S9)', () => {
    const block = (test: string) => lines('// Canvas: x', "const a = document.getElementById('x');", `${test} { new Chart(a, {}); }`);
    // These throw on a missing canvas, or enter the branch anyway.
    expect(chartScriptGuarded(block('if (a.getContext)'), 'x')).toBe(false);
    expect(chartScriptGuarded(block('if (a === null)'), 'x')).toBe(false);
    expect(chartScriptGuarded(block('if (a || window.Chart)'), 'x')).toBe(false);
    expect(chartScriptGuarded(block('if (a ? 1 : 0)'), 'x')).toBe(false);
    // These skip the chart when the canvas is gone.
    expect(chartScriptGuarded(block('if (a)'), 'x')).toBe(true);
    expect(chartScriptGuarded(block('if ( a )'), 'x')).toBe(true);
    expect(chartScriptGuarded(block('if (a && window.Chart)'), 'x')).toBe(true);
  });
});

// ── holdsChart (Task 9, B9) ───────────────────────────────────────────────────
//
// The selection bar disables Duplicate when a selected element is or holds a canvas (spec §6.8).
// B9: holdsChart(html, targets) is that rule's one source: true when any target resolves (the same
// path-and-tag resolution, on the same body parse) to an element that is a canvas or holds one;
// a target that resolves to nothing is ignored. It must agree with duplicateElements' own refusal.

describe('holdsChart: whether a selection is or holds a chart canvas (Task 9, B9)', () => {
  it('true for a canvas, a box holding one at any depth, or a set with one in it; false for anything else', () => {
    expect(holdsChart(TWO_CHARTS, [refIn(TWO_CHARTS, 'canvas', 0)])).toBe(true);
    expect(holdsChart(TWO_CHARTS, [refIn(TWO_CHARTS, 'canvas', 1)])).toBe(true);
    expect(holdsChart(TWO_CHARTS, [refIn(TWO_CHARTS, '.tc-chart', 1)])).toBe(true);
    expect(holdsChart(TWO_CHARTS, [refIn(TWO_CHARTS, '.tc-panel', 0)])).toBe(true);
    expect(holdsChart(TWO_CHARTS, [refIn(TWO_CHARTS, '.tc-grid')])).toBe(true);
    expect(holdsChart(TWO_CHARTS, [refIn(TWO_CHARTS, '.tc-label', 0), refIn(TWO_CHARTS, '.tc-chart', 0)])).toBe(true);
    expect(holdsChart(TWO_CHARTS, [refIn(TWO_CHARTS, '.tc-chart', 0), refIn(TWO_CHARTS, '.tc-label', 1)])).toBe(true);
    expect(holdsChart(UNGUARDED, [refIn(UNGUARDED, '.uc-chart')])).toBe(true);
    expect(holdsChart(GOLD3, [refIn(GOLD3, 'div[style]')])).toBe(true);
    expect(holdsChart(GOLD3, [refIn(GOLD3, '.grid-2')])).toBe(true);
    expect(holdsChart(GOLD6, [refIn(GOLD6, 'canvas')])).toBe(true);

    expect(holdsChart(TWO_CHARTS, [refIn(TWO_CHARTS, '.tc-label', 0)])).toBe(false);
    expect(
      holdsChart(TWO_CHARTS, [refIn(TWO_CHARTS, '.tc-title'), refIn(TWO_CHARTS, '.footer-page'), refIn(TWO_CHARTS, '.tc-label', 1)]),
    ).toBe(false);
    expect(holdsChart(UNGUARDED, [refIn(UNGUARDED, '.uc-note')])).toBe(false);
    expect(holdsChart(GOLD3, [refIn(GOLD3, '.content')])).toBe(false);
    expect(holdsChart(FLOW_ROW, [refIn(FLOW_ROW, '.ad-card', 0), refIn(FLOW_ROW, '.ad-card', 2)])).toBe(false);
  });

  it('an empty set holds no chart, and a target that names nothing is ignored (a bad step, a wrong tag, the body)', () => {
    const canvas = refIn(TWO_CHARTS, 'canvas', 0);
    expect(holdsChart(TWO_CHARTS, [])).toBe(false);
    expect(holdsChart(TWO_CHARTS, [{ path: '0.2.9', tag: 'div' }])).toBe(false);
    // The canvas's path with another tag names nothing, though a canvas sits there.
    expect(holdsChart(TWO_CHARTS, [{ ...canvas, tag: 'div' }])).toBe(false);
    expect(holdsChart(TWO_CHARTS, [{ path: '0..2', tag: 'div' }])).toBe(false);
    // <body> holds every canvas, but it is never a target.
    expect(holdsChart(TWO_CHARTS, [{ path: '', tag: 'body' }])).toBe(false);
    // Ignored, not fatal: a chart beside a target that names nothing still counts.
    expect(holdsChart(TWO_CHARTS, [{ path: '0.2.9', tag: 'div' }, canvas])).toBe(true);
    expect(holdsChart(TWO_CHARTS, [canvas, { path: '0.2.9', tag: 'div' }])).toBe(true);
  });

  it('reads the slide the stage holds (unit and point annotations) the same way', () => {
    const annotated = annotateEditableUnits(TWO_CHARTS).html;
    const pointed = annotatePointables(annotated).html;
    for (const html of [annotated, pointed]) {
      expect(holdsChart(html, [refIn(TWO_CHARTS, '.tc-chart', 0)])).toBe(true);
      expect(holdsChart(html, [refIn(TWO_CHARTS, '.tc-label', 0)])).toBe(false);
    }
  });

  it.each(ALL_SLIDES)(
    '%s: for every element in turn, holdsChart agrees with whether duplicateElements refuses it as a chart (B9: one source)',
    (name, html) => {
      const m = measured();
      const els = targetsOf(html);
      expect(els.length).toBeGreaterThanOrEqual(2);
      for (const el of els) {
        const ref = refOf(el);
        const refused =
          JSON.stringify(duplicateElements(html, [{ target: ref, measured: m }])) === JSON.stringify({ refused: 'chart' });
        expect(holdsChart(html, [ref]), `${name} ${JSON.stringify(ref)}`).toBe(refused);
      }
    },
  );

  it.each([
    ['two_charts.html', TWO_CHARTS],
    ['unguarded_chart.html', UNGUARDED],
  ])("%s: for every pair of elements, holdsChart agrees with duplicateElements' chart refusal (B9)", (name, html) => {
    const m = measured();
    const refs = targetsOf(html).map(refOf);
    let charts = 0;
    for (const x of refs) {
      for (const y of refs) {
        const refused =
          JSON.stringify(duplicateElements(html, [{ target: x, measured: m }, { target: y, measured: m }])) ===
          JSON.stringify({ refused: 'chart' });
        if (refused) charts += 1;
        expect(holdsChart(html, [x, y]), `${name} ${JSON.stringify([x, y])}`).toBe(refused);
      }
    }
    // The pin has both answers to agree on.
    expect(charts).toBeGreaterThan(0);
    expect(charts).toBeLessThan(refs.length * refs.length);
  });
});
