/**
 * Text colour and font size for the in-place editor's format bar.
 *
 * One module owns what a colour or a size may be, because three places must agree: the
 * format bar (what it offers and sends), the edit bridge (which writes the inline style),
 * and the sanitiser in inlineEdit.ts (which keeps a styled span only when every value
 * passes these checks). Only literal colours are accepted, in hex or rgb()/rgba() — the
 * form Chrome serialises an inline colour in. Named colours, var(), url() and anything
 * else are refused, so a saved style can never reach outside the slide.
 */

export const FONT_SIZE_MIN = 6;
export const FONT_SIZE_MAX = 200;

/** Px sizes offered in the size menu (the slide canvas is 1280x720). */
export const FONT_SIZE_PRESETS: readonly number[] = [
  10, 12, 14, 16, 18, 20, 24, 28, 32, 36, 40, 48, 56, 64, 72, 96,
];

export interface Rgba {
  r: number;
  g: number;
  b: number;
  /** 0..1 */
  a: number;
}

export interface Hsva {
  /** 0..360 */
  h: number;
  /** 0..1 */
  s: number;
  /** 0..1 */
  v: number;
  /** 0..1 */
  a: number;
}

const HEX_RE = /^#([0-9a-f]{3}|[0-9a-f]{4}|[0-9a-f]{6}|[0-9a-f]{8})$/i;
const NUM = '(\\d{1,3}(?:\\.\\d+)?)';
const ALPHA = '(\\d*\\.?\\d+%?)';
const RGB_COMMA_RE = new RegExp(`^rgba?\\(\\s*${NUM}\\s*,\\s*${NUM}\\s*,\\s*${NUM}\\s*(?:,\\s*${ALPHA}\\s*)?\\)$`, 'i');
const RGB_SPACE_RE = new RegExp(`^rgba?\\(\\s*${NUM}\\s+${NUM}\\s+${NUM}\\s*(?:\\/\\s*${ALPHA}\\s*)?\\)$`, 'i');

function channel(s: string): number | null {
  const n = Number(s);
  return Number.isFinite(n) && n >= 0 && n <= 255 ? Math.round(n) : null;
}

function alpha(s: string | undefined): number | null {
  if (s === undefined) return 1;
  const pct = s.endsWith('%');
  const n = Number(pct ? s.slice(0, -1) : s);
  if (!Number.isFinite(n)) return null;
  const a = pct ? n / 100 : n;
  return a >= 0 && a <= 1 ? a : null;
}

/** The colour's channels, or null when it is not a literal hex / rgb() / rgba() colour. */
export function parseColor(value: string): Rgba | null {
  const v = value.trim();
  const hex = HEX_RE.exec(v);
  if (hex) {
    let h = hex[1].toLowerCase();
    if (h.length <= 4) h = h.split('').map((c) => c + c).join('');
    const n = (i: number) => parseInt(h.slice(i, i + 2), 16);
    return { r: n(0), g: n(2), b: n(4), a: h.length === 8 ? n(6) / 255 : 1 };
  }
  const m = RGB_COMMA_RE.exec(v) ?? RGB_SPACE_RE.exec(v);
  if (!m) return null;
  const r = channel(m[1]);
  const g = channel(m[2]);
  const b = channel(m[3]);
  const a = alpha(m[4]);
  if (r === null || g === null || b === null || a === null) return null;
  return { r, g, b, a };
}

const hex2 = (n: number) => Math.round(n).toString(16).padStart(2, '0');

/** #rrggbb, or #rrggbbaa when the colour is not fully opaque. */
export function toHex({ r, g, b, a }: Rgba): string {
  const alphaByte = Math.round(a * 255);
  return `#${hex2(r)}${hex2(g)}${hex2(b)}${alphaByte < 255 ? hex2(alphaByte) : ''}`;
}

/** The colour in canonical lower-case hex, or null when it is not an accepted colour. */
export function normaliseColor(value: string): string | null {
  const c = parseColor(value);
  return c ? toHex(c) : null;
}

/** A px size in range, written with at most one decimal ("28px"), else null. */
export function normaliseFontSize(value: string): string | null {
  const m = /^(\d{1,3}(?:\.\d+)?)px$/i.exec(value.trim());
  if (!m) return null;
  const n = Math.round(Number(m[1]) * 10) / 10;
  if (!(n >= FONT_SIZE_MIN && n <= FONT_SIZE_MAX)) return null;
  return `${n}px`;
}

export function hexToHsva(value: string): Hsva | null {
  const c = parseColor(value);
  if (!c) return null;
  const r = c.r / 255;
  const g = c.g / 255;
  const b = c.b / 255;
  const max = Math.max(r, g, b);
  const d = max - Math.min(r, g, b);
  let h = 0;
  if (d !== 0) {
    if (max === r) h = 60 * (((g - b) / d) % 6);
    else if (max === g) h = 60 * ((b - r) / d + 2);
    else h = 60 * ((r - g) / d + 4);
  }
  if (h < 0) h += 360;
  return { h, s: max === 0 ? 0 : d / max, v: max, a: c.a };
}

export function hsvaToHex({ h, s, v, a }: Hsva): string {
  const f = (n: number) => {
    const k = (n + h / 60) % 6;
    return v - v * s * Math.max(0, Math.min(k, 4 - k, 1));
  };
  return toHex({ r: f(5) * 255, g: f(3) * 255, b: f(1) * 255, a });
}

// A `#` right after `&` is a numeric character reference (&#8217;), not a colour.
const COLOR_LITERAL_RE = /(?<!&)#[0-9a-f]{3,8}\b|rgba?\([^)]*\)/gi;

/**
 * Swatches for the colour picker: the colours the deck's CSS and the slide already use, most
 * used first, then black and white, at most `max` in all. Picking from these keeps a hand
 * edit on the deck's palette.
 */
export function deckSwatches(css: string, html: string, max = 10): string[] {
  const counts = new Map<string, number>();
  for (const literal of `${css}\n${html}`.match(COLOR_LITERAL_RE) ?? []) {
    const c = parseColor(literal);
    if (!c || c.a === 0) continue;
    const hex = toHex(c);
    counts.set(hex, (counts.get(hex) ?? 0) + 1);
  }
  const ranked = [...counts.entries()].sort((x, y) => y[1] - x[1]).map(([hex]) => hex);
  const basics = ['#000000', '#ffffff'].filter((b) => !ranked.slice(0, max).includes(b));
  return [...ranked.filter((h) => !basics.includes(h)).slice(0, max - basics.length), ...basics];
}
