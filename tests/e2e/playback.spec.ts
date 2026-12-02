/**
 * Playback + quality-selector smoke test for both protocols, plus README screenshots.
 */
import { expect, test } from '@playwright/test';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const IMAGES = path.resolve(HERE, '../../docs/images');
const SCREENSHOTS = process.env.SCREENSHOTS === '1';

async function readyVideoId(request: import('@playwright/test').APIRequestContext) {
  const res = await request.get('/api/v1/videos?status=READY&limit=100');
  const { items } = (await res.json()) as { items: { id: string; duration_seconds: number }[] };
  const v = items.find((x) => x.duration_seconds >= 150) ?? items[0];
  if (!v) throw new Error('No READY video; run scripts/smoke_test.py first');
  return v.id;
}

for (const protocol of ['hls', 'dash'] as const) {
  test(`plays ${protocol.toUpperCase()} and supports manual + auto quality`, async ({ page }) => {
    await page.request.put('/api/v1/network/profile', { data: { preset: 'unthrottled' } });
    const id = await readyVideoId(page.request);
    await page.goto(`/watch/${id}?protocol=${protocol}`);

    await expect(page.getByTestId('quality-auto')).toBeVisible();
    await expect(page.getByTestId('quality-1080p')).toBeVisible({ timeout: 20_000 });
    for (const q of ['360p', '480p', '720p', '1080p']) {
      await expect(page.getByTestId(`quality-${q}`)).toBeVisible();
    }

    await page.evaluate(() => void document.querySelector('video')!.play());
    await page.waitForFunction(() => document.querySelector('video')!.currentTime > 3, null, {
      timeout: 30_000,
    });
    // Auto label shows the rendition currently rendering, e.g. "Auto (1080p)".
    await expect(page.getByTestId('quality-auto')).toHaveText(/Auto \(\d+p\)/, { timeout: 15_000 });

    // Manual lock to 360p: the rendered resolution follows.
    await page.getByTestId('quality-360p').click();
    await expect(page.getByTestId('quality-360p')).toHaveAttribute('aria-checked', 'true');
    await expect(page.getByTestId('now-playing')).toContainText('640x360', { timeout: 30_000 });

    // Back to Auto: ABR re-enabled and it climbs again on an unthrottled link.
    await page.getByTestId('quality-auto').click();
    await expect(page.getByTestId('quality-auto')).toHaveAttribute('aria-checked', 'true');
    await expect(page.getByTestId('now-playing')).not.toContainText('640x360', { timeout: 45_000 });

    const stats = page.getByTestId('stats-panel');
    await expect(stats).toContainText(protocol === 'hls' ? 'hls.js' : 'dash.js');

    if (SCREENSHOTS) {
      await page.waitForTimeout(4000);
      await page.screenshot({ path: path.join(IMAGES, `player-${protocol}.png`), fullPage: true });
    }
  });
}

test('library, upload and jobs pages render', async ({ page }) => {
  await page.goto('/');
  await expect(page.getByRole('heading', { name: 'Library' })).toBeVisible();
  await expect(page.getByTestId('video-card').first()).toBeVisible();
  if (SCREENSHOTS) await page.screenshot({ path: path.join(IMAGES, 'library.png') });

  await page.goto('/jobs');
  await expect(page.getByRole('heading', { name: 'Encoding jobs' })).toBeVisible();
  await expect(page.getByTestId('job-row').first()).toBeVisible();
  if (SCREENSHOTS) await page.screenshot({ path: path.join(IMAGES, 'jobs.png') });

  await page.goto('/upload');
  await expect(page.getByTestId('dropzone')).toBeVisible();
});
