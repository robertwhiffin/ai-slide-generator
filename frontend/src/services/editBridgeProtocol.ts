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
 * that is not exactly one of the eleven BridgeToParent variants.
 */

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
   * pointId), and additive whether Cmd/Ctrl was held (that mousedown opens no box).
   */
  | { type: 'tellr:edit-point'; pointId: string | null; rect: SelectionRect | null; additive: boolean };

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
 *     every commit.
 */
export type ParentToBridge =
  | { type: 'tellr:edit-format'; command: FormatCommand }
  | { type: 'tellr:edit-style'; property: TextStyleProperty; value: string | null }
  | { type: 'tellr:edit-hold'; seq: number }
  | { type: 'tellr:edit-resume' }
  | { type: 'tellr:edit-exit' }
  | { type: 'tellr:edit-pointed'; ids: string[] };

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
    default:
      return null;
  }
}
