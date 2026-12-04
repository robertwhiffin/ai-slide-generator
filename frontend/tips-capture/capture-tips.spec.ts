/**
 * Captures the screenshots shown in the "Did you know?" popup.
 *
 * Not part of CI: it lives outside `tests/` and has its own config. Run it from
 * `frontend/` with `npm run capture:tips`; it writes `<id>.png` for every entry
 * of RECIPES into `process.env.TIPS_CAPTURE_OUT ?? 'src/tips/images'`.
 * See `src/tips/README.md`.
 *
 * A recipe takes a fresh page (mocks already set up), drives the real UI to the
 * right state, and returns what to outline and what to clip to. It must not
 * change the page's DOM beyond the outline this file adds.
 */
import { mkdirSync, writeFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { test, expect, type Locator, type Page } from '@playwright/test';
import { setupMocks } from '../tests/helpers/setup-mocks';
import { bundledTips } from '../tests/helpers/did-you-know';
import { IMAGES_LABEL } from '../tests/helpers/new-ui';
import { apiPathMatching } from '../tests/helpers/api-route';
import { mockSessionWithSlides, TEST_SESSION_ID } from '../tests/helpers/session-helpers';

const VIEWPORT = { width: 1280, height: 800 };
// A fixed locale and time zone keep the save-points dates, and so the PNG, the
// same on every machine and every run.
test.use({ viewport: VIEWPORT, deviceScaleFactor: 2, locale: 'en-US', timezoneId: 'UTC' });

const PADDING = 16;
const OUT_DIR = resolve(process.env.TIPS_CAPTURE_OUT ?? 'src/tips/images');

type Recipe = (page: Page) => Promise<{ outline: Locator[]; clip: Locator[] }>;

/**
 * Fixture save points for the `save-points` recipe (mock data, not UI). Fixed
 * timestamps, not ones relative to now, so a recapture with no UI change gives
 * the same PNG; descriptions use the wording the backend writes.
 */
function savePoint(versionNumber: number, description: string, slideCount: number, createdAt: string) {
  return {
    version_number: versionNumber,
    description,
    created_at: createdAt,
    slide_count: slideCount,
  };
}

/**
 * Waits until nothing on the page is still scrolling. The chat scrolls to its
 * last message smoothly, so a capture taken too soon catches it part-way and
 * differs from run to run.
 */
async function waitForScrollToSettle(page: Page) {
  const scrollState = () =>
    page.evaluate(() => Array.from(document.querySelectorAll('*'), (el) => el.scrollTop).join());
  let previous = await scrollState();
  for (let i = 0; i < 20; i++) {
    await page.waitForTimeout(250);
    const current = await scrollState();
    if (current === previous) return;
    previous = current;
  }
  throw new Error('the page was still scrolling after 5 s');
}

/** Opens a saved session that has a deck (mock data). */
async function openEditor(page: Page) {
  await mockSessionWithSlides(page);
  await page.goto(`/sessions/${TEST_SESSION_ID}/edit`);
  await expect(page.getByTestId('agent-config-bar')).toBeVisible();
}

async function openDeckWithSavePoints(page: Page) {
  // After setupMocks, so this answer wins over its empty version list.
  await page.route('**/api/slides/versions?**', (route) => {
    route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        versions: [
          savePoint(3, 'Inserted slide 4', 4, '2026-11-20T10:20:00Z'),
          savePoint(2, 'Edited text on slide 2', 3, '2026-11-20T10:00:00Z'),
          savePoint(1, 'Generated 3 slide(s)', 3, '2026-11-20T09:30:00Z'),
        ],
        current_version: 3,
      }),
    });
  });
  // The Save Points control is disabled unless this tab holds the editing lock.
  await page.route(apiPathMatching(/^\/api\/sessions\/[^/]+\/lock$/), (route) => {
    route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({ acquired: true, locked: true, locked_by: 'dev@local.dev' }),
    });
  });
  await openEditor(page);
}

export const RECIPES: Record<string, Recipe> = {
  'external-tools': async (page) => {
    await openEditor(page);
    await page.getByTestId('agent-config-toggle').click();
    await page.getByTestId('toggle-other-tools').click();
    const tools = page.locator('[data-tour="agent-tools"]');
    await expect(tools).toBeVisible();
    // The tip names these two; fail rather than capture a row without them.
    await expect(tools.getByTestId('add-tool-genie')).toBeVisible();
    await expect(tools.getByTestId('add-tool-mcp')).toBeVisible();
    return { outline: [tools], clip: [tools] };
  },

  'agent-profiles': async (page) => {
    await openEditor(page);
    await page.getByTestId('agent-config-toggle').click();
    const save = page.getByTestId('save-profile-button');
    await expect(save).toBeVisible();
    // The profile actions sit under the Deck Prompt selector, so clip to the
    // actions row and keep the selector (and its label) out of the picture.
    return { outline: [save], clip: [page.locator('[data-tour="agent-profile-actions"]')] };
  },

  'image-library': async (page) => {
    // A shorter window puts the sidebar's Images item and the page's heading close
    // enough together to share one picture that is no taller than it is wide.
    await page.setViewportSize({ width: 1280, height: 560 });
    await page.goto('/');
    const sidebarItem = page.getByRole('button', { name: IMAGES_LABEL, exact: true });
    await sidebarItem.click();
    const imagesPage = page.locator('[data-tour="page-images"]');
    await expect(imagesPage).toBeVisible();
    return { outline: [sidebarItem], clip: [sidebarItem, imagesPage.getByRole('heading').first()] };
  },

  'save-points': async (page) => {
    await openDeckWithSavePoints(page);
    const trigger = page.locator('button[title="Save Points"]');
    await expect(trigger).toBeVisible();
    await trigger.click();
    const menu = page.getByText(/^Save Points \(\d+\)$/);
    await expect(menu).toBeVisible();
    return { outline: [trigger], clip: [trigger, menu.locator('xpath=ancestor::div[contains(@class,"absolute")]')] };
  },
};

/** Screenshots collected during the run, written only after every test's page is closed. */
const captured = new Map<string, Buffer>();

test.describe.configure({ mode: 'serial' });

test('every screenshot tip has a recipe, and every recipe a tip', () => {
  const tips = bundledTips();
  const ids = new Set(tips.map((t) => t.id));
  const missing = tips.filter((t) => t.screenshot && !Object.hasOwn(RECIPES, t.id)).map((t) => t.id);
  const stale = Object.keys(RECIPES).filter((id) => !ids.has(id));
  expect(missing, `screenshot: true tips with no recipe: ${missing.join(', ')}`).toEqual([]);
  expect(stale, `recipes for tips that are not bundled (delete them): ${stale.join(', ')}`).toEqual([]);
});

for (const [id, recipe] of Object.entries(RECIPES)) {
  test(`capture ${id}`, async ({ page }) => {
    await setupMocks(page);
    const { outline, clip } = await recipe(page);

    for (const locator of outline) {
      await locator.evaluate((el) => {
        const e = el as HTMLElement;
        e.style.outline = '3px solid #FF3621';
        e.style.outlineOffset = '2px';
      });
    }

    await waitForScrollToSettle(page);
    const boxes = [];
    for (const locator of clip) {
      const box = await locator.boundingBox();
      if (!box) throw new Error(`${id}: a clip locator has no bounding box`);
      boxes.push(box);
    }
    const viewport = page.viewportSize() ?? VIEWPORT;
    const left = Math.max(0, Math.min(...boxes.map((b) => b.x)) - PADDING);
    const top = Math.max(0, Math.min(...boxes.map((b) => b.y)) - PADDING);
    const right = Math.min(viewport.width, Math.max(...boxes.map((b) => b.x + b.width)) + PADDING);
    const bottom = Math.min(viewport.height, Math.max(...boxes.map((b) => b.y + b.height)) + PADDING);

    captured.set(
      id,
      await page.screenshot({
        clip: { x: left, y: top, width: right - left, height: bottom - top },
        animations: 'disabled',
      }),
    );
  });
}

// Writing a PNG into src/tips/images/ makes Vite reload open pages (tips.ts globs
// that folder), so the files are written only after every test's page is closed.
test.afterAll(() => {
  if (captured.size === 0) return;
  mkdirSync(OUT_DIR, { recursive: true });
  for (const [id, png] of captured) writeFileSync(resolve(OUT_DIR, `${id}.png`), png);
});
