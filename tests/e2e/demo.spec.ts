/**
 * Records the README demo (run with PW_VIDEO=1, then scripts/make_demo_gif.sh).
 * Not part of the regular suite: `npx playwright test demo.spec.ts`.
 */
import { expect, test } from '@playwright/test';

test.skip(process.env.PW_VIDEO !== '1', 'demo recording only (set PW_VIDEO=1)');
test.use({ viewport: { width: 1280, height: 860 }, video: { mode: 'on', size: { width: 1280, height: 860 } } });

test('demo: library -> player -> throttle -> recover', async ({ page }) => {
  test.setTimeout(180_000);
  await page.request.put('/api/v1/network/profile', { data: { preset: 'unthrottled' } });
  await page.goto('/');
  await expect(page.getByTestId('video-card').first()).toBeVisible();
  await page.waitForTimeout(1500);

  const card = page.getByTestId('video-card').filter({ hasText: 'ABR test pattern' }).first();
  await card.click();
  await expect(page.getByTestId('quality-1080p')).toBeVisible({ timeout: 20_000 });
  await page.evaluate(() => void document.querySelector('video')!.play());
  await page.waitForTimeout(9000);

  await page.getByTestId('net-slow').click();
  await page.waitForTimeout(40_000);
  await page.screenshot({ path: '../../docs/images/player-throttled.png', fullPage: true });
  await page.getByTestId('net-unthrottled').click();
  await page.waitForTimeout(20_000);

  await page.getByTestId('quality-480p').click();
  await page.waitForTimeout(6000);
  await page.getByTestId('quality-auto').click();
  await page.waitForTimeout(4000);
});
