/**
 * Pointing model for Ask Tellr: which elements of a slide on the stage can be pointed at, and
 * how a pointed element is described to the chat.
 *
 * Pure DOM work (DOMParser only, no React), like inlineEdit.ts. Four operations:
 *   - annotatePointables marks each pointable element with data-tellr-point="<id>". Ids are
 *     document-order indices over pointables only. It runs on a slide annotateEditableUnits has
 *     already annotated, and leaves those annotations as they are.
 *   - describePoint gives a pointed element's { path, tag, label, text, name }; describeUniquePoint
 *     does the same only for an id exactly one element carries (what the stage accepts a
 *     point at).
 *   - pointIdAt finds the id of the pointable at a path, if it has the given tag.
 *   - chipLabel is the chip copy for what was pointed at ("Slide 4 · “Drukhari”"), chipTooltip
 *     its hover text, and askPlaceholder the Ask Tellr input's placeholder. They take the stored
 *     chat shape too ({ label, name? }), so a reloaded message reads as it did when sent.
 *
 * A path is the dot-joined 0-based element-child indices from <body>, e.g. "0.1.3". Every parse
 * happens in body context (a `<body>` prefix), as the stage's own document does; the server
 * resolves the same path on the stored slide with html5lib, a spec parser like DOMParser.
 *
 * An element is pointable unless it is a direct child of <body> or carries class `slide`, its
 * tag is inline (inlineEdit.ts's INLINE) or one of script style template noscript br, it has
 * an <svg> ancestor (the <svg> itself is pointable), or it is a hand-made spacer
 * (data-tellr-hand-made="spacer", handLayout.ts): the invisible stand-in a delete leaves so the
 * neighbours keep their places, which has nothing to point at. Other hand-made elements are
 * pointable. None of the annotations is ever saved: stripEditAnnotations removes them.
 */
import { HAND_MADE_ATTR } from './handLayout';
import { INLINE, POINT_ID_ATTR, isInlineOnly, removePointAnnotations } from './inlineEdit';

export { POINT_ID_ATTR, POINTED_ON_ATTR } from './inlineEdit';

export type PointLabel = 'Title' | 'Text' | 'List' | 'Table' | 'Chart' | 'Image' | 'Shape' | 'Box';

export interface PointedElement {
  path: string;
  tag: string;
  label: PointLabel;
  /** The rendered text, cut to 80 code points: what the planner reads. */
  text: string;
  /** The element's first line of its own words, cut to 32 code points: what the chip shows. */
  name: string;
}

/** What the chip and the input read: a pointed element, or a stored chat message's entry. */
export interface ChipItem {
  label: string;
  name?: string;
}

/** Tags that are never pointable, beyond the inline ones. */
const NOT_POINTABLE = new Set(['script', 'style', 'template', 'noscript', 'br']);

/** Elements whose text is not rendered, so it is left out of a description's text. */
const UNRENDERED = new Set(['script', 'style', 'template', 'noscript']);

const TABLE_TAGS = new Set(['table', 'thead', 'tbody', 'tr', 'td', 'th']);

/** Longest description text, in code points, before it is cut and ends with an ellipsis. */
const MAX_TEXT = 80;

/** Longest name, in code points, before it is cut at a space and ends with an ellipsis. */
const MAX_NAME = 32;

/** Labels whose element is named by its label alone (no words of its own to show). */
const NAMELESS = new Set<PointLabel>(['Chart', 'Image', 'Shape']);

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
    !el.parentElement?.closest('svg') &&
    el.getAttribute(HAND_MADE_ATTR) !== 'spacer'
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
      else if (child.nodeType === Node.ELEMENT_NODE) {
        const name = tag(child as Element);
        if (UNRENDERED.has(name)) continue;
        // A block, or a line break, separates words: "Drukhari PARTIAL The Webway", never
        // "DrukhariPARTIALThe Webway". Inline runs join as written ("Card <b>note</b>").
        const separates = name === 'br' || !INLINE.has(name);
        if (separates) text += ' ';
        visit(child);
        if (separates) text += ' ';
      }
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

/** The first rendered text node with words in it, in document order, or null. */
function firstWordsNode(el: Element): Text | null {
  for (const child of Array.from(el.childNodes)) {
    if (child.nodeType === Node.TEXT_NODE && /\S/.test(child.nodeValue ?? '')) return child as Text;
    if (child.nodeType === Node.ELEMENT_NODE && !UNRENDERED.has(tag(child as Element))) {
      const found = firstWordsNode(child as Element);
      if (found) return found;
    }
  }
  return null;
}

/** Collapsed; past MAX_NAME code points, cut at the last space (else hard) and ended with "…". */
function cutName(text: string): string {
  const collapsed = text.replace(/\s+/g, ' ').trim();
  const points = Array.from(collapsed);
  if (points.length <= MAX_NAME) return collapsed;
  const head = points.slice(0, MAX_NAME).join('');
  const space = head.lastIndexOf(' ');
  return (space > 0 ? head.slice(0, space) : head) + '…';
}

/**
 * The words of the block that holds the element's first words: a card's heading, a list's first
 * item, a paragraph itself. Charts, images and shapes have none; they are named by their label.
 */
function nameOf(el: Element, label: PointLabel): string {
  if (NAMELESS.has(label)) return '';
  const first = firstWordsNode(el);
  if (!first) return '';
  let block = first.parentElement!;
  while (block !== el && INLINE.has(tag(block))) block = block.parentElement!;
  return cutName(renderedText(block));
}

function describeElement(el: Element, body: HTMLElement): PointedElement {
  const text = renderedText(el);
  const label = labelOf(el, text);
  return { path: pathOf(el, body), tag: tag(el), label, text: shortText(text), name: nameOf(el, label) };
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

/** One element as the chip and its hover text name it: “<name>”, or its label when it has none. */
function itemWords(item: ChipItem): string {
  return item.name ? `“${item.name}”` : item.label;
}

/** The chip copy: "Slide n · “<name>”" (or "· <label>") for one element, "· k items" for several. */
export function chipLabel(slideNumber: number, elements: ChipItem[]): string {
  if (elements.length === 0) return `Slide ${slideNumber}`;
  if (elements.length === 1) return `Slide ${slideNumber} ${MIDDLE_DOT} ${itemWords(elements[0])}`;
  return `Slide ${slideNumber} ${MIDDLE_DOT} ${elements.length} items`;
}

/** The chip's hover text: every element, by its name or its label, comma-separated. */
export function chipTooltip(elements: ChipItem[]): string {
  return elements.map(itemWords).join(', ');
}

/** The Ask Tellr input's placeholder for what is pointed at. */
export function askPlaceholder(elements: ChipItem[]): string {
  if (elements.length !== 1) return `Ask Tellr about these ${elements.length} items…`;
  const [only] = elements;
  return only.name ? `Ask Tellr about “${only.name}”…` : `Ask Tellr about this ${only.label.toLowerCase()}…`;
}
