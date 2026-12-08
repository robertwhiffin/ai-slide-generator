/**
 * Pure helpers for the stage's hand layout (SlideStage.tsx, movable boxes): which pointed items a
 * nudge moves and how far, how a stored hand translate reads, where a pointed element sits among
 * the text units of the frame copy, what a key means to hand layout, and where an added element or
 * a copy lands. DOMParser only, no React.
 */
import type { SelectionRect } from '../../services/editBridgeProtocol';
import { readHandStyles, TRANSLATE_LIMIT, type ElementRef } from '../../services/handLayout';
import { normaliseColor } from '../../services/textStyle';
import { EDIT_ID_ATTR, POINT_ID_ATTR } from '../../services/inlineEdit';

const TRANSLATE_RE = /^(-?\d+)px\s+(-?\d+)px$/;

/**
 * The items that move: those not inside another item. An item whose path starts with another
 * item's path plus `.` moves with that item (spec §6.3), so `0.0.10` is not inside `0.0.1`.
 */
export function outermost<T extends { path: string }>(items: readonly T[]): T[] {
  return items.filter((item) => !items.some((other) => other !== item && item.path.startsWith(`${other.path}.`)));
}

/**
 * A stored hand translate as [x, y] slide px: [0, 0] when there is none, null when it is not
 * two integer px values (the canonical `"<x>px <y>px"` validateHandStyles writes).
 */
export function parseTranslate(value: string | null | undefined): [number, number] | null {
  if (value === undefined || value === null) return [0, 0];
  const m = TRANSLATE_RE.exec(value.trim());
  // + 0 turns a stored "-0px" into a plain 0.
  return m ? [Number(m[1]) + 0, Number(m[2]) + 0] : null;
}

/** `d` within [min(0, low), max(0, high)]: never further past a bound than it already is. */
function within(d: number, low: number, high: number): number {
  return Math.min(Math.max(d, Math.min(0, low)), Math.max(0, high));
}

/**
 * The step (whole slide px) a nudge of (dx, dy) may take. The union of `rects` (every item of the
 * selection) moves no further outside the slide than it already is, and every moved element's
 * translate (`translates`) stays in validateHandStyles' range. `rects` must not be empty.
 */
export function nudgeStep(
  rects: readonly SelectionRect[],
  translates: ReadonlyArray<readonly [number, number]>,
  dx: number,
  dy: number,
  slide: { width: number; height: number },
): [number, number] {
  const left = Math.min(...rects.map((r) => r.x));
  const top = Math.min(...rects.map((r) => r.y));
  const right = Math.max(...rects.map((r) => r.x + r.width));
  const bottom = Math.max(...rects.map((r) => r.y + r.height));
  let x = within(dx, -left, slide.width - right);
  let y = within(dy, -top, slide.height - bottom);
  for (const [tx, ty] of translates) {
    x = within(x, -TRANSLATE_LIMIT.x - tx, TRANSLATE_LIMIT.x - tx);
    y = within(y, -TRANSLATE_LIMIT.y - ty, TRANSLATE_LIMIT.y - ty);
  }
  // A rect edge can sit at a fraction of a px: round toward zero, so the step stays inside.
  return [Math.trunc(x) + 0, Math.trunc(y) + 0];
}

/** Where a pointed element sits among the text units (units never nest). */
export interface UnitPlace {
  /** Its own unit id, when the element is a text unit. */
  own: string | null;
  /** The unit it is inside (an ancestor's unit id), else null. */
  inside: string | null;
}

/** Where the element `pointId` names in `frameHtml` sits, or null unless exactly one element carries the id. */
export function unitPlace(frameHtml: string, pointId: string): UnitPlace | null {
  const body = new DOMParser().parseFromString('<!DOCTYPE html><body>' + frameHtml, 'text/html').body;
  const els = Array.from(body.querySelectorAll(`[${POINT_ID_ATTR}]`)).filter(
    (el) => el.getAttribute(POINT_ID_ATTR) === pointId,
  );
  if (els.length !== 1) return null;
  const [el] = els;
  return {
    own: el.getAttribute(EDIT_ID_ATTR),
    inside: el.parentElement?.closest(`[${EDIT_ID_ATTR}]`)?.getAttribute(EDIT_ID_ATTR) ?? null,
  };
}

/** What a key means to the stage's hand layout (spec §6.6): undo, redo, delete or duplicate. */
export type HandCommand = 'undo' | 'redo' | 'delete' | 'duplicate';

/** A key press as both a DOM key event and the bridge's tellr:edit-key carry it. */
export interface KeyPress {
  key: string;
  shiftKey: boolean;
  ctrlKey: boolean;
  metaKey: boolean;
  altKey: boolean;
}

/**
 * The hand-layout command a key names, or null (U7, U8): Delete or Backspace delete; ⌘Z or Ctrl+Z
 * undo; ⌘⇧Z, Ctrl+⇧Z or Ctrl+Y redo; ⌘D or Ctrl+D duplicate, Shift ignored. Letters compare
 * lower-case, and with Alt held a letter means nothing.
 */
export function handCommand(k: KeyPress): HandCommand | null {
  if (k.key === 'Delete' || k.key === 'Backspace') return 'delete';
  if (k.altKey || !(k.metaKey || k.ctrlKey)) return null;
  const letter = k.key.toLowerCase();
  if (letter === 'z') return k.shiftKey ? 'redo' : 'undo';
  if (letter === 'y' && k.ctrlKey) return 'redo';
  if (letter === 'd') return 'duplicate';
  return null;
}

/** The size addHandElement gives a new element (handLayout.ts), in slide px. */
const ADDED_SIZE = { text: { width: 400, height: 64 }, box: { width: 320, height: 200 } } as const;
/** How far duplicateElements puts a copy right of and below its original (handLayout.ts), in slide px. */
const COPY_OFFSET = 16;

/** U11: where addHandElement puts a new element: centred on the 1280x720 slide, at its kind's size. */
export function addedRect(kind: 'text' | 'box'): SelectionRect {
  const { width, height } = ADDED_SIZE[kind];
  return { x: 640 - width / 2, y: 360 - height / 2, width, height };
}

/** U11: where duplicateElements puts a copy: its original's rect, 16 px right and down. */
export function copyRect(original: SelectionRect): SelectionRect {
  return { ...original, x: original.x + COPY_OFFSET, y: original.y + COPY_OFFSET };
}

/** The gap between the Ask Tellr control and the selection bar, px. */
const SELECTION_BAR_GAP = 8;

interface RectLike {
  left: number;
  top: number;
  width: number;
  height: number;
}

/**
 * B6a, B6: where the selection bar goes, in px relative to the stage root. `anchor` is the element
 * the Ask Tellr control is placed against (the set's last item). The bar goes on the control's far
 * side from it, so it covers no more of the selection's neighbours than the control does: 8 px
 * under the control when the control is below the anchor, 8 px over it when above, at the
 * control's left. When that side does not fit in the stage, it goes at the control's top, right of
 * it, or left of it when the right does not fit (B6). Always inside the stage. All four rects are
 * in viewport px; the bar's own position is ignored (only its size counts).
 */
export function placeSelectionBar(
  ask: RectLike,
  stage: RectLike,
  bar: RectLike,
  anchor: RectLike,
): { top: number; left: number } {
  const within = (v: number, extent: number) => Math.max(0, Math.min(v, extent));
  const below = ask.top >= anchor.top;
  const farTop = below
    ? ask.top + ask.height - stage.top + SELECTION_BAR_GAP
    : ask.top - stage.top - SELECTION_BAR_GAP - bar.height;
  if (below ? farTop + bar.height <= stage.height : farTop >= 0) {
    return { top: farTop, left: within(ask.left - stage.left, stage.width - bar.width) };
  }
  let left = ask.left + ask.width - stage.left + SELECTION_BAR_GAP;
  if (left + bar.width > stage.width) left = ask.left - stage.left - SELECTION_BAR_GAP - bar.width;
  return {
    top: within(ask.top - stage.top, stage.height - bar.height),
    left: within(left, stage.width - bar.width),
  };
}

/**
 * B10: the hand `background-color` or `border-color` every target carries, as canonical hex; null
 * when any target has none, they differ, there are no targets, or the value is `transparent` or
 * anything normaliseColor refuses.
 */
export function sharedHandColor(
  html: string,
  targets: readonly ElementRef[],
  property: 'background-color' | 'border-color',
): string | null {
  let shared: string | null = null;
  for (const target of targets) {
    const raw = readHandStyles(html, target)[property];
    const hex = raw === undefined || raw === null ? null : normaliseColor(raw);
    if (hex === null || (shared !== null && hex !== shared)) return null;
    shared = hex;
  }
  return shared;
}
