/**
 * Pure helpers for the stage's hand layout (SlideStage.tsx, movable boxes): which pointed items a
 * nudge moves and how far, how a stored hand translate reads, and where a pointed element sits
 * among the text units of the frame copy. DOMParser only, no React.
 */
import type { SelectionRect } from '../../services/editBridgeProtocol';
import { EDIT_ID_ATTR, POINT_ID_ATTR } from '../../services/inlineEdit';

/** validateHandStyles' range for each axis of a hand translate (handLayout.ts). */
const TRANSLATE_LIMIT = { x: 1280, y: 720 };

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
