import { defineConfig } from '@playwright/test';
import base from './playwright.config';

/**
 * Screenshot capture for the "Did you know?" tips (`npm run capture:tips`).
 * Kept apart from the base config so CI never runs it: the base `testDir` is
 * `./tests`, and this one is `./tips-capture`.
 */
export default defineConfig({
  ...base,
  testDir: './tips-capture',
  fullyParallel: false,
  retries: 0,
  reporter: 'list',
});
