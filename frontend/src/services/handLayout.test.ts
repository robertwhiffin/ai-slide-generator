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
  readHandStyles,
  setHandStyles,
  slideRootRef,
  stackingStyles,
  styleAttrOf,
  validateHandStyles,
  type ElementRef,
  type HandStyles,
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
