import { defineConfig } from '@playwright/test';

/**
 * Runs against an already running stack (`make up`). Uses Google Chrome rather than the bundled
 * Chromium because Chromium builds ship without the proprietary H.264/AAC decoders.
 */
export default defineConfig({
  testDir: '.',
  timeout: 6 * 60_000,
  workers: 1, // ABR runs must not compete for bandwidth
  retries: 0,
  reporter: [['list'], ['html', { open: 'never', outputFolder: 'playwright-report' }]],
  use: {
    baseURL: process.env.BASE_URL ?? 'http://localhost:8080',
    channel: process.env.PW_CHANNEL ?? 'chrome',
    headless: true,
    viewport: { width: 1440, height: 1000 },
    video: process.env.PW_VIDEO === '1' ? 'on' : 'off',
    trace: 'retain-on-failure',
    launchOptions: { args: ['--autoplay-policy=no-user-gesture-required'] },
  },
});
