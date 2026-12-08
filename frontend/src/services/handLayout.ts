/**
 * Hand layout model for the slide stage: what a move, resize, fill, border or front/back change
 * writes into a slide's stored HTML, and how those hand edits are marked there.
 *
 * Pure DOM work (DOMParser only, no React), like inlineEdit.ts and pointing.ts. The frame tells
 * the stage which element changed and the new values, never the HTML to store; the stage
 * re-derives the saved HTML from the stored slide with these functions.
 *   - validateHandStyles checks and canonicalises the values a frame message carries.
 *   - setHandStyles writes them into one element's inline style and keeps its marker in step.
 *   - readHandStyles and styleAttrOf read an element's hand properties and its whole style.
 *   - slideRootRef and stackingStyles give the changes that bring elements to the front or send
 *     them to the back.
 *
 * Two markers are saved with the slide, so a hand edit can be told from the deck's own (spec
 * §7): data-tellr-hand lists the inline properties the user set on an element, and
 * data-tellr-hand-made marks an element the user made (its whole subtree is the user's).
 * stripEditAnnotations keeps both.
 *
 * Elements are named as Ask Tellr names them (pointing.ts): a dot-joined path of 0-based
 * element-child indices from <body>, plus the lower-case tag. Annotations add attributes, never
 * elements, so one ref addresses the same element on the stored, edit-annotated and
 * point-annotated variants. Every parse happens in body context, as the stage's document does:
 * a bare fragment parse would hoist a leading <style> into <head> and lose it.
 *
 * Styles are edited as text, never through the CSSOM. el.style reserialises every declaration
 * (jsdom writes flex:none as "0 0 auto" and #ff0000 as "rgb(255, 0, 0)", Chrome differently
 * again), and the deck's own declarations must stay byte for byte. The Python mirror applies the
 * same text rules, so both sides write the same attribute.
 *
 * This module imports nothing but textStyle.ts: the layout bridge interpolates HAND_PROPERTIES
 * when slideDocument.ts loads, so importing slideDocument.ts here would make a cycle.
 */
import type { SelectionRect } from './editBridgeProtocol';
import { deckSwatches, normaliseColor, parseColor } from './textStyle';

/** Lists the inline-style properties the user set on an element, space-separated. Saved. */
export const HAND_ATTR = 'data-tellr-hand';
/** Marks an element the user made; its value is a HandMadeKind. Saved. */
export const HAND_MADE_ATTR = 'data-tellr-hand-made';
/** How a finding about a hand edit starts. Mirrored in Python (HAND_EDIT_PREFIX). */
export const HAND_EDIT_PREFIX = 'Hand edit: ';

/** What a hand-made element is. A spacer holds a deleted element's place in the flow. */
export type HandMadeKind = 'text' | 'box' | 'copy' | 'spacer';

export type HandProperty =
  | 'translate'
  | 'width'
  | 'height'
  | 'margin-right'
  | 'margin-bottom'
  | 'flex'
  | 'max-width'
  | 'background-color'
  | 'border-color'
  | 'border-width'
  | 'border-style'
  | 'position'
  | 'left'
  | 'top'
  | 'z-index'
  | 'isolation';

/**
 * Every property a hand edit may set, in the order setHandStyles writes them. One literal array
 * of string literals, because the Python mirror's conformance test reads it with a regex.
 */
export const HAND_PROPERTIES: readonly HandProperty[] = [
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
];

/** Hand property values. `null` removes the property. */
export type HandStyles = Partial<Record<HandProperty, string | null>>;

/** Ask Tellr's addressing (pointing.ts), the same on every annotation variant of a slide. */
export interface ElementRef {
  path: string;
  tag: string;
}

// ── values ────────────────────────────────────────────────────────────────────

/** A px number: unit required, no sign but `-`, no exponent, no leading `.`. */
const PX_RE = /^(-?\d+(?:\.\d+)?)px$/i;
const INTEGER_RE = /^-?\d+$/;
/** HTML's ASCII whitespace, which separates the names in a marker. */
const MARKER_SEPARATOR_RE = /[\t\n\f\r ]+/;

/** validateHandStyles' range for each axis of a hand translate: [-x, x] and [-y, y] px. */
export const TRANSLATE_LIMIT = { x: 1280, y: 720 } as const;
const Z_INDEX_MIN = -1000;
const Z_INDEX_MAX = 1000;

/** CSS keywords and property names are ASCII case-insensitive; toLowerCase folds more than that. */
function asciiLower(s: string): string {
  return s.replace(/[A-Z]/g, (c) => String.fromCharCode(c.charCodeAt(0) + 32));
}

/** A px value rounded to an integer and in [min, max] after rounding, as "<n>px", else null. */
function px(value: string, min: number, max: number): string | null {
  const m = PX_RE.exec(value);
  if (!m) return null;
  // Math.round(-0.4) is -0, which `${}` writes as "0" anyway; + 0 makes it plain.
  const n = Math.round(Number(m[1])) + 0;
  return n >= min && n <= max ? `${n}px` : null;
}

function keyword(value: string, allowed: readonly string[]): string | null {
  const v = asciiLower(value);
  return allowed.includes(v) ? v : null;
}

function color(value: string): string | null {
  return asciiLower(value) === 'transparent' ? 'transparent' : normaliseColor(value);
}

/** Two px offsets, x then y, separated by whitespace. */
function translate(value: string): string | null {
  const parts = value.split(/\s+/);
  if (parts.length !== 2) return null;
  const x = px(parts[0], -TRANSLATE_LIMIT.x, TRANSLATE_LIMIT.x);
  const y = px(parts[1], -TRANSLATE_LIMIT.y, TRANSLATE_LIMIT.y);
  return x !== null && y !== null ? `${x} ${y}` : null;
}

function zIndex(value: string): string | null {
  if (!INTEGER_RE.test(value)) return null;
  const n = Number(value) + 0;
  return n >= Z_INDEX_MIN && n <= Z_INDEX_MAX ? String(n) : null;
}

/** Each property's rule: the canonical value for a trimmed input, or null to reject it. */
const CANONICAL: Record<HandProperty, (value: string) => string | null> = {
  translate,
  width: (v) => px(v, 1, 1280),
  height: (v) => px(v, 1, 720),
  'margin-right': (v) => px(v, -1280, 1280),
  'margin-bottom': (v) => px(v, -1280, 1280),
  flex: (v) => keyword(v, ['none']),
  'max-width': (v) => keyword(v, ['none']),
  'background-color': color,
  'border-color': color,
  'border-width': (v) => px(v, 0, 20),
  'border-style': (v) => keyword(v, ['solid', 'none']),
  position: (v) => keyword(v, ['relative', 'absolute']),
  left: (v) => px(v, -1280, 1280),
  top: (v) => px(v, -1280, 1280),
  'z-index': zIndex,
  isolation: (v) => keyword(v, ['isolate']),
};

function isHandProperty(name: string): name is HandProperty {
  return (HAND_PROPERTIES as readonly string[]).includes(name);
}

/**
 * The hand styles a frame message carries, as a fresh object of canonical values (px rounded,
 * keywords lower-case, colours as lower-case hex), or null when anything in it is not allowed:
 * a key that is not a hand property, a value that is neither a string nor null, or a value out
 * of its property's rule. One bad entry rejects the whole message. `{}` is valid.
 */
export function validateHandStyles(styles: unknown): HandStyles | null {
  if (typeof styles !== 'object' || styles === null || Array.isArray(styles)) return null;
  const out: HandStyles = {};
  for (const key of Object.keys(styles)) {
    if (!isHandProperty(key)) return null;
    const value: unknown = (styles as Record<string, unknown>)[key];
    if (value === null) {
      out[key] = null;
      continue;
    }
    if (typeof value !== 'string') return null;
    const canonical = CANONICAL[key](value.trim());
    if (canonical === null) return null;
    out[key] = canonical;
  }
  return out;
}

// ── the slide and its elements ────────────────────────────────────────────────

function parseBody(html: string): HTMLElement {
  return new DOMParser().parseFromString('<!DOCTYPE html><body>' + html, 'text/html').body;
}

function tagOf(el: Element): string {
  return el.localName.toLowerCase();
}

/** The ref of `el` (an element under `body`, or `body` itself). */
function refOf(el: Element, body: HTMLElement): ElementRef {
  const steps: number[] = [];
  for (let cur = el; cur !== body; ) {
    const parent = cur.parentElement!;
    steps.unshift(Array.prototype.indexOf.call(parent.children, cur));
    cur = parent;
  }
  return { path: steps.join('.'), tag: tagOf(el) };
}

/**
 * The element `ref` names, or null when a step is not digits, an index is out of range or the
 * tag differs, as pointing.ts and the server resolve a path. The body is never a target (the
 * path '' fails the digits check): its own attributes are not part of the stored HTML, which is
 * body.innerHTML.
 */
function resolveRef(body: HTMLElement, ref: ElementRef): Element | null {
  let cur: Element = body;
  for (const step of ref.path.split('.')) {
    if (!/^[0-9]+$/.test(step)) return null;
    const next = cur.children.item(Number(step));
    if (!next) return null;
    cur = next;
  }
  return tagOf(cur) === ref.tag ? cur : null;
}

/** findSlideRoot's rule (slideDocument.ts): the first .slide, walked up to the child of <body>. */
function slideRootOf(body: HTMLElement): Element {
  const slide = body.querySelector('.slide');
  if (!slide) return body;
  let el: Element = slide;
  while (el.parentElement !== body) el = el.parentElement!;
  return el;
}

// ── style text ────────────────────────────────────────────────────────────────

/**
 * A style attribute's declarations, each trimmed, empty pieces dropped. A `;` inside
 * parentheses or a quoted string does not split, so url(data:…;base64,…) and
 * font-family:"A;B" stay whole.
 */
function splitDeclarations(style: string): string[] {
  const pieces: string[] = [];
  let start = 0;
  let depth = 0;
  let quote: string | null = null;
  for (let i = 0; i < style.length; i++) {
    const ch = style[i];
    if (quote !== null) {
      if (ch === quote) quote = null;
    } else if (ch === '"' || ch === "'") quote = ch;
    else if (ch === '(') depth += 1;
    else if (ch === ')') depth = Math.max(0, depth - 1);
    else if (ch === ';' && depth === 0) {
      pieces.push(style.slice(start, i));
      start = i + 1;
    }
  }
  pieces.push(style.slice(start));
  return pieces.map((d) => d.trim()).filter((d) => d !== '');
}

/** The declaration's property name, lower-case (the whole text when it has no colon). */
function propertyOf(declaration: string): string {
  const colon = declaration.indexOf(':');
  return asciiLower((colon < 0 ? declaration : declaration.slice(0, colon)).trim());
}

function valueOf(declaration: string): string {
  const colon = declaration.indexOf(':');
  return colon < 0 ? '' : declaration.slice(colon + 1).trim();
}

function markerNames(el: Element): Set<string> {
  return new Set((el.getAttribute(HAND_ATTR) ?? '').split(MARKER_SEPARATOR_RE));
}

/** The values of the properties the element's marker lists and its inline style declares. */
function markedStyles(el: Element): HandStyles {
  const listed = markerNames(el);
  const declarations = splitDeclarations(el.getAttribute('style') ?? '');
  const out: HandStyles = {};
  for (const name of HAND_PROPERTIES) {
    if (!listed.has(name)) continue;
    // The last declaration wins, as in the cascade.
    for (const d of declarations) if (propertyOf(d) === name) out[name] = valueOf(d);
  }
  return out;
}

/**
 * The slide with `styles` written into the target's inline style, or null when the styles are
 * not valid (validateHandStyles) or the target is not found.
 *
 * Every existing declaration of a key is removed, the deck's included; each non-null value is
 * then appended as `name: value`, in HAND_PROPERTIES order, so a hand longhand always follows a
 * deck shorthand and wins the cascade. The other declarations keep their text and order. The
 * marker is kept equal to the hand properties now set: names it already listed that still have
 * a declaration, plus the keys set here. A deck's own declaration of a hand property is never
 * marked. An empty style or marker removes the attribute; data-tellr-hand-made is not touched.
 *
 * The output is body.innerHTML of the same parse, so any edit or point annotations in the input
 * are still there.
 */
export function setHandStyles(html: string, target: ElementRef, styles: HandStyles): string | null {
  const valid = validateHandStyles(styles);
  if (!valid) return null;
  const body = parseBody(html);
  const el = resolveRef(body, target);
  if (!el) return null;

  applyHandStyles(el, valid);
  return body.innerHTML;
}

/**
 * Writes already canonical hand styles into `el`'s inline style text and keeps its marker in
 * step (the rules on setHandStyles). Every writer in this module goes through it, so there is
 * one format of style text.
 */
function applyHandStyles(el: Element, valid: HandStyles): void {
  const keys = new Set<string>(Object.keys(valid));
  const kept = splitDeclarations(el.getAttribute('style') ?? '').filter((d) => !keys.has(propertyOf(d)));
  const added = HAND_PROPERTIES.flatMap((name) => {
    const value = valid[name];
    return typeof value === 'string' ? [`${name}: ${value}`] : [];
  });
  const declarations = [...kept, ...added];
  if (declarations.length > 0) el.setAttribute('style', declarations.join('; '));
  else el.removeAttribute('style');

  const declared = new Set(declarations.map(propertyOf));
  const listed = markerNames(el);
  const marker = HAND_PROPERTIES.filter((name) =>
    keys.has(name) ? typeof valid[name] === 'string' : listed.has(name) && declared.has(name),
  );
  if (marker.length > 0) el.setAttribute(HAND_ATTR, marker.join(' '));
  else el.removeAttribute(HAND_ATTR);
}

/**
 * The target's hand properties: each one its marker lists that its inline style declares, with
 * the value as written. Deck declarations are left out. `{}` when the target is not found.
 */
export function readHandStyles(html: string, target: ElementRef): HandStyles {
  const el = resolveRef(parseBody(html), target);
  return el ? markedStyles(el) : {};
}

/**
 * The target's whole style attribute exactly as stored, deck and hand declarations alike: what
 * the stage hands the frame (edit-apply) to bring the live element in step with the stored one.
 * '' when it has none or is not found.
 */
export function styleAttrOf(html: string, target: ElementRef): string {
  return resolveRef(parseBody(html), target)?.getAttribute('style') ?? '';
}

/**
 * The target's data-tellr-hand marker exactly as stored: what edit-apply's `hand` carries beside
 * styleAttrOf. '' when it has none or is not found.
 */
export function handAttrOf(html: string, target: ElementRef): string {
  return resolveRef(parseBody(html), target)?.getAttribute(HAND_ATTR) ?? '';
}

/** The element findSlideRoot picks: `{ path: '', tag: 'body' }` when the slide has no .slide. */
export function slideRootRef(html: string): ElementRef {
  const body = parseBody(html);
  return refOf(slideRootOf(body), body);
}

/**
 * The hand styles that bring `targets` to the front or send them to the back, one entry per
 * target in order (a target that is not found still gets its entry).
 *
 * Every target gets the same z-index: one above every hand z-index on the slide (and at least
 * 1) for front, one below (and at most -1) for back, kept in [-1000, 1000] so it always passes
 * validateHandStyles. Only z-index values the user set count; the deck's own are not known here
 * and are left alone. A z-index needs a positioned box, so a target whose computed position
 * (`computedPosition[i]`, measured in the frame) is static also gets position: relative. Back
 * also isolates the slide root, so a negative z-index stays above the slide's own background;
 * no entry is added when the root is <body>.
 */
export function stackingStyles(
  html: string,
  targets: ElementRef[],
  to: 'front' | 'back',
  computedPosition: Array<'static' | 'relative' | 'absolute' | 'fixed' | 'sticky'>,
): Array<{ target: ElementRef; styles: HandStyles }> {
  const body = parseBody(html);
  let top = 0;
  let bottom = 0;
  for (const el of Array.from(body.querySelectorAll(`[${HAND_ATTR}]`))) {
    const hand = markedStyles(el)['z-index'];
    if (typeof hand !== 'string' || !INTEGER_RE.test(hand)) continue;
    top = Math.max(top, Number(hand));
    bottom = Math.min(bottom, Number(hand));
  }
  const z = to === 'front' ? top + 1 : bottom - 1;
  const value = String(Math.min(Z_INDEX_MAX, Math.max(Z_INDEX_MIN, z)));

  const entries = targets.map((target, i) => {
    const styles: HandStyles = { 'z-index': value };
    if (computedPosition[i] === 'static') styles.position = 'relative';
    return { target, styles };
  });
  if (to === 'back') {
    const root = slideRootOf(body);
    if (root !== body) entries.push({ target: refOf(root, body), styles: { isolation: 'isolate' } });
  }
  return entries;
}

// ── hand-made elements, copies and spacers ────────────────────────────────────

/** What the frame measured on one element: all in slide px, layout box without transforms. */
export interface Measured {
  pointId: string;
  /** getBoundingClientRect. */
  rect: SelectionRect;
  /** offsetLeft / offsetTop. */
  offset: { left: number; top: number };
  /** offsetWidth / offsetHeight. */
  size: { width: number; height: number };
  margin: { top: number; right: number; bottom: number; left: number };
  /** The computed top border. */
  border: { width: number; style: string };
  position: 'static' | 'relative' | 'absolute' | 'fixed' | 'sticky';
  /** display is not none and position is static, relative or sticky. */
  inFlow: boolean;
  /** The current computed translate. */
  translate: [number, number];
}

/** The slide root as the frame measured it: its padding box (the origin of `left`/`top`). */
export interface RootMeasured {
  rect: SelectionRect;
  positioned: boolean;
}

/** What a new element borrows from the deck so it looks like it belongs. */
export interface DeckLook {
  textClass: string | null;
  cardClass: string | null;
  line: string;
}

const NEW_TEXT_SIZE = { width: 400, height: 64 };
const NEW_BOX_SIZE = { width: 320, height: 200 };
const SLIDE_CENTRE = { x: 640, y: 360 };
const DUPLICATE_OFFSET = 16;
const FALLBACK_LINE = '#e5e7eb';
const CARD_CLASS_RE = /^(?:[a-z0-9]+-)?card$/;
const TEXT_CLASS_RE = /^(?:[a-z0-9]+-)?(?:body|text)$/;
const CLASS_SELECTOR_RE = /\.(-?[_a-zA-Z][_a-zA-Z0-9-]*)/g;

/** WCAG 2 relative luminance of a colour, alpha ignored; 0 when it does not parse. */
function luminance(value: string): number {
  const c = parseColor(value);
  if (!c) return 0;
  const lin = (v: number): number => {
    const s = v / 255;
    return s <= 0.03928 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4;
  };
  return 0.2126 * lin(c.r) + 0.7152 * lin(c.g) + 0.0722 * lin(c.b);
}

/**
 * The selector preludes of a stylesheet, in source order: the text before each `{`. Comments and
 * `@…;` statements are removed first, and declaration blocks are never scanned, so a `1.5px` or
 * `url(x.card)` inside one is not read as a class.
 */
function selectorPreludes(css: string): string[] {
  const text = css.replace(/\/\*[\s\S]*?\*\//g, '').replace(/@[^;{}]*;/g, '');
  const preludes: string[] = [];
  let start = 0;
  for (let i = 0; i < text.length; i++) {
    const ch = text[i];
    if (ch === '{') {
      preludes.push(text.slice(start, i));
      start = i + 1;
    } else if (ch === '}' || ch === ';') start = i + 1;
  }
  return preludes;
}

/**
 * The classes and line colour a new element borrows from the deck: the first card class and
 * the first body/text class its selectors name (`null` when none), and the first of the deck's
 * swatches that is a light, non-white colour (luminance in (0.8, 1)) for a border, else
 * #e5e7eb.
 */
export function deckLook(css: string, html: string): DeckLook {
  const classes = selectorPreludes(css).flatMap((p) => Array.from(p.matchAll(CLASS_SELECTOR_RE), (m) => m[1]));
  const line = deckSwatches(css, html).find((hex) => {
    const l = luminance(hex);
    return l > 0.8 && l < 1;
  });
  return {
    cardClass: classes.find((c) => CARD_CLASS_RE.test(c)) ?? null,
    textClass: classes.find((c) => TEXT_CLASS_RE.test(c)) ?? null,
    line: line ?? FALLBACK_LINE,
  };
}

/** `<n>px`, rounded and kept in [min, max]; -0 is written 0px. */
function pxIn(n: number, min: number, max: number): string {
  return `${Math.max(min, Math.min(max, Math.round(n))) + 0}px`;
}

const WIDTH = (n: number): string => pxIn(n, 1, 1280);
const HEIGHT = (n: number): string => pxIn(n, 1, 720);
const OFFSET = (n: number): string => pxIn(n, -1280, 1280);

/**
 * Gives `el` a fresh style: `kept` declarations, then `fixed` ones (written but never listed in
 * the marker, C10), then `hand` properties through applyHandStyles, which lists them. The
 * element's existing marker is the starting list, so a copy keeps its still-declared names.
 */
function writeStyle(el: Element, kept: string[], fixed: string[], hand: HandStyles): void {
  const base = [...kept, ...fixed];
  if (base.length > 0) el.setAttribute('style', base.join('; '));
  else el.removeAttribute('style');
  applyHandStyles(el, hand);
}

/**
 * The slide with a new hand-made text box or box added as the last child of the slide root,
 * centred on the slide, and its ref. `left`/`top` are measured from the root's padding box, and
 * a root that is not positioned gets a hand-marked `position: relative` so they mean that.
 * Text takes the deck's body class and the text `Text`; a box takes its card class, or, with
 * none, a white fill and a thin line. `margin: 0px` stops a class margin pushing it off centre.
 */
export function addHandElement(
  html: string,
  kind: 'text' | 'box',
  look: DeckLook,
  root: RootMeasured,
): { html: string; added: ElementRef } {
  const body = parseBody(html);
  const rootEl = slideRootOf(body);
  const size = kind === 'text' ? NEW_TEXT_SIZE : NEW_BOX_SIZE;
  const className = kind === 'text' ? look.textClass : look.cardClass;

  const el = body.ownerDocument.createElement('div');
  if (className !== null) el.setAttribute('class', className);
  el.setAttribute(HAND_MADE_ATTR, kind);
  const hand: HandStyles = { width: WIDTH(size.width), height: HEIGHT(size.height) };
  if (kind === 'box' && className === null) {
    hand['background-color'] = '#ffffff';
    hand['border-color'] = look.line;
    hand['border-width'] = '1px';
    hand['border-style'] = 'solid';
  }
  hand.position = 'absolute';
  hand.left = OFFSET(SLIDE_CENTRE.x - size.width / 2 - root.rect.x);
  hand.top = OFFSET(SLIDE_CENTRE.y - size.height / 2 - root.rect.y);
  writeStyle(el, [], ['box-sizing: border-box', 'margin: 0px'], hand);
  if (kind === 'text') el.appendChild(body.ownerDocument.createTextNode('Text'));
  rootEl.appendChild(el);

  if (!root.positioned && rootEl !== body) applyHandStyles(rootEl, { position: 'relative' });
  return { html: body.innerHTML, added: refOf(el, body) };
}

/**
 * The elements `items` name, outermost and distinct, in item order, each with the measurement of
 * the first item that named it; null when there are none, one is not found, or one is the body
 * or a direct child of it (the slide root and top-level nodes are never pointable). `all` is
 * every distinct target, inner ones included, for the refusal checks.
 */
function resolveTargets(
  body: HTMLElement,
  items: Array<{ target: ElementRef; measured: Measured }>,
): { outer: Array<{ el: Element; measured: Measured }>; all: Element[] } | null {
  const found = new Map<Element, Measured>();
  for (const item of items) {
    const el = resolveRef(body, item.target);
    if (!el || el.parentElement === body) return null;
    if (!found.has(el)) found.set(el, item.measured);
  }
  if (found.size === 0) return null;
  const all = Array.from(found.keys());
  const outer = all
    .filter((el) => !all.some((other) => other !== el && other.contains(el)))
    .map((el) => ({ el, measured: found.get(el)! }));
  return { outer, all };
}

function holdsCanvas(el: Element): boolean {
  return tagOf(el) === 'canvas' || el.querySelector('canvas') !== null;
}

/**
 * True when any target is or holds a canvas (a chart), by the rule `duplicateElements` refuses on.
 * A target that names nothing is ignored. The selection bar disables Duplicate on it.
 */
export function holdsChart(html: string, targets: readonly ElementRef[]): boolean {
  const body = parseBody(html);
  return targets.some((t) => {
    const el = resolveRef(body, t);
    return el !== null && holdsCanvas(el);
  });
}

/** Declarations of these properties never survive on a copy: it is positioned afresh. */
function isLayoutProperty(name: string): boolean {
  return (
    name === 'translate' ||
    name === 'margin' ||
    name.startsWith('margin-') ||
    ['flex', 'width', 'height', 'left', 'top', 'position', 'box-sizing'].includes(name)
  );
}

/** Removes ids and the edit and point annotations from `el` and everything under it. */
function stripCopyAttributes(el: Element): void {
  for (const node of [el, ...Array.from(el.querySelectorAll('*'))]) {
    for (const name of node.getAttributeNames()) {
      if (
        name === 'id' ||
        name === 'contenteditable' ||
        name.startsWith('data-tellr-edit') ||
        name.startsWith('data-tellr-point')
      ) {
        node.removeAttribute(name);
      }
    }
  }
}

/**
 * The slide with a copy of each target appended as the last child of the original's parent,
 * 16 px down and right of where the original sits, and the copies' refs in item order. A copy is
 * made from the stored element: ids and annotations removed, everything else (handles, the
 * descendants' hand markers) kept. It is positioned absolutely at the original's size.
 *
 * Null when `items` is empty, a target is not found, or a target is the slide root or the body.
 * A target inside another target is covered by it. `{ refused: 'chart' }` when a target is or
 * holds a canvas: a copy's chart script would not find its own canvas.
 */
export function duplicateElements(
  html: string,
  items: Array<{ target: ElementRef; measured: Measured }>,
): { html: string; copies: ElementRef[] } | { refused: 'chart' } | null {
  const body = parseBody(html);
  const targets = resolveTargets(body, items);
  if (!targets) return null;
  if (targets.all.some(holdsCanvas)) return { refused: 'chart' };

  // Every copy is cloned before any is appended, so a copy never holds another copy.
  const made = targets.outer.map(({ el, measured }) => {
    const copy = el.cloneNode(true) as Element;
    stripCopyAttributes(copy);
    const original = el.getAttribute(HAND_MADE_ATTR);
    copy.setAttribute(HAND_MADE_ATTR, original === 'text' || original === 'box' ? original : 'copy');
    const kept = splitDeclarations(copy.getAttribute('style') ?? '').filter((d) => !isLayoutProperty(propertyOf(d)));
    writeStyle(copy, kept, ['box-sizing: border-box', 'margin: 0px'], {
      width: WIDTH(measured.size.width),
      height: HEIGHT(measured.size.height),
      position: 'absolute',
      left: OFFSET(measured.offset.left + measured.translate[0] + DUPLICATE_OFFSET),
      top: OFFSET(measured.offset.top + measured.translate[1] + DUPLICATE_OFFSET),
    });
    return { parent: el.parentElement!, copy };
  });
  for (const { parent, copy } of made) parent.appendChild(copy);
  return { html: body.innerHTML, copies: made.map(({ copy }) => refOf(copy, body)) };
}

/** Attributes a spacer keeps besides `class`: they place it in a table or a numbered list. */
const SPACER_KEPT_ATTRS = ['class', 'colspan', 'rowspan', 'value'];

/** An empty stand-in for `el`, of its own tag and class, that takes up the space `measured` says. */
function spacerFor(el: Element, measured: Measured): Element {
  const spacer = el.cloneNode(false) as Element;
  for (const name of spacer.getAttributeNames()) {
    if (!SPACER_KEPT_ATTRS.includes(name)) spacer.removeAttribute(name);
  }
  spacer.setAttribute(HAND_MADE_ATTR, 'spacer');
  spacer.setAttribute('aria-hidden', 'true');
  const { top, right, bottom, left } = measured.margin;
  writeStyle(
    spacer,
    [],
    [
      'visibility: hidden',
      'box-sizing: border-box',
      `margin: ${[top, right, bottom, left].map((n) => pxIn(n, -Infinity, Infinity)).join(' ')}`,
    ],
    { width: pxIn(measured.size.width, 0, 1280), height: pxIn(measured.size.height, 0, 720), flex: 'none' },
  );
  return spacer;
}

/**
 * The slide with each target deleted. An in-flow target is replaced by an empty spacer of the
 * same tag and class that keeps its footprint, so the neighbours do not move; any other target
 * is removed. Null when `items` is empty, a target is not found, or a target is the slide root
 * or the body. A target inside another target is covered by it.
 *
 * `{ refused: 'unguarded-chart' }` when a target holds a canvas whose chart script
 * (`scripts`) would fail without it: deleting would break the other charts.
 */
export function deleteElements(
  html: string,
  items: Array<{ target: ElementRef; measured: Measured }>,
  scripts: string,
): { html: string } | { refused: 'unguarded-chart' } | null {
  const body = parseBody(html);
  const targets = resolveTargets(body, items);
  if (!targets) return null;
  for (const el of targets.all) {
    const canvases = tagOf(el) === 'canvas' ? [el] : Array.from(el.querySelectorAll('canvas'));
    if (canvases.some((c) => c.id !== '' && !chartScriptGuarded(scripts, c.id))) {
      return { refused: 'unguarded-chart' };
    }
  }
  // Every element is resolved above, so replacing or removing one never shifts another.
  for (const { el, measured } of targets.outer) {
    if (measured.inFlow) el.replaceWith(spacerFor(el, measured));
    else el.remove();
  }
  return { html: body.innerHTML };
}

function escapeRegExp(s: string): string {
  return s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

/** An element lookup, on any receiver, opened just before the id: `getElementById(` or `querySelector(`. */
const LOOKUP_OPEN_RE = /(?:^|[^\w$])(?:getElementById|querySelector)\s*\(\s*$/;

/**
 * Whether deleting the canvas `canvasId` leaves the other charts' script working. True when no
 * script names the id. Otherwise the id's block (from its `// Canvas: <id>` comment to the next
 * such comment) must be the only place that names it, and every use of the id there must be
 * guarded: a lookup followed by `?.`, or a lookup stored in a variable that an `if (<variable>`
 * tests before the block's first `new Chart`. A lookup followed by `.` throws first, so it is not
 * guarded. When in doubt the answer is false, because a wrong true breaks the other charts.
 */
export function chartScriptGuarded(scripts: string, canvasId: string): boolean {
  const id = escapeRegExp(canvasId);
  const refs = Array.from(scripts.matchAll(new RegExp(`(['"\`])#?${id}\\1`, 'g')));
  if (refs.length === 0) return true;

  const marker = new RegExp(`//\\s*Canvas:\\s*${id}(?=\\s|$)`);
  const lines = scripts.split('\n');
  const starts: number[] = [];
  let offset = 0;
  for (const line of lines) {
    starts.push(offset);
    offset += line.length + 1;
  }
  const first = lines.findIndex((line) => marker.test(line));
  if (first < 0) return false;
  const next = lines.findIndex((line, i) => i > first && /\/\/\s*Canvas:/.test(line));
  const blockStart = starts[first];
  const block = scripts.slice(blockStart, next < 0 ? scripts.length : starts[next]);
  const newChart = block.search(/\bnew\s+Chart\b/);
  const limit = newChart < 0 ? block.length : newChart;

  return refs.every((ref) => {
    const at = ref.index! - blockStart;
    if (at < 0 || at >= block.length) return false;
    const before = block.slice(0, at);
    // Only an element lookup counts: any other call taking the id may chain on the element
    // inside, out of sight.
    if (!LOOKUP_OPEN_RE.test(before)) return false;
    const after = block.slice(at + ref[0].length);
    if (/^\s*\)\s*\?\./.test(after)) return true;
    // A lookup that ends the statement and is stored: const v = document.getElementById('x')
    const stored = /(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*[\w$.]+\s*\(\s*$/.exec(before);
    if (!stored || !/^\s*\)(?!\s*[.[(?])/.test(after)) return false;
    // Only a plain test skips the chart when the canvas is gone: if (v) or if (v && …). A member
    // read throws, and a comparison, || or ?: can enter the branch anyway.
    const guard = new RegExp(`\\bif\\s*\\(\\s*${escapeRegExp(stored[1])}\\s*(?:\\)|&&)`);
    return guard.test(block.slice(at + ref[0].length, limit));
  });
}
