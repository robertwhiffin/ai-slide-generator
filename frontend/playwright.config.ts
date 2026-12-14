import { defineConfig, devices } from '@playwright/test';
import { whatsNewSeenStorage } from './tests/helpers/whats-new';

export default defineConfig({
  testDir: './tests',
  fullyParallel: true,
  forbidOnly: !!process.env.CI,
  retries: process.env.CI ? 2 : 0,
  workers: process.env.CI ? 4 : undefined,
  reporter: 'html',
  // Increase timeout in CI environments
  timeout: process.env.CI ? 60000 : 30000,
  expect: {
    timeout: process.env.CI ? 10000 : 5000,
  },
  use: {
    baseURL: 'http://localhost:3000',
    trace: 'on-first-retry',
    // Increase action timeout in CI
    actionTimeout: process.env.CI ? 15000 : 10000,
    // Dismiss the app tour welcome modal so it doesn't block E2E interactions
    storageState: {
      cookies: [],
      origins: [{
        origin: 'http://localhost:3000',
        localStorage: [
          { name: 'tellr-app-tour-completed', value: 'true' },
          // The sidebar's Configure group starts folded in a new browser; the journeys that click
          // its items expect it open. sidebar-configure-fold.spec.ts tests the folded default.
          { name: 'tellr-configure-open', value: 'true' },
          ...whatsNewSeenStorage(),
        ],
      }],
    },
  },
  projects: [
    {
      name: 'chromium',
      use: { ...devices['Desktop Chrome'] },
    },
  ],
  webServer: {
    command: 'npm run dev',
    url: 'http://localhost:3000',
    reuseExistingServer: true,
    // Give more time for dev server to start in CI
    timeout: process.env.CI ? 120000 : 60000,
    // Explicitly pass API URL to ensure frontend connects to backend
    env: {
      VITE_API_URL: process.env.VITE_API_URL || 'http://127.0.0.1:8000',
    },
  },
});
