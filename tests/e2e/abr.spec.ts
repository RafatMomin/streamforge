/**
 * ABR network-throttling test.
 *
 * Plays a READY video with HLS (hls.js) and DASH (dash.js) while Chrome DevTools Protocol
 * `Network.emulateNetworkConditions` steps through a bandwidth profile:
 *
 *     20 Mbps (30s) -> 1.5 Mbps (30s) -> 400 kbps (30s) -> 20 Mbps (30s)
 *
 * Every 500 ms it records what the player reports (rendered rendition, bitrate, buffer, bandwidth
 * estimate) plus stall events from the <video> element, writes the timeline to
 * results/abr-<protocol>.json and asserts that quality drops when bandwidth drops, recovers when
 * it returns, and that stalling stays under a threshold.
 */
import { expect, test, type CDPSession, type Page } from '@playwright/test';
import { mkdirSync, writeFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const RESULTS_DIR = process.env.ABR_RESULTS_DIR ?? path.resolve(HERE, '../../docs/results');

const PHASE_SECONDS = Number(process.env.ABR_PHASE_SECONDS ?? 30);
const PROFILE = [
  { label: '20 Mbps', kbps: 20_000 },
  { label: '1.5 Mbps', kbps: 1_500 },
  { label: '400 kbps', kbps: 400 },
  { label: '20 Mbps', kbps: 20_000 },
];
const SAMPLE_MS = 500;
/** Total time the player may spend rebuffering over the whole run. */
const MAX_TOTAL_STALL_SECONDS = Number(process.env.ABR_MAX_STALL_SECONDS ?? 15);

interface Sample {
  t: number;
  phase: number;
  networkKbps: number;
  /** Rendition on screen. */
  height: number;
  /** Rendition ABR is downloading (its latest decision). */
  downloadHeight: number;
  bitrateKbps: number;
  bufferSec: number;
  estimateKbps: number;
  currentTime: number;
  playing: boolean;
}

interface StallEvent {
  start: number;
  end: number | null;
}

async function findTestVideo(page: Page): Promise<{ id: string; title: string }> {
  const explicit = process.env.ABR_VIDEO_ID;
  const res = await page.request.get('/api/v1/videos?status=READY&limit=100');
  expect(res.ok()).toBeTruthy();
  const { items } = (await res.json()) as {
    items: { id: string; title: string; duration_seconds: number }[];
  };
  const needed = PHASE_SECONDS * PROFILE.length + 10;
  const video = explicit
    ? items.find((v) => v.id === explicit)
    : items.find((v) => v.duration_seconds >= needed);
  if (!video) {
    throw new Error(
      `No READY video of at least ${needed}s. Run: make sample-video && ` +
        'python scripts/smoke_test.py samples/abr_1080p_180s.mp4',
    );
  }
  return video;
}

async function setBandwidth(cdp: CDPSession, kbps: number) {
  const bytesPerSec = (kbps * 1000) / 8;
  await cdp.send('Network.emulateNetworkConditions', {
    offline: false,
    latency: 20,
    downloadThroughput: bytesPerSec,
    uploadThroughput: bytesPerSec,
  });
}

for (const protocol of ['hls', 'dash'] as const) {
  test(`ABR adapts to bandwidth changes (${protocol.toUpperCase()})`, async ({ page }) => {
    // The Toxiproxy demo throttle must be off, or it would confound the measurement.
    await page.request.put('/api/v1/network/profile', { data: { preset: 'unthrottled' } });
    const video = await findTestVideo(page);

    const cdp = await page.context().newCDPSession(page);
    await cdp.send('Network.enable');
    await cdp.send('Network.setCacheDisabled', { cacheDisabled: true });
    await setBandwidth(cdp, PROFILE[0]!.kbps);

    await page.goto(`/watch/${video.id}?protocol=${protocol}`);
    await page.waitForFunction(() => (window.__streamforge?.state().levels.length ?? 0) > 0, null, {
      timeout: 30_000,
    });
    const levels = await page.evaluate(() => window.__streamforge!.state().levels);
    expect(levels.length).toBeGreaterThanOrEqual(3);

    // Track stalls straight from the media element ('waiting' -> 'playing').
    await page.evaluate(() => {
      const v = document.querySelector('video')!;
      const w = window as unknown as { __stalls: { start: number; end: number | null }[] };
      w.__stalls = [];
      v.addEventListener('waiting', () => {
        if (v.currentTime > 0.5 && !v.seeking) w.__stalls.push({ start: performance.now(), end: null });
      });
      v.addEventListener('playing', () => {
        const last = w.__stalls.at(-1);
        if (last && last.end === null) last.end = performance.now();
      });
      void v.play();
    });
    await page.waitForFunction(() => document.querySelector('video')!.currentTime > 0.5, null, {
      timeout: 30_000,
    });

    const startedAt = await page.evaluate(() => performance.now());
    const samples: Sample[] = [];
    const totalMs = PHASE_SECONDS * PROFILE.length * 1000;
    let phase = 0;
    const t0 = Date.now();
    while (Date.now() - t0 < totalMs) {
      const elapsed = (Date.now() - t0) / 1000;
      const want = Math.min(PROFILE.length - 1, Math.floor(elapsed / PHASE_SECONDS));
      if (want !== phase) {
        phase = want;
        await setBandwidth(cdp, PROFILE[phase]!.kbps);
      }
      const snap = await page.evaluate(() => {
        const s = window.__streamforge!.state();
        const v = document.querySelector('video')!;
        const dl = s.levels.find((l) => l.index === s.stats?.downloadLevel);
        return {
          stats: s.stats,
          downloadHeight: dl?.height ?? 0,
          currentTime: v.currentTime,
          playing: !v.paused && v.readyState >= 3,
        };
      });
      samples.push({
        t: Math.round(elapsed * 100) / 100,
        phase,
        networkKbps: PROFILE[phase]!.kbps,
        height: Number(snap.stats?.resolution?.split('x')[1] ?? 0),
        downloadHeight: snap.downloadHeight,
        bitrateKbps: Math.round((snap.stats?.currentBitrate ?? 0) / 1000),
        bufferSec: Math.round((snap.stats?.bufferLength ?? 0) * 100) / 100,
        estimateKbps: Math.round((snap.stats?.bandwidthEstimate ?? 0) / 1000),
        currentTime: Math.round(snap.currentTime * 100) / 100,
        playing: snap.playing,
      });
      await page.waitForTimeout(SAMPLE_MS);
    }
    await setBandwidth(cdp, PROFILE[0]!.kbps);

    const rawStalls = await page.evaluate(
      () => (window as unknown as { __stalls: StallEvent[] }).__stalls,
    );
    const endNow = await page.evaluate(() => performance.now());
    const stalls = rawStalls
      .map((s) => ({
        start: (s.start - startedAt) / 1000,
        end: ((s.end ?? endNow) - startedAt) / 1000,
      }))
      .filter((s) => s.end > 0)
      .map((s) => ({ ...s, start: Math.max(0, s.start), duration: s.end - Math.max(0, s.start) }));
    const totalStall = stalls.reduce((a, s) => a + s.duration, 0);

    // ---- derive metrics (heights are comparable across hls.js and dash.js) ------------
    const P = PHASE_SECONDS;
    const inPhase = (p: number) => samples.filter((x) => x.phase === p && x.height > 0);
    const steady = (p: number) => inPhase(p).filter((x) => x.t >= p * P + P / 2);
    const max = (xs: number[]) => (xs.length ? Math.max(...xs) : 0);
    const min = (xs: number[]) => (xs.length ? Math.min(...xs) : 0);
    const round1 = (n: number) => Math.round(n * 10) / 10;
    const after = (t: number, pred: (x: Sample) => boolean) =>
      samples.find((x) => x.t >= t && pred(x));

    const topHeight = max(steady(0).map((x) => x.height));
    const dropAt = P; // 20 Mbps -> 1.5 Mbps
    const recoverAt = 3 * P; // 400 kbps -> 20 Mbps
    const downDecision = after(dropAt, (x) => x.downloadHeight > 0 && x.downloadHeight < topHeight);
    const downRendered = after(dropAt, (x) => x.height > 0 && x.height < topHeight);
    const lowDownload = min(inPhase(2).map((x) => x.downloadHeight).filter((h) => h > 0));
    const lowRendered = min(inPhase(2).map((x) => x.height));
    const upDecision = after(recoverAt, (x) => x.downloadHeight > lowDownload);
    const upRendered = after(recoverAt, (x) => x.height > lowRendered);
    const lastHeight = samples.at(-1)?.height ?? 0;

    const summary = {
      protocol,
      engine: protocol === 'hls' ? 'hls.js' : 'dash.js',
      video_id: video.id,
      profile: PROFILE.map((p) => ({ ...p, seconds: PHASE_SECONDS })),
      renditions: levels.map((l) => ({ height: l.height, bitrateKbps: Math.round(l.bitrate / 1000) })),
      top_height_fast_link: topHeight,
      phase_rendered_heights: [0, 1, 2, 3].map((p) => [...new Set(inPhase(p).map((x) => x.height))]),
      phase_download_heights: [0, 1, 2, 3].map((p) => [
        ...new Set(inPhase(p).map((x) => x.downloadHeight).filter(Boolean)),
      ]),
      lowest_download_height_at_400kbps: lowDownload,
      switch_down_decision_s: downDecision ? round1(downDecision.t - dropAt) : null,
      switch_down_rendered_s: downRendered ? round1(downRendered.t - dropAt) : null,
      switch_up_decision_s: upDecision ? round1(upDecision.t - recoverAt) : null,
      switch_up_rendered_s: upRendered ? round1(upRendered.t - recoverAt) : null,
      final_height: lastHeight,
      quality_switches: await page.evaluate(() => window.__streamforge!.state().switches.length),
      stalls: stalls.length,
      total_stall_seconds: Math.round(totalStall * 100) / 100,
      max_stall_seconds: Math.round(Math.max(0, ...stalls.map((s) => s.duration)) * 100) / 100,
      playback_advanced_seconds:
        Math.round(((samples.at(-1)?.currentTime ?? 0) - (samples[0]?.currentTime ?? 0)) * 10) / 10,
      wall_seconds: Math.round(((samples.at(-1)?.t ?? 0) - (samples[0]?.t ?? 0)) * 10) / 10,
    };
    mkdirSync(RESULTS_DIR, { recursive: true });
    writeFileSync(
      path.join(RESULTS_DIR, `abr-${protocol}.json`),
      JSON.stringify({ summary, stalls, samples }, null, 2),
    );
    console.log(JSON.stringify(summary, null, 2));

    // ---- assertions -------------------------------------------------------------------
    expect(topHeight, 'reaches 720p+ on a 20 Mbps link').toBeGreaterThanOrEqual(720);
    expect(downDecision, 'ABR switches down after the bandwidth drop').toBeTruthy();
    expect(downDecision!.t, 'switch-down decided before the 400 kbps phase ends').toBeLessThan(recoverAt);
    expect(lowDownload, 'downloads a low rendition (<= 480p) at 400 kbps').toBeLessThanOrEqual(480);
    expect(downRendered, 'the lower quality actually reaches the screen').toBeTruthy();
    expect(upDecision, 'ABR switches back up when bandwidth returns').toBeTruthy();
    expect(upRendered, 'the higher quality reaches the screen again').toBeTruthy();
    expect(totalStall, 'total rebuffering stays bounded').toBeLessThanOrEqual(MAX_TOTAL_STALL_SECONDS);
  });
}

declare global {
  interface Window {
    __streamforge?: {
      state: () => {
        levels: { index: number; height: number; bitrate: number }[];
        switches: unknown[];
        stats: {
          resolution: string | null;
          downloadLevel: number;
          currentBitrate: number;
          bufferLength: number;
          bandwidthEstimate: number;
        } | null;
      };
    };
  }
}
