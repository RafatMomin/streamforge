/**
 * Records the README demo (not part of the regular suite):
 *
 *   PW_VIDEO=1 DEMO_TITLE=Sintel npx playwright test demo.spec.ts
 *   python scripts/make_demo_gif.py
 *
 * Timeline fits a ~50 s clip: start throttled to ~500 kbps via Toxiproxy (ABR opens low) ->
 * unthrottle (ABR climbs to 1080p) -> lock 360p -> lock 1080p -> back to Auto.
 */
import { expect, test } from '@playwright/test';

test.skip(process.env.PW_VIDEO !== '1', 'demo recording only (set PW_VIDEO=1)');
test.use({
  viewport: { width: 1280, height: 860 },
  video: { mode: 'on', size: { width: 1280, height: 860 } },
});

const TITLE = process.env.DEMO_TITLE ?? 'Sintel';

test('demo: library -> player -> quality -> throttle -> recover', async ({ page }) => {
  test.setTimeout(180_000);
  await page.request.put('/api/v1/network/profile', { data: { preset: 'unthrottled' } });
  await page.goto('/');
  await expect(page.getByTestId('video-card').first()).toBeVisible();
  await page.waitForTimeout(1500);

  // Start on a slow link (before the player loads anything): ABR opens at a low rendition.
  await page.request.put('/api/v1/network/profile', { data: { preset: 'slow' } });
  await page.getByTestId('video-card').filter({ hasText: TITLE }).first().click();
  await expect(page.getByTestId('quality-1080p')).toBeVisible({ timeout: 30_000 });
  await expect(page.getByTestId('net-slow')).toHaveAttribute('aria-checked', 'true');
  await page.evaluate(() => void document.querySelector('video')!.play());
  await page.waitForTimeout(14_000);
  await page.screenshot({ path: '../../docs/images/player-throttled.png', fullPage: true });

  // Give the bandwidth back: ABR climbs to 1080p on its own.
  await page.getByTestId('net-unthrottled').click();
  await page.waitForTimeout(12_000);

  // Manual lock and back to Auto.
  await page.getByTestId('quality-360p').click();
  await page.waitForTimeout(4500);
  await page.getByTestId('quality-1080p').click();
  await page.waitForTimeout(4500);
  await page.getByTestId('quality-auto').click();
  await page.waitForTimeout(2500);
});
