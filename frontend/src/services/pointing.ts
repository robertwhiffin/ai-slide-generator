/**
 * Pointing model for Ask Tellr: which elements of a slide on the stage can be pointed at, and
 * how a pointed element is described to the chat.
 *
 * Pure DOM work (DOMParser only, no React), like inlineEdit.ts. Four operations:
 *   - annotatePointables marks each pointable element with data-tellr-point="<id>". Ids are
 *     document-order indices over pointables only. It runs on a slide annotateEditableUnits has
 *     already annotated, and leaves those annotations as they are.
 *   - describePoint gives a pointed element's { path, tag, label, text }; describeUniquePoint
 *     does the same only for an id exactly one element carries (what the stage accepts a
 *     point at).
 *   - pointIdAt finds the id of the pointable at a path, if it has the given tag.
 *   - chipLabel is the chip copy for what was pointed at ("Slide 3 · Title").
 *
 * A path is the dot-joined 0-based element-child indices from <body>, e.g. "0.1.3". Every parse
 * happens in body context (a `<body>` prefix), as the stage's own document does; the server
 * resolves the same path on the stored slide with html5lib, a spec parser like DOMParser.
 *
 * An element is pointable unless it is a direct child of <body> or carries class `slide`, its
 * tag is inline (inlineEdit.ts's INLINE) or one of script style template noscript br, or it has
 * an <svg> ancestor (the <svg> itself is pointable). None of the annotations is ever saved:
 * stripEditAnnotations removes them.
 */
import { INLINE, POINT_ID_ATTR, isInlineOnly, removePointAnnotations } from './inlineEdit';

export { POINT_ID_ATTR, POINTED_ON_ATTR } from './inlineEdit';

export type PointLabel = 'Title' | 'Text' | 'List' | 'Table' | 'Chart' | 'Image' | 'Shape' | 'Box';

export interface PointedElement {
  path: string;
  tag: string;
  label: PointLabel;
  text: string;
}

/** Tags that are never pointable, beyond the inline ones. */
const NOT_POINTABLE = new Set(['script', 'style', 'template', 'noscript', 'br']);

/** Elements whose text is not rendered, so it is left out of a description's text. */
const UNRENDERED = new Set(['script', 'style', 'template', 'noscript']);

const TABLE_TAGS = new Set(['table', 'thead', 'tbody', 'tr', 'td', 'th']);

/** Longest description text, in code points, before it is cut and ends with an ellipsis. */
const MAX_TEXT = 80;

const MIDDLE_DOT = '·';

function parseBody(html: string): HTMLElement {
  return new DOMParser().parseFromString('<!DOCTYPE html><body>' + html, 'text/html').body;
}

function tag(el: Element): string {
  return el.localName.toLowerCase();
}

function isPointable(el: Element, body: HTMLElement): boolean {
  const name = tag(el);
  return (
    el.parentElement !== body &&
    !el.classList.contains('slide') &&
    !INLINE.has(name) &&
    !NOT_POINTABLE.has(name) &&
    !el.parentElement?.closest('svg')
  );
}

export function annotatePointables(annotatedHtml: string): { html: string; pointCount: number } {
  const body = parseBody(annotatedHtml);
  // Stale marks (a stored or stray id) must not misdirect a point.
  removePointAnnotations(body);
  let count = 0;
  for (const el of Array.from(body.querySelectorAll('*'))) {
    if (isPointable(el, body)) el.setAttribute(POINT_ID_ATTR, String(count++));
  }
  return { html: body.innerHTML, pointCount: count };
}

function pathOf(el: Element, body: HTMLElement): string {
  const steps: number[] = [];
  for (let cur = el; cur !== body; ) {
    const parent = cur.parentElement!;
    steps.unshift(Array.from(parent.children).indexOf(cur));
    cur = parent;
  }
  return steps.join('.');
}

/** The element's rendered text: its text nodes, minus those in script/style/template/noscript. */
function renderedText(el: Element): string {
  let text = '';
  const visit = (node: Node) => {
    for (const child of Array.from(node.childNodes)) {
      if (child.nodeType === Node.TEXT_NODE) text += child.nodeValue ?? '';
      else if (child.nodeType === Node.ELEMENT_NODE && !UNRENDERED.has(tag(child as Element))) visit(child);
    }
  };
  visit(el);
  return text;
}

/** Whitespace collapsed and trimmed, then cut to MAX_TEXT code points plus "…" when longer. */
function shortText(text: string): string {
  const collapsed = text.replace(/\s+/g, ' ').trim();
  const points = Array.from(collapsed);
  return points.length > MAX_TEXT ? points.slice(0, MAX_TEXT).join('') + '…' : collapsed;
}

/** The first rule that matches, in order: Title, List, Table, Chart, Image, Shape, Text, Box. */
function labelOf(el: Element, text: string): PointLabel {
  const name = tag(el);
  if (name === 'h1' || name === 'h2') return 'Title';
  if (Array.from(el.classList).some((c) => c.toLowerCase().includes('title'))) return 'Title';
  if (name === 'ul' || name === 'ol') return 'List';
  if (TABLE_TAGS.has(name)) return 'Table';
  if (name === 'canvas') return 'Chart';
  const descendants = el.querySelectorAll('*');
  if (descendants.length === 1 && tag(descendants[0]) === 'canvas') return 'Chart';
  if (name === 'img') return 'Image';
  if (name === 'svg') return 'Shape';
  if (isInlineOnly(el) && /\S/.test(text)) return 'Text';
  return 'Box';
}

function describeElement(el: Element, body: HTMLElement): PointedElement {
  const text = renderedText(el);
  return { path: pathOf(el, body), tag: tag(el), label: labelOf(el, text), text: shortText(text) };
}

function elementsWithId(body: HTMLElement, pointId: string): Element[] {
  return Array.from(body.querySelectorAll(`[${POINT_ID_ATTR}]`)).filter(
    (candidate) => candidate.getAttribute(POINT_ID_ATTR) === pointId,
  );
}

export function describePoint(annotatedHtml: string, pointId: string): PointedElement | null {
  const body = parseBody(annotatedHtml);
  const el = elementsWithId(body, pointId)[0];
  return el ? describeElement(el, body) : null;
}

/**
 * describePoint for an id exactly one element carries, else null. Enter and Add bullet copy a
 * bullet's id onto the new bullet, and an id two elements share names neither of them: taking
 * the first would describe the source bullet for a point at the new one.
 */
export function describeUniquePoint(annotatedHtml: string, pointId: string): PointedElement | null {
  const body = parseBody(annotatedHtml);
  const els = elementsWithId(body, pointId);
  return els.length === 1 ? describeElement(els[0], body) : null;
}

/**
 * The point id of the element at `path`, or null when there is none, it has another tag or it
 * is not pointable. A malformed step (empty, signed, padded or not digits) gives null, as the
 * server's resolver does.
 */
export function pointIdAt(annotatedHtml: string, path: string, tagName: string): string | null {
  const body = parseBody(annotatedHtml);
  let cur: Element = body;
  for (const step of path.split('.')) {
    if (!/^[0-9]+$/.test(step)) return null;
    const next = cur.children.item(Number(step));
    if (!next) return null;
    cur = next;
  }
  if (tag(cur) !== tagName.toLowerCase()) return null;
  return cur.getAttribute(POINT_ID_ATTR);
}

/** The chip copy: "Slide n · <label>" for one element, "Slide n · k items" for several. */
export function chipLabel(slideNumber: number, elements: PointedElement[]): string {
  if (elements.length === 0) return `Slide ${slideNumber}`;
  if (elements.length === 1) return `Slide ${slideNumber} ${MIDDLE_DOT} ${elements[0].label}`;
  return `Slide ${slideNumber} ${MIDDLE_DOT} ${elements.length} items`;
}
