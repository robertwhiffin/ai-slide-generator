/**
 * The postMessage protocol between the edit bridge and the slide stage.
 *
 * The bridge (EDIT_BRIDGE_SCRIPT in slideDocument.ts) runs inside the sandboxed slide frame
 * and posts BridgeToParent messages to the stage. The stage posts ParentToBridge messages
 * back. Every type carries the `tellr:edit-` prefix; the presentation-mode
 * `tellr:slide-key` type is never part of this protocol.
 *
 * The slide's own scripts share the frame and can post too, so the stage reads every
 * message through parseBridgeMessage: a strict shape check that returns null for anything
 * that is not exactly one of the fourteen BridgeToParent variants.
 */
import { HAND_PROPERTIES } from './handLayout';
import type { Measured, RootMeasured } from './handLayout';

export type FormatCommand = 'bold' | 'italic' | 'underline' | 'addBullet';

/** The inline text styles the format bar sets (values checked by textStyle.ts). */
export type TextStyleProperty = 'color' | 'font-size';

/**
 * The text style at the start of the selection, as the frame computes it: the colour as the
 * browser serialises it (normally rgb()/rgba()) and the font size in px.
 */
export interface SelectionTextStyle {
  color: string;
  fontSize: number;
}

/** Longest colour string the parser accepts; a computed colour is far shorter. */
const MAX_COLOR_LENGTH = 64;

/** Bounds on the layout messages (movable boxes): the selection cap, and a marquee's. */
const MAX_LAYOUT_ITEMS = 20;
const MAX_MARQUEE_IDS = 200;
const MAX_MEASURED_ITEMS = 20;
/** Longest hand style value or border style the parser accepts. */
const MAX_LAYOUT_STRING = 64;
const POSITIONS: readonly string[] = ['static', 'relative', 'absolute', 'fixed', 'sticky'];

/** A selection's bounding box, in slide CSS px (the frame's own viewport). */
export interface SelectionRect {
  x: number;
  y: number;
  width: number;
  height: number;
}

export type BridgeToParent =
  | { type: 'tellr:edit-ready'; unitCount: number }
  | { type: 'tellr:edit-start'; id: string; kind: 'text' | 'list' }
  | { type: 'tellr:edit-commit'; id: string; html: string }
  | { type: 'tellr:edit-cancel'; id: string }
  | { type: 'tellr:edit-end'; id: string }
  /**
   * The bridge is holding the box (the answer to the tellr:edit-hold with this seq): focus may
   * now leave the frame.
   */
  | { type: 'tellr:edit-held'; id: string; seq: number }
  /** Escape in the frame while a menu holds the box: the parent should close its menu. */
  | { type: 'tellr:edit-dismiss'; id: string }
  | {
      type: 'tellr:edit-selection';
      id: string;
      rect: SelectionRect | null;
      marks: { bold: boolean; italic: boolean; underline: boolean };
      /** Absent from a bridge that does not report it; never null when present. */
      style?: SelectionTextStyle;
    }
  | {
      type: 'tellr:edit-key';
      key: string;
      shiftKey: boolean;
      ctrlKey: boolean;
      metaKey: boolean;
      altKey: boolean;
    }
  | { type: 'tellr:edit-wheel'; deltaY: number }
  /**
   * Ask Tellr: posted on every mousedown, before any edit-start. pointId is the nearest pointable
   * element's data-tellr-point (null for the slide background), rect its box (null with a null
   * pointId), and additive whether Cmd/Ctrl was held (that mousedown opens no box). In layout
   * mode Shift is additive too, but only outside the open box (C16).
   */
  | { type: 'tellr:edit-point'; pointId: string | null; rect: SelectionRect | null; additive: boolean }
  /**
   * Layout mode: a finished move or resize. Each item is one element, its box after the gesture
   * and the hand styles the gesture wrote (keys are HAND_PROPERTIES; the stage's
   * validateHandStyles judges the values). 1 to 20 items.
   */
  | { type: 'tellr:edit-layout-change'; kind: 'move' | 'resize'; items: LayoutChangeItem[] }
  /**
   * Layout mode: the outermost pointables wholly inside a selection rectangle (0 to 200 ids),
   * and whether Cmd, Ctrl or Shift was held at the press.
   */
  | { type: 'tellr:edit-marquee'; ids: string[]; additive: boolean }
  /** Layout mode: the answer to the tellr:edit-measure with this seq (0 to 20 items). */
  | { type: 'tellr:edit-measured'; seq: number; items: Measured[]; root: RootMeasured };

/** One element of a tellr:edit-layout-change. */
export interface LayoutChangeItem {
  pointId: string;
  rect: SelectionRect;
  styles: Record<string, string>;
}

/**
 * Parent to bridge.
 *   - edit-format: a mark or Add bullet, on the open box's selection.
 *   - edit-style: set a text colour or font size on the selection (value null clears it).
 *   - edit-hold: the format bar is about to take focus (a colour or size menu with a text
 *     field). The bridge keeps the box open through the coming focus loss, remembers the
 *     selection (so a later edit-style applies to it) and answers tellr:edit-held. The menu's
 *     fields stay disabled until that answer: a focus loss the bridge sees before the hold
 *     would close the box.
 *   - edit-resume: the menu closed; focus goes back to the box with its selection.
 *   - edit-exit: the user clicked away while the menu held the box; close it and commit.
 *   - edit-pointed: outline exactly the elements with these point ids (Ask Tellr), with or
 *     without a box open. The bridge sets data-tellr-pointed-on on them only, and keeps it off
 *     every commit. In layout mode `handles: false` also keeps the resize handles off the one
 *     pointed element until the next edit-pointed (the stage sends whether the set is armed;
 *     absent or true leaves the handle rule as it is). Outlines are unaffected.
 * Layout mode (movable boxes), each obeyed with or without a box open:
 *   - edit-layout: switch layout mode on (a press selects and a drag moves; scale is the stage's
 *     zoom, so the drag threshold and the grab band stay in screen px) or off (a running
 *     gesture is dropped and its elements restored; scale is then ignored).
 *   - edit-measure: answer tellr:edit-measured with this seq for the elements with these ids.
 *   - edit-apply: set each element's style attribute to exactly this text ('' removes it) and,
 *     when hand is given, its data-tellr-hand ('' removes it); root does the same on the slide
 *     root, never on <body>. Keeps the frame's elements equal to the stored slide's.
 *   - edit-open: open the unit holding this element, with its whole text selected.
 * The three that are not edit-layout are ignored while layout mode is off.
 */
export type ParentToBridge =
  | { type: 'tellr:edit-format'; command: FormatCommand }
  | { type: 'tellr:edit-style'; property: TextStyleProperty; value: string | null }
  | { type: 'tellr:edit-hold'; seq: number }
  | { type: 'tellr:edit-resume' }
  | { type: 'tellr:edit-exit' }
  | { type: 'tellr:edit-pointed'; ids: string[]; handles?: boolean }
  | { type: 'tellr:edit-layout'; enabled: boolean; scale: number }
  | { type: 'tellr:edit-measure'; seq: number; ids: string[] }
  | {
      type: 'tellr:edit-apply';
      items: Array<{ pointId: string; style: string; hand?: string }>;
      root?: { style: string; hand?: string };
    }
  | { type: 'tellr:edit-open'; pointId: string };

type Fields = Record<string, unknown>;

function isFields(v: unknown): v is Fields {
  return typeof v === 'object' && v !== null && !Array.isArray(v);
}

function isNumber(v: unknown): v is number {
  return typeof v === 'number' && Number.isFinite(v);
}

function isString(v: unknown): v is string {
  return typeof v === 'string';
}

function isBoolean(v: unknown): v is boolean {
  return typeof v === 'boolean';
}

function parseTextStyle(v: unknown): SelectionTextStyle | undefined {
  if (!isFields(v)) return undefined;
  const { color, fontSize } = v;
  if (!isString(color) || color.length > MAX_COLOR_LENGTH) return undefined;
  if (!isNumber(fontSize) || fontSize < 0) return undefined;
  return { color, fontSize };
}

function parseRect(v: unknown): SelectionRect | null | undefined {
  if (v === null) return null;
  if (!isFields(v)) return undefined;
  const { x, y, width, height } = v;
  if (!isNumber(x) || !isNumber(y) || !isNumber(width) || !isNumber(height)) return undefined;
  return { x, y, width, height };
}

// ── layout messages ──
// Each helper returns a fresh value holding only the declared fields (extra keys at any level are
// dropped, as for the top level), or null when any part is ill-typed or out of bounds.

function isNonNegative(v: unknown): v is number {
  return isNumber(v) && v >= 0;
}

function isShortString(v: unknown): v is string {
  return isString(v) && v.length <= MAX_LAYOUT_STRING;
}

/** An array of `min`..`max` values, each parsed by `parse`; one bad value rejects the array. */
function parseArray<T>(v: unknown, min: number, max: number, parse: (item: unknown) => T | null): T[] | null {
  if (!Array.isArray(v) || v.length < min || v.length > max) return null;
  const out: T[] = [];
  for (const item of v) {
    const parsed = parse(item);
    if (parsed === null) return null;
    out.push(parsed);
  }
  return out;
}

function parseString(v: unknown): string | null {
  return isString(v) ? v : null;
}

/** Hand style names (HAND_PROPERTIES only) to short strings. `{}` is valid. */
function parseHandStyles(v: unknown): Record<string, string> | null {
  if (!isFields(v)) return null;
  const out: Record<string, string> = {};
  for (const key of Object.keys(v)) {
    const value = v[key];
    if (!(HAND_PROPERTIES as readonly string[]).includes(key) || !isShortString(value)) return null;
    out[key] = value;
  }
  return out;
}

function parseLayoutItem(v: unknown): LayoutChangeItem | null {
  if (!isFields(v)) return null;
  const { pointId } = v;
  const rect = parseRect(v.rect);
  const styles = parseHandStyles(v.styles);
  if (!isString(pointId) || !rect || !styles) return null;
  return { pointId, rect, styles };
}

function parseMeasured(v: unknown): Measured | null {
  if (!isFields(v)) return null;
  const { pointId, offset, size, margin, border, position, inFlow, translate } = v;
  const rect = parseRect(v.rect);
  if (!isString(pointId) || !rect || !isBoolean(inFlow)) return null;
  if (!isString(position) || !POSITIONS.includes(position)) return null;
  if (!isFields(offset) || !isNumber(offset.left) || !isNumber(offset.top)) return null;
  if (!isFields(size) || !isNonNegative(size.width) || !isNonNegative(size.height)) return null;
  if (
    !isFields(margin) ||
    !isNumber(margin.top) ||
    !isNumber(margin.right) ||
    !isNumber(margin.bottom) ||
    !isNumber(margin.left)
  ) {
    return null;
  }
  if (!isFields(border) || !isNonNegative(border.width) || !isShortString(border.style)) return null;
  if (!Array.isArray(translate) || translate.length !== 2) return null;
  const [tx, ty] = translate as unknown[];
  if (!isNumber(tx) || !isNumber(ty)) return null;
  return {
    pointId,
    rect,
    offset: { left: offset.left, top: offset.top },
    size: { width: size.width, height: size.height },
    margin: { top: margin.top, right: margin.right, bottom: margin.bottom, left: margin.left },
    border: { width: border.width, style: border.style },
    position: position as Measured['position'],
    inFlow,
    translate: [tx, ty],
  };
}

function parseRootMeasured(v: unknown): RootMeasured | null {
  if (!isFields(v)) return null;
  const rect = parseRect(v.rect);
  const { positioned } = v;
  if (!rect || !isBoolean(positioned)) return null;
  return { rect, positioned };
}

/**
 * Returns the message as a BridgeToParent when its shape is exactly right, else null.
 * The result is a fresh object holding only the variant's declared fields.
 */
export function parseBridgeMessage(data: unknown): BridgeToParent | null {
  if (!isFields(data)) return null;
  const { id } = data;
  switch (data.type) {
    case 'tellr:edit-ready': {
      const { unitCount } = data;
      if (!isNumber(unitCount) || !Number.isInteger(unitCount) || unitCount < 0) return null;
      return { type: 'tellr:edit-ready', unitCount };
    }
    case 'tellr:edit-start': {
      const { kind } = data;
      if (!isString(id) || (kind !== 'text' && kind !== 'list')) return null;
      return { type: 'tellr:edit-start', id, kind };
    }
    case 'tellr:edit-commit': {
      const { html } = data;
      if (!isString(id) || !isString(html)) return null;
      return { type: 'tellr:edit-commit', id, html };
    }
    case 'tellr:edit-cancel':
      return isString(id) ? { type: 'tellr:edit-cancel', id } : null;
    case 'tellr:edit-end':
      return isString(id) ? { type: 'tellr:edit-end', id } : null;
    case 'tellr:edit-held': {
      const { seq } = data;
      if (!isString(id) || !isNumber(seq) || !Number.isInteger(seq)) return null;
      return { type: 'tellr:edit-held', id, seq };
    }
    case 'tellr:edit-dismiss':
      return isString(id) ? { type: 'tellr:edit-dismiss', id } : null;
    case 'tellr:edit-selection': {
      const rect = parseRect(data.rect);
      const { marks } = data;
      if (!isString(id) || rect === undefined || !isFields(marks)) return null;
      const { bold, italic, underline } = marks;
      if (!isBoolean(bold) || !isBoolean(italic) || !isBoolean(underline)) return null;
      const base = { type: 'tellr:edit-selection', id, rect, marks: { bold, italic, underline } } as const;
      if (!('style' in data)) return base;
      const style = parseTextStyle(data.style);
      return style ? { ...base, style } : null;
    }
    case 'tellr:edit-key': {
      const { key, shiftKey, ctrlKey, metaKey, altKey } = data;
      if (
        !isString(key) ||
        !isBoolean(shiftKey) ||
        !isBoolean(ctrlKey) ||
        !isBoolean(metaKey) ||
        !isBoolean(altKey)
      ) {
        return null;
      }
      return { type: 'tellr:edit-key', key, shiftKey, ctrlKey, metaKey, altKey };
    }
    case 'tellr:edit-wheel': {
      const { deltaY } = data;
      return isNumber(deltaY) ? { type: 'tellr:edit-wheel', deltaY } : null;
    }
    case 'tellr:edit-point': {
      const { pointId, additive } = data;
      const rect = parseRect(data.rect);
      if ((pointId !== null && !isString(pointId)) || rect === undefined || !isBoolean(additive)) {
        return null;
      }
      return { type: 'tellr:edit-point', pointId, rect, additive };
    }
    case 'tellr:edit-layout-change': {
      const { kind } = data;
      const items = parseArray(data.items, 1, MAX_LAYOUT_ITEMS, parseLayoutItem);
      if ((kind !== 'move' && kind !== 'resize') || !items) return null;
      return { type: 'tellr:edit-layout-change', kind, items };
    }
    case 'tellr:edit-marquee': {
      const { additive } = data;
      const ids = parseArray(data.ids, 0, MAX_MARQUEE_IDS, parseString);
      if (!ids || !isBoolean(additive)) return null;
      return { type: 'tellr:edit-marquee', ids, additive };
    }
    case 'tellr:edit-measured': {
      const { seq } = data;
      const items = parseArray(data.items, 0, MAX_MEASURED_ITEMS, parseMeasured);
      const root = parseRootMeasured(data.root);
      if (!isNonNegative(seq) || !Number.isInteger(seq) || !items || !root) return null;
      return { type: 'tellr:edit-measured', seq, items, root };
    }
    default:
      return null;
  }
}
