/**
 * Folding the sidebar's Configure group (owner, 2026-12-11: the sidebar had got busy).
 *
 * The suite-wide storageState keeps Configure open for the journeys that click its items. This
 * file starts from a browser with no stored choice, as a new user's is, so the group starts
 * folded. The tour is marked completed and every release seen, so no overlay covers the sidebar.
 */
import { test, expect } from '../fixtures/base-test';
import { setupMocks } from '../helpers/setup-mocks';
import { whatsNewSeenStorage } from '../helpers/whats-new';

test.use({
  storageState: {
    cookies: [],
    origins: [
      {
        origin: 'http://localhost:3000',
        localStorage: [{ name: 'tellr-app-tour-completed', value: 'true' }, ...whatsNewSeenStorage()],
      },
    ],
  },
});

const heading = (page: import('@playwright/test').Page) => page.getByRole('button', { name: 'Configure' });

test.describe('Sidebar Configure fold', () => {
  test.beforeEach(async ({ page }) => {
    await setupMocks(page);
  });

  test('starts folded, opens on a click, and stays as the user left it across reloads', async ({ page }) => {
    await page.goto('/');
    await expect(heading(page)).toHaveAttribute('aria-expanded', 'false');
    await expect(page.getByRole('button', { name: 'Slide styles' })).toBeHidden();
    // The footer items outside the group are unaffected.
    await expect(page.getByRole('button', { name: 'App Tour' })).toBeVisible();

    await heading(page).click();
    await expect(heading(page)).toHaveAttribute('aria-expanded', 'true');
    await page.getByRole('button', { name: 'Slide styles' }).click();
    await expect(page).toHaveURL('/slide-styles');

    await page.reload();
    await expect(heading(page)).toHaveAttribute('aria-expanded', 'true');
    await expect(page.getByRole('button', { name: 'Slide styles' })).toBeVisible();

    await heading(page).click();
    await expect(page.getByRole('button', { name: 'Slide styles' })).toBeHidden();
    await page.reload();
    await expect(heading(page)).toHaveAttribute('aria-expanded', 'false');
  });

  test('folded on one of its pages, the heading is highlighted; on another page it is not', async ({ page }) => {
    await page.goto('/slide-styles');
    await expect(heading(page)).toHaveAttribute('data-active', 'true');

    await page.goto('/history');
    await expect(heading(page)).toHaveAttribute('aria-expanded', 'false');
    await expect(heading(page)).not.toHaveAttribute('data-active', 'true');
  });
});
