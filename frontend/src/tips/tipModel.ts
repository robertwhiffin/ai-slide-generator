/**
 * tipModel: the pure model behind the "Did you know?" weekly tip popup.
 *
 * No `import.meta` and no DOM globals: Playwright imports this file under
 * Node. Only the storage object passed in is ever read or written.
 */

export const TIP_INTERVAL_MS = 7 * 24 * 60 * 60 * 1000;
export const SURVEY_GAP_MS = 3 * 24 * 60 * 60 * 1000;
export const TIP_CLOCK_START_KEY = 'tellr-tips-clock-start';
export const TIP_LAST_SHOWN_KEY = 'tellr-tip-last-shown';
export const TIP_HISTORY_KEY = 'tellr-tips-shown';
export const SURVEY_LAST_SHOWN_KEY = 'tellr_survey_last_shown';
export const TIP_BODY_MAX_WORDS = 25;

export interface Tip {
  id: string;
  title: string;
  body: string;
  screenshot: boolean;
}

export type TipHistory = Record<string, number>;

export interface TipTiming {
  clockStart: number | null;
  lastTipShownAt: number | null;
  lastSurveyShownAt: number | null;
}

export type TipStorage = Pick<Storage, 'getItem' | 'setItem'>;

const ID_PATTERN = /^[a-z0-9]+(-[a-z0-9]+)*$/;

/** Validate the raw tips.json content; throws an Error naming the index and id. */
export function parseTips(raw: unknown): Tip[] {
  if (!Array.isArray(raw)) {
    throw new Error('tips must be an array');
  }
  const seen = new Set<string>();
  return raw.map((entry: unknown, index: number): Tip => {
    if (typeof entry !== 'object' || entry === null || Array.isArray(entry)) {
      throw new Error(`tips[${index}]: entry must be an object`);
    }
    const e = entry as Record<string, unknown>;
    const { id, title, body, screenshot } = e;
    const where = typeof id === 'string' ? `tips[${index}] (${id})` : `tips[${index}]`;

    if (typeof id !== 'string' || !ID_PATTERN.test(id)) {
      throw new Error(`${where}: id must be kebab-case (lowercase letters, digits, single hyphens)`);
    }
    if (seen.has(id)) {
      throw new Error(`${where}: duplicate id`);
    }
    seen.add(id);
    if (typeof title !== 'string' || title.trim() === '') {
      throw new Error(`${where}: title must be a non-empty string`);
    }
    if (title.trimEnd().endsWith('.')) {
      throw new Error(`${where}: title must not end in a period`);
    }
    if (typeof body !== 'string' || body.trim() === '') {
      throw new Error(`${where}: body must be a non-empty string`);
    }
    if (!body.endsWith('.')) {
      throw new Error(`${where}: body must end in a period`);
    }
    const words = body.trim().split(/\s+/).length;
    if (words > TIP_BODY_MAX_WORDS) {
      throw new Error(`${where}: body has ${words} words, the maximum is ${TIP_BODY_MAX_WORDS}`);
    }
    if (screenshot !== undefined && typeof screenshot !== 'boolean') {
      throw new Error(`${where}: screenshot must be a boolean when present`);
    }
    return { id, title, body, screenshot: screenshot === true };
  });
}

/** A stored epoch-ms string, or null when missing, malformed or in the future. */
export function readTimestamp(raw: string | null, now: number): number | null {
  if (raw === null || !/^\d+$/.test(raw)) return null;
  const n = Number(raw);
  if (!Number.isFinite(n) || n <= 0 || n > now) return null;
  return n;
}

/** The stored history, keeping only own entries with a finite number > 0. */
export function parseHistory(raw: string | null): TipHistory {
  if (raw === null) return {};
  let parsed: unknown;
  try {
    parsed = JSON.parse(raw);
  } catch {
    return {};
  }
  if (typeof parsed !== 'object' || parsed === null || Array.isArray(parsed)) return {};
  const out: TipHistory = {};
  for (const [id, value] of Object.entries(parsed)) {
    if (typeof value === 'number' && Number.isFinite(value) && value > 0) {
      Object.defineProperty(out, id, { value, enumerable: true, writable: true, configurable: true });
    }
  }
  return out;
}

export function readTipTiming(storage: TipStorage, now: number): TipTiming {
  return {
    clockStart: readTimestamp(storage.getItem(TIP_CLOCK_START_KEY), now),
    lastTipShownAt: readTimestamp(storage.getItem(TIP_LAST_SHOWN_KEY), now),
    lastSurveyShownAt: readTimestamp(storage.getItem(SURVEY_LAST_SHOWN_KEY), now),
  };
}

export function isTipDue(timing: TipTiming, now: number): boolean {
  const anchor = timing.lastTipShownAt ?? timing.clockStart;
  const { lastSurveyShownAt } = timing;
  return (
    anchor !== null &&
    now - anchor >= TIP_INTERVAL_MS &&
    !(lastSurveyShownAt !== null && now - lastSurveyShownAt < SURVEY_GAP_MS)
  );
}

/** First unseen tip in array order, else the least recently shown (ties: earlier). */
export function nextTip(tips: Tip[], history: TipHistory): Tip | null {
  let best: Tip | null = null;
  let bestTime = Infinity;
  for (const tip of tips) {
    if (!Object.hasOwn(history, tip.id)) return tip;
    const shownAt = history[tip.id];
    if (shownAt < bestTime) {
      best = tip;
      bestTime = shownAt;
    }
  }
  return best;
}

/** Records a tip the user paged to: it joins the history, and the weekly clock is left alone. */
export function recordTipSeen(storage: TipStorage, id: string, now: number): void {
  const history = parseHistory(storage.getItem(TIP_HISTORY_KEY));
  Object.defineProperty(history, id, { value: now, enumerable: true, writable: true, configurable: true });
  storage.setItem(TIP_HISTORY_KEY, JSON.stringify(history));
}

/** Records the weekly tip: it joins the history, and the weekly clock restarts from now. */
export function recordTipShown(storage: TipStorage, id: string, now: number): void {
  recordTipSeen(storage, id, now);
  storage.setItem(TIP_LAST_SHOWN_KEY, String(now));
}

export function startClockIfNeeded(storage: TipStorage, now: number): void {
  const clock = readTimestamp(storage.getItem(TIP_CLOCK_START_KEY), now);
  const lastShown = readTimestamp(storage.getItem(TIP_LAST_SHOWN_KEY), now);
  if (clock === null && lastShown === null) {
    storage.setItem(TIP_CLOCK_START_KEY, String(now));
  }
}

export function surveyBlockedByTip(lastTipShownAt: number | null, now: number): boolean {
  return lastTipShownAt !== null && now - lastTipShownAt < SURVEY_GAP_MS;
}
