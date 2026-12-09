/**
 * "Did you know?" weekly tip popup, end to end against the real bundled tips.
 *
 * Every describe sets its own storageState (seeded once, at context creation, so a
 * `page.reload()` sees what the app itself wrote, never a re-seed).  The suite-wide
 * one (playwright.config.ts) has no tip keys, so the clock starts during every other
 * spec and no tip ever opens there.
 *
 * The storage keys are written out as literals on purpose: they are the storage
 * contract with every browser that already holds them, so a renamed key must fail here.
 * All hold epoch milliseconds as a decimal string, except the history, which is a
 * JSON object of tip id to epoch ms.
 *
 * Nothing is hard-coded to a tip: titles and ids come from src/tips/tips.json.
 */
import type { Page } from '@playwright/test';
import { test, expect } from '../fixtures/base-test';
import { setupMocks } from '../helpers/setup-mocks';
import { bundledTips } from '../helpers/did-you-know';
import { hasReleaseNotesWithItems, whatsNewSeenStorage } from '../helpers/whats-new';

// ── the storage contract ──────────────────────────────────────────────────────

const CLOCK_START = 'tellr-tips-clock-start';
const LAST_SHOWN = 'tellr-tip-last-shown';
const HISTORY = 'tellr-tips-shown';
const SURVEY_LAST_SHOWN = 'tellr_survey_last_shown';

const ORIGIN = 'http://localhost:3000';
const TOUR_DONE = { name: 'tellr-app-tour-completed', value: 'true' };

const DAY_MS = 24 * 60 * 60 * 1000;
/** Evaluated when the file loads; a few minutes of drift is nothing against 6/8-day offsets. */
const NOW = Date.now();
const daysAgo = (days: number) => NOW - days * DAY_MS;
const EIGHT_DAYS_AGO = daysAgo(8);
const SIX_DAYS_AGO = daysAgo(6);
const ONE_DAY_AGO = daysAgo(1);

/** "Recorded now": the app wrote it during this test. */
const RECENT_MS = 60_000;

/** Longer than the 800 ms auto-open delay, with headroom for a slow CI machine. */
const PAST_AUTO_OPEN_MS = 1500;

type Entry = { name: string; value: string };

/**
 * A storageState for this origin: tour done, plus every release seen unless told
 * otherwise, plus the given tip/survey keys.
 */
function seeded(entries: Entry[], { whatsNewSeen = true }: { whatsNewSeen?: boolean } = {}) {
  return {
    cookies: [],
    origins: [
      {
        origin: ORIGIN,
        localStorage: [TOUR_DONE, ...(whatsNewSeen ? whatsNewSeenStorage() : []), ...entries],
      },
    ],
  };
}

const at = (name: string, ms: number): Entry => ({ name, value: String(ms) });
const shownHistory = (h: Record<string, number>): Entry => ({ name: HISTORY, value: JSON.stringify(h) });

// ── the bundled tips, read from disk ──────────────────────────────────────────

const TIPS = bundledTips();
/** The first tip with a screenshot, or -1 when none has one yet. */
const SCREENSHOT_INDEX = TIPS.findIndex((t) => t.screenshot);

// ── locators and storage reads ────────────────────────────────────────────────

const tip = (page: Page) => page.getByRole('dialog', { name: 'Did you know?', exact: true });
const whatsNew = (page: Page) => page.getByRole('dialog', { name: "What's new in Tellr", exact: true });
const welcome = (page: Page) => page.getByRole('dialog', { name: 'Welcome to Tellr', exact: true });
const sidebarWhatsNew = (page: Page) => page.getByRole('button', { name: "What's new", exact: true });
const sidebarTips = (page: Page) => page.getByRole('button', { name: 'Tips', exact: true });
const gotIt = (dialog: ReturnType<typeof tip>) => dialog.getByRole('button', { name: 'Got it', exact: true });

const read = (page: Page, key: string) => page.evaluate((k) => localStorage.getItem(k), key);

/** A stored epoch-ms value: a decimal string, recorded within the last minute. */
async function expectRecordedNow(page: Page, key: string): Promise<number> {
  const raw = await read(page, key);
  expect(raw, `${key} holds epoch ms as a decimal string`).toMatch(/^\d+$/);
  const ms = Number(raw);
  expect(Math.abs(Date.now() - ms), `${key} was recorded during this test`).toBeLessThan(RECENT_MS);
  return ms;
}

/**
 * The app has mounted: the sidebar entry renders from the providers that schedule
 * both auto-open timers, so the timers are running once it is visible.  Anchoring
 * the fixed wait here keeps a slow page load from passing a negative assertion
 * before the timer had a chance to fire.
 */
async function waitPastAutoOpen(page: Page) {
  await expect(sidebarWhatsNew(page)).toBeVisible({ timeout: 10_000 });
  await page.waitForTimeout(PAST_AUTO_OPEN_MS);
}

async function expectNoTip(page: Page) {
  await waitPastAutoOpen(page);
  await expect(tip(page)).toHaveCount(0);
}

test.beforeEach(async ({ page }) => {
  await setupMocks(page);
});

// ── a due tip ─────────────────────────────────────────────────────────────────

test.describe('Did you know?: a due tip', () => {
  // The clock started 8 days ago and no tip has ever opened.
  test.use({ storageState: seeded([at(CLOCK_START, EIGHT_DAYS_AGO)]) });

  test('opens the first tip, records it on open, closes, and stays closed on reload', async ({ page }) => {
    const first = TIPS[0];
    await page.goto('/');

    const dialog = tip(page);
    await expect(dialog).toBeVisible({ timeout: 10_000 });
    await expect(dialog.getByRole('heading', { name: 'Did you know?', exact: true })).toBeVisible();
    await expect(dialog).toContainText(first.title);
    await expect(dialog).toContainText(first.body);

    // It counts as shown the moment it opens, before anyone closes it.
    const lastShown = await expectRecordedNow(page, LAST_SHOWN);
    expect(JSON.parse((await read(page, HISTORY)) ?? 'null')).toEqual({ [first.id]: lastShown });

    await gotIt(dialog).click();
    await expect(dialog).toHaveCount(0);

    // Closing changes nothing that was recorded.
    expect(await read(page, LAST_SHOWN)).toBe(String(lastShown));
    expect(JSON.parse((await read(page, HISTORY)) ?? 'null')).toEqual({ [first.id]: lastShown });

    // A tip just opened, so the next load is not due.
    await page.reload();
    await expectNoTip(page);
  });
});

// ── two tabs ──────────────────────────────────────────────────────────────────

test.describe('Did you know?: two tabs', () => {
  // As "a due tip": the clock started 8 days ago and no tip has ever opened.
  test.use({ storageState: seeded([at(CLOCK_START, EIGHT_DAYS_AGO)]) });

  test('two tabs loaded together show the tip in one of them only', async ({ page, context }) => {
    const other = await context.newPage();
    await setupMocks(other);
    await Promise.all([page.goto('/'), other.goto('/')]);

    // Both tabs are past their timers.
    await Promise.all([waitPastAutoOpen(page), waitPastAutoOpen(other)]);
    const counts = [await tip(page).count(), await tip(other).count()];
    expect(counts.sort()).toEqual([0, 1]);

    // One record, for the first tip.
    const lastShown = await expectRecordedNow(page, LAST_SHOWN);
    expect(JSON.parse((await read(page, HISTORY)) ?? 'null')).toEqual({ [TIPS[0].id]: lastShown });
  });
});

// ── rotation ──────────────────────────────────────────────────────────────────

test.describe('Did you know?: rotation', () => {
  // Tip 0 opened 8 days ago; nothing else has.
  test.use({
    storageState: seeded([at(LAST_SHOWN, EIGHT_DAYS_AGO), shownHistory({ [TIPS[0].id]: EIGHT_DAYS_AGO })]),
  });

  test('the next load a week later shows the next unseen tip', async ({ page }) => {
    const [first, second] = TIPS;
    await page.goto('/');

    const dialog = tip(page);
    await expect(dialog).toBeVisible({ timeout: 10_000 });
    await expect(dialog).toContainText(second.title);
    await expect(dialog).not.toContainText(first.title);

    // The new entry is added; the old one is kept, so the tips can cycle later.
    const lastShown = await expectRecordedNow(page, LAST_SHOWN);
    expect(JSON.parse((await read(page, HISTORY)) ?? 'null')).toEqual({
      [first.id]: EIGHT_DAYS_AGO,
      [second.id]: lastShown,
    });
  });
});

// ── a screenshot tip ──────────────────────────────────────────────────────────

test.describe('Did you know?: a screenshot tip', () => {
  test.skip(SCREENSHOT_INDEX === -1, 'no bundled tip has screenshot: true yet');

  // Rotation takes the first tip with no history entry, so mark every tip before it as shown.
  const before = TIPS.slice(0, Math.max(SCREENSHOT_INDEX, 0));
  test.use({
    storageState: seeded([
      at(LAST_SHOWN, EIGHT_DAYS_AGO),
      shownHistory(Object.fromEntries(before.map((t) => [t.id, EIGHT_DAYS_AGO]))),
    ]),
  });

  test('shows its screenshot, and the image really loads', async ({ page }) => {
    const shot = TIPS[SCREENSHOT_INDEX];
    await page.goto('/');

    const dialog = tip(page);
    await expect(dialog).toBeVisible({ timeout: 10_000 });
    await expect(dialog).toContainText(shot.title);

    const img = dialog.locator('img');
    await expect(img).toHaveCount(1);
    await expect(img).toBeVisible();
    await expect.poll(() => img.evaluate((el) => (el as HTMLImageElement).naturalWidth)).toBeGreaterThan(0);
  });

  test('on a short window the header and Got it stay on screen', async ({ page }) => {
    // Shorter than the popup with its picture, so an unbounded popup runs off both edges.
    await page.setViewportSize({ width: 1280, height: 300 });
    await page.goto('/');

    const dialog = tip(page);
    await expect(dialog).toBeVisible({ timeout: 10_000 });
    // The picture has loaded, so the popup is at its full height.
    const img = dialog.locator('img');
    await expect.poll(() => img.evaluate((el) => (el as HTMLImageElement).naturalWidth)).toBeGreaterThan(0);

    await expect(dialog.getByRole('button', { name: 'Close', exact: true })).toBeInViewport({ ratio: 1 });
    await expect(gotIt(dialog)).toBeInViewport({ ratio: 1 });
  });
});

// ── not due ───────────────────────────────────────────────────────────────────

test.describe('Did you know?: not due yet', () => {
  // The clock started 6 days ago: one day short of the weekly slot.
  test.use({ storageState: seeded([at(CLOCK_START, SIX_DAYS_AGO)]) });

  test('no tip before the week is up', async ({ page }) => {
    await page.goto('/');

    await expectNoTip(page);
    // Nothing was recorded, and the clock was not restarted.
    expect(await read(page, LAST_SHOWN)).toBeNull();
    expect(await read(page, HISTORY)).toBeNull();
    expect(await read(page, CLOCK_START)).toBe(String(SIX_DAYS_AGO));
  });
});

// ── browsing all tips ─────────────────────────────────────────────────────────

test.describe('Did you know?: browsing all tips from the sidebar', () => {
  // Not due (clock started 6 days ago), so the only way to see a tip is to ask for one.
  test.use({ storageState: seeded([at(CLOCK_START, SIX_DAYS_AGO)]) });

  test('Tips opens tip 1, Next pages through every tip to the last, each recorded as seen, clock untouched', async ({ page }) => {
    await page.goto('/');
    await expectNoTip(page);

    await sidebarTips(page).click();
    const dialog = tip(page);
    await expect(dialog).toBeVisible();
    const previous = dialog.getByRole('button', { name: 'Previous', exact: true });
    const next = dialog.getByRole('button', { name: 'Next', exact: true });

    for (const [i, t] of TIPS.entries()) {
      await expect(dialog).toContainText(t.title);
      await expect(dialog).toContainText(`${i + 1} of ${TIPS.length}`);
      await expect(dialog.locator('img')).toHaveCount(t.screenshot ? 1 : 0);
      if (i === 0) await expect(previous).toBeDisabled();
      if (i < TIPS.length - 1) await next.click();
    }
    await expect(next).toBeDisabled();

    await previous.click();
    await expect(dialog).toContainText(TIPS[TIPS.length - 2].title);

    // Every tip paged to counts as seen; the weekly clock was neither moved nor restarted.
    const history = JSON.parse((await read(page, HISTORY)) ?? 'null') as Record<string, number>;
    expect(Object.keys(history).sort()).toEqual(TIPS.map((t) => t.id).sort());
    expect(await read(page, LAST_SHOWN)).toBeNull();
    expect(await read(page, CLOCK_START)).toBe(String(SIX_DAYS_AGO));

    await gotIt(dialog).click();
    await expect(tip(page)).toHaveCount(0);

    // Still not due: browsing did not use up the weekly slot or bring a tip back on reload.
    await page.reload();
    await expectNoTip(page);
  });
});

// ── the survey gap ────────────────────────────────────────────────────────────

test.describe('Did you know?: the survey gap', () => {
  // Due by the clock, but the survey showed yesterday.
  test.use({
    storageState: seeded([at(CLOCK_START, EIGHT_DAYS_AGO), at(SURVEY_LAST_SHOWN, ONE_DAY_AGO)]),
  });

  test('no tip within 3 days of the survey', async ({ page }) => {
    await page.goto('/');

    await expectNoTip(page);
    expect(await read(page, LAST_SHOWN)).toBeNull();
    expect(await read(page, HISTORY)).toBeNull();
  });
});

// ── What's new takes priority ─────────────────────────────────────────────────

test.describe("Did you know?: What's new takes priority", () => {
  test.skip(!hasReleaseNotesWithItems(), "no release notes bundled, so What's new never auto-opens");

  // Tour done but no release seen, so What's new auto-opens; a tip is due as well.
  test.use({ storageState: seeded([at(CLOCK_START, EIGHT_DAYS_AGO)], { whatsNewSeen: false }) });

  test("the tip waits for a later load when What's new opens", async ({ page }) => {
    await page.goto('/');

    await expect(whatsNew(page)).toBeVisible({ timeout: 10_000 });
    // Past both 800 ms timers, whichever fired first.
    await page.waitForTimeout(PAST_AUTO_OPEN_MS);
    await expect(tip(page)).toHaveCount(0);
    expect(await read(page, LAST_SHOWN)).toBeNull();

    await gotIt(whatsNew(page)).click();
    await expect(whatsNew(page)).toHaveCount(0);
    // Not straight after What's new either, on the same load.
    await expectNoTip(page);

    await page.reload();
    await expect(tip(page)).toBeVisible({ timeout: 10_000 });
    await expect(tip(page)).toContainText(TIPS[0].title);
    await expect(whatsNew(page)).toHaveCount(0);
  });
});

// ── an existing user, first load after the update ─────────────────────────────

test.describe('Did you know?: an existing user, first load after the update', () => {
  // The guide was finished long ago, but there is no tip key at all yet.
  test.use({ storageState: seeded([]) });

  test('no tip on that load or the next; the clock starts on that load', async ({ page }) => {
    await page.goto('/');

    await expectNoTip(page);
    const clockStart = await expectRecordedNow(page, CLOCK_START);
    expect(await read(page, LAST_SHOWN)).toBeNull();

    // The first tip comes a week later, not on the next load.
    await page.reload();
    await expectNoTip(page);
    expect(await read(page, CLOCK_START)).toBe(String(clockStart));
  });
});

// ── a brand-new user ──────────────────────────────────────────────────────────

test.describe('Did you know?: a brand-new user', () => {
  // Nothing in localStorage at all: no tour flag, no release seen, no tip keys.
  test.use({ storageState: { cookies: [], origins: [] } });

  test('gets the welcome guide and no tip; the clock starts when the guide is finished', async ({ page }) => {
    await page.goto('/');

    await expect(welcome(page)).toBeVisible({ timeout: 10_000 });
    // The sidebar entry is hidden while the welcome guide is up, so wait on the clock instead.
    await page.waitForTimeout(PAST_AUTO_OPEN_MS);
    await expect(tip(page)).toHaveCount(0);
    // The clock has not started while the guide is up.
    expect(await read(page, CLOCK_START)).toBeNull();

    await welcome(page).getByRole('button', { name: 'Get Started', exact: true }).click();
    await expect(welcome(page)).toHaveCount(0);
    await expect.poll(() => read(page, CLOCK_START)).not.toBeNull();
    await expectRecordedNow(page, CLOCK_START);

    // Not straight after the guide...
    await expectNoTip(page);

    // ...and not on the next load: the first week has no tips.
    await page.reload();
    await expectNoTip(page);
    await expect(welcome(page)).toHaveCount(0);
  });
});
