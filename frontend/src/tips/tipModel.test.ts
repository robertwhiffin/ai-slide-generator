/**
 * tipModel: the pure model behind the "Did you know?" weekly tip popup
 * (plan docs/superpowers/plans/2026-12-04-did-you-know-tips.md, Task 1, as
 * amended by PLAN-CORRECTIONS C4 and C5).
 *
 * No node-environment docblock (Vitest reads that tag from any leading
 * comment, so it is not spelt out here): src/test/setup.ts touches
 * `Element.prototype`, which does not exist under node, so the file would not
 * load. Instead every test runs against a Map-backed fake storage seeded with
 * the state under test, and an afterEach checks the global (jsdom)
 * `localStorage` stayed empty, so a model that reads or writes the global
 * storage instead of the one it is handed goes red.
 *
 * Every expected value is a literal from the brief. Storage keys are written
 * as literal strings in the storage tests, so a wrong key constant that is
 * used consistently still goes red. The fake storage stores exactly what it
 * is given (no string coercion), so a non-string write goes red too.
 *
 * Additions beyond the brief's Step 1 list (each pins a rule the brief's
 * Step 3, the interface, C5 or the Review Focus already states):
 *  - parseTips: ids that a loose or unanchored regex lets through
 *    (`-deck`, `deck-`, `deck--prompts`, ...) and non-string ids that
 *    `RegExp.test` would coerce to a matching string (missing, `null`, `5`,
 *    `['a']`); missing or non-string titles and bodies; a non-array that a
 *    plain `for` loop over `.length` would accept (`{}`, an array-like);
 *    word counting split on any run of whitespace (Step 3's
 *    `body.trim().split(/\s+/)`); field errors name the index and id
 *    (interface); every entry is checked, not just the first; the output is
 *    new objects carrying only the four fields (C5).
 *  - readTimestamp: anything `Number()` or `parseInt()` would accept but
 *    `/^\d+$/` refuses (` 5`, `5 `, `+5`, `1e3`, `0x10`), `0`, and "future"
 *    judged against the `now` argument, not the clock.
 *  - parseHistory: `'null'` and other non-object JSON (C5), and every kind of
 *    value that is not a finite number > 0 (C5).
 *  - nextTip: array order, not id order; `constructor` is unseen with `{}`
 *    (C5).
 *  - Storage-level runs of Review Focus 1 (garbage/future values) and 2 (a
 *    retired tip), and a simulated month showing one tip a week in rotation.
 *
 * Sabotage notes (each turns the named tests red):
 *  - `history[id] !== undefined` or `id in history` in nextTip -> the
 *    `constructor` tests.
 *  - A plain-object `seen` map for duplicates in parseTips -> "accepts a
 *    single tip whose id is constructor".
 *  - Forget the `v !== null` guard in parseHistory -> `'null'`.
 *  - `parseInt`/`Number` instead of `/^\d+$/` -> the readTimestamp table.
 *  - `Date.now()` instead of `now` -> "judges future against now" and the
 *    isTipDue boundaries.
 *  - `Math.max(lastTipShownAt, clockStart)` as the anchor -> "lastTipShownAt
 *    wins even when the clock is more recent".
 *  - `>` instead of `>=` for either interval -> the exact-boundary tests.
 *  - Ties to the later tip, or rotation by id -> the nextTip table.
 *  - Spread the raw entry in parseTips -> "returns new objects".
 */
import { describe, it, expect, vi, afterEach } from 'vitest';
import {
  TIP_INTERVAL_MS,
  SURVEY_GAP_MS,
  TIP_CLOCK_START_KEY,
  TIP_LAST_SHOWN_KEY,
  TIP_HISTORY_KEY,
  SURVEY_LAST_SHOWN_KEY,
  TIP_BODY_MAX_WORDS,
  parseTips,
  readTimestamp,
  parseHistory,
  readTipTiming,
  isTipDue,
  nextTip,
  recordTipShown,
  recordTipSeen,
  startClockIfNeeded,
  surveyBlockedByTip,
  type Tip,
  type TipStorage,
  type TipTiming,
} from './tipModel';

const DAY = 86_400_000;
const NOW = Date.UTC(2026, 11, 4);

// The model uses only the TipStorage it is handed, never the global one.
afterEach(() => {
  const leaked = globalThis.localStorage?.length ?? 0;
  globalThis.localStorage?.clear();
  expect(leaked).toBe(0);
});

// The storage keys, as literals (the constants are pinned separately).
const CLOCK = 'tellr-tips-clock-start';
const LAST = 'tellr-tip-last-shown';
const HISTORY = 'tellr-tips-shown';
const SURVEY = 'tellr_survey_last_shown';

/** A Map-backed TipStorage that records every write. */
function fakeStorage(seed: Record<string, string> = {}) {
  const map = new Map<string, unknown>(Object.entries(seed));
  const getItem = vi.fn((key: string): string | null =>
    map.has(key) ? (map.get(key) as string) : null,
  );
  const setItem = vi.fn((key: string, value: string): void => {
    map.set(key, value);
  });
  const storage: TipStorage = { getItem, setItem };
  return { storage, map, getItem, setItem };
}

/** The history the fake storage holds, parsed. */
function storedHistory(map: Map<string, unknown>): unknown {
  const raw = map.get(HISTORY);
  expect(typeof raw).toBe('string');
  return JSON.parse(raw as string);
}

/** A plain (or null-prototype) object whose own entries are exactly `expected`. */
function expectHistory(actual: unknown, expected: Record<string, number>): void {
  expect(typeof actual).toBe('object');
  expect(actual).not.toBeNull();
  expect(Array.isArray(actual)).toBe(false);
  expect({ ...(actual as object) }).toStrictEqual(expected);
}

const timing = (over: Partial<TipTiming> = {}): TipTiming => ({
  clockStart: null,
  lastTipShownAt: null,
  lastSurveyShownAt: null,
  ...over,
});

const tip = (id: string): Tip => ({ id, title: `Title ${id}`, body: 'Do y.', screenshot: false });

/** A raw tips.json entry that parses cleanly, with fields overridden. */
const raw = (id: string = 'deck-prompts', over: Record<string, unknown> = {}) => ({
  id,
  title: 'You can x',
  body: 'Do y.',
  ...over,
});

/** `raw(id)` with one field removed. */
function rawWithout(key: 'id' | 'title' | 'body', id: string = 'deck-prompts') {
  const entry: Record<string, unknown> = raw(id);
  delete entry[key];
  return entry;
}

/** A body of `n` words that ends in a period, words joined by `sep`. */
function wordsBody(n: number, sep: string = ' '): string {
  const words = Array.from({ length: n }, (_, i) => `word${i}`);
  return `${words.join(sep)}.`;
}

describe('constants', () => {
  it('has a 7-day tip interval and a 3-day survey gap', () => {
    expect(TIP_INTERVAL_MS).toBe(604_800_000);
    expect(TIP_INTERVAL_MS).toBe(7 * DAY);
    expect(SURVEY_GAP_MS).toBe(259_200_000);
    expect(SURVEY_GAP_MS).toBe(3 * DAY);
  });

  it('uses the agreed storage keys, keeping the survey key unchanged', () => {
    expect(TIP_CLOCK_START_KEY).toBe('tellr-tips-clock-start');
    expect(TIP_LAST_SHOWN_KEY).toBe('tellr-tip-last-shown');
    expect(TIP_HISTORY_KEY).toBe('tellr-tips-shown');
    expect(SURVEY_LAST_SHOWN_KEY).toBe('tellr_survey_last_shown');
  });

  it('caps a tip body at 25 words', () => {
    expect(TIP_BODY_MAX_WORDS).toBe(25);
  });
});

describe('parseTips', () => {
  it('returns the tip with screenshot false when screenshot is absent', () => {
    expect(parseTips([{ id: 'deck-prompts', title: 'You can x', body: 'Do y.' }])).toStrictEqual([
      { id: 'deck-prompts', title: 'You can x', body: 'Do y.', screenshot: false },
    ]);
  });

  it('keeps screenshot: true as true', () => {
    expect(
      parseTips([{ id: 'deck-prompts', title: 'You can x', body: 'Do y.', screenshot: true }]),
    ).toStrictEqual([{ id: 'deck-prompts', title: 'You can x', body: 'Do y.', screenshot: true }]);
  });

  it('keeps an explicit screenshot: false as false', () => {
    expect(
      parseTips([{ id: 'deck-prompts', title: 'You can x', body: 'Do y.', screenshot: false }]),
    ).toStrictEqual([{ id: 'deck-prompts', title: 'You can x', body: 'Do y.', screenshot: false }]);
  });

  it('returns every tip, in input order', () => {
    expect(
      parseTips([
        { id: 'save-points', title: 'Save points', body: 'Go back.', screenshot: true },
        { id: 'deck-prompts', title: 'Deck prompts', body: 'Reuse one.' },
        { id: 'agent-profiles', title: 'Agent profiles', body: 'Save one.' },
      ]),
    ).toStrictEqual([
      { id: 'save-points', title: 'Save points', body: 'Go back.', screenshot: true },
      { id: 'deck-prompts', title: 'Deck prompts', body: 'Reuse one.', screenshot: false },
      { id: 'agent-profiles', title: 'Agent profiles', body: 'Save one.', screenshot: false },
    ]);
  });

  it('returns new objects carrying only id, title, body and screenshot (C5)', () => {
    const input = {
      id: 'deck-prompts',
      title: 'You can x',
      body: 'Do y.',
      screenshot: true,
      image: 'deck-prompts.png',
      note: 'extra',
    };
    const [out] = parseTips([input]);
    expect(out).toStrictEqual({ id: 'deck-prompts', title: 'You can x', body: 'Do y.', screenshot: true });
    expect(out).not.toBe(input);
    expect(Object.keys(out).sort()).toEqual(['body', 'id', 'screenshot', 'title']);
  });

  it('accepts a single tip whose id is "constructor" (not a duplicate via Object.prototype, C5)', () => {
    expect(parseTips([raw('constructor')])).toStrictEqual([
      { id: 'constructor', title: 'You can x', body: 'Do y.', screenshot: false },
    ]);
  });

  it.each(['a', '7', 'tip2', 'deck-prompts', 'a-b-c', '2-b', 'image-library'])(
    'accepts the kebab-case id %j',
    (id) => {
      expect(parseTips([raw(id)]).map((t) => t.id)).toEqual([id]);
    },
  );

  it('accepts a body of exactly 25 words', () => {
    const body = wordsBody(25);
    expect(body.split(' ')).toHaveLength(25);
    expect(parseTips([raw('deck-prompts', { body })])).toStrictEqual([
      { id: 'deck-prompts', title: 'You can x', body, screenshot: false },
    ]);
  });

  it('throws for a 26-word body', () => {
    const body = wordsBody(26);
    expect(body.split(' ')).toHaveLength(26);
    expect(() => parseTips([raw('deck-prompts', { body })])).toThrow();
  });

  it('counts words across any run of whitespace', () => {
    const roomy25 = wordsBody(25, '  ');
    const lines25 = wordsBody(25, '\n');
    const lines26 = wordsBody(26, '\n');
    const tabs26 = wordsBody(26, '\t');
    expect(parseTips([raw('a', { body: roomy25 })])[0].body).toBe(roomy25);
    expect(parseTips([raw('a', { body: lines25 })])[0].body).toBe(lines25);
    expect(() => parseTips([raw('a', { body: lines26 })])).toThrow();
    expect(() => parseTips([raw('a', { body: tabs26 })])).toThrow();
  });

  it.each<[string, unknown]>([
    ['null', null],
    ['undefined', undefined],
    ['an empty object', {}],
    ['an array-like object', { 0: raw(), length: 1 }],
    ['a JSON string', '[]'],
    ['a number', 42],
  ])('throws for a non-array: %s', (_label, value) => {
    expect(() => parseTips(value)).toThrow();
  });

  it.each<[string, unknown]>([
    ['null', null],
    ['undefined', undefined],
    ['a string', 'deck-prompts'],
    ['a number', 42],
    ['a boolean', true],
  ])('throws for a non-object entry: %s', (_label, entry) => {
    expect(() => parseTips([entry])).toThrow();
  });

  it('names the index of a non-object entry', () => {
    expect(() => parseTips([raw('t-a'), raw('t-b'), null])).toThrowError(/\b2\b/);
  });

  it.each([
    'Deck_Prompts',
    '',
    'Deck',
    'deck_prompts',
    'deck prompts',
    '-deck',
    'deck-',
    'deck--prompts',
    ' deck',
    'deck\n',
  ])('throws for the id %j', (id) => {
    expect(() => parseTips([raw(id)])).toThrow();
  });

  it.each<[string, unknown]>([
    ['null', null],
    ['a number', 5],
    ['an array', ['a']],
  ])('throws for a non-string id: %s', (_label, id) => {
    expect(() => parseTips([raw('a', { id })])).toThrow();
  });

  it('throws for a missing id', () => {
    expect(() => parseTips([rawWithout('id')])).toThrow();
  });

  it('names the index and the id of an invalid id', () => {
    const run = () => parseTips([raw('t-a'), raw('t-b'), raw('Deck_Prompts')]);
    expect(run).toThrowError(/\b2\b/);
    expect(run).toThrowError('Deck_Prompts');
  });

  it('throws for a duplicate id, naming the id', () => {
    const run = () => parseTips([raw('save-points'), raw('deck-prompts'), raw('save-points')]);
    expect(run).toThrow();
    expect(run).toThrowError('save-points');
  });

  it.each(['', '   ', '\t\n'])('throws for the empty or whitespace title %j', (title) => {
    expect(() => parseTips([raw('a', { title })])).toThrow();
  });

  it.each(['You can x.', 'You can x...', '.'])('throws for the title %j, which ends in a period', (title) => {
    expect(() => parseTips([raw('a', { title })])).toThrow();
  });

  it('throws for a missing or non-string title', () => {
    expect(() => parseTips([rawWithout('title')])).toThrow();
    expect(() => parseTips([raw('a', { title: 5 })])).toThrow();
    expect(() => parseTips([raw('a', { title: null })])).toThrow();
  });

  it.each(['', '   '])('throws for the empty body %j', (body) => {
    expect(() => parseTips([raw('a', { body })])).toThrow();
  });

  it.each(['Do y', 'Do y!', 'Do y?'])('throws for the body %j, which does not end in a period', (body) => {
    expect(() => parseTips([raw('a', { body })])).toThrow();
  });

  it('throws for a missing or non-string body', () => {
    expect(() => parseTips([rawWithout('body')])).toThrow();
    expect(() => parseTips([raw('a', { body: 5 })])).toThrow();
    expect(() => parseTips([raw('a', { body: null })])).toThrow();
  });

  it.each<[string, unknown]>([
    ['the string "yes"', 'yes'],
    ['the string "true"', 'true'],
    ['the number 1', 1],
    ['the number 0', 0],
  ])('throws for a screenshot of %s', (_label, screenshot) => {
    expect(() => parseTips([raw('a', { screenshot })])).toThrow();
  });

  it.each<[string, Record<string, unknown>]>([
    ['an empty title', { title: '' }],
    ['a title ending in a period', { title: 'You can x.' }],
    ['an empty body', { body: '' }],
    ['a body not ending in a period', { body: 'Do y' }],
    ['a 26-word body', { body: wordsBody(26) }],
    ['a screenshot of "yes"', { screenshot: 'yes' }],
  ])('checks every entry and names the index and id for %s', (_label, over) => {
    const run = () => parseTips([raw('t-a'), raw('t-b'), raw('t-c'), raw('bad-tip', over)]);
    expect(run).toThrowError(/\b3\b/);
    expect(run).toThrowError('bad-tip');
  });
});

describe('readTimestamp', () => {
  it('reads a decimal epoch-ms string', () => {
    expect(readTimestamp('1700000000000', NOW)).toBe(1700000000000);
  });

  it('accepts a time equal to now', () => {
    expect(readTimestamp(String(NOW), NOW)).toBe(NOW);
  });

  it('accepts 1, the smallest positive time', () => {
    expect(readTimestamp('1', NOW)).toBe(1);
  });

  it.each<string | null>([
    null,
    '',
    'abc',
    '-5',
    '1.5',
    '12abc',
    String(NOW + 1),
    '0',
    ' 5',
    '5 ',
    '5\n',
    '+5',
    '1e3',
    '0x10',
    'Infinity',
    'NaN',
  ])('treats %j as missing when now = NOW', (value) => {
    expect(readTimestamp(value, NOW)).toBeNull();
  });

  it('judges "in the future" against the now it is given', () => {
    expect(readTimestamp('1700000000000', 1700000000000)).toBe(1700000000000);
    expect(readTimestamp('1700000000000', 1699999999999)).toBeNull();
    expect(readTimestamp(String(NOW + 1), NOW + 1)).toBe(NOW + 1);
  });
});

describe('parseHistory', () => {
  it('keeps only entries whose value is a positive number', () => {
    expectHistory(parseHistory('{"a":5,"b":"x","c":-1}'), { a: 5 });
  });

  it.each<string | null>([null, 'null', '[1,2]', 'not json', '"str"', '', '5', 'true', '{"x":"y"}', '{}'])(
    'gives {} for %j',
    (value) => {
      expectHistory(parseHistory(value), {});
    },
  );

  it('drops zero, negative, non-finite, string, null, boolean, array and object values (C5)', () => {
    expectHistory(
      parseHistory(
        '{"zero":0,"neg":-1,"inf":1e400,"str":"5","nul":null,"bool":true,"arr":[5],"obj":{"v":5},' +
          '"ok":1796342400000,"frac":1.5}',
      ),
      { ok: 1796342400000, frac: 1.5 },
    );
  });

  it('keeps an own "constructor" entry', () => {
    expectHistory(parseHistory('{"constructor":5,"b":"x"}'), { constructor: 5 });
  });
});

describe('isTipDue (now = NOW)', () => {
  it('is false with no anchor at all', () => {
    expect(isTipDue(timing(), NOW)).toBe(false);
  });

  it('is true exactly 7 days after the clock started, and false 1 ms earlier', () => {
    expect(isTipDue(timing({ clockStart: NOW - 7 * DAY }), NOW)).toBe(true);
    expect(isTipDue(timing({ clockStart: NOW - 7 * DAY + 1 }), NOW)).toBe(false);
  });

  it('is true exactly 7 days after the last tip with no clock, and false 1 ms earlier', () => {
    expect(isTipDue(timing({ lastTipShownAt: NOW - 7 * DAY }), NOW)).toBe(true);
    expect(isTipDue(timing({ lastTipShownAt: NOW - 7 * DAY + 1 }), NOW)).toBe(false);
  });

  it('lets lastTipShownAt win over an older clockStart', () => {
    expect(isTipDue(timing({ lastTipShownAt: NOW - 6 * DAY, clockStart: NOW - 30 * DAY }), NOW)).toBe(false);
  });

  it('lets lastTipShownAt win even when the clock is more recent', () => {
    expect(isTipDue(timing({ lastTipShownAt: NOW - 8 * DAY, clockStart: NOW - DAY }), NOW)).toBe(true);
  });

  it('holds a due tip until 3 days after the survey (clock anchor)', () => {
    const anchor = { clockStart: NOW - 8 * DAY };
    expect(isTipDue(timing({ ...anchor, lastSurveyShownAt: NOW - 3 * DAY + 1 }), NOW)).toBe(false);
    expect(isTipDue(timing({ ...anchor, lastSurveyShownAt: NOW - 3 * DAY }), NOW)).toBe(true);
    expect(isTipDue(timing({ ...anchor, lastSurveyShownAt: null }), NOW)).toBe(true);
  });

  it('holds a due tip until 3 days after the survey (last-tip anchor)', () => {
    const anchor = { lastTipShownAt: NOW - 8 * DAY };
    expect(isTipDue(timing({ ...anchor, lastSurveyShownAt: NOW - 3 * DAY + 1 }), NOW)).toBe(false);
    expect(isTipDue(timing({ ...anchor, lastSurveyShownAt: NOW - 3 * DAY }), NOW)).toBe(true);
  });

  it('is not made due by an old survey', () => {
    expect(isTipDue(timing({ clockStart: NOW - 6 * DAY, lastSurveyShownAt: NOW - 30 * DAY }), NOW)).toBe(false);
  });
});

describe('nextTip', () => {
  const A = tip('a');
  const B = tip('b');
  const C = tip('c');
  const TIPS = [A, B, C];

  it('returns the first tip with no history entry', () => {
    expect(nextTip(TIPS, {})).toStrictEqual(A);
    expect(nextTip(TIPS, { a: 1 })).toStrictEqual(B);
    expect(nextTip(TIPS, { a: 1, b: 2 })).toStrictEqual(C);
  });

  it('prefers an unseen tip over seen tips with older timestamps', () => {
    expect(nextTip(TIPS, { a: 1, c: 2 })).toStrictEqual(B);
  });

  it('goes by array order, not id order', () => {
    expect(nextTip([C, A, B], {})).toStrictEqual(C);
    expect(nextTip([C, A, B], { c: 1 })).toStrictEqual(A);
  });

  it('returns the least recently shown tip once every tip has been shown', () => {
    expect(nextTip(TIPS, { a: 30, b: 10, c: 20 })).toStrictEqual(B);
    expect(nextTip(TIPS, { a: 30, b: 20, c: 10 })).toStrictEqual(C);
  });

  it('breaks a tie towards the earlier tip in the array', () => {
    expect(nextTip(TIPS, { a: 5, b: 5, c: 9 })).toStrictEqual(A);
    expect(nextTip(TIPS, { a: 9, b: 5, c: 5 })).toStrictEqual(B);
    expect(nextTip([C, A, B], { a: 5, b: 9, c: 5 })).toStrictEqual(C);
  });

  it('ignores a history id that is not in the tips', () => {
    expect(nextTip(TIPS, { zzz: 1, a: 2, b: 3, c: 4 })).toStrictEqual(A);
  });

  it('returns null with no tips', () => {
    expect(nextTip([], {})).toBeNull();
    expect(nextTip([], { a: 1 })).toBeNull();
  });

  it('treats a tip with id "constructor" as unseen when the history has no own entry for it (C5)', () => {
    const ctor = tip('constructor');
    expect(nextTip([ctor, B], {})).toStrictEqual(ctor);
    expect(nextTip([B, ctor], { b: 5 })).toStrictEqual(ctor);
  });

  it('reads a seen "constructor" tip by its own history entry', () => {
    const ctor = tip('constructor');
    expect(nextTip([ctor, B], { constructor: 9, b: 5 })).toStrictEqual(B);
    expect(nextTip([ctor, B], { constructor: 5, b: 9 })).toStrictEqual(ctor);
  });
});

describe('recordTipShown', () => {
  it('writes the last-shown time and a history of just this tip into empty storage', () => {
    const { storage, map } = fakeStorage();
    recordTipShown(storage, 'b', NOW);
    expect(map.get(LAST)).toBe(String(NOW));
    expect(storedHistory(map)).toStrictEqual({ b: NOW });
    expect([...map.keys()].sort()).toEqual([HISTORY, LAST].sort());
  });

  it('keeps the entries already in the history', () => {
    const { storage, map } = fakeStorage({ [HISTORY]: JSON.stringify({ a: 100, c: 200 }) });
    recordTipShown(storage, 'b', NOW);
    expect(storedHistory(map)).toStrictEqual({ a: 100, c: 200, b: NOW });
    expect(map.get(LAST)).toBe(String(NOW));
  });

  it("replaces the tip's own earlier entry", () => {
    const { storage, map } = fakeStorage({ [HISTORY]: JSON.stringify({ a: 100, b: 200 }) });
    recordTipShown(storage, 'b', NOW);
    expect(storedHistory(map)).toStrictEqual({ a: 100, b: NOW });
  });

  it('overwrites an older last-shown time and leaves the clock and survey keys alone', () => {
    const { storage, map } = fakeStorage({
      [LAST]: String(NOW - 8 * DAY),
      [CLOCK]: String(NOW - 30 * DAY),
      [SURVEY]: String(NOW - 10 * DAY),
    });
    recordTipShown(storage, 'b', NOW);
    expect(map.get(LAST)).toBe(String(NOW));
    expect(map.get(CLOCK)).toBe(String(NOW - 30 * DAY));
    expect(map.get(SURVEY)).toBe(String(NOW - 10 * DAY));
  });

  it.each(['[1,2]', 'not json', '{"x":"y"}', 'null', '"str"'])(
    'replaces the garbage history %j with just this tip',
    (garbage) => {
      const { storage, map } = fakeStorage({ [HISTORY]: garbage });
      recordTipShown(storage, 'b', NOW);
      expect(storedHistory(map)).toStrictEqual({ b: NOW });
      expect(map.get(LAST)).toBe(String(NOW));
    },
  );

  it('drops the invalid entries of a partly valid history and keeps the valid ones', () => {
    const { storage, map } = fakeStorage({ [HISTORY]: '{"a":5,"x":"y","z":-1}' });
    recordTipShown(storage, 'b', NOW);
    expect(storedHistory(map)).toStrictEqual({ a: 5, b: NOW });
  });
});

/**
 * A tip read by paging through the popup counts as seen, so the weekly popup moves on to a tip
 * the user has not read, but it is not the weekly tip: the weekly clock (tellr-tip-last-shown)
 * and the clock start stay as they were. Sabotage: write LAST too, or replace the history.
 */
describe('recordTipSeen', () => {
  it('adds the tip to the history and writes nothing else', () => {
    const { storage, map } = fakeStorage({ [HISTORY]: JSON.stringify({ a: 100 }) });
    recordTipSeen(storage, 'b', NOW);
    expect(storedHistory(map)).toStrictEqual({ a: 100, b: NOW });
    expect([...map.keys()]).toEqual([HISTORY]);
  });

  it('leaves the weekly clock, the clock start and the survey time alone', () => {
    const { storage, map } = fakeStorage({
      [LAST]: String(NOW - 2 * DAY),
      [CLOCK]: String(NOW - 30 * DAY),
      [SURVEY]: String(NOW - 10 * DAY),
    });
    recordTipSeen(storage, 'b', NOW);
    expect(map.get(LAST)).toBe(String(NOW - 2 * DAY));
    expect(map.get(CLOCK)).toBe(String(NOW - 30 * DAY));
    expect(map.get(SURVEY)).toBe(String(NOW - 10 * DAY));
    expect(storedHistory(map)).toStrictEqual({ b: NOW });
  });

  it("replaces the tip's own earlier entry", () => {
    const { storage, map } = fakeStorage({ [HISTORY]: JSON.stringify({ a: 100, b: 200 }) });
    recordTipSeen(storage, 'b', NOW);
    expect(storedHistory(map)).toStrictEqual({ a: 100, b: NOW });
  });
});

describe('startClockIfNeeded', () => {
  it('starts the clock at now when neither the clock nor a last-shown time is stored', () => {
    const { storage, map } = fakeStorage();
    startClockIfNeeded(storage, NOW);
    expect(map.get(CLOCK)).toBe(String(NOW));
    expect([...map.keys()]).toEqual([CLOCK]);
  });

  it('leaves an existing valid clock alone', () => {
    const { storage, map, setItem } = fakeStorage({ [CLOCK]: String(NOW - 2 * DAY) });
    startClockIfNeeded(storage, NOW);
    expect(setItem).not.toHaveBeenCalled();
    expect(map.get(CLOCK)).toBe(String(NOW - 2 * DAY));
  });

  it('leaves a valid clock alone even when the last-shown time is garbage', () => {
    const { storage, setItem } = fakeStorage({ [CLOCK]: String(NOW - 2 * DAY), [LAST]: 'abc' });
    startClockIfNeeded(storage, NOW);
    expect(setItem).not.toHaveBeenCalled();
  });

  it('writes nothing when a valid last-shown time is stored and the clock is missing', () => {
    const { storage, map, setItem } = fakeStorage({ [LAST]: String(NOW - 2 * DAY) });
    startClockIfNeeded(storage, NOW);
    expect(setItem).not.toHaveBeenCalled();
    expect(map.has(CLOCK)).toBe(false);
  });

  it('writes nothing when both the clock and the last-shown time are valid', () => {
    const { storage, setItem } = fakeStorage({ [CLOCK]: String(NOW - 9 * DAY), [LAST]: String(NOW - 2 * DAY) });
    startClockIfNeeded(storage, NOW);
    expect(setItem).not.toHaveBeenCalled();
  });

  it.each(['abc', '-5', '', String(NOW + DAY)])(
    'overwrites the unreadable clock %j when the last-shown time is also missing',
    (badClock) => {
      const { storage, map } = fakeStorage({ [CLOCK]: badClock });
      startClockIfNeeded(storage, NOW);
      expect(map.get(CLOCK)).toBe(String(NOW));
    },
  );

  it('starts the clock when both the clock and the last-shown time are garbage', () => {
    const { storage, map } = fakeStorage({ [CLOCK]: 'abc', [LAST]: '-5' });
    startClockIfNeeded(storage, NOW);
    expect(map.get(CLOCK)).toBe(String(NOW));
    expect(map.get(LAST)).toBe('-5');
  });
});

describe('readTipTiming', () => {
  it('reads all three keys', () => {
    const { storage, setItem } = fakeStorage({
      [CLOCK]: String(NOW - 10 * DAY),
      [LAST]: String(NOW - 8 * DAY),
      [SURVEY]: String(NOW - 4 * DAY),
    });
    expect(readTipTiming(storage, NOW)).toStrictEqual({
      clockStart: NOW - 10 * DAY,
      lastTipShownAt: NOW - 8 * DAY,
      lastSurveyShownAt: NOW - 4 * DAY,
    });
    expect(setItem).not.toHaveBeenCalled();
  });

  it('gives nulls for empty storage', () => {
    const { storage } = fakeStorage();
    expect(readTipTiming(storage, NOW)).toStrictEqual({
      clockStart: null,
      lastTipShownAt: null,
      lastSurveyShownAt: null,
    });
  });

  it('reads each key through readTimestamp (garbage and future values are null)', () => {
    const { storage } = fakeStorage({ [CLOCK]: 'abc', [LAST]: '-5', [SURVEY]: String(NOW + 1) });
    expect(readTipTiming(storage, NOW)).toStrictEqual({
      clockStart: null,
      lastTipShownAt: null,
      lastSurveyShownAt: null,
    });
  });

  it('passes its now through to readTimestamp', () => {
    const { storage } = fakeStorage({
      [CLOCK]: String(NOW - 10 * DAY),
      [LAST]: String(NOW - 8 * DAY),
      [SURVEY]: String(NOW - 4 * DAY),
    });
    expect(readTipTiming(storage, NOW - 9 * DAY)).toStrictEqual({
      clockStart: NOW - 10 * DAY,
      lastTipShownAt: null,
      lastSurveyShownAt: null,
    });
  });
});

describe('surveyBlockedByTip (now = NOW)', () => {
  it('does not block when no tip has been shown', () => {
    expect(surveyBlockedByTip(null, NOW)).toBe(false);
  });

  it('blocks until exactly 3 days after the last tip', () => {
    expect(surveyBlockedByTip(NOW, NOW)).toBe(true);
    expect(surveyBlockedByTip(NOW - 3 * DAY + 1, NOW)).toBe(true);
    expect(surveyBlockedByTip(NOW - 3 * DAY, NOW)).toBe(false);
    expect(surveyBlockedByTip(NOW - 30 * DAY, NOW)).toBe(false);
  });

  it('measures the gap from the now it is given', () => {
    expect(surveyBlockedByTip(NOW, NOW + 3 * DAY - 1)).toBe(true);
    expect(surveyBlockedByTip(NOW, NOW + 3 * DAY)).toBe(false);
  });
});

describe('through storage', () => {
  const TIPS = [tip('a'), tip('b'), tip('c')];

  const dueAt = (storage: TipStorage, now: number) => isTipDue(readTipTiming(storage, now), now);
  const pick = (storage: TipStorage) => nextTip(TIPS, parseHistory(storage.getItem(HISTORY)));

  describe('Review Focus 1: garbage or future values are treated as missing', () => {
    it.each(['abc', '-5', String(NOW + 365 * DAY)])(
      'a last-shown time of %j with no clock: the clock starts now and the tip waits a full week',
      (badLast) => {
        const { storage, map } = fakeStorage({ [LAST]: badLast });
        expect(() => startClockIfNeeded(storage, NOW)).not.toThrow();
        expect(map.get(CLOCK)).toBe(String(NOW));
        expect(dueAt(storage, NOW)).toBe(false);
        expect(dueAt(storage, NOW + 7 * DAY - 1)).toBe(false);
        expect(dueAt(storage, NOW + 7 * DAY)).toBe(true);
      },
    );

    it('a last-shown time 1 day in the future: once it is no longer future it is the anchor', () => {
      const { storage, map } = fakeStorage({ [LAST]: String(NOW + DAY) });
      startClockIfNeeded(storage, NOW);
      expect(map.get(CLOCK)).toBe(String(NOW));
      expect(dueAt(storage, NOW)).toBe(false);
      expect(dueAt(storage, NOW + 7 * DAY)).toBe(false);
      expect(dueAt(storage, NOW + 8 * DAY - 1)).toBe(false);
      expect(dueAt(storage, NOW + 8 * DAY)).toBe(true);
    });

    it('a garbage last-shown time falls back to the clock', () => {
      const six = fakeStorage({ [LAST]: 'abc', [CLOCK]: String(NOW - 6 * DAY) });
      const seven = fakeStorage({ [LAST]: 'abc', [CLOCK]: String(NOW - 7 * DAY) });
      expect(dueAt(six.storage, NOW)).toBe(false);
      expect(dueAt(seven.storage, NOW)).toBe(true);
    });

    it('a future last-shown time is ignored in favour of an old clock', () => {
      const { storage } = fakeStorage({ [LAST]: String(NOW + DAY), [CLOCK]: String(NOW - 30 * DAY) });
      expect(dueAt(storage, NOW)).toBe(true);
    });

    it.each(['[1,2]', '{"x":"y"}', 'null', 'not json'])(
      'a history of %j: rotation starts at the first tip and the next write replaces it',
      (garbage) => {
        const { storage, map } = fakeStorage({ [HISTORY]: garbage });
        expect(pick(storage)).toStrictEqual(TIPS[0]);
        recordTipShown(storage, 'a', NOW);
        expect(storedHistory(map)).toStrictEqual({ a: NOW });
        expect(pick(storage)).toStrictEqual(TIPS[1]);
      },
    );

    it('a recent survey key holds the tip until the 3-day gap has passed', () => {
      const { storage } = fakeStorage({ [CLOCK]: String(NOW - 30 * DAY), [SURVEY]: String(NOW - 2 * DAY) });
      expect(dueAt(storage, NOW)).toBe(false);
      expect(dueAt(storage, NOW + DAY - 1)).toBe(false);
      expect(dueAt(storage, NOW + DAY)).toBe(true);
    });
  });

  describe('Review Focus 2: a retired tip was the last one shown', () => {
    it('the weekly gap still runs from the last-shown time, and rotation skips the unknown id', () => {
      const { storage, map } = fakeStorage({
        [CLOCK]: String(NOW - 60 * DAY),
        [LAST]: String(NOW - 6 * DAY),
        [HISTORY]: JSON.stringify({ a: NOW - 20 * DAY, b: NOW - 13 * DAY, 'old-tip': NOW - 6 * DAY }),
      });
      expect(dueAt(storage, NOW)).toBe(false);
      expect(dueAt(storage, NOW + DAY - 1)).toBe(false);
      expect(dueAt(storage, NOW + DAY)).toBe(true);
      expect(pick(storage)).toStrictEqual(TIPS[2]);
      recordTipShown(storage, 'c', NOW + DAY);
      expect(storedHistory(map)).toStrictEqual({
        a: NOW - 20 * DAY,
        b: NOW - 13 * DAY,
        'old-tip': NOW - 6 * DAY,
        c: NOW + DAY,
      });
    });

    it('with every current tip seen, rotation picks the least recent current tip', () => {
      const { storage } = fakeStorage({
        [LAST]: String(NOW - 7 * DAY),
        [HISTORY]: JSON.stringify({ a: NOW - 28 * DAY, b: NOW - 21 * DAY, c: NOW - 14 * DAY, 'old-tip': NOW - 7 * DAY }),
      });
      expect(dueAt(storage, NOW - 1)).toBe(false);
      expect(dueAt(storage, NOW)).toBe(true);
      expect(pick(storage)).toStrictEqual(TIPS[0]);
    });
  });

  it('a "constructor" tip recorded through storage counts as seen (C5)', () => {
    const tips = [tip('constructor'), tip('b')];
    const { storage } = fakeStorage();
    expect(nextTip(tips, parseHistory(storage.getItem(HISTORY)))).toStrictEqual(tips[0]);
    recordTipShown(storage, 'constructor', NOW);
    expect(nextTip(tips, parseHistory(storage.getItem(HISTORY)))).toStrictEqual(tips[1]);
  });

  it('a simulated month of daily loads shows one tip a week, in rotation', () => {
    const { storage } = fakeStorage();
    const shown: Array<[number, string]> = [];
    for (let day = 0; day <= 29; day += 1) {
      const now = NOW + day * DAY;
      startClockIfNeeded(storage, now);
      if (isTipDue(readTipTiming(storage, now), now)) {
        const next = pick(storage);
        expect(next).not.toBeNull();
        recordTipShown(storage, (next as Tip).id, now);
        shown.push([day, (next as Tip).id]);
      }
    }
    expect(shown).toEqual([
      [7, 'a'],
      [14, 'b'],
      [21, 'c'],
      [28, 'a'],
    ]);
    expect(storage.getItem(CLOCK)).toBe(String(NOW));
  });
});
