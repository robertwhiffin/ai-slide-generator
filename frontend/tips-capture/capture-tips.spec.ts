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
import { apiPath, apiPathMatching } from '../tests/helpers/api-route';
import { mockSessionWithSlides, mockSlidesResponse, TEST_SESSION_ID } from '../tests/helpers/session-helpers';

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

/**
 * Fixture spec for the `deck-spec` recipe (mock data, not UI). It plans the mock
 * session's deck ("Benefits of Cloud Computing", 3 slides), so the picture matches
 * the slides next to it.
 */
const CLOUD_DECK_SPEC = {
  title: 'Benefits of Cloud Computing',
  audience: 'IT leaders deciding whether to move their next workload to the cloud.',
  purpose: 'Show where the cloud saves money and time, so the next move is an easy yes.',
  argument: 'The cloud turns fixed hardware costs into pay-as-you-go spend that scales with demand.',
  call_to_action: 'Pick one workload to move this quarter.',
  narrative_arc: [
    'Open on the cost of hardware that sits idle most of the year.',
    'Show how pay-as-you-go and scaling remove that waste.',
    'Close on a first, low-risk workload to move.',
  ],
  design_contract: { design_system_id: 1, template_id: 1, slide_style_id: null },
  resolved_data: { synthesis: '', figures: [], gaps: [] },
  slides: [
    {
      position: 0,
      purpose: 'Name the problem: hardware bought for the peak sits idle.',
      content_brief: 'Title slide: what idle capacity costs a typical team.',
      assumes: 'Nothing. This is the first slide.',
      hands_off: 'The reader wants a cheaper way to handle peaks.',
      data_references: [],
      template_section_index: 0,
    },
    {
      position: 1,
      purpose: 'Show the benefits: pay for what you use and scale on demand.',
      content_brief: 'Three benefits, each with one line on what it saves.',
      assumes: 'The reader accepts that idle hardware is waste.',
      hands_off: 'The reader sees the cloud as the cheaper option.',
      data_references: [],
      template_section_index: 1,
    },
    {
      position: 2,
      purpose: 'Land the ask while the benefits are fresh.',
      content_brief: 'Closing slide: one workload to move this quarter.',
      assumes: 'The reader agrees the cloud is cheaper for peaks.',
      hands_off: 'The deck ends on a decision the reader can make now.',
      data_references: [],
      template_section_index: 2,
    },
  ],
};

async function openDeckWithSpec(page: Page) {
  await mockSessionWithSlides(page);
  // After mockSessionWithSlides, so this answer wins over its specless deck.
  await page.route(apiPath(`/api/sessions/${TEST_SESSION_ID}/slides`), (route) => {
    route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        ...mockSlidesResponse,
        session_id: TEST_SESSION_ID,
        slide_deck: { ...mockSlidesResponse.slide_deck, deck_spec: CLOUD_DECK_SPEC },
      }),
    });
  });
  await page.goto(`/sessions/${TEST_SESSION_ID}/edit`);
  await expect(page.getByTestId('agent-config-bar')).toBeVisible();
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

  'deck-spec': async (page) => {
    // A narrower window narrows the Spec pane, so the picture is not much wider than
    // the popup shows it and its text stays legible.
    await page.setViewportSize({ width: 1000, height: 800 });
    await openDeckWithSpec(page);
    const toggle = page.getByTestId('view-toggle-spec');
    await toggle.click();
    // The tip promises the plan; fail rather than capture the empty state.
    await expect(page.getByTestId('spec-audience')).toHaveText(CLOUD_DECK_SPEC.audience);
    return { outline: [toggle], clip: [page.getByTestId('view-toggle-slides'), toggle, page.getByTestId('spec-argument')] };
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
