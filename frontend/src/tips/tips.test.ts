/**
 * tips: the bundled "Did you know?" tips and their screenshots (plan
 * docs/superpowers/plans/2026-12-04-did-you-know-tips.md, Task 2, as amended
 * by PLAN-CORRECTIONS C4, C7 and R2).
 *
 * This is the unit test that validates tips.json and images/ from now on:
 * every tip parses, every screenshot tip has its image, and no image is left
 * without a screenshot tip.
 *
 * Vacuous until Task 7 adds the first PNG (every starter tip ships with
 * `screenshot: false`, and images/ holds only .gitkeep):
 *  - "gives a URL ending in /<id>.png for every bundled screenshot tip"
 *  - "gives a URL for an image file only when screenshot is true"
 *  - "has no orphan images"
 * They are real checks: each bites as soon as a PNG or a `screenshot: true`
 * exists. Until then a `tipImageUrl` that always returns null passes this
 * file; the null cases below that bite today are the fabricated tip with no
 * image file and every bundled `screenshot: false` tip.
 *
 * Tip copy is not pinned: Step 3 may reword any tip (C7 rewords tips 1 and 5
 * and may drop tip 5). What is pinned is structure the spec and plan fix: the
 * tips start with external-tools, paste-image (the spec's "Tips 1-3 must
 * ship", less tip 3, deck-prompts, which the owner dropped on 2026-12-04
 * because Agent decks ignore the deck prompt, pending a Deck Prompts rework);
 * the spec's starter ids that remain come first and in spec order (order
 * means order added); later tips (appended by release-tellr) may follow; and
 * there are more than three tips (spec: "a starter set of more than three
 * tips"). Retiring tip 1 or 2 later is an owner decision that edits this list
 * along with tips.json.
 *
 * TIPS is also checked against a stand-in tips.json (vi.doMock of the JSON
 * module, then a fresh import of ./tips), so TIPS has to follow the file:
 * a hard-coded copy of today's tips, a reorder or an unparsed cast goes red.
 * This assumes tips.ts default-imports './tips.json', as the brief says.
 *
 * Additions beyond the brief's Step 1 list:
 *  - The stand-in tips.json cases above.
 *  - The starter-structure test above.
 *  - Two copy rules parseTips cannot check: the body is one sentence (no
 *    `.`, `!` or `?` followed by a space inside it), and no PR numbers
 *    (`#123`) in a title or body.
 *  - tipImageUrl gives null for a fabricated `screenshot: true` tip whose
 *    image file does not exist, and for any image file when
 *    `screenshot: false`.
 *
 * Sabotage notes (each turns this file red; the last two need a PNG):
 *  - An orphan images/zzz.png -> "has no orphan images".
 *  - `screenshot: true` on a tip with no image file -> "gives a URL ending in
 *    /<id>.png for every bundled screenshot tip".
 *  - `export const TIPS = raw as Tip[]` (no parseTips) -> "follows the file"
 *    and "rejects a bad tips.json at import". (The real-file check alone
 *    passes it, because every starter tip spells out `screenshot: false`.)
 *  - A hard-coded copy of today's tips in tips.ts -> "follows the file" and
 *    "rejects a bad tips.json at import".
 *  - `export const TIPS: Tip[] = []` -> "is parseTips of the bundled
 *    tips.json", "ships more than three tips", the starter-structure test and
 *    both stand-in cases.
 *  - TIPS sorted by id -> "is parseTips of the bundled tips.json", "follows
 *    the file" and the starter-structure test.
 *  - In tips.json: drop paste-image, move agent-profiles first, swap
 *    save-points and presenter-view, or put a new tip before a starter tip ->
 *    the starter-structure test. Keep only the first three -> "ships more than three
 *    tips". (Dropping image-library, or appending a new tip, stays green.)
 *  - A two-sentence body, or "(#402)" in a title -> the copy-rules test.
 *  - tipImageUrl returning `/src/tips/images/${tip.id}.png` without checking
 *    that the file exists -> "gives null for a screenshot tip with no image
 *    file".
 *  - tipImageUrl that always returns null, with a screenshot tip and its PNG
 *    in place -> "gives a URL ending in /<id>.png for every bundled
 *    screenshot tip" and "gives a URL for an image file only when screenshot
 *    is true".
 *  - tipImageUrl ignoring `screenshot`, with any PNG in place -> "gives a URL
 *    for an image file only when screenshot is true"; if the PNG belongs to a
 *    `screenshot: false` tip, also "gives null for every bundled tip without a
 *    screenshot" (and the orphan check).
 */
import { describe, it, expect, vi, afterEach } from 'vitest';
import raw from './tips.json';
import { TIPS, tipImageUrl } from './tips';
import { parseTips, type Tip } from './tipModel';

const IMAGE_FILES = import.meta.glob('./images/*.png');

/** './images/save-points.png' -> 'save-points' */
function stemOf(path: string): string {
  return (path.split('/').pop() ?? '').replace(/\.png$/, '');
}

const IMAGE_STEMS = Object.keys(IMAGE_FILES).map(stemOf);

/** The spec's starter tips that ship, in the spec's order (deck-prompts dropped by the owner). */
const STARTER_IDS = [
  'external-tools',
  'paste-image',
  'agent-profiles',
  'image-library',
  'save-points',
  'presenter-view',
];

function fabricatedTip(id: string, screenshot: boolean): Tip {
  return { id, title: 'A fabricated tip', body: 'A fabricated body.', screenshot };
}

describe('TIPS', () => {
  it('is parseTips of the bundled tips.json, in file order', () => {
    expect(TIPS.length).toBeGreaterThan(0);
    expect(TIPS).toStrictEqual(parseTips(raw));
  });

  it('ships more than three tips', () => {
    expect(TIPS.length).toBeGreaterThan(3);
  });

  it('starts with tips 1-2, then the remaining starter tips in spec order, then any later tips', () => {
    const ids = TIPS.map((t) => t.id);
    expect(ids.slice(0, 2)).toEqual(['external-tools', 'paste-image']);
    const starters = ids.filter((id) => STARTER_IDS.includes(id));
    // Starter tips come before any tip added later (new tips are appended).
    expect(ids.slice(0, starters.length)).toEqual(starters);
    // The starters that remain keep the spec's order.
    expect(starters).toEqual(STARTER_IDS.filter((id) => starters.includes(id)));
  });

  it('follows the copy rules parseTips cannot check', () => {
    for (const tip of TIPS) {
      expect(tip.body, `${tip.id}: one sentence`).not.toMatch(/[.!?]\s/);
      expect(`${tip.title} ${tip.body}`, `${tip.id}: no PR numbers`).not.toMatch(/#\d/);
    }
  });
});

describe('TIPS against a stand-in tips.json', () => {
  afterEach(() => {
    vi.doUnmock('./tips.json');
    vi.resetModules();
  });

  it('follows the file: its tips, in its order, parsed', async () => {
    vi.doMock('./tips.json', () => ({
      default: [
        { id: 'mid-tip', title: 'Middle', body: 'The middle one.' },
        { id: 'zeta-tip', title: 'Zeta', body: 'The zeta one.', screenshot: true },
        { id: 'alpha-tip', title: 'Alpha', body: 'The alpha one.', screenshot: false },
      ],
    }));
    vi.resetModules();
    const { TIPS: standIn } = await import('./tips');
    expect(standIn).toStrictEqual([
      { id: 'mid-tip', title: 'Middle', body: 'The middle one.', screenshot: false },
      { id: 'zeta-tip', title: 'Zeta', body: 'The zeta one.', screenshot: true },
      { id: 'alpha-tip', title: 'Alpha', body: 'The alpha one.', screenshot: false },
    ]);
  });

  it('rejects a bad tips.json at import', async () => {
    vi.doMock('./tips.json', () => ({
      default: [
        { id: 'same-tip', title: 'First', body: 'The first one.' },
        { id: 'same-tip', title: 'Second', body: 'The second one.' },
      ],
    }));
    vi.resetModules();
    await expect(import('./tips')).rejects.toThrow('tips[1] (same-tip): duplicate id');
  });
});

describe('tipImageUrl', () => {
  it('gives null for every bundled tip without a screenshot', () => {
    for (const tip of TIPS.filter((t) => !t.screenshot)) {
      expect(tipImageUrl(tip), tip.id).toBeNull();
    }
  });

  it('gives a URL ending in /<id>.png for every bundled screenshot tip', () => {
    for (const tip of TIPS.filter((t) => t.screenshot)) {
      const url = tipImageUrl(tip);
      expect(url, tip.id).not.toBeNull();
      expect(url?.endsWith(`/${tip.id}.png`), `${tip.id}: ${url}`).toBe(true);
    }
  });

  it('gives null for a screenshot tip with no image file', () => {
    const id = 'zz-no-such-image';
    expect(IMAGE_STEMS).not.toContain(id);
    expect(tipImageUrl(fabricatedTip(id, true))).toBeNull();
  });

  it('gives a URL for an image file only when screenshot is true', () => {
    for (const stem of IMAGE_STEMS) {
      expect(tipImageUrl(fabricatedTip(stem, true))?.endsWith(`/${stem}.png`), stem).toBe(true);
      expect(tipImageUrl(fabricatedTip(stem, false)), stem).toBeNull();
    }
  });
});

describe('images/', () => {
  it('has no orphan images: every PNG is named after a screenshot tip', () => {
    for (const stem of IMAGE_STEMS) {
      const tip = TIPS.find((t) => t.id === stem);
      expect(tip?.screenshot, `images/${stem}.png needs a tip "${stem}" with screenshot: true`).toBe(true);
    }
  });
});
