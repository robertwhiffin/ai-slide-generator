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
import { normaliseColor } from './textStyle';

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
  const x = px(parts[0], -1280, 1280);
  const y = px(parts[1], -720, 720);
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

  return body.innerHTML;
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
