/**
 * Editing model for in-place text editing on the slide stage.
 *
 * Pure DOM work (DOMParser only, no React). Three operations:
 *   - annotateEditableUnits marks each editable unit with data-tellr-edit="<id>" and
 *     data-tellr-edit-kind="text|list". Ids are document-order indices.
 *   - mergeUnitEdit sanitises one unit's edited innerHTML and writes it into the annotated
 *     copy, keeping every annotation.
 *   - stripEditAnnotations removes the annotations, giving the HTML that is saved. That
 *     includes the pointing annotations (pointing.ts), which are never saved either.
 *
 * Every parse happens in body context (a `<body>` prefix), as the stage's own document
 * does. A bare fragment parse would hoist a leading <style> into <head> and lose it.
 */
import { HAND_MADE_ATTR } from './handLayout';
import { normaliseColor, normaliseFontSize } from './textStyle';

export const EDIT_ID_ATTR = 'data-tellr-edit';
export const EDIT_KIND_ATTR = 'data-tellr-edit-kind';
export const MAX_UNIT_HTML_LENGTH = 20_000;
/**
 * Marks a span the editor created for a text colour or size. The edit bridge only ever changes
 * a span that carries it, so styling the deck wrote is never touched, and a colour set in an
 * earlier session can still be cleared. It is saved with the slide (empty value).
 */
export const STYLE_MARKER_ATTR = 'data-tellr-style';
/**
 * Ask Tellr's pointing annotations. They are defined here, not in pointing.ts (which exports
 * them as its interface), so this module can strip and refuse them without importing
 * pointing.ts, which imports this one.
 *   - POINT_ID_ATTR marks each pointable element with its id (pointing.ts annotatePointables).
 *   - POINTED_ON_ATTR is the edit bridge's live outline on a pointed element, in the frame's DOM
 *     only.
 */
export const POINT_ID_ATTR = 'data-tellr-point';
export const POINTED_ON_ATTR = 'data-tellr-pointed-on';

export type UnitKind = 'text' | 'list';

export interface AnnotatedSlide {
  html: string;
  unitCount: number;
}

const SKIP = new Set(
  (
    'script style svg canvas img video audio iframe object embed picture math template ' +
    'noscript input textarea select button'
  ).split(' '),
);
const SKIP_SELECTOR = [...SKIP].join(',');

/** Inline tags: an element made only of these (and text) is a text unit. */
export const INLINE: ReadonlySet<string> = new Set(
  (
    'a abbr b bdi bdo br cite code data del dfn em font i ins kbd label mark q s samp ' +
    'small span strong sub sup time u var wbr'
  ).split(' '),
);

/** Tags the sanitiser keeps (attribute-free) when they do not match an original element. */
const KEPT_BARE = new Set(['b', 'strong', 'i', 'em', 'u']);

const NBSP = /\u00a0/g;

function parseBody(html: string): Document {
  return new DOMParser().parseFromString('<!DOCTYPE html><body>' + html, 'text/html');
}

function tag(el: Element): string {
  return el.localName.toLowerCase();
}

function hasText(node: Node): boolean {
  return /\S/.test(node.textContent ?? '');
}

/** Whether every element under `el` is an inline tag. */
export function isInlineOnly(el: Element): boolean {
  return Array.from(el.children).every((child) => INLINE.has(tag(child)) && isInlineOnly(child));
}

function isListUnit(el: Element): boolean {
  const name = tag(el);
  if (name !== 'ul' && name !== 'ol') return false;
  const kids = Array.from(el.children);
  return (
    kids.length > 0 &&
    kids.every((kid) => tag(kid) === 'li' && isInlineOnly(kid)) &&
    hasText(el)
  );
}

/**
 * A text box or box the user added by hand. It opens for typing even while empty, and as a
 * child of <body> on a slide with no .slide; an empty copy or a spacer does not.
 */
function isHandMadeUnit(el: Element): boolean {
  const kind = el.getAttribute(HAND_MADE_ATTR);
  return (kind === 'text' || kind === 'box') && !SKIP.has(tag(el)) && isInlineOnly(el);
}

function isTextUnit(el: Element, body: HTMLElement): boolean {
  const name = tag(el);
  if (isHandMadeUnit(el)) return true;
  return (
    !INLINE.has(name) &&
    !SKIP.has(name) &&
    name !== 'ul' &&
    name !== 'ol' &&
    el.parentElement !== body &&
    !el.classList.contains('slide') &&
    isInlineOnly(el) &&
    hasText(el)
  );
}

/** Removes the pointing annotations from every element under `root`. */
export function removePointAnnotations(root: ParentNode): void {
  root.querySelectorAll(`[${POINT_ID_ATTR}],[${POINTED_ON_ATTR}]`).forEach((el) => {
    el.removeAttribute(POINT_ID_ATTR);
    el.removeAttribute(POINTED_ON_ATTR);
  });
}

function removeAnnotations(root: ParentNode): void {
  root.querySelectorAll(`[${EDIT_ID_ATTR}],[${EDIT_KIND_ATTR}]`).forEach((el) => {
    el.removeAttribute(EDIT_ID_ATTR);
    el.removeAttribute(EDIT_KIND_ATTR);
  });
  removePointAnnotations(root);
}

/** The innerHTML `el` would have with no pointing annotations, without changing `el`. */
function innerHtmlWithoutPoints(el: Element): string {
  const copy = el.cloneNode(true) as Element;
  removePointAnnotations(copy);
  return copy.innerHTML;
}

export function annotateEditableUnits(html: string): AnnotatedSlide {
  const doc = parseBody(html);
  const body = doc.body;
  removeAnnotations(body);
  let count = 0;
  for (const el of Array.from(body.querySelectorAll('*'))) {
    const parent = el.parentElement;
    if (parent?.closest(SKIP_SELECTOR) || parent?.closest(`[${EDIT_ID_ATTR}]`)) continue;
    const kind: UnitKind | null = isListUnit(el)
      ? 'list'
      : isTextUnit(el, body)
        ? 'text'
        : null;
    if (!kind) continue;
    el.setAttribute(EDIT_ID_ATTR, String(count++));
    el.setAttribute(EDIT_KIND_ATTR, kind);
  }
  return { html: body.innerHTML, unitCount: count };
}

export function stripEditAnnotations(annotatedHtml: string): string {
  const doc = parseBody(annotatedHtml);
  removeAnnotations(doc.body);
  return doc.body.innerHTML;
}

// ── sanitiser ────────────────────────────────────────────────────────────────

/**
 * Lower-case tag plus the sorted `name=value` attribute pairs. The point annotations are left
 * out: a kept element loses them anyway (isForbiddenAttr), so after one commit the base no longer
 * carries them while the live frame still does, and they must not decide what is kept.
 */
function signature(el: Element): string {
  const attrs = Array.from(el.attributes)
    .filter((a) => !a.name.startsWith(POINT_ID_ATTR))
    .map((a) => `${a.name}=${a.value}`)
    .sort();
  return `${tag(el)}|${attrs.join('|')}`;
}

/**
 * Attributes an edited element never keeps: the edit and point annotations (every
 * data-tellr-point* name, the server's data-tellr-pointed mark included) and contenteditable.
 */
function isForbiddenAttr(name: string): boolean {
  return name.startsWith(EDIT_ID_ATTR) || name.startsWith(POINT_ID_ATTR) || name === 'contenteditable';
}

interface Ctx {
  doc: Document;
  /** Signatures of the elements inside the original unit. */
  known: Set<string>;
}

function isBlock(name: string): boolean {
  return name === 'div' || name === 'p';
}

/** Shallow copy of an element that matches an original one, minus edit-control attributes. */
function cloneKept(el: Element, ctx: Ctx): Element {
  const copy = ctx.doc.importNode(el, false) as Element;
  for (const attr of Array.from(copy.attributes)) {
    if (isForbiddenAttr(attr.name)) copy.removeAttribute(attr.name);
  }
  return copy;
}

const oneOf =
  (...allowed: string[]) =>
  (value: string): string | null =>
    allowed.includes(value) ? value : null;

/**
 * The declarations a styled span may carry, each with the function that returns its canonical
 * value (or null when the value is not allowed), in canonical order.
 *   - Mark resets: un-bolding a word in a heading the deck's CSS makes bold gives `<span
 *     style="font-weight: normal;">` (spec §6.6 lets the allow-list grow for this), and the same
 *     for italic and underline.
 *   - Text colour and font size from the format bar, checked by textStyle.ts: literal colours
 *     only, written back as hex, and px sizes in range.
 */
const SPAN_STYLES: ReadonlyArray<readonly [string, (value: string) => string | null]> = [
  ['font-weight', oneOf('normal', '400')],
  ['font-style', oneOf('normal')],
  ['text-decoration', oneOf('none')],
  ['text-decoration-line', oneOf('none')],
  ['color', normaliseColor],
  ['font-size', normaliseFontSize],
];

/**
 * The canonical style of a span whose attributes are a `style` made solely of allowed
 * declarations, each named once, and at most the editor's empty marker (STYLE_MARKER_ATTR), or
 * null for any other element. Written from the canonical values, never copied.
 */
function allowedSpanStyle(el: Element): string | null {
  if (tag(el) !== 'span') return null;
  for (const name of el.getAttributeNames()) {
    if (name === 'style') continue;
    if (name === STYLE_MARKER_ATTR && el.getAttribute(name) === '') continue;
    return null;
  }
  const style = el.getAttribute('style');
  if (style === null) return null;
  const found = new Map<string, string>();
  for (const decl of style.split(';')) {
    if (!/\S/.test(decl)) continue;
    const colon = decl.indexOf(':');
    if (colon < 0) return null;
    const name = decl.slice(0, colon).trim().toLowerCase();
    const canonical = SPAN_STYLES.find(([n]) => n === name)?.[1](decl.slice(colon + 1).trim().toLowerCase());
    if (!canonical || found.has(name)) return null;
    found.set(name, canonical);
  }
  if (found.size === 0) return null;
  return SPAN_STYLES.filter(([n]) => found.has(n))
    .map(([n]) => `${n}: ${found.get(n)};`)
    .join(' ');
}

/** The element to emit for `el` when it is kept, or null when it is unwrapped or dropped. */
function keptCopy(el: Element, ctx: Ctx): Element | null {
  if (ctx.known.has(signature(el))) return cloneKept(el, ctx);
  const name = tag(el);
  const reset = allowedSpanStyle(el);
  if (reset !== null) {
    const span = ctx.doc.createElement('span');
    if (el.hasAttribute(STYLE_MARKER_ATTR)) span.setAttribute(STYLE_MARKER_ATTR, '');
    span.setAttribute('style', reset);
    return span;
  }
  return KEPT_BARE.has(name) ? ctx.doc.createElement(name) : null;
}

interface InlineState {
  out: Node[];
  pendingBreak: boolean;
}

/** Push `node`, first emitting the <br> owed from an unwrapped block. */
function emit(st: InlineState, ctx: Ctx, node: Node): void {
  if (st.pendingBreak) {
    st.out.push(ctx.doc.createElement('br'));
    st.pendingBreak = false;
  }
  st.out.push(node);
}

function inlineInto(nodes: Iterable<Node>, st: InlineState, ctx: Ctx): void {
  for (const node of Array.from(nodes)) {
    if (node.nodeType === Node.TEXT_NODE) {
      emit(st, ctx, ctx.doc.createTextNode(node.nodeValue ?? ''));
    } else if (node.nodeType === Node.COMMENT_NODE) {
      emit(st, ctx, ctx.doc.createComment(node.nodeValue ?? ''));
    } else if (node.nodeType === Node.ELEMENT_NODE) {
      const el = node as Element;
      const name = tag(el);
      if (SKIP.has(name)) continue;
      const kept = keptCopy(el, ctx);
      if (kept) {
        sanitiseInline(el.childNodes, ctx).forEach((n) => kept.appendChild(n));
        emit(st, ctx, kept);
      } else if (name === 'br') {
        emit(st, ctx, ctx.doc.createElement('br'));
      } else if (isBlock(name)) {
        st.pendingBreak = st.pendingBreak || st.out.length > 0;
        const before = st.out.length;
        inlineInto(el.childNodes, st, ctx);
        if (st.out.length > before) st.pendingBreak = true;
      } else {
        inlineInto(el.childNodes, st, ctx);
      }
    }
  }
}

function sanitiseInline(nodes: Iterable<Node>, ctx: Ctx): Node[] {
  const st: InlineState = { out: [], pendingBreak: false };
  inlineInto(nodes, st, ctx);
  return st.out;
}

interface ListState {
  out: Node[];
  /** Loose content waiting to be wrapped in a new <li>. */
  run: Node[];
  runHasContent: boolean;
}

function flushRun(st: ListState, ctx: Ctx): void {
  if (st.runHasContent) {
    const li = ctx.doc.createElement('li');
    st.run.forEach((n) => li.appendChild(n));
    if (hasText(li)) st.out.push(li);
  }
  st.run = [];
  st.runHasContent = false;
}

/** `keepEmpty` keeps an li with no text: a spacer, which holds the place of a deleted bullet. */
function pushLi(st: ListState, ctx: Ctx, li: Element, children: Iterable<Node>, keepEmpty = false): void {
  flushRun(st, ctx);
  sanitiseInline(children, ctx).forEach((n) => li.appendChild(n));
  if (keepEmpty || hasText(li)) st.out.push(li);
}

/** Whitespace and comments (inert) stay top-level unless they trail loose content. */
function addLoose(st: ListState, node: Node, inert: boolean): void {
  if (inert && !st.runHasContent) {
    st.out.push(node);
    return;
  }
  st.run.push(node);
  if (!inert) st.runHasContent = true;
}

function listInto(nodes: Iterable<Node>, st: ListState, ctx: Ctx): void {
  for (const node of Array.from(nodes)) {
    if (node.nodeType === Node.TEXT_NODE) {
      const text = node.nodeValue ?? '';
      addLoose(st, ctx.doc.createTextNode(text), !/\S/.test(text));
    } else if (node.nodeType === Node.COMMENT_NODE) {
      addLoose(st, ctx.doc.createComment(node.nodeValue ?? ''), true);
    } else if (node.nodeType === Node.ELEMENT_NODE) {
      const el = node as Element;
      const name = tag(el);
      if (SKIP.has(name)) continue;
      if (name === 'li') {
        // Only an li that matched an original keeps its marker, so a spacer can be kept but a
        // text edit can never introduce one.
        const matched = ctx.known.has(signature(el));
        const li = matched ? cloneKept(el, ctx) : ctx.doc.createElement('li');
        pushLi(st, ctx, li, el.childNodes, matched && el.getAttribute(HAND_MADE_ATTR) === 'spacer');
      } else if (isBlock(name)) {
        pushLi(st, ctx, ctx.doc.createElement('li'), el.childNodes);
      } else if (name === 'br') {
        flushRun(st, ctx);
      } else {
        const kept = keptCopy(el, ctx);
        if (kept) {
          sanitiseInline(el.childNodes, ctx).forEach((n) => kept.appendChild(n));
          addLoose(st, kept, false);
        } else {
          listInto(el.childNodes, st, ctx);
        }
      }
    }
  }
}

function sanitiseList(nodes: Iterable<Node>, ctx: Ctx): Node[] {
  const st: ListState = { out: [], run: [], runHasContent: false };
  listInto(nodes, st, ctx);
  flushRun(st, ctx);
  return st.out;
}

function replaceNbsp(root: Element): void {
  const walker = root.ownerDocument.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  for (let n = walker.nextNode(); n; n = walker.nextNode()) {
    n.nodeValue = (n.nodeValue ?? '').replace(NBSP, ' ');
  }
}

export function mergeUnitEdit(
  annotatedHtml: string,
  id: string,
  editedInnerHtml: string,
): { html: string; changed: boolean } | null {
  if (editedInnerHtml.length > MAX_UNIT_HTML_LENGTH) return null;
  const doc = parseBody(annotatedHtml);
  const unit = Array.from(doc.body.querySelectorAll(`[${EDIT_ID_ATTR}]`)).find(
    (el) => el.getAttribute(EDIT_ID_ATTR) === id,
  );
  if (!unit) return null;

  const ctx: Ctx = {
    doc,
    known: new Set(Array.from(unit.querySelectorAll('*')).map(signature)),
  };
  const keepNbsp = (unit.textContent ?? '').includes('\u00a0');
  const edited = parseBody(editedInnerHtml).body.childNodes;
  const nodes =
    unit.getAttribute(EDIT_KIND_ATTR) === 'list'
      ? sanitiseList(edited, ctx)
      : sanitiseInline(edited, ctx);

  // The kept elements lose their point annotations (isForbiddenAttr), so a merge that differs
  // from the unit only in those is no change.
  const before = innerHtmlWithoutPoints(unit);
  unit.replaceChildren(...nodes);
  if (!keepNbsp) replaceNbsp(unit);
  if (unit.innerHTML === before) return { html: annotatedHtml, changed: false };
  return { html: doc.body.innerHTML, changed: true };
}
